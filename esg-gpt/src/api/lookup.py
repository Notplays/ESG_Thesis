"""Minimal lookup route. Fase 1.4 (IMPLEMENTATION_PLAN.md).

TEMPORARY, not the final design. The real pipeline (NL question ->
Contextualizer -> Supervisor -> Query Planning w/ hybrid resolution
cascade -> Structured Retrieval) is Fase 2 (proposta §6). This endpoint
exists only to close the Fase 1 acceptance loop end-to-end with a REAL
value: OpenWebUI -> Pipe -> FastAPI autenticado -> valor real da API — it
takes an already-resolved indicator_code/country_code, not a natural
language question. Delete this file once the Fase 2 Supervisor exists and
the Pipe forwards to the real graph instead.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from src.api.auth import get_current_user
from src.api.rate_limit import DEFAULT_RATE_LIMIT, limiter
from src.models.db import User
from src.tools.worldbank import CachedWorldBankData, WorldBankAPIError, get_cached_or_fetch

logger = logging.getLogger(__name__)

router = APIRouter()


class LookupRequest(BaseModel):
    indicator_code: str
    country_code: str
    date_range: str | None = None


@router.post("/v1/lookup")
@limiter.limit(DEFAULT_RATE_LIMIT)
async def lookup(
    request: Request,
    body: LookupRequest,
    user: User = Depends(get_current_user),
) -> CachedWorldBankData:
    try:
        return await get_cached_or_fetch(
            body.indicator_code, body.country_code, date_range=body.date_range
        )
    except WorldBankAPIError as exc:
        logger.warning(
            "lookup_unresolvable_indicator",
            extra={
                "indicator_code": body.indicator_code,
                "country_code": body.country_code,
                "user_id": user.user_id,
            },
        )
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc
