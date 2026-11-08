"""Três causas distintas deixam de partilhar o mesmo `terminal_reason`.

Isto não é arrumação: o avaliador EXCLUI do denominador o que não é uma
resposta do sistema — um timeout, um 429 esgotado (ADR 182) — e enquanto o
`SchemaRefused` e o `openai.APIError` escreviam o mesmo `llm_timeout`, um 400
causado pelo nosso código era reportado como "o provider limitou-nos" e saía da
medição em silêncio. Foi o que aconteceu (ADR 269): um id de tool_call com 71
caracteres contra o tecto de 64 da API degradou quatro casos derivados, e o
artefacto chamou-lhes `provider_rate_limit`.
"""

from unittest.mock import AsyncMock, patch

import httpx
import openai
import pytest

from src.agents import orchestrator, report
from src.models.contracts import QuestionIntent, RewrittenQuestion
from src.tools import llm
from src.tools.prompts import LoadedPrompt
from tests.unit.test_orchestrator import _base_state

PERGUNTA = "How did CO2 emissions change in Brazil?"


def _prompt() -> LoadedPrompt:
    return LoadedPrompt(name="orchestrator_system", version="1.0.0", template="Q: {question}")


def _estado() -> dict:
    estado = _base_state(PERGUNTA)
    estado["rewritten"] = RewrittenQuestion(
        standalone_question=PERGUNTA,
        used_history=False,
        confidence=1.0,
        language="en",
        intents=[QuestionIntent(text=PERGUNTA, in_scope=True)],
    )
    return estado


def _bad_request() -> openai.BadRequestError:
    """O erro REAL que degradou os quatro casos."""
    pedido = httpx.Request("POST", "https://example.invalid/chat/completions")
    corpo = {
        "message": (
            "Invalid 'messages[1].tool_calls[0].id': string too long. Expected a string "
            "with maximum length 64, but got a string with length 71 instead."
        ),
        "type": "invalid_request_error",
        "code": "string_above_max_length",
    }
    return openai.BadRequestError(
        "Invalid 'messages[1].tool_calls[0].id': string too long",
        response=httpx.Response(400, request=pedido, json={"error": corpo}),
        body=corpo,
    )


async def _degradado_por(exc: Exception) -> dict:
    with (
        patch.dict("os.environ", {"FORCE_RETRIEVAL": "false", "PRERESOLVE_ENABLED": "false"}),
        patch("src.tools.prompts.get_active_prompt", AsyncMock(return_value=_prompt())),
        patch("src.tools.llm_agent.agent_step", AsyncMock(side_effect=exc)),
        patch("src.agents.orchestrator._record_audit_event", AsyncMock()) as audit,
    ):
        resultado = await orchestrator.agent_step(_estado())
    resultado["_audit"] = [c.args[1] for c in audit.await_args_list]
    return resultado


# --- as três causas, três motivos ------------------------------------------


@pytest.mark.asyncio
async def test_o_timeout_continua_a_ser_llm_timeout():
    """A metade que não pode mudar: um timeout e um 429 esgotado NÃO são uma
    resposta do sistema àquela pergunta, e continuam fora do denominador."""
    resultado = await _degradado_por(TimeoutError("demorou"))
    assert resultado["terminal_reason"] == "llm_timeout"
    assert "llm_timeout" in resultado["_audit"]


@pytest.mark.asyncio
async def test_um_400_e_llm_api_error_e_nao_llm_timeout():
    """O defeito que estava escondido. Um pedido RECUSADO pelo provider é quase
    sempre um bug nosso — este era um id 7 caracteres acima do tecto."""
    resultado = await _degradado_por(_bad_request())
    assert resultado["terminal_reason"] == "llm_api_error"
    assert "llm_api_error" in resultado["_audit"]


@pytest.mark.asyncio
async def test_o_schema_recusado_tem_motivo_proprio():
    """O modelo RESPONDEU e a resposta não cabe no contrato, depois dos
    re-asks. É um resultado do sistema, não indisponibilidade."""
    resultado = await _degradado_por(llm.SchemaRefused("não cabe"))
    assert resultado["terminal_reason"] == "schema_refused"
    assert "schema_refused" in resultado["_audit"]


# --- o que o arnês faz com eles --------------------------------------------


def test_so_o_llm_timeout_sai_do_denominador():
    from evals import runner

    assert "llm_timeout" not in runner._AVARIAS_NOSSAS
    assert {"llm_api_error", "schema_refused"} == runner._AVARIAS_NOSSAS


def test_uma_avaria_nossa_aparece_como_falha_com_o_nome():
    """Contada E nomeada: um `status degraded` sozinho não diz que a causa foi
    um pedido malformado nosso, e foi por isso que o bug de hoje passou por
    quatro casos sem ninguém o ver."""
    from evals import runner

    obs = runner.Observacao(id="D-02")
    obs.motivo_terminal = "llm_api_error"
    r = runner.avaliar({"id": "D-02"}, obs)
    assert r.nao_avaliado is None, "uma avaria nossa NÃO sai do denominador"
    assert any("llm_api_error" in f for f in r.falhas), r.falhas


def test_o_429_continua_a_nao_ser_avaliado():
    """A outra metade: o que é indisponibilidade do provider continua fora, ou
    misturava-se a quota com o comportamento medido (ADR 182)."""
    from evals import runner

    obs = runner.Observacao(id="D-02")
    obs.motivo_terminal = "llm_timeout"
    obs.limitado_pelo_provider = True
    r = runner.avaliar({"id": "D-02"}, obs)
    assert r.nao_avaliado == "provider_rate_limit"
    assert not r.falhas


# --- e para quem lê a resposta ---------------------------------------------


def test_os_tres_motivos_dao_a_mesma_frase_ao_utilizador():
    """A separação é de medição, não de texto: a pessoa não tem o que fazer com
    a diferença entre o provider não responder, recusar o pedido e devolver
    algo fora do contrato — é avaria, nas três."""
    frases = set()
    for motivo in ("llm_timeout", "llm_api_error", "schema_refused"):
        estado = _base_state(PERGUNTA)
        estado["terminal_reason"] = motivo
        frases.add(report._degraded_message(estado))
    assert len(frases) == 1, frases


def test_os_motivos_novos_contam_como_infraestrutura():
    """A categoria com que a §7.2 agrupa falhas. Sem a entrada, um motivo novo
    cai no balde errado — ou em nenhum."""
    assert report.TOOL_FAILURE_AXIS["llm_api_error"] == "infrastructure"
    assert report.TOOL_FAILURE_AXIS["schema_refused"] == "infrastructure"
