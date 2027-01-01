"""
Comprehensive tests for Google OAuth2 (Authorization Code + PKCE S256),
signed session cookies, reverse-proxy HTTPS headers (mikr.us),
ALLOWED_EMAILS enforcement, and strict multi-user SQLite session isolation.
"""

import base64
import hashlib
from pathlib import Path
from typing import Any, Dict
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import auth, database
from backend.main import app, load_questions_data
from tests._exam_helpers import issue_exam_record


@pytest.fixture
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Configure an isolated SQLite DB and clean auth env vars per test."""
    db_path = tmp_path / "auth_progress.db"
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
        "ALLOWED_EMAILS",
        "ADMIN_EMAILS",
        "ALLOW_ALL_GOOGLE_ACCOUNTS",
        "AUTH_REQUIRED",
    ):
        monkeypatch.delenv(var, raising=False)
    database.init_db()
    return db_path


def _enable_google_oauth(
    monkeypatch: pytest.MonkeyPatch,
    allowed_emails: str = "",
) -> None:
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret-xyz")
    monkeypatch.setenv("SESSION_SECRET", "unit-test-super-secret-key-at-least-32-bytes")
    if allowed_emails:
        monkeypatch.setenv("ALLOWED_EMAILS", allowed_emails)


def _mock_google_httpx(
    monkeypatch: pytest.MonkeyPatch,
    sub: str,
    email: str,
    name: str,
    picture: str = "https://lh3.googleusercontent.com/a/default-user",
    email_verified: bool = True,
    token_status: int = 200,
    userinfo_status: int = 200,
) -> Dict[str, Any]:
    """Monkeypatch httpx.AsyncClient used inside backend.auth to simulate Google OAuth endpoints."""
    captured: Dict[str, Any] = {}

    class FakeResponse:
        def __init__(self, status_code: int, payload: Dict[str, Any]):
            self.status_code = status_code
            self._payload = payload

        def json(self) -> Dict[str, Any]:
            return self._payload

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, data: Dict[str, Any] = None, **kwargs):
            captured["token_url"] = url
            captured["token_data"] = dict(data or {})
            if token_status != 200:
                return FakeResponse(token_status, {"error": "invalid_grant"})
            return FakeResponse(200, {"access_token": "ya29.mock-access-token", "token_type": "Bearer"})

        async def get(self, url: str, headers: Dict[str, str] = None, **kwargs):
            captured["userinfo_url"] = url
            captured["userinfo_headers"] = dict(headers or {})
            if userinfo_status != 200:
                return FakeResponse(userinfo_status, {"error": "invalid_token"})
            return FakeResponse(
                200,
                {
                    "sub": sub,
                    "email": email,
                    "email_verified": email_verified,
                    "name": name,
                    "picture": picture,
                },
            )

    monkeypatch.setattr(auth.httpx, "AsyncClient", FakeAsyncClient)
    return captured


def _login_user_via_mock_oauth(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    sub: str,
    email: str,
    name: str,
) -> None:
    """Perform the full /login -> /callback OAuth PKCE flow for a mocked Google user."""
    login_resp = client.get("/api/auth/google/login", follow_redirects=False)
    assert login_resp.status_code == 302
    query = parse_qs(urlparse(login_resp.headers["location"]).query)
    state = query["state"][0]

    captured = _mock_google_httpx(monkeypatch, sub=sub, email=email, name=name)
    cb_resp = client.get(
        f"/api/auth/google/callback?code=auth-code-{sub}&state={state}",
        follow_redirects=False,
    )
    assert cb_resp.status_code == 302
    assert cb_resp.headers["location"] == "/"
    assert auth.SESSION_COOKIE_NAME in client.cookies
    csrf_tok = client.cookies.get(auth.CSRF_COOKIE_NAME)
    assert csrf_tok
    client.headers[auth.CSRF_HEADER_NAME] = csrf_tok
    assert captured["token_data"]["code"] == f"auth-code-{sub}"
    assert "code_verifier" in captured["token_data"]


# ============================================================================
# 1. /api/auth/me & Session Protection (401 vs Guest Mode)
# ============================================================================

def test_auth_me_when_google_not_configured(isolated_env: Path, monkeypatch: pytest.MonkeyPatch):
    """Without Google OAuth or AUTH_REQUIRED env vars, backend must fail closed (auth_required=True); explicit AUTH_REQUIRED=false opts into guest mode."""
    with TestClient(app, base_url="https://testserver") as client:
        resp = client.get("/api/auth/me")
        assert resp.status_code == 200
        assert resp.json() == {
            "authenticated": False,
            "auth_required": True,
            "google_enabled": False,
            "user": None,
        }

        # Login endpoint should return 503 when OAuth is unconfigured
        login_resp = client.get("/api/auth/google/login", follow_redirects=False)
        assert login_resp.status_code == 503

        # Shared 'default' session must remain inaccessible (401) by default
        assert client.get("/api/session").status_code == 401

        # Explicit opt-in AUTH_REQUIRED=false enables local guest mode
        monkeypatch.setenv("AUTH_REQUIRED", "false")
        me_guest = client.get("/api/auth/me")
        assert me_guest.status_code == 200
        assert me_guest.json()["auth_required"] is False

        sess_resp = client.get("/api/session")
        assert sess_resp.status_code == 200
        assert sess_resp.json()["session_id"] == "default"


def test_session_endpoints_require_auth_when_google_enabled(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """When Google OAuth is enabled, /api/session* returns 401 while /api/health stays 200."""
    _enable_google_oauth(monkeypatch)

    with TestClient(app, base_url="https://testserver") as client:
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json() == {
            "authenticated": False,
            "auth_required": True,
            "google_enabled": True,
            "user": None,
        }

        # Public healthcheck remains 200
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # Protected session endpoints must return 401 without session cookie
        protected_calls = [
            client.get("/api/session"),
            client.put("/api/session/learn-position", json={"currentIndex": 1}),
            client.post("/api/session/learn-answer", json={"questionId": 1, "selectedOption": "A"}),
            client.post("/api/session/mistakes/1"),
            client.delete("/api/session/mistakes/1"),
            client.delete("/api/session/mistakes"),
            client.post("/api/session/mistakes/batch", json={"question_ids": ["1"]}),
            client.post("/api/session/bookmarks/1/toggle"),
            client.put("/api/session/active-exam", json={"active_exam": None}),
            client.post("/api/session/exams/complete", json={"scope": "ALL", "questions": [], "userAnswers": {}}),
            client.delete("/api/session/stats"),
            client.delete("/api/session/exam-history"),
            client.put("/api/session/theme", json={"theme": "dark"}),
            client.post("/api/session/import", json={}),
        ]
        for resp in protected_calls:
            assert resp.status_code == 401, f"Expected 401 for unauthenticated {resp.request.url}, got {resp.status_code}"


# ============================================================================
# 2. /api/auth/google/login (PKCE S256, Proxy Headers, Signed State Cookie)
# ============================================================================

def test_google_login_redirect_pkce_and_proxy_headers(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify untrusted X-Forwarded-* headers are ignored by default and respected only when explicitly trusted."""
    _enable_google_oauth(monkeypatch)

    # 1) Default (TRUST_PROXY_HEADERS unset/false): spoofed X-Forwarded-* MUST be ignored
    with TestClient(app) as client:
        untrusted_resp = client.get(
            "/api/auth/google/login",
            headers={
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "evil.attacker.example",
            },
            follow_redirects=False,
        )
        assert untrusted_resp.status_code == 302
        untrusted_qs = parse_qs(urlparse(untrusted_resp.headers["location"]).query)
        assert untrusted_qs["redirect_uri"] == ["http://testserver/api/auth/google/callback"]
        untrusted_cookie_hdr = untrusted_resp.headers.get("set-cookie", "")
        # Spoofed proto ignored -> plain http on non-local host -> Secure by default.
        assert "Secure" in untrusted_cookie_hdr

    # 2) Explicit TRUST_PROXY_HEADERS=true + TRUSTED_PROXY_IPS + TRUSTED_HOSTS
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    monkeypatch.setenv("TRUSTED_PROXY_IPS", "testclient")
    monkeypatch.setenv("TRUSTED_HOSTS", "sep.mikrus.example.pl")

    with TestClient(app, base_url="https://testserver") as client:
        resp = client.get(
            "/api/auth/google/login",
            headers={
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": "sep.mikrus.example.pl",
            },
            follow_redirects=False,
        )
        assert resp.status_code == 302

        location = resp.headers["location"]
        parsed = urlparse(location)
        assert parsed.scheme == "https"
        assert parsed.netloc == "accounts.google.com"
        assert parsed.path == "/o/oauth2/v2/auth"

        qs = parse_qs(parsed.query)
        assert qs["client_id"] == ["test-client-id.apps.googleusercontent.com"]
        assert qs["redirect_uri"] == ["https://sep.mikrus.example.pl/api/auth/google/callback"]
        assert qs["response_type"] == ["code"]
        assert qs["scope"] == ["openid email profile"]
        assert qs["code_challenge_method"] == ["S256"]
        assert len(qs["state"][0]) >= 20

        # Signed OAuth state cookie must be set with Secure flag under trusted X-Forwarded-Proto: https
        set_cookie_hdr = resp.headers.get("set-cookie", "")
        assert auth.OAUTH_STATE_COOKIE_NAME in set_cookie_hdr
        assert "HttpOnly" in set_cookie_hdr
        assert "SameSite=lax" in set_cookie_hdr or "samesite=lax" in set_cookie_hdr.lower()
        assert "Secure" in set_cookie_hdr

        # Verify signed payload inside cookie matches PKCE S256 challenge in URL
        raw_state_cookie = resp.cookies.get(auth.OAUTH_STATE_COOKIE_NAME)
        payload = auth.verify_cookie_payload(raw_state_cookie)
        assert payload is not None
        assert payload["state"] == qs["state"][0]
        assert payload["redirect_uri"] == "https://sep.mikrus.example.pl/api/auth/google/callback"

        expected_challenge = (
            base64.urlsafe_b64encode(
                hashlib.sha256(payload["code_verifier"].encode("ascii")).digest()
            )
            .rstrip(b"=")
            .decode("ascii")
        )
        assert qs["code_challenge"][0] == expected_challenge


