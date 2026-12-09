from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import copy
import hmac
import json
import logging
import os
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend import auth, database
from backend.models import (
    ActiveExamPayload,
    AdminDashboardResponse,
    AuthMeResponse,
    AuthUser,
    CategoryInfo,
    DemoResponse,
    ExamCompleteRequest,
    ExamResponse,
    HealthResponse,
    LearnAnswerRequest,
    LearnPositionUpdate,
    MistakesBatchRequest,
    SessionImportRequest,
    SessionStateResponse,
    ThemeUpdateRequest,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("sep_backend")

# Base paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
QUESTIONS_FILE = DATA_DIR / "questions.json"
STATIC_DIR = PROJECT_ROOT / "static"

APP_VERSION = "1.3.0"
VALID_SCOPES = {"E", "D", "ALL"}
MAX_ACTIVE_EXAM_BYTES = 256 * 1024  # 256 KB

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.tailwindcss.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "img-src 'self' data: https://lh3.googleusercontent.com; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'"
)

# In-memory cache for questions with auto-reload support
_questions_cache: List[Dict[str, Any]] = []
_last_loaded_mtime: float = 0.0


def load_questions_data() -> List[Dict[str, Any]]:
    """Loads questions from questions.json, with automatic reloading if the file changed."""
    global _questions_cache, _last_loaded_mtime

    if not QUESTIONS_FILE.exists():
        logger.warning(f"Questions file not found at {QUESTIONS_FILE}")
        return _questions_cache

    try:
        current_mtime = QUESTIONS_FILE.stat().st_mtime
        if not _questions_cache or current_mtime > _last_loaded_mtime:
            with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    _questions_cache = data
                elif isinstance(data, dict) and "questions" in data:
                    _questions_cache = data["questions"]
                else:
                    _questions_cache = []
            _last_loaded_mtime = current_mtime
            logger.info(f"Loaded {len(_questions_cache)} questions from {QUESTIONS_FILE}")
    except Exception as e:
        logger.error(f"Error loading questions from {QUESTIONS_FILE}: {e}")

    return _questions_cache


def _get_questions_lookup() -> Dict[str, Dict[str, Any]]:
    """Returns a lookup mapping stringified question ID -> question dictionary."""
    return {
        str(q.get("id")).strip(): q
        for q in load_questions_data()
        if q.get("id") is not None
    }


