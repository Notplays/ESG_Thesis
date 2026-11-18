"""A segunda tentativa sobre a FRASE, com o valor verdadeiro na mão (ADR 191).

A fronteira que estes testes guardam: o modelo não julga nada aqui — reescreve.
E a reescrita só vale se MELHORAR; empatar ou piorar deixa a resposta original
com o aviso que já tinha, porque trocar um aviso por outro e chamar-lhe correção
seria pior do que não tentar.
"""

from unittest.mock import AsyncMock, patch

import pytest

from src.agents import rephrase, verifier
from src.models.contracts import RephrasedClaim
from src.tools.prompts import LoadedPrompt

_RESULTADO = {
    "call_1": {
        "indicator_code": "AG.LND.FRLS.HA",
        "bundles": [
            {
                "indicator_code": "AG.LND.FRLS.HA",
                "country_code": "PRT",
                "values": {"2024": 43381, "2025": 57136},
            }
        ],
    }
}

_PROMPT = LoadedPrompt(name="rephrase_claim", version="1.0.0", template="{findings}\n{answer_text}")


def _patched(resposta: RephrasedClaim):
    """O prompt e o LLM, ambos simulados: um teste de unidade nunca toca na BD."""
    return (
        patch.object(rephrase.prompts, "get_active_prompt", AsyncMock(return_value=_PROMPT)),
        patch.object(
            rephrase.llm,
            "complete",
            AsyncMock(return_value=type("C", (), {"parsed": resposta})()),
        ),
    )


@pytest.mark.asyncio
async def test_the_findings_tell_the_model_the_true_value_not_the_problem():
    """O texto é escrito pelo SERVIDOR a partir dos sinais, nunca pedido ao
    modelo: é a mesma regra do `role` e do `unservable_requests`."""
    texto = rephrase._findings_text(
        [{"placeholder": "v1", "claimed": 57136, "addressed": 2023}],
        [{"placeholder": "v2", "countries_named": ["POL", "ZAF"], "addressed_country": "POL"}],
    )

    assert "you expected 57136" in texto
    assert "holds 2023" in texto
    assert "That is the TRUE value" in texto
    assert "POL and ZAF" in texto
    assert "No comparison was computed" in texto


@pytest.mark.asyncio
async def test_a_rewrite_that_drops_a_placeholder_is_discarded():
    """Os marcadores são o contrato: é o servidor que os preenche. Um em falta
    deixa um número fora da resposta sem ninguém notar."""
    prompt_mock, llm_mock = _patched(
        RephrasedClaim(answer_text="Sem marcador nenhum.", cited_values=[])
    )
    with prompt_mock, llm_mock:
        assert (
            await rephrase.rephrase_once(
                answer_text="O valor foi {v1} hectares.",
                cited_values=[{"placeholder": "v1", "value": 57136}],
                desvios=[{"placeholder": "v1", "claimed": 57136, "addressed": 2023}],
                relacoes=[],
                trace_id="t",
            )
            is None
        )


@pytest.mark.asyncio
async def test_a_rewrite_that_invents_a_placeholder_is_discarded():
    """Um marcador novo chega ao leitor como um buraco: nada o preenche."""
    prompt_mock, llm_mock = _patched(
        RephrasedClaim(answer_text="Foi {v1} e também {v9}.", cited_values=[])
    )
    with prompt_mock, llm_mock:
        assert (
            await rephrase.rephrase_once(
                answer_text="O valor foi {v1} hectares.",
                cited_values=[{"placeholder": "v1", "value": 57136}],
                desvios=[{"placeholder": "v1", "claimed": 57136, "addressed": 2023}],
                relacoes=[],
                trace_id="t",
            )
            is None
        )


@pytest.mark.asyncio
async def test_an_unavailable_rewrite_is_never_an_error_of_the_turn():
    """A resposta já está escrita e já tem o seu aviso. Se a configuração ou o
    modelo não responderem, entrega-se o que havia."""
    with (
        patch.object(
            rephrase.prompts, "get_active_prompt", AsyncMock(side_effect=RuntimeError("sem BD"))
        ),
    ):
        assert (
            await rephrase.rephrase_once(
                answer_text="O valor foi {v1}.",
                cited_values=[{"placeholder": "v1", "value": 1}],
                desvios=[{"placeholder": "v1", "claimed": 1, "addressed": 2}],
                relacoes=[],
                trace_id="t",
            )
            is None
        )


