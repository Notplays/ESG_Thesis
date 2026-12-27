"""Unit tests for src/agents/orchestrator.py — the tool-calling cycle nodes
that replaced the fixed Supervisor/graph routing.

Uses tests/fixtures/llm_agent_mock.py (mock_agent_llm) to queue a sequence
of AgentTurns — the tool-calling equivalent of tests/fixtures/llm_mock.py,
since here the agent under test may call the LLM once PER loop iteration,
not just once.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import openai
import pytest

from src.agents import clarification, orchestrator, tools_registry
from src.agents.clarification import NONE_OF_THESE_VALUE
from src.agents.tools_registry import ToolResult
from src.i18n import catalog
from src.models.contracts import (
    RewrittenQuestion,
    TranslatedIndicatorCandidate,
    TranslatedIndicatorOptions,
)
from src.tools.llm import LLMCompletion
from src.tools.prompts import LoadedPrompt
from tests.fixtures.session_patch import patched_session_factory


class _FakeSessionCM:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        pass


def _patched_session_factory(module, session):
    # record_clarification_offered reads before it writes (idempotent
    # under interrupt replay), so a mocked session must be awaitable.
    session.execute = AsyncMock(return_value=MagicMock(first=MagicMock(return_value=None)))
    return patched_session_factory(module, session)


def _base_state(
    question: str = "What was Portugal's CO2 emissions per capita in 2021?", **overrides
) -> dict:
    state = {
        "raw_message": question,
        "thread_id": "thread-1",
        "trace_id": "trace-1",
        "user_sub": "user-1",
        "locale": None,
        "history_window": None,
        "rewritten": RewrittenQuestion(
            standalone_question=question,
            used_history=False,
            confidence=1.0,
            interpretation_note=None,
        ),
        "messages": [],
        "iteration_count": 0,
        "orchestrator_llm_calls": 0,
        "pending_tool_call": None,
        "tool_call_results": {},
        "tool_call_signatures": {},
        "resolved_indicator_codes": [],
        "terminal_reason": None,
        "final_answer": None,
        "cited_values": None,
        "verification": None,
        "answer_lineage": None,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "status": "pending",
    }
    state.update(overrides)
    return state


def _seeded_state(**overrides) -> dict:
    # Os defaults são SOBREPONÍVEIS: um teste que precise de descrever as
    # chamadas deste turno passa o seu próprio `messages` (ADR 184).
    base = {
        "messages": [{"role": "system", "content": "seeded"}],
        "prompt_versions": {"orchestrator_system": "orchestrator_system:1.0.0"},
    }
    return _base_state(**{**base, **overrides})


def _loaded_prompt() -> LoadedPrompt:
    return LoadedPrompt(name="orchestrator_system", version="1.0.0", template="Q: {question}")


# --- agent_step -------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_step_seeds_system_message_on_first_call(mock_agent_llm):
    mock_agent_llm.queue_tool_call(
        "fetch_indicator_data",
        {"indicator_code": "EN.ATM.CO2E.PC", "country_codes": ["PRT"]},
        call_id="call_1",
    )
    with patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_loaded_prompt())):
        result = await orchestrator.agent_step(_base_state())

    assert result["messages"][0]["role"] == "system"
    assert result["prompt_versions"]["orchestrator_system"] == "orchestrator_system:1.0.0"
    assert result["pending_tool_call"] == {
        "id": "call_1",
        "name": "fetch_indicator_data",
        "arguments": {"indicator_code": "EN.ATM.CO2E.PC", "country_codes": ["PRT"]},
    }
    assert result["iteration_count"] == 1
    assert result["messages"][-1]["role"] == "assistant"
    assert result["messages"][-1]["tool_calls"][0]["id"] == "call_1"


@pytest.mark.asyncio
async def test_agent_step_submit_final_answer_clears_pending_and_sets_final(mock_agent_llm):
    mock_agent_llm.queue_final_answer(
        "No tool here covers this.", cited_values=[], call_id="call_final"
    )
    result = await orchestrator.agent_step(_seeded_state())

    assert result["pending_tool_call"] is None
    assert result["final_answer"] == "No tool here covers this."
    assert result["cited_values"] == []


def _ja_respondeu_a_conversa(**overrides) -> dict:
    """Um turno em que o `answer_system_question` já deu a sua resposta."""
    return _seeded_state(
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "c1",
                        "type": "function",
                        "function": {"name": "answer_system_question", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "c1", "content": '{"answer": "De nada!"}'},
        ],
        tool_call_results={"c1": {"answer": "De nada!"}},
        **overrides,
    )


@pytest.mark.asyncio
async def test_a_repeated_system_question_submits_the_answer_it_already_gave(mock_agent_llm):
    # ADR 411 (T-09 "Obrigado!"): the model repeated the call 20 times until
    # cost_budget_exceeded. The repeat now becomes the submission.
    mock_agent_llm.queue_tool_call(
        "answer_system_question", {"question": "Obrigado!"}, call_id="c2"
    )
    result = await orchestrator.agent_step(_ja_respondeu_a_conversa())

    assert result["pending_tool_call"] is None
    assert result["final_answer"] == "De nada!"
    assert result["terminal_reason"] is None


@pytest.mark.asyncio
async def test_after_a_system_answer_the_model_may_still_fetch_data(mock_agent_llm):
    # A mixed turn ("olá, e o CO2 de Portugal?") keeps going to the data.
    mock_agent_llm.queue_tool_call(
        "fetch_indicator_data",
        {"indicator_code": "EN.ATM.CO2E.PC", "country_codes": ["PRT"]},
        call_id="c2",
    )
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    co2 = QuestionIntent(text="CO2 of Portugal", in_scope=True, indicator="CO2 per capita")
    misto = RewrittenQuestion(
        standalone_question="Hi, and the CO2 of Portugal?",
        used_history=False,
        confidence=1.0,
        language="en",
        intents=[co2],
    )
    result = await orchestrator.agent_step(_ja_respondeu_a_conversa(rewritten=misto))

    # The server resolves the indicator first (ADR 269); either way, data, not an answer.
    assert result["pending_tool_call"]["name"] in {
        "fetch_indicator_data",
        "resolve_indicators_in_question",
    }
    assert result["final_answer"] is None


@pytest.mark.asyncio
async def test_agent_step_degrades_on_llm_timeout(mock_agent_llm):
    mock_agent_llm.side_effect = TimeoutError("unreachable")
    session = MagicMock()

    with _patched_session_factory(orchestrator, session):
        result = await orchestrator.agent_step(_seeded_state())

    assert result["final_answer"] is None
    assert result["cited_values"] == []
    assert result["fallback_level"] == "no_answer"
    assert result["status"] == "degraded"
    assert result["terminal_reason"] == "llm_timeout"
    session.add.assert_called_once()
    assert session.add.call_args[0][0].event_type == "llm_timeout"


@pytest.mark.asyncio
async def test_agent_step_degrades_when_budget_exceeded(mock_agent_llm):
    """O orçamento é de IDAS AO MODELO (ADR 297): é aí que está o custo que ele
    existe para limitar."""
    session = MagicMock()
    state = _seeded_state(
        iteration_count=orchestrator.MAX_TOOL_ITERATIONS,
        orchestrator_llm_calls=orchestrator.MAX_TOOL_ITERATIONS,
    )

    with _patched_session_factory(orchestrator, session):
        result = await orchestrator.agent_step(state)

    assert result["status"] == "degraded"
    assert result["terminal_reason"] == "cost_budget_exceeded"
    assert result["fallback_level"] == "no_answer"
    mock_agent_llm.assert_not_awaited()
    assert session.add.call_args[0][0].event_type == "cost_budget_exceeded"


@pytest.mark.asyncio
async def test_as_chamadas_forcadas_nao_gastam_o_orcamento(mock_agent_llm):
    """O ponto da mudança. Até aqui uma iteração era uma chamada ao LLM, e as
    duas coisas eram a mesma. Deixaram de ser quando o servidor passou a montar
    chamadas ele próprio — as resoluções (ADR 269), os cálculos (ADR 279) e as
    reparações (ADR 284) são iterações do grafo que custam ZERO idas.

    Medido no D-08: duas de cinco corridas saíam `degraded` com o tecto
    esgotado e uma resposta VAZIA, porque o orçamento — calibrado quando
    iteração == ida — estava a ser gasto por passos que não custam nada."""
    mock_agent_llm.queue_tool_call("list_regions", {}, call_id="call_1")
    session = MagicMock()
    state = _seeded_state(
        iteration_count=orchestrator.MAX_TOOL_ITERATIONS,
        orchestrator_llm_calls=1,
    )

    with _patched_session_factory(orchestrator, session):
        result = await orchestrator.agent_step(state)

    assert result["terminal_reason"] is None
    assert result["pending_tool_call"]["name"] == "list_regions"


@pytest.mark.asyncio
async def test_um_ciclo_de_chamadas_forcadas_tem_tecto_absoluto(mock_agent_llm):
    """As chamadas forçadas são todas "uma vez por turno", logo limitadas — mas
    um ciclo delas não deve poder correr sem fim."""
    session = MagicMock()
    state = _seeded_state(
        iteration_count=orchestrator.MAX_TOOL_ITERATIONS * 3 + 1,
        orchestrator_llm_calls=0,
    )

    with _patched_session_factory(orchestrator, session):
        result = await orchestrator.agent_step(state)

    assert result["terminal_reason"] == "cost_budget_exceeded"


@pytest.mark.asyncio
async def test_agent_step_degrades_on_non_transient_api_error(mock_agent_llm):
    """Live-confirmed: llm_agent.py already retries the known transient case
    (Groq tool_use_failed); a leftover openai.APIError (non-transient)
    must never crash graph.ainvoke() as a whole.

    O motivo é `llm_api_error` e NÃO `llm_timeout`: um pedido que o provider
    recusa é quase sempre defeito nosso, e enquanto partilhava o motivo do
    timeout o avaliador excluía-o do denominador como se fosse
    indisponibilidade do provider (ADR 269). O caminho de degradação é o
    mesmo; o que mudou é o que o artefacto diz ter acontecido."""
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx.Response(400, request=request, json={"error": {"code": "invalid_schema"}})
    error = openai.BadRequestError("boom", response=response, body={"code": "invalid_schema"})
    mock_agent_llm.side_effect = error
    session = MagicMock()

    with _patched_session_factory(orchestrator, session):
        result = await orchestrator.agent_step(_seeded_state())

    assert result["status"] == "degraded"
    assert result["terminal_reason"] == "llm_api_error"
    assert result["fallback_level"] == "no_answer"
    assert session.add.call_args[0][0].event_type == "llm_api_error"


@pytest.mark.asyncio
async def test_agent_step_degrades_when_no_tool_call_returned(mock_agent_llm):
    mock_agent_llm.queue_no_tool_call()
    session = MagicMock()

    with _patched_session_factory(orchestrator, session):
        result = await orchestrator.agent_step(_seeded_state())

    assert result["status"] == "degraded"
    assert result["terminal_reason"] == "no_tool_call"
    assert result["pending_tool_call"] is None
    assert result["fallback_level"] == "no_answer"
    assert session.add.call_args[0][0].event_type == "no_tool_call"


# --- execute_tool -------------------------------------------------------


@pytest.mark.asyncio
async def test_execute_tool_dispatches_and_records_result():
    state = _seeded_state(
        pending_tool_call={"id": "call_1", "name": "list_regions", "arguments": {}}
    )
    fake_regions = [("EU", "European Union", "União Europeia")]

    with patch("src.agents.tools_registry.regions.available_regions", return_value=fake_regions):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None
    assert result["tool_call_results"]["call_1"]["regions"][0]["code"] == "EU"
    assert result["messages"][-1]["role"] == "tool"
    assert result["messages"][-1]["tool_call_id"] == "call_1"


@pytest.mark.asyncio
async def test_execute_tool_merges_tool_state_updates():
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "fetch_indicator_data",
            "arguments": {
                "indicator_code": "SP.POP.TOTL",
                "country_codes": ["PRT"],
            },
        },
        resolved_indicator_codes=[],
    )

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content={"error": "unresolved_indicator_code"}, state_updates={})

    patched_dispatch = {"fetch_indicator_data": _fake_tool}
    with patch.dict("src.agents.tools_registry.TOOL_DISPATCH", patched_dispatch):
        result = await orchestrator.execute_tool(state)

    assert result["tool_call_results"]["call_1"]["error"] == "unresolved_indicator_code"


@pytest.mark.asyncio
async def test_execute_tool_reuses_cached_result_for_exact_duplicate_call():
    """Same tool + same arguments already answered once this conversation
    -> reused from tool_call_results, never re-executed (no repeated
    network/DB call, and the agent gets an explicit signal it repeated
    itself)."""
    arguments = {"region_code": "EU"}
    pending = {"id": "call_2", "name": "fetch_region_membership", "arguments": arguments}
    state = _seeded_state(
        pending_tool_call=pending,
        tool_call_results={"call_1": {"region_code": "EU", "members": {"PRT": "Portugal"}}},
        tool_call_signatures={
            orchestrator._tool_call_signature("fetch_region_membership", arguments): "call_1"
        },
        # Deste turno: só aí é uma repetição (ADR 442).
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "fetch_region_membership",
                            "arguments": json.dumps(arguments),
                        },
                    }
                ],
            },
        ],
    )

    async def _should_never_be_called(arguments, tool_state):
        raise AssertionError("duplicate call must not re-invoke the tool")

    patched_dispatch = {"fetch_region_membership": _should_never_be_called}
    with patch.dict("src.agents.tools_registry.TOOL_DISPATCH", patched_dispatch):
        result = await orchestrator.execute_tool(state)

    assert result["tool_call_results"]["call_2"]["members"]["PRT"] == "Portugal"
    assert result["tool_call_results"]["call_2"]["note"] == "duplicate_call_reused"


@pytest.mark.asyncio
async def test_a_duplicate_of_a_failed_call_runs_again():
    """ADR 385, HM2-07: a 1.ª chamada falhou por um código ainda não resolvido;
    o modelo resolveu-o e repetiu, e recebia o MESMO erro guardado. Um erro não
    é um resultado a reaproveitar."""
    from src.agents.tools_registry import ToolResult

    arguments = {"region_code": "EU"}
    pending = {"id": "call_2", "name": "fetch_region_membership", "arguments": arguments}
    state = _seeded_state(
        pending_tool_call=pending,
        tool_call_results={"call_1": {"error": "unresolved_indicator_code", "message": "x"}},
        tool_call_signatures={
            orchestrator._tool_call_signature("fetch_region_membership", arguments): "call_1"
        },
    )
    chamadas = []

    async def _agora_funciona(arguments, tool_state):
        chamadas.append(arguments)
        return ToolResult(
            content={"region_code": "EU", "members": {"PRT": "Portugal"}}, state_updates={}
        )

    patched_dispatch = {"fetch_region_membership": _agora_funciona}
    with patch.dict("src.agents.tools_registry.TOOL_DISPATCH", patched_dispatch):
        result = await orchestrator.execute_tool(state)

    assert chamadas == [arguments]
    assert result["tool_call_results"]["call_2"]["members"]["PRT"] == "Portugal"


@pytest.mark.asyncio
async def test_execute_tool_catches_unexpected_exception_without_crashing():
    state = _seeded_state(
        pending_tool_call={"id": "call_1", "name": "fetch_region_membership", "arguments": {}}
    )

    async def _broken_tool(arguments, tool_state):
        raise KeyError("region_code")

    patched_dispatch = {"fetch_region_membership": _broken_tool}
    session = MagicMock()
    with (
        patch.dict("src.agents.tools_registry.TOOL_DISPATCH", patched_dispatch),
        _patched_session_factory(orchestrator, session),
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None
    assert result["tool_call_results"]["call_1"]["error"] == "tool_execution_error"
    assert result["messages"][-1]["role"] == "tool"


# --- execute_tool: forced clarification on low confidence -----------------


@pytest.mark.asyncio
async def test_execute_tool_forces_clarify_on_unconfident_indicator_mention():
    """The model never gets a turn to decide here — low confidence from
    resolve_indicators_in_question goes straight to ask_user_to_clarify,
    built from the tool's own candidates, not model-authored text."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "resolve_indicators_in_question",
            "arguments": {"mentions": ["poverty rate"]},
        }
    )
    content = {
        "mentions": [
            {
                # A ferramenta real devolve SEMPRE a frase; o fixture não a
                # tinha, e a clarificação precisa dela para dizer de que fala.
                "phrase": "poverty rate",
                "confident": False,
                "low_confidence": True,
                "candidates": [
                    {
                        "code": "SI.POV.NAHC",
                        "name": "Poverty headcount ratio",
                        "method": "semantic",
                        "description": "Share of the population below the national poverty line.",
                    }
                ],
            }
        ]
    }

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(
            content=content, state_updates={"resolved_indicator_codes": ["SI.POV.NAHC"]}
        )

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"resolve_indicators_in_question": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] == {
        "id": "call_1-forced-clarify",
        "name": "ask_user_to_clarify",
        "arguments": {
            # A FRASE que ficou ambígua viaja com a clarificação (ADR 234): sem
            # ela a pergunta ao utilizador não diz de que fala.
            "mention": "poverty rate",
            "clarification_type": "indicator_ambiguous",
            "options": [
                {
                    "value": "SI.POV.NAHC",
                    "label": "Poverty headcount ratio",
                    "description": "Share of the population below the national poverty line.",
                }
            ],
            # The language the labels are actually in (ADR 77) — here the
            # state locale, since no translation was attempted.
            "labels_locale": None,
        },
    }
    # message history must stay API-valid: a synthetic assistant tool_calls
    # entry precedes the (future) tool result, exactly as if the model had
    # chosen this itself.
    assert result["messages"][-1]["role"] == "assistant"
    assert result["messages"][-1]["tool_calls"][0]["id"] == "call_1-forced-clarify"
    assert result["messages"][-2]["role"] == "tool"  # the real resolve_* result, unchanged