def _hydrate_session_response(state: Dict[str, Any]) -> SessionStateResponse:
    """Hydrates compact exam_history entries (questionIds) back to full questions for API compatibility."""
    hydrated = copy.deepcopy(state)
    history = hydrated.get("exam_history")
    if isinstance(history, list) and history:
        q_lookup = _get_questions_lookup()
        hydrated_history: List[Dict[str, Any]] = []
        for entry in history:
            if not isinstance(entry, dict):
                continue
            item = dict(entry)
            if "questionIds" in item and isinstance(item["questionIds"], list):
                custom_map = item.pop("customQuestions", {})
                if not isinstance(custom_map, dict):
                    custom_map = {}
                full_questions: List[Dict[str, Any]] = []
                for qid in item["questionIds"]:
                    qid_str = str(qid).strip()
                    if qid_str in q_lookup:
                        full_questions.append(q_lookup[qid_str])
                    elif qid_str in custom_map:
                        full_questions.append(custom_map[qid_str])
                item["questions"] = full_questions
            hydrated_history.append(item)
        hydrated["exam_history"] = hydrated_history

    return SessionStateResponse(**hydrated)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan handler for FastAPI application initialization."""
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    load_questions_data()
    database.init_db()
    yield


app = FastAPI(
    title="Elektryk SEP G1 - Portal Egzaminacyjny",
    description="API przygotowujące do egzaminu SEP Grupa 1 (Eksploatacja E, Dozór D, ALL)",
    version=APP_VERSION,
    lifespan=lifespan,
)

# CORS configuration (same-origin by default; optional comma-separated ALLOWED_ORIGINS)
_allowed_origins_raw = os.environ.get("ALLOWED_ORIGINS", "").strip()
ALLOWED_ORIGINS = [
    origin.strip() for origin in _allowed_origins_raw.split(",") if origin.strip()
] if _allowed_origins_raw else []

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept"],
)


# Security and Cache Headers Middleware
@app.middleware("http")
async def add_security_and_cache_headers(request: Request, call_next):
    response = await call_next(request)

    # Modern security headers
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

    path = request.url.path
    is_docs_route = (
        path.startswith("/docs")
        or path.startswith("/redoc")
        or path == "/openapi.json"
    )
    if not is_docs_route:
        response.headers["Content-Security-Policy"] = CSP_POLICY

    # Cache control policies
    if path == "/" or path.endswith(".html"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif path.startswith("/static/"):
        # Static assets (css, js, vendor) can be cached by browser
        response.headers["Cache-Control"] = "public, max-age=3600"
    elif path.startswith("/api/session") or path.startswith("/api/auth"):
        # Session and auth state must never be served from stale browser/proxy cache
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    elif path.startswith("/api/"):
        # API calls should return fresh data
        response.headers["Cache-Control"] = "no-cache, must-revalidate"

    return response


# ============================================================================
# Core Health, Categories, Questions & Exam Endpoints
# ============================================================================


@app.get("/api/health", response_model=HealthResponse)
def get_health() -> HealthResponse:
    """Returns application health status and question count."""
    questions = load_questions_data()
    categories = {q.get("category", "Inne") for q in questions if "category" in q}
    return HealthResponse(
        status="ok",
        question_count=len(questions),
        categories_count=len(categories),
        version=APP_VERSION,
    )


@app.get("/api/categories", response_model=List[CategoryInfo])
def get_categories() -> List[CategoryInfo]:
    """Returns all unique category names with question counts and breakdown by scope."""
    questions = load_questions_data()
    cat_map: Dict[str, Dict[str, Any]] = {}

    for q in questions:
        cat = q.get("category", "Inne")
        scope = (q.get("scope") or "ALL").upper()
        if cat not in cat_map:
            cat_map[cat] = {"count": 0, "scopes": {}}
        cat_map[cat]["count"] += 1
        cat_map[cat]["scopes"][scope] = cat_map[cat]["scopes"].get(scope, 0) + 1

    result = [
        CategoryInfo(category=cat, count=data["count"], scopes=data["scopes"])
        for cat, data in sorted(cat_map.items())
    ]
    return result


@app.get("/api/questions", response_model=List[Dict[str, Any]])
def get_questions(
    scope: Optional[str] = Query(None, description="Scope filter: E, D, ALL"),
    category: Optional[str] = Query(None, description="Category name filter"),
    search: Optional[str] = Query(None, description="Search term in question text, options, explanations"),
    exact_scope: bool = Query(False, description="Exact scope match only (default false allows general questions)"),
) -> List[Dict[str, Any]]:
    """Fetches questions filtered by scope, category, and/or search term."""
    questions = load_questions_data()
    filtered = questions

    # Filter by scope with validation
    if scope is not None:
        target_scope = scope.strip().upper()
        if target_scope and target_scope not in VALID_SCOPES:
            raise HTTPException(
                status_code=400,
                detail=f"Nieprawidłowy zakres '{scope}'. Dopuszczalne wartości to: E, D, ALL.",
            )

        if target_scope:
            if exact_scope:
                filtered = [q for q in filtered if (q.get("scope") or "").upper() == target_scope]
            else:
                if target_scope == "ALL":
                    pass
                elif target_scope == "E":
                    filtered = [q for q in filtered if (q.get("scope") or "").upper() in ["E", "ALL"]]
                elif target_scope == "D":
                    filtered = [q for q in filtered if (q.get("scope") or "").upper() in ["D", "ALL"]]
                else:
                    filtered = [q for q in filtered if (q.get("scope") or "").upper() == target_scope]

    # Filter by category
    if category:
        target_cat = category.strip().lower()
        filtered = [q for q in filtered if q.get("category", "").strip().lower() == target_cat]

    # Filter by search term
    if search:
        term = search.strip().lower()
        if term:
            def matches_search(q: Dict[str, Any]) -> bool:
                dumped = json.dumps(q, ensure_ascii=False).lower()
                return term in dumped

            filtered = [q for q in filtered if matches_search(q)]

    return filtered


@app.get("/api/questions/{question_id}", response_model=Dict[str, Any])
def get_question_by_id(question_id: str) -> Dict[str, Any]:
    """Returns a single question by ID (string or integer)."""
    questions = load_questions_data()
    target_id_str = str(question_id).strip()

    for q in questions:
        if str(q.get("id")).strip() == target_id_str:
            return q

    raise HTTPException(status_code=404, detail=f"Question with ID '{question_id}' not found")


def _select_balanced_questions(
    eligible: List[Dict[str, Any]],
    count: int,
) -> List[Dict[str, Any]]:
    """Selects up to `count` unique questions balanced round-robin across categories."""
    if not eligible or count <= 0:
        return []

    by_category: Dict[str, List[Dict[str, Any]]] = {}
    for q in eligible:
        cat = q.get("category", "Ogólne")
        by_category.setdefault(cat, []).append(q)

    for cat in by_category:
        random.shuffle(by_category[cat])

    categories = list(by_category.keys())
    random.shuffle(categories)

    selected: List[Dict[str, Any]] = []
    selected_ids: Set[str] = set()
    target_count = min(count, len(eligible))
    cat_indexes = {cat: 0 for cat in categories}

    added_in_round = True
    while len(selected) < target_count and added_in_round:
        added_in_round = False
        for cat in categories:
            if len(selected) >= target_count:
                break
            idx = cat_indexes[cat]
            if idx < len(by_category[cat]):
                q = by_category[cat][idx]
                cat_indexes[cat] += 1
                q_id = str(q.get("id"))
                if q_id not in selected_ids:
                    selected.append(q)
                    selected_ids.add(q_id)
                    added_in_round = True

    if len(selected) < target_count:
        remaining = [q for q in eligible if str(q.get("id")) not in selected_ids]
        random.shuffle(remaining)
        selected.extend(remaining[: target_count - len(selected)])

    random.shuffle(selected)
    return selected


@app.get("/api/demo", response_model=DemoResponse)
def get_demo_questions(
    count: int = Query(5, ge=3, le=8, description="Sample demo question count (3-8)"),
) -> DemoResponse:
    """Returns a small representative sample of questions for unauthenticated landing page demo mode."""
    questions = load_questions_data()
    categories = {q.get("category", "Inne") for q in questions if "category" in q}
    selected = _select_balanced_questions(list(questions), count)
    return DemoResponse(
        total=len(selected),
        total_bank_questions=len(questions),
        total_categories=len(categories),
        questions=selected,
    )


@app.get("/api/exam", response_model=ExamResponse)
def get_exam(
    scope: str = Query("ALL", description="Exam scope: E, D, ALL"),
    count: int = Query(15, ge=1, le=50, description="Total question count for exam (1-50)"),
) -> ExamResponse:
    """Generates a balanced random exam of specified count (default 15) for given scope."""
    target_scope = scope.strip().upper()
    if target_scope not in VALID_SCOPES:
        raise HTTPException(
            status_code=400,
            detail=f"Nieprawidłowy zakres egzaminu '{scope}'. Dopuszczalne wartości: E, D, ALL.",
        )

    questions = load_questions_data()

    # Determine eligible questions strictly for the requested scope
    if target_scope == "E":
        eligible = [q for q in questions if (q.get("scope") or "").upper() in ["E", "ALL"]]
    elif target_scope == "D":
        eligible = [q for q in questions if (q.get("scope") or "").upper() in ["D", "ALL"]]
    else:
        eligible = list(questions)

    selected = _select_balanced_questions(eligible, count)

    return ExamResponse(
        scope=target_scope,
        total=len(selected),
        duration_minutes=20,
        passing_score_percent=80,
        questions=selected,
    )


# ============================================================================
# Google OAuth2 Authentication & Multi-User Session Context
# ============================================================================


@dataclass
class SessionContext:
    session_id: str
    session_name: str
    authenticated: bool
    user: Optional[Dict[str, Any]] = None


def _get_authenticated_user(request: Request) -> Optional[Dict[str, Any]]:
    """Extracts and verifies the signed session cookie and fetches the user from SQLite."""
    raw_cookie = request.cookies.get(auth.SESSION_COOKIE_NAME)
    payload = auth.verify_cookie_payload(raw_cookie)
    if not payload:
        return None
    uid = payload.get("uid")
    if not uid:
        return None
    return database.get_user_by_id(str(uid))


def resolve_session_context(request: Request) -> SessionContext:
    """Resolves the active user's isolated session_id, enforcing 401 when auth is required."""
    user = _get_authenticated_user(request)
    if user is not None:
        return SessionContext(
            session_id=user["id"],
            session_name=user.get("name") or user.get("email") or user["id"],
            authenticated=True,
            user=user,
        )

    if auth.is_auth_required():
        raise HTTPException(
            status_code=401,
            detail="Wymagane logowanie przez konto Google.",
        )

    return SessionContext(
        session_id=database.DEFAULT_SESSION_ID,
        session_name=database.DEFAULT_SESSION_NAME,
        authenticated=False,
        user=None,
    )


