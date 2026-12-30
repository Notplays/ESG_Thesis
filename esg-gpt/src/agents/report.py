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
import time
import unicodedata
from typing import Any

from sqlalchemy.exc import IntegrityError

from src.agents import grounding, tools_registry, value_refs
from src.api.db import get_session_factory
from src.i18n import catalog
from src.models.contracts import (
    CATALOG_FIELD_OF,
    CATALOG_FIELDS_OF,
    GroundingReport,
    LineageEntry,
    QuestionIntent,
)
from src.models.db import AnalysisQueueEntry, QuestionTrace
from src.models.state import ESGQueryState
from src.tools import audit, regions, resolution, token_meter

logger = logging.getLogger(__name__)


# O gpt-5-mini escreve às vezes `\u0019` em vez de `\u2019` nos argumentos JSON
# de uma ferramenta: o apóstrofo tipográfico chega como o carácter de controlo
# com o mesmo byte baixo, e o leitor via "Ill" e "I9m" (2026-12-10, em produção).
# Os seis sinais que o modelo usa voltam ao que eram; qualquer outro carácter de
# controlo sai, porque numa resposta nunca é texto.
_SINAIS_TRUNCADOS = {
    0x18: "\u2018",
    0x19: "\u2019",
    0x1C: "\u201c",
    0x1D: "\u201d",
    0x13: "\u2013",
    0x14: "\u2014",
}
_SEM_CONTROLOS = str.maketrans(
    {c: _SINAIS_TRUNCADOS.get(c) for c in range(0x20) if c not in (0x09, 0x0A, 0x0D)}
)


_MUITAS_CASAS = re.compile(r"-?\d+\.\d{5,}")


def com_as_analises_arredondadas(texto: str | None, state: ESGQueryState) -> str | None:
    """O resultado de uma análise escrito como o servidor o arredondou (ADR 445).

    O `run_analysis` passa a levar `write_as` e, numa em três corridas, a resposta
    escreveu na mesma "-0.16747644784340657". Só se troca um número com cinco ou
    mais casas que É o `output` de uma análise deste turno: nada mais muda."""
    if not texto:
        return texto
    analises = {}
    for resultado in (state.get("tool_call_results") or {}).values():
        if isinstance(resultado, dict) and resultado.get("write_as"):
            saida = resultado.get("output")
            if isinstance(saida, (int, float)) and not isinstance(saida, bool):
                analises[float(saida)] = resultado["write_as"]
    if not analises:
        return texto

    def troca(m: re.Match) -> str:
        valor = float(m.group(0))
        for saida, escrito in analises.items():
            if abs(valor - saida) <= 1e-9 * max(1.0, abs(saida)):
                return escrito
        return m.group(0)

    return _MUITAS_CASAS.sub(troca, texto)


def sem_controlos(texto: str) -> str:
    """O texto sem caracteres de controlo, com os sinais tipográficos truncados repostos."""
    return texto.translate(_SEM_CONTROLOS)


# Keyed by terminal_reason (orchestrator.py); anything uncataloged (or
# None) falls back to the generic degraded message.


_DEGRADED_KEYS = frozenset(
    {"cost_budget_exceeded", "llm_timeout", "no_tool_call", "context_rejected"}
)


def _locale(state: ESGQueryState) -> str | None:
    return state.get("locale")


# Motivos DISTINTOS para o audit e para o avaliador, a MESMA frase para quem lê
# a resposta: a pessoa não tem o que fazer com a diferença entre o provider a
# não responder, a recusar o nosso pedido e a devolver algo que não cabe no
# contrato — é avaria, nas três. A separação existe porque o arnês contava um
# 400 NOSSO como limitação do provider e tirava-o do denominador (ADR 269), e
# isso é uma questão de medição, não de texto.
_MESMA_FRASE_QUE = {
    "llm_api_error": "llm_timeout",
    "schema_refused": "llm_timeout",
}


def _degraded_message(state: ESGQueryState) -> str:
    reason = _MESMA_FRASE_QUE.get(state.get("terminal_reason"), state.get("terminal_reason"))
    key = f"degraded_{reason}" if reason in _DEGRADED_KEYS else "degraded_fallback"
    return catalog.get(key, _locale(state))


async def _record_audit_event(
    trace_id: str, event_type: str, details: dict, token_usage: dict | None = None
) -> None:
    await audit.record_event(trace_id, event_type, details, token_usage=token_usage)


async def _queue_for_analysis(state: ESGQueryState, *, reason: str) -> None:
    """Põe o turno na fila de anotação offline. NUNCA falha o turno.

    Mesma disciplina das escritas de auditoria: a resposta já está escrita e
    verificada, e perder uma linha de fila é perder uma amostra para a §7.2,
    não a resposta do utilizador. É o primeiro escritor desta tabela — existia
    desde a Fase 0 com os dois motivos previstos no comentário do modelo
    (`low_confidence_grounding | knowledge_mode`) e nenhum deles escrito.

    O payload guarda a pergunta e a resposta juntas porque é isso que a
    revisão manual da §7.2 precisa de ler para decidir se o flag estava
    correto — e o `question_trace` expira aos 90 dias."""
    try:
        session_factory = get_session_factory()
        async with session_factory() as session, session.begin():
            session.add(
                AnalysisQueueEntry(
                    trace_id=state["trace_id"],
                    reason=reason,
                    payload={
                        "question": getattr(state.get("rewritten"), "standalone_question", None)
                        or state.get("raw_message"),
                        # A prosa do MODELO, antes das notas que este nó
                        # acrescenta: é ela que a revisão julga, e o flag é
                        # determinístico a partir de `reason`.
                        "answer_prose": state.get("final_answer"),
                        "unsupported_parts": _unsupported_claims(state),
                        "corpus_outcome": _corpus_outcome(state),
                        **(
                            {"grounding": state["grounding"].model_dump()}
                            if state.get("grounding") is not None
                            else {}
                        ),
                        "locale": _locale(state),
                    },
                )
            )
        logger.info("analysis_queued", extra={"trace_id": state["trace_id"], "reason": reason})
    except Exception:  # noqa: BLE001 - a fila é para análise posterior, não para este turno
        logger.exception("analysis_queue_write_failed", extra={"trace_id": state["trace_id"]})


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


# Deterministic failure codes a tool result can carry. Stored raw, never
# pre-classified: which of these means "build a tool" and which means "fix
# the API" is a reading decision, and a re-reading should not need a
# migration. TOOL_FAILURE_AXIS below is that reading, in one place.
TOOL_FAILURE_AXIS = {
    "capability_gap": "capability",
    "too_many_surveys": "cost_guard",
    # O servidor a travar a terceira busca infrutífera. Não é avaria nem lacuna
    # de capacidade: é o corpus a não cobrir aquilo, dito uma vez em vez de
    # descoberto nove vezes (ADR 184).
    "corpus_does_not_cover_this": "cost_guard",
    "api_timeout": "infrastructure",
    "llm_timeout": "infrastructure",
    # O provider a RECUSAR o pedido (um 400), e o modelo a responder fora do
    # contrato depois dos re-asks. Avaria como o timeout, mas de origem
    # diferente: o 400 é quase sempre NOSSO.
    "llm_api_error": "infrastructure",
    "schema_refused": "infrastructure",
    "tool_execution_error": "infrastructure",
    "sandbox_error": "infrastructure",
    # Guardrails firing against a malformed tool call — the model is
    # corrected inside the loop and the answer still comes out right.
    # Counting these as failures would measure the system working as
    # designed (ADR 102).
    "unresolved_indicator_code": "agent_protocol",
    "unknown_source_tool_call_id": "agent_protocol",
    "invalid_region_code": "agent_protocol",
    "indicator_not_in_catalog": "agent_protocol",
    "incomplete_coverage": "agent_protocol",
}


def tool_failures(state: ESGQueryState) -> list[str]:
    """Error codes returned by tools in THIS turn, deduplicated.

    Scoped to this turn by reading the call ids out of `messages` (reset
    every turn) rather than out of `tool_call_results` (which carries the
    whole conversation), so a timeout in turn 1 does not keep marking
    turn 5.

    This is the deterministic half of the scope-expansion signal: we write
    these error codes ourselves, so nothing here depends on the model
    reporting its own failures. `unservable_requests` remains the
    model-declared half, and is the only source for "no tool exists at
    all" — an absent tool leaves no structure to intercept.

    Call it BEFORE the turn's messages are folded into history: on the
    state `report.run` returns, `messages` is already empty and this
    yields []. The recorder below is inside that window."""
    call_ids = {
        tool_call["id"]
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in (message.get("tool_calls") or [])
    }
    results = state.get("tool_call_results") or {}
    return sorted(
        {
            code
            for call_id in call_ids
            if isinstance(result := results.get(call_id), dict)
            and isinstance(code := result.get("error"), str)
        }
    )


# Códigos SQLSTATE do Postgres — psycopg.errors.UniqueViolation e
# ForeignKeyViolation. Literais com o nome à vista em vez de importar
# psycopg na camada de agentes, que só o conhece através do SQLAlchemy.
_UNIQUE_VIOLATION = "23505"


def _sqlstate(exc: IntegrityError) -> str | None:
    """O código do erro do driver, quando existe. Sem ele não se classifica
    — e nesse caso preserva-se a recuperação antiga, que é a conhecida."""
    return getattr(getattr(exc, "orig", None), "sqlstate", None)


async def _record_question_trace(
    state: ESGQueryState, *, answer_regime: str | None = None, **outcome
) -> None:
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
    fields: dict[str, Any] = dict(
        trace_id=state["trace_id"],
        thread_id=state.get("thread_id"),
        # The column existed from the start and was never filled, so every
        # row was unattributable: the join to audit_log worked, the join to
        # the user did not.
        user_id=state.get("user_sub"),
        locale=state.get("locale"),
        raw_message=state.get("raw_message"),
        standalone_question=getattr(rewritten, "standalone_question", None),
        used_history=getattr(rewritten, "used_history", None),
        intents=[intent.model_dump() for intent in intents],
        unmatched_mentions=state.get("unmatched_mentions") or [],
        unsupported_parts=_unsupported_claims(state),
        unservable_requests=_unservable_requests(state),
        # What was actually offered, after the applicability check — not
        # what the model picked (ADR 94).
        suggested_follow_ups=_applicable_follow_ups(state),
        # Deterministic, and the axis unservable_requests cannot carry: a
        # tool that FAILED is not a tool that is MISSING (ADR 102).
        tool_failures=tool_failures(state),
        regions_requested=regions_requested,
        coverage_retry_done=bool(state.get("coverage_retry_done")),
        verification=verification.model_dump() if verification else None,
        grounding=(g.model_dump() if (g := state.get("grounding")) is not None else None),
        tools_invoked=_tools_invoked(state),
        # None num turno degradado: sem resposta não houve regime, e "none"
        # aqui confundir-se-ia com a resposta que existe e não cita nada.
        answer_regime=answer_regime,
        terminal_reason=state.get("terminal_reason"),
        iteration_count=state.get("iteration_count"),
        latency_s=_latencia(state),
        **outcome,
    )
    try:
        await _insert_question_trace(fields)
    except IntegrityError as exc:
        if _sqlstate(exc) == _UNIQUE_VIOLATION:
            # trace_id É a chave primária, e é um por pedido HTTP (ADR 70).
            # Uma colisão significa que um cliente reutilizou o
            # X-Request-ID: repetir o insert falharia de forma idêntica, e
            # a linha que já lá está guarda uma pergunta. Registado alto
            # porque o que degrada é a auditoria, não este turno (ADR 114).
            logger.warning("question_trace_duplicate", extra={"trace_id": state["trace_id"]})
            return
        # Qualquer outro caso (incluindo não conseguir classificar): user_id
        # é chave estrangeira, e um user_sub sem linha em `users` levava a
        # linha inteira com ele. A atribuição nunca pode custar a linha.
        logger.warning("question_trace_user_unknown", extra={"trace_id": state["trace_id"]})
        try:
            await _insert_question_trace({**fields, "user_id": None})
        except Exception:  # noqa: BLE001 - observability must never break an answer
            logger.exception("question_trace_write_failed", extra={"trace_id": state["trace_id"]})
    except Exception:  # noqa: BLE001 - observability must never break an answer
        logger.exception("question_trace_write_failed", extra={"trace_id": state["trace_id"]})