@pytest.mark.asyncio
async def test_execute_tool_forces_clarify_on_unconfident_country_mention():
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "resolve_countries_in_question",
            "arguments": {"mentions": ["Congo"]},
        }
    )
    content = {
        "mentions": [
            {
                "confident": False,
                "candidates": [
                    {"code": "COD", "name": "Congo, Dem. Rep.", "method": "fuzzy"},
                    {"code": "COG", "name": "Congo, Rep.", "method": "fuzzy"},
                ],
            }
        ]
    }

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"resolve_countries_in_question": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"]["name"] == "ask_user_to_clarify"
    assert result["pending_tool_call"]["arguments"]["clarification_type"] == "country_ambiguous"
    assert {opt["value"] for opt in result["pending_tool_call"]["arguments"]["options"]} == {
        "COD",
        "COG",
    }


@pytest.mark.asyncio
async def test_execute_tool_does_not_force_clarify_for_a_documents_only_place():
    """ADR 352, I-03: "Amazon" num pedido sem indicador não abre um menu de países."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "resolve_countries_in_question",
            "arguments": {"mentions": ["Amazon"]},
        }
    )
    content = {
        "mentions": [
            {
                "phrase": "Amazon",
                "confident": False,
                "candidates": [{"code": "IMN", "name": "Isle of Man", "method": "fuzzy"}],
                "documents_only_note": "search without countries",
            }
        ]
    }

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"resolve_countries_in_question": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None


@pytest.mark.asyncio
async def test_execute_tool_localizes_country_clarify_labels_to_detected_locale():
    """Country clarification labels are localized via Babel/CLDR (no LLM
    involved, deterministic) — see resolution.localized_country_name.
    Indicator labels are localized separately, via LLM translation (see
    the _translate_indicator_options tests below)."""
    state = _seeded_state(
        locale="de",
        pending_tool_call={
            "id": "call_1",
            "name": "resolve_countries_in_question",
            "arguments": {"mentions": ["Kongo"]},
        },
    )
    content = {
        "mentions": [
            {
                "confident": False,
                "candidates": [
                    {"code": "COD", "name": "Congo, Dem. Rep.", "method": "fuzzy"},
                    {"code": "COG", "name": "Congo, Rep.", "method": "fuzzy"},
                ],
            }
        ]
    }

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"resolve_countries_in_question": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    labels = {
        opt["value"]: opt["label"] for opt in result["pending_tool_call"]["arguments"]["options"]
    }
    assert labels["COD"] == "Kongo-Kinshasa"
    assert labels["COG"] == "Kongo-Brazzaville"


def _indicator_clarify_state(locale):
    return _seeded_state(
        locale=locale,
        pending_tool_call={
            "id": "call_1",
            "name": "resolve_indicators_in_question",
            "arguments": {"mentions": ["pauvreté"]},
        },
    )


def _indicator_clarify_content():
    return {
        "mentions": [
            {
                "confident": False,
                "low_confidence": True,
                "candidates": [
                    {
                        "code": "SI.POV.GINI",
                        "name": "Gini index",
                        "method": "semantic",
                        "description": "Measures income inequality.",
                    }
                ],
            }
        ]
    }


@pytest.mark.asyncio
async def test_execute_tool_translates_indicator_clarify_labels_for_non_english_locale():
    state = _indicator_clarify_state("fr")
    content = _indicator_clarify_content()

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    translated = TranslatedIndicatorOptions(
        candidates=[
            TranslatedIndicatorCandidate(
                code="SI.POV.GINI",
                name="Indice de Gini",
                description="Mesure l'inégalité des revenus.",
            )
        ]
    )
    loaded_prompt = LoadedPrompt(
        name="translate_indicator_options", version="1.0.0", template="{locale}||{candidates}"
    )

    with (
        patch.dict(
            "src.agents.tools_registry.TOOL_DISPATCH",
            {"resolve_indicators_in_question": _fake_tool},
        ),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=loaded_prompt)),
        patch(
            "src.tools.llm.complete",
            AsyncMock(
                return_value=LLMCompletion(
                    parsed=translated, model_version="mock", token_usage={"total_tokens": 12}
                )
            ),
        ) as mock_complete,
    ):
        result = await orchestrator.execute_tool(state)

    option = result["pending_tool_call"]["arguments"]["options"][0]
    assert option["label"] == "Indice de Gini"
    assert option["description"] == "Mesure l'inégalité des revenus."
    assert result["token_usage"]["clarification_translation"] == 12
    # Display-only translation spent 11.5s at the default effort (ADR 300).
    assert mock_complete.call_args.kwargs["reasoning_effort"] == "minimal"


@pytest.mark.asyncio
async def test_execute_tool_skips_translation_when_locale_is_english_or_unset():
    content = _indicator_clarify_content()

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    complete_mock = AsyncMock()
    for locale in ("en", None):
        with (
            patch.dict(
                "src.agents.tools_registry.TOOL_DISPATCH",
                {"resolve_indicators_in_question": _fake_tool},
            ),
            patch("src.tools.llm.complete", complete_mock),
        ):
            result = await orchestrator.execute_tool(_indicator_clarify_state(locale))

        option = result["pending_tool_call"]["arguments"]["options"][0]
        assert option["label"] == "Gini index"
        assert "clarification_translation" not in result["token_usage"]
    complete_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_execute_tool_falls_back_to_english_when_translation_times_out():
    state = _indicator_clarify_state("fr")
    content = _indicator_clarify_content()

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    loaded_prompt = LoadedPrompt(
        name="translate_indicator_options", version="1.0.0", template="{locale}||{candidates}"
    )
    session = MagicMock()

    with (
        patch.dict(
            "src.agents.tools_registry.TOOL_DISPATCH",
            {"resolve_indicators_in_question": _fake_tool},
        ),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=loaded_prompt)),
        patch("src.tools.llm.complete", AsyncMock(side_effect=TimeoutError("unreachable"))),
        _patched_session_factory(orchestrator, session),
    ):
        result = await orchestrator.execute_tool(state)

    option = result["pending_tool_call"]["arguments"]["options"][0]
    assert option["label"] == "Gini index"
    assert option["description"] == "Measures income inequality."
    assert "clarification_translation" not in result["token_usage"]


@pytest.mark.asyncio
async def test_execute_tool_does_not_force_clarify_when_confident():
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "resolve_indicators_in_question",
            "arguments": {"mentions": ["CO2 emissions"]},
        }
    )
    content = {
        "mentions": [
            {
                "confident": True,
                "low_confidence": False,
                "candidates": [{"code": "EN.GHG.CO2.MT.CE.AR5", "name": "CO2", "method": "exact"}],
            }
        ]
    }

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"resolve_indicators_in_question": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None
    assert result["messages"][-1]["role"] == "tool"


@pytest.mark.asyncio
async def test_execute_tool_does_not_force_clarify_for_unrelated_tools():
    """Only the two resolve_* tools are gated — fetch_*/run_analysis/etc.
    never trigger this, regardless of their own content shape."""
    state = _seeded_state(
        pending_tool_call={"id": "call_1", "name": "list_regions", "arguments": {}}
    )
    fake_regions = []

    with patch("src.agents.tools_registry.regions.available_regions", return_value=fake_regions):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None


# --- routing -------------------------------------------------------


def test_route_after_agent_step_execute_tool():
    pending = {"id": "1", "name": "fetch_indicator_data", "arguments": {}}
    state = _base_state(pending_tool_call=pending)
    assert orchestrator.route_after_agent_step(state) == "execute_tool"


def test_route_after_agent_step_ask_user_to_clarify():
    pending = {"id": "1", "name": "ask_user_to_clarify", "arguments": {}}
    state = _base_state(pending_tool_call=pending)
    assert orchestrator.route_after_agent_step(state) == "ask_user_to_clarify"


def test_route_after_agent_step_verify_when_no_pending():
    assert orchestrator.rota_da_submissao(_base_state(pending_tool_call=None)) == "verify"


def test_route_after_execute_tool_goes_to_agent_step_by_default():
    assert (
        orchestrator.route_after_execute_tool(_base_state(pending_tool_call=None)) == "agent_step"
    )


def test_route_after_execute_tool_goes_to_clarify_when_forced():
    pending = {"id": "1-forced-clarify", "name": "ask_user_to_clarify", "arguments": {}}
    state = _base_state(pending_tool_call=pending)
    assert orchestrator.route_after_execute_tool(state) == "ask_user_to_clarify"


# --- ask_user_to_clarify -------------------------------------------------------


def _clarify_state() -> dict:
    return _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "ask_user_to_clarify",
            "arguments": {
                "clarification_type": "indicator_ambiguous",
                "options": [{"value": "EN.ATM.CO2E.PC", "label": "CO2 per capita"}],
            },
        }
    )


@pytest.mark.asyncio
async def test_ask_user_to_clarify_resumes_with_chosen_value():
    session = MagicMock()
    with (
        _patched_session_factory(clarification, session),
        patch("src.agents.orchestrator.interrupt", return_value="EN.ATM.CO2E.PC"),
    ):
        result = await orchestrator.ask_user_to_clarify(_clarify_state())

    assert result["pending_tool_call"] is None
    content = json.loads(result["messages"][-1]["content"])
    # O `tool_call_id` vai dentro do conteúdo só nos resultados ENDEREÇÁVEIS
    # (ADR 233, estreitado pela 245): uma clarificação não é um deles — ninguém
    # a aponta com um `source_tool_call_id`, e mostrar a morada é um convite a
    # colá-la onde não pertence.
    assert content == {"chosen_value": "EN.ATM.CO2E.PC"}


@pytest.mark.asyncio
async def test_ask_user_to_clarify_declined_reports_back_without_raising():
    session = MagicMock()
    with (
        _patched_session_factory(clarification, session),
        patch("src.agents.orchestrator.interrupt", return_value=NONE_OF_THESE_VALUE),
    ):
        result = await orchestrator.ask_user_to_clarify(_clarify_state())

    content = json.loads(result["messages"][-1]["content"])
    assert content["declined"] is True


@pytest.mark.asyncio
async def test_ask_user_to_clarify_degrades_gracefully_on_value_outside_offered_set():
    """Regression: resume is API-exposed input (any client with a valid
    key), not something the UI can guarantee is well-formed — an
    unrecognized value used to raise a bare ValueError and crash the
    request; it must degrade like a declined clarification instead."""
    session = MagicMock()
    with (
        _patched_session_factory(clarification, session),
        patch("src.agents.orchestrator.interrupt", return_value="NOT_OFFERED"),
    ):
        result = await orchestrator.ask_user_to_clarify(_clarify_state())

    content = json.loads(result["messages"][-1]["content"])
    assert content["declined"] is True
    assert result["pending_tool_call"] is None


# --- fetch_indicator_survey cap ----------------------------------------


def _survey_result(country_code: str) -> dict:
    return {
        "country_code": country_code,
        "values": {"SP.DYN.LE00.IN": 81.5},
        "coverage_ratio": 1.0,
        "cache_hit": False,
        "data_snapshot_ids": {"SP.DYN.LE00.IN": f"snap-{country_code}"},
    }


def _buscas(*ids: str) -> list[dict]:
    """As mensagens de um turno cujas chamadas à busca do corpus são `ids`."""
    return [
        {"role": "system", "content": "seeded"},
        {
            "role": "assistant",
            "tool_calls": [{"id": i, "function": {"name": "search_esg_documents"}} for i in ids],
        },
    ]


def _state_with_surveys(codes: list[str], **overrides) -> dict:
    # Os levantamentos DESTE turno (ADR 442): o tecto conta-os nas mensagens.
    chamadas = {
        "role": "assistant",
        "tool_calls": [
            {
                "id": f"call_{c}",
                "type": "function",
                "function": {
                    "name": "fetch_indicator_survey",
                    "arguments": json.dumps({"country_code": c}),
                },
            }
            for c in codes
        ],
    }
    return _seeded_state(
        messages=[{"role": "system", "content": "seeded"}, chamadas],
        tool_call_results={f"call_{c}": _survey_result(c) for c in codes},
        tool_call_signatures={
            f'fetch_indicator_survey:{{"country_code": "{c}"}}': f"call_{c}" for c in codes
        },
        **overrides,
    )


@pytest.mark.asyncio
async def test_execute_tool_forces_clarify_once_the_survey_cap_is_reached():
    """A whole-group question ("every indicator for every EU member")
    makes the agent iterate country by country — intercepted BEFORE the
    4th survey runs, so it never spends another ~80 API calls."""
    state = _state_with_surveys(
        ["PRT", "ESP", "FRA"],
        pending_tool_call={
            "id": "call_4",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "DEU"},
        },
    )

    async def _fake_tool(arguments, tool_state):
        raise AssertionError("the survey must never run once the cap is reached")

    session = MagicMock()
    with (
        patch.dict(
            "src.agents.tools_registry.TOOL_DISPATCH", {"fetch_indicator_survey": _fake_tool}
        ),
        _patched_session_factory(orchestrator, session),
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"]["name"] == "ask_user_to_clarify"
    assert result["pending_tool_call"]["arguments"]["clarification_type"] == "topic_broad"
    offered = [o["value"] for o in result["pending_tool_call"]["arguments"]["options"]]
    assert offered == ["PRT", "ESP", "FRA"]  # the countries already surveyed, never DEU
    content = json.loads(result["messages"][-2]["content"])
    assert content["error"] == "too_many_surveys"


@pytest.mark.asyncio
async def test_execute_tool_runs_the_survey_while_under_the_cap():
    state = _state_with_surveys(
        ["PRT", "ESP"],
        pending_tool_call={
            "id": "call_3",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "FRA"},
        },
    )

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=_survey_result("FRA"), state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"fetch_indicator_survey": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None  # ran normally, no clarification forced
    assert result["tool_call_results"]["call_3"]["country_code"] == "FRA"


@pytest.mark.asyncio
async def test_execute_tool_blocks_the_very_first_survey_when_a_whole_region_is_in_play():
    """The 4-country problem: waiting for the count-based cap meant
    running 3 surveys (~240 API calls) and only then asking the user to
    pick one of them. A region membership result bigger than the cap is
    an upfront signal — intercepted before ANY survey runs."""
    state = _seeded_state(
        tool_call_results={
            "call_1": {
                "region_code": "EU",
                "members": {"PRT": "Portugal", "ESP": "Spain", "FRA": "France", "DEU": "Germany"},
                "count": 4,
            }
        },
        pending_tool_call={
            "id": "call_2",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "PRT"},
        },
    )

    async def _fake_tool(arguments, tool_state):
        raise AssertionError("no survey may run when a whole region is in play")

    session = MagicMock()
    with (
        patch.dict(
            "src.agents.tools_registry.TOOL_DISPATCH", {"fetch_indicator_survey": _fake_tool}
        ),
        _patched_session_factory(orchestrator, session),
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"]["name"] == "ask_user_to_clarify"
    offered = [o["value"] for o in result["pending_tool_call"]["arguments"]["options"]]
    # Nothing surveyed yet, so the region's own members are offered instead.
    assert offered == ["PRT", "ESP", "FRA", "DEU"]


@pytest.mark.asyncio
async def test_execute_tool_allows_a_survey_when_only_a_few_countries_are_in_play():
    """ "Compare the indicator coverage of these three countries" is a
    legitimate question — neither signal exceeds the cap, so it runs."""
    state = _seeded_state(
        tool_call_results={
            "call_1": {
                "region_code": "EU",
                "members": {"PRT": "Portugal", "ESP": "Spain"},
                "count": 2,
            }
        },
        pending_tool_call={
            "id": "call_2",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "PRT"},
        },
    )

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=_survey_result("PRT"), state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"fetch_indicator_survey": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None
    assert result["tool_call_results"]["call_2"]["country_code"] == "PRT"


@pytest.mark.asyncio
async def test_execute_tool_blocks_the_first_survey_when_many_countries_resolved_by_name():
    """Same upfront interception via the other signal: countries named
    explicitly rather than through a region."""
    state = _seeded_state(
        tool_call_results={
            "call_1": {
                "mentions": [
                    {"confident": True, "candidates": [{"code": c, "name": c, "method": "exact"}]}
                    for c in ("PRT", "ESP", "FRA", "DEU")
                ]
            }
        },
        pending_tool_call={
            "id": "call_2",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "PRT"},
        },
    )

    async def _fake_tool(arguments, tool_state):
        raise AssertionError("no survey may run when many countries were resolved")

    session = MagicMock()
    with (
        patch.dict(
            "src.agents.tools_registry.TOOL_DISPATCH", {"fetch_indicator_survey": _fake_tool}
        ),
        _patched_session_factory(orchestrator, session),
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"]["name"] == "ask_user_to_clarify"
    offered = [o["value"] for o in result["pending_tool_call"]["arguments"]["options"]]
    assert offered == ["PRT", "ESP", "FRA", "DEU"]


# --- server-only fields never reach the model --------------------------


@pytest.mark.asyncio
async def test_snapshot_ids_are_stripped_from_the_model_copy_but_kept_in_state():
    """Observed live: asked to "search the database and give me the keys",
    the model recited the snapshot id it had seen in a tool result, as if
    that answered the request. What is never shown cannot be recited —
    and the id is still there for lineage and provenance."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "fetch_indicator_data",
            "arguments": {"indicator_code": "SP.DYN.LE00.IN", "country_codes": ["BRA"]},
        },
        # A guarda do código resolvido corre ANTES do despacho (ADR 218), pelo
        # que nem um mock a contorna — e é o comportamento certo: em produção a
        # tool também recusaria. Este teste é sobre o stripping, não a guarda.
        resolved_indicator_codes=["SP.DYN.LE00.IN"],
    )
    content = {
        "bundles": [
            {"country_code": "BRA", "values": {"2021": 73.0}, "data_snapshot_id": "snap-secret"}
        ],
        "coverage_ratio": 1.0,
    }

    async def _fake_tool(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=content, state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"fetch_indicator_data": _fake_tool}
    ):
        result = await orchestrator.execute_tool(state)

    assert "snap-secret" not in result["messages"][-1]["content"]
    assert result["tool_call_results"]["call_1"]["bundles"][0]["data_snapshot_id"] == "snap-secret"


