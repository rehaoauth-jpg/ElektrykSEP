"""
Comprehensive test suite testing every API endpoint, question filters,
Polish diacritics in full-text search, balanced exam generation,
question details, and static file serving.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List
import pytest
import httpx
from fastapi.testclient import TestClient

from backend.main import app, load_questions_data

client = TestClient(app)


@pytest.fixture(autouse=True)
def _guest_mode_for_full_suite(monkeypatch: pytest.MonkeyPatch):
    """Explicit opt-in guest mode for question bank & exam API tests in this suite."""
    monkeypatch.setenv("AUTH_REQUIRED", "false")

def _bank_scope_count(*scopes: str) -> int:
    """Number of bank questions whose scope is one of `scopes` (derived from the data file)."""
    return sum(1 for q in load_questions_data() if (q.get("scope") or "").upper() in scopes)


def _bank_category_count(name: str) -> int:
    """Number of bank questions in category `name` (derived from the data file)."""
    return sum(1 for q in load_questions_data() if q.get("category") == name)


EXPECTED_CATEGORIES = [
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
# 1. Healthcheck & Metadata
# ============================================================================

from backend.main import APP_VERSION

def test_api_health_full():
    """Verify /api/health endpoint returns complete status and metrics."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["question_count"] == 104
    assert data["categories_count"] == 9
    assert data["version"] == APP_VERSION


# ============================================================================
# 2. Categories Breakdown
# ============================================================================

def test_api_categories_full():
    """Verify /api/categories returns all 9 categories and counts taken from the data file."""
    response = client.get("/api/categories")
    assert response.status_code == 200
    categories = response.json()
    assert isinstance(categories, list)
    assert len(categories) == 9

    cat_names = [c["category"] for c in categories]
    for expected in EXPECTED_CATEGORIES:
        assert expected in cat_names, f"Missing category: {expected}"

    expected_counts = Counter(q["category"] for q in load_questions_data())
    total_count = sum(c["count"] for c in categories)
    assert total_count == 104, f"Expected 104 questions across categories, got {total_count}"

    for cat in categories:
        assert cat["count"] == expected_counts[cat["category"]], (
            f"Expected {expected_counts[cat['category']]} questions in {cat['category']}, got {cat['count']}"
        )
        scopes = cat["scopes"]
        assert isinstance(scopes, dict)
        assert sum(scopes.values()) == cat["count"]


# ============================================================================
# 3. Question Filtering (Scope, Category, Exact Scope)
# ============================================================================

def test_questions_unfiltered():
    """Verify /api/questions with no filters returns every question in the data file."""
    response = client.get("/api/questions")
    assert response.status_code == 200
    questions = response.json()
    assert len(questions) == len(load_questions_data())


def test_questions_filter_scope_e():
    """Verify /api/questions?scope=E returns E + ALL questions, excluding D-only."""
    response = client.get("/api/questions?scope=E")
    assert response.status_code == 200
    questions = response.json()
    assert len(questions) == _bank_scope_count("E", "ALL")  # E + general (ALL) questions
    for q in questions:
        scope = (q.get("scope") or "").upper()
        assert scope in ["E", "ALL"], f"Unexpected scope {scope} in scope=E filter"


def test_questions_filter_scope_d():
    """Verify /api/questions?scope=D returns D + ALL questions, excluding E-only."""
    response = client.get("/api/questions?scope=D")
    assert response.status_code == 200
    questions = response.json()
    assert len(questions) == _bank_scope_count("D", "ALL")  # D + general (ALL) questions
    for q in questions:
        scope = (q.get("scope") or "").upper()
        assert scope in ["D", "ALL"], f"Unexpected scope {scope} in scope=D filter"


def test_questions_filter_exact_scope():
    """Verify exact_scope=true returns only strictly matching questions."""
    # Exact E
    resp_e = client.get("/api/questions?scope=E&exact_scope=true")
    assert resp_e.status_code == 200
    data_e = resp_e.json()
    assert len(data_e) == _bank_scope_count("E")
    assert all(q["scope"] == "E" for q in data_e)

    # Exact D
    resp_d = client.get("/api/questions?scope=D&exact_scope=true")
    assert resp_d.status_code == 200
    data_d = resp_d.json()
    assert len(data_d) == _bank_scope_count("D")
    assert all(q["scope"] == "D" for q in data_d)

    # Exact ALL
    resp_all = client.get("/api/questions?scope=ALL&exact_scope=true")
    assert resp_all.status_code == 200
    data_all = resp_all.json()
    assert len(data_all) == _bank_scope_count("ALL")
    assert all(q["scope"] == "ALL" for q in data_all)