# ============================================================================
# 3. /api/auth/google/callback (CSRF State, ALLOWED_EMAILS, Unverified Email)
# ============================================================================

def test_google_callback_rejects_invalid_or_missing_state(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """CSRF protection: callback without valid matching state cookie must fail cleanly."""
    _enable_google_oauth(monkeypatch)

    with TestClient(app, base_url="https://testserver") as client:
        # Initiate login to get legitimate state cookie
        login_resp = client.get("/api/auth/google/login", follow_redirects=False)
        assert login_resp.status_code == 302

        # Send tampered state query param
        cb_bad = client.get(
            "/api/auth/google/callback?code=abc&state=tampered-wrong-state",
            follow_redirects=False,
        )
        assert cb_bad.status_code == 302
        assert cb_bad.headers["location"] == "/?auth_error=invalid_state"
        assert auth.SESSION_COOKIE_NAME not in client.cookies

    # Without any state cookie at all
    with TestClient(app, base_url="https://testserver") as clean_client:
        cb_no_cookie = clean_client.get(
            "/api/auth/google/callback?code=abc&state=some-state",
            follow_redirects=False,
        )
        assert cb_no_cookie.status_code == 302
        assert cb_no_cookie.headers["location"] == "/?auth_error=invalid_state"
        assert auth.SESSION_COOKIE_NAME not in clean_client.cookies


def test_google_callback_enforces_allowed_emails_and_verified_email(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify ALLOWED_EMAILS restricts logins even with default ALLOW_ALL_GOOGLE_ACCOUNTS=true, plus email_verified=False rejection."""
    _enable_google_oauth(monkeypatch, allowed_emails="AllowedUser@gmail.com, boss@example.com")
    assert auth.is_allow_all_google_accounts() is True

    with TestClient(app, base_url="https://testserver") as client:
        # 1) Unallowed Gmail
        login1 = client.get("/api/auth/google/login", follow_redirects=False)
        state1 = parse_qs(urlparse(login1.headers["location"]).query)["state"][0]
        _mock_google_httpx(
            monkeypatch,
            sub="999",
            email="intruder@gmail.com",
            name="Intruder",
        )
        cb1 = client.get(
            f"/api/auth/google/callback?code=c1&state={state1}",
            follow_redirects=False,
        )
        assert cb1.status_code == 302
        assert cb1.headers["location"] == "/?auth_error=email_not_allowed"
        assert auth.SESSION_COOKIE_NAME not in client.cookies

        # 2) Unverified email even if in whitelist
        login2 = client.get("/api/auth/google/login", follow_redirects=False)
        state2 = parse_qs(urlparse(login2.headers["location"]).query)["state"][0]
        _mock_google_httpx(
            monkeypatch,
            sub="100",
            email="alloweduser@gmail.com",
            name="Allowed User",
            email_verified=False,
        )
        cb2 = client.get(
            f"/api/auth/google/callback?code=c2&state={state2}",
            follow_redirects=False,
        )
        assert cb2.status_code == 302
        assert cb2.headers["location"] == "/?auth_error=email_not_verified"
        assert auth.SESSION_COOKIE_NAME not in client.cookies

        # 3) Allowed & verified email (case-insensitive) succeeds
        _login_user_via_mock_oauth(
            client,
            monkeypatch,
            sub="100",
            email="alloweduser@gmail.com",
            name="Allowed User",
        )
        me = client.get("/api/auth/me").json()
        assert me["authenticated"] is True
        assert me["user"]["email"] == "alloweduser@gmail.com"


# ============================================================================
# 4. Multi-User SQLite Isolation & Logout
# ============================================================================

def test_multi_user_sqlite_isolation_and_logout(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Two Google accounts must have completely isolated stats, mistakes, bookmarks, learn_state, and exams."""
    _enable_google_oauth(monkeypatch, allowed_emails="user1@gmail.com,user2@gmail.com")
    sample_q = load_questions_data()[0]
    qid = str(sample_q["id"])
    wrong_opt = next(
        str(o["id"]) for o in sample_q["options"] if str(o["id"]) != str(sample_q["correct_option_id"])
    )

    with TestClient(app, base_url="https://testserver") as client1, TestClient(app, base_url="https://testserver") as client2:
        # User 1 logs in
        _login_user_via_mock_oauth(
            client1,
            monkeypatch,
            sub="user1-sub",
            email="user1@gmail.com",
            name="Elektryk Pierwszy",
        )
        # User 2 logs in
        _login_user_via_mock_oauth(
            client2,
            monkeypatch,
            sub="user2-sub",
            email="user2@gmail.com",
            name="Elektryk Drugi",
        )

        # User 1 records learn answer (wrong), bookmark, and position
        r1_ans = client1.post(
            "/api/session/learn-answer",
            json={"questionId": qid, "selectedOption": wrong_opt},
        )
        assert r1_ans.status_code == 200
        assert r1_ans.json()["session_id"] == "google:user1-sub"
        assert r1_ans.json()["session_name"] == "Elektryk Pierwszy"

        r1_bm = client1.post(f"/api/session/bookmarks/{qid}/toggle")
        assert r1_bm.status_code == 200
        assert r1_bm.json()["bookmarks"] == [qid]

        r1_pos = client1.put(
            "/api/session/learn-position",
            json={"scope": "E", "currentIndex": 5, "currentQuestionId": qid},
        )
        assert r1_pos.status_code == 200

        # User 2 checks their own session -> MUST be completely empty and isolated!
        s2 = client2.get("/api/session").json()
        assert s2["session_id"] == "google:user2-sub"
        assert s2["session_name"] == "Elektryk Drugi"
        assert s2["is_empty"] is True
        assert s2["stats"]["totalAnswered"] == 0
        assert s2["mistakes"] == {}
        assert s2["bookmarks"] == []
        assert s2["learn_state"]["currentIndex"] == 0
        assert s2["learn_state"]["answeredMap"] == {}

        # User 2 completes an exam -> User 1's exam_history remains empty
        issue_exam_record(client2, "u2-exam-1", [sample_q["id"]], scope="D")
        r2_comp = client2.post(
            "/api/session/exams/complete",
            json={
                "examId": "u2-exam-1",
                "scope": "D",
                "questions": [sample_q],
                "userAnswers": {qid: str(sample_q["correct_option_id"])},
            },
        )
        assert r2_comp.status_code == 200
        assert len(r2_comp.json()["exam_history"]) == 1

        s1_check = client1.get("/api/session").json()
        assert s1_check["exam_history"] == []
        assert s1_check["stats"]["totalAnswered"] == 1
        assert qid in s1_check["mistakes"]
        assert s1_check["bookmarks"] == [qid]

        # User 1 logs out -> cookie cleared, /api/auth/me unauthenticated, /api/session returns 401, replay fails
        captured_cookie = client1.cookies.get(auth.SESSION_COOKIE_NAME)
        assert captured_cookie
        logout_resp = client1.post("/api/auth/logout")
        assert logout_resp.status_code == 200
        assert logout_resp.json()["authenticated"] is False

        me_after = client1.get("/api/auth/me").json()
        assert me_after["authenticated"] is False
        assert me_after["user"] is None

        sess_after = client1.get("/api/session")
        assert sess_after.status_code == 401

        with TestClient(app, base_url="https://testserver") as replay_client:
            replay_client.cookies.set(auth.SESSION_COOKIE_NAME, captured_cookie)
            assert replay_client.get("/api/session").status_code == 401
            assert replay_client.get("/api/auth/me").json()["authenticated"] is False

        # User 2 remains logged in and unaffected
        assert client2.get("/api/session").status_code == 200


def test_session_secret_persists_to_file_across_calls(isolated_env: Path):
    """When SESSION_SECRET is unset, backend/auth.py creates and reuses data/.session_secret."""
    secret_file = isolated_env.parent / ".session_secret"
    assert not secret_file.exists()

    s1 = auth.get_session_secret()
    assert len(s1) >= 32
    assert secret_file.exists()

    s2 = auth.get_session_secret()
    assert s1 == s2


# ============================================================================
# 5. Admin Panel API (ADMIN_EMAILS, Stats Aggregation, Reset & Delete)
# ============================================================================


def test_admin_endpoints_enforce_auth_and_admin_role(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Unauthenticated gets 401; regular Google user gets 403; ADMIN_EMAILS gets full access."""
    _enable_google_oauth(monkeypatch, allowed_emails="student@gmail.com")
    monkeypatch.setenv("ADMIN_EMAILS", "BossAdmin@gmail.com")

    # 1) Unauthenticated access is always 401
    with TestClient(app, base_url="https://testserver") as anon_client:
        assert anon_client.get("/api/admin/users").status_code == 401
        assert anon_client.post("/api/admin/users/google:1/reset").status_code == 401
        assert anon_client.delete("/api/admin/users/google:1").status_code == 401

    # 2) Regular user logs in -> is_admin=False -> 403 on all /api/admin/* endpoints
    with TestClient(app, base_url="https://testserver") as regular_client:
        _login_user_via_mock_oauth(
            regular_client,
            monkeypatch,
            sub="regular-sub",
            email="student@gmail.com",
            name="Zwykły Uczeń",
        )
        me_reg = regular_client.get("/api/auth/me").json()
        assert me_reg["user"]["is_admin"] is False
        assert regular_client.get("/api/admin/users").status_code == 403
        assert regular_client.post("/api/admin/users/google:regular-sub/reset").status_code == 403
        assert regular_client.delete("/api/admin/users/google:regular-sub").status_code == 403

    # 3) Admin logs in -> is_admin=True -> 200 on /api/admin/users
    with TestClient(app, base_url="https://testserver") as admin_client:
        _login_user_via_mock_oauth(
            admin_client,
            monkeypatch,
            sub="admin-sub",
            email="bossadmin@gmail.com",
            name="Główny Admin",
        )
        me_admin = admin_client.get("/api/auth/me").json()
        assert me_admin["user"]["is_admin"] is True
        resp = admin_client.get("/api/admin/users")
        assert resp.status_code == 200
        payload = resp.json()
        assert payload["summary"]["total_users"] == 2
        assert payload["summary"]["total_logins"] == 2
        assert any(u["email"] == "bossadmin@gmail.com" and u["is_admin"] is True for u in payload["users"])
        assert any(u["email"] == "student@gmail.com" and u["is_admin"] is False for u in payload["users"])


def test_admin_stats_reset_delete_and_allowed_emails_bypass(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify login_count tracking, progress aggregation, user reset/delete, and session revocation."""
    _enable_google_oauth(monkeypatch, allowed_emails="user1@gmail.com")
    monkeypatch.setenv("ADMIN_EMAILS", "admin.owner@gmail.com")

    questions = load_questions_data()
    sample_q = questions[0]
    qid = str(sample_q["id"])
    wrong_opt = next(o["id"] for o in sample_q["options"] if str(o["id"]) != str(sample_q["correct_option_id"]))

    with TestClient(app, base_url="https://testserver") as admin_client, TestClient(app, base_url="https://testserver") as user_client:
        # Admin can log in even when not explicitly repeated in ALLOWED_EMAILS
        _login_user_via_mock_oauth(
            admin_client,
            monkeypatch,
            sub="adm-1",
            email="admin.owner@gmail.com",
            name="Admin Właściciel",
        )

        # User logs in twice -> login_count becomes 2
        _login_user_via_mock_oauth(
            user_client,
            monkeypatch,
            sub="usr-1",
            email="user1@gmail.com",
            name="Kursant Jeden",
        )
        _login_user_via_mock_oauth(
            user_client,
            monkeypatch,
            sub="usr-1",
            email="user1@gmail.com",
            name="Kursant Jeden",
        )

        # User answers 1 wrong question and completes 1 exam
        assert user_client.post(
            "/api/session/learn-answer",
            json={"questionId": qid, "selectedOption": wrong_opt},
        ).status_code == 200
        issue_exam_record(user_client, "adm-check-1", [sample_q["id"]], scope="E")
        assert user_client.post(
            "/api/session/exams/complete",
            json={
                "examId": "adm-check-1",
                "scope": "E",
                "questions": [sample_q],
                "userAnswers": {qid: str(sample_q["correct_option_id"])},
            },
        ).status_code == 200

        dash = admin_client.get("/api/admin/users").json()
        assert dash["summary"]["total_users"] == 2
        assert dash["summary"]["active_last_24h"] == 2
        assert dash["summary"]["total_logins"] == 3
        assert dash["summary"]["total_questions_answered"] == 2
        assert dash["summary"]["total_exams_completed"] == 1

        u1_row = next(u for u in dash["users"] if u["id"] == "google:usr-1")
        assert u1_row["login_count"] == 2
        assert u1_row["total_answered"] == 2
        assert u1_row["total_correct"] == 1
        assert u1_row["exams_attempted"] == 1
        assert u1_row["mistakes_count"] == 1

        # Admin cannot delete self (400)
        self_del = admin_client.delete("/api/admin/users/google:adm-1")
        assert self_del.status_code == 400

        # Admin resets user progress -> account kept, stats cleared
        reset_resp = admin_client.post("/api/admin/users/google:usr-1/reset")
        assert reset_resp.status_code == 200
        assert reset_resp.json()["reset"] is True

        dash_after_reset = admin_client.get("/api/admin/users").json()
        u1_after_reset = next(u for u in dash_after_reset["users"] if u["id"] == "google:usr-1")
        assert u1_after_reset["total_answered"] == 0
        assert u1_after_reset["exams_attempted"] == 0
        assert u1_after_reset["mistakes_count"] == 0

        # Admin deletes user -> user removed AND their active session cookie is immediately invalidated (401)
        del_resp = admin_client.delete("/api/admin/users/google:usr-1")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted"] is True

        dash_after_del = admin_client.get("/api/admin/users").json()
        assert dash_after_del["summary"]["total_users"] == 1
        assert all(u["id"] != "google:usr-1" for u in dash_after_del["users"])

        # Deleted user's next request fails immediately with 401
        assert user_client.get("/api/session").status_code == 401
        assert admin_client.delete("/api/admin/users/google:usr-1").status_code == 404


# ============================================================================
# 6. Public Landing Demo Endpoint (/api/demo)
# ============================================================================


def test_demo_endpoint_works_unauthenticated_and_without_db_writes(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
):
    """GET /api/demo remains accessible without login even when AUTH_REQUIRED=true and writes nothing to SQLite."""
    _enable_google_oauth(monkeypatch)

    with TestClient(app, base_url="https://testserver") as client:
        # Must work without session cookie when auth_required=True
        resp = client.get("/api/demo?count=5")
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 5
        assert data["total_bank_questions"] == 104
        assert data["total_categories"] == 9
        assert len(data["questions"]) == 5

        ids = [str(q["id"]) for q in data["questions"]]
        categories = {q["category"] for q in data["questions"]}
        assert len(ids) == len(set(ids))
        assert len(categories) >= 4

        # Validation on count bounds (3..8)
        assert client.get("/api/demo?count=2").status_code == 422
        assert client.get("/api/demo?count=9").status_code == 422

        # Must NOT create any user records or modify default session
        users_data = database.list_users_with_stats()
        assert users_data["summary"]["total_users"] == 0
        default_sess = database.get_session()
        assert default_sess["is_empty"] is True
