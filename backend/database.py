from __future__ import annotations

import copy
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "progress.db"

DEFAULT_SESSION_ID = "default"
DEFAULT_SESSION_NAME = "Sesja główna"
MAX_EXAM_HISTORY = 50

_db_lock = threading.Lock()
_initialized_db_paths: Set[str] = set()


def utc_now_iso() -> str:
    """Returns current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def default_stats() -> Dict[str, Any]:
    return {
        "totalAnswered": 0,
        "totalCorrect": 0,
        "examsAttempted": 0,
        "examsPassed": 0,
        "categories": {},
    }


def default_learn_state() -> Dict[str, Any]:
    return {
        "scope": "ALL",
        "category": "ALL",
        "currentIndex": 0,
        "currentQuestionId": None,
        "answeredMap": {},
    }


def get_db_path() -> Path:
    """Resolves the SQLite database path from PROGRESS_DB_PATH env var or default."""
    env_path = os.environ.get("PROGRESS_DB_PATH", "").strip()
    if env_path:
        p = Path(env_path)
        return p if p.is_absolute() else (PROJECT_ROOT / p)
    return DEFAULT_DB_PATH


def _ensure_schema_and_wal(conn: sqlite3.Connection, db_path: Path) -> None:
    """Applies WAL pragmas and creates schema once per database path."""
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS session_state (
            session_id TEXT PRIMARY KEY,
            stats TEXT NOT NULL,
            mistakes TEXT NOT NULL,
            bookmarks TEXT NOT NULL,
            learn_state TEXT NOT NULL,
            active_exam TEXT,
            exam_history TEXT NOT NULL,
            theme TEXT,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            name TEXT,
            picture TEXT,
            created_at TEXT NOT NULL,
            last_login_at TEXT NOT NULL,
            login_count INTEGER NOT NULL DEFAULT 1
        );
        """
    )
    user_cols = {
        row[1] for row in conn.execute("PRAGMA table_info(users);").fetchall()
    }
    if "login_count" not in user_cols:
        conn.execute(
            "ALTER TABLE users ADD COLUMN login_count INTEGER NOT NULL DEFAULT 1;"
        )
    _initialized_db_paths.add(str(db_path.resolve()))


def _connect() -> sqlite3.Connection:
    """Opens a SQLite connection, running one-time WAL/schema setup if needed for this DB path."""
    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(db_path.resolve())
    needs_init = (key not in _initialized_db_paths) or (not db_path.exists())

    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    if needs_init:
        _ensure_schema_and_wal(conn, db_path)
    return conn


def init_db() -> None:
    """Initializes the SQLite database (WAL mode, schema) and ensures the default session row exists."""
    with _db_lock:
        db_path = get_db_path()
        _initialized_db_paths.discard(str(db_path.resolve()))
        conn = _connect()
        try:
            _ensure_default_row(conn)
            conn.commit()
        finally:
            conn.close()


def _ensure_default_row(conn: sqlite3.Connection, session_id: str = DEFAULT_SESSION_ID) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM session_state WHERE session_id = ?", (session_id,)
    ).fetchone()
    if row is not None:
        return row

    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO session_state (
            session_id, stats, mistakes, bookmarks, learn_state,
            active_exam, exam_history, theme, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            json.dumps(default_stats(), ensure_ascii=False),
            json.dumps({}, ensure_ascii=False),
            json.dumps([], ensure_ascii=False),
            json.dumps(default_learn_state(), ensure_ascii=False),
            None,
            json.dumps([], ensure_ascii=False),
            None,
            now,
        ),
    )
    return conn.execute(
        "SELECT * FROM session_state WHERE session_id = ?", (session_id,)
    ).fetchone()


def _safe_json_loads(raw: Optional[str], fallback: Any) -> Any:
    if raw is None:
        return copy.deepcopy(fallback)
    try:
        parsed = json.loads(raw)
        return parsed if parsed is not None else copy.deepcopy(fallback)
    except Exception:
        return copy.deepcopy(fallback)


