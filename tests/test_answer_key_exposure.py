"""
Answer-key exposure: exam and anonymous demo must not send correct_option_id or
explanation to the browser before the answer is graded on the server.
"""

from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from backend import auth, database
from backend.main import app, load_questions_data
from tests._exam_helpers import issue_exam_record

ANSWER_KEY_FIELDS = ("correct_option_id", "explanation")


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "answer_key_test.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    database.init_db()
    return db_path


def _with_csrf(c: TestClient) -> TestClient:
    c.get("/api/auth/me")
    csrf_tok = c.cookies.get(auth.CSRF_COOKIE_NAME)
    assert csrf_tok
    c.headers[auth.CSRF_HEADER_NAME] = csrf_tok
    return c


def _question_with_explanation() -> Dict[str, Any]:
    for q in load_questions_data():
        if q.get("explanation") and q.get("correct_option_id") is not None:
            return q
    raise AssertionError("questions.json has no question with an explanation")


def _option_id(q: Dict[str, Any], want_correct: bool) -> str:
    correct = str(q["correct_option_id"]).strip()
    for i, opt in enumerate(q["options"]):
        opt_id = str(opt["id"]) if isinstance(opt, dict) else chr(65 + i)
        if (opt_id == correct) == want_correct:
            return opt_id
    raise AssertionError("no matching option")


def _assert_no_answer_key(question: Dict[str, Any]) -> None:
    for field in ANSWER_KEY_FIELDS:
        assert field not in question, f"answer key field {field!r} leaked in {question.get('id')}"


# ---------------------------------------------------------------------------
# 1. Served questions are stripped
# ---------------------------------------------------------------------------


def test_exam_questions_have_no_answer_key(isolated_db: Path):
    with TestClient(app, base_url="https://testserver") as c:
        body = c.get("/api/exam?scope=ALL&count=15").json()
    assert body["questions"], "exam should return questions"
    for q in body["questions"]:
        _assert_no_answer_key(q)
        assert {"id", "category", "scope", "question", "options"} <= set(q)


def test_demo_questions_have_no_answer_key(isolated_db: Path):
    with TestClient(app, base_url="https://testserver") as c:
        body = c.get("/api/demo?count=5").json()
    assert body["questions"], "demo should return questions"
    for q in body["questions"]:
        _assert_no_answer_key(q)


def test_active_exam_is_stored_and_returned_without_answer_key(isolated_db: Path):
    real_q = _question_with_explanation()
    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        issue_exam_record(c, "ak-exam-1", [real_q["id"]])
        resp = c.put(
            "/api/session/active-exam",
            json={"active_exam": {"examId": "ak-exam-1", "scope": "ALL", "questions": [real_q], "userAnswers": {}}},
        )
        assert resp.status_code == 200
        stored = resp.json()["active_exam"]["questions"][0]
        _assert_no_answer_key(stored)
        assert stored["id"] == real_q["id"]

        session = c.get("/api/session").json()
        _assert_no_answer_key(session["active_exam"]["questions"][0])

    # The row on disk must not keep the key either.
    raw_state = database.get_session()
    _assert_no_answer_key(raw_state["active_exam"]["questions"][0])


def test_session_import_drops_unverifiable_active_exam(isolated_db: Path):
    """An active exam in an import has no server-issued record, so it is dropped (and never carries a key)."""
    real_q = _question_with_explanation()
    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        resp = c.post(
            "/api/session/import",
            json={"active_exam": {"examId": "imported-1", "scope": "ALL", "questions": [real_q], "userAnswers": {}}},
        )
        assert resp.status_code == 200
        assert resp.json()["active_exam"] is None


# ---------------------------------------------------------------------------
# 2. Server-side grading on exam completion
# ---------------------------------------------------------------------------


def test_complete_exam_grades_on_server_and_returns_key_only_after_completion(isolated_db: Path):
    real_q = _question_with_explanation()
    qid = str(real_q["id"])
    correct = str(real_q["correct_option_id"]).strip()
    wrong = _option_id(real_q, want_correct=False)

    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        issue_exam_record(c, "grade-exam-1", [qid])
        # The client sends its own copy of the question and claims the correct answer was chosen.
        stripped = {k: v for k, v in real_q.items() if k not in ANSWER_KEY_FIELDS}
        resp = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "grade-exam-1",
                "scope": "ALL",
                "questions": [stripped],
                "userAnswers": {qid: wrong},
                "durationSeconds": 1200,
                "remainingSeconds": 1100,
            },
        )
        assert resp.status_code == 200
        body = resp.json()

    result = body["exam_result"]
    assert result["score"] == 0
    assert result["total"] == 1
    assert result["passed"] is False
    assert result["outcomes"] == [{"id": qid, "is_correct": False}]
    assert result["userAnswers"] == {qid: wrong}
    assert result["questions"][0]["correct_option_id"] == correct
    assert result["questions"][0]["explanation"] == real_q["explanation"]
    assert qid in body["mistakes"]