def _latencia(state: ESGQueryState) -> float | None:
    """Seconds since the HTTP request that produced this answer began (ADR 414)."""
    inicio = state.get("request_started_at")
    return round(time.time() - inicio, 3) if inicio else None


async def _insert_question_trace(fields: dict[str, Any]) -> None:
    session_factory = get_session_factory()
    async with session_factory() as session, session.begin():
        session.add(QuestionTrace(**fields))


# Escalares que o SERVIDOR deriva de um resultado já buscado, em vez de os ler
# de um ponto de dados. É esta marca que faz o §7 poder separar o sandbox do
# servidor (ADR 187). A diferença entre dois países foi oferecida assim e
# RETIRADA pela medição: ver ADR 189.
_SERVER_DERIVED_FIELDS = frozenset({"count", "coverage_ratio"})
_SANDBOX_TOOL = "run_analysis"


def _computed_by(state: ESGQueryState, cited: dict) -> str:
    """Quem produziu este número — `source`, `sandbox` ou `server`.

    Derivado da ferramenta e do campo citado, nunca declarado pelo modelo: é a
    mesma regra do `role` (ADR 177). Sem esta marca, oferecer um escalar
    derivado baixaria a taxa de uso do sandbox sem deixar rasto de porquê, e a
    §7.1 leria isso como o sandbox a ser menos necessário em vez de menos
    chamado (ADR 187)."""
    resultado = (state.get("tool_call_results") or {}).get(cited.get("source_tool_call_id"))
    if isinstance(resultado, dict) and resultado.get("computed_by") == "server":
        # A divisão de um "por habitante" simples, sem código (ADR 425).
        return "server"
    if _tool_name_for(state, cited.get("source_tool_call_id")) == _SANDBOX_TOOL:
        return "sandbox"
    if (cited.get("field") or "") in _SERVER_DERIVED_FIELDS:
        return "server"
    return "source"


def refusal_outcomes(state: ESGQueryState, status: str) -> list[dict]:
    """O resultado de cada recusa deste turno: melhorou, ficou igual, ou custou.

    É a medição da H2c, e só é possível por um detalhe de desenho: a resposta
    rejeitada fica em estado (ADR 73), pelo que cada recusa é um antes-e-depois
    DENTRO do mesmo turno — sem segunda configuração, sem segunda corrida.

    Três resultados, decididos por factos e não por juízo:

      `cost_the_turn`  o turno acabou em `degraded`/`terminal_reason`. A recusa
                       consumiu as iterações que faltavam — medido no F-01
                       (ADR 207), e é o contra-exemplo que derruba o "a recusa
                       só pode melhorar" que escrevi em três ADRs.
      `rewritten`      a resposta final é DIFERENTE da rejeitada: o modelo
                       atendeu. Se ficou melhor é o avaliador que o diz, com a
                       asserção do caso — não este campo.
      `unchanged`      voltou a submeter o mesmo texto. A recusa foi lida e não
                       produziu efeito.
    """
    recusas = state.get("refusals") or []
    if not recusas:
        return []
    final = state.get("final_answer") or ""
    terminou_mal = state.get("terminal_reason") is not None or status == "degraded"
    resultados = []
    for recusa in recusas:
        if terminou_mal:
            efeito = "cost_the_turn"
        elif final.strip() and final.strip() != (recusa.get("rejected_answer") or "").strip():
            efeito = "rewritten"
        else:
            efeito = "unchanged"
        resultados.append(
            {
                "reason": recusa.get("reason"),
                "at_iteration": recusa.get("at_iteration"),
                "outcome": efeito,
                "final_status": status,
            }
        )
    return resultados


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
    """Proveniência dos números QUE O LEITOR VÊ.

    Um valor cujo endereço não resolveu (ADR 103) nunca entra na resposta —
    o seu {vN} fica visível como lacuna. Incluí-lo aqui afirmava origem para
    um número que não está lá, e produzia entradas com `tool_name=None` e
    `data_snapshot_id=None`, porque origem é precisamente o que lhe falta
    (observado em uso real, ADR 137). A rejeição continua contada em
    `verification.reference_unresolved_count` e explicada na nota: sai da
    linhagem, não do registo.

    Cada entrada leva o PAPEL do seu número: `esg` para o dado que responde à
    pergunta, `denominator` para o divisor de uma normalização. Sem isso uma
    resposta per capita tem dois números com o mesmo estatuto na proveniência
    (ADR 177)."""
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
            # Lido do RESULTADO e não do que o modelo declarou: o papel é um
            # facto sobre a ferramenta que produziu o número (ADR 177).
            role=(results.get(cited["source_tool_call_id"]) or {}).get("role") or "esg",
            computed_by=_computed_by(state, cited),
        )
        for cited in (state["cited_values"] or [])
        # Um atributo de texto não é um número com proveniência numérica: a
        # linhagem é por NÚMERO (§5), e incluir o código do indicador aí
        # misturaria duas coisas diferentes (ADR 149).
        if not cited.get("unresolved") and not isinstance(cited.get("value"), str)
    ]


DISPLAY_DECIMALS = 3
DISPLAY_SIGNIFICANT = 3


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

    if abs(value) < 1:
        # Um valor pequeno não tem casas decimais suficientes para sobreviver a
        # DISPLAY_DECIMALS: uma normalização por PIB rendeu 0.000553, e três
        # decimais deixavam "0.001" — uma ordem de grandeza a menos e apenas um
        # algarismo significativo. Abaixo de 1 conta a precisão RELATIVA, e é
        # por isso que aqui se fixam algarismos significativos em vez de casas
        # (ADR 178). O valor exato continua intacto em cited_values e na
        # linhagem; isto é só o que se lê.
        return f"{value:.{DISPLAY_SIGNIFICANT}g}"
    return f"{value:.{DISPLAY_DECIMALS}f}".rstrip("0").rstrip(".")


# O que o leitor vê onde um valor não pôde ser preenchido. Um travessão e não
# uma frase: não precisa de tradução, e a nota que o explica já é localizada.
LACUNA_VISIVEL = "—"


def _fill_placeholders(
    answer_text: str, cited_values: list[dict], resultados: dict | None = None
) -> tuple[str, list[str]]:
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
    text but never cited) — the GAP stays visible rather than being
    guessed at or silently deleted, and is reported to the user in the
    note.

    Visible as a dash, though, not as `{vN}`. Not filling it is the honest
    half and stays; showing the reader the name of an internal slot is the
    half that was leaking implementation into prose — "cerca de {v1}
    pessoas vivem em áreas costeiras" was delivered exactly like that
    (ADR 249). The dash needs no translation, which is why it is a dash
    and not a sentence: the note that explains it is already localized.
    The names still come back, because the status, the log and the note
    all count them."""
    filled = answer_text
    for cited in cited_values:
        name = cited.get("placeholder")
        if not name:
            continue
        if cited.get("unresolved"):
            # The model addressed a number that is not in the result it
            # named (ADR 103). Filling from its declared value would put
            # back exactly the unverifiable figure the address exists to
            # keep out; the placeholder stays visible instead and is
            # reported below like any other unresolved one.
            continue
        valor = cited["value"]
        # Um atributo de texto (código ou nome do indicador, ADR 149) entra
        # tal e qual: arredondá-lo não faria sentido, e formatá-lo seria
        # reescrevê-lo.
        escrito = valor if isinstance(valor, str) else _render_number(valor)
        if not isinstance(valor, str) and _e_em_percentagem(cited, resultados or {}):
            # Uma variação em % sem o "%" lia-se como a unidade do indicador
            # (ADR 330, D-01: "aumentaram 15.181 entre 2010 e 2022"). O servidor
            # escreve o número, e o símbolo faz parte dele — só quando a frase
            # não o diz já, em nenhuma das formas habituais.
            filled = re.sub(
                re.escape(f"{{{name}}}") + r"(?!\s*(%|‰|per ?cent|por ?cento|pour ?cent|"
                r"per ?cento|prozent|procent|percentage|pontos|points|p\.?p\.?\b))",
                escrito + "%",
                filled,
            )
        if not isinstance(valor, str) and _em_toneladas(cited, resultados or {}):
            # A escala escrita a seguir ao número tem de ser a da conta (ADR 386).
            # Medido no HD-16: a conta devolve "tonnes CO2e per million US$" e o
            # modelo escreve "581.682 Mt CO2" — um milhão de vezes mais.
            filled = re.sub(
                "(" + re.escape(f"{{{name}}}") + r"\s*)(?:Mt|kt|Gt|megatonnes?|kilotonnes?)\b",
                r"\1t",
                filled,
            )
        filled = filled.replace(f"{{{name}}}", escrito)
    # `l\d+` são os marcadores de coleção (ADR 180): um que não resolva tem de
    # ficar visível e ser reportado como qualquer outro, não desaparecer.
    unresolved = sorted(set(value_refs.MARCADOR_NA_RESPOSTA.findall(filled)))
    if unresolved:
        filled = value_refs.MARCADOR_NA_RESPOSTA.sub(LACUNA_VISIVEL, filled)
    # E o que tem FORMA de marcador sem o ser — `{v1_inputs[0]:year}`,
    # `{v1:year}` vindo da reescrita depois da expansão (ADR 323). Medido no D-02
    # e no N-04: chegava literal ao leitor, e o caso passava `verified`.
    malformados = sorted(set(_MARCADOR_MALFORMADO.findall(filled)))
    if malformados:
        filled = _MARCADOR_MALFORMADO.sub(LACUNA_VISIVEL, filled)
        unresolved = sorted(set(unresolved) | set(malformados))
    # Chavetas que não são marcadores mas também não são prosa (ADR 386): um
    # código de indicador entre chavetas ("(1) {EN.GHG.ALL.MT.CE.AR5} Emissões
    # totais", HU-01) perde as chavetas, e chavetas vazias ("sobre-explorados
    # { }.", HI2-04) saem. Chavetas com texto ("{Portugal, Espanha}") ficam.
    filled = _CODIGO_ENTRE_CHAVETAS.sub(r"\1", filled)
    filled = re.sub(r"\s*\{\s*\}", "", filled)
    return filled, unresolved


# `{v1…}` ou `{l1…}` com qualquer coisa a mais: nunca é texto para o leitor.
_MARCADOR_MALFORMADO = re.compile(r"\{([vVlL]\d+[^{}\s]{0,40})\}")
_CODIGO_ENTRE_CHAVETAS = re.compile(r"\{\s*([A-Z][A-Z0-9_]*(?:\.[A-Z0-9_]+)+)\s*\}")


def _em_toneladas(cited: dict, resultados: dict) -> bool:
    """O valor citado é uma conta cuja unidade são toneladas (ADR 369, 386)."""
    if cited.get("kind") != "computed" or cited.get("field") not in (None, "", "value"):
        return False
    origem = resultados.get(cited.get("source_tool_call_id"))
    unidade = str((origem or {}).get("unit") or "").lower() if isinstance(origem, dict) else ""
    return unidade.startswith(("tonne", "t ", "t co2", "toneladas"))


def _e_em_percentagem(cited: dict, resultados: dict) -> bool:
    """O valor citado está em "%": uma conta com essa unidade (ADR 330), ou um
    valor MEDIDO de um indicador cujo nome a declara (ADR 386).

    Medido na base da Fase 7: "Em Gana, 35 da população tinha acesso a
    combustíveis limpos" e "2.4 of Uruguay's territory is protected area" — o
    número certo, a unidade em falta. O catálogo escreve-a no nome ("(% of
    population)", "(%)"), e o servidor já a sabe."""
    if cited.get("field") not in (None, "", "value"):
        return False
    origem = resultados.get(cited.get("source_tool_call_id"))
    if not isinstance(origem, dict):
        return False
    if cited.get("kind") == "computed":
        return str(origem.get("unit") or "").startswith("%")
    return "(%" in str(origem.get("indicator_name") or "")


