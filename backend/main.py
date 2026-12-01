"""
main.py – FastAPI application entry point.

Run with:
    uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
"""

import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv, find_dotenv

# Load the project's top-level .env file (searches parent directories).
import asyncio
# This makes behaviour deterministic whether you run uvicorn from the repo root
# or from the backend folder. Prefer a single root `.env` for secrets/config.
if os.getenv("APP_ENVIRONMENT") in {"development", "test"}:
    _dotenv_path = find_dotenv()
    if _dotenv_path:
        load_dotenv(_dotenv_path)
    else:
        load_dotenv()

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import Response, JSONResponse  # noqa: E402
from slowapi import _rate_limit_exceeded_handler  # noqa: E402
from slowapi.errors import RateLimitExceeded  # noqa: E402
from slowapi.middleware import SlowAPIMiddleware  # noqa: E402
from starlette.middleware.base import BaseHTTPMiddleware  # noqa: E402
from starlette.requests import Request  # noqa: E402

from backend.security_logging import configure_logging  # noqa: E402
from backend.rate_limiter import limiter  # noqa: E402
from backend.config import settings  # noqa: E402

configure_logging()

from backend.api.routes import router  # noqa: E402
from backend.auth.router import router as auth_router  # noqa: E402
from backend.auth.origin_policy import CanonicalCORSMiddleware  # noqa: E402
from backend.auth.session_cookie import (  # noqa: E402
    allowed_origins,
    cross_site_session_problem,
    validate_session_cookie_configuration,
)
from backend.services.session_service import validate_session_hash_key  # noqa: E402
from backend.api.advanced_routes import advanced_router  # noqa: E402
from backend.database import create_tables, engine  # noqa: E402
from backend.queue.redis_queue import REDIS_URL  # noqa: E402
from sqlalchemy import text  # noqa: E402

# ──────────────────────────────────────────────
#  Logging
# ──────────────────────────────────────────────
logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
#  Error tracking (Sentry) — opt-in via SENTRY_DSN
# ──────────────────────────────────────────────
_sentry_dsn = os.getenv("SENTRY_DSN", "")
if _sentry_dsn:
    import sentry_sdk

    sentry_sdk.init(
        dsn=_sentry_dsn,
        environment=settings.app_environment,
        # Off by default: performance tracing has a per-request cost and
        # isn't needed just to get exception reporting. Opt in explicitly.
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")),
        send_default_pii=False,
    )
    logger.info("Sentry error tracking enabled (environment=%s)", settings.app_environment)
else:
    logger.info("SENTRY_DSN not set — error tracking disabled")

