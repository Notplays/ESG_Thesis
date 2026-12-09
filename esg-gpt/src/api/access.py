"""Ártemis by request (ADR 437): ask, David approves by email, 0.50 USD each time.

    visitor ── POST /v1/access/requests (email, reason) ──► David gets an email
    David ──── GET  /v1/access/review/{token}  shows the request (no change)
               POST /v1/access/review/{token}  approve | reject
    visitor ── GET  /v1/access/login/{token}   shows a button (no change)
               POST /v1/access/login/{token}   one use → session cookie
               GET  /v1/access/me              email and balance
               POST /v1/access/login-link      a new link, for a new device
               POST /v1/access/logout

GET never changes anything: Gmail opens the links in an email to scan them,
and a review link that approved on GET would approve every request by itself.

Every token (review, login, session) is random and stored only as its SHA-256.
"""

import hashlib
import html
import logging
import os
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, update

from src.api import mailer
from src.api.auth import SESSION_COOKIE, get_current_user, refresh_user_cache
from src.api.costs import turn_cost_usd
from src.api.db import get_session_factory
from src.api.rate_limit import client_ip, limiter
from src.models.db import AccessRequest, User, Visitor
from src.tools import token_meter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/access", tags=["access"])

CREDIT_PER_APPROVAL = Decimal("0.50")
LINK_TTL = timedelta(days=7)
SESSION_TTL = timedelta(days=30)
FORM_RATE_LIMIT = "3/hour"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def normalize_email(raw: str) -> str | None:
    """Lower-case and trimmed, or None when it is not an address: one email, one visitor."""
    email = raw.strip().lower()
    if len(email) > 254 or not _EMAIL.match(email):
        return None
    return email


def _base_url() -> str:
    explicit = os.environ.get("PUBLIC_BASE_URL")
    if explicit:
        return explicit.rstrip("/")
    return f"https://{os.environ.get('DOMAIN', 'localhost')}"


def _from_another_site(request: Request) -> bool:
    """A browser POST whose Origin is not this site.

    The review and login forms are served from this origin and post back to
    it; a cross-site POST to /login/{token} could sign someone in to the
    attacker's account (login CSRF), and one to /review/{token} has no
    business existing. A request with no Origin (curl, old clients) passes:
    the tokens are still what authorises it (security review, 2026-12-09)."""
    origin = request.headers.get("origin")
    return origin is not None and origin.rstrip("/") != _base_url()


_FOREIGN_ORIGIN = "<p>This form can only be sent from the Ártemis site.</p>"


def _admin_email() -> str | None:
    return os.environ.get("ACCESS_ADMIN_EMAIL") or os.environ.get("ALERT_EMAIL")


