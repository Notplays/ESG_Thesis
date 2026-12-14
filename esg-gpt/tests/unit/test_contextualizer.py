"""Unit tests for src/agents/contextualizer.py (Fase 2.4).

Only `run()` and the pure history-capping helpers are covered here —
`confirm_low_confidence()` calls interrupt(), which needs a real compiled
graph + checkpointer to mean anything; that round trip (both confirm and
reject) is covered in tests/integration/test_contextualizer.py, mirroring
the split already used for the generic mechanism in
tests/integration/test_checkpointer.py.
"""

import pathlib
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.agents import contextualizer
from src.agents.contextualizer import _cap_history, _format_history
from src.models.contracts import QuestionIntent, RewrittenQuestion, Turn
from src.tools.prompts import LoadedPrompt


def _turn(content: str, *, role: str = "user", minutes_ago: int = 0) -> Turn:
    return Turn(
        role=role,
        content=content,
        timestamp=datetime.now(UTC) - timedelta(minutes=minutes_ago),
    )


def _base_state(**overrides) -> dict:
    state = {
        "raw_message": "e a Espanha?",
        "thread_id": "thread-1",
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "locale": None,
        "history_window": None,
        "rewritten": None,
        "question_type": "lookup",
        "country_scope": "named",
        "indicator_scope": "named",
        "region_code": None,
        "region_exclusion_hint": None,
        "query_plan": None,
        "compatibility_check": None,
        "raw_data": None,
        "population_data": None,
        "indicator_survey": None,
        "region_membership": None,
        "analysis_result": None,
        "context": None,
        "reranked_context": None,
        "verification": None,
        "answer_lineage": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }
    state.update(overrides)
    return state


def _loaded_prompt() -> LoadedPrompt:
    return LoadedPrompt(
        name="contextualizer_rewrite",
        version="2.0.0",
        template="hist: {history}\nnew: {new_message}",
    )


@pytest.mark.asyncio
async def test_run_without_history_still_calls_the_model_to_decompose():
    """ADR 74 removed the no-history short-circuit: this call now also
    breaks the message into its distinct requests, and a first question
    needs that as much as a follow-up does. The cost is one LLM call on
    questions that previously needed none."""
    state = _base_state(history_window=None)
    parsed = RewrittenQuestion(
        standalone_question="e a Espanha?",
        used_history=False,
        confidence=1.0,
        interpretation_note=None,
        intents=[QuestionIntent(text="e a Espanha?", in_scope=True)],
    )
    completion = MagicMock(parsed=parsed, token_usage={"total_tokens": 10})

    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.llm.complete", AsyncMock(return_value=completion)) as mock_complete,
    ):
        result = await contextualizer.run(state)

    mock_complete.assert_awaited_once()
    assert result["rewritten"].intents[0].in_scope is True


@pytest.mark.asyncio
async def test_run_with_an_empty_history_list_behaves_like_no_history():
    state = _base_state(history_window=[])
    parsed = RewrittenQuestion(
        standalone_question="e a Espanha?", used_history=False, confidence=1.0
    )
    completion = MagicMock(parsed=parsed, token_usage={"total_tokens": 10})

    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.llm.complete", AsyncMock(return_value=completion)),
    ):
        result = await contextualizer.run(state)

    assert result["rewritten"].used_history is False


@pytest.mark.asyncio
async def test_run_with_history_calls_llm_and_records_lineage(mock_llm):
    rewritten = RewrittenQuestion(
        standalone_question="Qual a emissão de CO2 per capita da Espanha em 2021?",
        used_history=True,
        confidence=0.9,
        interpretation_note="Inferimos continuação sobre emissões de CO2.",
    )
    mock_llm.set_response(
        rewritten, token_usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
    )

    state = _base_state(history_window=[_turn("CO2 de Portugal?"), _turn("3.9t", role="assistant")])
    loaded = LoadedPrompt(
        name="contextualizer_rewrite",
        version="1.0.0",
        template="hist: {history}\nnew: {new_message}",
    )

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=loaded)):
        result = await contextualizer.run(state)

    assert result["rewritten"] == rewritten
    assert result["prompt_versions"] == {"contextualizer": "contextualizer_rewrite:1.0.0"}
    assert result["token_usage"] == {"contextualizer": 120}
    mock_llm.assert_awaited_once()
    _, kwargs = mock_llm.call_args
    assert kwargs["response_model"] is RewrittenQuestion
    assert kwargs["prompt_version"] == "contextualizer_rewrite:1.0.0"