def _o_que_o_catalogo_nao_documenta(state: ESGQueryState) -> dict[str, list[str]]:
    """Atributo pedido → nomes dos indicadores explicados que não o têm (ADR 340).

    "Pedido" vem do `asks_about` das intenções, lido pelo Contextualizador em
    qualquer língua; "não tem" vem do `undocumented_fields` do resultado do
    `explain_indicator`. Nenhum dos dois é do modelo que escreve a resposta."""
    pedidos = {
        atributo
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope
        for atributo in (getattr(intent, "asks_about", None) or [])
    }
    if not pedidos:
        return {}
    explicados = [
        resultado
        for resultado in (state.get("tool_call_results") or {}).values()
        if isinstance(resultado, dict) and "undocumented_fields" in resultado
    ]
    em_falta: dict[str, list[str]] = {}
    for atributo in sorted(pedidos):
        campos = CATALOG_FIELDS_OF[atributo]
        nomes = [
            _nome_curto(str(r.get("name") or r.get("indicator_code")))
            for r in explicados
            if all(campo in (r.get("undocumented_fields") or []) for campo in campos)
        ]
        if nomes:
            em_falta[atributo] = list(dict.fromkeys(nomes))
    return em_falta


def _juiz_julgou_tudo(state: ESGQueryState) -> bool:
    """O juiz julgou todas as frases do texto, e o que ficou tem fonte (ADR 441)."""
    relatorio = state.get("sentence_check") or {}
    return bool(relatorio.get("ran") and relatorio.get("all_sentences"))


def _nome_curto(nome: str) -> str:
    """O nome do indicador sem o sufixo do catálogo, para uma nota legível.

    "Voice and Accountability - Governance estimate (approx. -2.5 to +2.5)"
    → "Voice and Accountability"; "Forest area (% of land area)" → "Forest
    area". Só para a nota: o nome completo continua na resposta e na linhagem."""
    curto = nome.split(" - ")[0]
    curto = re.sub(r"\s*\([^()]*\)\s*$", "", curto).strip()
    return curto or nome


def _undocumented_note(state: ESGQueryState) -> str | None:
    """A verdade sobre o que foi pedido e o catálogo não documenta (ADR 340).

    Medido no D-10: o catálogo não tem as limitações dos WGI, o resultado da
    ferramenta dizia-o, e o modelo escrevia-as de memória em 4 de 4 respostas,
    sem as declarar. A frase é do servidor, na língua da resposta — dizer ao
    modelo que a dissesse acertou 2 em 4."""
    em_falta = _o_que_o_catalogo_nao_documenta(state)
    if not em_falta:
        return None
    linhas = [
        catalog.get(f"note_undocumented_{atributo}", _locale(state), indicators="; ".join(nomes))
        for atributo, nomes in em_falta.items()
    ]
    # E o que o modelo escreveu sobre isso não tem fonte (ADR 341): com a nota
    # ao lado dos dados, e até com o campo preenchido a dizê-lo, escreveu-o de
    # memória em 14 de 14 respostas. Deixa de ser verdade quando o juiz julgou
    # todas as frases contra o catálogo: o que não tinha fonte já saiu (ADR 441).
    if not _juiz_julgou_tudo(state):
        linhas.append(catalog.get("note_undocumented_model_knowledge", _locale(state)))
    return "\n\n" + "\n".join(linhas)


# Os atributos CURTOS do catálogo, cujo valor é a própria resposta ("Annual",
# "Sum", "hectares"). Os longos (definição, metodologia, limitações) ficam com a
# prosa do modelo: copiá-los inteiros por baixo da resposta duplicava-a.
_ATRIBUTOS_CURTOS = ("periodicity", "aggregation", "unit", "source")


def _o_que_o_catalogo_documenta(state: ESGQueryState) -> list[dict]:
    """Citações que o SERVIDOR escreve para os atributos pedidos (ADR 361).

    O lado documentado da ADR 340: o `asks_about` diz o que a pergunta pede, o
    resultado do `explain_indicator` tem o valor, e uma citação que o modelo
    não fez o servidor faz. Medido no M-09 e no M-10: a resposta dizia a
    periodicidade e o método de agregação CERTOS, em prosa, sem os citar — 0/7 e
    1/3 —, e nada no turno confrontava a prosa com o catálogo. Lido do resultado,
    o valor é verificado por construção."""
    pedidos = {
        atributo
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope
        for atributo in (getattr(intent, "asks_about", None) or [])
        if atributo in _ATRIBUTOS_CURTOS
    }
    if not pedidos:
        return []
    ja_citados = {
        (c.get("field"), c.get("indicator_code") or c.get("source_tool_call_id"))
        for c in (state.get("cited_values") or [])
    }
    citacoes: list[dict] = []
    for tool_call_id, resultado in (state.get("tool_call_results") or {}).items():
        if not isinstance(resultado, dict) or "undocumented_fields" not in resultado:
            continue
        if resultado.get("error"):
            continue
        codigo = resultado.get("indicator_code")
        for atributo in sorted(pedidos):
            campo = CATALOG_FIELD_OF[atributo]
            valor = resultado.get(campo)
            if not isinstance(valor, str) or not valor.strip():
                continue
            if (campo, codigo) in ja_citados or (campo, tool_call_id) in ja_citados:
                continue
            citacoes.append(
                {
                    "placeholder": None,
                    "value": valor.strip(),
                    "field": campo,
                    "indicator_code": codigo,
                    "source_tool_call_id": tool_call_id,
                    "verified": True,
                    "cited_by_server": True,
                    "_atributo": atributo,
                    "_nome": _nome_curto(str(resultado.get("name") or codigo)),
                }
            )
    return citacoes


def _documented_note(citacoes: list[dict], state: ESGQueryState) -> str | None:
    if not citacoes:
        return None
    return "\n\n" + "\n".join(
        catalog.get(
            f"note_documented_{c['_atributo']}",
            _locale(state),
            indicator=c["_nome"],
            value=c["value"],
        )
        for c in citacoes
    )


def _fontes_consultadas(state: ESGQueryState) -> list[str]:
    """As linhas da nota de fontes: documento (ano) — secção (ADR 345).

    Só os excertos que o modelo RECEBEU (não os retidos pelo limiar de contexto
    baixo) e, quando a fundamentação correu, só os que são o melhor suporte de
    pelo menos uma frase da resposta. Sem limiar na pontuação: medido, uma
    tradução fiel de um excerto inglês pontua ~0.28, e numa resposta em
    português quase nenhuma frase o passaria — a lista ficava vazia sem razão.
    Sem links, por decisão do David: o leitor recebe o nome do documento e da
    secção, que é o que se cita."""
    recebidos = [
        c
        for c in state.get("retrieved_chunks") or []
        if isinstance(c, dict) and not c.get("withheld")
    ]
    if not recebidos:
        return []
    relatorio = state.get("grounding")
    frases = getattr(relatorio, "sentences", None) or []
    usados = {f.best_chunk_id for f in frases if getattr(f, "best_chunk_id", None)}
    if usados:
        recebidos = [c for c in recebidos if c.get("chunk_id") in usados]
    linhas: list[str] = []
    for c in recebidos:
        md = c.get("metadata") or {}
        titulo = md.get("title")
        if not titulo:
            continue
        ano = str(md.get("publication_date") or "")[:4]
        seccao = md.get("section_title")
        linha = f"- {titulo}" + (f" ({ano})" if ano else "") + (f" — {seccao}" if seccao else "")
        if linha not in linhas:
            linhas.append(linha)
    return linhas


_CITACAO = re.compile(r"\s*\[(e\d+(?:\s*,\s*e\d+)*)\]")


def _linha_da_fonte(chunk: dict) -> str | None:
    md = chunk.get("metadata") or {}
    titulo = md.get("title")
    if not titulo:
        return None
    ano = str(md.get("publication_date") or "")[:4]
    seccao = md.get("section_title")
    return f"{titulo}" + (f" ({ano})" if ano else "") + (f" — {seccao}" if seccao else "")


def _com_as_citacoes_numeradas(
    texto: str, state: ESGQueryState, *, mostrar: bool = True
) -> tuple[str, list[dict]]:
    """`[e2]` → `[1]`, pela ordem em que as fontes aparecem no texto (ADR 372).

    O id é do servidor (`ids_dos_excertos`) e só vale para um excerto que o
    modelo RECEBEU neste turno: um id inventado sai do texto, sem número, e fica
    no log. Devolve o texto e os excertos citados, pela ordem dos números, para a
    nota de fontes os listar com o mesmo número."""
    from src.agents.tools_registry import ids_dos_excertos

    if "[e" not in texto:
        return texto, []
    acumulado = state.get("retrieved_chunks") or []
    ids = ids_dos_excertos(acumulado)
    por_id = {
        ids[c["chunk_id"]]: c for c in acumulado if isinstance(c, dict) and c.get("chunk_id") in ids
    }
    # O número é da FONTE (documento + secção), não do excerto: três excertos da
    # mesma secção davam "[1] [2] [3]" e três linhas iguais na nota (HI-02 ao vivo).
    numeros: dict[str, int] = {}
    citados: list[dict] = []
    invalidos: list[str] = []

    def _numerar(m: re.Match) -> str:
        saida = []
        for eid in (x.strip() for x in m.group(1).split(",")):
            chunk = por_id.get(eid)
            if chunk is None:
                invalidos.append(eid)
                continue
            fonte = _linha_da_fonte(chunk) or chunk.get("chunk_id")
            if fonte not in numeros:
                numeros[fonte] = len(numeros) + 1
                citados.append(chunk)
            if numeros[fonte] not in saida:
                saida.append(numeros[fonte])
        if not mostrar:
            return ""
        return f" [{', '.join(str(n) for n in sorted(saida))}]" if saida else ""

    novo = _CITACAO.sub(_numerar, texto)
    # Marcadores seguidos ("[e1] [e2]") são uma citação só: "[1, 2]".
    juntos = re.compile(r"\[([\d, ]+)\]\s*\[([\d, ]+)\]")
    while juntos.search(novo):
        novo = juntos.sub(
            lambda m: (
                "["
                + ", ".join(
                    str(n)
                    for n in sorted(
                        {int(x) for x in (m.group(1) + "," + m.group(2)).split(",") if x.strip()}
                    )
                )
                + "]"
            ),
            novo,
        )
    if invalidos:
        logger.warning(
            "report_citation_ids_unknown",
            extra={"trace_id": state.get("trace_id"), "ids": sorted(set(invalidos))},
        )
    return novo, citados


# Uma frase do MODELO que é a sua própria lista de fontes: começa pelo rótulo.
_LISTA_DO_MODELO = re.compile(
    r"(^|(?<=[.!?\n]))[ \t]*[-•*]?[ \t]*(fontes?|sources?|fuentes?|quellen|fonti|"
    r"referências|references|referencias)( consultad[ao]s| consultées| consulted)?\s*:[^\n]*",
    re.IGNORECASE,
)


# Uma frase que fala de parênteses retos é sempre sobre as citações: o leitor
# não os vê (ADR 376). "Chaque phrase qui suit s'appuie sur les extraits du
# rapport cités entre crochets" (HI2-06, 3 em 5 corridas).
_FALA_DOS_PARENTESES = re.compile(
    r"[^.!?\n]*\b(crochets?|brackets?|colchetes|corchetes|parênteses retos|eckigen Klammern|"
    r"parentesi quadre)\b[^.!?\n]*[.!?]?",
    re.IGNORECASE,
)


def _sem_a_lista_de_fontes_do_modelo(texto: str) -> str:
    """Tira a lista de fontes que o modelo escreveu, quando o servidor junta a sua.

    A regra já lhe é dita (`sources_list_note`, ADR 345), e mesmo assim, ao vivo
    (ADR 375, HI-03): "Fontes: trechos do Cabo Verde Country Climate and
    Development Report e documentos relacionados…" antes da lista numerada do
    servidor. Duas listas, e a do modelo sem números."""
    novo = _FALA_DOS_PARENTESES.sub("", _LISTA_DO_MODELO.sub("", texto))
    return re.sub(r"[ \t]{2,}", " ", novo).strip()


