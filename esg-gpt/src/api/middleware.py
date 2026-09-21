"""X-Request-ID middleware. Fase 1.5 (IMPLEMENTATION_PLAN.md).

Generates a request ID (or forwards one the client already sent) and binds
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


class RequestIDMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        request_id = request.headers.get(REQUEST_ID_HEADER) or str(uuid.uuid4())
        set_trace_id(request_id)
        # Mesmo ponto de entrada do trace_id, pelo mesmo motivo: quem chama
        # o modelo tem o `usage` mas não tem o pedido (ADR 127).
        token_meter.start()
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = request_id
        return response