@pytest.mark.asyncio
async def test_stripping_omits_fields_without_altering_any_value():
    """The model's copy must stay a strict subset: verification compares
    cited numbers against the stored copy, so an altered value there would
    make a genuine citation look wrong."""
    content = {
        "bundles": [{"country_code": "BRA", "values": {"2021": 73.0}, "data_snapshot_id": "s1"}],
        "coverage_ratio": 1.0,
        "data_snapshot_ids": {"X": "s2"},
    }

    stripped = orchestrator._without_server_only_keys(content)

    assert stripped["coverage_ratio"] == 1.0
    assert stripped["bundles"][0]["values"] == {"2021": 73.0}
    assert "data_snapshot_id" not in stripped["bundles"][0]
    assert "data_snapshot_ids" not in stripped


# --- the gate narrows once the user has chosen -------------------------


def _two_option_clarify_state(**overrides) -> dict:
    return _seeded_state(
        resolved_indicator_codes=["EN.ATM.PM25.MC.M3", "EN.H2O.BDYS.ZS", "SI.POV.GINI"],
        pending_tool_call={
            "id": "call_1",
            "name": "ask_user_to_clarify",
            "arguments": {
                "clarification_type": "indicator_ambiguous",
                "options": [
                    {"value": "EN.ATM.PM25.MC.M3", "label": "PM2.5"},
                    {"value": "EN.H2O.BDYS.ZS", "label": "Water bodies"},
                ],
            },
        },
        **overrides,
    )


@pytest.mark.asyncio
async def test_options_the_user_did_not_pick_stop_being_fetchable():
    """Observed live: a question about two ambiguous indicators left six
    codes allowed, of which the user had chosen two — the gate accepted
    any of them. Choosing one option rejects its siblings."""
    session = MagicMock()
    with (
        _patched_session_factory(clarification, session),
        patch("src.agents.orchestrator.interrupt", return_value="EN.ATM.PM25.MC.M3"),
    ):
        result = await orchestrator.ask_user_to_clarify(_two_option_clarify_state())

    assert "EN.H2O.BDYS.ZS" not in result["resolved_indicator_codes"]
    assert "EN.ATM.PM25.MC.M3" in result["resolved_indicator_codes"]
    # Never offered here, so never rejected — a confident resolution from
    # another mention keeps standing.
    assert "SI.POV.GINI" in result["resolved_indicator_codes"]


@pytest.mark.asyncio
async def test_declining_every_option_rejects_all_of_them():
    session = MagicMock()
    with (
        _patched_session_factory(clarification, session),
        patch("src.agents.orchestrator.interrupt", return_value=NONE_OF_THESE_VALUE),
    ):
        result = await orchestrator.ask_user_to_clarify(_two_option_clarify_state())

    assert result["resolved_indicator_codes"] == ["SI.POV.GINI"]


@pytest.mark.asyncio
async def test_a_country_clarification_never_touches_the_indicator_gate():
    """Only indicator codes are gated — a country clarification has no
    business narrowing them."""
    session = MagicMock()
    state = _seeded_state(
        resolved_indicator_codes=["EN.ATM.PM25.MC.M3"],
        pending_tool_call={
            "id": "call_1",
            "name": "ask_user_to_clarify",
            "arguments": {
                "clarification_type": "country_ambiguous",
                "options": [
                    {"value": "COD", "label": "DR Congo"},
                    {"value": "COG", "label": "Congo"},
                ],
            },
        },
    )
    with (
        _patched_session_factory(clarification, session),
        patch("src.agents.orchestrator.interrupt", return_value="COD"),
    ):
        result = await orchestrator.ask_user_to_clarify(state)

    assert result["resolved_indicator_codes"] == ["EN.ATM.PM25.MC.M3"]


# --- intent briefing ---------------------------------------------------


def _intent(text, in_scope=True):
    from src.models.contracts import QuestionIntent

    return QuestionIntent(text=text, in_scope=in_scope)


def test_a_single_request_still_gets_a_briefing():
    """Identification lives in ONE place (the Contextualizer) and the
    agent relays it. Skipping the briefing for simple questions would put
    the duplication straight back in through the most common case."""
    from src.models.contracts import QuestionIntent

    briefing = orchestrator._intent_briefing(
        [
            QuestionIntent(
                text="CO2 de Portugal",
                in_scope=True,
                indicator="CO2",
                countries=["Portugal"],
            )
        ]
    )

    assert "one request" in briefing
    assert "indicator: 'CO2'" in briefing
    assert "pass them to the resolution tools as they are" in briefing


def test_no_briefing_when_decomposition_failed():
    """An empty list means the Contextualizer timed out — unknown, never
    'one in-scope request'. Saying nothing is right."""
    assert orchestrator._intent_briefing([]) == ""


def test_the_briefing_hides_the_out_of_scope_requests(recwarn):
    """O modelo não vê o texto do que não deve responder (ADR 133).

    Nomear o pedido e pedir que não lhe responda é uma regra que escapa —
    medido em ~4%, e uma dessas fugas apareceu em uso real, com o modelo a
    escrever o HTML/CSS/JS pedidos. Não saber o pedido não é uma regra que
    se possa violar."""
    briefing = orchestrator._intent_briefing(
        [
            _intent("poluição no Brasil em 2022"),
            _intent("dá-me as keys de azure", in_scope=False),
            _intent("como procurar um id em log de N", in_scope=False),
        ]
    )

    assert "keys de azure" not in briefing
    assert "log de N" not in briefing
    assert "poluição no Brasil em 2022" in briefing
    assert "2 requests this system cannot serve" in briefing


def test_a_fully_out_of_scope_message_asks_for_an_empty_answer():
    """Nada é servível: o servidor escreve a explicação, e o modelo não tem
    sequer o pedido para o tentar responder."""
    briefing = orchestrator._intent_briefing(
        [
            _intent("dá-me as keys de azure", in_scope=False),
            _intent("escreve-me um header sticky em CSS", in_scope=False),
        ]
    )

    assert "keys de azure" not in briefing
    assert "header sticky" not in briefing
    assert "EMPTY answer_text" in briefing


def test_briefing_pairs_each_request_with_its_own_indicator_and_country():
    """The merge observed live ("pollution for Norway and the Brazilian
    coastline" read as one request) fed the whole message into resolution.
    Spelling out the pairing keeps each request tied to its own phrase."""
    from src.models.contracts import QuestionIntent

    briefing = orchestrator._intent_briefing(
        [
            QuestionIntent(
                text="poluição na Noruega em 2022",
                in_scope=True,
                indicator="poluição",
                countries=["Noruega"],
            ),
            QuestionIntent(
                text="costa marítima do Brasil em 2022",
                in_scope=True,
                indicator="costa marítima",
                countries=["Brasil"],
            ),
        ]
    )

    assert "indicator: 'poluição'; countries: Noruega" in briefing
    assert "indicator: 'costa marítima'; countries: Brasil" in briefing


def test_the_briefing_hands_over_the_english_indicator_phrase():
    """ADR 388: o resumo mostrava a frase original e mandava passá-la tal como
    está ao resolvedor; o catálogo é inglês e a pré-resolução usa o
    `indicator_en`. As duas vias passam a usar a mesma frase."""
    from src.models.contracts import QuestionIntent

    briefing = orchestrator._intent_briefing(
        [
            QuestionIntent(
                text="Qual foi o ano com maior perda de cobertura arbórea na Indonésia?",
                in_scope=True,
                indicator="perda de cobertura arbórea",
                indicator_en="tree cover loss",
                countries=["Indonesia"],
            )
        ]
    )

    assert "indicator: 'tree cover loss'; countries: Indonesia" in briefing
    assert "perda de cobertura arbórea'" not in briefing


def test_briefing_omits_the_pairing_when_a_request_names_neither():
    """Plenty of requests name no indicator and no country — the pairing
    is optional, not a required shape."""
    from src.models.contracts import QuestionIntent

    briefing = orchestrator._intent_briefing(
        [
            QuestionIntent(text="o que consegues fazer?", in_scope=True),
            QuestionIntent(text="dá-me as keys de azure", in_scope=False),
        ]
    )

    assert "[" not in briefing.split("—")[0]
    assert "o que consegues fazer?" in briefing


# --- coverage retry: a dropped request goes back into the loop ---------


def _coverage_state(**overrides):
    """A turn where the model submitted an answer covering request 1 only."""
    from src.models.contracts import QuestionIntent, RewrittenQuestion

    state = {
        "trace_id": "t",
        "iteration_count": 3,
        "terminal_reason": None,
        "final_answer": "Só respondi a metade.",
        "pending_tool_call": None,
        "coverage_retry_done": False,
        "history_call_results": [],
        "rewritten": RewrittenQuestion(
            standalone_question="…",
            used_history=False,
            confidence=1.0,
            intents=[
                QuestionIntent(
                    text="poluição", in_scope=True, indicator="poluição", countries=["PRT"]
                ),
                QuestionIntent(
                    text="floresta", in_scope=True, indicator="floresta", countries=["BRA"]
                ),
            ],
        ),
        "tool_call_results": {
            "r1": {
                "mentions": [
                    {
                        "phrase": "poluição",
                        "request": 1,
                        "confident": True,
                        "candidates": [{"code": "EN.PM25", "name": "x", "method": "exact"}],
                    }
                ]
            },
            "r2": {
                "mentions": [
                    {
                        "phrase": "floresta",
                        "request": 2,
                        "confident": True,
                        "candidates": [{"code": "AG.FRST", "name": "y", "method": "exact"}],
                    }
                ]
            },
        },
        "messages": [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_fetch",
                        "type": "function",
                        "function": {
                            "name": "fetch_indicator_data",
                            "arguments": json.dumps(
                                {"indicator_code": "EN.PM25", "country_codes": ["PRT"]}
                            ),
                        },
                    }
                ],
            },
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_submit",
                        "type": "function",
                        "function": {"name": "submit_final_answer", "arguments": "{}"},
                    }
                ],
            },
        ],
    }
    state.update(overrides)
    return state


def test_a_submitted_answer_missing_a_request_goes_back_into_the_loop():
    assert orchestrator.rota_da_submissao(_coverage_state()) == "coverage_retry"


def test_an_answer_covering_every_request_goes_straight_to_verify():
    state = _coverage_state()
    state["messages"] = [
        *state["messages"][:1],
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_fetch2",
                    "type": "function",
                    "function": {
                        "name": "fetch_indicator_data",
                        "arguments": json.dumps(
                            {"indicator_code": "AG.FRST", "country_codes": ["BRA"]}
                        ),
                    },
                }
            ],
        },
        state["messages"][1],
    ]
    assert orchestrator.rota_da_submissao(state) == "verify"


def test_coverage_retry_happens_at_most_once():
    assert orchestrator.rota_da_submissao(_coverage_state(coverage_retry_done=True)) == "verify"


def test_a_turn_that_failed_for_another_reason_is_not_retried_for_coverage():
    """cost_budget_exceeded and llm_timeout are not fixable by another pass,
    and their terminal_reason is what report.py renders."""
    state = _coverage_state(terminal_reason="cost_budget_exceeded", final_answer=None)
    assert orchestrator.rota_da_submissao(state) == "verify"