def _auth_error_redirect(request: Request, error_code: str) -> RedirectResponse:
    resp = RedirectResponse(url=f"/?auth_error={quote(error_code)}", status_code=302)
    resp.delete_cookie(
        key=auth.OAUTH_STATE_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=auth.is_https_request(request),
    )
    return resp


@app.get("/api/auth/me", response_model=AuthMeResponse)
def get_auth_me(request: Request) -> AuthMeResponse:
    """Returns current authentication status and user profile without exposing secrets."""
    user = _get_authenticated_user(request)
    auth_user = (
        AuthUser(
            id=user["id"],
            email=user["email"],
            name=user.get("name"),
            picture=user.get("picture"),
            is_admin=auth.is_admin_email(user.get("email")),
        )
        if user is not None
        else None
    )
    return AuthMeResponse(
        authenticated=user is not None,
        auth_required=auth.is_auth_required(),
        google_enabled=auth.is_google_enabled(),
        user=auth_user,
    )


@app.get("/api/auth/google/login")
def get_auth_google_login(request: Request):
    """Initiates Google OAuth 2.0 Authorization Code + PKCE S256 login flow."""
    if not auth.is_google_enabled():
        raise HTTPException(
            status_code=503,
            detail="Logowanie Google OAuth nie jest skonfigurowane na serwerze (brak GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).",
        )

    redirect_uri = auth.get_redirect_uri(request)
    state = auth.secrets.token_urlsafe(32)
    code_verifier, code_challenge = auth.generate_pkce_pair()

    signed_state = auth.sign_cookie_payload(
        {
            "state": state,
            "code_verifier": code_verifier,
            "redirect_uri": redirect_uri,
        },
        ttl_seconds=auth.OAUTH_STATE_TTL_SECONDS,
    )

    auth_url = auth.build_google_authorize_url(
        redirect_uri=redirect_uri,
        state=state,
        code_challenge=code_challenge,
    )

    response = RedirectResponse(url=auth_url, status_code=302)
    response.set_cookie(
        key=auth.OAUTH_STATE_COOKIE_NAME,
        value=signed_state,
        max_age=auth.OAUTH_STATE_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=auth.is_https_request(request),
        path="/",
    )
    return response


