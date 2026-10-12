"""Resumable clarification — generic interrupt()+resume mechanism used by
any node that needs to ask the user to pick among concrete options.

The 30-min TTL applies to our own audit_log, not the checkpointer's
internal tables (those have no stable per-row timestamp to base a TTL on).
offer/choose/expire are recorded as audit events under the same trace_id,
reusing the existing audit table instead of a dedicated one.

`validate_resumed_choice` is pure (no I/O) by design — the calling node
decides what to do with False. src/agents/orchestrator.py:ask_user_to_clarify
treats it like a declined clarification, never a raised exception: resume
is API-exposed input (any client with a valid key, not just the UI), so an
out-of-set value must degrade gracefully, not crash the request.
"""

import json
import logging
import re
import unicodedata
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from src.api.db import get_session_factory
from src.i18n import catalog
from src.models.contracts import ClarificationOption, ClarificationRequest
from src.models.db import AuditLog
from src.tools import audit

logger = logging.getLogger(__name__)

CLARIFICATION_TTL_SECONDS = 30 * 60
CLARIFICATION_EVENT_TYPES = (
    "clarification_offered",
    "clarification_chosen",
    "clarification_expired",
)


async def _record_event(trace_id: str, thread_id: str, event_type: str, details: dict) -> None:
    await audit.record_event(trace_id, event_type, details, thread_id=thread_id)


_ALREADY_OFFERED = text(
    "select 1 from audit_log where trace_id = :trace_id "
    "and event_type = 'clarification_offered' and details = cast(:details as jsonb) limit 1"
)


async def record_clarification_offered(
    trace_id: str, thread_id: str, clarification: ClarificationRequest
) -> None:
    """Recorded BEFORE interrupt(), and therefore idempotently.

    Resuming an interrupt re-executes the whole node from the top, so
    everything before interrupt() runs a second time — measured: every
    clarification produced two identical `clarification_offered` rows,
    doubling any count of how often the system asks, which is exactly one
    of the metrics Fase 7 reports.

    Moving the write after interrupt() would have removed the duplicate
    and the signal with it: a clarification the user never answers would
    stop being recorded at all, and "offered but abandoned" is a real
    outcome worth counting. So the write stays where it is and is made
    idempotent instead, keyed on the details being byte-identical — a
    genuine second offer within the same question carries different
    options, since the model is instructed never to repeat the same
    ones."""
    details = {
        "type": clarification.type,
        "options": [opt.model_dump() for opt in clarification.options],
    }
    session_factory = get_session_factory()
    async with session_factory() as session:
        already = (
            await session.execute(
                _ALREADY_OFFERED, {"trace_id": trace_id, "details": json.dumps(details)}
            )
        ).first()
    if already:
        logger.debug(
            "clarification_offered_replay_skipped",
            extra={"trace_id": trace_id, "thread_id": thread_id},
        )
        return

    await _record_event(trace_id, thread_id, "clarification_offered", details)


async def record_clarification_chosen(trace_id: str, thread_id: str, chosen_value: str) -> None:
    await _record_event(trace_id, thread_id, "clarification_chosen", {"chosen_value": chosen_value})


async def record_clarification_expired(trace_id: str, thread_id: str) -> None:
    await _record_event(trace_id, thread_id, "clarification_expired", {})


# Ordinais escritos por extenso, nas línguas em que a clarificação é apresentada.
# Até dez porque nenhuma clarificação oferece mais do que isso.
_ORDINAIS: dict[str, int] = {}
for _n, _palavras in enumerate(
    (
        ("primeiro", "primeira", "first", "primero", "primera", "premier", "première", "primo"),
        ("segundo", "segunda", "second", "segunda", "deuxième", "secondo"),
        ("terceiro", "terceira", "third", "tercero", "tercera", "troisième", "terzo"),
        ("quarto", "quarta", "fourth", "cuarto", "cuarta", "quatrième"),
        ("quinto", "quinta", "fifth", "cinquième"),
        ("sexto", "sexta", "sixth", "sixième"),
        ("setimo", "setima", "seventh", "septimo", "septième"),
        ("oitavo", "oitava", "eighth", "octavo", "huitième"),
        ("nono", "nona", "ninth", "noveno", "neuvième"),
        ("decimo", "decima", "tenth", "decimo", "dixième"),
    ),
    start=1,
):
    for _p in _palavras:
        _ORDINAIS[_p] = _n


