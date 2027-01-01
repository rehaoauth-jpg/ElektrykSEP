"""
Comprehensive test suite for Elektryk SEP G1 Examination Portal.
Tests questions data integrity, backend API endpoints, exam generation,
and static file serving.
"""

import json
from pathlib import Path
from typing import Any, Dict, List
import pytest
from fastapi.testclient import TestClient

from backend.main import app, QUESTIONS_FILE, load_questions_data

client = TestClient(app)


@pytest.fixture(autouse=True)
def _guest_mode_for_api_tests(monkeypatch: pytest.MonkeyPatch):
    """Explicit opt-in guest mode for question/exam API contract tests in this module."""
    monkeypatch.setenv("AUTH_REQUIRED", "false")

REQUIRED_CATEGORIES = [
    "BHP i Pierwsza Pomoc",
    "Układy sieciowe nn (TN, TT, IT)",
    "Ochrona przeciwporażeniowa (PN-HD 60364-4-41)",
    "Wyłączniki RCD",
    "Pomiary ochronne (PN-HD 60364-6)",
    "Specyfika dla Dozoru (D)",
    "Nowoczesne instalacje 2026 (PV, BESS, EV, PWP)",
    "Eksploatacja urządzeń",
    "Przepisy i kwalifikacje",
]


# ============================================================================
# 1. Questions Data Validation (data/questions.json)
# ============================================================================

def test_questions_file_exists_and_is_valid_json():
    """Verify data/questions.json exists and is valid JSON."""
    assert QUESTIONS_FILE.exists(), f"Missing questions file at {QUESTIONS_FILE}"
    with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, (list, dict)), "Questions JSON must be a list or dict"
    questions = data if isinstance(data, list) else data.get("questions", [])
    assert len(questions) >= 70, f"Expected at least 70 questions, found {len(questions)}"


def test_question_schema_and_integrity():
    """Verify every question satisfies the full required schema."""
    questions = load_questions_data()
    assert len(questions) >= 70, f"Question count ({len(questions)}) is below required minimum 70"

    seen_ids = set()
    category_counts: Dict[str, int] = {}
    scope_counts: Dict[str, int] = {"E": 0, "D": 0, "ALL": 0}

    for idx, q in enumerate(questions):
        q_id = str(q.get("id"))
        assert q_id, f"Question at index {idx} has missing or empty id"
        assert q_id not in seen_ids, f"Duplicate question id '{q_id}' at index {idx}"
        seen_ids.add(q_id)

        # Question text
        q_text = q.get("question", "").strip()
        assert len(q_text) >= 10, f"Question {q_id} text is too short or empty: {q_text}"

        # Category
        cat = q.get("category", "").strip()
        assert cat, f"Question {q_id} is missing a category"
        category_counts[cat] = category_counts.get(cat, 0) + 1

        # Scope
        scope = (q.get("scope") or "").strip().upper()
        assert scope in ["E", "D", "ALL"], f"Question {q_id} has invalid scope '{scope}'"
        scope_counts[scope] += 1

        # Options: exactly 4 options
        options = q.get("options", [])
        assert isinstance(options, list), f"Question {q_id} options must be a list"
        assert len(options) == 4, f"Question {q_id} must have exactly 4 options, found {len(options)}"

        opt_ids = set()
        for opt_idx, opt in enumerate(options):
            if isinstance(opt, dict):
                opt_id = str(opt.get("id", "")).strip()
                opt_text = str(opt.get("text", "")).strip()
            else:
                opt_id = str(opt_idx)
                opt_text = str(opt).strip()

            assert opt_id, f"Question {q_id} option {opt_idx} missing id"
            assert opt_text, f"Question {q_id} option {opt_id} text is empty"
            opt_ids.add(opt_id)

        # Correct option id
        correct_id = str(q.get("correct_option_id", "")).strip()
        assert correct_id in opt_ids, (
            f"Question {q_id} correct_option_id '{correct_id}' not found in options: {opt_ids}"
        )

        # Explanation
        exp = q.get("explanation")
        assert exp is not None, f"Question {q_id} missing explanation"
        if isinstance(exp, dict):
            # Should have explanation text or legal norm
            simple_exp = exp.get("simple_explanation") or exp.get("text") or ""
            assert len(str(simple_exp).strip()) > 0 or len(str(exp.get("legal_norm", "")).strip()) > 0, (
                f"Question {q_id} explanation dictionary lacks descriptive text or legal norm"
            )

    # Scopes distribution check
    assert scope_counts["E"] + scope_counts["ALL"] >= 20, "Insufficient questions for scope E"
    assert scope_counts["D"] + scope_counts["ALL"] >= 15, "Insufficient questions for scope D"

    # Category coverage check
    existing_cats = set(category_counts.keys())
    for req_cat in REQUIRED_CATEGORIES:
        # Check that either exact category exists or a very close match
        matched = any(req_cat.lower() in ec.lower() or ec.lower() in req_cat.lower() for ec in existing_cats)
        assert matched, f"Required category '{req_cat}' not found in question bank categories: {existing_cats}"


