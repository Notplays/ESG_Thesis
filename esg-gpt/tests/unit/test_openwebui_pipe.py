"""O Pipe do OpenWebUI — a única porta por onde um utilizador fala com o
sistema (ADR 132).

Até à v0.2.0 fazia parsing por regex e falava com /v1/lookup, um endpoint da
Fase 1 que recebia códigos já resolvidos: pela interface, o grafo era
inalcançável. A lógica que sobra aqui é pequena mas carrega peso — a janela
de histórico e a distinção message/resume decidem se há multi-turno.
"""

import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

_CAMINHO = Path(__file__).resolve().parents[2] / "deploy" / "openwebui" / "pipe_esg_gpt.py"
_spec = importlib.util.spec_from_file_location("pipe_esg_gpt", _CAMINHO)
pipe_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pipe_mod)


def _msg(papel: str, texto: str) -> dict:
    return {"role": papel, "content": texto}


def test_the_current_message_is_not_repeated_in_the_history():
    """A pergunta vai em `message`; repeti-la na janela faria o
    Contextualizador reescrever uma pergunta contra ela própria."""
    mensagens = [_msg("user", "primeira"), _msg("assistant", "resposta"), _msg("user", "atual")]

    janela = pipe_mod._history_window(mensagens)

    assert [m["content"] for m in janela] == ["primeira", "resposta"]


def test_the_history_keeps_reading_order():
    mensagens = [_msg("user", f"t{i}") for i in range(4)] + [_msg("user", "atual")]

    janela = pipe_mod._history_window(mensagens)

    assert [m["content"] for m in janela] == ["t0", "t1", "t2", "t3"]


def test_a_long_history_is_capped_from_the_most_recent():
    """O corte é do fim para trás: o turno mais próximo é o que mais
    interessa ao Contextualizador."""
    mensagens = [
        _msg("user", "x" * (pipe_mod.MAX_HISTORY_CHARS + 1)),
        _msg("user", "recente"),
        _msg("user", "atual"),
    ]

    janela = pipe_mod._history_window(mensagens)

    assert [m["content"] for m in janela] == ["recente"]


def test_a_clarification_is_rendered_with_its_options():
    saida = pipe_mod._render(
        {
            "status": "pending",
            "clarification": {
                "question": "Qual indicador?",
                "options": [{"value": "EN.GHG.ALL.PC.CE.AR5", "label": "GHG per capita"}],
            },
        },
        "trace-1",
    )

    assert "Qual indicador?" in saida
    assert "EN.GHG.ALL.PC.CE.AR5" in saida


def test_the_lineage_stays_out_of_the_rendered_answer():
    """O <details> que a escondia aparecia em bruto — o OpenWebUI não
    renderiza HTML — e aberta enchia a resposta de uuids de snapshot. A
    proveniência continua na resposta da API e no checkpoint (ADR 136)."""
    saida = pipe_mod._render(
        {
            "status": "verified",
            "answer": "Portugal: 31.3%",
            "lineage": [
                {
                    "value": 31.3,
                    "tool_name": "fetch_indicator_data",
                    "data_snapshot_id": "snap-1",
                    "verified": True,
                }
            ],
        },
        "trace-1",
    )

    assert "snap-1" not in saida
    assert "<details>" not in saida
    assert "Numbers confirmed" in saida


def test_a_degraded_answer_says_so():
    """O aviso passa pelo ESTADO, em português, e não pelo `fallback_level`
    em jargão (ADR 134)."""
    saida = pipe_mod._render(
        {"status": "delivered_incomplete", "answer": "…", "fallback_level": "partial_coverage"},
        "trace-1",
    )

    assert "Incomplete answer" in saida
    assert "partial_coverage" not in saida


def test_every_history_turn_carries_a_timestamp():
    """O contrato `Turn` (ADR 113) exige-o e a fronteira devolve 422 sem ele.
    Apanhado a testar o Pipe contra a API a sério, não em unitário."""
    janela = pipe_mod._history_window([_msg("user", "anterior"), _msg("user", "atual")])

    assert janela and all("timestamp" in t for t in janela)


def test_the_footer_shows_only_the_status_in_plain_words():
    """O rodapé é para quem lê a resposta, não para depurar: o trace vive nos
    logs e no checkpoint, e o `fallback_level` repetia em jargão o que a
    resposta já diz (ADR 134)."""
    saida = pipe_mod._render(
        {
            "status": "verified",
            "answer": "Portugal: 31.3%",
            "fallback_level": "partial",
            "lineage": [{"value": 31.3, "tool_name": "fetch_indicator_data", "verified": True}],
        },
        "trace-abc",
    )

    assert "trace-abc" not in saida
    assert "partial" not in saida
    assert "Numbers confirmed" in saida


def test_an_unknown_status_is_shown_raw_rather_than_hidden():
    """Um estado novo que o Pipe não conheça tem de aparecer — omiti-lo
    esconderia do utilizador que algo mudou."""
    saida = pipe_mod._render({"status": "estado_novo", "answer": "x"}, "t")

    assert "estado_novo" in saida