def _sem_acentos(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _posicao_pedida(texto: str, total: int) -> int | None:
    """A posição que o texto nomeia (1-indexada), ou None.

    Um dígito só ("2") ou um ordinal por extenso ("o segundo", "the second"). A
    ordem é a que o utilizador VIU — as opções são as mesmas que lhe foram
    apresentadas, pelo que não é uma propriedade acidental: é a lista à frente
    dele. Fora do intervalo devolve None, porque "o quinto" de três opções não é
    uma escolha, é um engano.
    """
    normalizado = _sem_acentos(texto).lower().strip()
    if normalizado.isdigit():
        posicao = int(normalizado)
    else:
        encontrados = {
            _ORDINAIS[palavra]
            for palavra in re.findall(r"[a-z]+", normalizado)
            if palavra in _ORDINAIS
        }
        # Dois ordinais na mesma frase não escolhem nada: "entre o primeiro e o
        # segundo" é uma pergunta, não uma seleção.
        if len(encontrados) != 1:
            return None
        posicao = encontrados.pop()
    return posicao if 1 <= posicao <= total else None


def resolve_resumed_choice(clarification: ClarificationRequest, resumed_value: str) -> str | None:
    """O valor que a resposta do utilizador nomeia, ou None se nenhum.

    Três formas, todas DETERMINÍSTICAS — o valor, a etiqueta, ou a posição:

        "EG.IMP.CONS.ZS"                      → o valor, como sempre
        "Importações de energia, líquidas..."  → a etiqueta que lhe foi mostrada
        "o segundo" · "2"                      → a posição na lista que viu

    Medido em uso real (ADR 223): a interface mostra o código em letra pequena ao
    lado de uma etiqueta legível e diz "responde com uma das opções acima" — e as
    pessoas respondem pela etiqueta ou pela ordem. Antes isso era tratado como
    "nenhuma destas", o que apagava os candidatos todos e dava uma resposta a
    dizer que não conseguiu identificar o indicador.

    Continua a não haver interpretação: nada de correspondência aproximada, nada
    de perguntar ao modelo. O que não casar exactamente por uma destas três vias
    é uma pergunta nova, não uma retoma."""
    texto = (resumed_value or "").strip()
    if not texto:
        return None
    for opcao in clarification.options:
        if texto == opcao.value:
            return opcao.value
    alvo = _sem_acentos(texto).casefold()
    for opcao in clarification.options:
        if alvo in (
            _sem_acentos(opcao.value).casefold(),
            _sem_acentos(opcao.label or "").casefold(),
        ):
            return opcao.value
    posicao = _posicao_pedida(texto, len(clarification.options))
    return clarification.options[posicao - 1].value if posicao else None


def validate_resumed_choice(clarification: ClarificationRequest, resumed_value: str) -> bool:
    """Outside the offered set = a new question, not a resume."""
    return resolve_resumed_choice(clarification, resumed_value) is not None


async def is_clarification_expired(thread_id: str) -> bool:
    """True if this thread's most recent clarification event is still
    'offered' (not yet chosen or expired) and the TTL has passed."""
    session_factory = get_session_factory()
    async with session_factory() as session:
        latest = await session.scalar(
            select(AuditLog)
            .where(
                AuditLog.thread_id == thread_id,
                AuditLog.event_type.in_(CLARIFICATION_EVENT_TYPES),
            )
            .order_by(AuditLog.created_at.desc())
            .limit(1)
        )
    if latest is None or latest.event_type != "clarification_offered":
        return False
    age = datetime.now(UTC) - latest.created_at
    return age > timedelta(seconds=CLARIFICATION_TTL_SECONDS)


# A user picking among concrete candidates (e.g. indicator_ambiguous)
# needs an escape hatch when none of the offered options actually fit.
NONE_OF_THESE_VALUE = "none_of_these"


def with_decline_option(
    options: list[ClarificationOption], *, locale: str | None = None
) -> list[ClarificationOption]:
    """Appends the escape-hatch option to a list of concrete candidates,
    in `locale` (ADR 57's message catalog — falls back to English when
    locale is unset or untranslated) — never hardcoded to one language
    regardless of who's asking."""
    label = catalog.get("none_of_these", locale)
    return [*options, ClarificationOption(value=NONE_OF_THESE_VALUE, label=label)]
