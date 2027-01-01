"""Regression tests for session hardening: logout-all, cookie Secure/HSTS policy, server-side exam validation."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend import auth
from backend.main import app
from tests.test_security_and_best_practices import _oauth_login_in_sec_test, oauth_proxy_env  # noqa: F401

HTTPS_BASE = "https://testserver"


def _csrf_headers(client: TestClient) -> dict:
    token = client.cookies.get(auth.CSRF_COOKIE_NAME)
    assert token, "CSRF cookie must be issued on /api/auth/me"
    return {auth.CSRF_HEADER_NAME: token}


def test_logout_all_requires_authentication_and_csrf(oauth_proxy_env, monkeypatch):
    with TestClient(app, base_url=HTTPS_BASE) as c:
        _oauth_login_in_sec_test(c, monkeypatch, sub="la-user-1", email="la1@example.com", name="LA One")
        c.get("/api/auth/me")
        # The login helper pins a valid CSRF header on the client; drop it to test the missing-token case.
        del c.headers[auth.CSRF_HEADER_NAME]
        assert c.post("/api/auth/logout-all").status_code == 403
        assert c.post("/api/auth/logout-all", headers={auth.CSRF_HEADER_NAME: "wrong"}).status_code == 403
        assert c.get("/api/session").status_code == 200

    with TestClient(app, base_url=HTTPS_BASE) as anon:
        anon.get("/api/auth/me")
        resp = anon.post("/api/auth/logout-all", headers=_csrf_headers(anon))
        assert resp.status_code == 401


def test_logout_all_revokes_every_device_of_the_user_only(oauth_proxy_env, monkeypatch):
    with TestClient(app, base_url=HTTPS_BASE) as phone, TestClient(app, base_url=HTTPS_BASE) as laptop, \
            TestClient(app, base_url=HTTPS_BASE) as other:
        _oauth_login_in_sec_test(phone, monkeypatch, sub="la-user-2", email="la2@example.com", name="LA Two")
        _oauth_login_in_sec_test(laptop, monkeypatch, sub="la-user-2", email="la2@example.com", name="LA Two")
        _oauth_login_in_sec_test(other, monkeypatch, sub="la-user-3", email="la3@example.com", name="LA Three")
        phone_cookie = phone.cookies.get(auth.SESSION_COOKIE_NAME)
        laptop.get("/api/auth/me")
        assert laptop.get("/api/session").status_code == 200

        resp = laptop.post("/api/auth/logout-all", headers=_csrf_headers(laptop))
        assert resp.status_code == 200
        body = resp.json()
        assert body["authenticated"] is False
        assert body["revoked"] >= 2

        # Both devices of user 2 are logged out, including the one that did not click the button.
        assert laptop.get("/api/session").status_code == 401
        attacker = TestClient(app, base_url=HTTPS_BASE)
        attacker.cookies.set(auth.SESSION_COOKIE_NAME, phone_cookie)
        assert attacker.get("/api/session").status_code == 401

        # Another user's session is untouched.
        assert other.get("/api/session").status_code == 200

    with sqlite3.connect(str(oauth_proxy_env)) as conn:
        active = conn.execute(
            "SELECT COUNT(*) FROM auth_sessions WHERE user_id = ? AND revoked_at IS NULL",
            ("google:la-user-2",),
        ).fetchone()[0]
    assert active == 0


def _csrf_set_cookie(client: TestClient) -> str:
    resp = client.get("/api/auth/me")
    assert resp.status_code == 200
    return resp.headers.get("set-cookie", "")


@pytest.fixture
def clean_cookie_env(monkeypatch):
    for var in ("FORCE_HTTPS_COOKIES", "APP_BASE_URL", "GOOGLE_REDIRECT_URI", "TRUST_PROXY_HEADERS", "TRUSTED_PROXY_IPS"):
        monkeypatch.delenv(var, raising=False)
    return monkeypatch


def test_cookie_secure_defaults_on_for_non_local_http(clean_cookie_env):
    with TestClient(app, base_url="http://example.test") as c:
        assert "Secure" in _csrf_set_cookie(c)


@pytest.mark.parametrize("base", ["http://localhost", "http://127.0.0.1:8000", "http://[::1]:8000"])
def test_cookie_secure_off_for_local_http_so_dev_login_keeps_working(clean_cookie_env, base):
    with TestClient(app, base_url=base) as c:
        assert "Secure" not in _csrf_set_cookie(c)


def test_force_https_cookies_forces_secure_even_on_localhost(clean_cookie_env):
    clean_cookie_env.setenv("FORCE_HTTPS_COOKIES", "true")
    with TestClient(app, base_url="http://localhost") as c:
        assert "Secure" in _csrf_set_cookie(c)


def test_spoofed_localhost_host_does_not_weaken_real_https_request(clean_cookie_env):
    with TestClient(app, base_url=HTTPS_BASE) as c:
        resp = c.get("/api/auth/me", headers={"Host": "localhost"})
        assert "Secure" in resp.headers.get("set-cookie", "")
        # Local hosts never get HSTS, so a spoofed localhost Host also suppresses it, but the cookie stays Secure.
        assert "Strict-Transport-Security" not in resp.headers


def test_hsts_only_on_https_and_never_for_localhost(clean_cookie_env):
    with TestClient(app, base_url=HTTPS_BASE) as c:
        hsts = c.get("/api/health").headers.get("strict-transport-security")
        assert hsts == "max-age=31536000"
        assert "includeSubDomains" not in hsts

    with TestClient(app, base_url="http://example.test") as c:
        assert "strict-transport-security" not in c.get("/api/health").headers

    with TestClient(app, base_url="https://localhost") as c:
        assert "strict-transport-security" not in c.get("/api/health").headers


# ---------------------------------------------------------------------------
# Exam validation against server-issued exams (real GET /api/exam -> PUT -> complete flow)
# ---------------------------------------------------------------------------


@pytest.fixture
def anon_exam_env(tmp_path, monkeypatch):
    from backend import database
    from backend.main import load_questions_data

    monkeypatch.setenv("PROGRESS_DB_PATH", str(tmp_path / "exam_hardening.db"))
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    database.init_db()
    questions = load_questions_data()
    assert questions
    return questions


def _anon_client():
    c = TestClient(app, base_url=HTTPS_BASE)
    c.__enter__()
    c.get("/api/auth/me")
    c.headers[auth.CSRF_HEADER_NAME] = c.cookies.get(auth.CSRF_COOKIE_NAME)
    return c


def _issue(client):
    resp = client.get("/api/exam?scope=ALL&count=3")
    assert resp.status_code == 200
    body = resp.json()
    assert body["examId"].startswith("exam-")
    return body


def _answers_for(questions, *, correct: bool):
    """Builds userAnswers from the server's answer key (served questions carry no key)."""
    from backend.main import load_questions_data

    bank = {str(q["id"]): q for q in load_questions_data()}
    out = {}
    for q in questions:
        correct_id = str(bank[str(q["id"])]["correct_option_id"]).strip()
        if correct:
            out[str(q["id"])] = correct_id
        else:
            out[str(q["id"])] = next(str(o["id"]) for o in q["options"] if str(o["id"]) != correct_id)
    return out


