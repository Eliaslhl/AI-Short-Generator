"""Entry point for the RQ worker process.

`rq worker` is a bare CLI — nothing of ours loads before it starts pulling
jobs, so exceptions raised inside job functions were never reported
anywhere but the raw process logs. Run this instead of `rq worker` to get
Sentry initialized first; all CLI args/behavior are otherwise identical
since this just calls straight into RQ's own CLI entry point.

Usage: python -m backend.queue.worker_entrypoint worker
"""

import os

_sentry_dsn = os.getenv("SENTRY_DSN", "")
if _sentry_dsn:
    import sentry_sdk
    from sentry_sdk.integrations.rq import RqIntegration

    sentry_sdk.init(
        dsn=_sentry_dsn,
        environment=os.getenv("APP_ENVIRONMENT", "production"),
        integrations=[RqIntegration()],
        traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")),
        send_default_pii=False,
    )

from rq.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
