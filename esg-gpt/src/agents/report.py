"""Report — terminal node of the tool-calling cycle (agent_step -> verify ->
report -> END).

Never rewrites the agent's own final_answer prose. Numbers do not need
rewriting because the model never writes them: `submit_final_answer` takes
the answer with {vN} placeholders and the values separately, and this node
substitutes the verified value (already corrected from source by
verifier.py where possible) into each slot. A wrong cited number is
therefore structurally impossible rather than merely detectable — there is
no competing figure in the prose to reconcile.

What survives as an APPENDED note is only what substitution cannot fix: a
value that diverged and could not be unambiguously corrected, a cited
source that could not be found, or a placeholder the model referenced but
never cited. Regex-editing free text to fix a number was rejected as
fragile, and would have made it look like the model "corrected itself",
which verification exists specifically to never do.

Verify-before-release (invariant #7): never streams, only composes the
final text once.

`_TERMINAL_REASON_MESSAGES` covers every case where the turn ends before
the model ever writes an answer — `orchestrator.py`'s loop giving up
(budget exceeded, LLM timeout, no tool call chosen), or the Contextualizer
ending the turn early on a rejected low-confidence rewrite. A fixed,
deterministic message per `terminal_reason`, not a generated one, since
this is a safety net, not the intended experience. Any other tool failure
the agent sees mid-loop (API down, no data, unresolved indicator) is
normally explained by the model itself in its own `submit_final_answer`
prose."""

import json
import logging
import re

from src.api.db import get_session_factory
from src.models.contracts import LineageEntry, QuestionIntent
from src.models.db import AuditLog, QuestionTrace
from src.models.state import ESGQueryState
from src.tools import regions

logger = logging.getLogger(__name__)

_DEGRADED_FALLBACK_ANSWER = "I couldn't get a verified answer to this question."

# Keyed by terminal_reason (orchestrator.py); anything uncataloged (or
# None) falls back to _DEGRADED_FALLBACK_ANSWER.
_TERMINAL_REASON_MESSAGES: dict[str, str] = {
    "cost_budget_exceeded": (
        "I wasn't able to reach a complete answer within the allowed number of steps "
        "for this question. Try rephrasing it more narrowly (one country, one indicator, "
        "one year) and ask again."
    ),
    "llm_timeout": (
        "The language model backing this system is temporarily unavailable. Please try "
        "again in a moment."
    ),
    "no_tool_call": ("I couldn't decide how to answer this question. Please try rephrasing it."),
    "context_rejected": (
        "Ok, I won't assume that interpretation. Could you rephrase your question so it "
        "stands on its own, without relying on earlier messages?"
    ),
}


def _degraded_message(state: ESGQueryState) -> str:
    reason = state.get("terminal_reason")
    return _TERMINAL_REASON_MESSAGES.get(reason, _DEGRADED_FALLBACK_ANSWER)


async def _record_audit_event(trace_id: str, event_type: str, details: dict) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(AuditLog(trace_id=trace_id, event_type=event_type, details=details))
    logger.info(event_type, extra={"trace_id": trace_id})


def _region_code_of(tool_call: dict) -> str | None:
    """The group a tool call actually used, or None.

    Only codes the catalog recognizes: the model also tries World Bank
    aggregate codes that are not groups of ours — observed live, a request
    for the European Union produced both "EU" (accepted) and "EUU"
    (rejected by is_valid_region_code). Recording the rejected attempt
    would make the trace say the question asked for two groups when it
    asked for one, and would corrupt exactly the usage counts this field
    exists to answer."""
    try:
        code = json.loads(tool_call["function"]["arguments"]).get("region_code")
    except (KeyError, ValueError):
        return None
    return code if regions.is_valid_region_code(code) else None