def _normalize_stats(raw: Any) -> Dict[str, Any]:
    base = default_stats()
    if not isinstance(raw, dict):
        return base
    base["totalAnswered"] = max(0, int(raw.get("totalAnswered") or 0))
    base["totalCorrect"] = max(0, int(raw.get("totalCorrect") or 0))
    base["examsAttempted"] = max(0, int(raw.get("examsAttempted") or 0))
    base["examsPassed"] = max(0, int(raw.get("examsPassed") or 0))
    cats = raw.get("categories")
    if isinstance(cats, dict):
        normalized_cats: Dict[str, Dict[str, int]] = {}
        for k, v in cats.items():
            if isinstance(v, dict):
                normalized_cats[str(k)] = {
                    "answered": max(0, int(v.get("answered") or 0)),
                    "correct": max(0, int(v.get("correct") or 0)),
                }
        base["categories"] = normalized_cats
    return base


def _record_mistake_entry(
    mistakes: Dict[str, Dict[str, Any]],
    qid_str: str,
    now: str,
) -> None:
    """Shared helper to insert or increment a mistake entry."""
    existing = mistakes.get(qid_str, {"count": 0, "date": now, "mastered": False})
    mistakes[qid_str] = {
        "count": int(existing.get("count") or 0) + 1,
        "date": now,
        "mastered": False,
    }


def _normalize_mistakes(raw: Any) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw, dict):
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for k, v in raw.items():
        qid = str(k)
        if isinstance(v, dict):
            result[qid] = {
                "count": max(1, int(v.get("count") or 1)),
                "date": str(v.get("date") or utc_now_iso()),
                "mastered": bool(v.get("mastered", False)),
            }
        else:
            result[qid] = {
                "count": 1,
                "date": utc_now_iso(),
                "mastered": False,
            }
    return result


def _normalize_bookmarks(raw: Any) -> List[str]:
    if not isinstance(raw, list):
        return []
    seen = set()
    result: List[str] = []
    for item in raw:
        s = str(item)
        if s and s not in seen:
            seen.add(s)
            result.append(s)
    return result


def _normalize_learn_state(raw: Any) -> Dict[str, Any]:
    base = default_learn_state()
    if not isinstance(raw, dict):
        return base
    scope = str(raw.get("scope") or "ALL").upper()
    base["scope"] = scope if scope in {"E", "D", "ALL"} else "ALL"
    base["category"] = str(raw.get("category") or "ALL")
    try:
        base["currentIndex"] = max(0, int(raw.get("currentIndex") or 0))
    except (TypeError, ValueError):
        base["currentIndex"] = 0
    cqid = raw.get("currentQuestionId")
    base["currentQuestionId"] = str(cqid) if cqid is not None else None
    amap = raw.get("answeredMap")
    if isinstance(amap, dict):
        norm_map: Dict[str, Dict[str, Any]] = {}
        for k, v in amap.items():
            if isinstance(v, dict):
                norm_map[str(k)] = {
                    "selectedOption": str(v.get("selectedOption") or ""),
                    "isCorrect": bool(v.get("isCorrect", False)),
                    "updatedAt": str(v.get("updatedAt") or utc_now_iso()),
                }
        base["answeredMap"] = norm_map
    return base


