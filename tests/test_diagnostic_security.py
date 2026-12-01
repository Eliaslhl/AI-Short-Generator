"""Regression tests for public diagnostics and sensitive error handling."""

import asyncio
from copy import deepcopy
from io import StringIO
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from backend.auth import router as auth_router
from backend.security_logging import (
    SensitiveDataFilter,
    configure_logging,
    redact_sensitive_data,
    sanitize_value,
)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SENSITIVE_DATABASE_URL = "postgresql://secret-user:secret-password@private-host/database"
SENSITIVE_TOKEN = "Bearer secret-jwt-test"


# Paths whose exposure depends on the environment. They are probed over HTTP
# rather than read from `app.routes`: recent FastAPI versions no longer flatten
# included routers into `app.routes`, and what matters is the behaviour anyway.
# A route that exists but needs a session answers 401/403/405 — only a 404
# means "not registered".
PROBED_PATHS = [
    "/_debug/db",
    "/api/debug/refresh-cookies",
    "/api/debug/youtube-cookies",
    "/api/debug/job/some-job-id",
    "/health",
    "/docs",
    "/redoc",
    "/openapi.json",
]


def _exposed_paths_for(environment: str) -> set[str]:
    env = {
        **os.environ,
        "APP_ENVIRONMENT": environment,
        "SESSION_HASH_KEY": "test-production-session-key-long-enough-012345",
        "DATABASE_URL": "sqlite+aiosqlite:///./data/app.db.test",
        "MIGRATE_ON_START": "false",
    }
    if environment == "production":
        # Exercise the secure production default: no implicit localhost origin.
        env.pop("FRONTEND_URL", None)
        # database.py refuses to boot on SQLite when APP_ENVIRONMENT=production
        # (see backend/database.py) — use a Postgres-shaped URL so this test's
        # own env doesn't trip that guard. MIGRATE_ON_START=false above means
        # no real connection is ever attempted.
        env["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
    command = [
        sys.executable,
        "-c",
        (
            "from fastapi.testclient import TestClient; "
            "from backend.main import app; "
            "client = TestClient(app); client.__enter__(); "
            f"paths = {PROBED_PATHS!r}; "
            "print('\\n'.join(p for p in paths if client.get(p).status_code != 404)); "
            "client.__exit__(None, None, None)"
        ),
    ]
    result = subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    return set(result.stdout.splitlines())


def test_production_routes_exclude_sensitive_diagnostics():
    exposed = _exposed_paths_for("production")

    assert "/_debug/db" not in exposed
    assert "/api/debug/refresh-cookies" not in exposed
    assert "/api/debug/youtube-cookies" not in exposed
    assert "/api/debug/job/some-job-id" not in exposed
    assert "/health" in exposed
    assert "/docs" not in exposed
    assert "/redoc" not in exposed
    assert "/openapi.json" not in exposed


def test_development_only_registers_owned_job_diagnostic():
    exposed = _exposed_paths_for("development")

    assert "/api/debug/job/some-job-id" in exposed
    assert "/_debug/db" not in exposed
    assert "/api/debug/refresh-cookies" not in exposed
    assert "/api/debug/youtube-cookies" not in exposed
    assert "/docs" in exposed
    assert "/redoc" in exposed
    assert "/openapi.json" in exposed


def test_test_environment_also_excludes_public_api_docs():
    # "test" is not "development": docs must stay off in every environment
    # that isn't explicitly local development.
    exposed = _exposed_paths_for("test")

    assert "/docs" not in exposed
    assert "/redoc" not in exposed
    assert "/openapi.json" not in exposed


def test_invalid_environment_is_rejected_before_routes_are_registered():
    env = {**os.environ, "APP_ENVIRONMENT": "debug"}
    result = subprocess.run(
        [sys.executable, "-c", "import backend.main"],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "app_environment" in result.stderr


def test_production_requires_a_configured_session_hash_key():
    env = {**os.environ, "APP_ENVIRONMENT": "production"}
    env.pop("SESSION_HASH_KEY", None)
    env["FRONTEND_URL"] = "https://app.example.test"
    # Postgres-shaped so backend/database.py's production-SQLite guard
    # doesn't preempt the SESSION_HASH_KEY check this test targets.
    env["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/test"
    result = subprocess.run(
        [sys.executable, "-c", "import backend.main"],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode != 0
    assert "SESSION_HASH_KEY" in result.stderr


def test_production_rejects_weak_session_hash_keys():
    for secret in ("dev-secret-key", "change-me", "short-secret"):
        env = {
            **os.environ,
            "APP_ENVIRONMENT": "production",
            "FRONTEND_URL": "https://app.example.test",
            "SESSION_HASH_KEY": secret,
            # See test_production_requires_a_configured_session_hash_key.
            "DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test",
        }
        result = subprocess.run(
            [sys.executable, "-c", "import backend.main"],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0
        assert "SESSION_HASH_KEY" in result.stderr


def test_production_refuses_to_boot_on_sqlite():
    # SQLite has no real concurrent-write story, and this app runs multiple
    # RQ workers in production — a missing/misconfigured DATABASE_URL must
    # never silently fall back to SQLite outside development/test.
    env = {**os.environ, "APP_ENVIRONMENT": "production"}
    env.pop("DATABASE_URL", None)
    result = subprocess.run(
        [sys.executable, "-c", "import backend.database"],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "DATABASE_URL" in result.stderr


def test_production_boots_with_a_postgres_database_url():
    env = {
        **os.environ,
        "APP_ENVIRONMENT": "production",
        "DATABASE_URL": "postgresql+asyncpg://test:test@localhost/test",
    }
    result = subprocess.run(
        [sys.executable, "-c", "import backend.database"],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_development_accepts_documented_local_session_hash_key():
    env = {
        **os.environ,
        "APP_ENVIRONMENT": "development",
        "SESSION_HASH_KEY": "dev-session-key",
    }
    result = subprocess.run(
        [sys.executable, "-c", "import backend.main"],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0


def test_api_and_worker_share_explicit_environment_configuration():
    session_key = "test-shared-session-key-with-sufficient-length"
    env = {
        **os.environ,
        "APP_ENVIRONMENT": "test",
        "SESSION_HASH_KEY": session_key,
    }
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from backend.config import settings; "
                "from backend.services.session_service import hash_session_token; "
                "import backend.queue.worker; "
                "print(settings.app_environment); "
                "print(bool(hash_session_token('session-token')))"
            ),
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.splitlines() == ["test", "True"]


def test_docker_compose_shares_local_environment_file_with_workers():
    compose = (PROJECT_ROOT / "docker-compose.yml").read_text()

    assert compose.count("- .env.docker") == 3
    assert compose.count("- APP_ENVIRONMENT=development") == 3


def test_login_error_does_not_return_connection_string_or_secret():
    class BrokenSession:
        async def execute(self, *_args, **_kwargs):
            raise RuntimeError(
                f"{SENSITIVE_DATABASE_URL} {SENSITIVE_TOKEN} super-secret-test-value"
            )

    # login() is decorated with @limiter.limit(...), which needs a real
    # Request to compute the rate-limit key — this test calls the route
    # function directly (bypassing TestClient) to reach the exception path.
    fake_request = Request({
        "type": "http", "method": "POST", "path": "/auth/login",
        "headers": [], "query_string": b"", "client": ("127.0.0.1", 12345),
    })

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            auth_router.login(
                fake_request,
                auth_router.LoginRequest(email="user@example.com", password="password123"),
                BrokenSession(),
            )
        )

    assert error.value.status_code == 500
    assert SENSITIVE_DATABASE_URL not in str(error.value.detail)
    assert "super-secret-test-value" not in str(error.value.detail)


def test_health_is_public_and_reports_dependency_status_without_leaking_config(monkeypatch):
    # /health verifies DB and Redis are actually reachable (audit P2 —
    # a superficial healthcheck that always says "ok" can't detect an
    # unreachable DB/queue). It's allowed to name which dependency it
    # checked ("database", "redis") — that's status, not configuration —
    # but must never leak a connection string, host, or credential.
    # Redis itself is stubbed out: no external service in tests.
    import redis as redis_module

    monkeypatch.setenv("REDIS_URL", "redis://redis.test:6379/0")

    monkeypatch.setattr(
        redis_module, "from_url", lambda *a, **kw: type("_Ping", (), {"ping": lambda self: True})()
    )

    from backend.main import app

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["checks"] == {"database": "ok", "redis": "ok"}
    assert "sqlite" not in response.text.lower()
    assert "://" not in response.text


def test_health_reports_degraded_when_redis_is_unreachable(monkeypatch):
    # Stub Redis as unreachable rather than relying on none being present in
    # the environment (a locally-running Redis would make this test flaky).
    # The previous (pre-audit-fix) /health always returned 200 "ok"
    # regardless — this is the regression this endpoint now has to catch.
    import redis as redis_module

    monkeypatch.setenv("REDIS_URL", "redis://redis.test:6379/0")

    def _raise(*_a, **_kw):
        raise redis_module.exceptions.ConnectionError("simulated: no Redis")

    monkeypatch.setattr(redis_module, "from_url", _raise)

    from backend.main import app

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["redis"].startswith("error:")


def test_log_filter_redacts_simulated_credentials():
    record = logging.LogRecord(
        "diagnostic-security-test",
        logging.ERROR,
        __file__,
        1,
        "database=%s authorization=%s password=%s path=%s",
        (
            SENSITIVE_DATABASE_URL,
            SENSITIVE_TOKEN,
            "super-secret-test-value",
            "/Users/test-user/private/video.mp4",
        ),
        None,
    )

    SensitiveDataFilter().filter(record)
    rendered = record.getMessage()

    for secret in (
        SENSITIVE_DATABASE_URL,
        "secret-password",
        "secret-jwt-test",
        "super-secret-test-value",
        "/Users/test-user",
    ):
        assert secret not in rendered
    assert redact_sensitive_data(SENSITIVE_TOKEN) == "Bearer [REDACTED]"


def _render_log(callback) -> str:
    configure_logging()
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    logger = logging.getLogger("diagnostic-security-handler")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    callback(logger)
    return stream.getvalue()


def test_logging_factory_redacts_nested_values_without_mutation():
    payload = {
        "request_id": "safe-request-id",
        "nested": {
            "access_token": "secret-access-value",
            "refresh_token": "secret-refresh-value",
        },
        "items": [
            {"authorization": "Bearer secret-bearer-value"},
            ("safe-context", {"cookie": "session=secret-cookie-value"}),
        ],
    }
    original = deepcopy(payload)
    rendered = _render_log(lambda logger: logger.info("payload=%s", payload))

    for secret in (
        "secret-access-value",
        "secret-refresh-value",
        "secret-bearer-value",
        "secret-cookie-value",
    ):
        assert secret not in rendered
    assert "safe-request-id" in rendered
    assert payload == original


def test_logging_factory_redacts_urls_jwts_and_exceptions():
    url = "https://example.test/callback?access_token=secret-query-value"
    database_url = "postgresql://user:secret-password@private-host/db"
    jwt = "header.payload.signature"

    def log_exception(logger):
        try:
            raise RuntimeError(
                f"url={url} database={database_url} jwt={jwt} access_token=secret-access-value"
            )
        except RuntimeError:
            logger.exception("OAuth callback processing failed")

    rendered = _render_log(log_exception)

    for secret in (
        "secret-query-value",
        "secret-password",
        "header.payload.signature",
        "secret-access-value",
    ):
        assert secret not in rendered
    assert "OAuth callback processing failed" in rendered
    assert "RuntimeError" in rendered


def test_sanitizer_never_raises_for_unprintable_objects():
    class Unprintable:
        def __str__(self):
            raise RuntimeError("secret-object-value")

    assert "UNPRINTABLE" in sanitize_value(Unprintable())


def test_youtube_auto_refresh_logs_do_not_include_subprocess_output(monkeypatch, caplog):
    from backend.services import youtube_service

    configure_logging()
    secret = "secret-cookie-output-value"
    monkeypatch.setattr(youtube_service, "_is_auto_refresh_enabled", lambda: True)
    monkeypatch.setattr(
        youtube_service.subprocess,
        "run",
        lambda *_args, **_kwargs: subprocess.CompletedProcess(
            args=[], returncode=7, stdout=secret, stderr=secret
        ),
    )

    with caplog.at_level(logging.INFO, logger="backend.services.youtube_service"):
        with pytest.raises(RuntimeError):
            youtube_service._auto_refresh_and_retry_download([], "job-safe", "https://youtube.com/watch?v=safe")

    assert secret not in caplog.text
    assert "return_code=7" in caplog.text


def test_health_is_ok_without_redis_when_redis_is_not_configured(monkeypatch):
    # The main pipeline runs in-process; Redis only backs optional advanced
    # Twitch routes. Production on Railway has no Redis service, so an unset
    # REDIS_URL must not fail the deploy healthcheck (it did: every deploy of
    # this branch would have been rejected).
    import redis as redis_module

    monkeypatch.delenv("REDIS_URL", raising=False)

    def _must_not_be_called(*_a, **_kw):
        raise AssertionError("Redis must not be contacted when REDIS_URL is unset")

    monkeypatch.setattr(redis_module, "from_url", _must_not_be_called)

    from backend.main import app

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"database": "ok", "redis": "not configured"}}