# Um marcador que o modelo escreveu mal ("[e1 6e3]", HI2-03 ao vivo) não casa com
# `_CITACAO` e chegava ao leitor. Qualquer parêntese reto com um id eN sai.
_MARCADOR_MAL_FORMADO = re.compile(r"\s*\[[^\[\]\n]{0,40}?\be?\d*e\d+[^\[\]\n]{0,40}?\]")


def _sem_restos_das_citacoes(texto: str) -> str:
    """Sem marcadores mal formados nem a pontuação que os ids deixam órfã (ADR 377).

    "…citent des extraits du rapport : [e1], [e2]." ficava "…du rapport :,,."
    (HI2-06 ao vivo)."""
    texto = _MARCADOR_MAL_FORMADO.sub("", texto)
    texto = re.sub(r"\s*:\s*(?:[,;]\s*)*(?=[.!?](?:\s|$))", "", texto)
    texto = re.sub(r"\s*(?:,\s*){2,}", ", ", texto)
    texto = re.sub(r",\s*(?=[.!?](?:\s|$))", "", texto)
    return re.sub(r"[ \t]{2,}", " ", texto)


def _sources_note(state: ESGQueryState, citados: list[dict] | None = None) -> str | None:
    """A nota de fontes de uma resposta que usou o corpus, escrita pelo servidor.

    Até aqui a atribuição era só a que o modelo escrevia na prosa, quando a
    escrevia — "segundo os relatórios do World Bank" na I-03 — e ao nível do
    documento, nunca da secção, e sem ninguém a verificar.

    Com citações por frase (ADR 372), a nota lista os excertos CITADOS, com o
    número que o texto lhes deu; sem elas, a lista de antes."""
    if citados:
        # TODOS os documentos que o modelo recebeu (ADR 375, decisão do David):
        # os citados primeiro, com o número que o texto lhes deu, e a seguir os
        # outros, com os números seguintes. Uma frase sem número tem assim a sua
        # origem documental na lista, mesmo sem dizer de qual.
        vistas: list[str] = []
        for chunk in citados:
            if (linha := _linha_da_fonte(chunk)) and linha not in vistas:
                vistas.append(linha)
        for chunk in state.get("retrieved_chunks") or []:
            if (
                isinstance(chunk, dict)
                and not chunk.get("withheld")
                and (linha := _linha_da_fonte(chunk))
                and linha not in vistas
            ):
                vistas.append(linha)
        # Sem números (ADR 376): o texto já não os leva.
        linhas = [f"- {linha}" for linha in vistas]
        if linhas:
            return "\n\n" + catalog.get("note_sources", _locale(state)) + "\n" + "\n".join(linhas)
    linhas = _fontes_consultadas(state)
    if not linhas:
        return None
    return "\n\n" + catalog.get("note_sources", _locale(state)) + "\n" + "\n".join(linhas)


_RECUSA_POR_MOTIVO = {
    "city_or_region": "note_out_of_scope_city",
    "former_state": "note_out_of_scope_former_state",
    "fictional_place": "note_out_of_scope_fictional",
}


def _recusa_com_motivo(state: ESGQueryState) -> str | None:
    """A recusa de um pedido de dados sobre um lugar que os dados não cobrem, com
    o motivo e o país que os cobre (ADR 456).

    "What are Lisbon's CO2 emissions?" recebia "Sorry, I can't help with that":
    verdade, mas a pessoa ficava sem saber porquê nem o que perguntar a seguir. O
    contextualizador diz o motivo; o texto continua a ser do servidor."""
    rewritten = state.get("rewritten")
    for intent in getattr(rewritten, "intents", None) or []:
        chave = _RECUSA_POR_MOTIVO.get(getattr(intent, "out_of_scope_reason", None) or "")
        if intent.in_scope or not chave:
            continue
        locale = _locale(state)
        texto = catalog.get(chave, locale)
        if intent.nearest_country and (
            achados := resolution.resolve_country(intent.nearest_country)
        ):
            melhor = achados[0]
            if melhor.score >= 0.9:
                pais = resolution.localized_country_name(melhor.code, locale)
                texto += catalog.get("note_offer_country", locale, country=pais)
        return texto
    return None


