"""
database.py – SQLAlchemy async engine + session factory.

Local dev  : SQLite  (sqlite+aiosqlite:///./data/app.db)
Production : PostgreSQL (postgresql+asyncpg://user:pass@host/db)

Switch via DATABASE_URL in .env — no code change needed.
"""

import os
import logging
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    create_async_engine,
    async_sessionmaker,
    AsyncEngine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

logger = logging.getLogger(__name__)

_raw_url: str = os.getenv(
    "DATABASE_URL",
    "sqlite+aiosqlite:///./data/app.db",
)
# Convert postgres:// or postgresql:// -> postgresql+asyncpg:// for async engine
if _raw_url.startswith("postgres://"):
    _raw_url = _raw_url.replace("postgres://", "postgresql+asyncpg://", 1)
elif _raw_url.startswith("postgresql://") and "+asyncpg" not in _raw_url:
    _raw_url = _raw_url.replace("postgresql://", "postgresql+asyncpg://", 1)

DATABASE_URL: str = _raw_url

_is_sqlite = DATABASE_URL.startswith("sqlite")
# DATABASE_URL in async mode looks like: postgresql+asyncpg://...
_is_postgres = DATABASE_URL.startswith("postgresql") or DATABASE_URL.startswith("postgres://")

logger.info("Database backend configured: %s", "sqlite" if _is_sqlite else "postgresql")

# Fail fast rather than silently corrupting data: SQLite has no real
# concurrent-write story, and this app runs multiple RQ workers in
# production. A missing/misconfigured DATABASE_URL must never fall back
# to the SQLite default outside development/test — it would otherwise
# silently expose the app to locks/corruption under concurrent writes.
if _is_sqlite and os.getenv("APP_ENVIRONMENT", "production") == "production":
    raise RuntimeError(
        "DATABASE_URL is not set (or points at SQLite) while APP_ENVIRONMENT=production. "
        "Set DATABASE_URL=postgresql+asyncpg://... in the deployment environment — "
        "running production on SQLite with multiple RQ workers risks database "
        "corruption. If this is intentionally a local/dev run, set "
        "APP_ENVIRONMENT=development instead."
    )

# ──────────────────────────────────────────────────────────────────────────────
#  Engine
#  - SQLite  : NullPool (no persistent pool — file-based, single-writer)
#  - Postgres: AsyncAdaptedQueuePool with sane prod defaults
# ──────────────────────────────────────────────────────────────────────────────
# Build DB driver-specific connect args.
# - For SQLite we need check_same_thread
# - For asyncpg (Postgres) we may need to explicitly disable SSL when connecting
#   to certain internal hosts (e.g. Railway internal host) or when the
#   environment requests it (DB_DISABLE_SSL=true). asyncpg expects an
#   `ssl` keyword argument (True/False/SSLContext).
_connect_args: dict
if _is_sqlite:
    _connect_args = {"check_same_thread": False}
else:
    _connect_args = {}
    # Allow explicit opt-out via env var (useful for internal, non-SSL DBs)
    disable_ssl = os.getenv("DB_DISABLE_SSL", "false").lower() == "true"
    # Auto-detect Railway internal host and disable SSL there by default
    if "railway.internal" in DATABASE_URL:
        disable_ssl = True

    if disable_ssl:
        logger.warning(
            "Disabling asyncpg SSL for DB connections (DB_DISABLE_SSL=%s, detected railway.internal=%s)",
            os.getenv("DB_DISABLE_SSL", "false"),
            "railway.internal" in DATABASE_URL,
        )
        _connect_args["ssl"] = False

_pool_kwargs: dict = (
    {
        "poolclass": NullPool,  # SQLite: no pool needed
    }
    if _is_sqlite
    else {
        "poolclass": AsyncAdaptedQueuePool,
        "pool_size": 10,  # base connections always open
        "max_overflow": 20,  # extra burst connections
        "pool_timeout": 30,  # seconds to wait for a connection
        "pool_recycle": 1800,  # recycle every 30 min (avoid stale)
        "pool_pre_ping": True,  # verify connection before use
    }
)

engine: AsyncEngine = create_async_engine(
    DATABASE_URL,
    connect_args=_connect_args,
    echo=False,  # set True only for query debugging
    **_pool_kwargs,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


# ──────────────────────────────────────────────────────────────────────────────
#  FastAPI dependency
# ──────────────────────────────────────────────────────────────────────────────
async def get_db():
    """Yield an async DB session; rolls back on unhandled exception."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise


# ──────────────────────────────────────────────────────────────────────────────
#  Dev-only table creation  (skipped when Alembic is in use)
# ──────────────────────────────────────────────────────────────────────────────
async def create_tables():
    """
    Create all tables on first boot (dev convenience).
    In production, run:  alembic upgrade head
    """
    # Allow skipping DB init (useful during deploy when you prefer to run
    # migrations manually). Set MIGRATE_ON_START=false to skip.
    migrate_on_start = os.getenv("MIGRATE_ON_START", "true").lower() == "true"
    if not migrate_on_start:
        logger.info("Skipping create_tables because MIGRATE_ON_START is false")
        return

    # Retry loop for DB connection — DB may be starting up or transiently
    # unavailable during deploy. Configure via env vars.
    max_retries = int(os.getenv("DB_CONNECT_RETRIES", "12"))
    delay_seconds = float(os.getenv("DB_CONNECT_DELAY", "5"))

    for attempt in range(1, max_retries + 1):
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            logger.info(f"DB tables ready  [{DATABASE_URL.split('://')[0]}]")
            return
        except Exception:  # pragma: no cover - runtime network/errors
            logger.warning(
                "DB connect attempt %s/%s failed; retrying in %ss",
                attempt,
                max_retries,
                delay_seconds,
            )
            if attempt >= max_retries:
                logger.error("Exceeded DB connect retries while creating tables")
                raise
            await __import__("asyncio").sleep(delay_seconds)
