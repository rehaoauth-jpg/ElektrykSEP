"""Unit tests for Etap 1 database fixes (#6, #7, #9) in backend/database.py."""

import sqlite3
import threading
from pathlib import Path
from typing import List

import pytest

from backend import database


@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "etap1_test.db"
    monkeypatch.setenv("PROGRESS_DB_PATH", str(db_path))
    database.init_db()
    return db_path


# ============================================================================
# #6: import_session_data resolves session_name on non-empty early return
# ============================================================================


def test_import_session_data_resolves_session_name_when_not_empty(isolated_db: Path):
    user = database.upsert_google_user(
        sub="u-import-6",
        email="jan.kowalski@example.com",
        name="Jan Kowalski",
    )
    uid = user["user_id"]

    # First make the user's session non-empty
    database.add_mistake("q1", session_id=uid)

    # Subsequent import hits the early `if not state["is_empty"]: return state, False` branch
    state, imported = database.import_session_data(
        {"bookmarks": ["q2"]},
        known_question_ids={"q1", "q2"},
        session_id=uid,
    )
    assert imported is False
    assert state["is_empty"] is False
    assert state["session_id"] == uid
    assert state["session_name"] == "Jan Kowalski"
    assert state["session_name"] != uid


def test_import_session_data_resolves_email_fallback_when_empty(isolated_db: Path):
    user = database.upsert_google_user(
        sub="u-import-6b",
        email="fallback@example.com",
        name="   ",
    )
    uid = user["user_id"]

    state, imported = database.import_session_data(
        {"bookmarks": ["q1"]},
        known_question_ids={"q1"},
        session_id=uid,
    )
    assert imported is True
    assert state["session_name"] == "fallback@example.com"


# ============================================================================
# #7: _compact_history_entry & import_session_data filtering and normalization
# ============================================================================


def test_compact_history_entry_filters_user_answers_and_normalizes_breakdown():
    entry = {
        "id": "exam-1",
        "scope": "E",
        "questions": [{"id": "q1"}, {"id": "unknown-q"}, {"id": " q2 "}],
        "customQuestions": [{"id": "evil"}],
        "userAnswers": {
            "q1": "A",
            " q2 ": None,
            "unknown-q": "B",
            "": "C",
        },
        "breakdown": {
            "Kategoria A": {"total": 3, "correct": 5},  # correct > total -> clamped to 3
            "Kategoria B": {"total": -4, "correct": 2},  # negative total -> 0, correct -> 0
            "Kategoria C": {"total": 4, "correct": -1},  # negative correct -> 0
            "Kategoria D": {"total": True, "correct": "bad"},  # non-int/bool -> 0
        },
    }

    compact = database._compact_history_entry(entry, known_question_ids={"q1", "q2"})

    assert "questions" not in compact
    assert "customQuestions" not in compact
    assert compact["questionIds"] == ["q1", "q2"]
    assert compact["userAnswers"] == {"q1": "A", "q2": None}
    assert compact["breakdown"] == {
        "Kategoria A": {"total": 3, "correct": 3},
        "Kategoria B": {"total": 0, "correct": 0},
        "Kategoria C": {"total": 4, "correct": 0},
        "Kategoria D": {"total": 0, "correct": 0},
    }


def test_compact_history_entry_empty_known_ids_drops_all_user_answers():
    entry = {
        "id": "exam-empty-known",
        "questionIds": ["q1"],
        "userAnswers": {"q1": "A"},
        "breakdown": {"Cat": {"total": 1, "correct": 2}},
    }
    compact = database._compact_history_entry(entry, known_question_ids=set())
    assert compact["questionIds"] == []
    assert compact["userAnswers"] == {}
    assert compact["breakdown"] == {"Cat": {"total": 1, "correct": 1}}


