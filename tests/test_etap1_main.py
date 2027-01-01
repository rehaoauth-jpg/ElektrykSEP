"""Regression tests for Etap 1 main.py hardening (#1, #2, #3, #4, #7, #8, #9)."""

from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from backend import auth, database
import backend.main as main_module
from backend.main import app, load_questions_data
from tests._exam_helpers import issue_exam_record


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "etap1_main.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    for var in (
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "SESSION_SECRET",
        "REQUIRE_SESSION_SECRET",
        "ALLOWED_EMAILS",
        "ADMIN_EMAILS",
    ):
        monkeypatch.delenv(var, raising=False)
    auth.clear_session_secret_cache()
    database.init_db()
    return db_path


def _with_csrf(c: TestClient) -> TestClient:
    c.get("/api/auth/me")
    csrf_tok = c.cookies.get(auth.CSRF_COOKIE_NAME)
    assert csrf_tok
    c.headers[auth.CSRF_HEADER_NAME] = csrf_tok
    return c


def _login_oauth(
    c: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    *,
    sub: str,
    email: str,
    name: str,
) -> None:
    login_resp = c.get("/api/auth/google/login", follow_redirects=False)
    assert login_resp.status_code == 302
    state = parse_qs(urlparse(login_resp.headers["location"]).query)["state"][0]

    class FakeResp:
        def __init__(self, payload: Dict[str, Any]):
            self.status_code = 200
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
            return FakeResp({"access_token": "tok", "token_type": "Bearer"})

        async def get(self, url: str, headers: Dict[str, str] = None, **kwargs):
            return FakeResp(
                {
                    "sub": sub,
                    "email": email,
                    "email_verified": True,
                    "name": name,
                    "picture": "https://lh3.googleusercontent.com/a/default-user",
                }
            )

    monkeypatch.setattr(auth.httpx, "AsyncClient", FakeAsyncClient)
    cb = c.get(f"/api/auth/google/callback?code=c-{sub}&state={state}", follow_redirects=False)
    assert cb.status_code == 302
    csrf_tok = c.cookies.get(auth.CSRF_COOKIE_NAME)
    assert csrf_tok
    c.headers[auth.CSRF_HEADER_NAME] = csrf_tok


# ============================================================================
# #1 & #9: Admin endpoints reject whitespace user_id & use atomic reset
# ============================================================================


