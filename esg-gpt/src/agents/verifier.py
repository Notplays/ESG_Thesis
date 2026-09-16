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
from typing import Any

from src.agents import value_refs
from src.models.contracts import VerificationReport
from src.models.state import ESGQueryState

logger = logging.getLogger(__name__)

_NUMERIC_TYPES = (int, float)
_FLOAT_TOLERANCE = 1e-6

_verify_enabled: bool | None = None
_verification_mode: str | None = None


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
    """All numbers in a tool result, walked recursively (bool excluded —
    it's an int subclass in Python)."""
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
    """A source's single unambiguous value, when one exists — the only
    case where auto-correction is defensible instead of marking divergent."""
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


_ADDRESS_FIELDS = ("country_code", "indicator_code", "year")


def _has_address(cited: dict, tool_call_results: dict[str, dict] | None = None) -> bool:
    """Whether the model addressed a specific number. The call id alone is
    not an address — every citation has always carried one, and treating it
    as such would turn every legacy citation into an unfilled gap.

    The exception is a computed value: a run_analysis output has no country
    and no year, so the call itself is the address (ADR 103)."""
    if not is_construction_mode():
        return False
    if any(cited.get(field) for field in _ADDRESS_FIELDS):
        return True
    return tool_call_results is not None and value_refs.addresses_analysis(tool_call_results, cited)


def is_construction_mode() -> bool:
    """Which verification ARCHITECTURE this run uses (H1b, ADR 103).

    `construction` — the model addresses a number and the server writes it;
    a fabricated figure has no channel to the reader, and a bad address
    becomes a visible gap.
    `detection` — the model writes the number and the server checks it
    against the source; a fabricated figure reaches the reader, flagged.

    A flag rather than two code paths: §7.4 isolates one variable at a
    time, and the two conditions must otherwise share the whole pipeline.
    Defaults to construction — the behaviour in force."""
    global _verification_mode
    if _verification_mode is None:
        _verification_mode = os.environ.get("VERIFICATION_MODE", "construction").strip().lower()
    return _verification_mode != "detection"


def _is_error_result(result: dict) -> bool:
    """Never `"error" in result` — run_analysis results always have an
    `error` key (None on success); fetch_*/resolve_* tools omit it entirely
    when they succeed. Only the VALUE tells success from failure."""
    return bool(result.get("error"))


