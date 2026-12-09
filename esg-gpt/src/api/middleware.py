"""X-Request-ID middleware. Fase 1.5 (IMPLEMENTATION_PLAN.md).

Generates a request ID (or forwards one the client already sent, if it is a
UUID) and binds
it to the trace_id ContextVar (src/api/logging_config.py) so every log line
emitted while handling this request carries it — this is what finally makes
trace_id non-null in the JSON logs. Echoed back in the response header so a
caller (or the Pipe Function) can correlate its own logs against ours.
"""

import uuid

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from src.api.logging_config import set_trace_id
from src.tools import token_meter

REQUEST_ID_HEADER = "X-Request-ID"


def _request_id(sent: str | None) -> str:
    """The client's id only if it is a UUID, normalised; otherwise a new one.

    The id becomes the turn's trace_id, a varchar(64) key in the audit tables.
    Taken as sent, a 65-character id made the audit insert fail in silence and
    the visitor's turn cost nothing (security review, 2026-12-09)."""
    if sent:
        try:
            return str(uuid.UUID(sent.strip()))
        except ValueError:
            pass
    return str(uuid.uuid4())


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = _request_id(request.headers.get(REQUEST_ID_HEADER))
        set_trace_id(request_id)
        # Mesmo ponto de entrada do trace_id, pelo mesmo motivo: quem chama
        # o modelo tem o `usage` mas não tem o pedido (ADR 127).
        token_meter.start()
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