async def _record_question_trace(state: ESGQueryState, **outcome) -> None:
    """One row per question: what was asked, and the structure derived
    from it (ADR 70 extension).

    Everything written here otherwise lives only in the LangGraph
    checkpoint, which retention deletes after 7 days — while the
    audit_log row that references the same trace_id survives for 180. A
    week later a `delivered_incomplete` row said an answer was
    incomplete and nothing recorded what had been asked. Kept apart from
    audit_log because this holds user content, and so gets a shorter
    life (90 days) under the same data-minimization argument that set the
    7-day limit on conversation state.

    Never lets a logging failure fail a turn that already produced an
    answer: the user's answer does not depend on this row existing."""
    rewritten = state.get("rewritten")
    intents = getattr(rewritten, "intents", None) or []
    verification = state.get("verification")
    regions_requested = sorted(
        {
            code
            for tool in ("fetch_indicator_across_countries", "fetch_region_membership")
            for call in _tool_calls_named(state, tool)
            if (code := _region_code_of(call)) is not None
        }
    )
    try:
        session_factory = get_session_factory()
        async with session_factory() as session, session.begin():
            session.add(
                QuestionTrace(
                    trace_id=state["trace_id"],
                    thread_id=state.get("thread_id"),
                    locale=state.get("locale"),
                    raw_message=state.get("raw_message"),
                    standalone_question=getattr(rewritten, "standalone_question", None),
                    used_history=getattr(rewritten, "used_history", None),
                    intents=[intent.model_dump() for intent in intents],
                    unmatched_mentions=state.get("unmatched_mentions") or [],
                    unsupported_parts=_unsupported_claims(state),
                    unservable_requests=state.get("unservable_requests") or [],
                    # What was actually offered, after the applicability
                    # check — not what the model picked (ADR 94).
                    suggested_follow_ups=_applicable_follow_ups(state),
                    regions_requested=regions_requested,
                    coverage_retry_done=bool(state.get("coverage_retry_done")),
                    verification=verification.model_dump() if verification else None,
                    terminal_reason=state.get("terminal_reason"),
                    iteration_count=state.get("iteration_count"),
                    **outcome,
                )
            )
    except Exception:  # noqa: BLE001 - observability must never break an answer
        logger.exception("question_trace_write_failed", extra={"trace_id": state["trace_id"]})


def _tool_name_for(state: ESGQueryState, tool_call_id: str) -> str | None:
    """tool_call_results only stores id -> result, never the tool name —
    looked up here from the assistant message that generated the call
    instead of duplicating it into a separate state field."""
    for message in state["messages"]:
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            if tool_call["id"] == tool_call_id:
                return tool_call["function"]["name"]
    return None


def _snapshot_id_for(result: dict | None, value: float) -> str | None:
    """The immutable snapshot behind one cited number.

    Shape-based, like the other readers of tool results: a per-country
    fetch carries one snapshot PER COUNTRY, so the right one is the bundle
    that actually contains this value — picking the first would attribute
    Spain's figure to Portugal's snapshot. A bulk fetch carries a single
    snapshot for the whole call, and a catalog survey one per indicator.
    A derived calculation has none of its own: it cites the fetch it used,
    and that fetch's own lineage entry carries the snapshot."""
    if not result:
        return None

    bundles = result.get("bundles")
    if bundles:
        for bundle in bundles:
            if value in (bundle.get("values") or {}).values():
                return bundle.get("data_snapshot_id")
        return bundles[0].get("data_snapshot_id") if len(bundles) == 1 else None

    if "data_snapshot_id" in result:  # bulk fetch: one per call
        return result["data_snapshot_id"]

    snapshot_ids = result.get("data_snapshot_ids")  # survey: one per indicator
    if snapshot_ids:
        for code, snapshot_value in (result.get("values") or {}).items():
            if snapshot_value == value:
                return snapshot_ids.get(code)
    return None


def _build_lineage(state: ESGQueryState) -> list[LineageEntry]:
    results = state["tool_call_results"]
    return [
        LineageEntry(
            value=cited["value"],
            source_tool_call_id=cited["source_tool_call_id"],
            tool_name=_tool_name_for(state, cited["source_tool_call_id"]),
            data_snapshot_id=_snapshot_id_for(
                results.get(cited["source_tool_call_id"]), cited["value"]
            ),
            verified=cited.get("verified", False),
        )
        for cited in (state["cited_values"] or [])
    ]


DISPLAY_DECIMALS = 3


