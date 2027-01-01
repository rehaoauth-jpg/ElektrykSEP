from __future__ import annotations

from contextlib import contextmanager
import copy
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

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
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_sessions (
            jti_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            created_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            revoked_at INTEGER
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_id ON auth_sessions(user_id);"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_auth_sessions_expires_at ON auth_sessions(expires_at);"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS issued_exams (
            session_id TEXT NOT NULL,
            exam_id TEXT NOT NULL,
            scope TEXT NOT NULL,
            question_ids TEXT NOT NULL,
            duration_seconds INTEGER NOT NULL,
            issued_at INTEGER NOT NULL,
            completed_at INTEGER,
            PRIMARY KEY (session_id, exam_id)
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_issued_exams_issued_at ON issued_exams(issued_at);"
    )
    _initialized_db_paths.add(str(db_path.resolve()))


def _connect(*, isolation_level: Optional[str] = None) -> sqlite3.Connection:
    """Opens a SQLite connection with busy_timeout and one-time WAL/schema setup."""
    db_path = get_db_path()
    if not db_path.parent.exists():
        db_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(db_path.resolve())
    needs_init = (key not in _initialized_db_paths) or (not db_path.exists())

    conn = sqlite3.connect(
        str(db_path),
        timeout=30.0,
        isolation_level=isolation_level,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000;")
    if needs_init:
        _ensure_schema_and_wal(conn, db_path)
    return conn


@contextmanager
def _write_tx() -> Iterator[sqlite3.Connection]:
    """Acquires _db_lock and runs a serialized SQLite BEGIN IMMEDIATE transaction."""
    with _db_lock:
        conn = _connect(isolation_level=None)
        in_tx = False
        try:
            conn.execute("BEGIN IMMEDIATE;")
            in_tx = True
            yield conn
            conn.execute("COMMIT;")
            in_tx = False
        except Exception:
            if in_tx:
                try:
                    conn.execute("ROLLBACK;")
                except sqlite3.Error:
                    pass
            raise
        finally:
            conn.close()


@contextmanager
def _read_conn() -> Iterator[sqlite3.Connection]:
    """Acquires _db_lock and opens a short-lived read-only autocommit connection."""
    with _db_lock:
        conn = _connect(isolation_level=None)
        try:
            yield conn
        finally:
            conn.close()


def _restrict_db_file_permissions(db_path: Path) -> None:
    """Sets the SQLite database file to owner-only read/write (0600); skipped on Windows, errors ignored."""
    if os.name == "nt":
        return
    try:
        os.chmod(db_path, 0o600)
    except OSError:
        pass


def init_db() -> None:
    """Initializes the SQLite database (WAL mode, schema) and ensures the default session row exists."""
    db_path = get_db_path()
    with _db_lock:
        _initialized_db_paths.discard(str(db_path.resolve()))
    with _write_tx() as conn:
        _ensure_default_row(conn)
    _restrict_db_file_permissions(db_path)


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


def _safe_nonneg_int(value: Any, default: int = 0, minimum: int = 0) -> int:
    """Safely coerces stored or fallback numeric values into an int >= minimum."""
    if value is None or isinstance(value, bool):
        return max(minimum, default)
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return max(minimum, default)


def _normalize_stats(raw: Any) -> Dict[str, Any]:
    base = default_stats()
    if not isinstance(raw, dict):
        return base
    base["totalAnswered"] = _safe_nonneg_int(raw.get("totalAnswered"), default=0)
    base["totalCorrect"] = _safe_nonneg_int(raw.get("totalCorrect"), default=0)
    base["examsAttempted"] = _safe_nonneg_int(raw.get("examsAttempted"), default=0)
    base["examsPassed"] = _safe_nonneg_int(raw.get("examsPassed"), default=0)
    cats = raw.get("categories")
    if isinstance(cats, dict):
        normalized_cats: Dict[str, Dict[str, int]] = {}
        for k, v in cats.items():
            if isinstance(v, dict):
                normalized_cats[str(k)] = {
                    "answered": _safe_nonneg_int(v.get("answered"), default=0),
                    "correct": _safe_nonneg_int(v.get("correct"), default=0),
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
        "count": _safe_nonneg_int(existing.get("count"), default=0) + 1,
        "date": now,
        "mastered": False,
    }


def _normalize_mistakes(raw: Any) -> Dict[str, Dict[str, Any]]:
    if not isinstance(raw, dict):
        return {}
    result: Dict[str, Dict[str, Any]] = {}
    for k, v in raw.items():
        qid = str(k).strip()
        if not qid:
            continue
        if isinstance(v, dict):
            result[qid] = {
                "count": _safe_nonneg_int(v.get("count"), default=1, minimum=1),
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


def _filter_user_answers(
    raw_answers: Any,
    known_question_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Filters exam userAnswers map to valid non-empty (and known, if provided) question IDs."""
    if not isinstance(raw_answers, dict):
        return {}
    cleaned: Dict[str, Any] = {}
    for k, v in raw_answers.items():
        qid = str(k).strip()
        if not qid:
            continue
        if known_question_ids is not None and qid not in known_question_ids:
            continue
        cleaned[qid] = v
    return cleaned


def _normalize_breakdown(raw: Any) -> Optional[Dict[str, Dict[str, int]]]:
    """Normalizes category breakdown counts as non-negative integers with correct <= total."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return {}
    normalized: Dict[str, Dict[str, int]] = {}
    for cat_key, cat_val in raw.items():
        cat_name = str(cat_key).strip()
        if not cat_name or not isinstance(cat_val, dict):
            continue
        total = _safe_nonneg_int(cat_val.get("total"), default=0)
        correct = _safe_nonneg_int(cat_val.get("correct"), default=0)
        if correct > total:
            correct = total
        normalized[cat_name] = {"total": total, "correct": correct}
    return normalized


def _compact_history_entry(
    entry: Dict[str, Any],
    known_question_ids: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """Converts `questions` list in an exam_history entry into compact `questionIds` (never storing unverified customQuestions)."""
    compact = copy.deepcopy(entry)
    questions = compact.pop("questions", None)
    if isinstance(questions, list):
        q_ids: List[str] = []
        for q in questions:
            if isinstance(q, dict) and q.get("id") is not None:
                qid_str = str(q["id"]).strip()
            elif q is not None:
                qid_str = str(q).strip()
            else:
                continue
            if qid_str and (known_question_ids is None or qid_str in known_question_ids):
                q_ids.append(qid_str)
        compact["questionIds"] = q_ids
    elif isinstance(compact.get("questionIds"), list):
        compact["questionIds"] = [
            str(qid).strip()
            for qid in compact["questionIds"]
            if str(qid).strip() and (known_question_ids is None or str(qid).strip() in known_question_ids)
        ]
    if "userAnswers" in compact:
        compact["userAnswers"] = _filter_user_answers(
            compact.get("userAnswers"),
            known_question_ids=known_question_ids,
        )
    if "breakdown" in compact:
        compact["breakdown"] = _normalize_breakdown(compact.get("breakdown"))
    compact.pop("customQuestions", None)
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
        _safe_nonneg_int(stats.get("totalAnswered"), default=0) > 0
        or _safe_nonneg_int(stats.get("examsAttempted"), default=0) > 0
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
                session_name = (
                    (user_row["name"] or "").strip()
                    or (user_row["email"] or "").strip()
                    or session_id
                )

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


def _clean_picture(picture: Optional[str]) -> Optional[str]:
    """Sanitizes stored or incoming avatar URLs via backend.auth.sanitize_avatar_url (returns None if invalid)."""
    from backend.auth import sanitize_avatar_url

    cleaned = sanitize_avatar_url(picture)
    return cleaned or None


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
    clean_name = (name or "").strip() or clean_email
    clean_picture = _clean_picture(picture)

    with _write_tx() as conn:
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
        row_keys = row.keys()
        return {
            "id": row["user_id"],
            "user_id": row["user_id"],
            "email": row["email"],
            "name": row["name"],
            "picture": _clean_picture(row["picture"]),
            "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
            "login_count": int(row["login_count"]) if "login_count" in row_keys and row["login_count"] is not None else 1,
        }


def get_user_by_id(user_id: str) -> Optional[Dict[str, Any]]:
    """Fetches a user profile by user_id (e.g. 'google:12345')."""
    clean_id = (user_id or "").strip()
    if not clean_id:
        return None
    with _read_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (clean_id,)
        ).fetchone()
        if row is None:
            return None
        row_keys = row.keys()
        return {
            "id": row["user_id"],
            "user_id": row["user_id"],
            "email": row["email"],
            "name": row["name"],
            "picture": _clean_picture(row["picture"]),
            "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
            "login_count": int(row["login_count"]) if "login_count" in row_keys and row["login_count"] is not None else 1,
        }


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

    with _read_conn() as conn:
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
                "picture": _clean_picture(row["picture"]),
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


def create_auth_session(
    jti_hash: str,
    user_id: str,
    expires_at: int,
    created_at: Optional[int] = None,
) -> None:
    """Persists a server-side auth session record and prunes expired session rows."""
    now_ts = int(time.time()) if created_at is None else int(created_at)
    with _write_tx() as conn:
        conn.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (int(time.time()),))
        conn.execute(
            """
            INSERT INTO auth_sessions (jti_hash, user_id, created_at, expires_at, revoked_at)
            VALUES (?, ?, ?, ?, NULL)
            """,
            (str(jti_hash), str(user_id), now_ts, int(expires_at)),
        )


def revoke_auth_session(jti_hash: str) -> bool:
    """Marks a server-side auth session as revoked immediately (e.g. on logout)."""
    clean_hash = str(jti_hash or "").strip()
    if not clean_hash:
        return False
    now_ts = int(time.time())
    with _write_tx() as conn:
        cur = conn.execute(
            """
            UPDATE auth_sessions
            SET revoked_at = COALESCE(revoked_at, ?)
            WHERE jti_hash = ?
            """,
            (now_ts, clean_hash),
        )
        return cur.rowcount > 0


def revoke_all_auth_sessions_for_user(user_id: str) -> int:
    """Revokes every still-active server-side session of one user (logout on all devices)."""
    clean_uid = str(user_id or "").strip()
    if not clean_uid:
        return 0
    now_ts = int(time.time())
    with _write_tx() as conn:
        cur = conn.execute(
            """
            UPDATE auth_sessions
            SET revoked_at = ?
            WHERE user_id = ? AND revoked_at IS NULL
            """,
            (now_ts, clean_uid),
        )
        return int(cur.rowcount or 0)


def prune_expired_auth_sessions() -> int:
    """Deletes expired server-side auth session records and returns the removed row count."""
    now_ts = int(time.time())
    with _write_tx() as conn:
        cur = conn.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now_ts,))
        return int(cur.rowcount or 0)


def get_active_auth_session_user(jti_hash: str, user_id: str) -> Optional[Dict[str, Any]]:
    """Checks that an auth_sessions row exists, is unrevoked and unexpired, and returns its user."""
    clean_hash = str(jti_hash or "").strip()
    clean_uid = str(user_id or "").strip()
    if not clean_hash or not clean_uid:
        return None
    now_ts = int(time.time())
    expired_hit = False
    with _read_conn() as conn:
        row = conn.execute(
            """
            SELECT
                u.user_id,
                u.email,
                u.name,
                u.picture,
                u.created_at,
                u.last_login_at,
                u.login_count,
                s.expires_at,
                s.revoked_at
            FROM auth_sessions s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.jti_hash = ? AND s.user_id = ?
            """,
            (clean_hash, clean_uid),
        ).fetchone()
        if row is None or row["revoked_at"] is not None:
            return None
        if int(row["expires_at"]) <= now_ts:
            expired_hit = True
        else:
            row_keys = row.keys()
            return {
                "id": row["user_id"],
                "user_id": row["user_id"],
                "email": row["email"],
                "name": row["name"],
                "picture": _clean_picture(row["picture"]),
                "created_at": row["created_at"],
                "last_login_at": row["last_login_at"],
                "login_count": int(row["login_count"]) if "login_count" in row_keys and row["login_count"] is not None else 1,
            }
    if expired_hit:
        with _write_tx() as conn:
            conn.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now_ts,))
    return None


