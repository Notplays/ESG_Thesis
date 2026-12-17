"""H1 exploratory arm C1b: the arithmetic in a separate short-prompt LLM call.

Same as C1 (no sandbox, no verifier) except where the calculation happens, so
the tool exists only with the sandbox off AND the flag on, and the prompt
variant differs from C1's only in the calculation paragraph."""

import pathlib
from unittest.mock import AsyncMock, patch

import pytest

from src.agents import orchestrator, tools_registry
from src.models.contracts import CalculatorResult
from src.tools import llm, prompts

_PROMPTS = pathlib.Path(__file__).resolve().parents[2] / "src" / "agents" / "prompts"


def _nomes(env: dict) -> set[str]:
    with patch.dict("os.environ", env):
        return {
            e["function"]["name"]
            for e in orchestrator._ferramentas_para({"history_call_results": []})
        }


def test_calculate_is_offered_only_without_sandbox_and_with_the_flag():
    assert "calculate" not in _nomes({"SANDBOX_ENABLED": "true", "CALC_LLM_ENABLED": "true"})
    assert "calculate" not in _nomes({"SANDBOX_ENABLED": "false", "CALC_LLM_ENABLED": "false"})
    com = _nomes({"SANDBOX_ENABLED": "false", "CALC_LLM_ENABLED": "true"})
    sem = _nomes({"SANDBOX_ENABLED": "false", "CALC_LLM_ENABLED": "false"})
    # One variable: the rest of the C1 tool list is untouched.
    assert com - sem == {"calculate"}


def test_prompt_variant_is_chosen_only_in_the_arm():
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "false", "CALC_LLM_ENABLED": "true"}):
        assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_CALCULADORA_LLM
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "false", "CALC_LLM_ENABLED": "false"}):
        assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_SEM_SANDBOX
    with patch.dict("os.environ", {"SANDBOX_ENABLED": "true", "CALC_LLM_ENABLED": "true"}):
        assert orchestrator._nome_do_prompt() == orchestrator.ORCHESTRATOR_PROMPT_NAME


def test_prompt_variant_differs_from_c1_only_in_the_calculation_paragraph():
    import difflib

    c1 = (_PROMPTS / "orchestrator_system_mental_arithmetic_v1.1.0.md").read_text().splitlines()
    c1b = (_PROMPTS / "orchestrator_system_llm_calculator_v1.0.0.md").read_text().splitlines()
    blocos = [op for op in difflib.SequenceMatcher(None, c1, c1b).get_opcodes() if op[0] != "equal"]
    # Every change inside one paragraph: a dozen lines at most from first to last.
    assert blocos and blocos[-1][2] - blocos[0][1] <= 12


@pytest.mark.asyncio
async def test_calculate_sends_only_the_task_and_values_and_returns_the_result():
    carregado = prompts.LoadedPrompt(
        name="calculator_llm", version="1.0.0", template="T: {task}\nV:\n{values}"
    )
    conclusao = llm.LLMCompletion(
        parsed=CalculatorResult(result=1.5235, working="2621.93 / 1720.97"),
        model_version="m",
        token_usage={"total_tokens": 42},
    )
    with (
        patch.object(prompts, "get_active_prompt", AsyncMock(return_value=carregado)),
        patch.object(llm, "complete", AsyncMock(return_value=conclusao)) as chamada,
    ):
        r = await tools_registry.calculate(
            {
                "task": "ratio Poland / Portugal",
                "values": [
                    {"label": "POL 2024", "value": 2621.93},
                    {"label": "PRT 2024", "value": 1720.97},
                ],
            },
            {"prompt_versions": {}, "token_usage": {}},
        )
    enviado = chamada.call_args.args[0]
    assert enviado == "T: ratio Poland / Portugal\nV:\n- POL 2024: 2621.93\n- PRT 2024: 1720.97"
    assert r.content["result"] == 1.5235
    assert r.state_updates["token_usage"]["calculate"] == 42
