import json
import pytest
from fastapi.testclient import TestClient
from backend import auth
from backend.main import app, load_questions_data
import backend.main as main_module
from tests._exam_helpers import issue_exam_record

client = TestClient(app, base_url="https://testserver")

MOCK_QUESTIONS = [
    {
        "id": "q1",
        "category": "BHP i Pierwsza Pomoc",
        "scope": "ALL",
        "question": "Jaka jest częstotliwość uciśnięć klatki piersiowej podczas RKO?",
        "options": [
            {"id": "A", "text": "100-120 uciśnięć na minutę"},
            {"id": "B", "text": "60-80 uciśnięć na minutę"},
            {"id": "C", "text": "140-160 uciśnięć na minutę"},
            {"id": "D", "text": "Dowolna, byle szybko"}
        ],
        "correct_option_id": "A",
        "explanation": {
            "simple_explanation": "Zgodnie z wytycznymi ERC tempo wynosi 100-120/min.",
            "why_others_wrong": {"B": "Zbyt wolno", "C": "Zbyt szybko", "D": "Niebezpieczne"},
            "legal_norm": "Wytyczne ERC 2021/2026"
        }
    },
    {
        "id": "q2",
        "category": "Układy sieciowe nn (TN, TT, IT)",
        "scope": "E",
        "question": "Co oznacza pierwsza litera T w oznaczeniu układu TN?",
        "options": [
            {"id": "A", "text": "Bezpośrednie połączenie punktu neutralnego z ziemią (Terre)"},
            {"id": "B", "text": "Izolacja punktu neutralnego od ziemi"},
            {"id": "C", "text": "Połączenie części przewodzących z przewodem ochronnym"},
            {"id": "D", "text": "Układ trójfazowy"}
        ],
        "correct_option_id": "A",
        "explanation": {
            "simple_explanation": "T oznacza bezpośrednie uziemienie punktu neutralnego źródła zasilania.",
            "why_others_wrong": {"B": "To oznacza litera I", "C": "To dotyczy drugiej litery", "D": "Błędne pojęcie"},
            "legal_norm": "PN-HD 60364-1"
        }
    },
    {
        "id": "q3",
        "category": "Specyfika dla Dozoru (D)",
        "scope": "D",
        "question": "Kto może wydać polecenie pisemne na wykonanie prac w warunkach szczególnego zagrożenia?",
        "options": [
            {"id": "A", "text": "Osoba uprawniona posiadająca zaświadczenie kwalifikacyjne D wyznaczona przez pracodawcę (Poleceniodawca)"},
            {"id": "B", "text": "Dowolny pracownik z uprawnieniami E"},
            {"id": "C", "text": "Kierownik budowy bez uprawnień SEP"},
            {"id": "D", "text": "Inspektor BHP bez świadectwa D"}
        ],
        "correct_option_id": "A",
        "explanation": {
            "simple_explanation": "Poleceniodawcą może być osoba na stanowisku Dozoru upoważniona pisemnie.",
            "why_others_wrong": {"B": "Eksploatacja nie wydaje poleceń", "C": "Wymagane D", "D": "BHP kontroluje, nie wydaje poleceń"},
            "legal_norm": "Rozporządzenie ME z dn. 28 sierpnia 2019 r. w sprawie BHP przy urządzeniach energetycznych"
        }
    },
    {
        "id": "q4",
        "category": "Ochrona przeciwporażeniowa (PN-HD 60364-4-41)",
        "scope": "E",
        "question": "Maksymalny dopuszczalny czas samoczynnego wyłączenia zasilania w układzie TN dla 230V w obwodach do 32A wynosi:",
        "options": [
            {"id": "A", "text": "0,4 s"},
            {"id": "B", "text": "0,2 s"},
            {"id": "C", "text": "5 s"},
            {"id": "D", "text": "1 s"}
        ],
        "correct_option_id": "A",
        "explanation": {
            "simple_explanation": "Dla układu TN przy U0=230V czas wyłączenia wynosi 0,4 s.",
            "why_others_wrong": {"B": "Dla układu TT", "C": "Dla obwodów rozdzielczych", "D": "Niezgodne z normą"},
            "legal_norm": "PN-HD 60364-4-41, Tabela 41.1"
        }
    }
]


@pytest.fixture(autouse=True)
def setup_mock_data(monkeypatch, tmp_path):
    monkeypatch.setattr(main_module, "_questions_cache", MOCK_QUESTIONS)
    monkeypatch.setattr(main_module, "load_questions_data", lambda: MOCK_QUESTIONS)
    monkeypatch.setenv("PROGRESS_DB_PATH", str(tmp_path / "test_progress.db"))
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    client.get("/api/auth/me")
    csrf_tok = client.cookies.get(auth.CSRF_COOKIE_NAME)
    assert csrf_tok
    client.headers[auth.CSRF_HEADER_NAME] = csrf_tok
    yield
    client.cookies.clear()
    client.headers.pop(auth.CSRF_HEADER_NAME, None)


