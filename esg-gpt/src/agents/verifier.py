"""Verifier. Fase 5 (IMPLEMENTATION_PLAN.md), proposta §5.2/§6.6. Primeira
implementação real — reformulado para a arquitetura LLM-first de
tool-calling (substitui o ADR 38, docs/decisions.md; ver o plano em
/home/david/.claude/plans/parsed-forging-tome.md).

A citação da origem de cada número (submit_final_answer.cited_values) é
SEMPRE obrigatória — isso não é a variável de H1, é só um contrato de
proveniência, equivalente ao que AnalysisResult.formula_with_values já
garante. VERIFY_NUMBERS_ENABLED (lido uma vez, cache em módulo, mesmo
padrão de src/tools/llm.py:_provider_config) decide só se essa citação é
CONFERIDA contra o resultado real guardado do lado do servidor
(state["tool_call_results"]) ou passada tal como o agente a escreveu
(desligado reproduz a condição 2 do ADR 38 original: confiar cegamente).

Compara por VALOR, nunca por ID: confirmado ao vivo (src/tools/llm_agent.py)
que nenhum dos dois fornecedores deste projeto ecoa de volta o
tool_call_id exato quando pedido para citar a origem mais tarde — e
confirmado NOVAMENTE na validação end-to-end pós-ADR 53 (Groq escreveu
`"tool_call_id_for_fetch_indicator_data"`, um texto descritivo inventado,
nunca um id real). Por isso a busca nunca para no `source_tool_call_id`
citado: primeiro tenta esse id específico (mais rápido, e é o caso comum
quando o id calha por acaso estar certo); se não bater lá, procura o
mesmo valor no CONJUNTO inteiro de `tool_call_results` desta conversa
antes de desistir — um id errado/inventado nunca deve, por si só, tornar
um valor genuíno "não verificável" quando ele está mesmo lá, só noutro
resultado. Só quando o valor não aparece em lado NENHUM é que se tenta
corrigir (a partir da fonte citada, se essa existir) ou se marca
divergente/inverificável.

Correção automática só quando a fonte tem um valor PRIMÁRIO inequívoco
(run_analysis.output escalar, ou um bundle com um único valor não-nulo) —
quando a fonte é uma série com vários valores, não existe uma única
"correção" defensável; fica marcado divergente, e é report.py (não este
módulo) que decide como redigir isso na resposta final. grounding (RAG)
fica de fora — Fase 4/context_rag.py ainda não está implementado.
"""

import os
from typing import Any

from src.models.contracts import VerificationReport
from src.models.state import ESGQueryState

_NUMERIC_TYPES = (int, float)
_FLOAT_TOLERANCE = 1e-6

_verify_enabled: bool | None = None


def _is_verification_enabled() -> bool:
    global _verify_enabled
    if _verify_enabled is None:
        _verify_enabled = os.environ.get("VERIFY_NUMBERS_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    return _verify_enabled


def _real_numbers(value: Any) -> list[float]:
    """Todos os números (bool excluído — é subclasse de int em Python)
    dentro de um resultado de ferramenta, percorrido recursivamente."""
    numbers: list[float] = []
    if isinstance(value, bool):
        return numbers
    if isinstance(value, _NUMERIC_TYPES):
        numbers.append(float(value))
    elif isinstance(value, dict):
        for v in value.values():
            numbers.extend(_real_numbers(v))
    elif isinstance(value, list):
        for v in value:
            numbers.extend(_real_numbers(v))
    return numbers


def _primary_value(source: dict) -> float | None:
    """Valor único e inequívoco de uma fonte, quando existe — o único caso
    em que uma correção automática é defensável em vez de só marcar
    divergente."""
    output = source.get("output")
    if isinstance(output, _NUMERIC_TYPES) and not isinstance(output, bool):
        return float(output)
    bundles = source.get("bundles")
    if bundles and len(bundles) == 1:
        non_null = [v for v in bundles[0]["values"].values() if v is not None]
        if len(non_null) == 1:
            return float(non_null[0])
    return None


def _matches(claimed: float, real_numbers: list[float]) -> bool:
    return any(abs(claimed - real) < _FLOAT_TOLERANCE for real in real_numbers)


def _is_error_result(result: dict) -> bool:
    """Nunca `"error" in result` — AnalysisResult (run_analysis) tem SEMPRE
    a chave `error`, mesmo no sucesso (valor None); só as ferramentas
    fetch_*/resolve_* omitem a chave inteiramente quando correm bem. Ambas
    as formas têm de ser tratadas: o que importa é o VALOR, não a
    presença da chave (achado ao vivo — um resultado de run_analysis bem
    sucedido era descartado como "não usável" antes desta correção)."""
    return bool(result.get("error"))


def _matches_anywhere(claimed: float, tool_call_results: dict[str, dict]) -> bool:
    """Todo o conjunto de resultados reais desta conversa, não só o
    apontado por um source_tool_call_id que pode estar errado/inventado."""
    return any(
        not _is_error_result(result) and _matches(claimed, _real_numbers(result))
        for result in tool_call_results.values()
    )


def _empty_report(*, enabled: bool, checked_count: int = 0) -> VerificationReport:
    return VerificationReport(
        enabled=enabled,
        checked_count=checked_count,
        verified_count=0,
        corrected_count=0,
        divergent_count=0,
        unverifiable_source_count=0,
        corrections=[],
    )


async def run(state: ESGQueryState) -> ESGQueryState:
    enabled = _is_verification_enabled()
    cited_values = state["cited_values"] or []

    if state["final_answer"] is None or not cited_values:
        return {**state, "verification": _empty_report(enabled=enabled)}

    if not enabled:
        report = _empty_report(enabled=False, checked_count=len(cited_values))
        return {**state, "verification": report}

    verified_count = 0
    corrected_count = 0
    divergent_count = 0
    unverifiable_source_count = 0
    corrections: list[dict] = []
    corrected_cited_values: list[dict] = []

    for cited in cited_values:
        claimed = cited["value"]
        source_id = cited.get("source_tool_call_id")
        source = state["tool_call_results"].get(source_id)
        source_is_usable = source is not None and not _is_error_result(source)

        if source_is_usable and _matches(claimed, _real_numbers(source)):
            verified_count += 1
            corrected_cited_values.append({**cited, "verified": True})
            continue

        if _matches_anywhere(claimed, state["tool_call_results"]):
            # source_tool_call_id estava errado/inventado, mas o valor é
            # genuíno — verificado na mesma, nunca penalizado por um id
            # mal citado (achado ao vivo, ver docstring do módulo).
            verified_count += 1
            corrected_cited_values.append({**cited, "verified": True})
            continue

        primary = _primary_value(source) if source_is_usable else None
        if primary is not None:
            corrected_count += 1
            corrections.append(
                {"source_tool_call_id": source_id, "claimed": claimed, "actual": primary}
            )
            corrected_cited_values.append({**cited, "value": primary, "verified": True})
        elif source_is_usable:
            divergent_count += 1
            corrected_cited_values.append({**cited, "verified": False})
        else:
            unverifiable_source_count += 1
            corrected_cited_values.append({**cited, "verified": False})

    report = VerificationReport(
        enabled=True,
        checked_count=len(cited_values),
        verified_count=verified_count,
        corrected_count=corrected_count,
        divergent_count=divergent_count,
        unverifiable_source_count=unverifiable_source_count,
        corrections=corrections,
    )
    return {**state, "verification": report, "cited_values": corrected_cited_values}