def test_complete_exam_correct_answer_scores_on_server(isolated_db: Path):
    real_q = _question_with_explanation()
    qid = str(real_q["id"])
    correct = str(real_q["correct_option_id"]).strip()
    with TestClient(app, base_url="https://testserver") as c:
        _with_csrf(c)
        issue_exam_record(c, "grade-exam-2", [qid])
        resp = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "grade-exam-2",
                "scope": "ALL",
                "questions": [{"id": qid}],
                "userAnswers": {qid: correct},
                "durationSeconds": 1200,
                "remainingSeconds": 0,
            },
        )
    assert resp.status_code == 200
    result = resp.json()["exam_result"]
    assert result["score"] == 1
    assert result["percent"] == 100
    assert result["outcomes"] == [{"id": qid, "is_correct": True}]


def test_session_state_never_carries_exam_result(isolated_db: Path):
    with TestClient(app, base_url="https://testserver") as c:
        body = c.get("/api/session").json()
    assert body.get("exam_result") is None


# ---------------------------------------------------------------------------
# 3. Anonymous demo check endpoint
# ---------------------------------------------------------------------------


def test_demo_check_reports_correct_and_wrong_answers(isolated_db: Path):
    real_q = _question_with_explanation()
    qid = str(real_q["id"])
    correct = str(real_q["correct_option_id"]).strip()
    wrong = _option_id(real_q, want_correct=False)
    with TestClient(app, base_url="https://testserver") as c:
        ok = c.post("/api/demo/check", json={"question_id": qid, "option_id": correct})
        bad = c.post("/api/demo/check", json={"question_id": qid, "option_id": wrong})
    assert ok.status_code == 200
    assert ok.json()["correct"] is True
    assert str(ok.json()["correct_option_id"]) == correct
    assert ok.json()["explanation"] == real_q["explanation"]
    assert bad.status_code == 200
    assert bad.json()["correct"] is False
    assert str(bad.json()["correct_option_id"]) == correct


def test_demo_check_requires_json_content_type(isolated_db: Path):
    real_q = _question_with_explanation()
    body = '{"question_id": "%s", "option_id": "A"}' % real_q["id"]
    with TestClient(app, base_url="https://testserver") as c:
        resp = c.post("/api/demo/check", content=body, headers={"Content-Type": "text/plain"})
    assert resp.status_code == 415


def test_demo_check_rejects_cross_site_origin(isolated_db: Path):
    real_q = _question_with_explanation()
    with TestClient(app, base_url="https://testserver") as c:
        resp = c.post(
            "/api/demo/check",
            json={"question_id": real_q["id"], "option_id": "A"},
            headers={"Origin": "https://evil.example.com", "Sec-Fetch-Site": "cross-site"},
        )
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        {"question_id": "does-not-exist", "option_id": "A"},
        {"question_id": "", "option_id": "A"},
        {"question_id": "x" * 65, "option_id": "A"},
        {"question_id": True, "option_id": "A"},
        {"question_id": 1, "option_id": "A", "extra": 1},
        {"question_id": 1},
        ["not", "an", "object"],
    ],
)
def test_demo_check_rejects_invalid_input(isolated_db: Path, payload: Any):
    with TestClient(app, base_url="https://testserver") as c:
        resp = c.post("/api/demo/check", json=payload)
    assert resp.status_code in (400, 422)


def test_demo_check_rejects_option_not_on_question(isolated_db: Path):
    real_q = _question_with_explanation()
    with TestClient(app, base_url="https://testserver") as c:
        resp = c.post("/api/demo/check", json={"question_id": real_q["id"], "option_id": "ZZZ-NOT-AN-OPTION"})
    assert resp.status_code == 422


def test_demo_check_body_is_bounded(isolated_db: Path):
    huge = '{"question_id": "1", "option_id": "' + ("A" * 8000) + '"}'
    with TestClient(app, base_url="https://testserver") as c:
        resp = c.post("/api/demo/check", content=huge, headers={"Content-Type": "application/json"})
    assert resp.status_code == 413


def test_demo_check_is_rate_limited(isolated_db: Path):
    real_q = _question_with_explanation()
    with TestClient(app, base_url="https://testserver") as c:
        statuses = [
            c.post("/api/demo/check", json={"question_id": real_q["id"], "option_id": "A"}).status_code
            for _ in range(31)
        ]
    assert statuses[:30] == [200] * 30
    assert statuses[30] == 429