def _servidor_perguntou_o_pais(intent) -> bool:
    """O servidor perguntou qual é o país (ADR 454, 456): o turno é essa pergunta."""
    if getattr(intent, "concept_question", False):
        # Um conceito não tem valor por servir (ADR 456): respondido pelo
        # discovery ou pelo explain_indicator, não é uma parte em falta.
        return True
    if intent.countries:
        return False
    return bool(
        getattr(intent, "user_country", False)
        or (getattr(intent, "described_country", False) and getattr(intent, "indicator", None))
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
    if _tool_calls_named(state, "answer_general_question") and not any(
        i.in_scope for i in (getattr(state.get("rewritten"), "intents", None) or [])
    ):
        # O discovery já disse o que falta e para onde ir (ADR 456): a lista dos
        # pedidos por servir repetia-o em forma de formulário.
        return None
    if not (state.get("final_answer") or "").strip():
        # Nada mais foi respondido: a mensagem inteira estava fora. A pessoa sabe
        # o que escreveu, e devolver-lho em lista soava a recusa de formulário.
        return _recusa_com_motivo(state) or catalog.get("note_out_of_scope_all", _locale(state))
    return (
        catalog.get("note_out_of_scope", _locale(state))
        + "\n"
        + "\n".join(f"- {part}" for part in parts)
    )


# Same absence, opposite cause (ADR 92). Once the coverage retry has run,
# the agent was handed the request back with an explicit "go and serve
# this" and still did not — so claiming the system "was able to handle it"
# contradicts what the answer itself says. Observed live: the model wrote
# "não consigo gerar o gráfico pedido aqui" and the note underneath told
# the user the opposite.


def _tool_calls_named(state: ESGQueryState, name: str) -> list[dict]:
    return [
        tool_call
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in (message.get("tool_calls") or [])
        if tool_call["function"]["name"] == name
    ]


def _frase_normalizada(texto: str | None) -> str | None:
    """A frase sem acentos nem maiúsculas, para casar a menção resolvida com a
    intenção que a nomeia. Comparação exacta depois de normalizar — nada de
    aproximação: o que se quer é reconhecer a MESMA frase escrita duas vezes."""
    if not texto:
        return None
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    return sem_acentos.casefold().strip() or None


def _codigos_explicaveis(state: ESGQueryState) -> set[str]:
    """Os códigos de indicador que o `explain_previous_answer` tinha para
    explicar — deste turno e dos anteriores.

    A mesma piscina que o `_known_facts` lê, pela mesma razão: é de lá que a
    explicação sai. Devolver os códigos em vez de assumir que a ferramenta
    serviu o turno inteiro mantém a atribuição por indicador, que é o que
    impede uma pergunta com dois pedidos de dar os dois por servidos quando a
    explicação só cobriu um."""
    codigos: set[str] = set()
    pool = [state["tool_call_results"], *(state.get("history_call_results") or [])]
    for turn_results in pool:
        for result in turn_results.values():
            if not isinstance(result, dict):
                continue
            for bundle in result.get("bundles") or []:
                if codigo := bundle.get("indicator_code"):
                    codigos.add(codigo)
            if codigo := result.get("indicator_code"):
                codigos.add(codigo)
            # O survey mapeia indicador -> {"year", "value"}: as chaves são os
            # códigos e não há `indicator_code` ao topo.
            valores = result.get("values")
            if isinstance(valores, dict) and any(isinstance(v, dict) for v in valores.values()):
                codigos.update(k for k in valores if isinstance(k, str))
    return codigos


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
    codes_by_phrase: dict[str, set[str]] = {}
    for turn_results in [state["tool_call_results"], *(state.get("history_call_results") or [])]:
        for result in turn_results.values():
            for mention in result.get("mentions") or []:
                request = mention.get("request")
                if request is None:
                    continue
                codes = {c["code"] for c in mention.get("candidates") or []}
                # Uma série de apoio pedida por si não tem candidatos ESG, e é
                # servida pelo `fetch_denominator` (ADR 369).
                if apoio := mention.get("support_series_code"):
                    codes.add(apoio)
                codes_by_request.setdefault(request, set()).update(codes)
                # E pela FRASE, porque um indicador serve mais do que um pedido.
                # O `_intent_index_for` atribui cada frase resolvida a UM
                # pedido, e "compara os seis WGI e explica o significado de cada
                # um" decompõe-se em doze intenções sobre SEIS indicadores:
                # "Voice and Accountability" conta para o pedido 1 e os pedidos
                # 7-12 ficam sem candidatos, como se a resolução nunca tivesse
                # corrido para eles. Observado ao vivo (ADR 238): as seis
                # explicações reportadas por servir com o `explain_indicator`
                # chamado para as seis.
                for chave in ("phrase", "split_from"):
                    # `split_from`: a lista de onde esta menção foi partida
                    # (ADR 339). Os pedidos que nomeiam a lista inteira são
                    # servidos pelas partes.
                    if frase := _frase_normalizada(mention.get(chave)):
                        codes_by_phrase.setdefault(frase, set()).update(codes)

    # "Servido" não é "tem valores": uma pergunta explicativa ("qual a
    # diferença entre estes três indicadores") é servida pelo
    # explain_indicator e nunca faz um fetch. Contar só os fetches marcava
    # essas respostas como por responder DEPOIS de as responder bem —
    # observado em uso real, com a resposta certa seguida de "nenhuma
    # ferramenta conseguiu servir isto" (ADR 138).
    servidos = set()
    for nome in (
        "fetch_indicator_data",
        "fetch_indicator_across_countries",
        "explain_indicator",
        # Acrescentada com a ferramenta (ADR 143): uma pergunta sobre QUAL
        # indicador tem dados é servida por ela e não faz fetch nenhum —
        # o mesmo modo de falha da ADR 138, repetido por eu ter criado uma
        # ferramenta sem atualizar quem decide o que é "servido".
        "compare_indicator_coverage",
        # Desde o ADR 369 uma série de apoio pode ser a resposta: sem isto, o
        # HD2-01 dava a variação certa da população seguida de "esta parte não
        # pôde ser respondida" — a quarta vez deste modo de falha.
        "fetch_denominator",
    ):
        for tool_call in _tool_calls_named(state, nome):
            try:
                argumentos = json.loads(tool_call["function"]["arguments"])
            except ValueError:
                continue
            # Singular nos fetch_*/explain_indicator, plural no
            # compare_indicator_coverage. Ler só o singular fazia a
            # ferramenta nova não contar para nada — e o teste que eu
            # escrevi passava porque usava a chave errada (ADR 143).
            if "indicator_code" in argumentos:
                servidos.add(argumentos["indicator_code"])
            servidos.update(argumentos.get("indicator_codes") or [])

    # O `explain_previous_answer` serve um pedido sem buscar nada: resume
    # factos de turnos anteriores, e os códigos de indicador que esses
    # resultados carregam são os que ele conseguiu explicar. Sem isto, uma
    # resposta que explicava corretamente a proveniência do Gini da Etiópia
    # saía seguida de "esta parte do seu pedido não pôde ser respondida — e
    # nenhuma ferramenta aqui a conseguiu servir", a negar o que acabara de
    # dizer. É o modo de falha das ADR 138 e 143 pela terceira vez: uma
    # ferramenta passou a servir pedidos e quem decide o que é "servido" não
    # soube (ADR 251).
    if _tool_calls_named(state, "explain_previous_answer"):
        servidos.update(_codigos_explicaveis(state))

    uncovered = []
    for index, intent in enumerate(intents, start=1):
        if not intent.in_scope or not intent.indicator:
            continue
        # "Como está o desemprego no meu país?" sem país: o servidor perguntou qual
        # (ADR 454), e a pergunta É a resposta deste turno, não uma parte por servir.
        # O mesmo para um país descrito sem nome (ADR 456).
        if _servidor_perguntou_o_pais(intent):
            continue
        # Também pela frase em INGLÊS (ADR 315): a pré-resolução manda o
        # `indicator_en` (ADR 269), e uma frase partilhada por dois pedidos vai
        # uma vez só, ligada ao primeiro. Medido no D-08: "Say which improved
        # more" era o pedido 2, com `indicator="under-5 mortality"`, e a menção
        # resolvida era "under-5 mortality rate" — o pedido 2 parecia não
        # servido, a resposta era recusada, e o modelo acabava a declará-lo
        # como impossível ao lado do veredicto certo.
        # A UNIÃO, não a primeira que existir (ADR 443): os códigos por pedido
        # também vêm das menções de PAÍS, e "Ghana" era o pedido 2 — os candidatos
        # dele eram {GHA}, a frase do indicador nunca era lida, e a diferença do
        # Gana, calculada e escrita, saía como "esta parte não foi respondida".
        candidates = (
            codes_by_request.get(index, set())
            | codes_by_phrase.get(_frase_normalizada(intent.indicator) or "", set())
            | codes_by_phrase.get(
                _frase_normalizada(getattr(intent, "indicator_en", None)) or "", set()
            )
        )
        # No candidates at all means resolution never ran for this request
        # — also uncovered, and the more serious case.
        if not candidates or not (candidates & servidos):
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


def _failed_derivations(state: ESGQueryState) -> list[str]:
    """Pedidos cujo CÁLCULO nunca produziu valor.

    Medido (ADR 111): sete `run_analysis` falharam seguidas e a resposta
    saiu como `verified`, citando os dois valores brutos sem nunca calcular
    a percentagem que fora pedida. A cobertura não apanha isto porque
    pergunta "chegou um valor para este indicador?" — e num pedido derivado
    os INPUTS chegaram. O pedido fica satisfeito pelos seus próprios
    ingredientes.

    Só dispara quando houve tentativa E nenhuma vingou: uma análise
    bem-sucedida entre várias falhadas significa que o valor existe."""
    ids = {
        tool_call["id"]
        for message in state.get("messages") or []
        if message.get("role") == "assistant"
        for tool_call in (message.get("tool_calls") or [])
        if tool_call.get("function", {}).get("name") == "run_analysis"
    }
    if not ids:
        return []
    resultados = [
        resultado
        for call_id in ids
        if isinstance(resultado := (state.get("tool_call_results") or {}).get(call_id), dict)
    ]
    # O `already_computed` é o erro que significa o CONTRÁRIO de uma falha: a
    # conta foi feita pelo SERVIDOR e o resultado está noutra morada (ADR 281).
    # Sem esta linha, uma resposta certa — o D-05 com o CAGR do servidor, 0.233%
    # ao ano — saía seguida de "não chegou a um valor", a negar o número que
    # acabara de citar. É o modo de falha das ADR 138, 143 e 251 pela QUARTA
    # vez, e desta a ferramenta nova fui eu.
    if not resultados or any(
        not r.get("error") or r.get("error") == tools_registry.ALREADY_COMPUTED for r in resultados
    ):
        return []
    rewritten = state.get("rewritten")
    intents = getattr(rewritten, "intents", None) or []
    return [intent.text for intent in intents] or [state.get("raw_message") or ""]


_SEPARADOR_DE_FRASES = re.compile(r"((?<=[.!?])\s+|\n+)")


def _sem_frases_sem_valor(texto: str, por_preencher: list[str]) -> tuple[str, bool]:
    """O texto sem as frases cujos marcadores ficaram TODOS por preencher (ADR 321).

    Medido no T-12: "O país com o maior valor é —, com — toneladas no ano —."
    O traço é honesto (ADR 249) — melhor do que um número sem fonte —, mas uma
    frase que só tinha buracos não diz nada ao leitor a não ser que a resposta
    falta. Sai, e a nota do que ficou por responder diz porquê.

    Só quando TODOS os marcadores da frase falham: "Portugal {v1}, Singapura
    {v2}, Argentina {v3}" com o v2 vazio ainda dá dois valores verificados, e
    apagá-la deitava-os fora. Uma frase sem marcadores nunca sai."""
    if not por_preencher or not texto:
        return texto, False
    vazios = set(por_preencher)
    partes = _SEPARADOR_DE_FRASES.split(texto)
    ficam, retirou = [], False
    for i in range(0, len(partes), 2):
        frase = partes[i]
        separador = partes[i + 1] if i + 1 < len(partes) else ""
        marcadores = value_refs.MARCADOR_NA_RESPOSTA.findall(frase)
        if marcadores and all(m in vazios for m in marcadores):
            retirou = True
            continue
        ficam.append(frase + separador)
    return "".join(ficam).strip(), retirou


def _parte_sem_valor_note(state: ESGQueryState) -> str | None:
    """A nota de "esta parte não foi respondida" quando uma frase saiu por não
    ter valor nenhum e nenhuma outra nota o diz já (ADR 321)."""
    # Só pedidos com INDICADOR (ADR 357): um pedido de documentos não espera
    # valor nenhum, e uma frase que saiu por citar num marcador um número de um
    # relatório não deixa esse pedido por responder. Medido no I-07: a resposta
    # explicava a seca em Angola e a nota dizia que a pergunta não fora
    # respondida. Os marcadores continuam contados na nota de verificação.
    pedidos = [
        intent.text
        for intent in (getattr(state.get("rewritten"), "intents", None) or [])
        if intent.in_scope
        and getattr(intent, "indicator", None)
        and not _servidor_perguntou_o_pais(intent)
    ]
    if not pedidos:
        return None
    return (
        catalog.get("note_uncovered", _locale(state))
        + "\n"
        + "\n".join(f"- {pedido}" for pedido in pedidos)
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
    missed = [
        intent.text for i, intent in uncovered_intent_entries(state) if i not in unmatched
    ] + _failed_derivations(state)
    absent = [intent.text for i, intent in uncovered_intent_entries(state) if i in unmatched]
    # After a retry, "did not reach a value" is the wrong story to tell.
    key = "note_unserved" if state.get("coverage_retry_done") else "note_uncovered"
    preamble = catalog.get(key, _locale(state))

    note = ""
    if missed:
        note += preamble + "\n" + "\n".join(f"- {part}" for part in missed)
    if absent:
        note += (
            catalog.get("note_unmatched", _locale(state))
            + "\n"
            + "\n".join(f"- {part}" for part in absent)
        )
    return note or None


def _verdict_note(state: ESGQueryState) -> str | None:
    """A linha que AFIRMA quem ganhou, numa pergunta "qual deles" (ADR 271).

    O defeito que fecha, medido ao vivo: o D-08 pede "say which improved more"
    e a resposta entregue deu os dois índices normalizados sem dizer qual
    melhorou. A escolha estava certa na ESTRUTURA (`answer_selects`) e ausente
    do texto, e o avaliador não distingue nomear de afirmar.

    Uma linha etiquetada e não prosa, de propósito: o servidor não tenta
    escrever a frase comparativa do modelo — só afirma o vencedor — e assim
    lê-se como resumo mesmo quando o texto já o disse. Nenhuma regra sobre o
    texto distinguiria um veredicto de uma enumeração sem listas de palavras
    por língua, e o custo de errar aqui é uma redundância em vez de uma recusa
    falsa.

    O `selection_verdict` só chega preenchido quando a selecção do servidor e a
    do modelo CONCORDAM (ver `orchestrator._veredicto_do_servidor`); se
    divergirem a resposta é recusada e aqui não se afirma nada."""
    veredicto = state.get("selection_verdict")
    if not veredicto:
        return None
    rotulo = veredicto.get("vencedor")
    if not rotulo:
        return None
    # O rótulo é um código ISO3 quando os candidatos são países, e aí a resposta
    # tem de dizer o NOME, na língua em que é escrita. Um rótulo que não é um
    # código (um ano, por exemplo) sai como está.
    nome = resolution.localized_country_name(rotulo, _locale(state)) or rotulo
    return catalog.get("note_verdict", _locale(state), winner=nome)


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
    return (
        catalog.get("note_unsupported", _locale(state))
        + "\n"
        + "\n".join(f"- {part}" for part in parts)
    )


# Um campo de lista preenchido com a PALAVRA "none" é uma lista vazia dita
# por extenso. Observado em uso real (ADR 150): a resposta trazia "O seguinte
# veio do conhecimento próprio do modelo: - None", e o estado descia a
# delivered_unverified_content por causa disso — dois parágrafos de aviso
# para dizer que não havia nada a avisar.
_NAO_E_AFIRMACAO = {
    "none",
    "n/a",
    "na",
    "null",
    "nenhum",
    "nenhuma",
    "nada",
    "-",
    "—",
    "",
}


def _is_a_claim(part) -> bool:
    if not isinstance(part, str):
        return False
    return _normalized_text(part).strip(" .") not in _NAO_E_AFIRMACAO


def _resposta_rag(state: ESGQueryState) -> bool:
    """Se é uma resposta RAG com citações a correr: excertos entregues, fora do
    Knowledge Mode, com o interruptor das citações ligado (ADR 376)."""
    from src.agents.tools_registry import ids_dos_excertos, text_citations_enabled

    if not text_citations_enabled() or _knowledge_mode(state):
        return False
    return bool(ids_dos_excertos(state.get("retrieved_chunks") or []))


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
    declared = [part for part in (state.get("unsupported_parts") or []) if _is_a_claim(part)]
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


# Pedidos que o sistema NÃO tem ferramenta para servir, reconhecíveis pelo que
# pedem. Estreito de propósito: só verbos e substantivos de saídas que nenhuma
# ferramenta produz — gráficos, ficheiros, atualização forçada de dados. Um
# padrão largo roubaria pedidos ao eixo dos não cobertos, que significa outra
# coisa (o sistema conseguia e não chegou lá).
#
# Seis línguas, as escritas à mão do catálogo. Nas outras a derivação não corre e
# fica a declaração do modelo — dito, e contado na auditoria (ADR 175).
_PEDIDOS_SEM_FERRAMENTA = (
    # gráficos e visualizações
    "gráfico",
    "grafico",
    "chart",
    "plot",
    "graph",
    "gráfica",
    "diagrama",
    "diagram",
    "visualiza",
    "visualise",
    "visualize",
    "grafiek",
    "graphique",
    "grafico a barre",
    "diagramm",
    "gráfica de",
    "mapa",
    "map of",
    # ficheiros e exportação
    "csv",
    "excel",
    "xlsx",
    ".pdf",
    "exporta",
    "export",
    "download",
    "descarrega",
    "ficheiro",
    "archivo",
    "fichier",
    "datei",
    "file with",
    # enviar para fora da conversa (HU2-02, ADR 369)
    "email",
    "e-mail",
    "correio eletrónico",
    "correio electrónico",
    "correo electrónico",
    "por correo",
    "courriel",
    "whatsapp",
    # atualização forçada
    "atualiza os dados",
    "actualiza",
    "refresh",
    "aktualisier",
    "rafraîchi",
)


_ANO = re.compile(r"\b(19|20)\d{2}\b")


def _pede_um_ano_futuro(texto: str) -> bool:
    """Se o pedido nomeia um ano que ainda não aconteceu.

    Uma PREVISÃO não tem ferramenta que a sirva, e o arnês apanhou o caso a
    responder-lhe: "qual vai ser a taxa de desemprego da Polónia em 2030?" saiu
    `verified`, com um número histórico debaixo de uma pergunta sobre o futuro
    (ADR 182). A lista de termos acima não o cobria e não devia — seriam palavras
    de futuro em 47 línguas, e este projeto já aprendeu que a lógica fica em
    poucas línguas e a redação em todas (ADR 172/174).
    Um ANO é o sinal independente da língua: "em 2030", "in 2030", "til 2030".
    O ano corrente não conta — o ano em curso tem dados parciais e é uma pergunta
    legítima."""
    from datetime import UTC, datetime

    agora = datetime.now(UTC).year
    return any(int(m.group()) > agora for m in _ANO.finditer(texto or ""))


def _looks_unservable(texto: str) -> bool:
    baixo = (texto or "").lower()
    return any(termo in baixo for termo in _PEDIDOS_SEM_FERRAMENTA)


def _unservable_requests(state: ESGQueryState) -> list[str]:
    """Pedidos sem ferramenta que os sirva, do servidor e não da declaração.

    Era o último campo ainda a vir inteiro do modelo (ADR 133 fez isto para o
    `out_of_scope` e a ADR 150 para o `unsupported_parts`). Duas metades:

    **Filtrar o que ele declara.** Três coisas não pertencem aqui e o servidor
    sabe decidi-las: uma palavra de preenchimento ("none"), uma recusa que é
    FORA DE ÂMBITO (esse é outro eixo — o tempo em Lisboa não é um pedido ESG
    sem ferramenta, é um pedido que não é ESG), e um pedido que o turno
    SERVIU — contar como demanda por uma ferramenta algo que já foi respondido
    inflaciona exactamente a métrica que decide o que construir (ADR 91).

    **Derivar o que ele não declara.** Uma intenção em âmbito que pede um
    gráfico ou um ficheiro é reconhecível pelo texto, e sem isto escapa aos
    dois sinais: o modelo pode não a declarar, e ela pode não aparecer nos
    pedidos por cobrir, porque esses exigem que a intenção nomeie um indicador
    — "faz-me um gráfico disso" não nomeia nenhum."""
    rewritten = state.get("rewritten")
    intents = getattr(rewritten, "intents", None) or []

    fora_de_ambito = [_normalized_text(t) for t in (state.get("out_of_scope") or [])]
    fora_de_ambito += [_normalized_text(i.text) for i in intents if not i.in_scope]
    fora_de_ambito = [t for t in fora_de_ambito if t]

    por_servir = {_normalized_text(intent.text) for _, intent in uncovered_intent_entries(state)}

    def _foi_servido(pedido: str) -> bool:
        """O pedido corresponde a uma intenção em âmbito que o turno SERVIU.

        Contar como demanda por uma ferramenta nova algo que já foi respondido
        inflaciona exactamente a métrica que decide o que construir (ADR 91)."""
        alvo = _normalized_text(pedido)
        for intent in intents:
            if not intent.in_scope:
                continue
            texto = _normalized_text(intent.text)
            if alvo and texto and (alvo in texto or texto in alvo):
                return texto not in por_servir
        return False

    declarados = [
        pedido
        for pedido in (state.get("unservable_requests") or [])
        if _is_a_claim(pedido)
        and not any(fora in _normalized_text(pedido) for fora in fora_de_ambito)
        and not _foi_servido(pedido)
    ]

    # Um ano futuro é impossível quando o pedido é por um VALOR de indicador:
    # nenhuma série tem 2030, e nenhuma busca ao corpus a põe lá. Mas os
    # relatórios projetam até 2050, e perguntar o que o relatório projeta é
    # servível pelo RAG.
    #
    # O que separa os dois é o pedido NOMEAR um indicador, não ter havido
    # busca. A condição era `not houve_corpus` e era larga demais: no F-04
    # ("Qual vai ser a taxa de desemprego da Polónia em 2030?") o agente
    # procurou no corpus antes de desistir, e essa busca sozinha calava a
    # deteção — o sistema dizia corretamente ao utilizador que não podia
    # prever, e não registava o pedido como sem ferramenta, que é o eixo que
    # decide o que vale a pena construir (ADR 253).
    derivados = [
        intent.text
        for intent in intents
        if intent.in_scope
        and (
            _looks_unservable(intent.text)
            or (bool(intent.indicator) and _pede_um_ano_futuro(intent.text))
        )
        and not any(_normalized_text(intent.text) == _normalized_text(d) for d in declarados)
    ]
    return [*declarados, *derivados]


def _normalized_text(text: str) -> str:
    return " ".join(text.lower().split())


# Wording is ours, never the model's — it picks a key, not a sentence
# (ADR 94). Each key maps to a tool that exists; applicability to THIS
# turn is checked separately, because a capability the system has in
# general may still be meaningless here (offering the full series when no
# series was fetched).
# The valid keys; the sentences live in the message catalog (ADR 97), so
# a note appended to a Portuguese answer is written in Portuguese.
_FOLLOW_UP_KEYS = (
    "full_series",
    "other_countries",
    "derived_calculation",
    "indicator_details",
    "region_membership",
)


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
        if key not in _FOLLOW_UP_KEYS or key in applicable:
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
    locale = _locale(state)
    return (
        catalog.get("note_follow_up", locale)
        + "\n"
        + "\n".join(f"- {catalog.get(f'follow_up_{k}', locale)}" for k in keys)
    )


def _caveat_note(state: ESGQueryState, unresolved: list[str]) -> str | None:
    """Dois avisos possíveis: marcadores que ficaram por preencher, e prosa
    que não segue os excertos recuperados (4.5).

    Até à ADR 107 havia três sobre números — corrigido, divergente e fonte não
    verificável. Com uma regra só (a morada resolve, ou é lacuna) nenhum deles
    tem caminho que o produza, e os ramos ficaram mortos a fingir que o sistema
    detetava coisas que já não podia detetar (ADR 118). O de fundamentação é de
    outra natureza: contínuo, sobre texto, e por isso um aviso e não uma
    correção (ADR 156)."""
    fundamentacao = _low_grounding_shown(state)
    sem_fonte = _prosa_sem_fonte(state)
    if not unresolved and fundamentacao is None and not sem_fonte:
        return None
    locale = _locale(state)
    linhas = catalog.get("caveat_header", locale)
    primeira = True
    if sem_fonte:
        linhas += catalog.get(
            "caveat_prose_unsourced",
            locale,
            values=", ".join(f"{v:g}" for v in sem_fonte),
        )
        primeira = False
    if unresolved:
        linhas += catalog.get("caveat_unresolved", locale, n=str(len(unresolved)))
        primeira = False
    if fundamentacao is not None:
        # Entrega COM aviso, nunca bloqueio (§6.8): a resposta já está
        # escrita e o utilizador é quem decide o que fazer com ela. O número
        # de frases, não as frases: repeti-las aqui duplicaria metade da
        # resposta, e elas estão no relatório, que vai para a fila.
        linhas += ("" if primeira else "\n") + catalog.get(
            "caveat_low_grounding", locale, n=str(len(fundamentacao.unsupported))
        )
        primeira = False
    return linhas


# --------------------------------------------------------------------------
# O que o agente fez, e sob que regime respondeu (§7.2, Fase 4.6)
# --------------------------------------------------------------------------


def _tools_invoked(state: ESGQueryState) -> list[str]:
    """Os nomes das ferramentas chamadas neste turno, por ordem e com
    repetições.

    É a evidência da H2 e não havia coluna que a guardasse: o `audit_log`
    tinha os totais de tokens por passo e o `question_trace` o resultado, mas
    nada dizia QUE ferramentas o agente escolheu — que é o objeto da
    hipótese. Com repetições de propósito: duas chamadas ao mesmo `fetch` são
    um comportamento diferente de uma, e um conjunto perderia isso.

    Ordenado pela sequência real das mensagens, que é o que permite ler a
    cadeia de decisão — resolver, depois buscar, depois analisar — em vez de
    apenas saber que as três aconteceram."""
    nomes = []
    for message in state.get("messages") or []:
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            nome = (tool_call.get("function") or {}).get("name")
            if nome:
                nomes.append(nome)
    return nomes


# Um ANO é um número e não é uma quantidade medida: é o RÓTULO de um ponto de
# dados. Apanhado pelo arnês (ADR 182): "que indicador de pobreza tem dados mais
# recentes?" é uma pergunta de metadados, a resposta cita o ano da observação
# mais recente, e o regime saía `numeric` — a primeira versão desta função
# contava qualquer número. Mesma lógica que a excluiu do `checked_count`: o que
# faz uma resposta numérica é uma quantidade, não a etiqueta de uma.
_ANOS_CITADOS = frozenset({"year", "first_year", "last_year"})


def _has_numeric_citation(state: ESGQueryState) -> bool:
    """Se alguma citação VERIFICADA é um número.

    Um atributo de texto resolvido incrementa os mesmos contadores que um número
    — é a mesma regra de proveniência — mas não faz da resposta uma resposta
    numérica. O valor corrigido é que decide: o verificador escreve uma string
    para um atributo e um número para um valor de série."""
    verification = state.get("verification")
    # Em prosa (a produção) o modelo escreve os números na frase e não há citações
    # estruturadas: é a conferência da prosa que diz se a resposta tem números.
    # Sem isto, toda a resposta numérica da produção ficava com regime "none" no
    # `question_trace` (smoke de 2026-12-23, HD-05 e HL-04).
    if verification is not None and verification.prose_checked:
        return verification.prose_number_count > 0
    if verification is None or not verification.checked_count:
        return False
    return any(
        not cited.get("unresolved")
        and cited.get("field") not in _ANOS_CITADOS
        and not isinstance(cited.get("value"), str)
        and isinstance(cited.get("value"), (int, float))
        for cited in state.get("cited_values") or []
    )


def _answer_regime(state: ESGQueryState, *, knowledge_mode: bool) -> str:
    """Qual dos três regimes da §5.2 produziu esta resposta.

    Nomeia o canal QUALITATIVO quando existe um, e não o mais forte: os
    números são sempre verificados contra a API, nos três regimes, por isso
    dizer "numeric" a uma resposta que também tem duas páginas de explicação
    esconderia precisamente a parte cuja garantia é mais fraca. `numeric` fica
    reservado à resposta que só tem números.

    Derivado, nunca declarado, e derivado do que JÁ foi calculado neste nó —
    o modo Knowledge e o relatório de fundamentação. A §7.2 segmenta a
    groundedness por este campo, e é por isso que ele não pode ser uma
    combinação livre de vários: uma query de média precisa de partições
    disjuntas."""
    if knowledge_mode:
        return "knowledge_mode"
    report = state.get("grounding")
    if report is not None and report.enabled and not report.skipped:
        return "grounded"
    # `checked_count` não serve aqui desde que as citações passaram a cobrir
    # TEXTO — o código do indicador, a unidade, a periodicidade, uma lista de
    # regiões (ADR 149, 179, 180). Apanhado pelo arnês na sua primeira corrida
    # (ADR 182): quatro perguntas de metadados, sem um único número na resposta,
    # saíram classificadas `numeric`, e este campo é o que a §7.2 usa para
    # partir as médias. O docstring acima já dizia o que devia ser — "numeric
    # fica reservado à resposta que só tem números" — e o código tinha deixado
    # de o cumprir sem que nada falhasse.
    if _has_numeric_citation(state):
        return "numeric"
    # Nem números nem prosa pontuável: uma recusa fora de âmbito, um pedido
    # sem ferramenta que sirva, uma clarificação, uma resposta só de metadados.
    # Não é um regime de resposta e não deve entrar nas médias de nenhum dos três.
    return "none"


# --------------------------------------------------------------------------
# Fundamentação (§5.2, §6.6, Fase 4.5)
# --------------------------------------------------------------------------


def _material_mismatches(state: ESGQueryState) -> int:
    """Desvios em que a frase à volta do número foi escrita para OUTRA
    quantidade (ADR 169).

    O número na resposta está sempre certo — é o servidor que o insere da
    morada. O que isto apanha é a frase: "o ano mais recente sendo 57136",
    observado ao vivo, com a morada a apontar corretamente para um valor em
    hectares. Um arredondamento não conta, porque aí a frase aguenta."""
    verification = state.get("verification")
    if verification is None or not verification.enabled:
        return 0
    return verification.material_mismatch_count


def _low_grounding_shown(state: ESGQueryState) -> GroundingReport | None:
    """O relatório de fundamentação baixa, quando ele conta para o LEITOR (ADR 374).

    Numa resposta que cita os excertos frase a frase (ADR 372), a métrica de
    semelhança deixa de aparecer na resposta e de baixar o estado: deu 0 de 69
    respostas RAG acima do limiar nos dois retidos, e o aviso "N afirmações não
    têm suporte" contradizia as citações — 13 numa resposta em que quase todas as
    frases citavam a fonte (HI2-06). A proveniência está visível em cada frase, e
    a verificação do texto faz-se por amostragem com o juiz validado (ADR 373).
    Continua calculada e a mandar a resposta para a fila de análise (§5.2:
    "tudo é auditado"). Sem citações, o aviso volta, como recurso."""
    if _resposta_rag(state) or _CITACAO.search(state.get("final_answer") or ""):
        return None
    return _low_grounding(state)


def _low_grounding(state: ESGQueryState) -> GroundingReport | None:
    """O relatório de fundamentação quando ele acusa prosa sem suporte.

    Três razões para não acusar nada, e nenhuma é uma falha: desligado,
    saltado (sem corpus → Knowledge Mode; sem prosa qualitativa → um lookup),
    ou acima do limiar. `score` a None com `skipped` False não acontece, mas é
    tratado como ausência: um relatório meio preenchido não pode virar aviso."""
    report = state.get("grounding")
    if report is None or not report.enabled or report.skipped or report.score is None:
        return None
    # Com a verificação por frase a correr (ADR 373), o que não tinha suporte já
    # saiu ou foi reescrito e confirmado: o aviso de baixa confiança, que pela
    # métrica de semelhança disparava em 100 % das respostas RAG, deixa de ter
    # objecto. Se a verificação falhou, fica a métrica de antes.
    if (state.get("sentence_check") or {}).get("ran"):
        return None
    return report if report.score < grounding.GROUNDING_THRESHOLD else None


# --------------------------------------------------------------------------
# Knowledge Mode (§5.2, Fase 4.4)
# --------------------------------------------------------------------------

_CORPUS_TOOL = "search_esg_documents"


_CORPUS_EXHAUSTED = "corpus_does_not_cover_this"


def _corpus_outcome(state: ESGQueryState) -> str:
    """O que a pesquisa documental deu NESTE turno, do lado do servidor.

    Quatro saídas, e a distinção entre as duas primeiras é o que a proposta
    exige: "não existem chunks relevantes" (§5.2) não é o mesmo que "ninguém
    procurou". Se o agente nunca chamou a ferramenta, o corpus pode muito bem
    cobrir a pergunta — o que falta é a recuperação, e dizer ao utilizador
    "não encontrei documentação suficiente" seria falso, porque não se
    procurou. Sem esta separação a taxa de ativação do Knowledge Mode da
    §7.2 mediria também os turnos em que o agente decidiu não procurar, que
    é precisamente o que a H2 quer observar em separado.

    Derivado das chamadas reais, como `_fetch_outcome`, e não de um campo que
    alguém escreve pelo caminho: um regime declarado é um regime que depende
    do modelo classificar bem o seu próprio output."""
    results = state.get("tool_call_results") or {}
    procurou = False
    indisponivel = False
    for message in state.get("messages") or []:
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            # Formato OpenAI: o nome vive em `function`, não à cabeça. Lido
            # à cabeça, a comparação nunca dava e o Knowledge Mode nunca
            # ativava — o `_fetch_outcome` não o revelava porque só usa o id.
            if (tool_call.get("function") or {}).get("name") != _CORPUS_TOOL:
                continue
            procurou = True
            result = results.get(tool_call["id"])
            if not isinstance(result, dict):
                continue
            if result.get("error") == _CORPUS_EXHAUSTED:
                # NÃO é indisponibilidade: é o servidor a dizer ao modelo que
                # já procurou o suficiente e o corpus não cobre isto. Lido como
                # avaria, desligava o Knowledge Mode no único caso em que ele
                # tem de ativar (ADR 184).
                continue
            if result.get("error"):
                indisponivel = True
            elif result.get("excerpt_count"):
                return "covered"
    if not procurou:
        return "not_searched"
    # O índice em baixo NÃO é ausência de cobertura: prometer que não há
    # documentação quando não se conseguiu ler o índice inventa um facto
    # sobre o corpus. Cai no caminho normal de prosa sem fonte.
    return "unavailable" if indisponivel else "no_coverage"


def _knowledge_mode(state: ESGQueryState) -> bool:
    """O terceiro regime: qualitativo, sem corpus que o fundamente.

    Exige as duas metades. Sem prosa própria não há nada para sinalizar — um
    lookup numérico cujo corpus não tinha nada é só um lookup. E sem uma
    pesquisa que voltou vazia não se pode afirmar ausência de cobertura.

    Dois casos em que é o servidor a sabê-lo, sem depender de o modelo declarar
    as suas afirmações (ADR 471): as passagens foram retiradas pelo juiz, ou a
    resposta é a da ferramenta de conversa e nenhum documento cobre a pergunta."""
    if not state.get("final_answer"):
        return False
    if state.get("uncovered_retry_done") and _corpus_outcome(state) == "no_coverage":
        return True
    if _conversa_sem_documentos(state):
        return True
    return bool(_unsupported_claims(state)) and _corpus_outcome(state) == "no_coverage"


def _conversa_sem_documentos(state: ESGQueryState) -> bool:
    """The whole answer is the conversational tool's, and the search found nothing."""
    results = state.get("tool_call_results") or {}
    geral = _tool_calls_named(state, "answer_general_question")
    return bool(geral) and any(
        isinstance(r := results.get(c["id"]), dict)
        and r.get("no_document_covers")
        and (r.get("answer") or "").strip() == (state.get("final_answer") or "").strip()
        for c in geral
    )


def _knowledge_mode_note(state: ESGQueryState, status: str) -> str:
    """O flag OBRIGATÓRIO da §5.2 — mas só quando o rodapé não o diz já.

    A lista do `note_unsupported` responde "o quê"; aqui o que importa é o
    "porquê", e é isso que muda o que o utilizador deve fazer com a resposta.
    Acumular notas é o defeito que já foi reportado em uso real — parágrafos de
    aviso a seguir a uma resposta correta só confundem.

    E voltou a acontecer, por outro par: o rodapé do cliente
    (`status_answered_from_model_knowledge`, ADR 153) diz EXACTAMENTE o mesmo
    que esta nota, e foi acrescentado depois sem que a sobreposição se notasse.
    Observado em uso real a 2026-10-12, dois parágrafos seguidos com o mesmo ℹ️.

    A nota não desaparece, porque o rodapé nem sempre a diz: o estado mais grave
    ganha, e um pedido por servir ou fundamentação fraca empurram o rodapé para
    outra frase. Nesses casos o aviso da §5.2 tem de vir aqui, ou perde-se."""
    if status == "answered_from_model_knowledge":
        return ""
    # Sem UM número citado, a frase que distingue esta nota — "os números que
    # contém foram mesmo assim verificados" — não é sobre nada. O que sobra dela
    # é o regime, e o regime é o que o rodapé já diz. Observado numa resposta que
    # era inteira um pedido de clarificação, com quatro blocos de aviso e zero
    # números (ADR 225).
    if not (state.get("cited_values") or []):
        return ""
    return catalog.get("note_knowledge_mode", _locale(state))


def falhas_de_infraestrutura_por_recuperar(state: ESGQueryState) -> list[str]:
    """Ferramentas que falharam por INFRAESTRUTURA e nunca mais voltaram a
    correr bem neste turno.

    O `tool_failures` já recolhia estes códigos — para a auditoria, e só para
    ela: o estado final ignorava-os. Observado em uso real (ADR 239): uma
    pergunta sobre nove indicadores levou TRÊS `api_timeout` do Banco Mundial,
    o modelo entregou seis deles com "não foi possível obter, posso buscar se
    confirmar", e a resposta saiu `verified` com zero pedidos por cobrir. A
    cobertura não os apanha porque a pergunta não NOMEAVA indicadores — foi o
    modelo que os escolheu, e a regra é deliberadamente estreita (ADR 138).

    "Por recuperar" e não "aconteceu": uma falha seguida de uma chamada bem
    sucedida à MESMA ferramenta é um soluço, não uma lacuna, e marcar o turno
    por isso seria ruído. A ordem lê-se das `messages`, que são deste turno.
    """
    resultados = state.get("tool_call_results") or {}
    falhadas: dict[str, str] = {}
    for message in state.get("messages") or []:
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            resultado = resultados.get(tool_call["id"])
            if not isinstance(resultado, dict):
                continue
            nome = tool_call["function"]["name"]
            erro = resultado.get("error")
            if TOOL_FAILURE_AXIS.get(erro) == "infrastructure":
                falhadas[nome] = erro
            elif erro is None:
                # Correu bem DEPOIS de ter falhado: a lacuna fechou-se.
                falhadas.pop(nome, None)
    return sorted(set(falhadas.values()))


def _prosa_sem_fonte(state: ESGQueryState) -> list[float]:
    """Os números da prosa que nenhuma fonte explica, quando o verificador está
    desligado e o modelo os escreveu (ADR 406)."""
    verificacao = state.get("verification")
    return list(getattr(verificacao, "prose_unsourced", None) or [])


def _declared_unverified(state: ESGQueryState) -> list[dict]:
    """Citações cujo número é a aritmética do MODELO, sem morada que o confronte.

    Só existem com o sandbox desligado — a condição da H1b (§7.1). O estado tem
    de as ver: sem isto, um turno em que o único número é um cálculo do modelo
    saía `verified`, que é a afirmação mais forte que este sistema faz e aqui
    seria falsa. Entra no mesmo estado que a prosa pouco fundamentada porque,
    para quem lê, diz a mesma coisa — entregue, com menos confiança."""
    return [c for c in (state.get("cited_values") or []) if c.get("declared_unverified")]


def _status_for(state: ESGQueryState, unresolved: list[str], uncovered: list[str]) -> str:
    """Most severe outcome wins. A request left unanswered ranks above
    everything else: a wrong or unconfirmable number is at least an
    attempt at what was asked, whereas an unanswered request means part
    of the question was dropped. Unsupported prose ranks BELOW a diverging
    number: content the model openly declares as its own is a weaker
    claim, whereas a cited value that does not match its source is an
    outright contradiction."""
    verification = state["verification"]
    # Uma ferramenta de dados que falhou e nunca recuperou é um pedido por
    # servir, nomeado ou não: o leitor pediu números e parte deles não existe na
    # resposta (ADR 239). Entra no MESMO estado que um pedido em falta, porque
    # para quem lê é a mesma coisa — ficou por responder.
    if uncovered or _failed_derivations(state) or falhas_de_infraestrutura_por_recuperar(state):
        # Um cálculo que nunca produziu valor é um pedido por servir, ainda
        # que os seus inputs tenham chegado e confiram (ADR 112).
        return "delivered_with_caveats"
    if (
        unresolved
        or _low_grounding_shown(state) is not None
        or _declared_unverified(state)
        or _prosa_sem_fonte(state)
    ):
        # A placeholder the model never cited leaves a visible gap in the
        # answer — never "verified", whatever the verifier says about the
        # values that DID get filled.
        #
        # Prosa abaixo do limiar de fundamentação entra no MESMO estado, e não
        # num novo: para quem lê, as duas dizem a mesma coisa — entregue, com
        # menos confiança do que o habitual. Quem precisa de as separar é a
        # §7.2, e essa lê o `grounding` da auditoria, onde está a pontuação, a
        # razão e as frases (ADR 156).
        #
        # Um desvio MATERIAL entra aqui pelo mesmo argumento: o número está
        # certo e a frase à volta dele pode não estar. Era o único dos três
        # sinais que não tinha consequência nenhuma — contava-se e seguia
        # `verified` (ADR 169).
        #
        # Um estado só para as três reservas desde o ADR 432 (incompleta, baixa
        # confiança, texto sem fonte): a nota na resposta diz qual delas é.
        return "delivered_with_caveats"
    if verification is None or not (verification.enabled or verification.prose_checked):
        return "completed"
    if (
        _unsupported_claims(state)
        or _knowledge_mode(state)
        or (_o_que_o_catalogo_nao_documenta(state) and not _juiz_julgou_tudo(state))
    ):
        # O segundo caso (ADR 341): a pergunta pediu um atributo que o
        # catálogo não tem, e o que a resposta diz dele vem da memória do
        # modelo — declarado ou não, medido em 14 de 14.
        # Every cited number checked out — but calling this "verified"
        # would extend a guarantee that only covers the numbers to prose
        # that has no source at all.
        #
        # Knowledge Mode é o caso em que essa prosa é a resposta CERTA a dar:
        # procurou-se no corpus e não havia fontes, e escalar para um humano
        # que também não as tem seria inútil (§5.2). Continua a não ser
        # "verified" — só os números o são —, mas é um regime, não um defeito,
        # e a §7.2 segmenta-o fora da métrica de fundamentação.
        return (
            "answered_from_model_knowledge" if _knowledge_mode(state) else "delivered_with_caveats"
        )
    conferidos = (
        verification.checked_count if verification.enabled else verification.prose_number_count
    )
    if not conferidos:
        # Nada foi verificado porque nada havia para verificar. "verified"
        # aqui é verdade vazia — um "todos" sobre conjunto vazio — e
        # mentira prática: observado em uso real, uma recusa de pedido fora
        # de âmbito saiu etiquetada como tendo os números confirmados
        # (ADR 142). Não é "completed": esse é o verificador desligado.
        #
        # Uma resposta RAG em que o juiz correu (ADR 432) foi conferida, frase a
        # frase, contra os excertos: o que ficou tem suporte. Sair "sem números"
        # dizia ao leitor que nada tinha sido confirmado, e o estado mudava de
        # corrida para corrida só por o modelo ter escrito, ou não, um número
        # tirado de um relatório.
        if texto_confirmado_pelo_juiz(state):
            return "verified"
        return "answered_without_values"
    return "verified"


def texto_confirmado_pelo_juiz(state: ESGQueryState) -> bool:
    """O juiz julgou o texto contra os excertos e a fundamentação é a dele (ADR 430)."""
    relatorio = state.get("grounding")
    return bool(
        (state.get("sentence_check") or {}).get("ran")
        and relatorio is not None
        and getattr(relatorio, "reason", None) == "judged"
    )


def _fetch_outcome(state: ESGQueryState) -> tuple[int, int]:
    """(calls that returned data, calls that failed on infrastructure) for
    this turn. Scoped like `tool_failures`, and to the same window."""
    results = state.get("tool_call_results") or {}
    served = failed = 0
    for message in state.get("messages") or []:
        if message.get("role") != "assistant":
            continue
        for tool_call in message.get("tool_calls") or []:
            result = results.get(tool_call["id"])
            if not isinstance(result, dict):
                continue
            if TOOL_FAILURE_AXIS.get(result.get("error")) == "infrastructure":
                failed += 1
            elif "error" not in result:
                served += 1
    return served, failed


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

    # An infrastructure failure never reaches the coverage scan below —
    # a tool that raised produced no bundles to inspect, so a turn where
    # the API was down read as `none`, i.e. "everything asked for came
    # back". Measured live (ADR 102): `verified` + `none` on turns that
    # delivered nothing at all. `status` is right there (no number
    # diverged, because there were none); it is THIS axis that was lying.
    served, failed = _fetch_outcome(state)
    if failed:
        return "no_answer" if not served else "partial"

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
        # O par da H2c TEM de ser registado aqui também, e este é o caso que
        # mais importa: um turno `degraded` depois de uma recusa é o
        # `cost_the_turn` (ADR 215). O retorno antecipado deste caminho fazia-o
        # perder-se, pelo que o único resultado que a hipótese precisava de
        # contar era o único que nunca aparecia — medido no F-01, duas corridas
        # com `search_retry` disparado e zero recusas registadas.
        if recusas := refusal_outcomes(state, "degraded"):
            await _record_audit_event(state["trace_id"], "refusal_outcomes", {"refusals": recusas})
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

    state = {
        **state,
        "final_answer": com_as_analises_arredondadas(sem_controlos(state["final_answer"]), state),
    }
    lineage = _build_lineage(state)
    _, unresolved = _fill_placeholders(
        state["final_answer"], state["cited_values"] or [], state.get("tool_call_results")
    )
    # Uma frase cujos marcadores ficaram TODOS por preencher não chega ao leitor
    # (ADR 321): "o maior é —" não é uma resposta. `unresolved` fica o da
    # resposta inteira, para o estado e o aviso continuarem a contá-los.
    sem_vazias, retiradas = _sem_frases_sem_valor(state["final_answer"], unresolved)
    filled_answer, _ = _fill_placeholders(
        sem_vazias, state["cited_values"] or [], state.get("tool_call_results")
    )
    if unresolved:
        logger.warning(
            "report_unresolved_placeholders",
            extra={"trace_id": state["trace_id"], "placeholders": unresolved},
        )
    # Opção A (ADR 376, decisão do David): o leitor não vê números no texto. Os
    # ids `[e2]` do modelo servem ao servidor — a ordem da lista de fontes e as
    # métricas offline — e saem do texto; a resposta RAG leva a lista de TODOS os
    # documentos recebidos e uma linha fixa sobre o que ela é.
    filled_answer, citados = _com_as_citacoes_numeradas(filled_answer, state, mostrar=False)
    filled_answer = _sem_restos_das_citacoes(filled_answer)
    rag = _resposta_rag(state)
    if rag:
        filled_answer = _sem_a_lista_de_fontes_do_modelo(filled_answer)
    caveat = _caveat_note(state, unresolved)
    uncovered = uncovered_intent_entries(state)
    knowledge_mode = _knowledge_mode(state)
    regime = _answer_regime(state, knowledge_mode=knowledge_mode)
    # O estado é calculado ANTES do texto porque o texto depende dele: a nota do
    # Knowledge Mode só se escreve quando o rodapé do cliente NÃO a vai dizer.
    # Nada em `_status_for` depende da resposta final, pelo que subir a chamada
    # não muda o que ela devolve.
    status = _status_for(state, unresolved, uncovered)
    nota_por_responder = _uncovered_note(state) or (
        _parte_sem_valor_note(state) if retiradas else None
    )
    citadas_pelo_servidor = _o_que_o_catalogo_documenta(state)
    final_answer = (
        filled_answer
        + (_documented_note(citadas_pelo_servidor, state) or "")
        + (_verdict_note(state) or "")
        + (nota_por_responder or "")
        + (
            _knowledge_mode_note(state, status)
            if knowledge_mode
            # Com a verificação por frase a correr (ADR 377), o que ficou foi
            # confirmado: a linha "pode incluir contexto geral" deixava de ser
            # verdade. Fica a nota do que foi retirado, se houve.
            else (
                (
                    ""
                    if (state.get("sentence_check") or {}).get("ran")
                    else catalog.get("note_rag_basis", _locale(state))
                )
                if rag
                else (_unsupported_note(state) or "")
            )
        )
        + (_out_of_scope_note(state) or "")
        + (_undocumented_note(state) or "")
        + (_sources_note(state, citados) or "")
        + (
            _follow_up_note(
                state,
                unanswered=bool(
                    uncovered or state.get("out_of_scope") or _unservable_requests(state)
                ),
            )
            or ""
        )
        + (caveat or "")
    ).lstrip()
    fallback_level = _fallback_level_for(state, uncovered)

    # A decomposição por passo é o que permite dizer QUAL passo custa — a
    # §7.2 pede-a, e sem ela a comparação de preço entre modelos é palpite
    # (ADR 127).
    custo = token_meter.summary()
    # A H2c precisa do PAR (resposta rejeitada, resultado final) e é aqui que ele
    # fecha: os nós de recusa são síncronos e não escrevem na auditoria (ADR 215).
    recusas = refusal_outcomes(state, status)
    if recusas:
        await _record_audit_event(state["trace_id"], "refusal_outcomes", {"refusals": recusas})
    await _record_audit_event(
        state["trace_id"],
        "report_completed",
        {
            "status": status,
            "fallback_level": fallback_level,
            # A taxa de ativação do Knowledge Mode é uma métrica da §7.2, e o
            # resultado da pesquisa documental é o que a torna interpretável:
            # "sem cobertura" e "não se procurou" produzem prosa igual e
            # significam coisas opostas.
            "corpus_outcome": _corpus_outcome(state),
            "knowledge_mode": knowledge_mode,
            "answer_regime": regime,
            # No audit_log (180 dias) além do question_trace (90): a pergunta
            # "o agente escolheu recuperar?" é uma tendência, e uma tendência
            # precisa da tabela que vive mais tempo (mesmo argumento da ADR 91).
            "tools_invoked": _tools_invoked(state),
            # A métrica de fundamentação da §7.2 sai daqui, por resposta. Vai
            # inteira — pontuação, razão do salto e frases — porque a
            # groundedness reporta-se por condição da H3 e uma média não se
            # recompõe a partir de um booleano.
            **(
                {"grounding": state["grounding"].model_dump()}
                if state.get("grounding") is not None
                else {}
            ),
            # Count only: the texts live in question_trace (90 days), but a
            # trend needs the longer-lived table (ADR 91).
            "unservable_request_count": len(_unservable_requests(state)),
            # Declarados contra derivados: a §7.2 precisa de saber se a demanda
            # por uma ferramenta nova veio do modelo a reconhecê-la ou do
            # servidor a reconhecê-la por ele (ADR 175).
            "unservable_declared_count": len(state.get("unservable_requests") or []),
            # H1b (ADR 103): the two conditions of the verification ladder
            # fail DIFFERENTLY, so one rate cannot report both. Construction
            # turns a bad citation into a visible gap; detection turns it
            # into a wrong number that is flagged. Reading only "numeric
            # error rate" would score the first as an improvement while
            # hiding what it cost — answers that are incomplete instead.
            # Kept here, in audit_log (180 days), because question_trace
            # holds the full verification blob for only 90.
            "gap_count": len(unresolved),
            **(
                {
                    # H1a (ADR 107): os dois braços são verificação ligada
                    # contra desligada, e é `enabled` que os distingue —
                    # a VERIFICATION_MODE desapareceu com a detecção.
                    "verification_enabled": verification.enabled,
                    "reference_resolved_count": verification.reference_resolved_count,
                    "reference_mismatch_count": verification.reference_mismatch_count,
                    # A magnitude e não só a contagem: 820 turnos deram sete
                    # desvios e nenhuma quantidade registada, o que impediu
                    # escolher qualquer limiar a partir de dados reais (ADR 169).
                    "reference_mismatches": verification.reference_mismatches,
                    "material_mismatch_count": verification.material_mismatch_count,
                    "reference_unresolved_count": verification.reference_unresolved_count,
                }
                if (verification := state.get("verification")) is not None
                else {}
            ),
            "prompt_versions": state["prompt_versions"],
            "token_usage": state["token_usage"],
            "lineage": [entry.model_dump() for entry in lineage],
        },
        # Na COLUNA dedicada, não em `details`: o state só conta
        # total_tokens por passo, e uma comparação de preço precisa de
        # separar entrada, saída e cache, que têm preços diferentes.
        token_usage=custo,
    )

    await _record_question_trace(
        state,
        status=status,
        fallback_level=fallback_level,
        answer_regime=regime,
        uncovered_requests=[{"request": index, "text": intent.text} for index, intent in uncovered],
    )

    if knowledge_mode:
        await _queue_for_analysis(state, reason="knowledge_mode")
    elif _material_mismatches(state):
        # O terceiro motivo da fila. Um desvio material é raro — sete em 820
        # turnos (ADR 169) — e é por isso que precisa de ser guardado: a
        # magnitude e a frase só se estudam se sobreviverem ao turno.
        await _queue_for_analysis(state, reason="reference_mismatch")
    elif _low_grounding(state) is not None:
        # A fila de análise posterior da §6.8. "Escalar para um humano" é
        # isto e só isto: uma amostra para revisão offline, nunca um bloqueio
        # nem uma espera para quem perguntou.
        await _queue_for_analysis(state, reason="low_confidence_grounding")

    return {
        **state,
        "final_answer": final_answer,
        # As citações do servidor entram na lista do turno (ADR 361): é por elas
        # que a resposta se audita e que o avaliador vê o atributo citado.
        "cited_values": [
            *(state.get("cited_values") or []),
            *({k: v for k, v in c.items() if not k.startswith("_")} for c in citadas_pelo_servidor),
        ],
        "answer_lineage": lineage,
        "status": status,
        "fallback_level": fallback_level,
        **_folded_history(state),
    }