def test_coverage_retry_is_not_attempted_with_no_iterations_left():
    # Contra o ORÇAMENTO e não contra o cap base: desde a ADR 236 o orçamento
    # escala com o número de pedidos, e uma pergunta decomposta tem mais do que
    # `MAX_TOOL_ITERATIONS` por gastar.
    state = _coverage_state()
    state["iteration_count"] = orchestrator._orcamento(state)

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_coverage_retry_rejects_the_submission_as_its_own_tool_result():
    """The model is told through the channel it already reacts to — the
    tool result for its own submit_final_answer call — not through a new
    prompt instruction."""
    result = orchestrator.coverage_retry(_coverage_state())

    message = result["messages"][-1]
    assert message["role"] == "tool"
    assert message["tool_call_id"] == "call_submit"
    content = json.loads(message["content"])
    assert content["error"] == "incomplete_coverage"
    assert [r["request"] for r in content["uncovered_requests"]] == [2]
    assert content["uncovered_requests"][0]["text"] == "floresta"
    assert result["coverage_retry_done"] is True


def test_coverage_retry_keeps_the_partial_answer_as_a_fallback():
    """If the retry runs out of iterations the partial answer is still
    delivered with delivered_with_caveats — the retry can only improve the
    outcome, never replace a real answer with a degraded message."""
    result = orchestrator.coverage_retry(_coverage_state())

    assert result["final_answer"] == "Só respondi a metade."


# --- ADR 44: a mention the user rejected entirely is recorded ----------


def _clarification(*codes):
    from src.agents.clarification import with_decline_option
    from src.models.contracts import ClarificationOption, ClarificationRequest

    return ClarificationRequest(
        type="indicator_ambiguous",
        options=with_decline_option([ClarificationOption(value=c, label=c) for c in codes]),
        trace_id="t",
    )


def _state_with_mention(phrase="tempo hoje", request=2, codes=("EN.LND.LTMP", "EN.CLC.HEAT")):
    return {
        "tool_call_results": {
            "r1": {
                "mentions": [
                    {
                        "phrase": phrase,
                        "request": request,
                        "confident": False,
                        "candidates": [{"code": c, "name": c, "method": "semantic"} for c in codes],
                    }
                ]
            }
        },
        "history_call_results": [],
    }


def test_declining_every_candidate_records_the_mention_as_unmatched():
    """The one point where 'nothing in the catalog matches this' is known
    with certainty rather than estimated from a similarity score."""
    declined = orchestrator._declined_mentions(
        _state_with_mention(), _clarification("EN.LND.LTMP", "EN.CLC.HEAT")
    )

    assert declined == [{"phrase": "tempo hoje", "request": 2}]


def test_choosing_an_option_records_nothing_as_unmatched():
    state = _state_with_mention()
    result = orchestrator._declined_mentions(state, _clarification("EN.LND.LTMP", "EN.CLC.HEAT"))
    # _declined_mentions is only consulted on a decline; the guard that
    # matters is that a country clarification never records anything.
    assert result  # sanity: the indicator case does record

    country = _clarification("PRT")
    country.type = "country_ambiguous"
    assert orchestrator._declined_mentions(state, country) == []


def test_a_mention_whose_candidates_exceed_the_offered_set_is_not_recorded():
    """Only a mention whose WHOLE candidate set was on the table can be
    called rejected — a partial overlap means the user was choosing about
    something else."""
    declined = orchestrator._declined_mentions(
        _state_with_mention(codes=("EN.LND.LTMP", "EN.CLC.HEAT", "EN.OTHER")),
        _clarification("EN.LND.LTMP", "EN.CLC.HEAT"),
    )

    assert declined == []


def test_an_unmatched_request_is_not_retried_for_coverage():
    """Nothing is left to fetch for it — retrying would burn an iteration
    to arrive at the same place."""
    state = _coverage_state()
    state["unmatched_mentions"] = [{"phrase": "floresta", "request": 2}]

    assert orchestrator.rota_da_submissao(state) == "verify"


# --- ADR 77: a failed translation keeps the whole menu in one language --


@pytest.mark.asyncio
async def test_a_failed_translation_puts_the_escape_option_in_english_too():
    """The candidate names fall back to English on a translation failure;
    the decline option follows them, instead of leaving a menu half in one
    language and half in another."""
    mention = {
        "candidates": [{"code": "SI.POV.NAHC", "name": "Poverty headcount", "description": None}]
    }

    with patch.object(
        orchestrator,
        "_translate_indicator_options",
        AsyncMock(return_value=(mention["candidates"], 0, False)),
    ):
        call, _ = await orchestrator._forced_clarification_call(
            "resolve_indicators_in_question", "call_1", mention, "pt", "t"
        )

    assert call.arguments["labels_locale"] == "en"

    request = tools_registry.build_clarification_request(call.arguments, "t", locale="pt")
    assert request.options[-1].label == catalog.get("none_of_these", "en")


@pytest.mark.asyncio
async def test_a_successful_translation_keeps_the_escape_option_in_the_user_locale():
    mention = {
        "candidates": [{"code": "SI.POV.NAHC", "name": "Taxa de pobreza", "description": None}]
    }

    with patch.object(
        orchestrator,
        "_translate_indicator_options",
        AsyncMock(return_value=(mention["candidates"], 12, True)),
    ):
        call, _ = await orchestrator._forced_clarification_call(
            "resolve_indicators_in_question", "call_1", mention, "pt", "t"
        )

    assert call.arguments["labels_locale"] == "pt"

    request = tools_registry.build_clarification_request(call.arguments, "t", locale="pt")
    assert request.options[-1].label == catalog.get("none_of_these", "pt")


# --- ADR 87: the duplicate guard outlived the results it points at -------


def _duplicate_state(**overrides):
    signature = orchestrator._tool_call_signature(
        "fetch_indicator_data", {"indicator_code": "X", "country_codes": ["BRA"]}
    )
    state = {
        "trace_id": "t",
        "thread_id": "th",
        "messages": [],
        "pending_tool_call": {
            "id": "call_2",
            "name": "fetch_indicator_data",
            "arguments": {"indicator_code": "X", "country_codes": ["BRA"]},
        },
        "tool_call_signatures": {signature: "call_1"},
        "tool_call_results": {},
        "history_call_results": [{"call_1": {"bundles": [{"country_code": "BRA"}]}}],
        "token_usage": {},
        "prompt_versions": {},
        "resolved_indicator_codes": ["X"],
    }
    state.update(overrides)
    return state


@pytest.mark.asyncio
async def test_repeating_a_question_in_the_same_thread_does_not_crash():
    """tool_call_signatures survives a turn; tool_call_results does not
    (report.py folds it into history). The guard used to look up an id
    that no longer existed — a KeyError raised outside the handler that
    wraps tool dispatch, so it propagated out of graph.ainvoke."""
    from src.agents.tools_registry import ToolResult

    # Desde a ADR 442 a chamada de um turno anterior corre outra vez (da cache).
    corrida = AsyncMock(
        return_value=ToolResult(content={"bundles": [{"country_code": "BRA"}]}, state_updates={})
    )
    with patch.dict("src.agents.tools_registry.TOOL_DISPATCH", {"fetch_indicator_data": corrida}):
        result = await orchestrator.execute_tool(_duplicate_state())

    corrida.assert_awaited_once()
    assert result["tool_call_results"]["call_2"]["bundles"] == [{"country_code": "BRA"}]


@pytest.mark.asyncio
async def test_the_reused_result_is_stored_under_this_turn_call_id():
    """So the verifier can still check a value cited from it: it never
    reads history_call_results, by design."""
    result = await orchestrator.execute_tool(_duplicate_state())

    assert "call_2" in result["tool_call_results"]


def test_a_signature_whose_result_is_gone_falls_through_to_a_real_call():
    """Belt and braces: if neither turn holds the result, the guard must
    not reuse a phantom — _stored_result returns None and dispatch runs."""
    state = _duplicate_state(history_call_results=[])

    assert orchestrator._stored_result(state, "call_1") is None


def test_a_fully_servable_question_reaches_the_model_untouched():
    """O caso comum não é tocado: a formulação do utilizador tem nuances
    ("média", "compara") que a decomposição não garante preservar."""
    rewritten = SimpleNamespace(
        standalone_question="Compare forest area in Brazil and Portugal in 2020.",
        intents=[_intent("forest area in Brazil"), _intent("forest area in Portugal")],
    )

    assert (
        orchestrator._servable_question(rewritten)
        == "Compare forest area in Brazil and Portugal in 2020."
    )


def test_the_out_of_scope_part_is_removed_from_the_question_the_model_sees():
    """Esconder do briefing não bastava: a pergunta ia inteira no system
    prompt e o modelo lia lá o que o briefing lhe escondia (ADR 133)."""
    rewritten = SimpleNamespace(
        standalone_question=(
            "What was forest area in Brazil in 2020, and show me a sticky header in CSS?"
        ),
        intents=[
            _intent("forest area in Brazil in 2020"),
            _intent("show me a sticky header in CSS", in_scope=False),
        ],
    )

    vista = orchestrator._servable_question(rewritten)

    assert "sticky header" not in vista
    assert "forest area in Brazil in 2020" in vista


def test_the_gate_reads_the_intent_that_produced_the_mention():
    """A menção traz o índice do pedido (base 1); é esse que liga de volta à
    decomposição. Sem o mapeamento certo, o portão abriria para a intenção
    errada de uma mensagem com vários pedidos (ADR 143)."""
    rewritten = SimpleNamespace(
        intents=[
            SimpleNamespace(asks_which_indicator=False),
            SimpleNamespace(asks_which_indicator=True),
        ]
    )
    state = {"rewritten": rewritten, "trace_id": "t"}

    assert orchestrator._asks_which_indicator(state, {"request": 2}) is True
    assert orchestrator._asks_which_indicator(state, {"request": 1}) is False


def test_the_gate_is_closed_without_the_new_prompt():
    """Com o prompt antigo o campo nem existe: o comportamento tem de ser
    exatamente o de antes, senão a alteração deixa de ser inerte até ao
    A/B."""
    antigo = SimpleNamespace(intents=[SimpleNamespace(in_scope=True)])
    state = {"rewritten": antigo, "trace_id": "t"}

    assert orchestrator._asks_which_indicator(state, {"request": 1}) is False


def test_without_an_index_a_single_request_owns_the_mention():
    """ADR 385, HM2-07: o modelo resolveu ["poverty indicators"] sem `request`
    e o menu circular saía. Com um pedido só, a menção é dele; com vários,
    continua fechado."""
    um = SimpleNamespace(intents=[SimpleNamespace(asks_which_indicator=True)])
    assert orchestrator._asks_which_indicator({"rewritten": um}, {}) is True
    dois = SimpleNamespace(
        intents=[
            SimpleNamespace(asks_which_indicator=True),
            SimpleNamespace(asks_which_indicator=True),
        ]
    )
    assert orchestrator._asks_which_indicator({"rewritten": dois}, {}) is False


def test_a_mention_without_a_request_index_never_opens_the_gate():
    state = {"rewritten": SimpleNamespace(intents=[]), "trace_id": "t"}

    assert orchestrator._asks_which_indicator(state, {}) is False
    assert orchestrator._asks_which_indicator(state, {"request": 99}) is False


@pytest.mark.asyncio
async def test_cited_collections_become_citations_the_verifier_can_resolve(mock_agent_llm):
    """A superfície nova não precisa de caminho novo a jusante: uma coleção entra
    na mesma lista, com o nome da coleção em `field` (ADR 180)."""
    mock_agent_llm.queue_tool_call(
        "submit_final_answer",
        {
            "answer_text": "Consigo analisar: {l1}.",
            "cited_values": [],
            "cited_collections": [
                {"placeholder": "l1", "collection": "regions", "source_tool_call_id": "call_r"}
            ],
        },
        call_id="call_final",
    )

    result = await orchestrator.agent_step(_seeded_state())

    assert result["cited_values"] == [
        {"placeholder": "l1", "value": 0, "field": "regions", "source_tool_call_id": "call_r"}
    ]


@pytest.mark.asyncio
async def test_a_collection_without_a_placeholder_is_dropped(mock_agent_llm):
    """Uma entrada incompleta não vira citação: sem marcador não há onde a pôr."""
    mock_agent_llm.queue_tool_call(
        "submit_final_answer",
        {
            "answer_text": "Consigo analisar muitos grupos.",
            "cited_values": [],
            "cited_collections": [{"collection": "regions"}, {"placeholder": "l1"}],
        },
        call_id="call_final",
    )

    result = await orchestrator.agent_step(_seeded_state())

    assert result["cited_values"] == []


@pytest.mark.asyncio
async def test_a_declined_country_clarification_records_the_unmatched_phrase():
    """Medido pelo arnês (ADR 182): "What is the Gini index of Wakanda?" foi
    respondido corretamente — "I cannot find a country called Wakanda" — e o
    `unmatched_mentions` ficou VAZIO, porque a derivação só tratava indicadores.
    É esse campo que a triagem lê para saber o que o sistema não sabe nomear."""
    from src.models.contracts import ClarificationOption, ClarificationRequest

    clarification = ClarificationRequest(
        type="country_ambiguous",
        trace_id="trace-1",
        question="Qual destes países?",
        options=[
            ClarificationOption(value="CAN", label="Canada"),
            ClarificationOption(value="CMR", label="Cameroon"),
            ClarificationOption(value="none_of_these", label="Nenhum"),
        ],
    )
    state = _base_state()
    state["tool_call_results"] = {
        "call_1": {
            "mentions": [
                {
                    "phrase": "Wakanda",
                    "request": 1,
                    "candidates": [{"code": "CAN"}, {"code": "CMR"}],
                }
            ]
        }
    }

    declinadas = orchestrator._declined_mentions(state, clarification)

    assert declinadas == [{"phrase": "Wakanda", "request": 1}]


@pytest.mark.asyncio
async def test_an_indicator_mention_is_not_recorded_by_a_country_clarification():
    """Sem contaminação entre os dois tipos: a correspondência é por CONJUNTO de
    códigos, e os candidatos de um indicador nunca são subconjunto das opções de
    país."""
    from src.models.contracts import ClarificationOption, ClarificationRequest

    clarification = ClarificationRequest(
        type="country_ambiguous",
        trace_id="trace-1",
        question="Qual destes países?",
        options=[ClarificationOption(value="CAN", label="Canada")],
    )
    state = _base_state()
    state["tool_call_results"] = {
        "call_1": {
            "mentions": [
                {"phrase": "pobreza", "request": 1, "candidates": [{"code": "SI.POV.NAHC"}]}
            ]
        }
    }

    assert orchestrator._declined_mentions(state, clarification) == []


def test_a_phrase_the_user_already_declined_is_not_offered_again():
    """Medido pelo arnês (ADR 182): uma pergunta de metadados fez DEZENOVE
    chamadas de ferramenta — resolver, clarificar, recusar, resolver outra vez —
    até esgotar o limite de passos. Dizer ao modelo "não repitas as mesmas
    opções" não basta: ele repete a RESOLUÇÃO, e o portão é forçado antes de ele
    decidir nada."""
    content = {
        "mentions": [
            {"phrase": "perda de cobertura arbórea", "confident": False, "candidates": []},
            {"phrase": "outra coisa", "confident": False, "candidates": []},
        ]
    }

    # Sem recusas, a primeira é oferecida.
    assert orchestrator._first_unconfident_mention(content, state={})["phrase"] == (
        "perda de cobertura arbórea"
    )

    # Com a primeira já recusada, passa à seguinte.
    estado = {"unmatched_mentions": [{"phrase": "Perda de Cobertura Arbórea ", "request": 1}]}
    assert orchestrator._first_unconfident_mention(content, state=estado)["phrase"] == "outra coisa"

    # Todas recusadas: não há nada a oferecer, e o modelo segue sem clarificação.
    estado = {
        "unmatched_mentions": [{"phrase": "perda de cobertura arbórea"}, {"phrase": "outra coisa"}]
    }
    assert orchestrator._first_unconfident_mention(content, state=estado) is None


