"""
email_service.py – Transactional email sending.

Two transports:
  * Resend HTTPS API, used whenever RESEND_API_KEY is set. Production uses it:
    Railway blocks outbound SMTP on the Free/Trial/Hobby plans
    (https://docs.railway.com/reference/outbound-networking), so SMTP sends
    there hang until they time out and every email silently fails.
        RESEND_API_KEY  = re_...
        MAIL_FROM       = noreply@your-verified-domain.com
        MAIL_FROM_NAME  = AI Shorts Generator
  * SMTP via fastapi-mail otherwise (local development).

SMTP configuration (in .env):
    MAIL_USERNAME   = you@gmail.com
    MAIL_PASSWORD   = your_16_char_app_password   (no spaces)
    MAIL_FROM       = you@gmail.com
    MAIL_SERVER     = smtp.gmail.com
    MAIL_PORT       = 587
    MAIL_STARTTLS   = true
    MAIL_SSL_TLS    = false
    MAIL_SUPPRESS_SEND = false   # set true to only log, not send
"""

import logging
import os
from functools import lru_cache
from pathlib import Path

import httpx
from dotenv import dotenv_values
from fastapi_mail import FastMail, MessageSchema, MessageType, ConnectionConfig

logger = logging.getLogger(__name__)

# Load .env file for local dev; on Railway env vars are already in os.environ
_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
_file_env = dotenv_values(_ENV_PATH) if _ENV_PATH.exists() else {}


def _v(key: str, default: str = "") -> str:
    """Read from os.environ first (Railway), then .env file (local), then default."""
    return os.environ.get(key) or _file_env.get(key) or default


FRONTEND_URL = _v("FRONTEND_URL", "http://localhost:5173")


@lru_cache(maxsize=1)
def _get_mailer() -> tuple[FastMail, bool]:
    """Build the FastMail instance once and cache it."""
    suppress = _v("MAIL_SUPPRESS_SEND", "false").lower() == "true"

    conf = ConnectionConfig(
        MAIL_USERNAME=_v("MAIL_USERNAME"),
        MAIL_PASSWORD=_v("MAIL_PASSWORD"),
        MAIL_FROM=_v("MAIL_FROM", _v("MAIL_USERNAME", "noreply@aishorts.app")),
        MAIL_FROM_NAME=_v("MAIL_FROM_NAME", "AI Shorts Generator"),
        MAIL_PORT=int(_v("MAIL_PORT", "587")),
        MAIL_SERVER=_v("MAIL_SERVER", "smtp.gmail.com"),
        MAIL_STARTTLS=_v("MAIL_STARTTLS", "true").lower() == "true",
        MAIL_SSL_TLS=_v("MAIL_SSL_TLS", "false").lower() == "true",
        USE_CREDENTIALS=bool(_v("MAIL_USERNAME")),
        VALIDATE_CERTS=True,
        SUPPRESS_SEND=suppress,
    )
    return FastMail(conf), suppress


RESEND_API_URL = "https://api.resend.com/emails"


def _describe(exc: Exception) -> str:
    """Exception class + message for logs. Before this, failures were logged with
    no detail at all, which hid that Railway blocks SMTP."""
    return f"{type(exc).__name__}: {exc}"[:400] or type(exc).__name__


def _suppressed() -> bool:
    return _v("MAIL_SUPPRESS_SEND", "false").lower() == "true"


def email_transport() -> str:
    """Which transport sends mail: "resend", "smtp", or "none" (unconfigured)."""
    if _v("RESEND_API_KEY"):
        return "resend"
    if _v("MAIL_USERNAME"):
        return "smtp"
    return "none"


def _from_header() -> str:
    address = _v("MAIL_FROM", _v("MAIL_USERNAME", "noreply@aishorts.app"))
    name = _v("MAIL_FROM_NAME", "AI Shorts Generator")
    return f"{name} <{address}>"


async def _deliver(subject: str, to_email: str, html: str) -> None:
    """Send one HTML email through the configured transport. Raises on failure."""
    if email_transport() == "resend":
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                RESEND_API_URL,
                headers={"Authorization": f"Bearer {_v('RESEND_API_KEY')}"},
                json={
                    "from": _from_header(),
                    "to": [to_email],
                    "subject": subject,
                    "html": html,
                },
            )
        if response.status_code >= 400:
            # Resend's error body names the problem (e.g. unverified domain)
            # without echoing the recipient or the API key.
            raise RuntimeError(f"Resend API error {response.status_code}: {response.text[:300]}")
        return

    mailer, _ = _get_mailer()
    message = MessageSchema(
        subject=subject,
        recipients=[to_email],
        body=html,
        subtype=MessageType.html,
    )
    await mailer.send_message(message)