# ──────────────────────────────────────────────
#  Security Headers Middleware
# ──────────────────────────────────────────────
class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add security headers to all responses (except preflight OPTIONS)."""
    
    async def dispatch(self, request: Request, call_next):
        # Skip security headers for OPTIONS (CORS preflight) requests
        if request.method == "OPTIONS":
            return await call_next(request)
        
        response = await call_next(request)
        
        # Prevent MIME type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"
        
        # Enable XSS protection (older browsers)
        response.headers["X-XSS-Protection"] = "1; mode=block"
        
        # Prevent clickjacking
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        
        # Referrer Policy: Only send referrer to same-origin
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        
        # Permissions Policy (formerly Feature Policy)
        response.headers["Permissions-Policy"] = (
            "accelerometer=(), "
            "ambient-light-sensor=(), "
            "camera=(), "
            "geolocation=(), "
            "gyroscope=(), "
            "magnetometer=(), "
            "microphone=(), "
            "payment=(), "
            "usb=()"
        )
        
        # Content Security Policy (strict)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' 'unsafe-eval'; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; "
            "font-src 'self' data:; "
            "connect-src 'self' https:; "
            "frame-ancestors 'self'; "
            "base-uri 'self'; "
            "form-action 'self'; "
            "upgrade-insecure-requests"
        )
        
        # Strict Transport Security (HSTS) - 1 year
        response.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains; preload"
        )
        
        return response



# ──────────────────────────────────────────────
#  Lifespan  (replaces deprecated @app.on_event)
# ──────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── startup ──
    await create_tables()
    
    from backend.services.email_service import email_transport

    _transport = email_transport()
    logger.info(
        "Email delivery transport=%s suppressed=%s",
        _transport,
        os.getenv("MAIL_SUPPRESS_SEND", "false").lower() == "true",
    )
    if _transport == "smtp" and os.getenv("RAILWAY_ENVIRONMENT"):
        logger.error(
            "Email is configured for SMTP on Railway, which blocks outbound SMTP on "
            "Free/Trial/Hobby plans: confirmation and reset emails will time out. "
            "Set RESEND_API_KEY to send over HTTPS instead."
        )
    
    logger.info("AI Shorts Generator is ready 🚀")
    yield
    # ── shutdown ──
    logger.info("Shutting down…")
    # Run DB initialization in background so the HTTP server can become
    # healthy quickly even if the DB is slow or migrations take time.
    # This avoids failing container healthchecks when DB is temporarily
    # unavailable. Use MIGRATE_ON_START=false to fully skip this behavior.
    migrate_on_start = os.getenv("MIGRATE_ON_START", "true").lower() == "true"
    if migrate_on_start:
        async def _init_db():
            try:
                await create_tables()
                logger.info("DB initialization completed")
            except Exception as exc:
                logger.error(
                    "Background DB initialization failed: exception_type=%s",
                    type(exc).__name__,
                )

        # schedule background init and don't await it
        asyncio.create_task(_init_db())
    else:
        logger.info("Skipping DB initialization at startup (MIGRATE_ON_START=false)")



# ──────────────────────────────────────────────
#  FastAPI app
# ──────────────────────────────────────────────
# /docs, /redoc, and /openapi.json expose the full API surface (routes,
# schemas, auth requirements) to anyone — restrict them to local development,
# same gate already used for the /debug/job/{job_id} route.
app = FastAPI(
    title="AI Shorts Generator",
    description="Transform long YouTube videos into viral shorts – 100 % local AI.",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.is_development else None,
    redoc_url="/redoc" if settings.is_development else None,
    openapi_url="/openapi.json" if settings.is_development else None,
)

# Attach rate limiter
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]

# Allow the frontend dev server and production origins to call the API.
# NOTE: allow_credentials=True requires explicit origins (not "*").
# ⚠️  IMPORTANT: CORS middleware MUST be added FIRST (before other middlewares)
validate_session_cookie_configuration()
validate_session_hash_key()
_cross_site = cross_site_session_problem(
    settings.frontend_url or os.getenv("FRONTEND_URL", ""),
    os.getenv("GOOGLE_REDIRECT_URI", ""),
)
if _cross_site and settings.app_environment == "production":
    logger.error("SESSION COOKIE WILL BE BLOCKED: %s", _cross_site)
ALLOWED_ORIGINS = allowed_origins()

app.add_middleware(
    CanonicalCORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],  # Explicit methods instead of "*"
    allow_headers=[
        "Content-Type",
        "Accept",
        "Origin",
        "X-Requested-With",
    ],  # Explicit headers instead of "*"
    expose_headers=["Content-Length", "Content-Range"],
    max_age=86400,  # Cache CORS preflight for 24 hours
)

# Add security headers middleware (AFTER CORS)
app.add_middleware(SecurityHeadersMiddleware)

# Without this middleware, Limiter.default_limits is inert — it only takes
# effect through this middleware or an explicit @limiter.limit(...) on a
# route. Sensitive auth routes also carry their own, stricter decorator.
app.add_middleware(SlowAPIMiddleware)

# NOTE: frontend is now served by Vite dev server (port 5173) or its dist/ build


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    """Return a minimal SVG favicon to suppress browser 404s."""
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><text y="26" font-size="28">🎬</text></svg>'
    return Response(content=svg, media_type="image/svg+xml")


@app.get("/health", include_in_schema=False)
async def health():
    """Health check endpoint for Railway / Render / load balancers.

    Actually verifies DB and Redis are reachable — a process that's alive
    but can't reach either dependency isn't a healthy backend, and should
    be reported as such rather than an unconditional 200.
    """
    checks: dict[str, str] = {}
    healthy = True

    try:
        async def _check_db():
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))

        await asyncio.wait_for(_check_db(), timeout=3)
        checks["database"] = "ok"
    except Exception as exc:
        healthy = False
        checks["database"] = f"error: {type(exc).__name__}"
        logger.error("Health check: database unreachable: %s", exc)

    # Redis only backs the optional advanced Twitch routes: the main pipeline
    # runs in-process (asyncio task). A deployment without Redis is healthy;
    # only a configured-but-unreachable Redis is a failure.
    def _ping_redis():
        import redis

        client = redis.from_url(REDIS_URL, socket_connect_timeout=3, socket_timeout=3)
        return client.ping()

    if not os.getenv("REDIS_URL", "").strip():
        checks["redis"] = "not configured"
    else:
        try:
            await asyncio.wait_for(asyncio.to_thread(_ping_redis), timeout=3)
            checks["redis"] = "ok"
        except Exception as exc:
            healthy = False
            checks["redis"] = f"error: {type(exc).__name__}"
            logger.error("Health check: redis unreachable: %s", exc)

    status_code = 200 if healthy else 503
    return JSONResponse(
        {"status": "ok" if healthy else "degraded", "checks": checks},
        status_code=status_code,
    )


# ──────────────────────────────────────────────
#  API routes
# ──────────────────────────────────────────────
app.include_router(router, prefix="/api")
app.include_router(auth_router)
app.include_router(advanced_router, prefix="/api", tags=["advanced"])
