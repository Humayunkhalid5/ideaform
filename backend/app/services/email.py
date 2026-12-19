"""Outgoing email over generic SMTP. Without SMTP_HOST the message is logged instead, so a
missing mail server never breaks a request."""

from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage

from app.config import get_settings

logger = logging.getLogger("ideaform.email")


def send_email(to: str, subject: str, body: str) -> bool:
    """Send a plain-text email. Returns True when handed to SMTP, False when only logged."""
    settings = get_settings()
    if not settings.smtp_host:
        logger.info("email (SMTP not configured, logged only) to=%s subject=%s\n%s", to, subject, body)
        return False
    message = EmailMessage()
    message["From"] = settings.smtp_from
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_starttls:
                smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password or "")
            smtp.send_message(message)
        return True
    except Exception as exc:  # noqa: BLE001 - email is best effort; log and carry on
        logger.warning("email to %s failed (%s); content follows\n%s", to, exc, body)
        return False