def test_admin_endpoints_reject_whitespace_user_id(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("SESSION_SECRET", "unit-test-super-secret-key-at-least-32-bytes")
    monkeypatch.setenv("ALLOWED_EMAILS", "admin@example.com,user@example.com")
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")

    with TestClient(app, base_url="https://testserver") as admin_c, TestClient(app, base_url="https://testserver") as user_c:
        _login_oauth(admin_c, monkeypatch, sub="adm-1", email="admin@example.com", name="Admin")
        _login_oauth(user_c, monkeypatch, sub="usr-1", email="user@example.com", name="User")

        # Self-delete with padded whitespace must be rejected with 400 (not 404 or deleted)
        assert admin_c.delete("/api/admin/users/%20google:adm-1%20").status_code == 400
        assert admin_c.delete("/api/admin/users/%20").status_code == 400

        # Target delete/reset with leading/trailing whitespace must be rejected with 400
        assert admin_c.delete("/api/admin/users/%20google:usr-1").status_code == 400
        assert admin_c.post("/api/admin/users/google:usr-1%20/reset").status_code == 400
        assert admin_c.post("/api/admin/users/%20/reset").status_code == 400

        # User must still exist and remain unaffected
        dash = admin_c.get("/api/admin/users").json()
        assert {u["id"] for u in dash["users"]} == {"google:adm-1", "google:usr-1"}


def test_admin_reset_uses_atomic_reset_existing_user_session_when_available(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("AUTH_REQUIRED", "true")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("SESSION_SECRET", "unit-test-super-secret-key-at-least-32-bytes")
    monkeypatch.setenv("ADMIN_EMAILS", "admin@example.com")

    calls: List[str] = []

    def fake_atomic_reset(user_id: str):
        calls.append(user_id)
        if user_id == "google:missing":
            return None
        return {"session_id": user_id, "is_empty": True}

    monkeypatch.setattr(database, "reset_existing_user_session", fake_atomic_reset, raising=False)

    with TestClient(app, base_url="https://testserver") as admin_c:
        _login_oauth(admin_c, monkeypatch, sub="adm-1", email="admin@example.com", name="Admin")

        r_404 = admin_c.post("/api/admin/users/google:missing/reset")
        assert r_404.status_code == 404
        r_200 = admin_c.post("/api/admin/users/google:adm-1/reset")
        assert r_200.status_code == 200
        assert r_200.json() == {"status": "ok", "user_id": "google:adm-1", "reset": True}
        assert calls == ["google:missing", "google:adm-1"]


# ============================================================================
# #2: Learn endpoints bounded parsing, category validation, and option check
# ============================================================================


def test_learn_position_bounds_and_category_validation(isolated_db: Path):
    questions = load_questions_data()
    real_cat = questions[0]["category"]

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)

        # >16 KB body -> 413
        oversized = {"scope": "ALL", "category": "A" * (17 * 1024)}
        assert c.put("/api/session/learn-position", json=oversized).status_code == 413

        # Unknown category -> 400; empty/whitespace category -> 422 (LearnPositionUpdate min_length=1 after strip)
        assert c.put("/api/session/learn-position", json={"category": "Nieznana Kategoria"}).status_code == 400
        assert c.put("/api/session/learn-position", json={"category": "   "}).status_code == 422

        # Case-insensitive "all" normalizes to "ALL"
        r_all = c.put("/api/session/learn-position", json={"scope": "e", "category": "all", "currentIndex": 1})
        assert r_all.status_code == 200
        assert r_all.json()["learn_state"]["category"] == "ALL"

        # Case-insensitive known category normalizes to canonical name
        r_cat = c.put(
            "/api/session/learn-position",
            json={"scope": "ALL", "category": real_cat.lower(), "currentIndex": 2},
        )
        assert r_cat.status_code == 200
        assert r_cat.json()["learn_state"]["category"] == real_cat


def test_learn_answer_bounds_and_option_id_validation(isolated_db: Path):
    q = load_questions_data()[0]
    qid = q["id"]
    correct_id = str(q["correct_option_id"])

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)

        # >16 KB body -> 413
        assert (
            c.post(
                "/api/session/learn-answer",
                json={"questionId": qid, "selectedOption": "A" * (17 * 1024)},
            ).status_code
            == 413
        )

        # Invalid or blank selectedOption -> 422
        assert (
            c.post(
                "/api/session/learn-answer",
                json={"questionId": qid, "selectedOption": "Z"},
            ).status_code
            == 422
        )
        assert (
            c.post(
                "/api/session/learn-answer",
                json={"questionId": qid, "selectedOption": "   "},
            ).status_code
            == 422
        )

        # Trimmed option ID is validated and persisted without surrounding whitespace
        r_ok = c.post(
            "/api/session/learn-answer",
            json={"questionId": qid, "selectedOption": f"  {correct_id}  "},
        )
        assert r_ok.status_code == 200
        entry = r_ok.json()["learn_state"]["answeredMap"][str(qid)]
        assert entry["selectedOption"] == correct_id
        assert entry["isCorrect"] is True


# ============================================================================
# #3: Exam endpoints reject empty questions and duplicate question IDs
# ============================================================================


def test_exam_endpoints_reject_empty_and_duplicate_questions(isolated_db: Path):
    q1 = load_questions_data()[0]
    qid1 = str(q1["id"])
    opt1 = str(q1["correct_option_id"])

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)

        # Empty questions rejected across complete, active-exam, and import
        assert (
            c.post(
                "/api/session/exams/complete",
                json={"scope": "ALL", "questions": [], "userAnswers": {}},
            ).status_code
            == 422
        )
        assert (
            c.put(
                "/api/session/active-exam",
                json={"active_exam": {"scope": "ALL", "questions": []}},
            ).status_code
            == 422
        )
        assert (
            c.post(
                "/api/session/import",
                json={"active_exam": {"scope": "ALL", "questions": []}},
            ).status_code
            == 422
        )

        # Duplicate question IDs rejected across complete, active-exam, and import
        dup_questions = [{"id": q1["id"]}, {"id": f" {qid1} "}]
        assert (
            c.post(
                "/api/session/exams/complete",
                json={"scope": "ALL", "questions": dup_questions, "userAnswers": {qid1: opt1}},
            ).status_code
            == 422
        )
        assert (
            c.put(
                "/api/session/active-exam",
                json={"active_exam": {"scope": "ALL", "questions": dup_questions}},
            ).status_code
            == 422
        )
        assert (
            c.post(
                "/api/session/import",
                json={"active_exam": {"scope": "ALL", "questions": dup_questions}},
            ).status_code
            == 422
        )


# ============================================================================
# #4: Fail-fast REQUIRE_SESSION_SECRET in lifespan()
# ============================================================================