def _page(title: str, body: str, code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><style>body{{font-family:system-ui,sans-serif;"
        "max-width:36rem;margin:3rem auto;padding:0 1rem;line-height:1.5}"
        "button{font-size:1rem;padding:.5rem 1.2rem;margin-right:.5rem}"
        "blockquote{border-left:3px solid #ccc;margin:1rem 0;padding-left:1rem}</style>"
        f"</head><body><h1>{html.escape(title)}</h1>{body}</body></html>",
        status_code=code,
    )


# --- balance -------------------------------------------------------------------


async def remaining_usd(user_id: str) -> Decimal:
    """Credit minus spend. Zero or less: the visitor needs to ask for more."""
    async with get_session_factory()() as session:
        visitor = await session.get(Visitor, user_id)
    if visitor is None or visitor.status != "active":
        return Decimal(0)
    return Decimal(visitor.credit_usd) - Decimal(visitor.spent_usd)


async def ensure_budget(user: User) -> None:
    """Checked before the graph runs. A visitor with no balance gets a 402 the
    widget turns into "Request more credit"; the last question may overshoot
    by at most its own cost, which has its own cap (`cost_budget_exceeded`)."""
    if user.role != "visitor":
        return
    if await remaining_usd(user.user_id) <= 0:
        raise HTTPException(
            status.HTTP_402_PAYMENT_REQUIRED,
            {"code": "budget_exhausted", "message": "Your Ártemis credit is used up."},
        )


async def record_spend(user: User, trace_id: str) -> None:
    """Adds the turn's cost to the visitor's spend. Never raises: the answer is
    already written, and losing a cent of accounting is not worth losing it.

    The cost is this request's own token count (`token_meter`, the same totals
    the audit row stores), not a read-back of the audit row by trace_id: that
    row can be missing (a turn that ends in a clarification writes none; a
    failed insert is swallowed) or belong to another turn under a reused id,
    and both billed the visitor nothing (security review, 2026-12-09)."""
    if user.role != "visitor":
        return
    try:
        cost = Decimal(str(round(turn_cost_usd(token_meter.summary()), 6)))
        async with get_session_factory()() as session, session.begin():
            await session.execute(
                update(Visitor)
                .where(Visitor.user_id == user.user_id)
                .values(spent_usd=Visitor.spent_usd + cost, last_used_at=_now())
            )
    except Exception:
        logger.exception("visitor_spend_not_recorded", extra={"trace_id": trace_id})


# --- request -------------------------------------------------------------------


class AccessRequestIn(BaseModel):
    email: str = Field(max_length=254)
    reason: str = Field(min_length=10, max_length=500)
    # Honeypot: hidden in the form, so only a bot fills it.
    website: str = Field(default="", max_length=200)


_RECEIVED = {"status": "received"}


@router.post("/requests", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(FORM_RATE_LIMIT, key_func=client_ip)
async def create_request(request: Request, body: AccessRequestIn) -> dict[str, str]:
    """Stores the request and emails David. The answer is the same whatever
    happened, so the form tells nobody whether an email is already a visitor."""
    if body.website:
        logger.info("access_request_honeypot")
        return _RECEIVED
    email = normalize_email(body.email)
    if email is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Invalid email")

    token = secrets.token_urlsafe(32)
    async with get_session_factory()() as session, session.begin():
        pending = await session.scalar(
            select(AccessRequest).where(
                AccessRequest.email == email,
                AccessRequest.status == "pending",
                AccessRequest.review_expires_at > _now(),
            )
        )
        if pending is not None:
            return _RECEIVED  # David already has it in his inbox
        visitor = await session.scalar(select(Visitor).where(Visitor.email == email))
        kind = "credit" if visitor is not None and visitor.status == "active" else "access"
        session.add(
            AccessRequest(
                email=email,
                reason=body.reason.strip(),
                kind=kind,
                review_token_hash=_hash(token),
                review_expires_at=_now() + LINK_TTL,
                ip_hash=_hash(client_ip(request)),
            )
        )

    admin = _admin_email()
    if admin:
        what = "more credit" if kind == "credit" else "access"
        await mailer.send(
            admin,
            f"Ártemis: {email} asks for {what}",
            f"{email} asks for {what} to Ártemis.\n\nReason:\n{body.reason.strip()}\n\n"
            f"Review (approve or reject): {_base_url()}/v1/access/review/{token}\n"
            "The link works once and expires in 7 days.\n",
        )
    logger.info("access_request_received", extra={"kind": kind})
    return _RECEIVED


# --- review (David) ------------------------------------------------------------


async def _request_by_token(session, token: str) -> AccessRequest | None:
    return await session.scalar(
        select(AccessRequest).where(AccessRequest.review_token_hash == _hash(token))
    )


@router.get("/review/{token}", response_class=HTMLResponse)
async def review_page(token: str) -> HTMLResponse:
    async with get_session_factory()() as session:
        req = await _request_by_token(session, token)
    if req is None or req.review_expires_at <= _now():
        return _page("Link not valid", "<p>This review link was used or has expired.</p>", 404)
    what = "more credit (+0.50 USD)" if req.kind == "credit" else "access (0.50 USD)"
    return _page(
        "Access request",
        f"<p><b>{html.escape(req.email)}</b> asks for {what}.</p>"
        f"<blockquote>{html.escape(req.reason)}</blockquote>"
        f"<p>Received {req.created_at:%Y-%m-%d %H:%M} UTC.</p>"
        "<form method='post'><button name='decision' value='approve'>Approve</button>"
        "<button name='decision' value='reject'>Reject</button></form>",
    )


@router.post("/review/{token}", response_class=HTMLResponse)
async def review_decide(request: Request, token: str, decision: str = Form(...)) -> HTMLResponse:
    if _from_another_site(request):
        return _page("Not allowed", _FOREIGN_ORIGIN, 403)
    if decision not in ("approve", "reject"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "decision")
    login_token: str | None = None
    async with get_session_factory()() as session, session.begin():
        req = await _request_by_token(session, token)
        if req is None or req.review_expires_at <= _now() or req.status != "pending":
            return _page("Link not valid", "<p>This review link was used or has expired.</p>", 404)
        req.status = "approved" if decision == "approve" else "rejected"
        req.decided_at = _now()
        req.review_token_hash = None  # one use
        email, kind = req.email, req.kind
        if decision == "approve":
            login_token = secrets.token_urlsafe(32)
            await _grant(session, email, login_token)

    if decision == "approve":
        await refresh_user_cache()
        link = f"{_base_url()}/v1/access/login/{login_token}"
        if kind == "credit":
            subject, intro = "Your Ártemis credit was renewed", "You have 0.50 USD more of Ártemis."
        else:
            subject, intro = (
                "Your access to Ártemis",
                "Your request was approved: you have 0.50 USD of Ártemis, about 80 questions.",
            )
        await mailer.send(
            email,
            subject,
            f"Hello,\n\n{intro}\n\nOpen Ártemis: {link}\n\n"
            "The link works once and expires in 7 days."
            " On another device, ask for a new link on the site.\n\n"
            "Ártemis answers questions about the World Bank's ESG data,"
            " checking every number against the source.\n",
        )
        logger.info("access_request_approved", extra={"kind": kind})
        return _page("Approved", f"<p>{html.escape(email)} has been emailed a login link.</p>")

    await mailer.send(
        email,
        "Your Ártemis request",
        "Hello,\n\nThank you for your interest in Ártemis."
        " Your request was not approved this time.\n",
    )
    logger.info("access_request_rejected", extra={"kind": kind})
    return _page("Rejected", f"<p>{html.escape(email)} has been told, briefly.</p>")


async def _grant(session, email: str, login_token: str) -> None:
    """New visitor with 0.50 USD, or +0.50 USD to the one this email already is."""
    visitor = await session.scalar(select(Visitor).where(Visitor.email == email))
    if visitor is None:
        user_id = f"v-{uuid.uuid4().hex[:16]}"
        # Nobody holds this key: the session comes from the login link.
        session.add(
            User(user_id=user_id, role="visitor", api_key_hash=_hash(secrets.token_hex(32)))
        )
        await session.flush()
        visitor = Visitor(user_id=user_id, email=email, credit_usd=0, spent_usd=0, status="active")
        session.add(visitor)
    visitor.status = "active"
    visitor.credit_usd = Decimal(visitor.credit_usd or 0) + CREDIT_PER_APPROVAL
    visitor.login_token_hash = _hash(login_token)
    visitor.login_expires_at = _now() + LINK_TTL


# --- session (visitor) ---------------------------------------------------------


async def _rotate_session(session, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    await session.execute(
        update(User).where(User.user_id == user_id).values(api_key_hash=_hash(token))
    )
    return token


_LINK_NOT_VALID = "<p>This login link was used or has expired. Ask for a new one on the site.</p>"


async def _visitor_by_login_token(session, token: str) -> Visitor | None:
    visitor = await session.scalar(select(Visitor).where(Visitor.login_token_hash == _hash(token)))
    if visitor is None or visitor.status != "active" or visitor.login_expires_at <= _now():
        return None
    return visitor


@router.get("/login/{token}", response_class=HTMLResponse)
async def login_page(token: str) -> HTMLResponse:
    """Shows a button, uses nothing. Corporate mail filters (Outlook Safe Links)
    open every link in an email before the person does; a link spent on GET
    would reach the visitor already used."""
    async with get_session_factory()() as session:
        visitor = await _visitor_by_login_token(session, token)
    if visitor is None:
        return _page("Link not valid", _LINK_NOT_VALID, 404)
    return _page(
        "Welcome to Ártemis",
        f"<p>Signing in as <b>{html.escape(visitor.email)}</b>.</p>"
        "<form method='post'><button>Continue to Ártemis</button></form>",
    )


@router.post("/login/{token}")
async def login(request: Request, token: str):
    if _from_another_site(request):
        return _page("Not allowed", _FOREIGN_ORIGIN, 403)
    async with get_session_factory()() as session, session.begin():
        visitor = await _visitor_by_login_token(session, token)
        if visitor is None:
            return _page("Link not valid", _LINK_NOT_VALID, 404)
        visitor.login_token_hash = None  # one use
        visitor.login_expires_at = None
        visitor.session_expires_at = _now() + SESSION_TTL
        session_token = await _rotate_session(session, visitor.user_id)
    await refresh_user_cache()
    response = RedirectResponse(
        f"{_base_url()}/?artemis=open", status_code=status.HTTP_303_SEE_OTHER
    )
    response.set_cookie(
        SESSION_COOKIE,
        session_token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        secure=True,
        samesite="strict",
        path="/v1",
    )
    logger.info("visitor_logged_in")
    return response


class LoginLinkIn(BaseModel):
    email: str = Field(max_length=254)


@router.post("/login-link", status_code=status.HTTP_202_ACCEPTED)
@limiter.limit(FORM_RATE_LIMIT, key_func=client_ip)
async def login_link(request: Request, body: LoginLinkIn) -> dict[str, str]:
    """A new one-use link for an approved email. Same answer either way."""
    email = normalize_email(body.email)
    if email is None:
        return _RECEIVED
    token = secrets.token_urlsafe(32)
    async with get_session_factory()() as session, session.begin():
        visitor = await session.scalar(select(Visitor).where(Visitor.email == email))
        if visitor is None or visitor.status != "active":
            return _RECEIVED
        visitor.login_token_hash = _hash(token)
        visitor.login_expires_at = _now() + LINK_TTL
    await mailer.send(
        email,
        "Your Ártemis login link",
        f"Open Ártemis: {_base_url()}/v1/access/login/{token}\n\n"
        "The link works once and expires in 7 days.\n",
    )
    return _RECEIVED


@router.get("/me")
async def me(user: User = Depends(get_current_user)) -> dict:
    if user.role != "visitor":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not a visitor")
    async with get_session_factory()() as session:
        visitor = await session.get(Visitor, user.user_id)
    if visitor is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not a visitor")
    credit, spent = Decimal(visitor.credit_usd), Decimal(visitor.spent_usd)
    return {
        "email": visitor.email,
        "credit_usd": float(credit),
        "spent_usd": float(round(spent, 4)),
        "remaining_usd": float(round(max(credit - spent, Decimal(0)), 4)),
    }


@router.post("/logout")
async def logout(user: User = Depends(get_current_user)) -> JSONResponse:
    if user.role == "visitor":
        async with get_session_factory()() as session, session.begin():
            await _rotate_session(session, user.user_id)  # the old token stops working
        await refresh_user_cache()
    response = JSONResponse({"status": "logged_out"})
    response.delete_cookie(SESSION_COOKIE, path="/v1")
    return response
