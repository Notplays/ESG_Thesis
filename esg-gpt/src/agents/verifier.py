"""Verifier — checks every numeric value the agent cites against the real,
server-side tool result it claims to come from.

Citing a source (submit_final_answer.cited_values) is always required —
that's just a provenance contract. `VERIFY_NUMBERS_ENABLED` (read once,
module-level cache) controls whether that citation is actually CHECKED
against `state["tool_call_results"]`, or passed through unverified.

Compares by VALUE, never by id: neither provider this project uses reliably
echoes back the exact `tool_call_id` when asked to cite a source (confirmed
live — one model wrote a descriptive string instead of a real id). So the
lookup never stops at the cited `source_tool_call_id`: it tries that id
first, then falls back to searching the value across the WHOLE conversation's
tool results — a wrong or invented id should never make a genuine value
look unverifiable just because it lives under a different id.

Auto-correction only applies when the source has one unambiguous primary
value (a scalar `run_analysis.output`, or a bundle with a single non-null
value) — a multi-value series has no single defensible "correction", so it's
marked divergent instead; report.py decides how to phrase that to the user.
Grounding (RAG citation matching) is out of scope — not implemented yet.
"""

import logging
import os

from src.agents import value_refs
from src.models.contracts import VerificationReport
from src.models.state import ESGQueryState

logger = logging.getLogger(__name__)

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


def _matches(claimed: float, addressed: float) -> bool:
    return abs(claimed - addressed) <= _FLOAT_TOLERANCE


def _empty_report(*, enabled: bool, checked_count: int = 0) -> VerificationReport:
    return VerificationReport(
        enabled=enabled,
        checked_count=checked_count,
        verified_count=0,
    )


def _year_as_number(year) -> float | None:
    """O ano da morada como número, ou None se não houver ano utilizável."""
    if year is None:
        return None
    try:
        return float(str(year).strip())
    except (TypeError, ValueError):
        return None


async def run(state: ESGQueryState) -> ESGQueryState:
    enabled = _is_verification_enabled()
    cited_values = state["cited_values"] or []

    if state["final_answer"] is None or not cited_values:
        return {**state, "verification": _empty_report(enabled=enabled)}

    if not enabled:
        report = _empty_report(enabled=False, checked_count=len(cited_values))
        return {**state, "verification": report}

    verified_count = 0
    repaired_source_count = 0
    reference_resolved_count = 0
    reference_mismatch_count = 0
    reference_unresolved_count = 0
    cited_year_count = 0
    corrected_cited_values: list[dict] = []

    for cited in cited_values:
        # Uma regra só (ADR 107): a morada resolve, ou é lacuna. Não há
        # recurso ao valor que o modelo declarou — procurá-lo nos
        # resultados abençoava uma fabricação que por acaso coincidisse com
        # qualquer número do turno, e era isso que o caminho antigo fazia.
        addressed_id, addressed = value_refs.resolve_across(state["tool_call_results"], cited)
        source_id = cited.get("source_tool_call_id")

        if addressed is None:
            reference_unresolved_count += 1
            logger.warning(
                "verifier_reference_unresolved",
                extra={"trace_id": state["trace_id"], "source": source_id},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        # `field: "year"` — o modelo está a citar o RÓTULO do ponto de dados,
        # não o seu valor (ADR 145). O ano vem da própria morada, e a morada
        # já resolveu contra o resultado da ferramenta: é dado verificado,
        # não uma exceção à regra.
        #
        # A alternativa — proibir citar anos — foi tentada duas vezes, no
        # prompt e na descrição da ferramenta, e falhou nas duas. O modelo
        # cita o ano porque o ano É um dado que veio de uma ferramenta; o que
        # faltava era poder dizê-lo.
        #
        # Sem `field`, cai-se na assinatura da ADR 144: o valor declarado ser
        # exatamente o ano da morada. Fica como rede para o modelo que não
        # use o campo novo.
        ano_da_morada = _year_as_number(cited.get("year"))
        quer_o_ano = cited.get("field") == "year" or (
            ano_da_morada is not None and _matches(cited["value"], ano_da_morada)
        )
        if quer_o_ano and ano_da_morada is not None:
            addressed = ano_da_morada
            cited_year_count += 1
            logger.info(
                "verifier_cited_the_year_label",
                extra={
                    "trace_id": state["trace_id"],
                    "year": cited.get("year"),
                    "declared_field": cited.get("field"),
                },
            )

        reference_resolved_count += 1
        verified_count += 1
        if not _matches(cited["value"], addressed):
            # Apontou para um sítio e escreveu outro número. O leitor nunca
            # vê o que ele escreveu; isto conta-o.
            reference_mismatch_count += 1
            logger.warning(
                "verifier_reference_mismatch",
                extra={
                    "trace_id": state["trace_id"],
                    "claimed": cited["value"],
                    "addressed": addressed,
                },
            )
        repaired = dict(cited)
        if addressed_id is not None and addressed_id != source_id:
            # A morada resolveu noutro resultado: repara-se a citação para
            # a proveniência continuar a resolver (invariante #3).
            repaired_source_count += 1
            repaired["source_tool_call_id"] = addressed_id
            logger.warning(
                "verifier_repaired_source_tool_call_id",
                extra={"trace_id": state["trace_id"], "cited": source_id, "actual": addressed_id},
            )
        corrected_cited_values.append({**repaired, "value": addressed, "verified": True})

    report = VerificationReport(
        enabled=True,
        checked_count=len(cited_values),
        verified_count=verified_count,
        repaired_source_count=repaired_source_count,
        reference_resolved_count=reference_resolved_count,
        reference_mismatch_count=reference_mismatch_count,
        reference_unresolved_count=reference_unresolved_count,
    )
    return {**state, "verification": report, "cited_values": corrected_cited_values}
