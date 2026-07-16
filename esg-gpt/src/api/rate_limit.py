"""Rate limiting (slowapi + Redis). Fase 1.5 (IMPLEMENTATION_PLAN.md), proposta §5.3.

Rate-limit key = the validated API key's logical user_id ("rate-limit key =
user_id lógico da key", proposta §5.3) — not the raw IP, so a shared
connection or NAT doesn't get lumped into one bucket. A missing or invalid
key falls back to the client's IP: unauthenticated requests still get
throttled (each source separately), rather than either being exempt or all
sharing one bucket that a single bad actor could exhaust for everyone.

Limit itself (60/minute) is provisional — SLOs get calibrated for real in
Fase 2 (proposta §5.14), same as every other threshold in this project
(0.85/0.10 resolution cascade, 0.75 confidence, etc.).
"""

import os

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from src.api.auth import resolve_user_sync

DEFAULT_RATE_LIMIT = "60/minute"


def rate_limit_key(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        raw_key = auth_header[len("Bearer ") :]
        user = resolve_user_sync(raw_key)
        if user is not None:
            return user.user_id
    return get_remote_address(request)


limiter = Limiter(
    key_func=rate_limit_key,
    storage_uri=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
)