def _compact_history_entry(
    entry: Dict[str, Any],
    known_question_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Converts bulky `questions` list in an exam_history entry into compact `questionIds`."""
    compact = copy.deepcopy(entry)
    questions = compact.pop("questions", None)
    if isinstance(questions, list):
        q_ids: List[str] = []
        custom_questions: Dict[str, Dict[str, Any]] = {}
        for q in questions:
            if isinstance(q, dict) and q.get("id") is not None:
                qid_str = str(q["id"]).strip()
                q_ids.append(qid_str)
                if known_question_ids is None or qid_str not in known_question_ids:
                    custom_questions[qid_str] = q
            elif q is not None:
                q_ids.append(str(q).strip())
        compact["questionIds"] = q_ids
        if custom_questions:
            compact["customQuestions"] = custom_questions
    return compact


def _normalize_exam_history(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)][:MAX_EXAM_HISTORY]


def _compute_is_empty(state: Dict[str, Any]) -> bool:
    stats = state.get("stats", {})
    mistakes = state.get("mistakes", {})
    bookmarks = state.get("bookmarks", [])
    learn_state = state.get("learn_state", {})
    active_exam = state.get("active_exam")
    exam_history = state.get("exam_history", [])

    has_stats = (
        int(stats.get("totalAnswered") or 0) > 0
        or int(stats.get("examsAttempted") or 0) > 0
        or len(stats.get("categories") or {}) > 0
    )
    has_answered_map = len(learn_state.get("answeredMap") or {}) > 0
    return not (
        has_stats
        or len(mistakes) > 0
        or len(bookmarks) > 0
        or has_answered_map
        or active_exam is not None
        or len(exam_history) > 0
    )


def _row_to_session_dict(
    row: sqlite3.Row,
    conn: Optional[sqlite3.Connection] = None,
) -> Dict[str, Any]:
    stats = _normalize_stats(_safe_json_loads(row["stats"], default_stats()))
    mistakes = _normalize_mistakes(_safe_json_loads(row["mistakes"], {}))
    bookmarks = _normalize_bookmarks(_safe_json_loads(row["bookmarks"], []))
    learn_state = _normalize_learn_state(_safe_json_loads(row["learn_state"], default_learn_state()))
    active_exam = _safe_json_loads(row["active_exam"], None)
    if active_exam is not None and not isinstance(active_exam, dict):
        active_exam = None
    exam_history = _normalize_exam_history(_safe_json_loads(row["exam_history"], []))
    theme = row["theme"] if row["theme"] in {"light", "dark"} else None

    session_id = row["session_id"]
    session_name = DEFAULT_SESSION_NAME
    if session_id != DEFAULT_SESSION_ID:
        session_name = session_id
        if conn is not None:
            user_row = conn.execute(
                "SELECT name, email FROM users WHERE user_id = ?",
                (session_id,),
            ).fetchone()
            if user_row is not None:
                session_name = user_row["name"] or user_row["email"] or session_id

    state = {
        "session_id": session_id,
        "session_name": session_name,
        "stats": stats,
        "mistakes": mistakes,
        "bookmarks": bookmarks,
        "learn_state": learn_state,
        "active_exam": active_exam,
        "exam_history": exam_history,
        "theme": theme,
        "updated_at": row["updated_at"],
    }
    state["is_empty"] = _compute_is_empty(state)
    return state


def _save_state(
    conn: sqlite3.Connection,
    state: Dict[str, Any],
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    now = utc_now_iso()
    stats = _normalize_stats(state.get("stats"))
    mistakes = _normalize_mistakes(state.get("mistakes"))
    bookmarks = _normalize_bookmarks(state.get("bookmarks"))
    learn_state = _normalize_learn_state(state.get("learn_state"))
    active_exam = state.get("active_exam")
    if active_exam is not None and not isinstance(active_exam, dict):
        active_exam = None
    exam_history = _normalize_exam_history(state.get("exam_history"))
    theme = state.get("theme") if state.get("theme") in {"light", "dark"} else None

    conn.execute(
        """
        UPDATE session_state
        SET stats = ?,
            mistakes = ?,
            bookmarks = ?,
            learn_state = ?,
            active_exam = ?,
            exam_history = ?,
            theme = ?,
            updated_at = ?
        WHERE session_id = ?
        """,
        (
            json.dumps(stats, ensure_ascii=False),
            json.dumps(mistakes, ensure_ascii=False),
            json.dumps(bookmarks, ensure_ascii=False),
            json.dumps(learn_state, ensure_ascii=False),
            json.dumps(active_exam, ensure_ascii=False) if active_exam is not None else None,
            json.dumps(exam_history, ensure_ascii=False),
            theme,
            now,
            session_id,
        ),
    )
    updated_row = _ensure_default_row(conn, session_id)
    return _row_to_session_dict(updated_row, conn=conn)


def upsert_google_user(
    sub: str,
    email: str,
    name: Optional[str] = None,
    picture: Optional[str] = None,
) -> Dict[str, Any]:
    """Creates or updates a Google OAuth user record and returns user profile."""
    user_id = f"google:{str(sub).strip()}"
    now = utc_now_iso()
    clean_email = str(email).strip()
    clean_name = str(name).strip() if name else clean_email
    clean_picture = str(picture).strip() if picture else None

    with _db_lock:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            if existing is not None:
                conn.execute(
                    """
                    UPDATE users
                    SET email = ?, name = ?, picture = ?, last_login_at = ?,
                        login_count = COALESCE(login_count, 0) + 1
                    WHERE user_id = ?
                    """,
                    (clean_email, clean_name, clean_picture, now, user_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO users (user_id, email, name, picture, created_at, last_login_at, login_count)
                    VALUES (?, ?, ?, ?, ?, ?, 1)
                    """,
                    (user_id, clean_email, clean_name, clean_picture, now, now),
                )
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
            conn.commit()
            row_keys = row.keys()
            return {
                "id": row["user_id"],
                "user_id": row["user_id"],
                "email": row["email"],
                "name": row["name"],
                "picture": row["picture"],
                "created_at": row["created_at"],
                "last_login_at": row["last_login_at"],
                "login_count": int(row["login_count"]) if "login_count" in row_keys and row["login_count"] is not None else 1,
            }
        finally:
            conn.close()


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    """Fetches a user profile by user_id (e.g. 'google:12345')."""
    if not user_id:
        return None
    with _db_lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT * FROM users WHERE user_id = ?", (str(user_id),)
            ).fetchone()
            conn.commit()
            if row is None:
                return None
            row_keys = row.keys()
            return {
                "id": row["user_id"],
                "user_id": row["user_id"],
                "email": row["email"],
                "name": row["name"],
                "picture": row["picture"],
                "created_at": row["created_at"],
                "last_login_at": row["last_login_at"],
                "login_count": int(row["login_count"]) if "login_count" in row_keys and row["login_count"] is not None else 1,
            }
        finally:
            conn.close()


