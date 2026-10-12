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


def test_every_history_turn_carries_a_timestamp():
    """O contrato `Turn` (ADR 113) exige-o e a fronteira devolve 422 sem ele.
    Apanhado a testar o Pipe contra a API a sério, não em unitário."""
    janela = pipe_mod._history_window([_msg("user", "anterior"), _msg("user", "atual")])

    assert janela and all("timestamp" in t for t in janela)


def test_the_footer_is_the_sentence_the_server_sent():
    """O rodapé vem JÁ TRADUZIDO do servidor, nas 47 línguas do catálogo.
    Esteve fixo em português e depois em quatro línguas escritas no Pipe —
    um ficheiro colado à mão numa base de dados não é sítio para uma tabela
    de traduções (ADR 153)."""
    saida = pipe_mod._render(
        {
            "status": "verified",
            "answer": "Portugal: 31.3%",
            "status_note": "✅ **Chiffres confirmés** — toutes les valeurs…",
            "fallback_level": "partial",
        },
        "trace-abc",
    )

    assert "Chiffres confirmés" in saida
    assert "trace-abc" not in saida
    assert "partial" not in saida


def test_a_status_without_a_sentence_is_shown_raw():
    """Um estado novo que o catálogo ainda não conhece tem de aparecer —
    omiti-lo esconderia do utilizador que algo mudou (ADR 134)."""
    saida = pipe_mod._render({"status": "estado_novo", "answer": "x"}, "t")

    assert "estado_novo" in saida


def test_the_gap_label_comes_from_the_server_too():
    saida = pipe_mod._render(
        {
            "status": "delivered_low_confidence",
            "answer": "Coverage is {v2}.",
            "gap_label": "[value not available]",
            "status_note": "⚠️ …",
        },
        "t",
    )

    assert "{v2}" not in saida
    assert "[value not available]" in saida


def test_the_lineage_stays_out_of_the_rendered_answer():
    """O <details> que a escondia aparecia em bruto — o OpenWebUI não
    renderiza HTML — e aberta enchia a resposta de uuids (ADR 136)."""
    saida = pipe_mod._render(
        {
            "status": "verified",
            "answer": "Portugal: 31.3%",
            "status_note": "✅ ok",
            "lineage": [{"value": 31.3, "data_snapshot_id": "snap-1"}],
        },
        "t",
    )

    assert "snap-1" not in saida
    assert "<details>" not in saida


def test_a_clarification_is_rendered_in_the_language_the_server_chose():
    """A moldura vinha FIXA em português enquanto as opções chegavam traduzidas,
    e uma clarificação em italiano saía meio numa língua, meio noutra. Este
    teste pedia um campo `question` que o payload real nunca teve — o mesmo
    padrão do `__task__`: verde a descrever uma interface que não existia."""
    saida = pipe_mod._render(
        {
            "status": "pending",
            "clarification": {
                "prompt": "Ho bisogno di un chiarimento.",
                "hint": "Rispondi con una delle opzioni sopra.",
                "options": [{"value": "EN.GHG.ALL.PC.CE.AR5", "label": "GHG pro capite"}],
            },
        },
        "trace-1",
    )

    assert "Ho bisogno di un chiarimento." in saida
    assert "Rispondi con una delle opzioni sopra." in saida
    assert "EN.GHG.ALL.PC.CE.AR5" in saida
    assert "Preciso" not in saida and "Responde" not in saida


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


# --- O que o OpenWebUI passa POR PARÂMETRO, e não no body --------------------
class _ValvesComKey:
    api_key = "k"


@pytest.mark.asyncio
async def test_the_thread_comes_from_the_named_parameter_not_the_body():
    """O OpenWebUI faz `metadata = form_data.pop("metadata", {})` ANTES de chamar
    o pipe e distribui os seus campos como argumentos nomeados. `body["chat_id"]`
    está sempre vazio, e o `uuid4()` de reserva dava um thread novo por mensagem.

    Medido em uso real a 2026-10-12: quatro mensagens seguidas, quatro threads
    diferentes, e NENHUMA clarificação alguma vez retomada — o grafo interrompido
    ficava órfão no checkpointer, e a conversa só continuava porque a janela de
    histórico viaja à parte."""
    pipe = pipe_mod.Pipe()
    visto = {}

    class _Cliente:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def post(self, _url, json, headers):  # noqa: ARG002
            visto["thread_id"] = json["thread_id"]
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "thread_id": json["thread_id"],
                    "trace_id": "t",
                    "status": "verified",
                    "answer": "ok",
                },
            )

    with patch.object(pipe_mod.httpx, "AsyncClient", lambda **_: _Cliente()):
        await pipe.pipe(
            {"messages": [_msg("user", "qual e a area florestal do Brasil?")]},
            {"valves": _ValvesComKey()},
            __chat_id__="chat-abc",
        )

    assert visto["thread_id"] == "chat-abc"


@pytest.mark.asyncio
async def test_an_internal_task_is_recognised_from_the_named_parameter():
    """Mesma causa. O teste que já existia passava o `task` dentro do
    `body["metadata"]` — um caminho que a produção nunca usa, pelo que estava
    verde enquanto 46 corridas completas do grafo eram gastas a responder a
    pedidos de título e de seguimentos do próprio OpenWebUI."""
    pipe = pipe_mod.Pipe()
    chamou = False

    async def _nunca(*_a, **_k):  # pragma: no cover - falha se for chamado
        nonlocal chamou
        chamou = True

    with patch.object(pipe_mod.httpx, "AsyncClient", _nunca):
        saida = await pipe.pipe(
            {"messages": [_msg("user", "### Task: suggest follow-ups")]},
            {"valves": _ValvesComKey()},
            __task__="follow_up_generation",
        )

    assert not chamou
    assert saida == '{"follow_ups": []}'