def _estado(answer: str, cited: list[dict]) -> dict:
    return {
        "trace_id": "t",
        "final_answer": answer,
        "cited_values": cited,
        "tool_call_results": _RESULTADO,
        "messages": [],
        "unsupported_parts": [],
        "out_of_scope": [],
        "rewritten": None,
        "history_call_results": [],
        "iteration_count": 1,
        "fallback_level": "none",
        "prompt_versions": {},
        "token_usage": {},
        "retrieved_chunks": [],
        "locale": "pt",
    }


@pytest.mark.rephrase
@pytest.mark.asyncio
async def test_accepting_the_true_value_clears_the_material_mismatch():
    """O desvio resolve-se quando o modelo ACEITA o valor da morada — e é a
    nova passagem pelo verificador que o confirma, não a promessa da reescrita."""
    verifier._verify_enabled = True
    estado = _estado(
        "A perda foi de {v1} hectares.",
        [
            {
                "placeholder": "v1",
                "value": 43381,  # declara 2024 enquanto endereça 2025
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "year": "2025",
            }
        ],
    )
    corrigido = RephrasedClaim(
        answer_text="A perda foi de {v1} hectares.",
        cited_values=[{"placeholder": "v1", "value": 57136}],
        reason="aceitei o valor da fonte",
    )

    prompt_mock, llm_mock = _patched(corrigido)
    sem_fundamentacao = patch.object(verifier, "_score_grounding", AsyncMock(return_value=None))
    with prompt_mock, llm_mock, sem_fundamentacao:
        resultado = await verifier.run(estado)

    assert resultado["verification"].material_mismatch_count == 0
    assert resultado["prompt_versions"]["rephrase"] == "rephrase_claim:1.0.0"


@pytest.mark.rephrase
@pytest.mark.asyncio
async def test_a_rewrite_that_keeps_the_wrong_value_changes_nothing():
    """Se o modelo voltar a declarar o número que queria, a reescrita não
    resolveu nada e o aviso original fica — sem um segundo turno."""
    verifier._verify_enabled = True
    estado = _estado(
        "A perda foi de {v1} hectares.",
        [
            {
                "placeholder": "v1",
                "value": 43381,
                "source_tool_call_id": "call_1",
                "country_code": "PRT",
                "year": "2025",
            }
        ],
    )
    teimoso = RephrasedClaim(
        answer_text="A perda, note-se, foi de {v1} hectares.",
        cited_values=[{"placeholder": "v1", "value": 43381}],
        reason="mantive",
    )

    prompt_mock, llm_mock = _patched(teimoso)
    sem_fundamentacao = patch.object(verifier, "_score_grounding", AsyncMock(return_value=None))
    with prompt_mock, llm_mock, sem_fundamentacao:
        resultado = await verifier.run(estado)

    assert resultado["verification"].material_mismatch_count == 1
    # A resposta é a ORIGINAL: a reescrita que não melhora é descartada inteira.
    assert resultado["final_answer"] == "A perda foi de {v1} hectares."
    assert "rephrase" not in resultado["prompt_versions"]


@pytest.mark.asyncio
@pytest.mark.rephrase
async def test_the_rewrite_runs_at_minimal_reasoning_effort():
    """Rewriting one sentence spent 2238 output tokens and 31s at the default
    effort (ADR 300). Without this wire the constant would do nothing."""
    prompt_mock, llm_mock = _patched(
        RephrasedClaim(answer_text="O valor foi {v1} hectares.", cited_values=[])
    )
    with prompt_mock, llm_mock as mock_complete:
        await rephrase.rephrase_once(
            answer_text="O valor foi {v1} hectares.",
            cited_values=[{"placeholder": "v1", "value": 57136}],
            desvios=[{"placeholder": "v1", "claimed": 57136, "addressed": 2023}],
            relacoes=[],
            trace_id="t",
        )
    assert mock_complete.call_args.kwargs["reasoning_effort"] == "minimal"
