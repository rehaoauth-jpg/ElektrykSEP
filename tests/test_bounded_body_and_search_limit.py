"""Regression tests: theme body is read only after auth, bounded body streaming, and /api/questions search max length."""

import asyncio

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import auth
import backend.main as main_module
from backend.main import MAX_THEME_PAYLOAD_BYTES, _parse_bounded_model, app
from backend.models import ThemeUpdateRequest

client = TestClient(app, base_url="https://testserver")


def _csrf_headers() -> dict:
    """Fetches the CSRF cookie issued by the API and returns the matching header for mutations."""
    client.get("/api/auth/me")
    token = client.cookies.get(auth.CSRF_COOKIE_NAME)
    assert token
    return {auth.CSRF_HEADER_NAME: token}


class _FakeStreamRequest:
    """Minimal stand-in for starlette Request: counts chunks pulled from stream(); body() must not be used."""

    def __init__(self, chunks, headers=None):
        self._chunks = list(chunks)
        self.headers = headers or {}
        self.pulled = 0

    async def stream(self):
        for chunk in self._chunks:
            self.pulled += 1
            yield chunk

    async def body(self):  # pragma: no cover - must never be called
        raise AssertionError("_parse_bounded_model must stream, not read the whole body")


# --- A: PUT /api/session/theme reads the body only after auth -------------------------------


def test_theme_put_unauthenticated_returns_401_without_reading_body(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    calls = []

    async def spy(*args, **kwargs):
        calls.append(args)
        raise AssertionError("body must not be parsed before auth succeeds")

    monkeypatch.setattr(main_module, "_parse_bounded_model", spy)
    resp = client.put("/api/session/theme", json={"theme": "dark"})
    assert resp.status_code == 401
    assert calls == []


def test_theme_put_authenticated_path_still_saves_theme(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    headers = _csrf_headers()
    resp = client.put("/api/session/theme", json={"theme": "light"}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["theme"] == "light"
    bad = client.put("/api/session/theme", json={"theme": "neon"}, headers=headers)
    assert bad.status_code == 400


def test_theme_put_oversized_body_returns_413(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    oversized = b'{"theme": "' + b"a" * (MAX_THEME_PAYLOAD_BYTES + 10) + b'"}'
    resp = client.put(
        "/api/session/theme",
        content=oversized,
        headers={**_csrf_headers(), "content-type": "application/json"},
    )
    assert resp.status_code == 413


# --- A: _parse_bounded_model streams and aborts early ---------------------------------------


def test_parse_bounded_model_stops_pulling_chunks_once_limit_exceeded():
    chunks = [b"x" * 10 for _ in range(100)]
    req = _FakeStreamRequest(chunks)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_parse_bounded_model(req, ThemeUpdateRequest, max_bytes=25))
    assert exc.value.status_code == 413
    # chunks 1 and 2 (20 bytes) fit; chunk 3 pushes total to 30 > 25 -> abort, no further reads
    assert req.pulled == 3


def test_parse_bounded_model_accepts_body_split_across_chunks():
    req = _FakeStreamRequest([b'{"theme":', b' "dark"}'])
    parsed = asyncio.run(_parse_bounded_model(req, ThemeUpdateRequest, max_bytes=1024))
    assert parsed.theme == "dark"
    assert req.pulled == 2


def test_parse_bounded_model_rejects_declared_oversize_without_reading():
    req = _FakeStreamRequest([b"{}"], headers={"content-length": "999999"})
    with pytest.raises(HTTPException) as exc:
        asyncio.run(_parse_bounded_model(req, ThemeUpdateRequest, max_bytes=100))
    assert exc.value.status_code == 413
    assert req.pulled == 0


# --- B: /api/questions search is limited to 100 characters ----------------------------------


def test_questions_search_over_100_chars_rejected(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    resp = client.get("/api/questions", params={"search": "a" * 101})
    assert resp.status_code == 422


def test_questions_search_exactly_100_chars_accepted(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    resp = client.get("/api/questions", params={"search": "a" * 100})
    assert resp.status_code == 200