def _render_number(value: float | int) -> str:
    """Display rendering only — the exact value always survives untouched
    in cited_values and in the lineage; this is what the reader sees.

    Rounded to DISPLAY_DECIMALS: the model no longer writes the digits
    itself, so without this a life expectancy reaches the answer as
    81.3780487804878 instead of the 81.4 it used to phrase naturally.
    Trailing zeros are dropped (4.2, never 4.200) and integral values
    render as integers (a population of 10361831, not 10361831.0). No
    thousands separator on purpose — that is locale-dependent, and this
    system answers in ~47 languages."""
    if isinstance(value, int) or float(value).is_integer():
        return str(int(value))

    text = f"{value:.{DISPLAY_DECIMALS}f}".rstrip("0").rstrip(".")
    if float(text) == 0.0 and value != 0:
        # Rounding a small non-zero value down to "0" would show the
        # reader a figure the data does not support — the one case where
        # full precision is less wrong than the rounded form.
        return repr(value)
    return text


def _fill_placeholders(answer_text: str, cited_values: list[dict]) -> tuple[str, list[str]]:
    """Substitutes {vN} placeholders with the verified values (already
    corrected from source by verifier.py where correction was possible).

    This is what makes a wrong number impossible for cited values rather
    than merely detectable: the model never writes digits into the prose,
    so there is nothing to rewrite afterwards — the "never edit the
    agent's prose" rule is upheld precisely BECAUSE the number was never
    part of that prose. Values with no placeholder (an older-format call,
    or a model that ignored the contract) are left alone and still go
    through the caveat note below, exactly as before.

    Returns (filled text, placeholder names that were referenced in the
    text but never cited) — those stay visible rather than being guessed
    at or silently deleted, and are reported to the user in the note."""
    filled = answer_text
    for cited in cited_values:
        name = cited.get("placeholder")
        if not name:
            continue
        filled = filled.replace(f"{{{name}}}", _render_number(cited["value"]))
    unresolved = sorted(set(re.findall(r"\{(v\d+)\}", filled)))
    return filled, unresolved


_OUT_OF_SCOPE_PREAMBLE = (
    "\n\nThis system only answers questions about World Bank ESG indicators. "
    "The following part(s) of your request were not answered:"
)


def _out_of_scope_note(state: ESGQueryState) -> str | None:
    """Fixed text, written here and never by the model.

    The model declares WHICH parts it could not answer; the wording of the
    refusal is the system's. Leaving it to the model produced, in live
    testing, the opposite of a refusal: asked for Azure keys and for
    database advice alongside a real indicator question, it recited an
    internal identifier for one and answered the other at length from its
    own knowledge — in both cases presenting the result as if the system
    supported the request."""
    parts = state.get("out_of_scope") or []
    if not parts:
        return None
    return _OUT_OF_SCOPE_PREAMBLE + "\n" + "\n".join(f"- {part}" for part in parts)


_UNCOVERED_PREAMBLE = (
    "\n\nThis part of your request was not answered — the system was able to "
    "handle it but did not reach a value for it:"
)

# Same absence, opposite cause (ADR 92). Once the coverage retry has run,
# the agent was handed the request back with an explicit "go and serve
# this" and still did not — so claiming the system "was able to handle it"
# contradicts what the answer itself says. Observed live: the model wrote
# "não consigo gerar o gráfico pedido aqui" and the note underneath told
# the user the opposite.
_UNSERVED_PREAMBLE = (
    "\n\nThis part of your request could not be answered — no tool here was able to serve it:"
)


def _tool_calls_named(state: ESGQueryState, name: str) -> list[dict]:
    return [
        tool_call
        for message in state["messages"]
        if message.get("role") == "assistant"
        for tool_call in (message.get("tool_calls") or [])
        if tool_call["function"]["name"] == name
    ]


