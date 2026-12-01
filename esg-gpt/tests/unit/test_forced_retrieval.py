"""A condição FORÇADA da H2a (§7.1): a recuperação corre em todas as perguntas.

A hipótese compara duas configurações do MESMO grafo com uma única variável — a
recuperação escolhida pelo agente contra a recuperação forçada. O que estes
testes fixam é precisamente a unicidade dessa variável: com a flag desligada
nada muda, e com ela ligada o que muda é QUEM decidiu a chamada, não o caminho
que o resultado percorre depois."""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import context_rag, orchestrator
from src.models.contracts import QuestionIntent, RewrittenQuestion
from src.tools.prompts import LoadedPrompt
from tests.unit.test_orchestrator import _base_state

pytest_plugins = ["tests.fixtures.llm_agent_mock"]

PERGUNTA = "Que riscos climáticos enfrenta Cabo Verde?"


def _prompt() -> LoadedPrompt:
    return LoadedPrompt(name="orchestrator_system", version="1.0.0", template="Q: {question}")


def _estado(**overrides) -> dict:
    estado = _base_state(PERGUNTA, **overrides)
    estado["rewritten"] = RewrittenQuestion(
        standalone_question=PERGUNTA,
        used_history=False,
        confidence=1.0,
        intents=[QuestionIntent(text=PERGUNTA, in_scope=True, countries=["Cabo Verde"])],
    )
    return estado


def test_the_flag_is_off_by_default():
    """A configuração que serve pedidos é a SELETIVA. Uma flag de avaliação
    ligada por omissão muda produção sem ninguém decidir."""
    with patch.dict("os.environ", {}, clear=False):
        import os

        os.environ.pop("FORCE_RETRIEVAL", None)
        assert not context_rag.force_retrieval()


@pytest.mark.asyncio
async def test_with_the_flag_off_nothing_changes(mock_agent_llm):
    """A metade mais importante: sem a flag, o agente escolhe como sempre."""
    mock_agent_llm.queue_tool_call(
        "resolve_countries_in_question", {"mentions": ["Cabo Verde"]}, call_id="call_1"
    )
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "false", "PRERESOLVE_ENABLED": "false"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(_estado())
    assert resultado["pending_tool_call"]["name"] == "resolve_countries_in_question"


@pytest.mark.asyncio
async def test_with_the_flag_on_the_corpus_is_searched_first_and_the_model_is_not_asked():
    """A chamada é montada pelo SERVIDOR — mesma disciplina do
    `_forced_clarification_call`: o modelo não tem turno para decidir.

    E não gasta uma chamada ao modelo. O custo que a H2a mede nas factuais é o
    da recuperação; acrescentar-lhe um turno de modelo que a condição seletiva
    não paga media outra coisa."""
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "true", "PRERESOLVE_ENABLED": "false"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock(side_effect=AssertionError)) as llm,
    ):
        resultado = await orchestrator.agent_step(_estado())
    llm.assert_not_awaited()
    pendente = resultado["pending_tool_call"]
    assert pendente["name"] == "search_esg_documents"
    assert pendente["arguments"]["query"] == PERGUNTA
    # O sistema foi semeado: a pergunta tem de chegar ao modelo na iteração
    # seguinte, senão o resultado forçado chega sem pergunta nenhuma.
    assert resultado["messages"][0]["role"] == "system"
    # E a chamada aparece na transcrição como qualquer outra, para o resultado
    # poder ser lido pelo `execute_tool` sem caminho novo.
    assert resultado["messages"][-1]["tool_calls"][0]["id"] == pendente["id"]


@pytest.mark.asyncio
async def test_the_forced_call_goes_through_execute_tool_like_any_other():
    """Nenhum nó novo e nenhum campo novo no estado: a única diferença entre as
    duas condições é quem decidiu a chamada. Um caminho paralelo que injectasse
    excertos por fora mudaria mais do que uma variável — e o `retrieved_chunks`,
    a deduplicação e o grounding deixariam de ser os mesmos nas duas."""
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "true", "PRERESOLVE_ENABLED": "false"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(_estado())
    assert orchestrator.route_after_agent_step(resultado) == "execute_tool"


@pytest.mark.asyncio
async def test_the_country_filter_is_resolved_server_side():
    """Forçar SEM filtro quando o agente a faria COM filtro misturava duas
    variáveis: forçar e procurar pior. Medido (ADR 161) — uma consulta que
    nomeia dois países cai na vizinhança de um deles e o outro não passa de
    0.004 de relevância."""
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "true", "PRERESOLVE_ENABLED": "false"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(_estado())
    assert resultado["pending_tool_call"]["arguments"]["countries"] == ["CPV"]


@pytest.mark.asyncio
async def test_a_phrase_that_does_not_resolve_confidently_is_omitted_not_guessed():
    """A ferramenta já serve a pergunta sem filtro, e um código errado devolve
    MENOS excertos, calado."""
    estado = _estado()
    estado["rewritten"] = RewrittenQuestion(
        standalone_question=PERGUNTA,
        used_history=False,
        confidence=1.0,
        intents=[QuestionIntent(text=PERGUNTA, in_scope=True, countries=["Wakanda"])],
    )
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "true", "PRERESOLVE_ENABLED": "false"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(estado)
    assert "countries" not in resultado["pending_tool_call"]["arguments"]


@pytest.mark.asyncio
async def test_it_is_forced_once_per_turn(mock_agent_llm):
    """Se o agente repetir a busca por iniciativa própria, essa chamada é dele
    e a deduplicação do `execute_tool` trata-a. Forçá-la outra vez punha o turno
    a procurar em cada iteração até esgotar o orçamento."""
    mock_agent_llm.queue_tool_call("submit_final_answer", {"answer_text": "..."}, call_id="call_9")
    estado = _estado(
        messages=[
            {"role": "system", "content": "seeded"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "trace-1-forced-retrieval",
                        "type": "function",
                        "function": {"name": "search_esg_documents", "arguments": "{}"},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "trace-1-forced-retrieval", "content": "{}"},
        ],
        prompt_versions={"orchestrator_system": "orchestrator_system:1.0.0"},
    )
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "true", "PRERESOLVE_ENABLED": "false"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
    ):
        resultado = await orchestrator.agent_step(estado)
    assert resultado["pending_tool_call"] is None or (
        resultado["pending_tool_call"]["name"] != "search_esg_documents"
    )


def test_the_condition_is_reported_next_to_the_h3_ones():
    """Um groundedness sem a configuração ao lado não é interpretável, e
    reconstruí-la a partir da data de uma corrida é como se perdem resultados."""
    with patch.dict("os.environ", {"FORCE_RETRIEVAL": "true"}):
        assert context_rag.condition()["force_retrieval"] is True