def delete_user_and_session(user_id: str) -> bool:
    """Deletes a Google user profile, their auth_sessions, and their session_state row from SQLite."""
    clean_id = str(user_id or "").strip()
    if not clean_id or clean_id == DEFAULT_SESSION_ID:
        return False
    with _write_tx() as conn:
        existing = conn.execute(
            "SELECT 1 FROM users WHERE user_id = ?", (clean_id,)
        ).fetchone()
        if existing is None:
            return False
        conn.execute("DELETE FROM auth_sessions WHERE user_id = ?", (clean_id,))
        conn.execute("DELETE FROM session_state WHERE session_id = ?", (clean_id,))
        conn.execute("DELETE FROM issued_exams WHERE session_id = ?", (clean_id,))
        conn.execute("DELETE FROM users WHERE user_id = ?", (clean_id,))
        return True


def get_session(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Reads full session state from SQLite."""
    with _read_conn() as conn:
        row = conn.execute(
            "SELECT * FROM session_state WHERE session_id = ?", (session_id,)
        ).fetchone()
        if row is not None:
            return _row_to_session_dict(row, conn=conn)

    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        return _row_to_session_dict(row, conn=conn)


def update_learn_position(
    scope: Optional[str] = None,
    category: Optional[str] = None,
    current_index: Optional[int] = None,
    current_question_id: Optional[str] = None,
    update_question_id: bool = False,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Updates learn mode position filters and current question index."""
    with _write_tx() as conn:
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
        return _save_state(conn, state, session_id)


LEARN_REPEAT_WINDOW_SECONDS = 60


def record_learn_answer(
    question_id: str,
    selected_option: str,
    is_correct: bool,
    category: Optional[str] = None,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Records an answer in learn mode, updating answeredMap, stats, and mistakes if wrong.

    An identical repeat (same question, same option) inside LEARN_REPEAT_WINDOW_SECONDS is not counted again.
    """
    now = utc_now_iso()
    qid_str = str(question_id)
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)

        previous = state["learn_state"]["answeredMap"].get(qid_str)
        if isinstance(previous, dict) and str(previous.get("selectedOption")) == str(selected_option):
            prev_dt = _parse_iso_utc(previous.get("updatedAt"))
            now_dt = datetime.now(timezone.utc)
            if prev_dt is not None and 0 <= (now_dt - prev_dt).total_seconds() <= LEARN_REPEAT_WINDOW_SECONDS:
                state["learn_state"]["currentQuestionId"] = qid_str
                return _save_state(conn, state, session_id)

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

        return _save_state(conn, state, session_id)


def add_mistake(question_id: str, session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Adds or increments a mistake entry for a single question."""
    return add_mistakes_batch([question_id], session_id=session_id)


def add_mistakes_batch(question_ids: List[str], session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Adds or increments mistake entries for a batch of question IDs."""
    now = utc_now_iso()
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)
        for qid in question_ids:
            qid_str = str(qid).strip()
            if not qid_str:
                continue
            _record_mistake_entry(state["mistakes"], qid_str, now)
        return _save_state(conn, state, session_id)


def remove_mistake(question_id: str, session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Removes a question from mistakes."""
    qid_str = str(question_id).strip()
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)
        state["mistakes"].pop(qid_str, None)
        return _save_state(conn, state, session_id)


def clear_mistakes(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Clears all mistakes."""
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)
        state["mistakes"] = {}
        return _save_state(conn, state, session_id)


def toggle_bookmark(question_id: str, session_id: str = DEFAULT_SESSION_ID) -> Tuple[Dict[str, Any], bool]:
    """Toggles a question ID in bookmarks and returns (session_state, is_bookmarked)."""
    qid_str = str(question_id).strip()
    with _write_tx() as conn:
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
        return saved, is_bookmarked


def set_active_exam(
    active_exam: Optional[Dict[str, Any]],
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Saves or clears the active in-progress exam."""
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)
        if active_exam is not None:
            exam_copy = copy.deepcopy(active_exam)
            exam_copy["updatedAt"] = utc_now_iso()
            state["active_exam"] = exam_copy
        else:
            state["active_exam"] = None
        return _save_state(conn, state, session_id)


class IssuedExamNotFound(LookupError):
    """The exam id was never issued by the server for this session."""


class IssuedExamAlreadyCompleted(RuntimeError):
    """The server-issued exam was already completed once."""


ISSUED_EXAM_RETENTION_SECONDS = 7 * 24 * 3600


def issue_exam(
    session_id: str,
    exam_id: str,
    scope: str,
    question_ids: List[str],
    duration_seconds: int,
    issued_at: Optional[int] = None,
) -> Dict[str, Any]:
    """Records an exam generated by the server (the only exams the API will accept later)."""
    now_ts = int(time.time()) if issued_at is None else int(issued_at)
    with _write_tx() as conn:
        conn.execute("DELETE FROM issued_exams WHERE issued_at < ?", (now_ts - ISSUED_EXAM_RETENTION_SECONDS,))
        conn.execute(
            """
            INSERT INTO issued_exams (session_id, exam_id, scope, question_ids, duration_seconds, issued_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                str(session_id),
                str(exam_id),
                str(scope),
                json.dumps([str(q) for q in question_ids], ensure_ascii=False),
                int(duration_seconds),
                now_ts,
            ),
        )
    return {"exam_id": str(exam_id), "issued_at": now_ts}


def get_issued_exam(session_id: str, exam_id: str) -> Optional[Dict[str, Any]]:
    """Returns the server record of an issued exam for one session, or None."""
    with _read_conn() as conn:
        row = conn.execute(
            """
            SELECT exam_id, scope, question_ids, duration_seconds, issued_at, completed_at
            FROM issued_exams WHERE session_id = ? AND exam_id = ?
            """,
            (str(session_id), str(exam_id)),
        ).fetchone()
    if row is None:
        return None
    return {
        "exam_id": row["exam_id"],
        "scope": row["scope"],
        "question_ids": _safe_json_loads(row["question_ids"], []),
        "duration_seconds": int(row["duration_seconds"]),
        "issued_at": int(row["issued_at"]),
        "completed_at": row["completed_at"],
    }


def complete_issued_exam(
    exam_id: str,
    history_entry: Dict[str, Any],
    question_outcomes: List[Dict[str, Any]],
    passed: bool,
    known_question_ids: Optional[Set[str]] = None,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Claims an issued exam exactly once and finalizes it in the same transaction."""
    with _write_tx() as conn:
        row = conn.execute(
            "SELECT completed_at FROM issued_exams WHERE session_id = ? AND exam_id = ?",
            (str(session_id), str(exam_id)),
        ).fetchone()
        if row is None:
            raise IssuedExamNotFound(exam_id)
        if row["completed_at"] is not None:
            raise IssuedExamAlreadyCompleted(exam_id)
        conn.execute(
            "UPDATE issued_exams SET completed_at = ? WHERE session_id = ? AND exam_id = ?",
            (int(time.time()), str(session_id), str(exam_id)),
        )
        return _complete_exam_in_tx(conn, history_entry, question_outcomes, passed, known_question_ids, session_id)


def complete_exam(
    history_entry: Dict[str, Any],
    question_outcomes: List[Dict[str, Any]],
    passed: bool,
    known_question_ids: Optional[Set[str]] = None,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Finalizes an exam: stores compact entry in exam_history, updates stats & mistakes, clears active_exam."""
    with _write_tx() as conn:
        return _complete_exam_in_tx(conn, history_entry, question_outcomes, passed, known_question_ids, session_id)


def _complete_exam_in_tx(
    conn: sqlite3.Connection,
    history_entry: Dict[str, Any],
    question_outcomes: List[Dict[str, Any]],
    passed: bool,
    known_question_ids: Optional[Set[str]],
    session_id: str,
) -> Dict[str, Any]:
    now = utc_now_iso()
    compact_entry = _compact_history_entry(history_entry, known_question_ids=known_question_ids)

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

    return _save_state(conn, state, session_id)


def reset_stats(
    include_history: bool = False,
    session_id: str = DEFAULT_SESSION_ID,
) -> Dict[str, Any]:
    """Resets user statistics and optionally clears exam history."""
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)
        state["stats"] = default_stats()
        if include_history:
            state["exam_history"] = []
        return _save_state(conn, state, session_id)


def _reset_session_in_tx(conn: sqlite3.Connection, session_id: str) -> Dict[str, Any]:
    """Atomically resets learning/exam progress for session_id inside _write_tx(), preserving theme."""
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO session_state (
            session_id, stats, mistakes, bookmarks, learn_state,
            active_exam, exam_history, theme, updated_at
        ) VALUES (?, ?, ?, ?, ?, NULL, ?, NULL, ?)
        ON CONFLICT(session_id) DO UPDATE SET
            stats = excluded.stats,
            mistakes = excluded.mistakes,
            bookmarks = excluded.bookmarks,
            learn_state = excluded.learn_state,
            active_exam = NULL,
            exam_history = excluded.exam_history,
            updated_at = excluded.updated_at
        """,
        (
            session_id,
            json.dumps(default_stats(), ensure_ascii=False),
            json.dumps({}, ensure_ascii=False),
            json.dumps([], ensure_ascii=False),
            json.dumps(default_learn_state(), ensure_ascii=False),
            json.dumps([], ensure_ascii=False),
            now,
        ),
    )
    row = conn.execute(
        "SELECT * FROM session_state WHERE session_id = ?", (session_id,)
    ).fetchone()
    return _row_to_session_dict(row, conn=conn)


def reset_existing_user_session(user_id: str) -> Optional[Dict[str, Any]]:
    """Atomically verifies user existence and resets their session_state without creating orphan rows."""
    clean_id = (user_id or "").strip()
    if not clean_id or clean_id == DEFAULT_SESSION_ID:
        return None
    with _write_tx() as conn:
        existing = conn.execute(
            "SELECT 1 FROM users WHERE user_id = ?", (clean_id,)
        ).fetchone()
        if existing is None:
            return None
        return _reset_session_in_tx(conn, clean_id)


def reset_session(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Resets all learning/exam progress for the given session while preserving theme & user account."""
    with _write_tx() as conn:
        return _reset_session_in_tx(conn, session_id)


def clear_exam_history(session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Clears completed exam history."""
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)
        state["exam_history"] = []
        return _save_state(conn, state, session_id)


def set_theme(theme: Optional[str], session_id: str = DEFAULT_SESSION_ID) -> Dict[str, Any]:
    """Saves theme preference ('light', 'dark', or None)."""
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row)
        state["theme"] = theme if theme in {"light", "dark"} else None
        return _save_state(conn, state, session_id)


def import_session_data(
    payload: Dict[str, Any],
    known_question_ids: Optional[Set[str]] = None,
    session_id: str = DEFAULT_SESSION_ID,
) -> Tuple[Dict[str, Any], bool]:
    """One-time migration from localStorage when the server session is empty."""
    with _write_tx() as conn:
        row = _ensure_default_row(conn, session_id)
        state = _row_to_session_dict(row, conn=conn)
        if not state["is_empty"]:
            return state, False

        if "stats" in payload and payload["stats"] is not None:
            state["stats"] = _normalize_stats(payload["stats"])
        if "mistakes" in payload and payload["mistakes"] is not None:
            norm_mistakes = _normalize_mistakes(payload["mistakes"])
            if known_question_ids is not None:
                norm_mistakes = {k: v for k, v in norm_mistakes.items() if k in known_question_ids}
            state["mistakes"] = norm_mistakes
        if "bookmarks" in payload and payload["bookmarks"] is not None:
            norm_bookmarks = _normalize_bookmarks(payload["bookmarks"])
            if known_question_ids is not None:
                norm_bookmarks = [b for b in norm_bookmarks if b in known_question_ids]
            state["bookmarks"] = norm_bookmarks
        if "learn_state" in payload and payload["learn_state"] is not None:
            norm_learn = _normalize_learn_state(payload["learn_state"])
            if known_question_ids is not None:
                norm_learn["answeredMap"] = {
                    k: v for k, v in norm_learn.get("answeredMap", {}).items() if k in known_question_ids
                }
                if norm_learn.get("currentQuestionId") not in known_question_ids:
                    norm_learn["currentQuestionId"] = None
            state["learn_state"] = norm_learn
        if "active_exam" in payload and isinstance(payload["active_exam"], dict):
            active_exam = copy.deepcopy(payload["active_exam"])
            if "userAnswers" in active_exam:
                active_exam["userAnswers"] = _filter_user_answers(
                    active_exam.get("userAnswers"),
                    known_question_ids=known_question_ids,
                )
            state["active_exam"] = active_exam
        if "exam_history" in payload and payload["exam_history"] is not None:
            raw_hist = _normalize_exam_history(payload["exam_history"])
            state["exam_history"] = [
                _compact_history_entry(entry, known_question_ids=known_question_ids)
                for entry in raw_hist
            ]
        if "theme" in payload and payload["theme"] in {"light", "dark"}:
            state["theme"] = payload["theme"]

        saved = _save_state(conn, state, session_id)
        return saved, True
