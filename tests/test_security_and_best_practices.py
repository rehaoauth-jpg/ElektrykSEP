"""
Security, CSP, anti-XSS, server-side validation, scope isolation, and
SQLite storage optimization tests.
"""

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import database
from backend.main import app, load_questions_data

client = TestClient(app)


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point PROGRESS_DB_PATH to an isolated temporary SQLite file."""
    db_path = tmp_path / "sec_test_progress.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    database.init_db()
    return db_path


# ============================================================================
# 1. CORS & HTTP Security Headers
# ============================================================================

def test_cors_does_not_allow_wildcard_with_credentials():
    """CORS must not return Access-Control-Allow-Origin: * with Allow-Credentials: true."""
    evil_origin = "https://evil.example.com"

    # Preflight OPTIONS request
    preflight = client.options(
        "/api/session",
        headers={
            "Origin": evil_origin,
            "Access-Control-Request-Method": "GET",
        },
    )
    allow_origin = preflight.headers.get("access-control-allow-origin")
    allow_creds = preflight.headers.get("access-control-allow-credentials")
    assert allow_origin != "*", "CORS wildcard '*' must not be enabled"
    assert allow_origin != evil_origin, "Untrusted origin must not be reflected"
    assert allow_creds != "true", "Allow-Credentials must not be true by default"

    # Standard GET with foreign Origin
    get_resp = client.get("/api/health", headers={"Origin": evil_origin})
    assert get_resp.status_code == 200
    assert get_resp.headers.get("access-control-allow-origin") is None
    assert get_resp.headers.get("access-control-allow-credentials") is None


def test_security_headers_and_strict_csp_on_root():
    """Verify strict CSP, Permissions-Policy, and removal of deprecated X-XSS-Protection."""
    resp = client.get("/")
    assert resp.status_code == 200

    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert resp.headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
    assert "X-XSS-Protection" not in resp.headers

    csp = resp.headers.get("Content-Security-Policy", "")
    assert csp, "Missing Content-Security-Policy header on /"
    assert "default-src 'self'" in csp
    assert "object-src 'none'" in csp
    assert "base-uri 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert "'unsafe-eval'" not in csp

    # Check script-src directive specifically does not permit 'unsafe-inline'
    script_src_match = re.search(r"script-src\s+([^;]+)", csp)
    assert script_src_match, f"Missing script-src directive in CSP: {csp}"
    script_src = script_src_match.group(1)
    assert "'unsafe-inline'" not in script_src, f"script-src must not allow 'unsafe-inline': {script_src}"

    # Check img-src allows Google avatars
    img_src_match = re.search(r"img-src\s+([^;]+)", csp)
    assert img_src_match, f"Missing img-src directive in CSP: {csp}"
    assert "https://lh3.googleusercontent.com" in img_src_match.group(1)

    # Docs routes should remain accessible without strict app CSP blocking Swagger UI
    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200
    assert "Content-Security-Policy" not in docs_resp.headers


# ============================================================================
# 2. Frontend Static Hardening (Zero Inline JS/Handlers & Local Vendor)
# ============================================================================

def test_no_inline_scripts_or_event_handlers_in_index_html():
    """Ensure static/index.html has zero inline <script> blocks and zero on*= attributes."""
    html_path = Path("static/index.html")
    assert html_path.exists()
    html = html_path.read_text(encoding="utf-8")

    # Every <script ...> tag must have a src attribute
    script_tags = re.findall(r"<script\b[^>]*>", html, flags=re.IGNORECASE)
    assert len(script_tags) >= 4
    for tag in script_tags:
        assert re.search(r"\bsrc\s*=", tag, flags=re.IGNORECASE), (
            f"Found inline <script> without src attribute in index.html: {tag}"
        )

    # No inline event handlers (onclick=, oninput=, onchange=, etc.)
    inline_handlers = re.findall(r"\bon[a-z]+\s*=", html, flags=re.IGNORECASE)
    assert inline_handlers == [], f"Found inline event handlers in index.html: {inline_handlers}"

    # No unpinned lucide@latest external script
    assert "unpkg.com/lucide" not in html
    assert "/static/vendor/lucide.min.js" in html
    assert "/static/tailwind-config.js" in html


def test_no_dangerous_patterns_in_static_js_modules():
    """Ensure custom JS modules avoid inline event handler strings, eval, and new Function."""
    js_files = [Path("static/app.js"), Path("static/tailwind-config.js")]
    js_files.extend(sorted(Path("static/js").rglob("*.js")))
    assert len(js_files) >= 10

    forbidden_patterns = [
        (r"\bon(?:click|input|change|submit|keydown|keyup|error|load)\s*=", "inline HTML event handler"),
        (r"\beval\s*\(", "eval() call"),
        (r"\bnew\s+Function\s*\(", "new Function() call"),
        (r"\bdocument\.write\s*\(", "document.write() call"),
    ]

    for js_file in js_files:
        content = js_file.read_text(encoding="utf-8")
        for pattern, label in forbidden_patterns:
            matches = re.findall(pattern, content, flags=re.IGNORECASE)
            assert not matches, f"Found {label} in {js_file}: {matches}"


def test_local_lucide_and_tailwind_config_served():
    """Verify local static/vendor/lucide.min.js and static/tailwind-config.js exist and serve 200."""
    lucide_path = Path("static/vendor/lucide.min.js")
    assert lucide_path.exists(), "Missing local static/vendor/lucide.min.js"
    assert lucide_path.stat().st_size > 10_000

    resp_lucide = client.get("/static/vendor/lucide.min.js")
    assert resp_lucide.status_code == 200
    assert "createIcons" in resp_lucide.text

    tw_path = Path("static/tailwind-config.js")
    assert tw_path.exists(), "Missing static/tailwind-config.js"
    resp_tw = client.get("/static/tailwind-config.js")
    assert resp_tw.status_code == 200
    assert "tailwind.config" in resp_tw.text


# ============================================================================
# 3. Server-Side Validation & Anti-Spoofing
# ============================================================================

def test_learn_answer_ignores_spoofed_is_correct_and_category(isolated_db: Path):
    """Server must compute is_correct and category from questions.json, ignoring client claims."""
    questions = load_questions_data()
    target_q = questions[0]
    qid = target_q["id"]
    real_cat = target_q["category"]
    correct_id = str(target_q["correct_option_id"])
    wrong_id = next(str(o["id"]) for o in target_q["options"] if str(o["id"]) != correct_id)

    with TestClient(app) as c:
        resp = c.post(
            "/api/session/learn-answer",
            json={
                "questionId": qid,
                "selectedOption": wrong_id,
                "isCorrect": True,  # Spoofed by malicious client
                "category": "Sfałszowana Kategoria",  # Spoofed by malicious client
            },
        )
        assert resp.status_code == 200
        state = resp.json()

        # Server must mark it WRONG and record under real category
        ans_entry = state["learn_state"]["answeredMap"][str(qid)]
        assert ans_entry["isCorrect"] is False
        assert ans_entry["selectedOption"] == wrong_id
        assert state["stats"]["totalAnswered"] == 1
        assert state["stats"]["totalCorrect"] == 0
        assert real_cat in state["stats"]["categories"]
        assert "Sfałszowana Kategoria" not in state["stats"]["categories"]
        assert str(qid) in state["mistakes"]


def test_complete_exam_ignores_spoofed_correct_option_id(isolated_db: Path):
    """Server must prioritize authoritative questions.json fields over client-supplied question dicts."""
    questions = load_questions_data()
    real_q = questions[0]
    qid = str(real_q["id"])
    real_correct = str(real_q["correct_option_id"])
    wrong_opt = next(str(o["id"]) for o in real_q["options"] if str(o["id"]) != real_correct)

    # Malicious client alters correct_option_id in payload to match their wrong answer
    spoofed_q = dict(real_q)
    spoofed_q["correct_option_id"] = wrong_opt
    spoofed_q["category"] = "Fake Category"

    with TestClient(app) as c:
        resp = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "spoof-exam-1",
                "scope": "ALL",
                "questions": [spoofed_q],
                "userAnswers": {qid: wrong_opt},
                "durationSeconds": 1200,
                "remainingSeconds": 1100,
            },
        )
        assert resp.status_code == 200
        state = resp.json()

        entry = state["exam_history"][0]
        assert entry["score"] == 0
        assert entry["total"] == 1
        assert entry["percent"] == 0
        assert entry["passed"] is False
        assert entry["questions"][0]["correct_option_id"] == real_correct
        assert entry["questions"][0]["category"] == real_q["category"]
        assert qid in state["mistakes"]


def test_active_exam_rejects_oversized_payload_and_invalid_fields(isolated_db: Path):
    """PUT /api/session/active-exam must reject >256KB with 413 and invalid fields with 400."""
    with TestClient(app) as c:
        # 1) > 256 KB payload -> 413
        oversized_payload = {
            "active_exam": {
                "examId": "huge-exam",
                "scope": "ALL",
                "questions": [{"id": 1, "padding": "X" * (260 * 1024)}],
                "currentIndex": 0,
                "userAnswers": {},
                "flagged": [],
                "durationSeconds": 1200,
                "remainingSeconds": 1200,
            }
        }
        r_413 = c.put("/api/session/active-exam", json=oversized_payload)
        assert r_413.status_code == 413

        # 2) Invalid scope -> 400
        r_bad_scope = c.put(
            "/api/session/active-exam",
            json={"examId": "bad-scope", "scope": "SUPER_ADMIN", "questions": []},
        )
        assert r_bad_scope.status_code == 400

        # 3) Negative currentIndex -> 400
        r_bad_idx = c.put(
            "/api/session/active-exam",
            json={"examId": "bad-idx", "scope": "E", "currentIndex": -3},
        )
        assert r_bad_idx.status_code == 400

        # 4) Non-positive durationSeconds -> 400
        r_bad_dur = c.put(
            "/api/session/active-exam",
            json={"examId": "bad-dur", "scope": "E", "durationSeconds": 0},
        )
        assert r_bad_dur.status_code == 400


# ============================================================================
# 4. Exam Scope D Isolation
# ============================================================================

def test_exam_scope_d_never_includes_scope_e_questions():
    """GET /api/exam?scope=D&count=50 must strictly exclude E-only questions."""
    for _ in range(3):
        resp = client.get("/api/exam?scope=D&count=50")
        assert resp.status_code == 200
        exam = resp.json()
        assert exam["scope"] == "D"
        assert exam["total"] == 50
        assert len(exam["questions"]) == 50
        for q in exam["questions"]:
            scope = (q.get("scope") or "").upper()
            assert scope in {"D", "ALL"}, f"Scope E question {q.get('id')} leaked into Scope D exam!"
            assert scope != "E"


# ============================================================================
# 5. Compact SQLite Storage & Full Hydration
# ============================================================================

def test_exam_history_stored_compactly_with_question_ids_and_hydrated_in_api(isolated_db: Path):
    """SQLite stores compact questionIds, while API responses return hydrated full questions."""
    questions = load_questions_data()[:3]
    answers = {str(q["id"]): str(q["correct_option_id"]) for q in questions}

    with TestClient(app) as c:
        comp_resp = c.post(
            "/api/session/exams/complete",
            json={
                "examId": "compact-check-1",
                "scope": "ALL",
                "questions": questions,
                "userAnswers": answers,
                "durationSeconds": 1200,
                "remainingSeconds": 900,
            },
        )
        assert comp_resp.status_code == 200
        comp_data = comp_resp.json()

        # API response must contain full hydrated questions
        assert len(comp_data["exam_history"]) == 1
        api_entry = comp_data["exam_history"][0]
        assert len(api_entry["questions"]) == 3
        assert all("question" in q and "options" in q and "correct_option_id" in q for q in api_entry["questions"])

        # Inspect raw SQLite storage directly
        conn = sqlite3.connect(str(isolated_db))
        try:
            row = conn.execute(
                "SELECT exam_history FROM session_state WHERE session_id = 'default'"
            ).fetchone()
            assert row is not None
            raw_history = json.loads(row[0])
        finally:
            conn.close()

        assert len(raw_history) == 1
        db_entry = raw_history[0]
        assert db_entry["id"] == "compact-check-1"
        assert db_entry["questionIds"] == [str(q["id"]) for q in questions]
        assert "questions" not in db_entry, "Full questions array should not be duplicated in SQLite exam_history"

        # Subsequent GET /api/session must also hydrate questions back
        get_data = c.get("/api/session").json()
        hydrated_q = get_data["exam_history"][0]["questions"]
        assert len(hydrated_q) == 3
        assert [str(q["id"]) for q in hydrated_q] == [str(q["id"]) for q in questions]
        assert all("explanation" in q for q in hydrated_q)


# ============================================================================
# 6. Live Server Security & Static Assets Check (http://localhost:8080)
# ============================================================================

def test_live_server_security_headers_and_vendor():
    """Verify updated security headers and local vendor assets on live server if running."""
    try:
        with httpx.Client(base_url="http://localhost:8080", timeout=3.0) as live:
            r_root = live.get("/")
            assert r_root.status_code == 200
            assert "Content-Security-Policy" in r_root.headers
            assert "Permissions-Policy" in r_root.headers
            assert "X-XSS-Protection" not in r_root.headers

            r_lucide = live.get("/static/vendor/lucide.min.js")
            assert r_lucide.status_code == 200
            assert "createIcons" in r_lucide.text
    except httpx.ConnectError:
        pytest.skip("Live server at http://localhost:8080 is not reachable")