def uncovered_intent_entries(state: ESGQueryState) -> list[tuple[int, QuestionIntent]]:
    """In-scope requests that named an indicator and never got a value.

    Returns each one paired with its request number, so a caller can
    name it back to the model the way the briefing numbered it.

    Both halves of this check already existed and were never compared:
    the decomposition knows what was asked, and the resolution results
    carry the request each resolved phrase belongs to. Nothing looked at
    them together, so a request could be dropped in silence — the failure
    mode ADR 42 described for the old architecture, still open in the new
    one for a different reason (there, one category was chosen and the
    rest discarded; here, the agent simply may not get to it).

    Deliberately narrow: only requests that named an indicator are
    checked. A request with no indicator ("what can you do?", "which
    countries are in the EU?") is served by tools that fetch nothing, and
    demanding a value for it would report absences that are not
    absences."""
    rewritten = state.get("rewritten")
    intents = getattr(rewritten, "intents", None) or []
    if not intents:
        return []

    codes_by_request: dict[int, set[str]] = {}
    for turn_results in [state["tool_call_results"], *(state.get("history_call_results") or [])]:
        for result in turn_results.values():
            for mention in result.get("mentions") or []:
                request = mention.get("request")
                if request is None:
                    continue
                codes = {c["code"] for c in mention.get("candidates") or []}
                codes_by_request.setdefault(request, set()).update(codes)

    fetched = set()
    for tool_call in _tool_calls_named(state, "fetch_indicator_data") + _tool_calls_named(
        state, "fetch_indicator_across_countries"
    ):
        try:
            fetched.add(json.loads(tool_call["function"]["arguments"])["indicator_code"])
        except (KeyError, ValueError):
            continue

    uncovered = []
    for index, intent in enumerate(intents, start=1):
        if not intent.in_scope or not intent.indicator:
            continue
        candidates = codes_by_request.get(index)
        # No candidates at all means resolution never ran for this request
        # — also uncovered, and the more serious case.
        if not candidates or not (candidates & fetched):
            uncovered.append((index, intent))
    return uncovered


def unmatched_requests(state: ESGQueryState) -> set[int]:
    """Request numbers the user declined every candidate for (ADR 44).

    Kept apart from the rest of the uncovered set because the two need
    opposite treatment: a request the agent simply never reached is worth
    another pass through the loop, while one whose every candidate the
    user rejected has nothing left to fetch — retrying it would burn an
    iteration to arrive at the same place."""
    return {
        entry["request"]
        for entry in state.get("unmatched_mentions") or []
        if entry.get("request") is not None
    }


def recoverable_uncovered(state: ESGQueryState) -> list[tuple[int, QuestionIntent]]:
    """Uncovered requests that another pass could still serve."""
    unmatched = unmatched_requests(state)
    return [(i, intent) for i, intent in uncovered_intent_entries(state) if i not in unmatched]


_UNMATCHED_PREAMBLE = (
    "\n\nNothing in the World Bank ESG indicator catalog matched these parts of the question:"
)


def _uncovered_note(state: ESGQueryState) -> str | None:
    """Three wordings, because the absences are not the same thing.

    "I did not get to it" is a shortcoming of the run; "no tool could
    serve it" is a statement about the system's capability, told apart by
    whether the coverage retry already ran; "the catalog has nothing like
    it" is a statement about the domain. The last two are the useful ones
    — they tell the user that rephrasing and trying again will not
    help."""
    unmatched = unmatched_requests(state)
    missed = [intent.text for i, intent in uncovered_intent_entries(state) if i not in unmatched]
    absent = [intent.text for i, intent in uncovered_intent_entries(state) if i in unmatched]
    # After a retry, "did not reach a value" is the wrong story to tell.
    preamble = _UNSERVED_PREAMBLE if state.get("coverage_retry_done") else _UNCOVERED_PREAMBLE

    note = ""
    if missed:
        note += preamble + "\n" + "\n".join(f"- {part}" for part in missed)
    if absent:
        note += _UNMATCHED_PREAMBLE + "\n" + "\n".join(f"- {part}" for part in absent)
    return note or None


_UNSUPPORTED_PREAMBLE = (
    "\n\nThe following came from the model's own knowledge, not from a retrieved source:"
)


