"""Helpers for tests that need a server-issued exam (the record GET /api/exam writes)."""

from typing import Iterable, Optional

from fastapi.testclient import TestClient

from backend import auth, database


def session_id_for_client(client: TestClient) -> str:
    """Session that the client's cookies resolve to: the signed-in user, or the default anonymous session."""
    payload = auth.verify_cookie_payload(client.cookies.get(auth.SESSION_COOKIE_NAME))
    if payload and payload.get("uid"):
        return str(payload["uid"])
    return database.DEFAULT_SESSION_ID


def issue_exam_record(
    client: TestClient,
    exam_id: str,
    question_ids: Iterable[object],
    scope: str = "ALL",
    duration_seconds: int = 20 * 60,
    issued_at: Optional[int] = None,
) -> str:
    """Stores an issued-exam record for the client's session and returns the exam id."""
    database.issue_exam(
        session_id=session_id_for_client(client),
        exam_id=exam_id,
        scope=scope,
        question_ids=[str(q).strip() for q in question_ids],
        duration_seconds=duration_seconds,
        issued_at=issued_at,
    )
    return exam_id