def _source_containing(claimed: float, tool_call_results: dict[str, dict]) -> str | None:
    """The id of a real tool result that actually contains this number.

    Searches the whole pool of results from this conversation, not just
    the one a source_tool_call_id points at — that id may be wrong or
    invented. Observed live: the model cited "call_5" for a value whose
    real source was "call_AmBQ7x46RK7VmrOnemV24j4g"; the number was
    genuine, the citation was not.

    Returning the id rather than a bool is what lets the caller REPAIR
    the citation instead of merely tolerating it. Tolerating it kept
    invariant #1 (the number came from a tool) but silently broke
    invariant #3: report.py resolves tool_name and data_snapshot_id
    THROUGH the cited id, so a fabricated id produced a lineage entry
    with both fields null — an answer that claimed provenance it did not
    have. When several results contain the same number, any of them is a
    truthful source; the first is taken, deterministically."""
    for tool_call_id, result in tool_call_results.items():
        if not _is_error_result(result) and _matches(claimed, _real_numbers(result)):
            return tool_call_id
    return None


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
    repaired_source_count = 0
    reference_resolved_count = 0
    reference_mismatch_count = 0
    reference_unresolved_count = 0
    corrections: list[dict] = []
    corrected_cited_values: list[dict] = []

    for cited in cited_values:
        claimed = cited["value"]
        source_id = cited.get("source_tool_call_id")
        source = state["tool_call_results"].get(source_id)
        source_is_usable = source is not None and not _is_error_result(source)

        # ADR 103: the address wins over the declared number. Reading the
        # value out of the result is what makes a fabricated figure
        # impossible rather than merely flagged — there is no path by which
        # the model's own digits reach the reader.
        # Only when the model actually addressed a number. The call id
        # alone has always been part of every citation, so treating it as
        # an address would silently reroute legacy citations — turning a
        # correction (counted, audited) into a quiet "verified".
        # Searched across every result of the turn, not only the one named:
        # live measurement showed the model naming a DESCRIPTION instead of
        # an id ("call_fetch_indicator_data") while getting country,
        # indicator and year exactly right. Keying on the id it names made
        # every citation a gap.
        addressed_id, addressed = (
            value_refs.resolve_across(state["tool_call_results"], cited)
            if _has_address(cited, state["tool_call_results"])
            else (None, None)
        )
        if addressed is not None:
            reference_resolved_count += 1
            if not _matches(claimed, [addressed]):
                # The model pointed at one number and typed another. The
                # reader never sees the typed one; this counts it.
                reference_mismatch_count += 1
                logger.warning(
                    "verifier_reference_mismatch",
                    extra={
                        "trace_id": state["trace_id"],
                        "claimed": claimed,
                        "addressed": addressed,
                    },
                )
            verified_count += 1
            repaired = dict(cited)
            if addressed_id is not None and addressed_id != source_id:
                # The address resolved somewhere else: repair the citation
                # so lineage still reaches the tool and the snapshot behind
                # it (invariant #3).
                repaired_source_count += 1
                repaired["source_tool_call_id"] = addressed_id
                logger.warning(
                    "verifier_repaired_source_tool_call_id",
                    extra={
                        "trace_id": state["trace_id"],
                        "cited": source_id,
                        "actual": addressed_id,
                    },
                )
            corrected_cited_values.append({**repaired, "value": addressed, "verified": True})
            continue

        if _has_address(cited, state["tool_call_results"]):
            # An address was given and it pointed at nothing. Never fall
            # back to the declared value: the placeholder stays unfilled and
            # the gap is visible, which is the failure mode this mechanism
            # exists to produce.
            reference_unresolved_count += 1
            logger.warning(
                "verifier_reference_unresolved",
                extra={"trace_id": state["trace_id"], "source": source_id},
            )
            corrected_cited_values.append({**cited, "verified": False, "unresolved": True})
            continue

        if source_is_usable and _matches(claimed, _real_numbers(source)):
            verified_count += 1
            corrected_cited_values.append({**cited, "verified": True})
            continue

        real_source = _source_containing(claimed, state["tool_call_results"])
        if real_source is not None:
            # source_tool_call_id was wrong or invented, but the value
            # itself is real. The number is verified — never penalized for
            # a bad citation — and the citation is REPAIRED to the result
            # that actually holds it, so lineage can still resolve the
            # tool name and the data snapshot behind it (invariant #3).
            repaired_source_count += 1
            logger.warning(
                "verifier_repaired_source_tool_call_id",
                extra={
                    "trace_id": state["trace_id"],
                    "cited": source_id,
                    "actual": real_source,
                },
            )
            verified_count += 1
            corrected_cited_values.append(
                {**cited, "source_tool_call_id": real_source, "verified": True}
            )
            continue

        primary = _primary_value(source) if source_is_usable else None
        if primary is not None:
            corrected_count += 1
            corrections.append(
                {
                    "source_tool_call_id": source_id,
                    "claimed": claimed,
                    "actual": primary,
                    # Lets report.py tell apart a correction the reader
                    # would have seen (the model wrote the digits itself)
                    # from one filled into a placeholder before rendering.
                    "placeholder": cited.get("placeholder"),
                }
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
        repaired_source_count=repaired_source_count,
        reference_resolved_count=reference_resolved_count,
        reference_mismatch_count=reference_mismatch_count,
        reference_unresolved_count=reference_unresolved_count,
        corrections=corrections,
    )
    return {**state, "verification": report, "cited_values": corrected_cited_values}
