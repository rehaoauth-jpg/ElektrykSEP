"""
Comprehensive persistence tests for the server-side SQLite session ("default")
stored via backend/database.py and exposed through /api/session endpoints.
All tests run against an isolated temporary SQLite database (PROGRESS_DB_PATH).
"""

from contextlib import contextmanager
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from backend import auth, database
from backend.main import app, load_questions_data
from tests._exam_helpers import issue_exam_record


@contextmanager
def _csrf_client():
    with TestClient(app, base_url="https://testserver") as c:
        c.get("/api/auth/me")
        csrf_tok = c.cookies.get(auth.CSRF_COOKIE_NAME)
        assert csrf_tok
        c.headers[auth.CSRF_HEADER_NAME] = csrf_tok
        yield c


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point PROGRESS_DB_PATH to an isolated temporary SQLite file with explicit local guest mode."""
    db_path = tmp_path / "test_progress.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    database.init_db()
    return db_path


def _sample_questions(count: int = 5) -> List[Dict[str, Any]]:
    questions = load_questions_data()
    assert len(questions) >= count
    return questions[:count]


# ============================================================================
# 1. Isolated SQLite Initialization & GET /api/session
# ============================================================================

def test_sqlite_isolated_db_and_initial_session(isolated_db: Path):
    """Verify isolated DB creation (WAL mode) and default empty session payload."""
    assert isolated_db.exists()

    conn = sqlite3.connect(str(isolated_db))
    try:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"
    finally:
        conn.close()

    with _csrf_client() as client:
        resp = client.get("/api/session")
        assert resp.status_code == 200
        data = resp.json()

    assert data["session_id"] == "default"
    assert data["session_name"] == "Sesja główna"
    assert data["is_empty"] is True
    assert data["updated_at"]
    assert data["theme"] is None
    assert data["active_exam"] is None
    assert data["exam_history"] == []
    assert data["bookmarks"] == []
    assert data["mistakes"] == {}
    assert data["stats"] == {
        "totalAnswered": 0,
        "totalCorrect": 0,
        "examsAttempted": 0,
        "examsPassed": 0,
        "categories": {},
    }
    assert data["learn_state"] == {
        "scope": "ALL",
        "category": "ALL",
        "currentIndex": 0,
        "currentQuestionId": None,
        "answeredMap": {},
    }


# ============================================================================
# 2. Learn Mode Position & Answer Persistence
# ============================================================================

def test_learn_position_and_validation(isolated_db: Path):
    """Verify PUT /api/session/learn-position persists filters and validates input."""
    with _csrf_client() as client_device_a:
        resp = client_device_a.put(
            "/api/session/learn-position",
            json={
                "scope": "e",
                "category": "Wyłączniki RCD",
                "currentIndex": 4,
                "currentQuestionId": 42,
            },
        )
        assert resp.status_code == 200
        state = resp.json()
        assert state["learn_state"]["scope"] == "E"
        assert state["learn_state"]["category"] == "Wyłączniki RCD"
        assert state["learn_state"]["currentIndex"] == 4
        assert state["learn_state"]["currentQuestionId"] == "42"

        # Validation: invalid scope -> 400
        bad_scope = client_device_a.put(
            "/api/session/learn-position",
            json={"scope": "XYZ"},
        )
        assert bad_scope.status_code == 400

        # Validation: negative index -> 422
        bad_idx = client_device_a.put(
            "/api/session/learn-position",
            json={"currentIndex": -1},
        )
        assert bad_idx.status_code == 422

    # Read from separate TestClient (simulating another browser/device)
    with _csrf_client() as client_device_b:
        resumed = client_device_b.get("/api/session").json()
        assert resumed["learn_state"]["scope"] == "E"
        assert resumed["learn_state"]["category"] == "Wyłączniki RCD"
        assert resumed["learn_state"]["currentIndex"] == 4
        assert resumed["learn_state"]["currentQuestionId"] == "42"


def test_learn_answer_updates_answered_map_stats_and_mistakes(isolated_db: Path):
    """Verify POST /api/session/learn-answer records outcomes, stats, and mistakes."""
    questions = _sample_questions(2)
    q_ok = questions[0]
    q_err = questions[1]

    correct_opt = str(q_ok["correct_option_id"])
    wrong_opt = next(
        str(opt["id"]) for opt in q_err["options"]
        if str(opt["id"]) != str(q_err["correct_option_id"])
    )

    with _csrf_client() as client:
        # 1) Correct answer (let backend verify correctness from questions.json)
        r1 = client.post(
            "/api/session/learn-answer",
            json={"questionId": q_ok["id"], "selectedOption": correct_opt},
        )
        assert r1.status_code == 200
        s1 = r1.json()
        assert s1["is_empty"] is False
        assert s1["stats"]["totalAnswered"] == 1
        assert s1["stats"]["totalCorrect"] == 1
        assert s1["stats"]["categories"][q_ok["category"]] == {"answered": 1, "correct": 1}
        assert s1["mistakes"] == {}
        assert s1["learn_state"]["answeredMap"][str(q_ok["id"])]["isCorrect"] is True
        assert s1["learn_state"]["answeredMap"][str(q_ok["id"])]["selectedOption"] == correct_opt

        # 2) Wrong answer -> should increment stats and add mistake
        r2 = client.post(
            "/api/session/learn-answer",
            json={"questionId": q_err["id"], "selectedOption": wrong_opt},
        )
        assert r2.status_code == 200
        s2 = r2.json()
        assert s2["stats"]["totalAnswered"] == 2
        assert s2["stats"]["totalCorrect"] == 1
        assert str(q_err["id"]) in s2["mistakes"]
        assert s2["mistakes"][str(q_err["id"])]["count"] == 1
        assert s2["mistakes"][str(q_err["id"])]["mastered"] is False
        assert s2["learn_state"]["answeredMap"][str(q_err["id"])]["isCorrect"] is False


# ============================================================================
# 3. Mistakes & Bookmarks Across Devices (Separate TestClients)
# ============================================================================

def test_mistakes_and_bookmarks_persist_across_clients(isolated_db: Path):
    """Simulate Device A mutating mistakes/bookmarks and Device B reading & modifying them."""
    with _csrf_client() as device_a:
        # Single mistake add (twice to check count increment)
        r = device_a.post("/api/session/mistakes/10")
        assert r.status_code == 200
        assert r.json()["mistakes"]["10"]["count"] == 1

        r = device_a.post("/api/session/mistakes/10")
        assert r.status_code == 200
        assert r.json()["mistakes"]["10"]["count"] == 2

        # Batch mistakes add
        r_batch = device_a.post(
            "/api/session/mistakes/batch",
            json={"question_ids": ["11", "12", 10]},
        )
        assert r_batch.status_code == 200
        mistakes = r_batch.json()["mistakes"]
        assert mistakes["10"]["count"] == 3
        assert mistakes["11"]["count"] == 1
        assert mistakes["12"]["count"] == 1

        # Toggle bookmarks on Device A
        b1 = device_a.post("/api/session/bookmarks/5/toggle")
        assert b1.status_code == 200
        assert b1.json()["bookmarked"] is True
        assert b1.json()["bookmarks"] == ["5"]

        b2 = device_a.post("/api/session/bookmarks/12/toggle")
        assert b2.status_code == 200
        assert b2.json()["bookmarked"] is True
        assert b2.json()["bookmarks"] == ["5", "12"]

    # New TestClient instance simulating Device B
    with _csrf_client() as device_b:
        state_b = device_b.get("/api/session").json()
        assert state_b["is_empty"] is False
        assert set(state_b["mistakes"].keys()) == {"10", "11", "12"}
        assert state_b["bookmarks"] == ["5", "12"]

        # Toggle bookmark 5 off from Device B
        b_off = device_b.post("/api/session/bookmarks/5/toggle")
        assert b_off.status_code == 200
        assert b_off.json()["bookmarked"] is False
        assert b_off.json()["bookmarks"] == ["12"]

        # Delete single mistake 11
        del_one = device_b.delete("/api/session/mistakes/11")
        assert del_one.status_code == 200
        assert "11" not in del_one.json()["mistakes"]
        assert set(del_one.json()["mistakes"].keys()) == {"10", "12"}

        # Delete all mistakes
        del_all = device_b.delete("/api/session/mistakes")
        assert del_all.status_code == 200
        assert del_all.json()["mistakes"] == {}


# ============================================================================
# 4. Active Exam Persistence & Exam Completion Across Devices
# ============================================================================

def test_active_exam_resume_and_complete_across_devices(isolated_db: Path):
    """Save active exam on Device A, resume on Device B, complete and verify exam_history & stats."""
    questions = _sample_questions(5)

    # Build answers: 4 correct (80% -> PASSED), 1 wrong
    user_answers: Dict[str, str] = {}
    for idx, q in enumerate(questions):
        qid = str(q["id"])
        correct_id = str(q["correct_option_id"])
        if idx < 4:
            user_answers[qid] = correct_id
        else:
            wrong_id = next(str(o["id"]) for o in q["options"] if str(o["id"]) != correct_id)
            user_answers[qid] = wrong_id

    active_payload = {
        "examId": "exam-cross-device-1",
        "scope": "E",
        "questions": questions,
        "currentIndex": 2,
        "userAnswers": {str(questions[0]["id"]): user_answers[str(questions[0]["id"])]},
        "flagged": [str(questions[2]["id"])],
        "durationSeconds": 1200,
        "remainingSeconds": 875,
        "startedAt": "2026-12-05T20:00:00+00:00",
    }

    # Device A starts and saves an in-progress exam
    with _csrf_client() as device_a:
        issue_exam_record(device_a, "exam-cross-device-1", [q["id"] for q in questions], scope="E")
        put_resp = device_a.put("/api/session/active-exam", json={"active_exam": active_payload})
        assert put_resp.status_code == 200
        state_a = put_resp.json()
        assert state_a["active_exam"] is not None
        assert state_a["active_exam"]["examId"] == "exam-cross-device-1"
        assert state_a["active_exam"]["remainingSeconds"] == 875
        assert state_a["is_empty"] is False

    # Device B loads session and sees unfinished exam, updates progress via POST (sendBeacon compat)
    with _csrf_client() as device_b:
        session_b = device_b.get("/api/session").json()
        assert session_b["active_exam"] is not None
        assert session_b["active_exam"]["currentIndex"] == 2
        assert session_b["active_exam"]["flagged"] == [str(questions[2]["id"])]

        updated_payload = dict(session_b["active_exam"])
        updated_payload["currentIndex"] = 4
        updated_payload["remainingSeconds"] = 720
        updated_payload["userAnswers"] = user_answers

        beacon_resp = device_b.post("/api/session/active-exam", json=updated_payload)
        assert beacon_resp.status_code == 200
        assert beacon_resp.json()["active_exam"]["remainingSeconds"] == 720

        # Complete the exam
        complete_resp = device_b.post(
            "/api/session/exams/complete",
            json={
                "examId": "exam-cross-device-1",
                "scope": "E",
                "questions": questions,
                "userAnswers": user_answers,
                "durationSeconds": 1200,
                "remainingSeconds": 720,
                "startedAt": "2026-12-05T20:00:00+00:00",
            },
        )
        assert complete_resp.status_code == 200
        completed = complete_resp.json()

        # active_exam cleared
        assert completed["active_exam"] is None

        # exam_history updated
        assert len(completed["exam_history"]) == 1
        entry = completed["exam_history"][0]
        assert entry["id"] == "exam-cross-device-1"
        assert entry["scope"] == "E"
        assert entry["score"] == 4
        assert entry["total"] == 5
        assert entry["percent"] == 80
        assert entry["passed"] is True
        # Time is computed from the server's issue time, capped at the exam limit (client values are ignored).
        assert 0 <= entry["timeSpentSeconds"] <= 1200
        assert entry["userAnswers"] == user_answers
        assert len(entry["questions"]) == 5

        # stats updated
        assert completed["stats"]["examsAttempted"] == 1
        assert completed["stats"]["examsPassed"] == 1
        assert completed["stats"]["totalAnswered"] == 5
        assert completed["stats"]["totalCorrect"] == 4

        # wrong question added to mistakes
        wrong_qid = str(questions[4]["id"])
        assert wrong_qid in completed["mistakes"]
        assert completed["mistakes"][wrong_qid]["count"] == 1


def test_active_exam_clear_and_invalid_complete_scope(isolated_db: Path):
    """Verify active_exam can be explicitly cleared and invalid complete payloads return 422/400."""
    with _csrf_client() as client:
        issue_exam_record(client, "temp", ["1"])
        r_set = client.put(
            "/api/session/active-exam",
            json={"examId": "temp", "scope": "ALL", "questions": [{"id": "1"}]},
        )
        assert r_set.status_code == 200
        assert r_set.json()["active_exam"]["examId"] == "temp"

        r_clear = client.put("/api/session/active-exam", json={"active_exam": None})
        assert r_clear.status_code == 200
        assert r_clear.json()["active_exam"] is None

        r_bad = client.post(
            "/api/session/exams/complete",
            json={"scope": "INVALID", "questions": [], "userAnswers": {}},
        )
        assert r_bad.status_code == 422

        r_bad_scope = client.post(
            "/api/session/exams/complete",
            json={"scope": "INVALID", "questions": [{"id": "1"}], "userAnswers": {}},
        )
        assert r_bad_scope.status_code == 400


# ============================================================================
# 5. One-Time Migration Import (POST /api/session/import)
# ============================================================================

def test_session_import_only_when_empty(isolated_db: Path):
    """Verify POST /api/session/import migrates localStorage once and does not overwrite non-empty DB."""
    migration_payload = {
        "stats": {
            "totalAnswered": 12,
            "totalCorrect": 10,
            "examsAttempted": 1,
            "examsPassed": 1,
            "categories": {"Wyłączniki RCD": {"answered": 12, "correct": 10}},
        },
        "mistakes": {
            "15": {"count": 2, "date": "2026-12-01T10:00:00Z", "mastered": False},
        },
        "bookmarks": ["1", "2", "15"],
        "theme": "dark",
    }

    with _csrf_client() as client:
        # First import on empty DB succeeds
        resp1 = client.post("/api/session/import", json=migration_payload)
        assert resp1.status_code == 200
        data1 = resp1.json()
        assert data1["imported"] is True
        assert data1["is_empty"] is False
        assert data1["stats"]["totalAnswered"] == 12
        assert data1["stats"]["totalCorrect"] == 10
        assert "15" in data1["mistakes"]
        assert data1["bookmarks"] == ["1", "2", "15"]
        assert data1["theme"] == "dark"

        # Second import on non-empty DB must NOT overwrite server data
        overwrite_attempt = {
            "stats": {"totalAnswered": 999, "totalCorrect": 999, "examsAttempted": 9, "examsPassed": 9, "categories": {}},
            "bookmarks": ["99"],
            "theme": "light",
        }
        resp2 = client.post("/api/session/import", json=overwrite_attempt)
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["imported"] is False
        assert data2["stats"]["totalAnswered"] == 12
        assert data2["bookmarks"] == ["1", "2", "15"]
        assert data2["theme"] == "dark"


# ============================================================================
# 6. Theme, Stats Reset & History Clearing
# ============================================================================

def test_theme_stats_reset_and_history_clear(isolated_db: Path):
    """Verify PUT /api/session/theme, DELETE /api/session/stats, and DELETE /api/session/exam-history."""
    questions = _sample_questions(2)
    answers = {str(q["id"]): str(q["correct_option_id"]) for q in questions}

    with _csrf_client() as client:
        # Theme update and validation
        t1 = client.put("/api/session/theme", json={"theme": "dark"})
        assert t1.status_code == 200
        assert t1.json()["theme"] == "dark"

        t_bad = client.put("/api/session/theme", json={"theme": "neon"})
        assert t_bad.status_code == 400

        # Complete two exams
        for i in range(2):
            issue_exam_record(client, f"exam-reset-{i}", [q["id"] for q in questions])
            c_resp = client.post(
                "/api/session/exams/complete",
                json={
                    "examId": f"exam-reset-{i}",
                    "scope": "ALL",
                    "questions": questions,
                    "userAnswers": answers,
                    "durationSeconds": 1200,
                    "remainingSeconds": 1000,
                },
            )
            assert c_resp.status_code == 200

        # Reset stats WITHOUT clearing history
        r_stats_only = client.delete("/api/session/stats?include_history=false")
        assert r_stats_only.status_code == 200
        s_after = r_stats_only.json()
        assert s_after["stats"] == {
            "totalAnswered": 0,
            "totalCorrect": 0,
            "examsAttempted": 0,
            "examsPassed": 0,
            "categories": {},
        }
        assert len(s_after["exam_history"]) == 2
        assert s_after["theme"] == "dark"

        # Clear exam history explicitly
        r_hist_clear = client.delete("/api/session/exam-history")
        assert r_hist_clear.status_code == 200
        assert r_hist_clear.json()["exam_history"] == []

        # Complete another exam and reset with include_history=true
        issue_exam_record(client, "exam-reset-final", [q["id"] for q in questions], scope="D")
        client.post(
            "/api/session/exams/complete",
            json={
                "examId": "exam-reset-final",
                "scope": "D",
                "questions": questions,
                "userAnswers": answers,
            },
        )
        r_both = client.delete("/api/session/stats?include_history=true")
        assert r_both.status_code == 200
        assert r_both.json()["stats"]["examsAttempted"] == 0
        assert r_both.json()["exam_history"] == []