def test_question_bank_quality_balance_and_2026_accuracy():
    """Verify balanced A/B/C/D answer distribution, 2026 standards accuracy, and distractor consistency."""
    import re
    from collections import Counter

    questions = load_questions_data()
    assert len(questions) == 104

    # 1. Balanced distribution of correct_option_id (A, B, C, D >= 18 each)
    letter_counts = Counter(str(q["correct_option_id"]).strip().upper() for q in questions)
    for letter in ("A", "B", "C", "D"):
        assert letter_counts[letter] >= 18, (
            f"Unbalanced answer letter '{letter}': {dict(letter_counts)}"
        )

    # 2. No outdated standards or known typos
    full_text = json.dumps(questions, ensure_ascii=False)
    for obsolete in ("PN-EN 60446", "PN-EN 50110-1:2013", "niazadziałania", "PN-EN 50522:2011", "§ 29 ust. 2"):
        assert obsolete not in full_text, f"Obsolete reference or typo '{obsolete}' found in questions.json"

    # 3. Verify key legal & technical corrections
    by_id = {str(q["id"]): q for q in questions}

    q63 = by_id["63"]
    assert "§ 30 ust. 3" in q63["explanation"]["legal_norm"]
    assert "§ 30 ust. 3" in q63["explanation"]["simple_explanation"]

    q65 = by_id["65"]
    assert "termin" in q65["explanation"]["simple_explanation"].lower()
    assert "rozpoczęcia i zakończenia" in q65["explanation"]["simple_explanation"].lower()

    q52 = by_id["52"]
    assert "Załącznik C" in q52["explanation"]["legal_norm"]
    assert "Ik" in q52["explanation"]["simple_explanation"]

    q58 = by_id["58"]
    assert "art. 62 ust. 4" in q58["explanation"]["simple_explanation"].lower()
    assert "ust. 5" in q58["explanation"]["simple_explanation"].lower()

    q50 = by_id["50"]
    wow50 = str(q50["explanation"]["why_others_wrong"])
    assert "SELV" in wow50 and "PELV" in wow50
    assert "250 V" in wow50 and "0,5 MΩ" in wow50

    q21 = by_id["21"]
    assert "60445" in q21["explanation"]["legal_norm"]

    # 4. Ensure why_others_wrong never criticizes the question's own correct_option_id
    for q in questions:
        cid = str(q["correct_option_id"]).strip().upper()
        wow = str((q.get("explanation") or {}).get("why_others_wrong") or "")
        groups = re.findall(r"\(([A-D](?:\s*,\s*[A-D])*)\)", wow)
        criticized_letters = {
            letter
            for grp in groups
            for letter in re.findall(r"[A-D]", grp)
        }
        assert cid not in criticized_letters, (
            f"Question {q['id']} why_others_wrong criticizes correct_option_id '{cid}': {wow}"
        )


# ============================================================================
# 2. FastAPI Health & Info Endpoints
# ============================================================================

