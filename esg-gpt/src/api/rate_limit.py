"""Rate limiting (slowapi + Redis). Fase 1.5, proposta §5.3.

Rate-limit key = the validated API key's logical user_id ("rate-limit key =
user_id lógico da key", proposta §5.3) — not the raw IP, so a shared
connection or NAT doesn't get lumped into one bucket. A missing or invalid
key falls back to the client's IP: unauthenticated requests still get
throttled (each source separately), rather than either being exempt or all
sharing one bucket that a single bad actor could exhaust for everyone.

Limit: 5/minute, lowered from 60 once the real cost of a question was known.
A question takes ~30s or more end to end (up to 16 tool iterations, each one
an LLM call, plus retrieval and sometimes a sandboxed calculation), so one
user cannot reach 60 in a minute even trying — a limit nobody can hit
protects nothing. At 5 it bites: it is roughly 2.5x what a single person can
actually consume while reading the answers, which leaves room for a genuine
burst and still caps a loop or a script.
"""

import os

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from src.api.auth import SESSION_COOKIE, resolve_user_sync, resolve_visitor_sync

# CHAT_RATE_LIMIT is for a local test API only; production leaves it unset.
DEFAULT_RATE_LIMIT = os.environ.get("CHAT_RATE_LIMIT") or "5/minute"


def client_ip(request: Request) -> str:
    """The visitor's address. Behind the `edge` nginx every request comes from
    its container, so the address it saw is in X-Real-IP, which it overwrites
    on every request (ADR 436); the API is not reachable from outside except
    through it. Without the header (OpenWebUI, host scripts) it is the peer."""
    return request.headers.get("x-real-ip") or get_remote_address(request)


def rate_limit_key(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_key = auth_header[len("Bearer ") :]
        user = resolve_user_sync(raw_key)
        if user is not None:
            return user.user_id
    visitor = resolve_visitor_sync(request.cookies.get(SESSION_COOKIE))
    if visitor is not None:
        return visitor.user_id
    return client_ip(request)


limiter = Limiter(
    key_func=rate_limit_key,
    storage_uri=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
    # Degradar para contagem em memória quando o Redis não responde, em vez de
    # levantar e derrubar o pedido. Duas razões, e a segunda é a que o apanhou:
    #
    # - em produção, uma falha do Redis passaria a 500 em TODOS os pedidos, e o
    #   limite de pedidos é uma proteção, não uma dependência crítica: contar por
    #   processo durante a falha é pior do que contar bem e melhor do que não
    #   servir;
    # - o Limiter é construído no IMPORT, com o Redis no `storage_uri`, pelo que
    #   qualquer teste que exercite o endpoint abria uma ligação real. Sem `.env`
    #   — o caso do CI — eram sete falhas em `ConnectionError`, e com `.env` os
    #   testes passavam a bater no Redis de desenvolvimento sem ninguém saber
    #   (ADR 222).
    in_memory_fallback_enabled=True,
)