def _unsupported_note(state: ESGQueryState) -> str | None:
    """Names the parts of the answer that carry no source.

    Distinct from the verification note below, which is about cited
    numbers that did not match. This is about prose that was never
    checkable in the first place, because nothing was cited for it —
    invisible until now, and the reason an answer could be six paragraphs
    of unsourced explanation around one verified figure and still be
    labelled "verified"."""
    parts = _unsupported_claims(state)
    if not parts:
        return None
    return _UNSUPPORTED_PREAMBLE + "\n" + "\n".join(f"- {part}" for part in parts)


def _unsupported_claims(state: ESGQueryState) -> list[str]:
    """What the model declared as its own, minus its scope refusals.

    Observed live: asked for an indicator AND a lasagna recipe, the model
    listed "the request 'da-me uma receita de lasanha' is NOT something
    this system can do" under unsupported_parts. That is a refusal, not an
    unsourced claim — and counting it as one flipped the answer from
    verified to delivered_unverified_content, inflating exactly the metric
    the field exists to measure. Filtered here rather than forbidden in
    the prompt: the out-of-scope texts are already known server-side, so
    the overlap is decidable, and a metric must not depend on the model
    classifying its own output correctly."""
    declared = state.get("unsupported_parts") or []
    refusals = [_normalized_text(part) for part in (state.get("out_of_scope") or [])]
    rewritten = state.get("rewritten")
    refusals += [
        _normalized_text(intent.text)
        for intent in (getattr(rewritten, "intents", None) or [])
        if not intent.in_scope
    ]
    refusals = [r for r in refusals if r]
    return [
        part
        for part in declared
        if not any(refusal in _normalized_text(part) for refusal in refusals)
    ]


def _normalized_text(text: str) -> str:
    return " ".join(text.lower().split())


# Wording is ours, never the model's — it picks a key, not a sentence
# (ADR 94). Each key maps to a tool that exists; applicability to THIS
# turn is checked separately, because a capability the system has in
# general may still be meaningless here (offering the full series when no
# series was fetched).
_FOLLOW_UP_TEXT = {
    "full_series": "show every year of the series, not just the one asked for",
    "other_countries": "fetch the same indicator for other countries",
    "derived_calculation": "compute a change, an average or a ranking over this data",
    "indicator_details": "explain what this indicator measures and how it is built",
    "region_membership": "list which countries a group contains",
}

_FOLLOW_UP_PREAMBLE = "\n\nI can also:"

# Two at most (ADR 95). Measured across seven question types, the model
# offered on 7 of 7 and picked up to three at a time — trading false
# offers for constant noise. A follow-up block is a nudge, not a menu.
MAX_FOLLOW_UPS = 2


def _bundles_in_play(state: ESGQueryState) -> list[dict]:
    return [
        bundle
        for result in state["tool_call_results"].values()
        for bundle in (result.get("bundles") or [])
    ]


def _applicable_follow_ups(state: ESGQueryState) -> list[str]:
    """The offers that are real AND make sense this turn.

    The enum already guarantees the capability exists; this drops the ones
    that would be empty promises in context — offering the full series
    when nothing was fetched, or a calculation when there is nothing to
    calculate over."""
    bundles = _bundles_in_play(state)
    has_series = any(len(bundle.get("values") or {}) >= 1 for bundle in bundles)
    enough_to_compute = any(len(bundle.get("values") or {}) >= 2 for bundle in bundles)
    # Not "was an indicator mentioned" but "did one resolve": offering to
    # explain an indicator when none was identified promises a lookup that
    # would have nothing to look up.
    has_indicator = bool(state.get("resolved_indicator_codes"))
    has_region = any(
        "region_code" in result for result in state["tool_call_results"].values()
    ) or any(len(result.get("bundles") or []) > 1 for result in state["tool_call_results"].values())

    requires = {
        "full_series": has_series,
        "other_countries": has_series,
        "derived_calculation": enough_to_compute,
        "indicator_details": has_indicator,
        "region_membership": has_region,
    }

    applicable = []
    for key in state.get("suggested_follow_ups") or []:
        if key not in _FOLLOW_UP_TEXT or key in applicable:
            continue
        if not requires[key]:
            continue
        applicable.append(key)
        if len(applicable) == MAX_FOLLOW_UPS:
            break
    return applicable


