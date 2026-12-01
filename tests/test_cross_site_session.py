import pytest

from backend.auth.session_cookie import cross_site_session_problem


@pytest.mark.parametrize(
    ("frontend", "api"),
    [
        # The production outage of 2026-12: Vercel front, raw Railway API URL.
        (
            "https://www.ai-shorts-generators.com",
            "https://ai-short-generator-production.up.railway.app/auth/google/callback",
        ),
        ("https://front.vercel.app", "https://api.vercel.app"),
        ("https://example.com", "https://example.org"),
    ],
)
def test_cross_site_front_and_api_are_reported(frontend, api):
    problem = cross_site_session_problem(frontend, api)
    assert problem is not None
    assert "third-party cookie" in problem


@pytest.mark.parametrize(
    ("frontend", "api"),
    [
        (
            "https://www.ai-shorts-generators.com",
            "https://api.ai-shorts-generators.com/auth/google/callback",
        ),
        ("http://localhost:5173", "http://localhost:8000/auth/google/callback"),
        ("https://www.ai-shorts-generators.com", ""),
        ("", "https://api.example.com"),
    ],
)
def test_same_site_or_unknown_configuration_is_accepted(frontend, api):
    assert cross_site_session_problem(frontend, api) is None