def test_import_session_data_filters_active_exam_and_history_user_answers(isolated_db: Path):
    payload = {
        "active_exam": {
            "examId": "active-1",
            "scope": "E",
            "questions": [{"id": "q1"}],
            "userAnswers": {"q1": "A", "bogus": "D"},
        },
        "exam_history": [
            {
                "id": "hist-1",
                "scope": "ALL",
                "questionIds": ["q1", "bogus"],
                "userAnswers": {"q1": "B", "bogus": "C"},
                "breakdown": {"RCD": {"total": 2, "correct": 9}},
            }
        ],
    }

    state, imported = database.import_session_data(
        payload,
        known_question_ids={"q1"},
    )
    assert imported is True
    assert state["active_exam"]["userAnswers"] == {"q1": "A"}
    assert state["exam_history"][0]["questionIds"] == ["q1"]
    assert state["exam_history"][0]["userAnswers"] == {"q1": "B"}
    assert state["exam_history"][0]["breakdown"] == {"RCD": {"total": 2, "correct": 2}}
    # Caller payload should not be mutated in place
    assert payload["active_exam"]["userAnswers"] == {"q1": "A", "bogus": "D"}


# ============================================================================
# #9: reset_existing_user_session, stripping, get_session read-first, name fallback
# ============================================================================


def test_upsert_google_user_strips_name_and_falls_back_on_whitespace(isolated_db: Path):
    u1 = database.upsert_google_user(
        sub="sub-ws",
        email="  ws.user@example.com  ",
        name="   \t\n  ",
    )
    assert u1["email"] == "ws.user@example.com"
    assert u1["name"] == "ws.user@example.com"

    u2 = database.upsert_google_user(
        sub="sub-ws",
        email="ws.user@example.com",
        name="  Anna Nowak  ",
    )
    assert u2["name"] == "Anna Nowak"


def test_get_user_by_id_and_delete_user_strip_whitespace_and_handle_empty(isolated_db: Path):
    database.upsert_google_user(sub="u-strip", email="strip@example.com", name="Strip User")

    assert database.get_user_by_id("") is None
    assert database.get_user_by_id("   ") is None
    assert database.delete_user_and_session("") is False
    assert database.delete_user_and_session("   ") is False
    assert database.delete_user_and_session("default") is False

    fetched = database.get_user_by_id("  google:u-strip  ")
    assert fetched is not None
    assert fetched["user_id"] == "google:u-strip"

    deleted = database.delete_user_and_session("  google:u-strip  ")
    assert deleted is True
    assert database.get_user_by_id("google:u-strip") is None


def test_reset_existing_user_session_missing_and_empty_create_no_orphan_row(isolated_db: Path):
    assert database.reset_existing_user_session("") is None
    assert database.reset_existing_user_session("   ") is None
    assert database.reset_existing_user_session("default") is None
    assert database.reset_existing_user_session("google:nonexistent") is None

    conn = sqlite3.connect(str(isolated_db))
    try:
        rows = conn.execute(
            "SELECT session_id FROM session_state WHERE session_id != ?",
            (database.DEFAULT_SESSION_ID,),
        ).fetchall()
        assert rows == []
    finally:
        conn.close()


def test_reset_existing_user_session_resets_progress_preserves_theme_and_keeps_default_compat(
    isolated_db: Path,
):
    user = database.upsert_google_user(
        sub="u-reset",
        email="reset@example.com",
        name="Reset User",
    )
    uid = user["user_id"]

    database.set_theme("dark", session_id=uid)
    database.add_mistake("q1", session_id=uid)
    database.toggle_bookmark("q2", session_id=uid)
    database.update_learn_position(scope="E", current_index=3, session_id=uid)

    reset_state = database.reset_existing_user_session(f"  {uid}  ")
    assert reset_state is not None
    assert reset_state["session_id"] == uid
    assert reset_state["session_name"] == "Reset User"
    assert reset_state["is_empty"] is True
    assert reset_state["theme"] == "dark"
    assert reset_state["mistakes"] == {}
    assert reset_state["bookmarks"] == []
    assert reset_state["stats"] == database.default_stats()
    assert reset_state["learn_state"] == database.default_learn_state()
    assert reset_state["active_exam"] is None
    assert reset_state["exam_history"] == []

    # Backward-compatible guest reset_session("default")
    database.set_theme("light", session_id=database.DEFAULT_SESSION_ID)
    database.add_mistake("q9", session_id=database.DEFAULT_SESSION_ID)
    guest_reset = database.reset_session(database.DEFAULT_SESSION_ID)
    assert guest_reset["session_id"] == database.DEFAULT_SESSION_ID
    assert guest_reset["session_name"] == database.DEFAULT_SESSION_NAME
    assert guest_reset["is_empty"] is True
    assert guest_reset["theme"] == "light"
    assert guest_reset["mistakes"] == {}


