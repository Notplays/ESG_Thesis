"""Plain-text email through the SMTP account Grafana already uses (ADR 437).

The API reads the same `GF_SMTP_*` variables from the `.env`, so the Gmail app
password exists in one place. Sending runs in a thread: smtplib blocks, and the
event loop serves every other request meanwhile.

`send` never raises. A request whose email failed is still stored and still
reviewable; the failure is in the log, where an operator looks.
"""

import asyncio
import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def _settings() -> tuple[str, int, str, str, str] | None:
    if os.environ.get("GF_SMTP_ENABLED", "").lower() != "true":
        return None
    host_port = os.environ.get("GF_SMTP_HOST", "")
    user = os.environ.get("GF_SMTP_USER", "")
    password = os.environ.get("GF_SMTP_PASSWORD", "")
    sender = os.environ.get("GF_SMTP_FROM_ADDRESS", "") or user
    if not (host_port and user and password):
        return None
    host, _, port = host_port.partition(":")
    return host, int(port or 587), user, password, sender


def _send_sync(to: str, subject: str, body: str) -> None:
    settings = _settings()
    if settings is None:
        raise RuntimeError("smtp_not_configured")
    host, port, user, password, sender = settings
    msg = EmailMessage()
    msg["From"] = f"Ártemis (ESG-GPT) <{sender}>"
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(host, port, timeout=20) as smtp:
        smtp.starttls()
        smtp.login(user, password)
        smtp.send_message(msg)


async def send(to: str, subject: str, body: str) -> bool:
    """Sends one email. Returns whether it went out — never raises."""
    try:
        await asyncio.to_thread(_send_sync, to, subject, body)
    except Exception as exc:  # noqa: BLE001 - logged, never fails the request
        logger.error("email_not_sent", extra={"subject": subject, "error": type(exc).__name__})
        return False
    logger.info("email_sent", extra={"subject": subject})
    return True