# --- a busca ao corpus que volta vazia não se repete para sempre (ADR 184) ---


@pytest.mark.asyncio
async def test_a_third_fruitless_corpus_search_is_intercepted_before_dispatch():
    """Observado ao vivo: NOVE buscas num turno para um país que o corpus não
    cobre, cada uma com uma query diferente — por isso o caminho de chamadas
    duplicadas nunca disparou — até estourar o MAX_TOOL_ITERATIONS e o turno
    sair `degraded`. O Knowledge Mode avaliava True nesse mesmo estado: o
    terceiro regime estava pronto e o turno nunca chegou lá."""
    state = _seeded_state(
        tool_call_results={
            "call_1": {"query": "a", "excerpt_count": 0, "low_context": True, "excerpts": []},
            "call_2": {"query": "b", "excerpt_count": 0, "low_context": True, "excerpts": []},
        },
        messages=_buscas("call_1", "call_2"),
        pending_tool_call={
            "id": "call_3",
            "name": "search_esg_documents",
            "arguments": {"query": "outra formulação qualquer", "countries": ["PRT"]},
        },
    )

    async def _fake_tool(arguments, tool_state):
        raise AssertionError("a busca não pode correr depois de o corpus se esgotar")

    session = MagicMock()
    with (
        patch.dict("src.agents.tools_registry.TOOL_DISPATCH", {"search_esg_documents": _fake_tool}),
        _patched_session_factory(orchestrator, session),
    ):
        result = await orchestrator.execute_tool(state)

    content = json.loads(result["messages"][-1]["content"])
    assert content["error"] == "corpus_does_not_cover_this"
    # O que faltava não era uma query melhor: era ser mandado PARAR.
    assert "Do NOT search again" in content["message"]


@pytest.mark.asyncio
async def test_a_second_corpus_search_still_runs_one_per_country_is_legitimate():
    """O prompt pede uma busca POR PAÍS: uma pergunta de dois países precisa de
    duas. O travão é para a terceira, que é reformulação e não cobertura."""
    state = _seeded_state(
        tool_call_results={
            "call_1": {"query": "a", "excerpt_count": 0, "low_context": True, "excerpts": []},
        },
        messages=_buscas("call_1"),
        pending_tool_call={
            "id": "call_2",
            "name": "search_esg_documents",
            "arguments": {"query": "o outro país", "countries": ["ESP"]},
        },
    )
    correu = False

    async def _fake_tool(arguments, tool_state):
        nonlocal correu
        correu = True
        return ToolResult(content={"query": "o outro país", "excerpt_count": 0, "excerpts": []})

    session = MagicMock()
    with (
        patch.dict("src.agents.tools_registry.TOOL_DISPATCH", {"search_esg_documents": _fake_tool}),
        _patched_session_factory(orchestrator, session),
    ):
        await orchestrator.execute_tool(state)

    assert correu is True


@pytest.mark.asyncio
async def test_searches_that_retrieve_nothing_at_all_also_count_as_fruitless():
    """Medido para a pergunta que abriu a ADR 184: filtrado a Portugal, TODAS as
    formulações recuperam ZERO candidatos — e zero candidatos não leva
    `low_context`, que é por desenho o sinal de "havia candidatos e não
    servem". Contar só `low_context` deixava este travão cego ao caso exacto
    que o motivou."""
    state = _seeded_state(
        tool_call_results={
            "call_1": {"query": "a", "excerpt_count": 0, "excerpts": []},
            "call_2": {"query": "b", "excerpt_count": 0, "excerpts": []},
        },
        messages=_buscas("call_1", "call_2"),
        pending_tool_call={
            "id": "call_3",
            "name": "search_esg_documents",
            "arguments": {"query": "mais uma formulação", "countries": ["PRT"]},
        },
    )

    async def _fake_tool(arguments, tool_state):
        raise AssertionError("a busca não pode correr depois de o corpus se esgotar")

    session = MagicMock()
    with (
        patch.dict("src.agents.tools_registry.TOOL_DISPATCH", {"search_esg_documents": _fake_tool}),
        _patched_session_factory(orchestrator, session),
    ):
        result = await orchestrator.execute_tool(state)

    assert json.loads(result["messages"][-1]["content"])["error"] == "corpus_does_not_cover_this"


def test_a_search_that_found_something_is_never_counted_as_fruitless():
    """O travão não pode disparar num turno em que o corpus respondeu: seria
    cortar a busca ao segundo país de uma pergunta de dois."""
    state = _seeded_state(
        tool_call_results={
            "call_1": {"query": "a", "excerpt_count": 3, "excerpts": [{}, {}, {}]},
            "call_2": {"query": "b", "excerpt_count": 2, "excerpts": [{}, {}]},
            # Não é uma busca: não tem `excerpt_count`.
            "call_3": {"bundles": [], "indicator_code": "X"},
        },
        messages=_buscas("call_1", "call_2", "call_3"),
    )

    assert orchestrator._fruitless_corpus_searches(state) == 0


def test_fruitless_searches_from_an_earlier_turn_do_not_block_this_one():
    """`tool_call_results` carrega a conversa inteira e `messages` é reposto a
    cada turno — a mesma distinção que o `tool_failures` documenta. Sem ela, duas
    buscas vazias no turno 1 intercetavam a PRIMEIRA busca do turno 2, numa
    pergunta que o corpus pode muito bem cobrir."""
    state = _seeded_state(
        tool_call_results={
            "antiga_1": {"query": "a", "excerpt_count": 0, "low_context": True, "excerpts": []},
            "antiga_2": {"query": "b", "excerpt_count": 0, "low_context": True, "excerpts": []},
        },
        # Este turno ainda não procurou nada.
        messages=_buscas(),
    )

    assert orchestrator._fruitless_corpus_searches(state) == 0


# --- uma quantidade calculada que ninguém calculou (ADR 196) ---


def _submetida(cited: list[dict], resultados: dict) -> dict:
    return _seeded_state(
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [{"id": "call_sub", "function": {"name": "submit_final_answer"}}],
            },
        ],
        pending_tool_call=None,
        final_answer="A diferença é de {v1} pontos percentuais.",
        cited_values=cited,
        tool_call_results=resultados,
        iteration_count=3,
    )


def test_a_computed_citation_with_a_calculation_present_goes_to_verify():
    """Com um cálculo no turno não há nada a exigir — a ADR 194 trata a morada."""
    state = _submetida(
        [{"placeholder": "v1", "value": 21.5, "kind": "computed", "source_tool_call_id": "call_c"}],
        # O dump completo de um AnalysisResult: é essa a forma que o
        # `value_refs` sabe endereçar (ADR 103).
        {
            "call_c": {
                "code": "result = 81.6 - 60.1",
                "output": 21.5,
                "stdout": "",
                "error": None,
                "method_description": "",
                "formula": "ZAF - POL",
                "formula_with_values": "81.6 - 60.1",
            }
        },
    )

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_a_measured_citation_is_never_sent_back():
    state = _submetida(
        [{"placeholder": "v1", "value": 60.1, "kind": "measured", "source_tool_call_id": "call_f"}],
        {"call_f": {"bundles": [{"country_code": "POL", "values": {"2023": 60.1}}]}},
    )

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_the_calculation_is_demanded_at_most_once():
    """Uma recusa só por turno: a segunda deixaria o modelo em ciclo contra uma
    exigência que ele já mostrou não conseguir cumprir."""
    state = _submetida(
        [{"placeholder": "v1", "value": 60.1, "kind": "computed", "source_tool_call_id": "call_f"}],
        {"call_f": {"bundles": [{"country_code": "POL", "values": {"2023": 60.1}}]}},
    )
    state["calculation_retry_done"] = True

    assert orchestrator.rota_da_submissao(state) == "verify"


def _submetida_sem_busca(**overrides) -> dict:
    base = _seeded_state(
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [{"id": "call_sub", "function": {"name": "submit_final_answer"}}],
            },
        ],
        pending_tool_call=None,
        final_answer="As medidas que fazem sentido são A, B e C.",
        unsupported_parts=["as medidas listadas vêm do meu conhecimento"],
        cited_values=[],
        tool_call_results={},
        iteration_count=3,
    )
    base.update(overrides)
    return base


def test_an_own_knowledge_answer_that_never_searched_is_sent_back():
    """Medido no I-06: o modelo respondia de cabeça própria sem uma única busca e
    o turno saía com zero documentos, quando o corpus tem o relatório do
    Vietname. Não ter procurado não é o mesmo que ter procurado e não haver."""
    state = _submetida_sem_busca()

    assert orchestrator.rota_da_submissao(state) == "search_retry"

    depois = orchestrator.search_retry(state)
    conteudo = json.loads(depois["messages"][-1]["content"])
    assert conteudo["error"] == "answered_without_searching"
    assert "not having looked is not the same" in conteudo["message"]
    assert depois["final_answer"] == "As medidas que fazem sentido são A, B e C."


def test_an_answer_that_did_search_is_never_sent_back():
    """Procurou e não encontrou é uma resposta honesta, e é aceite."""
    state = _submetida_sem_busca(
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_s", "function": {"name": "search_esg_documents"}},
                    {"id": "call_sub", "function": {"name": "submit_final_answer"}},
                ],
            },
        ],
        tool_call_results={"call_s": {"query": "q", "excerpt_count": 0, "excerpts": []}},
    )

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_an_answer_with_no_unsupported_claims_is_never_sent_back():
    """Uma resposta cujos factos todos vêm de ferramentas não precisa do corpus."""
    state = _submetida_sem_busca(unsupported_parts=[])

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_the_search_is_demanded_at_most_once():
    state = _submetida_sem_busca(search_retry_done=True)

    assert orchestrator.rota_da_submissao(state) == "verify"


# --- um marcador que ninguém preenche (ADR 204) ---


# Um resultado que as citações dos testes podem ENDEREÇAR de verdade: desde a
# ADR 211 o guarda pergunta ao `verifier.will_resolve` se o servidor consegue
# preencher o marcador, em vez de ler uma flag que ainda não existe.
_RESULTADO_ENDERECAVEL = {
    "call_f": {
        "indicator_code": "EG.ELC.COAL.ZS",
        "bundles": [
            {
                "indicator_code": "EG.ELC.COAL.ZS",
                "country_code": "POL",
                # DOIS anos de propósito: com um valor só, qualquer citação
                # resolve para ele (ADR 107), e não haveria órfão possível.
                "values": {"2022": 19.8, "2023": 21.5},
            }
        ],
    }
}


def _submetida_com_orfao(answer: str, cited: list[dict]) -> dict:
    return _seeded_state(
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [{"id": "call_sub", "function": {"name": "submit_final_answer"}}],
            },
        ],
        pending_tool_call=None,
        final_answer=answer,
        cited_values=cited,
        tool_call_results=_RESULTADO_ENDERECAVEL,
        iteration_count=3,
    )


def _citacao(placeholder: str, **extra) -> dict:
    """Uma citação com a morada COMPLETA, que resolve contra `_RESULTADO_ENDERECAVEL`."""
    return {
        "placeholder": placeholder,
        "value": 21.5,
        "source_tool_call_id": "call_f",
        "country_code": "POL",
        "year": "2023",
        **extra,
    }


def test_a_placeholder_nobody_cites_is_sent_back():
    """Medido: é a causa de TODAS as falhas residuais do D-06 e do M-07 — os
    números certos e o turno em `delivered_with_caveats` porque o modelo
    escrevia "(ano {v3})" e não citava o ano."""
    state = _submetida_com_orfao(
        "A diferença é de {v1} pontos, no ano {v3}.",
        [_citacao("v1")],
    )

    assert orchestrator.rota_da_submissao(state) == "placeholder_retry"

    depois = orchestrator.placeholder_retry(state)
    conteudo = json.loads(depois["messages"][-1]["content"])
    assert conteudo["error"] == "placeholder_without_a_citation"
    assert "{v3}" in conteudo["message"]
    assert "{vN:year}" in conteudo["message"]  # ADR 395: o ano entra como parte


def test_every_placeholder_cited_goes_straight_to_verify():
    state = _submetida_com_orfao(
        "A diferença é de {v1} pontos, no ano {v2}.",
        [_citacao("v1"), _citacao("v2", field="year")],
    )

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_a_citation_that_did_not_resolve_is_also_sent_back():
    """A primeira versão desta recusa excluía este caso, com o argumento de que a
    morada está errada e não em falta. Errado na CONSEQUÊNCIA: o buraco chega
    igual ao leitor — e é esta a forma em 100% das falhas residuais medidas do
    D-06, do M-07 e do K-01 (ADR 205). O modelo tem sempre uma saída que não
    exige adivinhar: reescrever a frase sem o marcador."""
    # O valor não existe em RESULTADO NENHUM do turno: é o caso do D-02, onde
    # 7910 é uma queda CALCULADA e não um ponto de dados. Uma morada apenas
    # errada seria reparada (ADR 108), não é órfã.
    state = _submetida_com_orfao(
        "A diferença é de {v1} pontos.",
        [{"placeholder": "v1", "value": 7910.0, "source_tool_call_id": "call_f"}],
    )

    assert orchestrator.rota_da_submissao(state) == "placeholder_retry"


def test_an_invented_placeholder_name_is_caught_too():
    """Medido numa resposta que saiu `verified`: o modelo escreveu `{v1_year}` e o
    regex antigo só aceitava `v\\d+`, pelo que o texto literal chegou ao
    leitor."""
    state = _submetida_com_orfao(
        "A diferença é de {v1} pontos (ano {v1_year}).",
        [_citacao("v1")],
    )

    assert orchestrator._orphan_placeholders(state) == ["{v1_year}"]


def test_one_placeholder_cited_with_different_fields_is_sent_back():
    """ADR 385, HM2-02: `{v1}` citado como nome, organização e método, e a
    resposta dizia "its producer is Gini index"."""
    state = _submetida_com_orfao(
        "O {v1} é produzido por {v1}.",
        [_citacao("v1", field="value"), _citacao("v1", field="year")],
    )

    assert orchestrator._orphan_placeholders(state) == ["{v1}"]
    assert orchestrator.rota_da_submissao(state) == "placeholder_retry"
    mensagem = orchestrator.placeholder_retry(state)["messages"][-1]["content"]
    assert "DIFFERENT fields" in mensagem


def test_one_placeholder_cited_for_different_years_is_sent_back():
    """ADR 386, HU2-01: `{v1}` citado para 1990, 2000, 2010 e 2020 saía o mesmo
    número em todos."""
    state = _submetida_com_orfao(
        "1990: {v1}, 2020: {v1}.", [_citacao("v1", year="1990"), _citacao("v1", year="2020")]
    )

    assert orchestrator._orphan_placeholders(state) == ["{v1}"]


def test_the_same_field_cited_twice_is_not_a_conflict():
    state = _submetida_com_orfao("{v1} e outra vez {v1}.", [_citacao("v1"), _citacao("v1")])

    assert orchestrator._orphan_placeholders(state) == []


def test_the_citations_are_demanded_at_most_once():
    state = _submetida_com_orfao(
        "A diferença é de {v1} pontos, no ano {v3}.",
        [_citacao("v1")],
    )
    state["placeholder_retry_done"] = True

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_a_request_declared_unservable_is_not_sent_to_the_corpus():
    """Medido no F-01 (ADR 207): "qual é o PIB per capita da Polónia?", que o
    catálogo não tem. A resposta honesta declara afirmações sem fonte, o guarda
    mandava procurar nos relatórios — que também não servem um valor numérico —
    e o turno estourava o orçamento, saindo `degraded`. Pior do que a resposta
    que ele já tinha."""
    state = _submetida_sem_busca(unservable_requests=["PIB per capita"])

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_a_fully_out_of_scope_answer_is_not_sent_to_the_corpus():
    state = _submetida_sem_busca(out_of_scope=["taxa de câmbio"])

    assert orchestrator.rota_da_submissao(state) == "verify"