def test_questions_filter_by_each_category():
    """Verify filtering by each category returns exactly the number of bank questions in that category."""
    for cat in EXPECTED_CATEGORIES:
        response = client.get(f"/api/questions?category={cat}")
        assert response.status_code == 200
        questions = response.json()
        expected = _bank_category_count(cat)
        assert len(questions) == expected, f"Category '{cat}' should return {expected} questions, got {len(questions)}"
        assert all(q["category"] == cat for q in questions)


def test_questions_filter_category_case_insensitive():
    """Verify category filtering works case-insensitively."""
    cat = "bhp i pierwsza pomoc"
    response = client.get(f"/api/questions?category={cat}")
    assert response.status_code == 200
    questions = response.json()
    assert len(questions) == _bank_category_count("BHP i Pierwsza Pomoc")


# ============================================================================
# 4. Search Filter with Polish Diacritics
# ============================================================================

@pytest.mark.parametrize("search_query", [
    "różnicowoprądowy",
    "różnicowoprądowe",
    "wyłącznik",
    "ochrona",
    "napięcie",
    "porażenie",
    "uziemienie",
    "instalacji",
    "bezpieczeństwo",
    "fotowoltaika",
    "magazyn energii",
    "pierwsza pomoc",
])
def test_search_with_polish_diacritics(search_query: str):
    """Verify search handles Polish characters and returns relevant questions."""
    response = client.get(f"/api/questions?search={search_query}")
    assert response.status_code == 200
    results = response.json()
    assert len(results) > 0, f"Expected results for Polish search term: '{search_query}'"

    # Verify that the search query actually matches question text, category, options, or explanation
    query_lower = search_query.lower()
    for q in results:
        dumped = json.dumps(q, ensure_ascii=False).lower()
        assert query_lower in dumped, f"Term '{query_lower}' not found in question payload: {q['id']}"


def test_search_case_insensitivity():
    """Verify uppercase, lowercase, and mixed search terms yield identical count."""
    resp_upper = client.get("/api/questions?search=RCD")
    resp_lower = client.get("/api/questions?search=rcd")
    resp_mixed = client.get("/api/questions?search=Rcd")

    assert resp_upper.status_code == 200
    assert resp_lower.status_code == 200
    assert resp_mixed.status_code == 200

    assert len(resp_upper.json()) == len(resp_lower.json()) == len(resp_mixed.json())
    assert len(resp_upper.json()) > 0


def test_search_no_results():
    """Verify search with nonexistent query returns an empty list, not an error."""
    response = client.get("/api/questions?search=xyznonexistentterm99999")
    assert response.status_code == 200
    assert response.json() == []


# ============================================================================
# 5. Question By ID
# ============================================================================

def test_question_by_id_endpoints():
    """Verify /api/questions/{id} for valid and invalid IDs."""
    # Valid IDs: integer string or int
    for q_id in [1, 2, 10, 42, 84]:
        resp = client.get(f"/api/questions/{q_id}")
        assert resp.status_code == 200
        q = resp.json()
        assert str(q["id"]) == str(q_id)
        assert "question" in q
        assert "options" in q
        assert len(q["options"]) == 4
        assert "correct_option_id" in q
        assert "explanation" in q

    # Invalid ID: 404
    resp_invalid = client.get("/api/questions/9999999")
    assert resp_invalid.status_code == 404
    assert "not found" in resp_invalid.json().get("detail", "").lower()


# ============================================================================
# 6. Exam Generation & Balanced Category Selection
# ============================================================================

def test_exam_generation_all_scopes():
    """Verify exam generation for E, D, and ALL scopes."""
    for scope in ["ALL", "E", "D"]:
        response = client.get(f"/api/exam?scope={scope}")
        assert response.status_code == 200
        exam = response.json()
        assert exam["scope"] == scope
        assert exam["total"] == 15
        assert len(exam["questions"]) == 15
        assert exam["duration_minutes"] == 20
        assert exam["passing_score_percent"] == 80

        # Unique questions in the exam
        q_ids = [q["id"] for q in exam["questions"]]
        assert len(q_ids) == len(set(q_ids)), f"Duplicate questions found in exam for scope {scope}"

        # Scope restrictions
        if scope == "E":
            for q in exam["questions"]:
                assert q["scope"] in ["E", "ALL"], f"D-only question {q['id']} leaked into scope E exam"
        elif scope == "D":
            for q in exam["questions"]:
                assert q["scope"] in ["D", "ALL"], f"E-only question {q['id']} leaked into scope D exam"


