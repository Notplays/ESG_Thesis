"""Structured JSON logging with trace_id propagation. Fase 1.3 (IMPLEMENTATION_PLAN.md).

stdlib logging + a ContextVar for trace_id — no structlog dependency. Only
the entrypoint (src/api/main.py) calls configure_logging(); every other
module just does `logger = logging.getLogger(__name__)` and inherits the
JSON formatter on the root logger. trace_id is set once per request by the
X-Request-ID middleware (Fase 1.5) via set_trace_id() and read back here
without threading it through every function signature.
"""

import json
import logging
import sys
from contextvars import ContextVar
from typing import Any

_trace_id: ContextVar[str | None] = ContextVar("trace_id", default=None)

_RESERVED_RECORD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "extra_fields",
}


def set_trace_id(trace_id: str | None) -> None:
    _trace_id.set(trace_id)


def get_trace_id() -> str | None:
    return _trace_id.get()


class JSONFormatter(logging.Formatter):
    """One JSON object per line on stdout — trace_id from the ContextVar,
    plus any caller-supplied `extra` fields, plus exception info if present.
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": get_trace_id(),
        }
        # Fields passed via logger.info(..., extra={"user_id": ...}) land as
        # plain attributes on the record — pick up anything not already a
        # standard LogRecord attribute instead of requiring a nested dict.
        for key, value in record.__dict__.items():
            if key not in _RESERVED_RECORD_ATTRS and key not in payload:
                payload[key] = value
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: int = logging.INFO) -> None:
    """Idempotent: safe to call more than once (e.g. under --reload)."""
    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JSONFormatter())
    root.addHandler(handler)