def test_api_health():
    """GET /api/health should return ok and proper counts."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data.get("status") == "ok"
    assert data.get("question_count") >= 70
    assert data.get("categories_count") >= 5
    assert data.get("version") == "1.4.0"


def test_api_categories():
    """GET /api/categories returns category breakdown."""
    response = client.get("/api/categories")
    assert response.status_code == 200
    categories = response.json()
    assert isinstance(categories, list)
    assert len(categories) >= 5

    total_count = sum(c["count"] for c in categories)
    questions = load_questions_data()
    assert total_count == len(questions)

    for cat in categories:
        assert "category" in cat and cat["category"]
        assert "count" in cat and cat["count"] > 0
        assert "scopes" in cat and isinstance(cat["scopes"], dict)


# ============================================================================
# 3. FastAPI Questions Filtering & Retrieval
# ============================================================================

def test_api_questions_unfiltered():
    """GET /api/questions returns all questions by default."""
    response = client.get("/api/questions")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    assert len(data) == len(load_questions_data())


def test_api_questions_scope_e_filter():
    """GET /api/questions?scope=E should return only E and ALL questions."""
    response = client.get("/api/questions?scope=E")
    assert response.status_code == 200
    questions = response.json()
    assert len(questions) > 0
    for q in questions:
        scope = (q.get("scope") or "").upper()
        assert scope in ["E", "ALL"], f"Question {q.get('id')} with scope {scope} should not be in scope E filter"


def test_api_questions_scope_d_filter():
    """GET /api/questions?scope=D should return only D and ALL questions."""
    response = client.get("/api/questions?scope=D")
    assert response.status_code == 200
    questions = response.json()
    assert len(questions) > 0
    for q in questions:
        scope = (q.get("scope") or "").upper()
        assert scope in ["D", "ALL"], f"Question {q.get('id')} with scope {scope} should not be in scope D filter"


def test_api_questions_category_filter():
    """GET /api/questions?category=... returns questions only from that category."""
    cats_resp = client.get("/api/categories")
    test_cat = cats_resp.json()[0]["category"]

    response = client.get(f"/api/questions?category={test_cat}")
    assert response.status_code == 200
    questions = response.json()
    assert len(questions) > 0
    for q in questions:
        assert q["category"].strip().lower() == test_cat.strip().lower()


def test_api_questions_search_filter():
    """GET /api/questions?search=... performs full text search."""
    response = client.get("/api/questions?search=RCD")
    assert response.status_code == 200
    results = response.json()
    assert len(results) > 0
    # Every returned question should mention 'rcd' in text, category, options, or explanation
    for q in results:
        dumped = json.dumps(q, ensure_ascii=False).lower()
        assert "rcd" in dumped


def test_api_question_by_id_success_and_404():
    """GET /api/questions/{id} returns the specific question or 404."""
    all_q = load_questions_data()
    first_q = all_q[0]
    first_id = first_q["id"]

    # Valid ID
    resp_valid = client.get(f"/api/questions/{first_id}")
    assert resp_valid.status_code == 200
    assert str(resp_valid.json()["id"]) == str(first_id)

    # Invalid ID
    resp_invalid = client.get("/api/questions/non_existent_id_9999999")
    assert resp_invalid.status_code == 404


# ============================================================================
# 4. Exam Generation Logic & Distribution
# ============================================================================

def test_api_exam_default():
    """GET /api/exam generates 15 questions with 20 min and 80% pass score."""
    response = client.get("/api/exam")
    assert response.status_code == 200
    exam = response.json()
    assert exam["total"] == 15
    assert len(exam["questions"]) == 15
    assert exam["duration_minutes"] == 20
    assert exam["passing_score_percent"] == 80

    # Ensure no duplicates in the 15 questions
    question_ids = [q["id"] for q in exam["questions"]]
    assert len(question_ids) == len(set(question_ids)), "Exam contains duplicate questions"


def test_api_exam_scope_e_filtering():
    """GET /api/exam?scope=E should NOT contain D-only questions."""
    response = client.get("/api/exam?scope=E&count=15")
    assert response.status_code == 200
    exam = response.json()
    assert exam["total"] == 15
    for q in exam["questions"]:
        scope = (q.get("scope") or "").upper()
        assert scope in ["E", "ALL"], f"Exam for scope E contains question {q['id']} with scope {scope}"


def test_api_exam_category_distribution():
    """Verify that an exam distributes questions across multiple categories."""
    response = client.get("/api/exam?count=15")
    assert response.status_code == 200
    exam = response.json()
    categories_in_exam = {q.get("category") for q in exam["questions"]}
    # A 15-question exam should span at least 4-5 different categories
    assert len(categories_in_exam) >= 4, (
        f"Exam questions are too clustered: only {len(categories_in_exam)} categories present: {categories_in_exam}"
    )


def test_api_exam_randomization():
    """Consecutive exam calls should generate different sets or orders."""
    resp1 = client.get("/api/exam?count=15").json()
    resp2 = client.get("/api/exam?count=15").json()

    ids1 = [q["id"] for q in resp1["questions"]]
    ids2 = [q["id"] for q in resp2["questions"]]

    # They should not be identical in exact order (with extremely high probability)
    assert ids1 != ids2, "Consecutive exam generation calls produced identical question order"


# ============================================================================
# 5. Static Files & Root Route
# ============================================================================

def test_root_serves_html():
    """Root route / serves index.html."""
    response = client.get("/")
    assert response.status_code == 200
    content = response.text
    assert "<!DOCTYPE html>" in content or "<html" in content
    assert "SEP" in content


def test_static_files_served():
    """Verify modular static assets and vendor files are properly served via /static/."""
    static_paths = [
        "/static/app.js",
        "/static/css/tailwind.css",
        "/static/style.css",
        "/static/index.html",
        "/static/vendor/lucide.min.js",
        "/static/js/utils.js",
        "/static/js/storage.js",
        "/static/js/components.js",
        "/static/js/views/learn.js",
        "/static/js/views/exam.js",
        "/static/js/views/review.js",
        "/static/js/views/knowledge.js",
        "/static/js/views/stats.js",
        "/static/js/views/demo.js",
    ]
    for path in static_paths:
        resp = client.get(path)
        assert resp.status_code == 200, f"Static asset {path} returned {resp.status_code}"
        assert len(resp.content) > 0, f"Static asset {path} is empty"

    resp_storage = client.get("/static/js/storage.js")
    assert "localStorage" in resp_storage.text


# ============================================================================
# 6. Frontend Assets & Configuration Integrity
# ============================================================================

def test_frontend_assets_integrity():
    """Verify frontend HTML references modular scripts, local vendor, and all 4+1 modes."""
    index_path = Path("static/index.html")
    assert index_path.exists(), "Missing static/index.html"
    html_content = index_path.read_text(encoding="utf-8")

    # Verify all required educational modes and stats view are present in HTML
    assert "nav-btn-learn" in html_content, "Missing Tryb Nauki navigation button"
    assert "nav-btn-exam" in html_content, "Missing Symulacja Egzaminu navigation button"
    assert "nav-btn-review" in html_content, "Missing Centrum Powtórek navigation button"
    assert "nav-btn-knowledge" in html_content, "Missing Baza Wiedzy navigation button"
    assert "nav-btn-stats" in html_content, "Missing Postęp navigation button"
    assert "auth-login-screen" in html_content, "Missing Google login screen container"
    assert "btn-google-login" in html_content, "Missing Google login button"
    assert "auth-user-menu" in html_content, "Missing header user auth menu"
    assert "app-version-modal" in html_content, "Missing app version element in info modal"
    assert "data-app-version" in html_content, "Missing app version element on page"
    assert "btn-open-admin" in html_content, "Missing admin header button"
    assert "view-admin" in html_content, "Missing admin dashboard view"
    assert "demo-section" in html_content, "Missing landing page demo section"
    assert "demo-card-container" in html_content, "Missing landing page demo card container"
    assert "btn-continue-guest" not in html_content, "Guest mode button must be removed from index.html"
    assert "btn-open-login-panel" not in html_content, "Guest header login button must be removed from index.html"
    assert "v1.4.0" in html_content, "Expected v1.4.0 in index.html"

    app_js_content = Path("static/app.js").read_text(encoding="utf-8")
    assert "continueAsGuest" not in app_js_content, "continueAsGuest must be removed from app.js"
    assert "openLoginPanel" not in app_js_content, "openLoginPanel must be removed from app.js"

    # Verify modular scripts, locally compiled Tailwind CSS, local Lucide, and stylesheet
    assert 'type="module"' in html_content and 'src="/static/app.js"' in html_content
    assert 'cdn.tailwindcss.com' not in html_content
    assert 'href="/static/css/tailwind.css"' in html_content
    assert 'src="/static/vendor/lucide.min.js"' in html_content
    assert 'href="/static/style.css"' in html_content

    # Verify all modular JS files and compiled CSS exist and are non-empty
    expected_files = [
        Path("static/app.js"),
        Path("static/css/tailwind.css"),
        Path("static/vendor/lucide.min.js"),
        Path("static/js/utils.js"),
        Path("static/js/storage.js"),
        Path("static/js/components.js"),
        Path("static/js/views/learn.js"),
        Path("static/js/views/exam.js"),
        Path("static/js/views/review.js"),
        Path("static/js/views/knowledge.js"),
        Path("static/js/views/stats.js"),
        Path("static/js/views/demo.js"),
    ]
    for fpath in expected_files:
        assert fpath.exists(), f"Missing frontend asset {fpath}"
        assert fpath.stat().st_size > 100, f"Frontend asset {fpath} appears too small or empty"


# ============================================================================
# 7. DevOps & Container Configuration Integrity
# ============================================================================

def test_dockerfile_configuration():
    """Verify Dockerfile follows production multi-stage and security best practices."""
    dockerfile_path = Path("Dockerfile")
    assert dockerfile_path.exists(), "Missing Dockerfile"
    df_content = dockerfile_path.read_text(encoding="utf-8")

    # Multi-stage check
    assert "FROM python:3.12-slim AS builder" in df_content or "AS builder" in df_content
    assert "AS runner" in df_content

    # Non-root user check
    assert "useradd" in df_content or "appuser" in df_content
    assert "USER appuser" in df_content

    # Port and healthcheck
    assert "EXPOSE ${PORT:-8080}" in df_content
    assert "HEALTHCHECK" in df_content
    assert "http://localhost:${PORT:-8080}/api/health" in df_content
    assert '--port \\"${PORT:-8080}\\"' in df_content
    assert "--proxy-headers" in df_content
    assert "--forwarded-allow-ips" in df_content


def test_env_example_and_requirements_for_google_auth():
    """Verify .env.example, production httpx dependency, and secret/env ignore rules."""
    env_example = Path(".env.example")
    assert env_example.exists(), "Missing .env.example"
    env_txt = env_example.read_text(encoding="utf-8")
    for key in (
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REDIRECT_URI",
        "SESSION_SECRET",
        "ALLOWED_EMAILS",
        "ADMIN_EMAILS",
        "AUTH_REQUIRED",
        "ALLOWED_ORIGINS",
    ):
        assert key in env_txt, f".env.example missing {key}"

    req_txt = Path("requirements.txt").read_text(encoding="utf-8").lower()
    assert "httpx" in req_txt, "Production requirements.txt must include httpx for Google OAuth2"

    for ignore_file in (Path(".gitignore"), Path(".dockerignore")):
        ignore_txt = ignore_file.read_text(encoding="utf-8")
        assert ".env" in ignore_txt, f"{ignore_file} must exclude .env"
        assert ".session_secret" in ignore_txt, f"{ignore_file} must exclude .session_secret"


def test_docker_compose_configuration():
    """Verify docker-compose.yml defines port 8080 mapping and healthcheck."""
    compose_path = Path("docker-compose.yml")
    assert compose_path.exists(), "Missing docker-compose.yml"
    compose_content = compose_path.read_text(encoding="utf-8")

    assert "8080:8080" in compose_content
    assert "healthcheck:" in compose_content
    assert "/api/health" in compose_content
    assert "AUTH_REQUIRED=${AUTH_REQUIRED:-true}" in compose_content


def test_readme_documentation():
    """Verify README.md contains quickstart, architecture, Proxmox LXC, and question bank guidance."""
    readme_path = Path("README.md")
    assert readme_path.exists(), "Missing README.md"
    readme_content = readme_path.read_text(encoding="utf-8")

    assert "Docker" in readme_content or "docker-compose" in readme_content
    assert "8080" in readme_content
    assert "questions.json" in readme_content
    assert "Proxmox" in readme_content and "LXC" in readme_content
    assert "https://github.com/rehaoauth-jpg/ElektrykSEP" in readme_content
    assert "deploy/proxmox-lxc/" in readme_content
    assert "data/backups/" in readme_content
    assert "PN-EN 50110-1:2024-04" in readme_content
    assert "elektryk-update" in readme_content
    assert "ct-elektryk-sep.sh" in readme_content
    assert "Opcja 5A" in readme_content and "Opcja 5B" in readme_content


def test_proxmox_lxc_deployment_and_ignores():
    """Verify Proxmox LXC scripts, systemd units, LF line endings, and ignore rules."""
    lxc_dir = Path("deploy/proxmox-lxc")
    required_files = [
        "ct-elektryk-sep.sh",
        "install.sh",
        "update.sh",
        "elektryk-sep.service",
        "elektryk-sep-update.service",
        "elektryk-sep-update.timer",
    ]
    for fname in required_files:
        fpath = lxc_dir / fname
        assert fpath.exists(), f"Missing Proxmox LXC deployment file: {fpath}"
        raw_bytes = fpath.read_bytes()
        assert b"\r\n" not in raw_bytes, f"File {fpath} must use LF line endings, found CRLF"

    ct_txt = (lxc_dir / "ct-elektryk-sep.sh").read_text(encoding="utf-8")
    for required_token in (
        "pct",
        "pvesm",
        "pveam",
        "--default",
        "--unprivileged 1",
        "install.sh",
        "pct exec",
        "https://github.com/rehaoauth-jpg/ElektrykSEP.git",
    ):
        assert required_token in ct_txt, f"ct-elektryk-sep.sh missing '{required_token}'"

    install_txt = (lxc_dir / "install.sh").read_text(encoding="utf-8")
    assert "https://github.com/rehaoauth-jpg/ElektrykSEP.git" in install_txt
    assert "sqlite3" in install_txt
    assert "elektryk-sep.service" in install_txt
    assert "elektryk-sep-update.timer" in install_txt
    assert "/api/health" in install_txt
    assert "/usr/local/bin/update" in install_txt
    assert "/usr/local/bin/elektryk-update" in install_txt

    update_txt = (lxc_dir / "update.sh").read_text(encoding="utf-8")
    assert "git pull --ff-only" in update_txt
    assert ".backup" in update_txt
    assert "data/backups" in update_txt
    assert "/api/health" in update_txt
    assert "/usr/local/bin/update" in update_txt
    assert "id -u" in update_txt

    app_unit = (lxc_dir / "elektryk-sep.service").read_text(encoding="utf-8")
    assert "[Unit]" in app_unit and "[Service]" in app_unit and "[Install]" in app_unit
    assert "User=elektryk" in app_unit
    assert "--proxy-headers" in app_unit
    assert "Restart=always" in app_unit

    upd_unit = (lxc_dir / "elektryk-sep-update.service").read_text(encoding="utf-8")
    assert "[Unit]" in upd_unit and "[Service]" in upd_unit and "[Install]" in upd_unit
    assert "Type=oneshot" in upd_unit
    assert "update.sh" in upd_unit

    timer_unit = (lxc_dir / "elektryk-sep-update.timer").read_text(encoding="utf-8")
    assert "[Unit]" in timer_unit and "[Timer]" in timer_unit and "[Install]" in timer_unit
    assert "OnBootSec=2min" in timer_unit
    assert "OnUnitActiveSec=15min" in timer_unit
    assert "Persistent=true" in timer_unit

    for ignore_file in (Path(".gitignore"), Path(".dockerignore")):
        assert ignore_file.exists(), f"Missing {ignore_file}"
        ignore_txt = ignore_file.read_text(encoding="utf-8")
        assert "data/backups/" in ignore_txt, f"{ignore_file} must exclude data/backups/"