def _parse_iso_utc(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def list_users_with_stats(admin_emails: Optional[Set[str]] = None) -> Dict[str, Any]:
    """Returns summary statistics and per-user activity/progress metrics for the admin panel."""
    admin_set = {e.strip().lower() for e in (admin_emails or set()) if e and e.strip()}
    now = datetime.now(timezone.utc)

    with _db_lock:
        conn = _connect()
        try:
            rows = conn.execute(
                """
                SELECT
                    u.user_id,
                    u.email,
                    u.name,
                    u.picture,
                    u.created_at,
                    u.last_login_at,
                    u.login_count,
                    s.stats,
                    s.mistakes,
                    s.bookmarks,
                    s.active_exam,
                    s.updated_at AS session_updated_at
                FROM users u
                LEFT JOIN session_state s ON s.session_id = u.user_id
                ORDER BY u.last_login_at DESC, u.created_at DESC
                """
            ).fetchall()
            conn.commit()
        finally:
            conn.close()

    users_out: List[Dict[str, Any]] = []
    active_24h = 0
    active_7d = 0
    total_logins = 0
    total_answered_all = 0
    total_exams_all = 0

    for row in rows:
        stats = _normalize_stats(_safe_json_loads(row["stats"], default_stats()))
        mistakes = _normalize_mistakes(_safe_json_loads(row["mistakes"], {}))
        bookmarks = _normalize_bookmarks(_safe_json_loads(row["bookmarks"], []))
        active_exam = _safe_json_loads(row["active_exam"], None)

        login_count = int(row["login_count"]) if row["login_count"] is not None else 1
        total_answered = int(stats.get("totalAnswered") or 0)
        total_correct = int(stats.get("totalCorrect") or 0)
        exams_attempted = int(stats.get("examsAttempted") or 0)
        exams_passed = int(stats.get("examsPassed") or 0)

        last_login_dt = _parse_iso_utc(row["last_login_at"])
        if last_login_dt is not None:
            age_seconds = (now - last_login_dt).total_seconds()
            if age_seconds <= 24 * 3600:
                active_24h += 1
            if age_seconds <= 7 * 24 * 3600:
                active_7d += 1

        total_logins += login_count
        total_answered_all += total_answered
        total_exams_all += exams_attempted

        users_out.append(
            {
                "id": row["user_id"],
                "email": row["email"],
                "name": row["name"] or row["email"],
                "picture": row["picture"],
                "is_admin": row["email"].strip().lower() in admin_set,
                "created_at": row["created_at"],
                "last_login_at": row["last_login_at"],
                "last_activity_at": row["session_updated_at"] or row["last_login_at"],
                "login_count": login_count,
                "total_answered": total_answered,
                "total_correct": total_correct,
                "exams_attempted": exams_attempted,
                "exams_passed": exams_passed,
                "mistakes_count": len(mistakes),
                "bookmarks_count": len(bookmarks),
                "has_active_exam": isinstance(active_exam, dict),
            }
        )

    return {
        "summary": {
            "total_users": len(users_out),
            "active_last_24h": active_24h,
            "active_last_7d": active_7d,
            "total_logins": total_logins,
            "total_questions_answered": total_answered_all,
            "total_exams_completed": total_exams_all,
        },
        "users": users_out,
    }


def delete_user_and_session(user_id: str) -> bool:
    """Deletes a Google user profile and their isolated session_state row from SQLite."""
    clean_id = str(user_id or "").strip()
    if not clean_id or clean_id == DEFAULT_SESSION_ID:
        return False
    with _db_lock:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT 1 FROM users WHERE user_id = ?", (clean_id,)
            ).fetchone()
            if existing is None:
                conn.commit()
                return False
            conn.execute("DELETE FROM session_state WHERE session_id = ?", (clean_id,))
            conn.execute("DELETE FROM users WHERE user_id = ?", (clean_id,))
            conn.commit()
            return True
        finally:
            conn.close()


