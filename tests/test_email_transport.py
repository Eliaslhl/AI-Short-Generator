"""Email transport selection and the Resend HTTPS path.

Production runs on Railway's Hobby plan, which blocks outbound SMTP, so
confirmation/reset emails must go over HTTPS (Resend) when RESEND_API_KEY is set.
"""

import json
import logging

import httpx
import pytest

from backend.services import email_service


@pytest.fixture(autouse=True)
def _clean_mail_env(monkeypatch):
    for key in ("RESEND_API_KEY", "MAIL_USERNAME", "MAIL_FROM", "MAIL_FROM_NAME", "MAIL_SUPPRESS_SEND"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(email_service, "_file_env", {})


def _capture_resend(monkeypatch, status_code=200, body=None):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(status_code, json=body or {"id": "email_123"})

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(email_service.httpx, "AsyncClient", fake_client)
    return sent


def test_transport_prefers_resend_over_smtp(monkeypatch):
    monkeypatch.setenv("MAIL_USERNAME", "someone@gmail.com")
    assert email_service.email_transport() == "smtp"
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    assert email_service.email_transport() == "resend"


def test_transport_is_none_when_nothing_is_configured():
    assert email_service.email_transport() == "none"


@pytest.mark.asyncio
async def test_confirmation_email_is_sent_through_resend(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("MAIL_FROM", "noreply@ai-shorts-generators.com")
    sent = _capture_resend(monkeypatch)

    def _smtp_must_not_be_used():
        raise AssertionError("SMTP must not be used when RESEND_API_KEY is set")

    monkeypatch.setattr(email_service, "_get_mailer", _smtp_must_not_be_used)

    await email_service.send_confirmation_email("user@example.test", "tok123")

    assert len(sent) == 1
    request = sent[0]
    assert str(request.url) == email_service.RESEND_API_URL
    assert request.headers["Authorization"] == "Bearer re_test"
    payload = json.loads(request.content)
    assert payload["to"] == ["user@example.test"]
    assert payload["from"] == "AI Shorts Generator <noreply@ai-shorts-generators.com>"
    assert payload["subject"] == "Confirm your AI Shorts email"
    assert "/confirm-email?token=tok123" in payload["html"]


@pytest.mark.asyncio
async def test_resend_error_is_raised_and_logged_with_its_reason(monkeypatch, caplog):
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    _capture_resend(monkeypatch, status_code=403, body={"message": "The domain is not verified"})

    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError):
        await email_service.send_confirmation_email("user@example.test", "tok123")

    assert "Resend API error 403" in caplog.text
    assert "domain is not verified" in caplog.text
    assert "re_test" not in caplog.text


@pytest.mark.asyncio
async def test_welcome_email_failure_never_raises(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    _capture_resend(monkeypatch, status_code=500)

    await email_service.send_welcome_email("user@example.test", "Ada Lovelace")


@pytest.mark.asyncio
async def test_suppressed_mail_sends_nothing(monkeypatch):
    monkeypatch.setenv("RESEND_API_KEY", "re_test")
    monkeypatch.setenv("MAIL_SUPPRESS_SEND", "true")
    sent = _capture_resend(monkeypatch)

    await email_service.send_reset_email("user@example.test", "tok")

    assert sent == []