@pytest.mark.asyncio
async def test_run_accumulates_token_usage_across_calls(mock_llm):
    rewritten = RewrittenQuestion(
        standalone_question="q", used_history=True, confidence=0.9, interpretation_note=None
    )
    mock_llm.set_response(
        rewritten, token_usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    )
    loaded = LoadedPrompt(
        name="contextualizer_rewrite", version="1.0.0", template="{history}{new_message}"
    )
    state = _base_state(
        history_window=[_turn("x")], token_usage={"contextualizer": 100, "supervisor": 50}
    )

    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=loaded)):
        result = await contextualizer.run(state)

    assert result["token_usage"] == {"contextualizer": 115, "supervisor": 50}


def test_cap_history_keeps_most_recent_turns_within_budget():
    big_turn_content = "x" * (
        contextualizer.HISTORY_TOKEN_BUDGET * contextualizer._CHARS_PER_TOKEN_ESTIMATE
    )
    old = _turn("old turn " + big_turn_content, minutes_ago=10)
    recent = _turn("recent turn", minutes_ago=1)

    capped = _cap_history([old, recent])

    assert capped == [recent]


def test_cap_history_always_keeps_at_least_the_last_turn():
    # O maior turno que o contrato aceita (16 000 caracteres), ainda acima do
    # orçamento inteiro (~8 000): o corte nunca deixa a janela vazia.
    oversized = _turn("x" * 16000)
    assert len(oversized.content) > (
        contextualizer.HISTORY_TOKEN_BUDGET * contextualizer._CHARS_PER_TOKEN_ESTIMATE
    )

    capped = _cap_history([oversized])

    assert capped == [oversized]


def test_cap_history_keeps_everything_when_under_budget():
    turns = [_turn(f"turn {i}", minutes_ago=i) for i in range(5)]

    capped = _cap_history(turns)

    assert capped == turns


def test_format_history_renders_role_content_lines():
    turns = [_turn("olá", role="user"), _turn("oi", role="assistant")]

    formatted = _format_history(turns)

    assert formatted == "user: olá\nassistant: oi"


@pytest.mark.asyncio
async def test_a_refused_schema_degrades_instead_of_killing_the_turn():
    """Observado ao vivo (ADR 173): o gpt-5-mini pôs um objeto onde
    `intents[].indicator` pede uma string, e o ValidationError subia pelo nó do
    grafo — 500 na fronteira e nada para quem perguntou.

    Degrada como o timeout (segue com a pergunta em bruto) porque o caminho é o
    mesmo, mas a auditoria distingue: ali o modelo não respondeu, aqui respondeu
    numa forma que o contrato recusa."""
    from src.tools import llm as llm_mod

    state = _base_state(raw_message="Qual é a área florestal do Brasil?")
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch(
            "src.tools.llm.complete",
            AsyncMock(side_effect=llm_mod.SchemaRefused("RewrittenQuestion not produced")),
        ),
        patch.object(contextualizer, "_record_audit_event", AsyncMock()) as auditoria,
    ):
        result = await contextualizer.run(state)

    assert result["rewritten"].standalone_question == "Qual é a área florestal do Brasil?"
    assert result["rewritten"].used_history is False
    assert result["rewritten"].intents == []
    assert auditoria.await_args.args[1] == "schema_refused"


