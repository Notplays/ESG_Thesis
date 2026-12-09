"""ADR 437 end to end against the dev Postgres and Redis, with email captured.

request → David's email → review page (GET changes nothing) → approve →
visitor's email → login link → session cookie → /me → spend → budget →
credit request → +0.50 USD.
"""

import re
import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import delete, select

from src.api import access, mailer
from src.api.auth import SESSION_COOKIE
from src.api.db import get_session_factory
from src.api.main import app
from src.models.db import AccessRequest, AuditLog, User, Visitor

_LINK = re.compile(r"/v1/access/(review|login)/([A-Za-z0-9_-]+)")


def _links(sent: AsyncMock, kind: str) -> list[str]:
    return [
        m.group(2)
        for c in sent.await_args_list
        for m in _LINK.finditer(c.args[2])
        if m.group(1) == kind
    ]


@pytest.fixture
def email():
    return f"test-{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture
async def client(email, monkeypatch):
    monkeypatch.setenv("ACCESS_ADMIN_EMAIL", "admin@example.com")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://test")
    # One address per test: the form allows 3 an hour per IP.
    headers = {"x-real-ip": f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.1"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="https://test", headers=headers
    ) as c:
        yield c
    async with get_session_factory()() as session, session.begin():
        user_ids = (
            await session.scalars(select(Visitor.user_id).where(Visitor.email == email))
        ).all()
        await session.execute(delete(AccessRequest).where(AccessRequest.email == email))
        await session.execute(delete(Visitor).where(Visitor.email == email))
        if user_ids:
            await session.execute(delete(AuditLog).where(AuditLog.trace_id.like("test-access-%")))
            await session.execute(delete(User).where(User.user_id.in_(user_ids)))


async def _request(client, email, reason="I want to try Ártemis for a report."):
    return await client.post("/v1/access/requests", json={"email": email, "reason": reason})


@pytest.mark.asyncio
async def test_full_flow_from_request_to_credit(client, email):
    sent = AsyncMock(return_value=True)
    with patch.object(mailer, "send", sent):
        assert (await _request(client, email.upper())).status_code == 202
        assert sent.await_args_list[0].args[0] == "admin@example.com"
        review = _links(sent, "review")[0]

        # GET shows, never decides.
        page = await client.get(f"/v1/access/review/{review}")
        assert page.status_code == 200 and email in page.text
        async with get_session_factory()() as session:
            req = await session.scalar(select(AccessRequest).where(AccessRequest.email == email))
        assert req.status == "pending" and req.kind == "access"

        assert (
            await client.post(f"/v1/access/review/{review}", data={"decision": "approve"})
        ).status_code == 200
        # One use.
        again = await client.post(f"/v1/access/review/{review}", data={"decision": "approve"})
        assert again.status_code == 404
        assert sent.await_args_list[-1].args[0] == email

        login = _links(sent, "login")[-1]
        # GET shows a button and spends nothing (mail filters open links).
        page = await client.get(f"/v1/access/login/{login}")
        assert page.status_code == 200 and SESSION_COOKIE not in page.cookies
        assert (await client.get(f"/v1/access/login/{login}")).status_code == 200
        res = await client.post(f"/v1/access/login/{login}")
        assert res.status_code == 303 and SESSION_COOKIE in res.cookies
        assert (await client.post(f"/v1/access/login/{login}")).status_code == 404  # one use
        assert (await client.get(f"/v1/access/login/{login}")).status_code == 404

        me = (await client.get("/v1/access/me")).json()
        assert me == {"email": email, "credit_usd": 0.5, "spent_usd": 0.0, "remaining_usd": 0.5}

        # A turn that cost 0.60 USD empties the balance.
        async with get_session_factory()() as session, session.begin():
            visitor = await session.scalar(select(Visitor).where(Visitor.email == email))
            session.add(
                AuditLog(
                    trace_id="test-access-1",
                    event_type="report_completed",
                    token_usage={
                        "prompt_tokens": 0,
                        "cached_tokens": 0,
                        "completion_tokens": 300_000,
                    },
                )
            )
        user = User(user_id=visitor.user_id, role="visitor", api_key_hash="x")
        await access.record_spend(user, "test-access-1")
        assert await access.remaining_usd(visitor.user_id) == Decimal("-0.1")
        with pytest.raises(Exception) as exc:
            await access.ensure_budget(user)
        assert exc.value.status_code == 402

        # Asking again from an active email is a credit request.
        assert (await _request(client, email, "I need more questions, please.")).status_code == 202
        review2 = _links(sent, "review")[-1]
        assert (
            await client.post(f"/v1/access/review/{review2}", data={"decision": "approve"})
        ).status_code == 200
        assert await access.remaining_usd(visitor.user_id) == Decimal("0.4")

        # Still one user for the email.
        async with get_session_factory()() as session:
            assert (
                len((await session.scalars(select(Visitor).where(Visitor.email == email))).all())
                == 1
            )


@pytest.mark.asyncio
async def test_second_request_while_pending_does_not_email_again(client, email):
    sent = AsyncMock(return_value=True)
    with patch.object(mailer, "send", sent):
        await _request(client, email)
        await _request(client, email)
    assert sent.await_count == 1


@pytest.mark.asyncio
async def test_reject_emails_the_visitor_and_creates_no_user(client, email):
    sent = AsyncMock(return_value=True)
    with patch.object(mailer, "send", sent):
        await _request(client, email)
        review = _links(sent, "review")[0]
        await client.post(f"/v1/access/review/{review}", data={"decision": "reject"})
    assert sent.await_args_list[-1].args[0] == email
    async with get_session_factory()() as session:
        assert await session.scalar(select(Visitor).where(Visitor.email == email)) is None


@pytest.mark.asyncio
async def test_honeypot_stores_nothing(client, email):
    sent = AsyncMock(return_value=True)
    with patch.object(mailer, "send", sent):
        res = await client.post(
            "/v1/access/requests",
            json={"email": email, "reason": "I am surely a human being.", "website": "spam"},
        )
    assert res.status_code == 202 and sent.await_count == 0
    async with get_session_factory()() as session:
        assert (
            await session.scalar(select(AccessRequest).where(AccessRequest.email == email)) is None
        )


@pytest.mark.asyncio
async def test_form_is_limited_per_ip(client, email):
    with patch.object(mailer, "send", AsyncMock(return_value=True)):
        codes = [(await _request(client, f"{i}-{email}")).status_code for i in range(4)]
    assert codes[:3] == [202, 202, 202] and codes[3] == 429
    async with get_session_factory()() as session, session.begin():
        await session.execute(delete(AccessRequest).where(AccessRequest.email.like(f"%-{email}")))


@pytest.mark.asyncio
async def test_logout_kills_the_session(client, email):
    sent = AsyncMock(return_value=True)
    with patch.object(mailer, "send", sent):
        await _request(client, email)
        await client.post(
            f"/v1/access/review/{_links(sent, 'review')[0]}", data={"decision": "approve"}
        )
        await client.post(f"/v1/access/login/{_links(sent, 'login')[-1]}")
    token = client.cookies.get(SESSION_COOKIE)
    assert (await client.post("/v1/access/logout")).status_code == 200
    client.cookies.set(SESSION_COOKIE, token, domain="test", path="/v1")
    assert (await client.get("/v1/access/me")).status_code == 401