def test_exam_balanced_category_distribution():
    """Verify that a 15-question exam draws questions from diverse categories."""
    response = client.get("/api/exam?count=15")
    assert response.status_code == 200
    exam = response.json()
    cats_in_exam = {q["category"] for q in exam["questions"]}
    # Round-robin ensures at least 6-7 categories are covered in a 15-question exam
    assert len(cats_in_exam) >= 6, (
        f"Exam not sufficiently balanced across categories: only {len(cats_in_exam)} categories: {cats_in_exam}"
    )


def test_exam_randomization_successive_calls():
    """Verify consecutive exam generation calls return different selections or orders."""
    exam1 = client.get("/api/exam?count=15").json()
    exam2 = client.get("/api/exam?count=15").json()

    ids1 = [q["id"] for q in exam1["questions"]]
    ids2 = [q["id"] for q in exam2["questions"]]
    assert ids1 != ids2, "Consecutive exam calls returned identical question order"


def test_exam_custom_count():
    """Verify exam generation with custom count."""
    for count in [5, 10, 20]:
        response = client.get(f"/api/exam?count={count}")
        assert response.status_code == 200
        exam = response.json()
        assert exam["total"] == count
        assert len(exam["questions"]) == count


def test_exam_invalid_count_validation():
    """Verify exam generation validates count bounds (1 <= count <= 50)."""
    resp_zero = client.get("/api/exam?count=0")
    assert resp_zero.status_code == 422  # FastAPI validation error

    resp_too_large = client.get("/api/exam?count=100")
    assert resp_too_large.status_code == 422


# ============================================================================
# 7. Static File Serving & Root
# ============================================================================

def test_root_and_static_serving():
    """Verify root / serves index.html and /static/ serves assets."""
    # Root
    resp_root = client.get("/")
    assert resp_root.status_code == 200
    assert "SEP G1 2026" in resp_root.text

    # /static/index.html
    resp_idx = client.get("/static/index.html")
    assert resp_idx.status_code == 200
    assert "<!DOCTYPE html>" in resp_idx.text

    # /static/app.js
    resp_js = client.get("/static/app.js")
    assert resp_js.status_code == 200
    assert "localStorage" in resp_js.text

    # /static/css/tailwind.css
    resp_tw = client.get("/static/css/tailwind.css")
    assert resp_tw.status_code == 200
    assert len(resp_tw.content) > 10_000

    # /static/style.css
    resp_css = client.get("/static/style.css")
    assert resp_css.status_code == 200


# ============================================================================
# 8. Live HTTP Request Verification (http://localhost:8080)
# ============================================================================

def test_live_server_endpoints():
    """If the live server is running on localhost:8080, verify via direct HTTP requests."""
    with httpx.Client(base_url="http://localhost:8080", timeout=3.0) as live_client:
        try:
            resp_health = live_client.get("/api/health")
        except (httpx.ConnectError, httpx.TimeoutException, OSError):
            pytest.skip("Live server at http://localhost:8080 is not currently reachable")

        assert resp_health.status_code == 200
        data = resp_health.json()
        assert data["status"] == "ok"
        assert data["question_count"] == 104

        resp_demo = live_client.get("/api/demo?count=5")
        assert resp_demo.status_code == 200
        assert resp_demo.json()["total"] == 5

        resp_me = live_client.get("/api/auth/me")
        assert resp_me.status_code == 200
        auth_required = bool(resp_me.json()["auth_required"])
        expected_protected_status = 401 if auth_required else 200

        resp_cats = live_client.get("/api/categories")
        assert resp_cats.status_code == expected_protected_status
        if expected_protected_status == 200:
            assert len(resp_cats.json()) == 9

        resp_questions = live_client.get("/api/questions")
        assert resp_questions.status_code == expected_protected_status
        if expected_protected_status == 200:
            assert len(resp_questions.json()) == 104

        resp_exam = live_client.get("/api/exam?scope=E")
        assert resp_exam.status_code == expected_protected_status
        if expected_protected_status == 200:
            assert resp_exam.json()["total"] == 15

        resp_root = live_client.get("/")
        assert resp_root.status_code == 200
        assert "SEP" in resp_root.text
