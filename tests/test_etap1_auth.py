"""Regression tests for Etap 1 (#4, #5) in backend/auth.py."""

from pathlib import Path
from typing import Dict, Optional
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend import auth, database
from backend.main import app


def _make_request(
    *,
    scheme: str = "http",
    host: str = "sep.example.pl",
    client_ip: str = "127.0.0.1",
    headers: Optional[Dict[str, str]] = None,
) -> Request:
    raw_headers = [(b"host", host.encode("latin-1"))]
    for k, v in (headers or {}).items():
        raw_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": scheme,
        "path": "/api/auth/google/login",
        "raw_path": b"/api/auth/google/login",
        "query_string": b"",
        "headers": raw_headers,
        "client": (client_ip, 51234),
        "server": ("127.0.0.1", 8080),
    }
    return Request(scope)


@pytest.fixture
def clean_auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "etap1_auth.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    for var in (
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REDIRECT_URI",
        "APP_BASE_URL",
        "TRUST_PROXY_HEADERS",
        "TRUSTED_PROXY_IPS",
        "TRUSTED_HOSTS",
        "FORCE_HTTPS_COOKIES",
        "SESSION_SECRET",
        "REQUIRE_SESSION_SECRET",
        "SESSION_SECRET_FILE",
    ):
        monkeypatch.delenv(var, raising=False)
    auth.clear_session_secret_cache()
    database.init_db()
    return db_path


def test_trusted_proxy_x_forwarded_proto_without_forwarded_host_or_trusted_hosts(
    clean_auth_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """#5: Trusted proxy with Host + X-Forwarded-Proto: https works even without X-Forwarded-Host or TRUSTED_HOSTS."""
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")

    req = _make_request(
        scheme="http",
        host="sep.mikrus.example.pl",
        client_ip="127.0.0.1",
        headers={"X-Forwarded-Proto": "https"},
    )

    assert auth._get_trusted_forwarded_proto(req) == "https"
    assert auth.is_https_request(req) is True
    assert auth.get_redirect_uri(req) == "https://sep.mikrus.example.pl/api/auth/google/callback"
    assert auth.get_expected_origin(req) == "https://sep.mikrus.example.pl"

    # End-to-end /api/auth/google/login check without X-Forwarded-Host / TRUSTED_HOSTS
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("SESSION_SECRET", "super-secret-key-at-least-32-chars-long")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "testclient")

    with TestClient(app) as client:
        resp = client.get(
            "/api/auth/google/login",
            headers={"Host": "sep.mikrus.example.pl", "X-Forwarded-Proto": "https"},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        qs = parse_qs(urlparse(resp.headers["location"]).query)
        assert qs["redirect_uri"] == ["https://sep.mikrus.example.pl/api/auth/google/callback"]
        assert "Secure" in resp.headers.get("set-cookie", "")


def test_trusted_proxy_validates_proto_and_enforces_trusted_hosts_on_host_fallback(
    clean_auth_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """#5: Invalid X-Forwarded-Proto fails cleanly and TRUSTED_HOSTS still restricts Host fallback."""
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")

    bad_proto_req = _make_request(
        host="sep.mikrus.example.pl",
        client_ip="127.0.0.1",
        headers={"X-Forwarded-Proto": "javascript"},
    )
    with pytest.raises(auth.InvalidHostError):
        auth._get_trusted_forwarded_proto(bad_proto_req)
    with pytest.raises(auth.InvalidHostError):
        auth.get_redirect_uri(bad_proto_req)
    with pytest.raises(auth.InvalidHostError):
        auth.get_expected_origin(bad_proto_req)
    assert auth.is_https_request(bad_proto_req) is False

    # When TRUSTED_HOSTS is set, Host fallback without X-Forwarded-Host must still be validated against it
    monkeypatch.setenv("TRUSTED_HOSTS", "sep.mikrus.example.pl")
    allowed_req = _make_request(
        host="sep.mikrus.example.pl",
        client_ip="127.0.0.1",
        headers={"X-Forwarded-Proto": "https"},
    )
    assert auth.get_redirect_uri(allowed_req) == "https://sep.mikrus.example.pl/api/auth/google/callback"
    assert auth.get_expected_origin(allowed_req) == "https://sep.mikrus.example.pl"

    evil_host_req = _make_request(
        host="evil.attacker.example",
        client_ip="127.0.0.1",
        headers={"X-Forwarded-Proto": "https"},
    )
    with pytest.raises(auth.InvalidHostError):
        auth.get_redirect_uri(evil_host_req)


def test_untrusted_client_or_disabled_proxy_headers_ignore_spoofed_headers(
    clean_auth_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """#5: Spoofed X-Forwarded-Proto and X-Forwarded-Host are ignored from untrusted clients or when TRUST_PROXY_HEADERS=false."""
    # Case 1: TRUST_PROXY_HEADERS=false even from localhost proxy IP
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")
    monkeypatch.setenv("TRUSTED_HOSTS", "sep.mikrus.example.pl")

    disabled_req = _make_request(
        scheme="http",
        host="sep.mikrus.example.pl",
        client_ip="127.0.0.1",
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.attacker.example",
        },
    )
    assert auth._get_trusted_forwarded_proto(disabled_req) is None
    assert auth.is_https_request(disabled_req) is False
    assert auth.get_redirect_uri(disabled_req) == "http://sep.mikrus.example.pl/api/auth/google/callback"
    assert auth.get_expected_origin(disabled_req) == "http://sep.mikrus.example.pl"

    # Case 2: TRUST_PROXY_HEADERS=true but client IP is NOT in TRUSTED_PROXY_IPS
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "127.0.0.1")

    untrusted_req = _make_request(
        scheme="http",
        host="sep.mikrus.example.pl",
        client_ip="203.0.113.50",
        headers={
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "evil.attacker.example",
        },
    )
    assert auth._get_trusted_forwarded_proto(untrusted_req) is None
    assert auth.is_https_request(untrusted_req) is False
    assert auth.get_redirect_uri(untrusted_req) == "http://sep.mikrus.example.pl/api/auth/google/callback"
    assert auth.get_expected_origin(untrusted_req) == "http://sep.mikrus.example.pl"


def test_require_session_secret_startup_validation_and_cache_compatibility(
    clean_auth_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """#4: is_require_session_secret() + get_session_secret() fail fast on missing/short secret without breaking cache."""
    assert auth.is_require_session_secret() is False

    # Enable REQUIRE_SESSION_SECRET=true -> must fail fast if missing, whitespace, or < 32 chars
    monkeypatch.setenv("REQUIRE_SESSION_SECRET", "true")
    assert auth.is_require_session_secret() is True

    with pytest.raises(RuntimeError):
        auth.get_session_secret()

    monkeypatch.setenv("SESSION_SECRET", "   ")
    with pytest.raises(RuntimeError):
        auth.get_session_secret()

    monkeypatch.setenv("SESSION_SECRET", "too-short-secret")
    with pytest.raises(RuntimeError):
        auth.get_session_secret()

    valid_secret = "a" * 32
    monkeypatch.setenv("SESSION_SECRET", valid_secret)
    assert auth.get_session_secret() == valid_secret

    # File-backed fallback + clear_session_secret_cache() remain intact when REQUIRE_SESSION_SECRET=false
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    monkeypatch.setenv("REQUIRE_SESSION_SECRET", "false")
    assert auth.is_require_session_secret() is False

    s1 = auth.get_session_secret()
    assert len(s1) >= 32
    auth.clear_session_secret_cache()
    assert auth.get_session_secret() == s1