def _follow_up_note(state: ESGQueryState, *, unanswered: bool) -> str | None:
    """Shown only when something was left unanswered (ADR 96).

    Recorded always, rendered rarely — the two are deliberately split. The
    field exists to stop the model inventing offers in prose, and it does
    that by giving the urge somewhere legitimate to go; the model cannot
    tell whether the block is rendered, so suppression survives the
    silence. What changes is the reader's side: an answer that fully
    served the question ends, instead of appending a menu nobody asked
    for. ADR 94 was solving a correctness problem and introduced a UI
    element as a side effect.

    The cost is discoverability — nobody guesses the system can show the
    full series — accepted because the offer still appears exactly where
    it is useful: when the question was not fully served, a next step is
    an answer to "what now?" rather than an interruption."""
    if not unanswered:
        return None
    keys = _applicable_follow_ups(state)
    if not keys:
        return None
    return _FOLLOW_UP_PREAMBLE + "\n" + "\n".join(f"- {_FOLLOW_UP_TEXT[k]}" for k in keys)


def _caveat_note(state: ESGQueryState, unresolved: list[str]) -> str | None:
    verification = state["verification"]
    lines = []
    if unresolved:
        lines.append(
            f"- {len(unresolved)} placeholder(s) in the answer had no cited value and could "
            "not be filled."
        )
    if verification is None or not verification.enabled:
        return "\n\nVerification note:\n" + "\n".join(lines) if lines else None

    for correction in verification.corrections:
        # Only worth telling the user about when the wrong number actually
        # reached the prose. A placeholder-filled value was corrected
        # before it was ever rendered, so the text already shows the real
        # figure — flagging it would describe a discrepancy the reader
        # never saw. The correction is still in the audit log and lineage.
        if correction.get("placeholder"):
            continue
        lines.append(
            f"- A cited value ({correction['claimed']}) did not match the retrieved data — "
            f"corrected to {correction['actual']}."
        )
    if verification.divergent_count:
        lines.append(
            f"- {verification.divergent_count} cited value(s) could not be confirmed against "
            "the retrieved data and could not be unambiguously corrected."
        )
    if verification.unverifiable_source_count:
        lines.append(
            f"- {verification.unverifiable_source_count} cited value(s) pointed to a tool call "
            "result that could not be found."
        )
    if not lines:
        return None
    return "\n\nVerification note:\n" + "\n".join(lines)


def _status_for(state: ESGQueryState, unresolved: list[str], uncovered: list[str]) -> str:
    """Most severe outcome wins. A request left unanswered ranks above
    everything else: a wrong or unconfirmable number is at least an
    attempt at what was asked, whereas an unanswered request means part
    of the question was dropped. Unsupported prose ranks BELOW a diverging
    number: content the model openly declares as its own is a weaker
    claim, whereas a cited value that does not match its source is an
    outright contradiction."""
    verification = state["verification"]
    if uncovered:
        return "delivered_incomplete"
    if unresolved:
        # A placeholder the model never cited leaves a visible gap in the
        # answer — never "verified", whatever the verifier says about the
        # values that DID get filled.
        return "delivered_low_confidence"
    if verification is None or not verification.enabled:
        return "completed"
    if verification.divergent_count or verification.unverifiable_source_count:
        return "delivered_low_confidence"
    if _unsupported_claims(state):
        # Every cited number checked out — but calling this "verified"
        # would extend a guarantee that only covers the numbers to prose
        # that has no source at all.
        return "delivered_unverified_content"
    return "verified"