@pytest.mark.asyncio
async def test_our_own_output_is_not_evidence_of_the_users_language():
    """Um ciclo de realimentação, observado em uso real: uma deteção errada
    escreve as opções de clarificação nessa língua, elas entram na janela de
    histórico, e a mensagem curta seguinte é detetada a partir do NOSSO texto em
    vez do dele. "o segundo" dá `pt` sozinho e `it` com duas opções nossas em
    italiano atrás."""
    vistos = {}

    def _espiar(texto, *, context=None, preferred=None):  # noqa: ARG001
        vistos["context"] = context
        return "pt"

    state = _base_state(
        raw_message="o segundo",
        history_window=[
            Turn(role="user", content="qual o consumo de energia", timestamp=datetime.now(UTC)),
            Turn(
                role="assistant",
                content="Consumo di energia (kg di petrolio equivalente pro capite)",
                timestamp=datetime.now(UTC),
            ),
        ],
    )

    with (
        patch.object(contextualizer, "detect_locale", _espiar),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch.object(
            contextualizer.llm,
            "complete",
            AsyncMock(
                return_value=MagicMock(
                    parsed=RewrittenQuestion(
                        standalone_question="o segundo",
                        used_history=True,
                        confidence=1.0,
                        interpretation_note=None,
                        intents=[QuestionIntent(text="o segundo", in_scope=True)],
                    ),
                    token_usage={"total_tokens": 10},
                )
            ),
        ),
    ):
        await contextualizer.run(state)

    assert vistos["context"] == ["qual o consumo de energia"]


def test_a_reference_to_the_history_is_not_standalone():
    """Observado em uso real (ADR 241): "constrói o índice por mim" foi reescrito
    como "...usando os indicadores e a metodologia que propuseste anteriormente"
    — os países nomeados, os indicadores deixados como REFERÊNCIA.

    Nada a jusante vê o histórico (invariante #5), pelo que o agente não tinha
    como saber quais eram, e pediu ao catálogo que resolvesse a frase literal
    `"(none)"`. Uma reescrita que ainda depende do contexto não é uma reescrita.

    O prompt é que carrega esta regra; o teste fixa que ela é EXIGIDA — se o
    prompt activo a perder, isto falha."""
    prompts_dir = pathlib.Path(__file__).resolve().parents[2] / "src/agents/prompts"
    ultimo = max(
        prompts_dir.glob("contextualizer_rewrite_v*.md"),
        key=lambda f: [int(n) for n in f.stem.split("_v")[-1].split(".")],
    )
    texto = ultimo.read_text()

    assert "A REFERENCE TO THE HISTORY IS NOT STANDALONE" in texto, ultimo.name
    assert "NAME them, from the history" in texto


# --------------------------------------------------------------------------
# A língua da resposta é lida por quem lê o texto (ADR 252).


def test_a_servable_language_is_normalised_to_its_base_code():
    assert contextualizer._lingua_servivel("pt") == "pt"
    assert contextualizer._lingua_servivel("PT") == "pt"
    assert contextualizer._lingua_servivel("pt-BR") == "pt"
    assert contextualizer._lingua_servivel("pt_PT") == "pt"


def test_a_language_the_catalog_cannot_write_is_ignored():
    """Cairia para inglês de qualquer modo, e deixá-la passar descartava um
    palpite do detetor que podia ser melhor. Também apanha o modelo a escrever
    um nome em vez de um código."""
    assert contextualizer._lingua_servivel("xx") is None
    assert contextualizer._lingua_servivel("Portuguese") is None
    assert contextualizer._lingua_servivel("") is None
    assert contextualizer._lingua_servivel(None) is None


async def _run_with(
    mensagem: str, rewritten: RewrittenQuestion, *, declarado: str | None = None
) -> dict:
    """Corre o contextualizador com o LLM a devolver `rewritten`."""
    state = _base_state(raw_message=mensagem, locale=declarado, history_window=None)
    completion = MagicMock(parsed=rewritten, token_usage={"total_tokens": 10})
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.llm.complete", AsyncMock(return_value=completion)),
    ):
        return await contextualizer.run(state)


@pytest.mark.asyncio
async def test_the_language_the_agent_read_wins_over_the_detector():
    """O defeito que isto fecha: "De onde veio esse valor?" dá nl:0.99999 no
    langdetect, e a nota de verificação saía em holandês numa conversa toda em
    português."""
    rewritten = RewrittenQuestion(
        standalone_question="De onde veio o valor do índice de Gini da Etiópia?",
        used_history=True,
        confidence=0.9,
        language="pt",
    )
    state = await _run_with("De onde veio esse valor?", rewritten)

    assert state["locale"] == "pt"