def test_lifespan_fails_fast_when_require_session_secret_enabled(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("REQUIRE_SESSION_SECRET", "true")

    # Missing SESSION_SECRET -> startup fails immediately
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    with pytest.raises(RuntimeError):
        with TestClient(app, base_url="https://testserver"):
            pass

    # Short SESSION_SECRET -> startup fails immediately
    monkeypatch.setenv("SESSION_SECRET", "too-short")
    with pytest.raises(RuntimeError):
        with TestClient(app, base_url="https://testserver"):
            pass

    # Valid >=32-char SESSION_SECRET -> startup succeeds
    monkeypatch.setenv("SESSION_SECRET", "a-valid-production-session-secret-32chars!")
    with TestClient(app, base_url="https://testserver") as c:
        assert c.get("/api/health").status_code == 200


# ============================================================================
# #7: put_active_exam returns 422 on ValidationError & rejects extra keys w/ null
# ============================================================================


def test_put_active_exam_422_and_extra_keys_with_null(isolated_db: Path):
    q1 = load_questions_data()[0]

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)

        # Extra top-level keys with active_exam: null must return 422
        r_null_extra = c.put(
            "/api/session/active-exam",
            json={"active_exam": None, "evilExtra": 1},
        )
        assert r_null_extra.status_code == 422

        # Extra top-level keys with valid active_exam object must return 422
        r_obj_extra = c.put(
            "/api/session/active-exam",
            json={"active_exam": {"scope": "ALL", "questions": [q1]}, "evilExtra": 1},
        )
        assert r_obj_extra.status_code == 422

        # Schema ValidationErrors return 422 (not 400)
        assert (
            c.put(
                "/api/session/active-exam",
                json={"active_exam": {"scope": "SUPER_ADMIN", "questions": [q1]}},
            ).status_code
            == 422
        )
        assert (
            c.put(
                "/api/session/active-exam",
                json={"active_exam": {"scope": "ALL", "questions": [q1], "evilExtra": 1}},
            ).status_code
            == 422
        )
        assert (
            c.put(
                "/api/session/active-exam",
                json={"active_exam": "not-an-object"},
            ).status_code
            == 422
        )

        # Valid save & valid null clear still succeed
        issue_exam_record(c, "exam-ok-1", [q1["id"]])
        r_ok = c.put(
            "/api/session/active-exam",
            json={"active_exam": {"examId": "exam-ok-1", "scope": "ALL", "questions": [q1]}},
        )
        assert r_ok.status_code == 200
        assert len(r_ok.json()["active_exam"]["questions"]) == 1

        r_clear = c.put("/api/session/active-exam", json={"active_exam": None})
        assert r_clear.status_code == 200
        assert r_clear.json()["active_exam"] is None


# ============================================================================
# #8: Search ignores JSON keys and folds Polish diacritics
# ============================================================================


def test_questions_search_ignores_json_keys_and_folds_polish_diacritics(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    sample_questions = [
        {
            "id": "901",
            "category": "Wyłączniki RCD",
            "scope": "ALL",
            "question": "Jak działa wyłącznik różnicowoprądowy w obwodzie?",
            "options": [
                {"id": "OPT_A", "text": "Reaguje na prąd upływowy do ziemi"},
                {"id": "OPT_B", "text": "Chroni wyłącznie przed zwarciem"},
            ],
            "correct_option_id": "OPT_A",
            "explanation": {
                "simple_explanation": "Chroni przed porażeniem prądem przy uszkodzeniu izolacji.",
                "why_others_wrong": "Zwarcie wymaga zabezpieczenia nadprądowego.",
                "legal_norm": "PN-HD 60364-4-41 źródło",
            },
        }
    ]
    monkeypatch.setattr(main_module, "load_questions_data", lambda: sample_questions)

    with TestClient(app, base_url="https://testserver") as c:
        # JSON keys and option/question IDs must NOT match
        for non_text_term in ("correct_option_id", "simple_explanation", "why_others_wrong", "legal_norm", "OPT_A"):
            r = c.get(f"/api/questions?search={non_text_term}")
            assert r.status_code == 200
            assert r.json() == [], f"JSON key or metadata '{non_text_term}' should not match search"

        # Polish diacritic folding across question, options, explanation, legal_norm, category
        for folded_term in ("wylacznik", "roznicowopradowy", "porazeniem", "zrodlo", "wylaczniki"):
            r = c.get(f"/api/questions?search={folded_term}")
            assert r.status_code == 200
            assert len(r.json()) == 1, f"Expected diacritic-folded match for '{folded_term}'"