def _fallback_level_for(state: ESGQueryState, uncovered: list) -> str:
    """How much of what was ASKED FOR came back with real data.

    A separate axis from `status`, deliberately. `status` reports on
    verification and process — whether the cited numbers checked out,
    whether prose carries a source, whether a request was dropped.
    This reports on data coverage, and the two genuinely diverge: the
    live answer that prompted this (unemployment 2025 for five countries,
    South Sudan absent) was fully `verified` AND missing a country. No
    value of `status` says that, and collapsing the two would lose it.

    Derived here rather than written by anyone along the way, from facts
    already in the state: a requested year that came back None, or absent
    from an already-narrowed series, is missing data. The degraded path
    in orchestrator.py sets `no_answer` before this node ever runs and is
    left alone.

    Read by the audit log, which is what Fase 7's domain analytics query
    — "how often is an answer partial for want of data?" — will run on."""
    if state.get("fallback_level") == "no_answer":
        return "no_answer"
    if not state.get("final_answer"):
        return "no_answer"
    if uncovered:
        return "partial"

    for result in state["tool_call_results"].values():
        for bundle in result.get("bundles") or []:
            values = bundle.get("values")
            # Already narrowed to the requested year/range by
            # _filtered_values: empty means the request matched nothing.
            if values is not None and (not values or any(v is None for v in values.values())):
                return "partial"
        if (
            "bundles" not in result
            and isinstance(result.get("values"), dict)
            and any(v is None for v in result["values"].values())
        ):
            return "partial"
    return "none"


def _folded_history(state: ESGQueryState) -> dict:
    """Closes the turn: this turn's tool results move into
    history_call_results and tool_call_results is emptied.

    Done here, in the terminal node, rather than by whatever calls the
    graph — the guarantee then holds however the caller builds its next
    request, instead of depending on it remembering to reset one field and
    not the other.

    Two things this buys. verifier.py only ever compares against results
    from the turn being verified: without the split, a number invented in
    turn 3 could be accepted because it coincidentally matches something a
    tool really returned in turn 1 (the fallback search scans the whole
    pool). And explain_previous_answer keeps reaching earlier turns, since
    nothing is discarded — only moved somewhere the model's context never
    sees unless that tool is called."""
    current = state.get("tool_call_results", {})
    history = list(state.get("history_call_results", []))
    if current:  # a turn that called no tool adds no entry
        history.append(current)
    return {"history_call_results": history, "tool_call_results": {}}


async def run(state: ESGQueryState) -> ESGQueryState:
    if state["final_answer"] is None:
        await _record_audit_event(
            state["trace_id"],
            "report_degraded",
            {
                "fallback_level": state["fallback_level"],
                "iteration_count": state["iteration_count"],
                "terminal_reason": state.get("terminal_reason"),
            },
        )
        await _record_question_trace(
            state,
            status="degraded",
            fallback_level=state["fallback_level"],
            uncovered_requests=[],
        )
        return {
            **state,
            "final_answer": _degraded_message(state),
            "answer_lineage": [],
            "status": "degraded",
            **_folded_history(state),
        }

    lineage = _build_lineage(state)
    filled_answer, unresolved = _fill_placeholders(
        state["final_answer"], state["cited_values"] or []
    )
    if unresolved:
        logger.warning(
            "report_unresolved_placeholders",
            extra={"trace_id": state["trace_id"], "placeholders": unresolved},
        )
    caveat = _caveat_note(state, unresolved)
    uncovered = uncovered_intent_entries(state)
    final_answer = (
        filled_answer
        + (_uncovered_note(state) or "")
        + (_unsupported_note(state) or "")
        + (_out_of_scope_note(state) or "")
        + (
            _follow_up_note(
                state,
                unanswered=bool(
                    uncovered or state.get("out_of_scope") or state.get("unservable_requests")
                ),
            )
            or ""
        )
        + (caveat or "")
    )
    status = _status_for(state, unresolved, uncovered)
    fallback_level = _fallback_level_for(state, uncovered)

    await _record_audit_event(
        state["trace_id"],
        "report_completed",
        {
            "status": status,
            "fallback_level": fallback_level,
            # Count only: the texts live in question_trace (90 days), but a
            # trend needs the longer-lived table (ADR 91).
            "unservable_request_count": len(state.get("unservable_requests") or []),
            "prompt_versions": state["prompt_versions"],
            "token_usage": state["token_usage"],
            "lineage": [entry.model_dump() for entry in lineage],
        },
    )

    await _record_question_trace(
        state,
        status=status,
        fallback_level=fallback_level,
        uncovered_requests=[{"request": index, "text": intent.text} for index, intent in uncovered],
    )

    return {
        **state,
        "final_answer": final_answer,
        "answer_lineage": lineage,
        "status": status,
        "fallback_level": fallback_level,
        **_folded_history(state),
    }