def test_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["question_count"] == 4
    assert data["categories_count"] == 4


def test_categories():
    response = client.get("/api/categories")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 4
    cat_names = [c["category"] for c in data]
    assert "BHP i Pierwsza Pomoc" in cat_names
    assert "Układy sieciowe nn (TN, TT, IT)" in cat_names


def test_questions_no_filter():
    response = client.get("/api/questions")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 4


def test_questions_filter_scope_e():
    # Scope E should match questions with scope E and ALL
    response = client.get("/api/questions?scope=E")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 3  # q1 (ALL), q2 (E), q4 (E)
    ids = [q["id"] for q in data]
    assert "q1" in ids and "q2" in ids and "q4" in ids
    assert "q3" not in ids


def test_questions_filter_scope_d():
    # Scope D should match questions with scope D and ALL
    response = client.get("/api/questions?scope=D")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2  # q1 (ALL), q3 (D)
    ids = [q["id"] for q in data]
    assert "q1" in ids and "q3" in ids
    assert "q2" not in ids


def test_questions_filter_exact_scope():
    response = client.get("/api/questions?scope=ALL&exact_scope=true")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == "q1"


def test_questions_filter_category():
    response = client.get("/api/questions?category=BHP i Pierwsza Pomoc")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == "q1"


def test_questions_search():
    response = client.get("/api/questions?search=RKO")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == "q1"

    response = client.get("/api/questions?search=Poleceniodawca")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == "q3"


def test_question_by_id():
    response = client.get("/api/questions/q2")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "q2"
    assert data["category"] == "Układy sieciowe nn (TN, TT, IT)"

    response_404 = client.get("/api/questions/non_existent_id")
    assert response_404.status_code == 404


def test_exam_generation():
    response = client.get("/api/exam?scope=E&count=3")
    assert response.status_code == 200
    data = response.json()
    assert data["scope"] == "E"
    assert data["total"] == 3
    assert len(data["questions"]) == 3
    # Check that no D-only questions are in E exam
    for q in data["questions"]:
        assert q["scope"] in ["E", "ALL"]


def test_invalid_scope_in_questions_returns_400():
    response = client.get("/api/questions?scope=INVALID_SCOPE")
    assert response.status_code == 400
    assert "Nieprawidłowy zakres" in response.json()["detail"]


def test_invalid_scope_in_exam_returns_400():
    response = client.get("/api/exam?scope=XYZ")
    assert response.status_code == 400
    assert "Nieprawidłowy zakres" in response.json()["detail"]


def test_invalid_count_in_exam_returns_400():
    response_low = client.get("/api/exam?count=0")
    assert response_low.status_code in [400, 422]
    response_high = client.get("/api/exam?count=999")
    assert response_high.status_code in [400, 422]


def test_security_and_cache_headers():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("X-Frame-Options") == "DENY"
    assert response.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert response.headers.get("Permissions-Policy") == "camera=(), microphone=(), geolocation=()"
    assert "X-XSS-Protection" not in response.headers
    csp = response.headers.get("Content-Security-Policy", "")
    assert "default-src 'self'" in csp
    assert "object-src 'none'" in csp


def test_search_with_polish_characters():
    response = client.get("/api/questions?search=częstotliwość")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == "q1"