def get_session(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Reads full session state from SQLite."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            conn.commit()
            return _row_to_session_dict(row, conn=conn)
        finally:
            conn.close()


def update_learn_position(
    scope: Optional[str] = None,
    category: Optional[str] = None,
    current_index: Optional[int] = None,
    current_question_id: Optional[str] = None,
    update_question_id: bool = False,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Updates learn mode position filters and current question index."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            ls = state["learn_state"]
            if scope is not None:
                ls["scope"] = scope.strip().upper()
            if category is not None:
                ls["category"] = category.strip()
            if current_index is not None:
                ls["currentIndex"] = max(0, int(current_index))
            if update_question_id:
                ls["currentQuestionId"] = str(current_question_id) if current_question_id is not None else None
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def record_learn_answer(
    question_id: str,
    selected_option: str,
    is_correct: bool,
    category: Optional[str] = None,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Records an answer in learn mode, updating answeredMap, stats, and mistakes if wrong."""
    now = utc_now_iso()
    qid_str = str(question_id)
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)

            # Update learn_state.answeredMap
            state["learn_state"]["answeredMap"][qid_str] = {
                "selectedOption": str(selected_option),
                "isCorrect": bool(is_correct),
                "updatedAt": now,
            }
            state["learn_state"]["currentQuestionId"] = qid_str

            # Update stats
            stats = state["stats"]
            stats["totalAnswered"] += 1
            if is_correct:
                stats["totalCorrect"] += 1
            if category:
                cat_entry = stats["categories"].setdefault(category, {"answered": 0, "correct": 0})
                cat_entry["answered"] += 1
                if is_correct:
                    cat_entry["correct"] += 1

            # Update mistakes if incorrect
            if not is_correct:
                _record_mistake_entry(state["mistakes"], qid_str, now)

            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def add_mistake(question_id: str, session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Adds or increments a mistake entry for a single question."""
    return add_mistakes_batch([question_id], session_id=session_id)


def add_mistakes_batch(question_ids: List[str], session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Adds or increments mistake entries for a batch of question IDs."""
    now = utc_now_iso()
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            for qid in question_ids:
                qid_str = str(qid).strip()
                if not qid_str:
                    continue
                _record_mistake_entry(state["mistakes"], qid_str, now)
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def remove_mistake(question_id: str, session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Removes a question from mistakes."""
    qid_str = str(question_id).strip()
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            state["mistakes"].pop(qid_str, None)
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def clear_mistakes(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Clears all mistakes."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            state["mistakes"] = {}
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def toggle_bookmark(question_id: str, session_id: str = DEFAULT_SESSION_ID) -> Tuple[Dict[str, Any], bool]:
    """Toggles a question ID in bookmarks and returns (session_state, is_bookmarked)."""
    qid_str = str(question_id).strip()
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            bookmarks = state["bookmarks"]
            if qid_str in bookmarks:
                bookmarks.remove(qid_str)
                is_bookmarked = False
            else:
                bookmarks.append(qid_str)
                is_bookmarked = True
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved, is_bookmarked
        finally:
            conn.close()


def set_active_exam(
    active_exam: Optional[Dict[str, Any]],
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Saves or clears the active in-progress exam."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            if active_exam is not None:
                exam_copy = copy.deepcopy(active_exam)
                exam_copy["updatedAt"] = utc_now_iso()
                state["active_exam"] = exam_copy
            else:
                state["active_exam"] = None
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def complete_exam(
    history_entry: Dict[str, Any],
    question_outcomes: List[Dict[str, Any]],
    passed: bool,
    known_question_ids: Optional[Set[str]] = None,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Finalizes an exam: stores compact entry in exam_history, updates stats & mistakes, clears active_exam."""
    now = utc_now_iso()
    compact_entry = _compact_history_entry(history_entry, known_question_ids=known_question_ids)

    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)

            # Update stats & mistakes per question
            stats = state["stats"]
            stats["examsAttempted"] += 1
            if passed:
                stats["examsPassed"] += 1

            for item in question_outcomes:
                qid_str = str(item["id"])
                is_correct = bool(item["is_correct"])
                cat = item.get("category")

                stats["totalAnswered"] += 1
                if is_correct:
                    stats["totalCorrect"] += 1

                if cat:
                    cat_entry = stats["categories"].setdefault(cat, {"answered": 0, "correct": 0})
                    cat_entry["answered"] += 1
                    if is_correct:
                        cat_entry["correct"] += 1

                if not is_correct:
                    _record_mistake_entry(state["mistakes"], qid_str, now)

            # Prepend compact entry to exam_history (capped at MAX_EXAM_HISTORY)
            state["exam_history"] = [compact_entry, *state["exam_history"]][:MAX_EXAM_HISTORY]
            state["active_exam"] = None

            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def reset_stats(
    include_history: bool = False,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Resets user statistics and optionally clears exam history."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            state["stats"] = default_stats()
            if include_history:
                state["exam_history"] = []
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def reset_session(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Resets all learning/exam progress for the given session while preserving theme & user account."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            state["stats"] = default_stats()
            state["mistakes"] = {}
            state["bookmarks"] = []
            state["learn_state"] = default_learn_state()
            state["active_exam"] = None
            state["exam_history"] = []
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def clear_exam_history(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Clears completed exam history."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            state["exam_history"] = []
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def set_theme(theme: Optional[str], session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Saves theme preference ('light', 'dark', or None)."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            state["theme"] = theme if theme in {"light", "dark"} else None
            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved
        finally:
            conn.close()


def import_session_data(
    payload: Dict[str, Any],
    known_question_ids: Optional[Set[str]] = None,
    session_id: str = DEFAULT_SESSION_ID,
) -> Tuple[Dict[str, Any], bool]:
    """One-time migration from localStorage when the server session is empty."""
    with _db_lock:
        conn = _connect()
        try:
            row = _ensure_default_row(conn, session_id)
            state = _row_to_session_dict(row)
            if not state["is_empty"]:
                conn.commit()
                return state, False

            if "stats" in payload and payload["stats"] is not None:
                state["stats"] = _normalize_stats(payload["stats"])
            if "mistakes" in payload and payload["mistakes"] is not None:
                state["mistakes"] = _normalize_mistakes(payload["mistakes"])
            if "bookmarks" in payload and payload["bookmarks"] is not None:
                state["bookmarks"] = _normalize_bookmarks(payload["bookmarks"])
            if "learn_state" in payload and payload["learn_state"] is not None:
                state["learn_state"] = _normalize_learn_state(payload["learn_state"])
            if "active_exam" in payload and isinstance(payload["active_exam"], dict):
                state["active_exam"] = payload["active_exam"]
            if "exam_history" in payload and payload["exam_history"] is not None:
                raw_hist = _normalize_exam_history(payload["exam_history"])
                state["exam_history"] = [
                    _compact_history_entry(entry, known_question_ids=known_question_ids)
                    for entry in raw_hist
                ]
            if "theme" in payload and payload["theme"] in {"light", "dark"}:
                state["theme"] = payload["theme"]

            saved = _save_state(conn, state, session_id)
            conn.commit()
            return saved, True
        finally:
            conn.close()
