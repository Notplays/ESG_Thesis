"""The one place an audit row is written.

Four modules held a near-identical `_record_audit_event`, and that is how a
guarantee stops being one: the write MUST NOT fail the turn it is describing.
Observado ao vivo (ADR 178) — o INSERT do `analysis_completed` rebentou por um
NUL no código gerado, a exceção subiu do `run_analysis`, e uma análise CORRETA
chegou ao modelo como `execute_tool_unexpected_error`. O modelo repetiu o
cálculo quatro vezes e acabou a citar o valor bruto.

Perder uma linha de auditoria é mau; perder uma resposta correta por causa dela
é pior. A falha continua registada no log da aplicação, que é onde se vê que a
auditoria tem um problema — sem que o utilizador pague por isso.

O NUL em si é tratado uma camada abaixo, no tipo da coluna
(`src/models/db.py`), para que nenhum caminho de escrita possa esquecer-se.
"""

import logging

from src.api.db import get_session_factory
from src.models.db import AuditLog

logger = logging.getLogger(__name__)


async def record_event(
    trace_id: str,
    event_type: str,
    details: dict | None = None,
    *,
    thread_id: str | None = None,
    token_usage: dict | None = None,
) -> bool:
    """Writes one audit row. Returns whether it was written — never raises."""
    try:
        session_factory = get_session_factory()
        async with session_factory() as session, session.begin():
            session.add(
                AuditLog(
                    trace_id=trace_id,
                    thread_id=thread_id,
                    event_type=event_type,
                    details=details,
                    token_usage=token_usage,
                )
            )
    except Exception:
        logger.exception(
            "audit_event_not_recorded", extra={"trace_id": trace_id, "event": event_type}
        )
        return False
    logger.info(event_type, extra={"trace_id": trace_id, "thread_id": thread_id})
    return True
