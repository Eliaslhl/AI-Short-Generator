"""Uvicorn access records must survive the sensitive-data record factory."""

import logging

from uvicorn.logging import AccessFormatter

from backend.security_logging import configure_logging


def test_access_log_formats_and_still_redacts_query_secrets():
    configure_logging()
    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5000", "GET", "/auth/callback?token=eyJhbGciOiJIUzI1NiJ9.abc.def&x=1", "1.1", 200),
        None,
    )

    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False).format(record)

    assert "200" in line
    assert "GET" in line
    assert "eyJhbGciOiJIUzI1NiJ9" not in line