def test_reset_existing_user_session_concurrent_delete_never_leaves_orphan_session(
    isolated_db: Path,
):
    errors: List[Exception] = []

    for i in range(15):
        sub = f"toctou-{i}"
        uid = f"google:{sub}"
        database.upsert_google_user(sub=sub, email=f"{sub}@example.com", name="TOCTOU User")
        database.add_mistake("q1", session_id=uid)

        barrier = threading.Barrier(2)

        def _do_delete():
            try:
                barrier.wait(timeout=5)
                database.delete_user_and_session(uid)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        def _do_reset():
            try:
                barrier.wait(timeout=5)
                database.reset_existing_user_session(uid)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        t1 = threading.Thread(target=_do_delete)
        t2 = threading.Thread(target=_do_reset)
        t1.start()
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

        assert not errors
        # Because the user was deleted, there must NEVER be an orphan session_state row
        conn = sqlite3.connect(str(isolated_db))
        try:
            user_row = conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone()
            sess_row = conn.execute(
                "SELECT 1 FROM session_state WHERE session_id = ?", (uid,)
            ).fetchone()
            assert user_row is None
            assert sess_row is None
        finally:
            conn.close()


def test_get_session_uses_read_conn_fast_path_and_double_checked_cold_creation(
    isolated_db: Path, monkeypatch: pytest.MonkeyPatch
):
    write_calls = 0
    read_calls = 0
    orig_write_tx = database._write_tx
    orig_read_conn = database._read_conn

    def _counting_write_tx():
        nonlocal write_calls
        write_calls += 1
        return orig_write_tx()

    def _counting_read_conn():
        nonlocal read_calls
        read_calls += 1
        return orig_read_conn()

    monkeypatch.setattr(database, "_write_tx", _counting_write_tx)
    monkeypatch.setattr(database, "_read_conn", _counting_read_conn)

    # Default row already exists from init_db() -> fast read path only
    s_default = database.get_session(database.DEFAULT_SESSION_ID)
    assert s_default["session_id"] == database.DEFAULT_SESSION_ID
    assert read_calls == 1
    assert write_calls == 0

    # Cold user session -> 1 read miss + 1 write creation
    user = database.upsert_google_user(sub="u-read-opt", email="opt@example.com", name="Opt User")
    write_calls = 0
    read_calls = 0

    s_cold = database.get_session(user["user_id"])
    assert s_cold["session_name"] == "Opt User"
    assert read_calls == 1
    assert write_calls == 1

    # Subsequent read -> fast read path only
    s_warm = database.get_session(user["user_id"])
    assert s_warm["session_name"] == "Opt User"
    assert read_calls == 2
    assert write_calls == 1


def test_get_session_concurrent_cold_creation_is_safe(isolated_db: Path):
    user = database.upsert_google_user(sub="u-conc-get", email="conc@example.com", name="Conc")
    uid = user["user_id"]
    results: List[dict] = []
    errors: List[Exception] = []
    barrier = threading.Barrier(6)

    def _worker():
        try:
            barrier.wait(timeout=5)
            results.append(database.get_session(uid))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert not errors
    assert len(results) == 6
    assert all(r["session_name"] == "Conc" for r in results)