@pytest.mark.asyncio
async def test_a_language_switch_in_a_short_message_is_heard():
    """O outro lado, que nenhum limiar de comprimento conseguia: o cliente
    declara `en`, a mensagem tem 26 caracteres e pede português."""
    rewritten = RewrittenQuestion(
        standalone_question="Qual é a quota de carvão da Polónia?",
        used_history=True,
        confidence=0.9,
        language="pt",
    )
    state = await _run_with("E em português, por favor?", rewritten, declarado="en")

    assert state["locale"] == "pt"


@pytest.mark.asyncio
async def test_the_detector_still_decides_when_the_agent_says_nothing():
    """Default None no contrato: enquanto a versão do prompt que preenche o
    campo não estiver ativa, o comportamento é exactamente o de antes."""
    rewritten = RewrittenQuestion(
        standalone_question="Qual a área florestal do Brasil?",
        used_history=False,
        confidence=1.0,
    )
    state = await _run_with("Qual a área florestal do Brasil?", rewritten)

    assert state["locale"] == "pt"


@pytest.mark.asyncio
async def test_the_contextualizer_runs_at_low_reasoning_effort():
    """ "low", not "minimal": the deterministic path reads its operation, window
    and criterion (ADR 300)."""
    state = _base_state(history_window=None)
    parsed = RewrittenQuestion(standalone_question="x?", used_history=False, confidence=1.0)
    completion = MagicMock(parsed=parsed, token_usage={"total_tokens": 10})
    with (
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())),
        patch("src.tools.llm.complete", AsyncMock(return_value=completion)) as mock_complete,
    ):
        await contextualizer.run(state)
    assert mock_complete.call_args.kwargs["reasoning_effort"] == "low"


def test_a_forecast_about_an_esg_indicator_is_in_scope():
    """ADR 386, HF2-04: "What will Brazil's forest area be in 2050?" saía fora de
    âmbito e a resposta dizia que o sistema só responde sobre indicadores ESG."""
    from src.agents.contextualizer import _previsoes_em_ambito
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    previsao = QuestionIntent(
        text="What will Brazil's forest area be in 2050?",
        in_scope=False,
        indicator="forest area",
        countries=["Brazil"],
    )
    fora = QuestionIntent(text="Who is the prime minister in 2030?", in_scope=False)
    r = RewrittenQuestion(
        standalone_question=previsao.text,
        used_history=False,
        confidence=1.0,
        intents=[previsao, fora],
    )
    novo = _previsoes_em_ambito(r)
    assert [i.in_scope for i in novo.intents] == [True, False]


@pytest.mark.asyncio
async def test_an_untranslated_indicator_is_translated_by_the_server():
    """ADR 387, HM2-03: o Contextualizador copiou "índice de dias de aquecimento"
    para o `indicator_en`, e a procura em português deu o indicador errado."""
    from unittest.mock import AsyncMock, patch

    from src.agents import contextualizer
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    copiado = QuestionIntent(
        text="O que mede o índice de dias de aquecimento?",
        in_scope=True,
        indicator="índice de dias de aquecimento",
        indicator_en="índice de dias de aquecimento",
    )
    traduzido = QuestionIntent(
        text="E a área florestal?",
        in_scope=True,
        indicator="área florestal",
        indicator_en="forest area",
    )
    r = RewrittenQuestion(
        standalone_question="x",
        used_history=False,
        confidence=1.0,
        intents=[copiado, traduzido],
    )
    traduzir = AsyncMock(return_value=("heating degree days index", 42))
    with patch.object(contextualizer, "_em_ingles", traduzir):
        novo, tokens = await contextualizer._indicadores_em_ingles(r, "pt", "t")
    assert [i.indicator_en for i in novo.intents] == ["heating degree days index", "forest area"]
    assert tokens == 42
    traduzir.assert_awaited_once_with("índice de dias de aquecimento")
    # Um código não se traduz.
    codigo = QuestionIntent(
        text="AG.LND.FRLS.HA?",
        in_scope=True,
        indicator="AG.LND.FRLS.HA",
        indicator_en="AG.LND.FRLS.HA",
    )
    so_codigo = r.model_copy(update={"intents": [codigo]})
    _, tokens = await contextualizer._indicadores_em_ingles(so_codigo, "pt", "t")
    assert tokens == 0
    # Numa pergunta em inglês nada se traduz.
    _, tokens = await contextualizer._indicadores_em_ingles(r, "en", "t")
    assert tokens == 0