@app.get("/api/auth/google/callback")
async def get_auth_google_callback(
    request: Request,
    code: Optional[str] = Query(None),
    state: Optional[str] = Query(None),
    error: Optional[str] = Query(None),
):
    """Handles Google OAuth 2.0 callback, verifies state & PKCE, and issues signed session cookie."""
    if error:
        return _auth_error_redirect(request, error)

    if not code or not state:
        return _auth_error_redirect(request, "missing_params")

    raw_oauth_cookie = request.cookies.get(auth.OAUTH_STATE_COOKIE_NAME)
    oauth_payload = auth.verify_cookie_payload(raw_oauth_cookie)
    if not oauth_payload:
        return _auth_error_redirect(request, "invalid_state")

    expected_state = str(oauth_payload.get("state") or "")
    code_verifier = str(oauth_payload.get("code_verifier") or "")
    redirect_uri = str(oauth_payload.get("redirect_uri") or auth.get_redirect_uri(request))

    if not expected_state or not hmac.compare_digest(expected_state, str(state)):
        return _auth_error_redirect(request, "invalid_state")

    if not auth.is_google_enabled():
        return _auth_error_redirect(request, "oauth_not_configured")

    try:
        profile, err_code = await auth.exchange_code_for_userinfo(
            code=code,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
        )
    except Exception as exc:
        logger.error(f"Google OAuth callback error: {exc}")
        return _auth_error_redirect(request, "oauth_failed")

    if err_code or not profile:
        return _auth_error_redirect(request, err_code or "oauth_failed")

    user = database.upsert_google_user(
        sub=profile["sub"],
        email=profile["email"],
        name=profile.get("name"),
        picture=profile.get("picture"),
    )

    signed_session = auth.sign_cookie_payload(
        {"uid": user["id"]},
        ttl_seconds=auth.SESSION_TTL_SECONDS,
    )

    is_https = auth.is_https_request(request)
    response = RedirectResponse(url="/", status_code=302)
    response.delete_cookie(
        key=auth.OAUTH_STATE_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    response.set_cookie(
        key=auth.SESSION_COOKIE_NAME,
        value=signed_session,
        max_age=auth.SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )
    return response


@app.post("/api/auth/logout")
def post_auth_logout(request: Request):
    """Logs out the user by clearing the signed session cookie."""
    response = JSONResponse(content={"status": "ok", "authenticated": False})
    response.delete_cookie(
        key=auth.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=auth.is_https_request(request),
    )
    return response


# ============================================================================
# Admin Panel Endpoints (Requires Authenticated Admin Email via ADMIN_EMAILS)
# ============================================================================


def resolve_admin_context(request: Request) -> SessionContext:
    """Requires an authenticated Google user whose email is listed in ADMIN_EMAILS."""
    user = _get_authenticated_user(request)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Wymagane logowanie przez konto Google.",
        )
    if not auth.is_admin_email(user.get("email")):
        raise HTTPException(
            status_code=403,
            detail="Brak uprawnień administratora. Dodaj swój adres e-mail do ADMIN_EMAILS w .env.",
        )
    return SessionContext(
        session_id=user["id"],
        session_name=user.get("name") or user.get("email") or user["id"],
        authenticated=True,
        user=user,
    )


