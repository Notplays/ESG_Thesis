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
async def test_forwards_client_supplied_request_id(app: FastAPI) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/echo-trace-id", headers={REQUEST_ID_HEADER: "client-supplied-id"})
    assert resp.headers[REQUEST_ID_HEADER] == "client-supplied-id"
    assert resp.json()["trace_id"] == "client-supplied-id"