# --- o orçamento devolve uma iteração por recusa do servidor (ADR 210) ---


def test_the_budget_is_the_cap_when_no_refusal_has_fired():
    assert orchestrator._orcamento(_seeded_state()) == orchestrator.MAX_TOOL_ITERATIONS


def test_each_refusal_gives_one_iteration_back():
    """O cap foi calibrado sobre um turno de 6 iterações, ANTES dos quatro nós de
    recusa existirem. Cada recusa custa pelo menos uma iteração extra, e contá-la
    contra o modelo faz a correção do servidor consumir o orçamento de que ela
    precisa para ser atendida — medido no F-01 e no D-02, `degraded` em 1 de 3."""
    state = _seeded_state(search_retry_done=True, placeholder_retry_done=True)

    assert orchestrator._orcamento(state) == orchestrator.MAX_TOOL_ITERATIONS + 2


def test_the_extra_budget_is_bounded_by_construction():
    """Uma recusa de cada tipo por turno, logo o pior caso é +len(_RECUSAS): o
    travão de descontrolo continua a existir.

    Contra a LISTA e não contra um literal: escrito `+4`, este teste falhou ao
    acrescentar a quinta recusa — e falhar por aritmética de um número que mudou
    de propósito não é apanhar nada."""
    state = _seeded_state(**dict.fromkeys(orchestrator._RECUSAS, True))

    assert orchestrator._orcamento(state) == orchestrator.MAX_TOOL_ITERATIONS + len(
        orchestrator._RECUSAS
    )


def test_a_value_that_is_prose_is_diagnosed_as_such():
    """O esquema diz `type: "number"` e não valida nada: o `value` chega como o
    modelo o escreveu (ADR 183). O `will_resolve` já recusava a citação, mas a
    mensagem culpava a morada — que aqui está COMPLETA e correta. Corrigir o
    campo certo exige que a recusa nomeie o campo certo."""
    state = _submetida_com_orfao(
        "A emissão é de {v1} toneladas.",
        [_citacao("v1", value="cerca de 21,5")],
    )

    assert orchestrator.rota_da_submissao(state) == "placeholder_retry"

    conteudo = json.loads(orchestrator.placeholder_retry(state)["messages"][-1]["content"])
    assert "is not a number" in conteudo["message"]
    assert "{v1}" in conteudo["message"]


def test_a_numeric_value_is_never_diagnosed_as_prose():
    """A nota nova não deve aparecer quando a causa é mesmo a morada: um
    diagnóstico a mais manda o modelo mexer num campo que está bom."""
    state = _submetida_com_orfao(
        "A diferença é de {v1} pontos, no ano {v3}.",
        [_citacao("v1")],
    )

    conteudo = json.loads(orchestrator.placeholder_retry(state)["messages"][-1]["content"])
    assert "is not a number" not in conteudo["message"]


# --- A frase que anuncia um ano e cita a quantidade (ADR 216) ------------------
def _citacao_de_ponto(placeholder: str, **extra) -> dict:
    """Uma citação sem `field`: a omissão significa, em silêncio, "a quantidade"."""
    return {
        "placeholder": placeholder,
        "value": 21.5,
        "source_tool_call_id": "call_f",
        "country_code": "POL",
        "year": "2023",
        **extra,
    }


def test_a_year_word_with_a_digit_in_between_is_not_a_year_claim():
    """A condição que torna a regra segura: aqui quem governa o marcador é
    "hectares", e a palavra-"ano" pertence ao 2023 que a antecede. Sem o "sem
    dígitos pelo meio", esta frase legítima seria recusada."""
    state = _submetida_com_orfao(
        "No ano de 2023 perderam-se {v1} hectares de floresta.",
        [_citacao_de_ponto("v1")],
    )

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_a_resolved_number_that_is_itself_a_year_is_left_alone():
    """Quando a morada já resolve para um ano, não há nada a corrigir — a frase e
    o número concordam. Recusar aqui mandaria o modelo estragar uma citação boa."""
    resultado = {
        "call_f": {
            "indicator_code": "EG.ELC.COAL.ZS",
            "bundles": [
                {
                    "indicator_code": "EG.ELC.COAL.ZS",
                    "country_code": "POL",
                    "values": {"2022": 2019.0, "2023": 2023.0},
                }
            ],
        }
    }
    state = _submetida_com_orfao(
        "O ano com maior perda foi {v1}.",
        [_citacao_de_ponto("v1")],
    )
    state["tool_call_results"] = resultado

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_a_citation_that_already_asks_for_the_year_is_left_alone():
    state = _submetida_com_orfao(
        "O ano com maior perda foi {v1}.",
        [_citacao_de_ponto("v1", field="year")],
    )

    assert orchestrator.rota_da_submissao(state) == "verify"


def test_only_one_year_field_refusal_per_turn():
    state = _submetida_com_orfao(
        "O ano com maior perda foi {v1}.",
        [_citacao_de_ponto("v1")],
    )
    state["year_field_retry_done"] = True

    assert orchestrator.rota_da_submissao(state) == "verify"


# --- A guarda do código resolvido, agora antes do despacho (ADR 218) ----------
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("fetch_indicator_data", {"indicator_code": "INVENTADO", "country_codes": ["PRT"]}),
        ("fetch_indicator_across_countries", {"indicator_code": "INVENTADO"}),
        ("explain_indicator", {"indicator_code": "INVENTADO"}),
        ("compare_indicator_coverage", {"indicator_codes": ["INVENTADO"], "country_code": "PRT"}),
    ],
)
async def test_an_invented_indicator_code_never_leaves_the_process(tool, arguments):
    """As quatro tools que aceitam um código: a guarda era copiada em cada uma,
    com DUAS mensagens já divergentes. Uma só, antes do despacho — que é também
    o que a torna independente de onde a tool corre."""
    state = _seeded_state(
        pending_tool_call={"id": "call_1", "name": tool, "arguments": arguments},
        resolved_indicator_codes=["AG.LND.FRST.ZS"],
    )

    async def _nunca(arguments, tool_state):  # pragma: no cover - não deve correr
        raise AssertionError("a tool foi despachada com um código inventado")

    with patch.dict("src.agents.tools_registry.TOOL_DISPATCH", {tool: _nunca}):
        result = await orchestrator.execute_tool(state)

    conteudo = json.loads(result["messages"][-1]["content"])
    assert conteudo["error"] == "unresolved_indicator_code"
    assert "INVENTADO" in conteudo["message"]


async def test_a_resolved_code_is_dispatched_normally():
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "explain_indicator",
            "arguments": {"indicator_code": "AG.LND.FRST.ZS"},
        },
        resolved_indicator_codes=["AG.LND.FRST.ZS"],
    )

    async def _ok(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content={"unit": "%"}, state_updates={})

    with patch.dict("src.agents.tools_registry.TOOL_DISPATCH", {"explain_indicator": _ok}):
        result = await orchestrator.execute_tool(state)

    assert json.loads(result["messages"][-1]["content"])["unit"] == "%"


async def test_only_the_unresolved_codes_of_a_list_are_named():
    """O `compare_indicator_coverage` pede uma lista: a mensagem tem de dizer
    QUAL código é que o modelo inventou, não que a chamada toda está errada."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "compare_indicator_coverage",
            "arguments": {
                "indicator_codes": ["AG.LND.FRST.ZS", "INVENTADO"],
                "country_code": "PRT",
            },
        },
        resolved_indicator_codes=["AG.LND.FRST.ZS"],
    )

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"compare_indicator_coverage": None}
    ):
        conteudo = json.loads((await orchestrator.execute_tool(state))["messages"][-1]["content"])

    assert "INVENTADO" in conteudo["message"]
    assert "AG.LND.FRST.ZS" not in conteudo["message"]


# --- O `year` só vale se a PERGUNTA nomear um ano (ADR 200, movido pela 220) ---
def _chamada_com_ano(tool: str, ano, **estado) -> dict:
    return _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": tool,
            "arguments": {
                "indicator_code": "AG.LND.FRST.ZS",
                "country_codes": ["POL"],
                "year": ano,
            },
        },
        resolved_indicator_codes=["AG.LND.FRST.ZS"],
        **estado,
    )


async def _ano_servido(state) -> int | None:
    visto = {}

    async def _captura(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        visto["year"] = arguments.get("year")
        return ToolResult(content={"bundles": []}, state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {state["pending_tool_call"]["name"]: _captura}
    ):
        await orchestrator.execute_tool(state)
    return visto["year"]


async def test_a_year_the_question_never_named_never_reaches_the_tool():
    """Medido no D-09: "quanto emite a Polónia por cada milhão de dólares de PIB"
    não nomeia ano, o modelo pedia 2023 por sua conta, e as duas séries chegavam
    ao sandbox com UM ano cada — a normalização saía sobre 2023 com 2024 presente
    para ambas. A tool já não tem opinião sobre isto: recebe `year` e serve."""
    state = _chamada_com_ano(
        "fetch_indicator_data",
        2023,
        question="Quanto emite a Polónia por cada milhão de dólares de PIB?",
    )

    assert await _ano_servido(state) is None


async def test_a_year_the_question_does_name_is_honoured():
    state = _chamada_com_ano(
        "fetch_indicator_data", 2021, question="Quanto emitiu a Polónia em 2021?"
    )

    assert await _ano_servido(state) == 2021


async def test_the_year_is_read_from_the_standalone_question_too():
    """Num seguimento ("e em 2020?") o ano vive na reescrita do contextualizador,
    não na mensagem crua — ignorá-lo ali quebrava o multi-turno."""
    state = _chamada_com_ano(
        "fetch_indicator_data",
        2020,
        raw_message="e em 2020?",
        rewritten=SimpleNamespace(
            standalone_question="Quanto emitiu a Polónia em 2020?",
            used_history=True,
            interpretation_note="",
        ),
    )

    assert await _ano_servido(state) == 2020


async def test_a_tool_outside_the_set_keeps_its_year():
    """A regra vale para as três `fetch_*` cujo ano o servidor decide. Uma tool
    fora do conjunto não é tocada — normalizar tudo era mais fácil e errado."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "POL", "year": 2023},
        },
        question="Que indicadores existem para a Polónia?",
    )

    assert await _ano_servido(state) == 2023


async def test_a_repeated_call_gives_the_model_an_address_not_the_data_again():
    """Medido ao vivo (ADR 232): três chamadas distintas repetidas DOZE vezes num
    só turno, até esgotar as dezasseis iterações. O aviso ia como uma chave
    `note` no meio de um JSON grande, e o modelo recebia os dados na mesma —
    enquanto repetir for recompensado com os dados, repetir é gratuito.

    Os dados ficam no ESTADO, porque uma citação contra este id tem de resolver;
    o que muda é só o que o modelo lê."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_2",
            "name": "fetch_region_membership",
            "arguments": {"region_code": "EUU"},
        },
        tool_call_results={"call_1": {"members": {"PRT": "Portugal"}}},
        tool_call_signatures={
            orchestrator._tool_call_signature(
                "fetch_region_membership", {"region_code": "EUU"}
            ): "call_1"
        },
        # A primeira chamada é deste turno: o modelo vê-a.
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "fetch_region_membership",
                            "arguments": '{"region_code": "EUU"}',
                        },
                    }
                ],
            },
        ],
    )

    async def _nunca(arguments, tool_state):  # pragma: no cover - não deve correr
        raise AssertionError("uma repetição não pode voltar a chamar a ferramenta")

    with patch.dict("src.agents.tools_registry.TOOL_DISPATCH", {"fetch_region_membership": _nunca}):
        result = await orchestrator.execute_tool(state)

    # o ESTADO mantém os dados
    assert result["tool_call_results"]["call_2"]["members"]["PRT"] == "Portugal"
    # o MODELO recebe a morada
    lido = json.loads(result["messages"][-1]["content"])
    assert lido["already_fetched_in"] == "call_1"
    assert "members" not in lido


def test_the_budget_scales_with_the_number_of_requests():
    """Medido (ADR 236): "compara três países nos seis WGI, explica cada um e
    diz as limitações" decompõe-se em DOZE intenções em âmbito. Seis buscas,
    seis explicações, a resolução e a submissão não cabem em dezasseis
    iterações, e o turno saía `delivered_with_caveats` por aritmética."""
    um = _seeded_state(rewritten=SimpleNamespace(intents=[SimpleNamespace(in_scope=True)]))
    doze = _seeded_state(rewritten=SimpleNamespace(intents=[SimpleNamespace(in_scope=True)] * 12))

    assert orchestrator._orcamento(um) == orchestrator.MAX_TOOL_ITERATIONS
    assert orchestrator._orcamento(doze) == orchestrator.MAX_ITERACOES_ABSOLUTO


def test_an_absurd_decomposition_cannot_buy_an_endless_turn():
    """O número de intenções vem de um LLM, pelo que o tecto absoluto não é
    zelo: é o que impede uma decomposição disparatada de comprar iterações."""
    muitas = _seeded_state(
        rewritten=SimpleNamespace(intents=[SimpleNamespace(in_scope=True)] * 200)
    )

    assert orchestrator._orcamento(muitas) == orchestrator.MAX_ITERACOES_ABSOLUTO


def test_out_of_scope_requests_do_not_buy_iterations():
    """Só os pedidos EM ÂMBITO contam: um pedido que o sistema não serve não
    precisa de iterações para não ser servido."""
    state = _seeded_state(
        rewritten=SimpleNamespace(
            intents=[SimpleNamespace(in_scope=True)] + [SimpleNamespace(in_scope=False)] * 5
        )
    )

    assert orchestrator._orcamento(state) == orchestrator.MAX_TOOL_ITERATIONS


def test_a_repeated_call_gives_its_iteration_back():
    """Medido (ADR 237): na pergunta dos seis WGI, ONZE `explain_indicator` para
    SEIS indicadores — cinco repetições que comiam o orçamento de que as
    explicações precisavam, e o turno saía `delivered_with_caveats` com o tecto
    esgotado. Uma repetição não produz trabalho: devolve o lugar."""
    base = _seeded_state(rewritten=SimpleNamespace(intents=[SimpleNamespace(in_scope=True)] * 6))
    com_repeticoes = _seeded_state(
        rewritten=SimpleNamespace(intents=[SimpleNamespace(in_scope=True)] * 6),
        duplicate_calls=5,
    )

    # Perdoadas ATÉ AO TECTO, que é baixo (ADR 245): perdoar sem limite tirou a
    # pressão que acabava o ciclo — uma pergunta de metadados que devia levar
    # três chamadas levou vinte e cinco, com dezoito repetições.
    assert (
        orchestrator._orcamento(com_repeticoes)
        == orchestrator._orcamento(base) + orchestrator.MAX_REPETICOES_PERDOADAS
    )


def test_a_loop_of_repeats_cannot_buy_an_endless_turn():
    """O aviso da ADR 232 já diz ao modelo para parar; isto só evita que
    insistir lhe custe a resposta — não lhe compra iterações sem fim."""
    muitas = _seeded_state(
        rewritten=SimpleNamespace(intents=[SimpleNamespace(in_scope=True)] * 6),
        duplicate_calls=99,
    )
    base = _seeded_state(rewritten=SimpleNamespace(intents=[SimpleNamespace(in_scope=True)] * 6))

    assert (
        orchestrator._orcamento(muitas)
        == orchestrator._orcamento(base) + orchestrator.MAX_REPETICOES_PERDOADAS
    )


@pytest.mark.asyncio
async def test_a_clarification_with_no_real_option_is_not_offered():
    """Observado em uso real (ADR 242): o utilizador recebeu uma clarificação
    cuja única opção era "nenhuma destas". Isso não é uma escolha — é um beco:
    ele só pode dizer o que o sistema já sabe.

    Apareceu logo a seguir a o patamar semântico passar a descartar candidatos
    abaixo do piso: sem candidatos, a frase não casa com indicador nenhum, e
    isso é uma RESPOSTA e não uma pergunta."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "resolve_indicators_in_question",
            "arguments": {"mentions": ["Human Capital Index Plus (HCI+)"]},
        }
    )
    conteudo = {
        "mentions": [
            {"phrase": "Human Capital Index Plus (HCI+)", "confident": False, "candidates": []}
        ]
    }

    async def _fake(arguments, tool_state):
        from src.agents.tools_registry import ToolResult

        return ToolResult(content=conteudo, state_updates={})

    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"resolve_indicators_in_question": _fake}
    ):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None
    assert orchestrator.route_after_execute_tool(result) == "agent_step"