@app.get("/api/admin/users", response_model=AdminDashboardResponse)
def get_admin_users(
    ctx: SessionContext = Depends(resolve_admin_context),
) -> AdminDashboardResponse:
    """Returns aggregate user statistics and user roster with activity metrics."""
    data = database.list_users_with_stats(admin_emails=auth.get_admin_emails())
    return AdminDashboardResponse(**data)


@app.post("/api/admin/users/{user_id}/reset")
def post_admin_reset_user(
    user_id: str,
    ctx: SessionContext = Depends(resolve_admin_context),
):
    """Resets learning/exam progress for the given user while keeping their Google account."""
    target = database.get_user_by_id(user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
    database.reset_session(session_id=user_id)
    return {"status": "ok", "user_id": user_id, "reset": True}


@app.delete("/api/admin/users/{user_id}")
def delete_admin_user(
    user_id: str,
    ctx: SessionContext = Depends(resolve_admin_context),
):
    """Deletes the given user account and all associated session data from SQLite."""
    if user_id == ctx.session_id:
        raise HTTPException(
            status_code=400,
            detail="Nie możesz usunąć aktualnie zalogowanego konta administratora.",
        )
    deleted = database.delete_user_and_session(user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
    return {"status": "ok", "user_id": user_id, "deleted": True}


# ============================================================================
# Persistent Server Session Endpoints (SQLite - per-user or "default" session)
# ============================================================================


@app.get("/api/session", response_model=SessionStateResponse)
def get_session_state(ctx: SessionContext = Depends(resolve_session_context)) -> SessionStateResponse:
    """Returns full persistent session state from SQLite for the active user/session."""
    state = database.get_session(session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.put("/api/session/learn-position", response_model=SessionStateResponse)
def update_learn_position(
    payload: LearnPositionUpdate,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Updates learn mode filters (scope, category) and current question position."""
    scope_val = None
    if payload.scope is not None:
        scope_val = payload.scope.strip().upper()
        if scope_val not in VALID_SCOPES:
            raise HTTPException(
                status_code=400,
                detail=f"Nieprawidłowy zakres '{payload.scope}'. Dopuszczalne wartości: E, D, ALL.",
            )

    if payload.currentIndex is not None and payload.currentIndex < 0:
        raise HTTPException(
            status_code=400,
            detail="Indeks pytania (currentIndex) nie może być ujemny.",
        )

    update_qid = "currentQuestionId" in payload.model_fields_set
    qid_str = str(payload.currentQuestionId) if payload.currentQuestionId is not None else None

    state = database.update_learn_position(
        scope=scope_val,
        category=payload.category,
        current_index=payload.currentIndex,
        current_question_id=qid_str,
        update_question_id=update_qid,
        session_id=ctx.session_id,
    )
    return _hydrate_session_response(state)


@app.post("/api/session/learn-answer", response_model=SessionStateResponse)
def post_learn_answer(
    payload: LearnAnswerRequest,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Saves an answer from Learn Mode, validating correctness server-side when question exists."""
    qid_str = str(payload.questionId).strip()
    q_lookup = _get_questions_lookup()
    matched_q = q_lookup.get(qid_str)

    if matched_q is not None:
        # Always compute correctness and category authoritatively on the server
        is_correct = str(payload.selectedOption).strip() == str(matched_q.get("correct_option_id")).strip()
        category = matched_q.get("category")
    else:
        is_correct = bool(payload.isCorrect) if payload.isCorrect is not None else False
        category = payload.category

    state = database.record_learn_answer(
        question_id=qid_str,
        selected_option=str(payload.selectedOption),
        is_correct=bool(is_correct),
        category=category,
        session_id=ctx.session_id,
    )
    return _hydrate_session_response(state)


@app.post("/api/session/mistakes/batch", response_model=SessionStateResponse)
def post_mistakes_batch(
    payload: MistakesBatchRequest,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Batch-adds a list of question IDs to mistakes."""
    qids = [str(qid) for qid in payload.question_ids]
    state = database.add_mistakes_batch(qids, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.post("/api/session/mistakes/{question_id}", response_model=SessionStateResponse)
def post_mistake(
    question_id: str,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Adds or increments a mistake entry for a question ID."""
    state = database.add_mistake(question_id, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.delete("/api/session/mistakes/{question_id}", response_model=SessionStateResponse)
def delete_mistake(
    question_id: str,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Removes a question ID from mistakes."""
    state = database.remove_mistake(question_id, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.delete("/api/session/mistakes", response_model=SessionStateResponse)
def delete_all_mistakes(
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Clears all mistakes from the session."""
    state = database.clear_mistakes(session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.post("/api/session/bookmarks/{question_id}/toggle", response_model=SessionStateResponse)
def post_toggle_bookmark(
    question_id: str,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Toggles a question ID in bookmarks and returns updated session state."""
    state, is_bookmarked = database.toggle_bookmark(question_id, session_id=ctx.session_id)
    state["bookmarked"] = is_bookmarked
    return _hydrate_session_response(state)


@app.put("/api/session/active-exam", response_model=SessionStateResponse)
@app.post("/api/session/active-exam", response_model=SessionStateResponse)
async def put_active_exam(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Saves or clears (active_exam: null) an ongoing exam on the server with size and schema validation."""
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > MAX_ACTIVE_EXAM_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Przekroczono maksymalny dozwolony rozmiar danych egzaminu (256 KB).",
        )

    raw_body = await request.body()
    if len(raw_body) > MAX_ACTIVE_EXAM_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Przekroczono maksymalny dozwolony rozmiar danych egzaminu (256 KB).",
        )

    if not raw_body or not raw_body.strip():
        active_exam = None
    else:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=400, detail="Nieprawidłowy format JSON dla active-exam.")

        if parsed is None:
            active_exam = None
        elif isinstance(parsed, dict):
            if "active_exam" in parsed and (len(parsed) == 1 or parsed["active_exam"] is None):
                active_exam = parsed["active_exam"]
            else:
                active_exam = parsed
        else:
            raise HTTPException(status_code=400, detail="Dane aktywnego egzaminu muszą być obiektem JSON lub null.")

        if active_exam is not None:
            if not isinstance(active_exam, dict):
                raise HTTPException(status_code=400, detail="Pole active_exam musi być obiektem lub null.")
            try:
                validated = ActiveExamPayload.model_validate(active_exam)
                active_exam = validated.model_dump()
            except ValidationError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Nieprawidłowe dane aktywnego egzaminu: {exc.errors()}",
                )

    state = database.set_active_exam(active_exam, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.post("/api/session/exams/complete", response_model=SessionStateResponse)
def post_complete_exam(
    payload: ExamCompleteRequest,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Finalizes a completed exam using authoritative server question data."""
    scope = (payload.scope or "ALL").strip().upper()
    if scope not in VALID_SCOPES:
        raise HTTPException(
            status_code=400,
            detail=f"Nieprawidłowy zakres egzaminu '{payload.scope}'. Dopuszczalne wartości: E, D, ALL.",
        )

    q_lookup = _get_questions_lookup()
    known_ids: Set[str] = set(q_lookup.keys())

    normalized_questions: List[Dict[str, Any]] = []
    question_outcomes: List[Dict[str, Any]] = []
    category_breakdown: Dict[str, Dict[str, int]] = {}

    user_answers_str = {str(k): v for k, v in (payload.userAnswers or {}).items()}

    for raw_q in payload.questions:
        qid_str = str(raw_q.get("id", "")).strip()
        ref_q = q_lookup.get(qid_str, {})
        # Server reference data ALWAYS takes precedence over client payload
        q_obj = {**raw_q, **ref_q} if ref_q else dict(raw_q)
        normalized_questions.append(q_obj)

        correct_id = q_obj.get("correct_option_id")
        category = q_obj.get("category") or "Ogólne"
        user_choice = user_answers_str.get(qid_str)
        is_correct = (
            user_choice is not None
            and correct_id is not None
            and str(user_choice).strip() == str(correct_id).strip()
        )

        question_outcomes.append(
            {
                "id": qid_str,
                "category": category,
                "is_correct": is_correct,
            }
        )

        cat_stat = category_breakdown.setdefault(category, {"total": 0, "correct": 0})
        cat_stat["total"] += 1
        if is_correct:
            cat_stat["correct"] += 1

    total = len(normalized_questions)
    score = sum(1 for item in question_outcomes if item["is_correct"])
    percent = round((score / total) * 100) if total > 0 else 0
    passed = percent >= 80

    if payload.timeSpentSeconds is not None:
        time_spent = max(0, int(payload.timeSpentSeconds))
    elif payload.durationSeconds is not None and payload.remainingSeconds is not None:
        time_spent = max(0, int(payload.durationSeconds) - int(payload.remainingSeconds))
    else:
        time_spent = 0

    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()

    history_entry = {
        "id": payload.examId or f"exam-{int(now_dt.timestamp() * 1000)}",
        "scope": scope,
        "score": score,
        "total": total,
        "percent": percent,
        "passed": passed,
        "timeSpentSeconds": time_spent,
        "startedAt": payload.startedAt or now_iso,
        "finishedAt": payload.finishedAt or now_iso,
        "breakdown": category_breakdown,
        "questions": normalized_questions,
        "userAnswers": user_answers_str,
    }

    state = database.complete_exam(
        history_entry=history_entry,
        question_outcomes=question_outcomes,
        passed=passed,
        known_question_ids=known_ids,
        session_id=ctx.session_id,
    )
    return _hydrate_session_response(state)


@app.delete("/api/session/stats", response_model=SessionStateResponse)
def delete_session_stats(
    include_history: bool = Query(False, description="Also clear completed exam history"),
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Resets session statistics (optionally clearing exam_history too)."""
    state = database.reset_stats(include_history=include_history, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.delete("/api/session/exam-history", response_model=SessionStateResponse)
def delete_exam_history(
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Clears completed exam history."""
    state = database.clear_exam_history(session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.put("/api/session/theme", response_model=SessionStateResponse)
def put_session_theme(
    payload: ThemeUpdateRequest,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """Saves theme preference ('light', 'dark', or null)."""
    theme_val: Optional[str] = None
    if payload.theme is not None:
        theme_val = payload.theme.strip().lower()
        if theme_val not in {"light", "dark"}:
            raise HTTPException(
                status_code=400,
                detail=f"Nieprawidłowy motyw '{payload.theme}'. Dopuszczalne wartości: light, dark.",
            )

    state = database.set_theme(theme_val, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.post("/api/session/import", response_model=SessionStateResponse)
def post_session_import(
    payload: SessionImportRequest,
    ctx: SessionContext = Depends(resolve_session_context),
) -> SessionStateResponse:
    """One-time migration of localStorage data if the server session is empty."""
    raw_data = payload.model_dump(exclude_none=True)
    known_ids = set(_get_questions_lookup().keys())
    state, imported = database.import_session_data(
        raw_data,
        known_question_ids=known_ids,
        session_id=ctx.session_id,
    )
    state["imported"] = imported
    return _hydrate_session_response(state)


# Static files mount & fallback
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=FileResponse)
def read_root():
    """Serves the frontend Single Page Application index.html, or JSON if index.html is missing."""
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(
            index_file,
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )
    return JSONResponse(
        content={
            "message": "Elektryk SEP G1 API is running",
            "docs": "/docs",
            "health": "/api/health",
            "categories": "/api/categories",
            "questions": "/api/questions",
            "exam": "/api/exam?scope=E",
            "session": "/api/session",
        }
    )