def test_session_initial_and_learn_flow(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    # Initial state should be empty
    resp = client.get("/api/session")
    assert resp.status_code == 200
    s = resp.json()
    assert s["session_id"] == "default"
    assert s["session_name"] == "Sesja główna"
    assert s["is_empty"] is True
    assert s["stats"]["totalAnswered"] == 0
    assert s["active_exam"] is None

    # Update learn position
    resp_pos = client.put("/api/session/learn-position", json={
        "scope": "E",
        "category": "Układy sieciowe nn (TN, TT, IT)",
        "currentIndex": 2,
        "currentQuestionId": "q2"
    })
    assert resp_pos.status_code == 200
    ls = resp_pos.json()["learn_state"]
    assert ls["scope"] == "E"
    assert ls["category"] == "Układy sieciowe nn (TN, TT, IT)"
    assert ls["currentIndex"] == 2
    assert ls["currentQuestionId"] == "q2"

    # Submit wrong learn answer -> updates answeredMap, stats, and mistakes
    resp_ans = client.post("/api/session/learn-answer", json={
        "questionId": "q2",
        "selectedOption": "B"
    })
    assert resp_ans.status_code == 200
    data = resp_ans.json()
    assert data["is_empty"] is False
    assert data["learn_state"]["answeredMap"]["q2"]["selectedOption"] == "B"
    assert data["learn_state"]["answeredMap"]["q2"]["isCorrect"] is False
    assert data["stats"]["totalAnswered"] == 1
    assert data["stats"]["totalCorrect"] == 0
    assert "q2" in data["mistakes"]
    assert data["mistakes"]["q2"]["count"] == 1


def test_session_mistakes_bookmarks_theme(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    # Mistakes add / batch / delete single / delete all
    client.post("/api/session/mistakes/q1")
    resp = client.post("/api/session/mistakes/batch", json={"question_ids": ["q1", "q3"]})
    assert resp.status_code == 200
    mistakes = resp.json()["mistakes"]
    assert mistakes["q1"]["count"] == 2
    assert mistakes["q3"]["count"] == 1

    resp_del = client.delete("/api/session/mistakes/q1")
    assert resp_del.status_code == 200
    assert "q1" not in resp_del.json()["mistakes"]
    assert "q3" in resp_del.json()["mistakes"]

    resp_clear = client.delete("/api/session/mistakes")
    assert resp_clear.status_code == 200
    assert resp_clear.json()["mistakes"] == {}

    # Bookmarks toggle
    r1 = client.post("/api/session/bookmarks/q4/toggle")
    assert r1.status_code == 200
    assert "q4" in r1.json()["bookmarks"]
    r2 = client.post("/api/session/bookmarks/q4/toggle")
    assert r2.status_code == 200
    assert "q4" not in r2.json()["bookmarks"]

    # Theme validation and save
    r_bad = client.put("/api/session/theme", json={"theme": "neon"})
    assert r_bad.status_code == 400
    r_dark = client.put("/api/session/theme", json={"theme": "dark"})
    assert r_dark.status_code == 200
    assert r_dark.json()["theme"] == "dark"


def test_session_active_exam_and_complete_and_reset(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    # Save active exam
    active = {
        "examId": "exam-123",
        "scope": "E",
        "questions": [MOCK_QUESTIONS[0], MOCK_QUESTIONS[1]],
        "currentIndex": 1,
        "userAnswers": {"q1": "A"},
        "flagged": {"q2": True},
        "durationSeconds": 1200,
        "remainingSeconds": 1100,
        "startedAt": "2026-12-05T10:00:00Z"
    }
    issue_exam_record(client, "exam-123", [MOCK_QUESTIONS[0]["id"], MOCK_QUESTIONS[1]["id"]], scope="E")
    r_put = client.put("/api/session/active-exam", json={"active_exam": active})
    assert r_put.status_code == 200
    assert r_put.json()["active_exam"]["examId"] == "exam-123"
    assert r_put.json()["active_exam"]["remainingSeconds"] == 1100

    # Complete exam (1 right, 1 wrong -> 50% -> failed)
    r_comp = client.post("/api/session/exams/complete", json={
        "examId": "exam-123",
        "scope": "E",
        "questions": [MOCK_QUESTIONS[0], MOCK_QUESTIONS[1]],
        "userAnswers": {"q1": "A", "q2": "B"},
        "durationSeconds": 1200,
        "remainingSeconds": 1000,
        "startedAt": "2026-12-05T10:00:00Z"
    })
    assert r_comp.status_code == 200
    s = r_comp.json()
    assert s["active_exam"] is None
    assert len(s["exam_history"]) == 1
    assert s["exam_history"][0]["score"] == 1
    assert s["exam_history"][0]["total"] == 2
    assert s["exam_history"][0]["percent"] == 50
    assert s["exam_history"][0]["passed"] is False
    assert s["stats"]["examsAttempted"] == 1
    assert s["stats"]["examsPassed"] == 0
    assert s["stats"]["totalAnswered"] == 2
    assert s["stats"]["totalCorrect"] == 1
    assert "q2" in s["mistakes"]

    # Reset stats keeping history
    r_reset = client.delete("/api/session/stats")
    assert r_reset.status_code == 200
    assert r_reset.json()["stats"]["totalAnswered"] == 0
    assert len(r_reset.json()["exam_history"]) == 1

    # Clear exam history
    r_clear_hist = client.delete("/api/session/exam-history")
    assert r_clear_hist.status_code == 200
    assert r_clear_hist.json()["exam_history"] == []


def test_session_import_once(monkeypatch):
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    payload = {
        "stats": {"totalAnswered": 5, "totalCorrect": 4, "examsAttempted": 1, "examsPassed": 1, "categories": {}},
        "mistakes": {"q2": {"count": 1, "date": "2026-12-01T00:00:00Z", "mastered": False}},
        "bookmarks": ["q1"],
        "theme": "dark"
    }
    r1 = client.post("/api/session/import", json=payload)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["imported"] is True
    assert d1["is_empty"] is False
    assert d1["stats"]["totalAnswered"] == 5
    assert d1["bookmarks"] == ["q1"]
    assert d1["theme"] == "dark"

    # Second import must be ignored because session is no longer empty
    r2 = client.post("/api/session/import", json={
        "stats": {"totalAnswered": 99, "totalCorrect": 99},
        "bookmarks": ["q4"]
    })
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["imported"] is False
    assert d2["stats"]["totalAnswered"] == 5
    assert d2["bookmarks"] == ["q1"]