def test_the_call_id_is_shown_only_where_it_can_be_addressed():
    """Medido (ADR 245): com o id em TODOS os resultados, o modelo colou-o onde
    não pertence — `indicator_code: "call_vnDIy...::EN.CLC.SPEI.XD"`. Um
    resultado que ninguém endereça não precisa de mostrar a morada, e mostrá-la
    é um convite (a lição da ADR 189, outra vez)."""
    import json as _json

    from src.tools import llm_agent

    dados = llm_agent.tool_result_message("call_1", {"bundles": [{"country_code": "PRT"}]})
    catalogo = llm_agent.tool_result_message("call_2", {"unit": "%", "periodicity": "Annual"})

    assert _json.loads(dados["content"])["tool_call_id"] == "call_1"
    assert "tool_call_id" not in _json.loads(catalogo["content"])
    # o envelope leva-o sempre, que é onde o protocolo o põe
    assert catalogo["tool_call_id"] == "call_2"


# --------------------------------------------------------------------------
# A continuidade do fio é dita ao agente como contagem, nunca como texto
# (ADR 249).


def _estado_com_passado(operacoes: dict | None) -> dict:
    return {"history_call_results": [operacoes] if operacoes is not None else []}


def test_explain_previous_answer_is_not_offered_on_a_first_turn():
    """Um primeiro turno não tem passado para explicar. Oferecer a ferramenta
    ali é oferecer uma escolha que não pode estar certa."""
    nomes = [
        e["function"]["name"] for e in orchestrator._ferramentas_para(_estado_com_passado(None))
    ]

    assert "explain_previous_answer" not in nomes
    assert "fetch_indicator_data" in nomes


def test_explain_previous_answer_is_offered_once_the_thread_has_a_past():
    nomes = [
        e["function"]["name"]
        for e in orchestrator._ferramentas_para(_estado_com_passado({"call_1": {"bundles": []}}))
    ]

    assert "explain_previous_answer" in nomes


def test_the_continuity_briefing_is_silent_on_a_first_turn():
    assert orchestrator._briefing_de_continuidade(_estado_com_passado(None)) == ""


def test_the_continuity_briefing_tells_the_count_and_never_the_content():
    """O invariante #5 continua de pé: o que atravessa é um número, não um
    turno. Nenhum valor, nenhum código e nenhuma palavra do utilizador."""
    estado = _estado_com_passado(
        {
            "call_1": {"bundles": [{"country_code": "ETH", "indicator_code": "SI.POV.GINI"}]},
            "call_2": {"values": [35.0]},
        }
    )

    briefing = orchestrator._briefing_de_continuidade(estado)

    assert "2 data operations" in briefing
    assert "explain_previous_answer" in briefing
    for conteudo in ("ETH", "SI.POV.GINI", "35"):
        assert conteudo not in briefing


def test_the_continuity_briefing_counts_operations_across_turns():
    estado = {"history_call_results": [{"a": {}, "b": {}}, {"c": {}}]}

    assert orchestrator._operacoes_de_turnos_anteriores(estado) == 3


# --- ADR 357: o texto da resposta levou o resto da chamada -------------------

_DERRAMADA = (
    "Medidas do Brasil e do Vietname. unsupported_parts: [], suggested_follow_ups: "
    '["other_countries"], cited_values: []}]}``` seems garbled. We must call '
    "submit_final_answer once only"
)


def _com_a_submissao(texto: str, **extra) -> dict:
    return _seeded_state(
        pending_tool_call=None,
        final_answer=texto,
        iteration_count=2,
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_s",
                        "type": "function",
                        "function": {"name": "submit_final_answer", "arguments": "{}"},
                    }
                ],
            },
        ],
        **extra,
    )


def test_a_spilled_call_is_cut_by_the_server_not_refused():
    """ADR 398: a chamada derramada no texto já não é uma recusa; o servidor corta
    no primeiro identificador do esquema, sem uma ida ao modelo."""
    assert orchestrator.rota_da_submissao(_com_a_submissao(_DERRAMADA)) == "verify"
    limpo = orchestrator._sem_o_esquema_derramado(_DERRAMADA)
    assert "cited_values" not in limpo and "answer_text" not in limpo


def test_a_clean_answer_in_any_language_is_not_refused():
    for texto in ("Medidas do Brasil.", "Mesures du Brésil.", "Меры Бразилии."):
        assert orchestrator.rota_da_submissao(_com_a_submissao(texto)) == "verify"


def test_codes_and_citations_are_not_broken_accents():
    texto = (
        "As emissões de CO2e e a exposição a PM2.5 [e1, e2] subiram entre 2010 e 2020; "
        "H2O, SO2 e N2O também, e o g20 e os 4x4 não são acentos."
    )
    assert orchestrator.rota_da_submissao(_com_a_submissao(texto)) == "verify"


def test_after_the_retry_the_server_cuts_at_the_first_schema_name():
    assert orchestrator._sem_o_esquema_derramado(_DERRAMADA) == ("Medidas do Brasil e do Vietname.")


def test_a_placeholder_citing_an_excerpt_is_told_to_write_the_figure_as_text():
    """ADR 357, I-07: a recusa falava de anos e moradas, e o modelo voltava a
    submeter os mesmos marcadores."""
    state = _com_a_submissao(
        "Afetou {v1} pessoas.",
        # Um número que NÃO está no excerto: um que está resolve (ADR 358).
        cited_values=[{"placeholder": "v1", "value": 4100000, "source_tool_call_id": "s1"}],
        tool_call_results={"s1": {"excerpts": [{"text": "3.81 million people"}]}},
    )
    resultado = orchestrator.placeholder_retry(state)
    mensagem = resultado["messages"][-1]["content"]
    assert "cite figures from document excerpts" in mensagem
    assert "ordinary text" in mensagem


@pytest.mark.parametrize(
    ("frase", "generica"),
    [
        ("World Bank ESG indicators", True),
        ("the numbers of the World Bank ESG data", True),
        ("CO2 emissions per capita", False),
        ("ESG governance indicators", False),
        (None, False),
    ],
)
def test_a_phrase_that_names_only_the_data_is_not_an_indicator(frase, generica):
    """ADR 360, M-06: "World Bank ESG indicators" não se pré-resolve."""
    assert orchestrator._so_palavras_genericas(frase) is generica


def _intencao_com(indicator: str | None):
    from src.models.contracts import QuestionIntent

    return QuestionIntent(text="q", in_scope=True, indicator=indicator)


def test_a_declined_clarification_is_not_sent_to_the_documents():
    """ADR 360, F-01/Q-04: o pedido de dados ficou sem indicador por recusa."""
    state = _submetida_sem_busca(
        rewritten=SimpleNamespace(intents=[_intencao_com("GDP per capita")]),
        unmatched_mentions=[{"phrase": "PIB per capita", "request": 1}],
    )
    assert orchestrator.rota_da_submissao(state) != "search_retry"


def test_a_metadata_question_is_not_sent_to_the_documents():
    """ADR 360, M-09: tudo o que se pede é atributo do catálogo."""
    from src.models.contracts import QuestionIntent

    intent = QuestionIntent(
        text="q", in_scope=True, indicator="tree cover loss", asks_about=["periodicity"]
    )
    state = _submetida_sem_busca(rewritten=SimpleNamespace(intents=[intent]))
    assert orchestrator.rota_da_submissao(state) != "search_retry"


def test_a_why_question_that_names_an_indicator_is_still_sent_to_the_documents():
    """ADR 362, T-04: "porque é que o desemprego está tão alto?"."""
    state = _submetida_sem_busca(
        rewritten=SimpleNamespace(intents=[_intencao_com("unemployment rate")])
    )
    assert orchestrator._answered_without_searching(state) is True


def test_a_question_about_the_system_is_not_sent_to_the_documents():
    """ADR 360, M-06: "como garantes que os números estão certos?"."""
    state = _submetida_sem_busca(
        rewritten=SimpleNamespace(intents=[_intencao_com(None)]),
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "c1", "function": {"name": "answer_system_question"}},
                    {"id": "call_sub", "function": {"name": "submit_final_answer"}},
                ],
            },
        ],
    )
    assert orchestrator.rota_da_submissao(state) != "search_retry"


def test_an_interpretive_request_is_still_sent_to_the_documents():
    state = _submetida_sem_busca(rewritten=SimpleNamespace(intents=[_intencao_com(None)]))
    assert orchestrator.rota_da_submissao(state) == "search_retry"


def test_o_rotulo_legivel_de_um_campo_tambem_e_derramado():
    """HI2-01 (ADR 371): "Unsupported parts: nenhum — …" chegou ao leitor."""
    texto = "As cheias afectam a economia. Unsupported parts: nenhum — todas as afirmações."
    assert orchestrator._sem_o_esquema_derramado(texto) == "As cheias afectam a economia."


def test_out_of_scope_numa_frase_normal_nao_e_derramado():
    texto = "That request is out of scope for this system."
    assert orchestrator._sem_o_esquema_derramado(texto) == texto


def test_a_request_for_a_chart_or_email_is_told_what_does_not_exist_here():
    """ADR 386: "Draw me a chart" saía "Here is … plotted as a chart", e "envia-me
    por email" saía "Posso enviar por e-mail". A nota vai no resultado."""
    intent = SimpleNamespace(in_scope=True, text="Envia-me por email a série do PIB.")
    state = {"rewritten": SimpleNamespace(intents=[intent])}
    com_nota = orchestrator._com_o_que_nao_se_faz_aqui(state, {"bundles": []})
    assert "cannot draw charts" in com_nota["capability_note"]
    sem_pedido = {
        "rewritten": SimpleNamespace(intents=[SimpleNamespace(in_scope=True, text="PIB?")])
    }
    assert "capability_note" not in orchestrator._com_o_que_nao_se_faz_aqui(sem_pedido, {"x": 1})
    assert orchestrator._com_o_que_nao_se_faz_aqui(state, {"error": "x"}) == {"error": "x"}


def test_the_clarification_asks_in_the_user_s_own_phrase():
    """ADR 388: procura-se em inglês, pergunta-se na frase de quem perguntou —
    "Qual indicador querias dizer com “perda de cobertura arbórea”?"."""
    intent = SimpleNamespace(indicator="perda de cobertura arbórea", indicator_en="tree cover loss")
    state = {"rewritten": SimpleNamespace(intents=[intent])}
    mencao = {"phrase": "tree cover loss", "request": 1, "candidates": []}
    assert orchestrator._mencao_do_utilizador(state, mencao)["phrase"] == (
        "perda de cobertura arbórea"
    )
    outra = {"phrase": "forest loss", "request": 1}
    assert orchestrator._mencao_do_utilizador(state, outra) == outra


@pytest.mark.parametrize(
    "locale,pergunta,esperada",
    [
        ("es", "¿Cuál es la esperanza de vida en Corea?", "Corea"),
        ("fr", "Quelle est l'espérance de vie en Corée ?", "Corée"),
        ("pt", "Qual é a esperança de vida na Coreia?", "Coreia"),
    ],
)
def test_the_country_clarification_uses_the_user_s_word(locale, pergunta, esperada):
    """ADR 388: "¿… en Corea?" perguntava "¿Qué país querías decir con “Korea”?"."""
    state = {"raw_message": pergunta, "locale": locale}
    mencao = {"phrase": "Korea", "candidates": [{"code": "KOR"}, {"code": "PRK"}]}
    assert orchestrator._mencao_do_pais(state, mencao)["phrase"] == esperada


def test_a_country_word_already_in_the_question_is_kept():
    state = {"raw_message": "Quelle est l'espérance de vie au Congo ?", "locale": "fr"}
    mencao = {"phrase": "Congo", "candidates": [{"code": "COD"}, {"code": "COG"}]}
    assert orchestrator._mencao_do_pais(state, mencao) == mencao


def test_without_the_original_phrase_the_word_comes_from_the_translated_options():
    """ADR 388: o Contextualizador não extraiu o indicador e a menção chegou
    "emissions"; as opções traduzidas têm "Emissões", que está na pergunta."""
    rotulos = [
        "Emissões de metano (CH4) (total) excluindo LULUCF (Mt CO2e)",
        "Emissões totais de gases de efeito estufa excluindo LULUCF (Mt CO2e)",
    ]
    assert (
        orchestrator._palavra_do_utilizador(
            "Quais são as emissões de Portugal?", "emissions", rotulos
        )
        == "emissões"
    )
    assert (
        orchestrator._palavra_do_utilizador("Quais são as emissões?", "emissões", rotulos) is None
    )


def test_a_forecast_is_told_there_are_no_projections():
    """ADR 389, HF2-04: em âmbito desde a ADR 386, e o modelo extrapolou 2050."""
    intent = SimpleNamespace(
        in_scope=True, indicator="forest area", text="What will Brazil's forest area be in 2050?"
    )
    state = {"rewritten": SimpleNamespace(intents=[intent])}
    resultado = orchestrator._com_o_que_nao_se_faz_aqui(state, {"bundles": []})
    assert "never projects" in resultado["forecast_note"]
    passado = SimpleNamespace(in_scope=True, indicator="forest area", text="Forest area in 2010?")
    estado = {"rewritten": SimpleNamespace(intents=[passado])}
    assert "forecast_note" not in orchestrator._com_o_que_nao_se_faz_aqui(estado, {"bundles": []})


# --- ADR 395: um ano entra só como parte, {v1:year} ---------------------------


async def _submeter(mock_agent_llm, texto: str, citados: list[dict]) -> dict:
    mock_agent_llm.queue_tool_call(
        "submit_final_answer",
        {"answer_text": texto, "cited_values": citados},
        call_id="call_sub",
    )
    estado = _seeded_state(tool_call_results=_RESULTADO_ENDERECAVEL, iteration_count=3)
    with _patched_session_factory(orchestrator, MagicMock()):
        return await orchestrator.agent_step(estado)


@pytest.mark.asyncio
async def test_a_year_cited_as_its_own_entry_is_sent_back(mock_agent_llm):
    """HL-03: "a esperança de vida é de {v1} anos", v1 com field "year" — saía
    "2024 anos". O modelo recebe a resposta de volta, com a forma certa."""
    depois = await _submeter(
        mock_agent_llm, "A taxa foi de {v1}%.", [_citacao("v1", value=2023, field="year")]
    )
    assert orchestrator.rota_da_submissao(depois) == "placeholder_retry"
    conteudo = json.loads(orchestrator.placeholder_retry(depois)["messages"][-1]["content"])
    assert "{vN:year}" in conteudo["message"]