def test_exam_flow_uses_server_issued_id_and_server_clock(anon_exam_env):
    client = _anon_client()
    exam = _issue(client)
    exam_id = exam["examId"]
    questions = [dict(q) for q in exam["questions"]]
    for q in questions:
        assert "correct_option_id" not in q

    # Client tries to backdate the start and inflate the limit; the server overrides both.
    put = client.put("/api/session/active-exam", json={"active_exam": {
        "examId": exam_id, "scope": "ALL", "questions": questions, "userAnswers": {},
        "startedAt": "2000-01-01T00:00:00+00:00", "durationSeconds": 86400, "remainingSeconds": 86400,
    }})
    assert put.status_code == 200
    stored = put.json()["active_exam"]
    assert stored["startedAt"] != "2000-01-01T00:00:00+00:00"
    assert stored["durationSeconds"] == 1200
    assert stored["remainingSeconds"] <= 1200

    done = client.post("/api/session/exams/complete", json={
        "examId": exam_id, "scope": "ALL", "questions": questions,
        "userAnswers": _answers_for(questions, correct=True),
        "timeSpentSeconds": 86000, "startedAt": "2000-01-01T00:00:00+00:00",
    })
    assert done.status_code == 200
    entry = done.json()["exam_history"][0]
    assert entry["id"] == exam_id
    assert entry["timeSpentSeconds"] <= 1200
    assert entry["startedAt"] != "2000-01-01T00:00:00+00:00"
    assert done.json()["active_exam"] is None


