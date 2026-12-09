"""Unit tests for src/api/middleware.py (Fase 1.5, IMPLEMENTATION_PLAN.md)."""

import uuid

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from src.api.logging_config import get_trace_id
from src.api.middleware import REQUEST_ID_HEADER, RequestIDMiddleware


@pytest.fixture
def app() -> FastAPI:
    test_app = FastAPI()
    test_app.add_middleware(RequestIDMiddleware)

    @test_app.get("/echo-trace-id")
    async def echo_trace_id() -> dict[str, str | None]:
        return {"trace_id": get_trace_id()}

    return test_app


@pytest.mark.asyncio
async def test_generates_request_id_when_absent(app: FastAPI) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/echo-trace-id")
    request_id = resp.headers[REQUEST_ID_HEADER]
    uuid.UUID(request_id)  # raises if not a valid UUID
    assert resp.json()["trace_id"] == request_id


@pytest.mark.asyncio
async def test_forwards_a_client_supplied_uuid(app: FastAPI) -> None:
    sent = str(uuid.uuid4())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/echo-trace-id", headers={REQUEST_ID_HEADER: sent})
    assert resp.headers[REQUEST_ID_HEADER] == sent
    assert resp.json()["trace_id"] == sent


@pytest.mark.asyncio
async def test_nginx_request_id_is_read_as_a_uuid(app: FastAPI) -> None:
    """nginx's $request_id is 32 hex digits; it becomes the same UUID."""
    sent = uuid.uuid4().hex
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/echo-trace-id", headers={REQUEST_ID_HEADER: sent})
    assert resp.headers[REQUEST_ID_HEADER] == str(uuid.UUID(sent))


@pytest.mark.parametrize("sent", ["client-supplied-id", "a" * 65, "x" * 200])
@pytest.mark.asyncio
async def test_a_request_id_that_is_not_a_uuid_is_replaced(app: FastAPI, sent: str) -> None:
    """Security review, 2026-12-09: a 65-character id broke the varchar(64)
    audit insert and the visitor's turn was billed nothing."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/echo-trace-id", headers={REQUEST_ID_HEADER: sent})
    request_id = resp.headers[REQUEST_ID_HEADER]
    assert request_id != sent
    uuid.UUID(request_id)
    assert resp.json()["trace_id"] == request_id