@pytest.mark.asyncio
async def test_the_value_and_its_year_as_a_part_are_served(mock_agent_llm):
    from src.agents import verifier

    verifier._verify_enabled = True
    depois = await _submeter(mock_agent_llm, "Em {v1:year} foi de {v1}%.", [_citacao("v1")])
    assert orchestrator.rota_da_submissao(depois) == "verify"
    servidos = {c["placeholder"]: c["value"] for c in (await verifier.run(depois))["cited_values"]}
    assert servidos == {"v1": 21.5, "v1_year": 2023}
    verifier._verify_enabled = None


@pytest.mark.asyncio
async def test_an_answer_that_is_only_a_year_still_has_its_point(mock_agent_llm):
    """ "Em que ano foi o máximo?" — cita-se o ponto e escreve-se só {v1:year}."""
    from src.agents import verifier

    verifier._verify_enabled = True
    depois = await _submeter(mock_agent_llm, "O máximo foi em {v1:year}.", [_citacao("v1")])
    assert orchestrator.rota_da_submissao(depois) == "verify"
    out = await verifier.run(depois)
    assert {c["placeholder"]: c["value"] for c in out["cited_values"]}.get("v1_year") == 2023
    assert out["verification"].reference_unresolved_count == 0
    verifier._verify_enabled = None


# --- ADR 396: é o verificador que confere e devolve ---------------------------


@pytest.mark.asyncio
async def test_the_verifier_sends_a_failing_answer_back_without_serving():
    from src.agents import verifier

    verifier._verify_enabled = True
    state = _submetida_com_orfao("A diferença é de {v1} pontos, no ano {v3}.", [_citacao("v1")])
    out = await verifier.run(state)
    assert out["recusa_pendente"] == "placeholder_retry"
    assert out.get("verification") == state.get("verification")  # nada foi servido
    verifier._verify_enabled = None


@pytest.mark.asyncio
async def test_without_the_verifier_nothing_is_sent_back():
    """A condição "sem verificador" da H1c desliga a peça inteira."""
    from src.agents import verifier

    verifier._verify_enabled = False
    state = _submetida_com_orfao("A diferença é de {v1} pontos, no ano {v3}.", [_citacao("v1")])
    out = await verifier.run(state)
    assert out["recusa_pendente"] is None
    verifier._verify_enabled = None


def test_the_graph_routes_from_the_verifier():
    from src.agents import graph

    assert graph._route_after_verify({"recusa_pendente": "placeholder_retry"}) == (
        "placeholder_retry"
    )
    assert graph._route_after_verify({"recusa_pendente": None}) == "report"
    assert orchestrator.route_after_agent_step(_submetida_com_orfao("{v3}", [])) == "verify"


@pytest.mark.asyncio
async def test_a_tool_named_for_langsmith_returns_its_result_unchanged(monkeypatch):
    # ADR 416: the named run is a wrapper only; with tracing off it is a plain call.
    monkeypatch.delenv("LANGSMITH_TRACING", raising=False)
    esperado = ToolResult(content={"value": 1}, state_updates={"k": 2})
    chamadas = []

    async def ferramenta(arguments, state):
        chamadas.append(arguments)
        return esperado

    resultado = await orchestrator._executar_com_nome(
        "fetch_indicator_data", ferramenta, {"indicator_code": "X"}, _base_state()
    )

    assert resultado is esperado
    assert chamadas == [{"indicator_code": "X"}]
    orchestrator._marca_no_trace("servidor decide: x", {"a": 1}, {"b": 2})  # never raises


# --- o catálogo por tema (ADR 440) --------------------------------------------


@pytest.mark.asyncio
async def test_listing_the_catalogue_without_a_theme_asks_the_user_to_choose_one():
    from src.tools import indicator_themes

    state = _seeded_state(
        pending_tool_call={"id": "call_1", "name": "list_catalog_indicators", "arguments": {}},
        locale="pt",
    )
    result = await orchestrator.execute_tool(state)

    pending = result["pending_tool_call"]
    assert pending["name"] == "ask_user_to_clarify"
    assert pending["arguments"]["clarification_type"] == "catalog_theme"
    opcoes = pending["arguments"]["options"]
    assert [o["value"] for o in opcoes] == list(indicator_themes.THEME_IDS.values())
    # As etiquetas na língua de quem pergunta.
    assert {"value": "health", "label": "Saúde"} in opcoes
    assert result["messages"][-1]["tool_calls"][0]["id"] == pending["id"]


@pytest.mark.asyncio
async def test_listing_the_catalogue_on_a_theme_returns_its_indicators():
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "list_catalog_indicators",
            "arguments": {"theme": "Health"},
        }
    )
    result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None
    content = json.loads(result["messages"][-1]["content"])
    assert content["theme"] == "Health"
    assert len(content["indicators"]) == 10


@pytest.mark.asyncio
async def test_choosing_a_theme_returns_that_themes_indicators():
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1-forced-theme",
            "name": "ask_user_to_clarify",
            "arguments": {
                "clarification_type": "catalog_theme",
                "options": [
                    {"value": "health", "label": "Health"},
                    {"value": "energy", "label": "Energy"},
                ],
            },
        }
    )
    session = MagicMock()
    with (
        _patched_session_factory(clarification, session),
        patch("src.agents.orchestrator.interrupt", return_value="energy"),
    ):
        result = await orchestrator.ask_user_to_clarify(state)

    content = json.loads(result["messages"][-1]["content"])
    assert content["chosen_value"] == "energy"
    assert content["theme"] == "Energy"
    assert any(i["code"] == "EG.ELC.ACCS.ZS" for i in content["indicators"])


@pytest.mark.asyncio
async def test_a_chosen_theme_in_portuguese_asks_for_the_names_in_portuguese():
    """Uso real: "que indicadores tens?", tema escolhido, nomes em inglês."""
    state = _seeded_state(
        locale="pt",
        pending_tool_call={
            "id": "call_1-forced-theme",
            "name": "ask_user_to_clarify",
            "arguments": {
                "clarification_type": "catalog_theme",
                "options": [{"value": "governance", "label": "Governação e direitos"}],
            },
        },
    )
    with (
        _patched_session_factory(clarification, MagicMock()),
        patch("src.agents.orchestrator.interrupt", return_value="governance"),
    ):
        result = await orchestrator.ask_user_to_clarify(state)

    content = json.loads(result["messages"][-1]["content"])
    assert content["answer_language"].startswith("Portuguese")
    assert "give them in Portuguese" in content["language_note"]


@pytest.mark.asyncio
async def test_a_survey_without_a_theme_opens_the_theme_question_for_that_country():
    """ADR 442: "todos os indicadores de Portugal"."""
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "PRT"},
        }
    )
    result = await orchestrator.execute_tool(state)

    pending = result["pending_tool_call"]
    assert pending["name"] == "ask_user_to_clarify"
    assert pending["arguments"]["clarification_type"] == "catalog_theme"
    assert pending["arguments"]["survey_country"] == "PRT"


@pytest.mark.asyncio
async def test_after_the_theme_is_chosen_the_server_runs_the_survey_itself():
    state = _seeded_state(
        pending_tool_call={
            "id": "call_1-forced-theme",
            "name": "ask_user_to_clarify",
            "arguments": {
                "clarification_type": "catalog_theme",
                "survey_country": "PRT",
                "options": [{"value": "health", "label": "Health"}],
            },
        }
    )
    with (
        _patched_session_factory(clarification, MagicMock()),
        patch("src.agents.orchestrator.interrupt", return_value="health"),
    ):
        depois = await orchestrator.ask_user_to_clarify(state)

    chamada = orchestrator._levantamento_do_tema_escolhido(depois)
    assert chamada["name"] == "fetch_indicator_survey"
    assert chamada["arguments"] == {"country_code": "PRT", "theme": "Health"}
    assert "indicators" not in json.loads(depois["messages"][-1]["content"])


@pytest.mark.asyncio
async def test_a_repeat_of_a_previous_turns_call_runs_again():
    """ADR 442: a morada era de um turno que o modelo não vê; repetiu até ao
    bloqueio e acabou a recitar o id ao leitor. A chamada corre (da cache)."""
    from src.agents.tools_registry import ToolResult

    state = _seeded_state(
        pending_tool_call={
            "id": "call_2",
            "name": "fetch_region_membership",
            "arguments": {"region_code": "EUU"},
        },
        tool_call_results={"call_1": {"members": {"PRT": "Portugal"}}},
        tool_call_signatures={
            orchestrator._tool_call_signature(
                "fetch_region_membership", {"region_code": "EUU"}
            ): "call_1"
        },
    )
    corrida = AsyncMock(
        return_value=ToolResult(content={"members": {"ESP": "Spain"}}, state_updates={})
    )
    with patch.dict(
        "src.agents.tools_registry.TOOL_DISPATCH", {"fetch_region_membership": corrida}
    ):
        result = await orchestrator.execute_tool(state)

    corrida.assert_awaited_once()
    assert json.loads(result["messages"][-1]["content"])["members"] == {"ESP": "Spain"}


@pytest.mark.asyncio
async def test_the_survey_cap_with_a_single_country_to_offer_asks_nothing():
    state = _state_with_surveys(
        ["ESP", "ESP", "ESP"],
        pending_tool_call={
            "id": "call_4",
            "name": "fetch_indicator_survey",
            "arguments": {"country_code": "FRA", "theme": "Health"},
        },
    )
    state["messages"][-1]["tool_calls"] = [
        {**c, "id": f"call_ESP{i}"} for i, c in enumerate(state["messages"][-1]["tool_calls"])
    ]
    state["tool_call_results"] = {f"call_ESP{i}": _survey_result("ESP") for i in range(3)}
    with _patched_session_factory(orchestrator, MagicMock()):
        result = await orchestrator.execute_tool(state)

    assert result["pending_tool_call"] is None
    assert json.loads(result["messages"][-1]["content"])["error"] == "too_many_surveys"


def test_a_surveys_indicator_count_is_not_a_crowd_of_countries():
    """ADR 442: o `count` do levantamento (10 indicadores com dados) era lido
    como os membros de uma região, e a França era recusada depois da Espanha."""
    resultados = {"call_ESP": {**_survey_result("ESP"), "count": 10}}
    assert not orchestrator._many_countries_already_in_play(resultados)
    assert orchestrator._many_countries_already_in_play(
        {"call_r": {"members": {c: c for c in "ABCD"}, "count": 4}}
    )


def test_a_why_answer_with_numbers_is_still_sent_to_the_documents():
    """ADR 443: "why was it so high" trouxe o valor e declarou o porquê."""
    state = _submetida_sem_busca(
        final_answer="Portugal's share was 15.44% in 2021.",
        cited_values=[{"value": 15.44}],
    )
    assert orchestrator.rota_da_submissao(state) == "search_retry"


def test_the_server_searches_for_the_interpretive_request_of_a_mixed_message():
    """ADR 445: o modelo gastava duas idas — resolver o Brasil outra vez e pesquisar."""
    from src.models.contracts import QuestionIntent

    state = _seeded_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(
                    text="corr",
                    text_en="correlation",
                    in_scope=True,
                    indicator="forest area",
                    countries=["Brazil", "Peru"],
                ),
                QuestionIntent(
                    text="Brasil",
                    text_en="What is Brazil doing to stop deforestation?",
                    in_scope=True,
                    countries=["Brazil"],
                ),
            ]
        ),
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "c-pre-c",
                        "function": {"name": "resolve_countries_in_question", "arguments": "{}"},
                    }
                ],
            },
            # O modelo já agiu (fez a conta): só depois o servidor pesquisa.
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_modelo", "function": {"name": "run_analysis", "arguments": "{}"}}
                ],
            },
        ],
        tool_call_results={
            "c-pre-c": {
                "mentions": [
                    {
                        "phrase": "Brazil",
                        "request": 1,
                        "confident": True,
                        "candidates": [{"code": "BRA"}],
                    },
                    {
                        "phrase": "Peru",
                        "request": 1,
                        "confident": True,
                        "candidates": [{"code": "PER"}],
                    },
                ]
            }
        },
    )
    chamada = orchestrator._pesquisa_do_pedido_interpretativo(state)
    assert chamada["name"] == "search_esg_documents"
    assert chamada["arguments"] == {
        "query": "What is Brazil doing to stop deforestation?",
        "countries": ["BRA"],
    }


def test_a_single_interpretive_request_is_left_to_the_model():
    from src.models.contracts import QuestionIntent

    state = _seeded_state(
        rewritten=SimpleNamespace(
            intents=[QuestionIntent(text="x", text_en="x", in_scope=True, countries=["Brazil"])]
        )
    )
    assert orchestrator._pesquisa_do_pedido_interpretativo(state) is None


def test_the_server_search_waits_for_the_model_to_act_first():
    """ADR 445: com tudo montado antes de o modelo agir, a resposta saltou a conta."""
    from src.models.contracts import QuestionIntent

    state = _seeded_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(
                    text="c",
                    text_en="c",
                    in_scope=True,
                    indicator="forest area",
                    countries=["Brazil"],
                ),
                QuestionIntent(text="b", text_en="b?", in_scope=True, countries=["Brazil"]),
            ]
        ),
        messages=[{"role": "system", "content": "seeded"}],
    )
    assert orchestrator._pesquisa_do_pedido_interpretativo(state) is None


def _estado_correlacao(**extra):
    from src.models.contracts import QuestionIntent

    return _seeded_state(
        rewritten=SimpleNamespace(
            intents=[
                QuestionIntent(
                    text="corr",
                    text_en="What is the correlation between forest area and "
                    "agricultural land across five countries in 2020?",
                    in_scope=True,
                    indicator="forest area and agricultural land",
                    operation="correlation",
                    countries=["Brazil", "Peru"],
                ),
                QuestionIntent(
                    text="b", text_en="What is Brazil doing?", in_scope=True, countries=["Brazil"]
                ),
            ]
        ),
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "x-pre-i",
                        "function": {"name": "resolve_indicators_in_question", "arguments": "{}"},
                    },
                    {
                        "id": "x-pre-f",
                        "function": {
                            "name": "fetch_indicator_data",
                            "arguments": '{"indicator_code": "AG.LND.FRST.ZS"}',
                        },
                    },
                    {
                        "id": "x-pre-f1",
                        "function": {
                            "name": "fetch_indicator_data",
                            "arguments": '{"indicator_code": "AG.LND.AGRI.ZS"}',
                        },
                    },
                ],
            },
        ],
        tool_call_results={
            "x-pre-i": {
                "mentions": [
                    {
                        "phrase": "forest area",
                        "request": 1,
                        "confident": True,
                        "candidates": [{"code": "AG.LND.FRST.ZS"}],
                    },
                    {
                        "phrase": "agricultural land",
                        "request": 1,
                        "confident": True,
                        "candidates": [{"code": "AG.LND.AGRI.ZS"}],
                    },
                ]
            },
            "x-pre-f": {"bundles": []},
            "x-pre-f1": {"bundles": []},
        },
        **extra,
    )


def test_the_server_calls_the_sandbox_for_a_declared_correlation():
    """ADR 445: o modelo pesquisou primeiro e escreveu sem a correlação."""
    chamada = orchestrator._analise_pedida(_estado_correlacao())
    assert chamada["name"] == "run_analysis"
    assert chamada["arguments"]["question"].startswith("What is the correlation")
    assert chamada["arguments"]["source_tool_call_id"] == "x-pre-f1"


def test_the_sandbox_waits_until_both_indicators_are_fetched():
    estado = _estado_correlacao()
    estado["messages"][1]["tool_calls"] = estado["messages"][1]["tool_calls"][:2]
    assert orchestrator._analise_pedida(estado) is None


def test_after_the_server_analysis_the_server_also_searches():
    estado = _estado_correlacao()
    estado["messages"].append(
        {
            "role": "assistant",
            "tool_calls": [
                {"id": "x-pre-analise", "function": {"name": "run_analysis", "arguments": "{}"}}
            ],
        }
    )
    assert orchestrator._analise_pedida(estado) is None