def test_unissued_exam_ids_are_rejected(anon_exam_env):
    client = _anon_client()
    exam = _issue(client)
    questions = [dict(q) for q in exam["questions"]]
    answers = _answers_for(questions, correct=True)

    forged = client.post("/api/session/exams/complete", json={
        "examId": "exam-made-up-by-client", "scope": "ALL", "questions": questions, "userAnswers": answers,
    })
    assert forged.status_code == 403

    put_forged = client.put("/api/session/active-exam", json={"active_exam": {
        "examId": "exam-made-up-by-client", "scope": "ALL", "questions": questions, "userAnswers": {},
    }})
    assert put_forged.status_code == 403

    # Same issued id but a different question set is not the exam the server issued.
    other = questions[:1]
    mismatch = client.post("/api/session/exams/complete", json={
        "examId": exam["examId"], "scope": "ALL", "questions": other, "userAnswers": {},
    })
    assert mismatch.status_code == 422


def test_exam_cannot_be_completed_twice(anon_exam_env):
    client = _anon_client()
    exam = _issue(client)
    questions = [dict(q) for q in exam["questions"]]
    payload = {"examId": exam["examId"], "scope": "ALL", "questions": questions,
               "userAnswers": _answers_for(questions, correct=True)}
    assert client.post("/api/session/exams/complete", json=payload).status_code == 200
    second = client.post("/api/session/exams/complete", json=payload)
    assert second.status_code == 409
    assert len(client.get("/api/session").json()["exam_history"]) == 1

    # A stale active-exam save for a completed exam must not resurrect it.
    stale = client.put("/api/session/active-exam", json={"active_exam": {
        "examId": exam["examId"], "scope": "ALL", "questions": questions, "userAnswers": {},
    }})
    assert stale.status_code == 409
    assert client.get("/api/session").json()["active_exam"] is None


def test_resumed_exam_after_reload_still_completes(anon_exam_env):
    client = _anon_client()
    exam = _issue(client)
    questions = [dict(q) for q in exam["questions"]]
    assert client.put("/api/session/active-exam", json={"active_exam": {
        "examId": exam["examId"], "scope": "ALL", "questions": questions, "userAnswers": {},
        "currentIndex": 1, "remainingSeconds": 600,
    }}).status_code == 200

    reloaded = _anon_client()  # simulates a page reload: same cookies, new JS state
    active = reloaded.get("/api/session").json()["active_exam"]
    assert active["examId"] == exam["examId"]
    assert active["remainingSeconds"] == 600
    resumed_questions = active["questions"]
    done = reloaded.post("/api/session/exams/complete", json={
        "examId": active["examId"], "scope": "ALL", "questions": resumed_questions,
        "userAnswers": _answers_for(resumed_questions, correct=False),
    })
    assert done.status_code == 200
    assert done.json()["exam_result"]["score"] == 0


def test_learn_identical_repeat_is_counted_once(anon_exam_env, monkeypatch):
    from backend import database

    client = _anon_client()
    q = anon_exam_env[0]
    opt = str(q["options"][0]["id"]) if isinstance(q["options"][0], dict) else "A"
    body = {"questionId": str(q["id"]), "selectedOption": opt}
    for _ in range(3):
        resp = client.post("/api/session/learn-answer", json=body)
        assert resp.status_code == 200
    assert resp.json()["stats"]["totalAnswered"] == 1

    # Outside the window the same answer counts again.
    monkeypatch.setattr(database, "LEARN_REPEAT_WINDOW_SECONDS", -1)
    again = client.post("/api/session/learn-answer", json=body)
    assert again.json()["stats"]["totalAnswered"] == 2