async def send_reset_email(to_email: str, reset_token: str) -> None:
    """Send a password-reset link to the user."""
    suppress = _suppressed()
    reset_url = f"{FRONTEND_URL}/reset-password?token={reset_token}"

    if suppress:
        logger.info("Password reset email suppressed")
        return

    html = f"""
    <div style="font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:32px 24px;background:#0f0f0f;color:#fff;border-radius:12px">
      <h1 style="font-size:24px;font-weight:700;margin-bottom:8px">Reset your password</h1>
      <p style="color:#9ca3af;margin-bottom:24px">
        Click the button below to set a new password.<br>
        This link expires in <strong style="color:#fff">1 hour</strong>.
      </p>
      <a href="{reset_url}"
         style="display:inline-block;padding:12px 28px;background:linear-gradient(135deg,#7c3aed,#db2777);color:#fff;font-weight:600;border-radius:8px;text-decoration:none">
        Reset password
      </a>
      <p style="margin-top:24px;font-size:12px;color:#6b7280">
        If you didn't request this, ignore this email — your password won't change.<br>
        Link: <a href="{reset_url}" style="color:#a78bfa">{reset_url}</a>
      </p>
    </div>
    """

    try:
        await _deliver("Reset your AI Shorts password", to_email, html)
        logger.info("Password reset email sent")
    except Exception as exc:
        logger.error("Failed to send reset email: %s", _describe(exc))
        raise


async def send_welcome_email(to_email: str, full_name: str = "") -> None:
    """Send a welcome email after registration."""
    suppress = _suppressed()
    dashboard_url = f"{FRONTEND_URL}/generate"
    name = full_name.split()[0] if full_name else "there"

    if suppress:
        logger.info("Welcome email suppressed")
        return

    html = f"""
    <div style="font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:32px 24px;background:#0f0f0f;color:#fff;border-radius:12px">
      <div style="text-align:center;margin-bottom:24px">
        <span style="font-size:32px">🎬</span>
        <h1 style="font-size:24px;font-weight:700;margin:8px 0">Welcome to AI Shorts Generator!</h1>
      </div>
      <p style="color:#9ca3af;margin-bottom:16px">
        Hey {name} 👋<br><br>
        Your account is ready. You can now turn any YouTube video into viral short clips with AI.
      </p>
      <div style="background:#1a1a2e;border:1px solid #7c3aed33;border-radius:8px;padding:16px;margin-bottom:24px">
        <p style="margin:0;font-size:14px;color:#a78bfa;font-weight:600">🎁 Your free plan includes:</p>
        <ul style="color:#d1d5db;font-size:14px;margin:8px 0 0 0;padding-left:20px">
          <li>2 videos per month for YouTube</li>
          <li>2 videos per month for Twitch</li>
          <li>1080p export</li>
          <li>Auto captions</li>
        </ul>
      </div>
      <a href="{dashboard_url}"
         style="display:block;text-align:center;padding:14px 28px;background:linear-gradient(135deg,#7c3aed,#db2777);color:#fff;font-weight:600;border-radius:8px;text-decoration:none;font-size:16px">
        Start generating →
      </a>
      <p style="margin-top:24px;font-size:12px;color:#6b7280;text-align:center">
        AI Shorts Generator · <a href="{FRONTEND_URL}" style="color:#a78bfa">aishortsgenerator.com</a>
      </p>
    </div>
    """

    try:
        await _deliver("Welcome to AI Shorts Generator 🎬", to_email, html)
        logger.info("Welcome email sent")
    except Exception as exc:
        # Don't block registration if welcome email fails
        logger.error("Failed to send welcome email: %s", _describe(exc))


async def send_confirmation_email(to_email: str, confirmation_token: str) -> None:
    """Send an email confirmation link to verify the user's email."""
    suppress = _suppressed()
    confirmation_url = f"{FRONTEND_URL}/confirm-email?token={confirmation_token}"

    if suppress:
        logger.info("Email confirmation email suppressed")
        return

    html = f"""
    <div style="font-family:system-ui,sans-serif;max-width:520px;margin:0 auto;padding:32px 24px;background:#0f0f0f;color:#fff;border-radius:12px">
      <div style="text-align:center;margin-bottom:24px">
        <span style="font-size:32px">✉️</span>
        <h1 style="font-size:24px;font-weight:700;margin:8px 0">Confirm your email</h1>
      </div>
      <p style="color:#9ca3af;margin-bottom:24px">
        Thanks for signing up! Click the button below to confirm your email and activate your account.
      </p>
      <div style="text-align:center;margin-bottom:24px">
        <a href="{confirmation_url}"
           style="display:inline-block;padding:12px 28px;background:linear-gradient(135deg,#7c3aed,#db2777);color:#fff;font-weight:600;border-radius:8px;text-decoration:none">
          Confirm email
        </a>
      </div>
      <p style="margin-top:24px;font-size:12px;color:#6b7280;text-align:center">
        This link expires in <strong style="color:#fff">24 hours</strong>.<br>
        Link: <a href="{confirmation_url}" style="color:#a78bfa;word-break:break-all">{confirmation_url}</a>
      </p>
    </div>
    """

    try:
        await _deliver("Confirm your AI Shorts email", to_email, html)
        logger.info("Confirmation email sent")
    except Exception as exc:
        logger.error("Failed to send confirmation email: %s", _describe(exc))
        raise