def test_every_label_explains_what_happened_to_the_numbers():
    """O rodapé é lido por quem não conhece o sistema. Um nome interno como
    `delivered_low_confidence` não diz nada; o que importa é se os números
    vieram da fonte (ADR 135)."""
    for etiqueta in pipe_mod._ETIQUETAS["pt"].values():
        assert "**" in etiqueta, "o estado tem de estar destacado"
        assert "—" in etiqueta, "o estado tem de trazer explicação, não só o nome"
    assert "Banco Mundial" in pipe_mod._ETIQUETAS["pt"]["verified"]
    assert "inventar" in pipe_mod._ETIQUETAS["pt"]["delivered_low_confidence"]


def test_an_answer_with_no_numbers_does_not_claim_they_were_confirmed():
    """`verified` é o estado por omissão quando nada corre mal, mesmo sem um
    único valor. Observado em uso real: um pedido fora de âmbito respondido
    com "todos os valores acima vieram dos dados do Banco Mundial" — numa
    resposta sem valores nenhuns (ADR 135)."""
    saida = pipe_mod._render(
        {"status": "verified", "answer": "Este pedido está fora de âmbito.", "lineage": []},
        "t",
    )

    assert "No numbers" in saida
    assert "came from World Bank data" not in saida


def test_an_answer_with_numbers_still_claims_confirmation():
    saida = pipe_mod._render(
        {
            "status": "verified",
            "answer": "Portugal: 31.3%",
            "lineage": [{"value": 31.3, "tool_name": "fetch_indicator_data", "verified": True}],
        },
        "t",
    )

    assert "Numbers confirmed" in saida


def test_an_unfilled_placeholder_is_shown_as_a_gap_in_words():
    """A lacuna é deliberada — o servidor preferiu o espaço em branco ao
    número plausível. Mas "{v2}" parece um erro de software a quem lê, e
    apagá-la seria o oposto do princípio (ADR 137)."""
    saida = pipe_mod._render(
        {"status": "delivered_low_confidence", "answer": "Cobertura de {v2} dos anos."},
        "t",
    )

    assert "{v2}" not in saida
    assert "[value not available]" in saida
    assert "A number is missing" in saida


def test_the_server_status_for_a_numberless_answer_is_understood():
    """Desde a ADR 142 é o servidor que o diz; o Pipe tem de o saber ler."""
    saida = pipe_mod._render(
        {"status": "answered_without_values", "answer": "Fora de âmbito.", "lineage": []}, "t"
    )

    assert "No numbers" in saida
    assert "`answered_without_values`" not in saida


@pytest.mark.asyncio
async def test_an_openwebui_task_never_reaches_the_graph():
    """Medido (ADR 148): por cada mensagem do utilizador chegavam QUATRO
    pedidos ao grafo — a pergunta e três tarefas internas do OpenWebUI
    (título, etiquetas, seguimentos), cada uma a atravessar o ciclo completo
    em ~20s e a entrar no question_trace como se fosse do utilizador."""
    pipe = pipe_mod.Pipe()
    chamou = False

    class _Valves:
        api_key = "k"

    async def _nunca(*a, **k):  # pragma: no cover - falha se for chamado
        nonlocal chamou
        chamou = True

    with patch.object(pipe_mod.httpx, "AsyncClient", _nunca):
        saida = await pipe.pipe(
            {
                "metadata": {"task": "title_generation"},
                "messages": [{"role": "user", "content": "### Task: Generate a title"}],
            },
            {"valves": _Valves()},
        )

    assert not chamou
    assert "title" in saida


@pytest.mark.asyncio
async def test_a_real_question_is_not_mistaken_for_a_task():
    """Sem `metadata.task` é uma pergunta, e tem de seguir para o grafo."""
    pipe = pipe_mod.Pipe()

    class _Valves:
        api_key = "k"

    with patch.object(pipe_mod.httpx, "AsyncClient") as cliente:
        cliente.return_value.__aenter__.return_value.post = AsyncMock(
            return_value=SimpleNamespace(
                status_code=200,
                json=lambda: {"status": "verified", "answer": "x", "lineage": [{"value": 1}]},
            )
        )
        await pipe.pipe(
            {"messages": [{"role": "user", "content": "Qual a taxa de desemprego?"}]},
            {"valves": _Valves()},
        )

    assert cliente.return_value.__aenter__.return_value.post.await_count == 1


def test_the_footer_follows_the_answer_language():
    """Estava fixo em português e aparecia por baixo de respostas inglesas e
    francesas. A língua vem do servidor, detetada da pergunta (ADR 152)."""
    resposta = {"status": "verified", "answer": "x", "lineage": [{"value": 1}]}

    assert "Numbers confirmed" in pipe_mod._render({**resposta, "locale": "en"}, "t")
    assert "Números confirmados" in pipe_mod._render({**resposta, "locale": "pt"}, "t")
    assert "Chiffres confirmés" in pipe_mod._render({**resposta, "locale": "fr"}, "t")


def test_an_unsupported_language_falls_back_to_english():
    """Quatro línguas, não as 47 do servidor: encher isto de tradução
    automática daria um rodapé mal escrito a falar de fiabilidade."""
    resposta = {"status": "verified", "answer": "x", "lineage": [{"value": 1}], "locale": "ja"}

    assert "Numbers confirmed" in pipe_mod._render(resposta, "t")


def test_the_gap_marker_is_localized_too():
    saida = pipe_mod._render(
        {"status": "delivered_low_confidence", "answer": "Coverage is {v2}.", "locale": "en"}, "t"
    )

    assert "[value not available]" in saida
