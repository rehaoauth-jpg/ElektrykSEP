from collections import OrderedDict, deque
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import copy
import hmac
import json
import logging
import math
import os
import random
import secrets
from pathlib import Path
import threading
import time
import unicodedata
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from backend import auth, database
from backend.models import (
    ActiveExamPayload,
    AdminDashboardResponse,
    AuthMeResponse,
    AuthUser,
    CategoryInfo,
    DemoCheckRequest,
    DemoCheckResponse,
    DemoResponse,
    ExamCompleteRequest,
    ExamResponse,
    HealthResponse,
    LearnAnswerRequest,
    LearnPositionUpdate,
    MistakesBatchRequest,
    PublicQuestion,
    SessionImportRequest,
    SessionStateResponse,
    ThemeUpdateRequest,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("sep_backend")
security_logger = logging.getLogger("elektryk.security")
security_logger.setLevel(logging.INFO)

# Base paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
QUESTIONS_FILE = DATA_DIR / "questions.json"
STATIC_DIR = PROJECT_ROOT / "static"

APP_VERSION = "1.4.0"
VALID_SCOPES = {"E", "D", "ALL"}
MAX_ACTIVE_EXAM_BYTES = 256 * 1024  # 256 KB
MAX_BATCH_MISTAKES_BYTES = 64 * 1024  # 64 KB
MAX_LEARN_PAYLOAD_BYTES = 16 * 1024  # 16 KB
MAX_THEME_PAYLOAD_BYTES = 1024  # 1 KB
MAX_DEMO_CHECK_BYTES = 4 * 1024  # 4 KB
ANSWER_KEY_FIELDS = ("correct_option_id", "explanation")

CSP_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "font-src 'self'; "
    "img-src 'self' data: https://lh3.googleusercontent.com; "
    "connect-src 'self'; "
    "form-action 'self'; "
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


def _strip_answer_key(question: Dict[str, Any]) -> Dict[str, Any]:
    """Returns a copy of a question without the answer key and explanation (safe to send before answering)."""
    return {k: v for k, v in question.items() if k not in ANSWER_KEY_FIELDS}


def _hydrate_session_response(state: Dict[str, Any]) -> SessionStateResponse:
    """Hydrates compact exam_history entries (questionIds) back to full questions for API compatibility.

    An active (unfinished) exam never leaves the server with answer keys, even if an older row stored them.
    """
    hydrated = copy.deepcopy(state)
    active_exam = hydrated.get("active_exam")
    if isinstance(active_exam, dict) and isinstance(active_exam.get("questions"), list):
        active_exam["questions"] = [
            _strip_answer_key(q) if isinstance(q, dict) else q
            for q in active_exam["questions"]
        ]
    history = hydrated.get("exam_history")
    if isinstance(history, list) and history:
        q_lookup = _get_questions_lookup()
        hydrated_history: List[Dict[str, Any]] = []
        for entry in history:
            if not isinstance(entry, dict):
                continue
            item = dict(entry)
            if "questionIds" in item and isinstance(item["questionIds"], list):
                item.pop("customQuestions", None)
                full_questions: List[Dict[str, Any]] = []
                for qid in item["questionIds"]:
                    qid_str = str(qid).strip()
                    if qid_str in q_lookup:
                        full_questions.append(q_lookup[qid_str])
                item["questions"] = full_questions
            hydrated_history.append(item)
        hydrated["exam_history"] = hydrated_history

    return SessionStateResponse(**hydrated)


def _is_require_session_secret_enabled() -> bool:
    if hasattr(auth, "is_require_session_secret"):
        return bool(auth.is_require_session_secret())
    raw = os.environ.get("REQUIRE_SESSION_SECRET", "").strip().lower()
    return raw in {"true", "1", "yes", "on"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan handler for FastAPI application initialization."""
    if _is_require_session_secret_enabled():
        auth.get_session_secret()
    if not STATIC_DIR.exists():
        STATIC_DIR.mkdir(parents=True, exist_ok=True)
    if not DATA_DIR.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
    load_questions_data()
    database.init_db()
    yield


def is_docs_enabled() -> bool:
    """Returns True only when ENABLE_DOCS is explicitly enabled (disabled by default)."""
    raw = os.environ.get("ENABLE_DOCS", "").strip().lower()
    return raw in {"true", "1", "yes", "on"}


_DOCS_ENABLED = is_docs_enabled()

app = FastAPI(
    title="Elektryk SEP G1 - Portal Egzaminacyjny",
    description="API przygotowujące do egzaminu SEP Grupa 1 (Eksploatacja E, Dozór D, ALL)",
    version=APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs" if _DOCS_ENABLED else None,
    redoc_url="/redoc" if _DOCS_ENABLED else None,
    openapi_url="/openapi.json" if _DOCS_ENABLED else None,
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
    allow_headers=["Content-Type", "Accept", auth.CSRF_HEADER_NAME],
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Returns a generic 422 JSON error without leaking internal Pydantic schema details."""
    logger.warning(
        "Request validation error on %s %s (%d error(s))",
        request.method,
        request.url.path,
        len(exc.errors()),
    )
    return JSONResponse(
        status_code=422,
        content={"detail": "Nieprawidłowe dane żądania."},
    )

_JSON_MUTATION_PATHS = {
    "/api/demo/check",
    "/api/session/learn-position",
    "/api/session/learn-answer",
    "/api/session/mistakes/batch",
    "/api/session/active-exam",
    "/api/session/exams/complete",
    "/api/session/theme",
    "/api/session/import",
}


def _audit_log(
    event: str,
    *,
    level: int = logging.INFO,
    request: Optional[Request] = None,
    client_ip: Optional[str] = None,
    outcome: str = "success",
    **fields: Any,
) -> None:
    """Emits a structured JSON security audit log record without secrets, tokens, or cookies."""
    ip = client_ip or (auth.get_client_ip(request) if request is not None else None)
    record: Dict[str, Any] = {
        "event": event,
        "outcome": outcome,
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    if ip:
        record["client_ip"] = ip
    if request is not None:
        record["method"] = request.method
        record["path"] = request.url.path
    for key, val in fields.items():
        if val is not None:
            record[key] = val
    security_logger.log(level, json.dumps(record, ensure_ascii=False, separators=(",", ":")))


class SlidingWindowRateLimiter:
    """Thread-safe, memory-bounded per-key sliding-window rate limiter."""

    def __init__(self, max_keys: int = 10_000) -> None:
        self.max_keys = max(1, int(max_keys))
        self._lock = threading.Lock()
        self._buckets: OrderedDict[str, Tuple[deque[float], float]] = OrderedDict()
        self._ops = 0

    def _prune_expired_locked(self, now: float) -> None:
        stale_keys = [
            key
            for key, (dq, window_seconds) in self._buckets.items()
            if not dq or (now - dq[-1]) >= window_seconds
        ]
        for key in stale_keys:
            self._buckets.pop(key, None)

    def allow(self, key: str, limit: int, window_seconds: float = 60.0) -> Tuple[bool, int]:
        if limit <= 0:
            return False, max(1, math.ceil(window_seconds))
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            self._ops += 1
            if self._ops % 256 == 0:
                self._prune_expired_locked(now)

            entry = self._buckets.get(key)
            if entry is None:
                if len(self._buckets) >= self.max_keys:
                    self._prune_expired_locked(now)
                while len(self._buckets) >= self.max_keys:
                    self._buckets.popitem(last=False)
                dq: deque[float] = deque()
            else:
                dq, _ = entry
                while dq and dq[0] <= cutoff:
                    dq.popleft()

            if len(dq) >= limit:
                retry_after = max(1, math.ceil(window_seconds - (now - dq[0])))
                self._buckets[key] = (dq, window_seconds)
                self._buckets.move_to_end(key)
                return False, retry_after

            dq.append(now)
            self._buckets[key] = (dq, window_seconds)
            self._buckets.move_to_end(key)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._ops = 0


_rate_limiter = SlidingWindowRateLimiter(max_keys=10_000)


def reset_rate_limiter() -> None:
    """Clears all in-memory rate-limit counters (intended for isolated test runs)."""
    _rate_limiter.reset()


def _resolve_rate_limit_rule(path: str) -> Optional[Tuple[str, int, float]]:
    if path.startswith("/api/auth/"):
        return ("auth", 20, 60.0)
    if path == "/api/demo":
        return ("demo", 30, 60.0)
    if path == "/api/demo/check":
        return ("demo_check", 30, 60.0)
    if path == "/api/admin" or path.startswith("/api/admin/"):
        return ("admin", 30, 60.0)
    if path.startswith("/api/questions") or path == "/api/exam" or path == "/api/categories":
        return ("questions", 120, 60.0)
    if path.startswith("/api/session"):
        return ("session", 180, 60.0)
    return None


def _is_public_json_mutation(method: str, path: str) -> bool:
    """Anonymous JSON mutations: no CSRF cookie is required, but Origin/Sec-Fetch-Site/Content-Type are still enforced."""
    return method.upper() == "POST" and path == "/api/demo/check"


def _is_csrf_protected_mutation(method: str, path: str) -> bool:
    if method.upper() not in {"POST", "PUT", "DELETE"}:
        return False
    return (
        path in {"/api/auth/logout", "/api/auth/logout-all"}
        or path.startswith("/api/session")
        or path.startswith("/api/admin")
    )


def _apply_security_and_cache_headers(request: Request, response: Response) -> Response:
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if auth.should_send_hsts(request):
        response.headers["Strict-Transport-Security"] = f"max-age={auth.HSTS_MAX_AGE_SECONDS}"

    path = request.url.path
    is_docs_route = (
        path.startswith("/docs")
        or path.startswith("/redoc")
        or path == "/openapi.json"
    )
    if not (_DOCS_ENABLED and is_docs_route):
        response.headers["Content-Security-Policy"] = CSP_POLICY

    if path == "/" or path.endswith(".html"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif path.startswith("/static/"):
        response.headers["Cache-Control"] = "public, max-age=3600"
    elif path.startswith("/api/session") or path.startswith("/api/auth") or path.startswith("/api/admin"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
    elif path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"

    return response


# Security, Rate Limiting, Audit Logging & CSRF Middleware
@app.middleware("http")
async def add_security_and_cache_headers(request: Request, call_next):
    path = request.url.path
    if auth.is_rate_limit_enabled():
        rule = _resolve_rate_limit_rule(path)
        if rule is not None:
            bucket, limit, window_sec = rule
            client_ip = auth.get_client_ip(request)
            allowed, retry_after = _rate_limiter.allow(f"{bucket}:{client_ip}", limit, window_sec)
            if not allowed:
                _audit_log(
                    "rate_limit_exceeded",
                    level=logging.WARNING,
                    request=request,
                    client_ip=client_ip,
                    outcome="blocked",
                    bucket=bucket,
                    limit=limit,
                    retry_after=retry_after,
                )
                return _apply_security_and_cache_headers(
                    request,
                    JSONResponse(
                        status_code=429,
                        content={"detail": "Zbyt wiele żądań. Spróbuj ponownie za chwilę."},
                        headers={"Retry-After": str(retry_after)},
                    ),
                )

    if _is_csrf_protected_mutation(request.method, path) or _is_public_json_mutation(request.method, path):
        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
            _audit_log(
                "auth_forbidden",
                level=logging.WARNING,
                request=request,
                outcome="denied",
                reason="sec_fetch_site",
                sec_fetch_site=sec_fetch_site,
            )
            return _apply_security_and_cache_headers(
                request,
                JSONResponse(
                    status_code=403,
                    content={"detail": "Zablokowano żądanie międzywitrynowe (Sec-Fetch-Site)."},
                ),
            )

        origin = request.headers.get("origin")
        referer = request.headers.get("referer")
        if origin is not None or referer is not None:
            try:
                expected_origin = auth.get_expected_origin(request)
            except auth.InvalidHostError:
                _audit_log(
                    "auth_forbidden",
                    level=logging.WARNING,
                    request=request,
                    outcome="denied",
                    reason="invalid_host",
                )
                return _apply_security_and_cache_headers(
                    request,
                    JSONResponse(
                        status_code=400,
                        content={"detail": "Nieprawidłowy lub niezaufany nagłówek Host."},
                    ),
                )
            if origin is not None:
                if not auth.is_same_origin_header(origin, expected_origin, allow_path=False):
                    _audit_log(
                        "auth_forbidden",
                        level=logging.WARNING,
                        request=request,
                        outcome="denied",
                        reason="origin_mismatch",
                    )
                    return _apply_security_and_cache_headers(
                        request,
                        JSONResponse(
                            status_code=403,
                            content={"detail": "Niedozwolone pochodzenie żądania (Origin)."},
                        ),
                    )
            elif referer is not None:
                if not auth.is_same_origin_header(referer, expected_origin, allow_path=True):
                    _audit_log(
                        "auth_forbidden",
                        level=logging.WARNING,
                        request=request,
                        outcome="denied",
                        reason="referer_mismatch",
                    )
                    return _apply_security_and_cache_headers(
                        request,
                        JSONResponse(
                            status_code=403,
                            content={"detail": "Niedozwolony nagłówek Referer."},
                        ),
                    )

        raw_ct = (request.headers.get("content-type") or "").strip()
        media_type = raw_ct.split(";", 1)[0].strip().lower() if raw_ct else ""
        if raw_ct and media_type != "application/json":
            return _apply_security_and_cache_headers(
                request,
                JSONResponse(
                    status_code=415,
                    content={"detail": "Wymagany nagłówek Content-Type: application/json."},
                ),
            )
        if not raw_ct and request.method.upper() in {"POST", "PUT"}:
            content_len = (request.headers.get("content-length") or "").strip()
            has_body = bool(content_len and content_len.isdigit() and int(content_len) > 0)
            if path in _JSON_MUTATION_PATHS or has_body:
                return _apply_security_and_cache_headers(
                    request,
                    JSONResponse(
                        status_code=415,
                        content={"detail": "Wymagany nagłówek Content-Type: application/json."},
                    ),
                )

    response = await call_next(request)
    return _apply_security_and_cache_headers(request, response)


# ============================================================================
# Session Context & Authentication Helpers
# ============================================================================


@dataclass
class SessionContext:
    session_id: str
    session_name: str
    authenticated: bool
    user: Optional[Dict[str, Any]] = None


def _get_authenticated_user(request: Request) -> Optional[Dict[str, Any]]:
    """Verifies signed session cookie, server-side jti state, user existence, and live allowlist."""
    raw_cookie = request.cookies.get(auth.SESSION_COOKIE_NAME)
    payload = auth.verify_cookie_payload(raw_cookie)
    if not payload:
        return None
    uid = payload.get("uid")
    jti = payload.get("jti")
    if not uid or not isinstance(jti, str) or not jti.strip():
        return None
    jti_hash = auth.hash_session_jti(jti)
    user = database.get_active_auth_session_user(jti_hash=jti_hash, user_id=str(uid))
    if user is None:
        return None
    if not auth.is_email_allowed(user.get("email")):
        return None
    return user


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
        _audit_log(
            "auth_unauthorized",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            reason="unauthenticated",
        )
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


def require_csrf(request: Request) -> None:
    """Enforces double-submit CSRF cookie (elektryk_csrf) matching X-CSRF-Token header."""
    csrf_cookie = request.cookies.get(auth.CSRF_COOKIE_NAME) or ""
    csrf_header = request.headers.get(auth.CSRF_HEADER_NAME) or ""
    if (
        not csrf_cookie
        or not csrf_header
        or not hmac.compare_digest(csrf_cookie, csrf_header)
    ):
        _audit_log(
            "auth_forbidden",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            reason="csrf_mismatch",
        )
        raise HTTPException(
            status_code=403,
            detail="Brakujący lub nieprawidłowy token CSRF.",
        )


def resolve_session_mutation_context(request: Request) -> SessionContext:
    """Resolves active session context (401 when unauthenticated) and enforces CSRF token (403)."""
    ctx = resolve_session_context(request)
    require_csrf(request)
    return ctx


def _set_csrf_cookie(response: Response, request: Request, token: Optional[str] = None) -> str:
    csrf_val = token or auth.generate_csrf_token()
    response.set_cookie(
        key=auth.CSRF_COOKIE_NAME,
        value=csrf_val,
        max_age=auth.get_session_ttl_seconds(),
        httponly=False,
        samesite="lax",
        secure=auth.should_use_secure_cookies(request),
        path="/",
    )
    return csrf_val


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
def get_categories(
    ctx: SessionContext = Depends(resolve_session_context),
) -> List[CategoryInfo]:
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


def _normalize_search_text(value: Any) -> str:
    """Lowercases text and folds Unicode NFD combining marks and Polish 'ł'/'Ł'."""
    if value is None:
        return ""
    decomposed = unicodedata.normalize("NFD", str(value))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.replace("ł", "l").replace("Ł", "l").lower()


def _extract_question_search_texts(q: Dict[str, Any]) -> List[str]:
    """Extracts only human-facing text fields from a question dict (never JSON keys or metadata IDs)."""
    texts: List[str] = []
    for key in ("question", "category", "category_name", "legal_norm"):
        val = q.get(key)
        if isinstance(val, str) and val.strip():
            texts.append(val)

    for opt in q.get("options") or []:
        if isinstance(opt, dict):
            opt_text = opt.get("text")
            if isinstance(opt_text, str) and opt_text.strip():
                texts.append(opt_text)
        elif isinstance(opt, str) and opt.strip():
            texts.append(opt)

    exp = q.get("explanation")
    if isinstance(exp, str) and exp.strip():
        texts.append(exp)
    elif isinstance(exp, dict):
        for exp_key in ("simple_explanation", "text", "legal_norm"):
            exp_val = exp.get(exp_key)
            if isinstance(exp_val, str) and exp_val.strip():
                texts.append(exp_val)
        wow = exp.get("why_others_wrong")
        if isinstance(wow, str) and wow.strip():
            texts.append(wow)
        elif isinstance(wow, dict):
            for wow_val in wow.values():
                if isinstance(wow_val, str) and wow_val.strip():
                    texts.append(wow_val)
        elif isinstance(wow, list):
            for wow_item in wow:
                if isinstance(wow_item, str) and wow_item.strip():
                    texts.append(wow_item)

    return texts


@app.get("/api/questions", response_model=List[Dict[str, Any]])
def get_questions(
    scope: Optional[str] = Query(None, description="Scope filter: E, D, ALL"),
    category: Optional[str] = Query(None, description="Category name filter"),
    search: Optional[str] = Query(
        None,
        max_length=100,
        description="Search term in question text, options, explanations",
    ),
    exact_scope: bool = Query(False, description="Exact scope match only (default false allows general questions)"),
    ctx: SessionContext = Depends(resolve_session_context),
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

    # Filter by search term (human-facing fields only, diacritic-insensitive)
    if search:
        term = _normalize_search_text(search.strip())
        if term:
            def matches_search(q: Dict[str, Any]) -> bool:
                return any(term in _normalize_search_text(txt) for txt in _extract_question_search_texts(q))

            filtered = [q for q in filtered if matches_search(q)]

    return filtered


@app.get("/api/questions/{question_id}", response_model=Dict[str, Any])
def get_question_by_id(
    question_id: str,
    ctx: SessionContext = Depends(resolve_session_context),
) -> Dict[str, Any]:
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
        questions=[PublicQuestion(**_strip_answer_key(q)) for q in selected],
    )


def _option_ids_for_question(question: Dict[str, Any]) -> Set[str]:
    """Mirrors the frontend's option id rule: dict options carry their own id, plain strings get A, B, C..."""
    ids: Set[str] = set()
    for i, opt in enumerate(question.get("options") or []):
        opt_id = opt.get("id") if isinstance(opt, dict) else chr(65 + i)
        if opt_id is not None:
            ids.add(str(opt_id).strip())
    return ids


@app.post("/api/demo/check", response_model=DemoCheckResponse)
async def post_demo_check(request: Request) -> DemoCheckResponse:
    """Grades one answer for the anonymous landing demo. The key and explanation are returned only for this reply."""
    payload: DemoCheckRequest = await _parse_bounded_model(
        request,
        DemoCheckRequest,
        max_bytes=MAX_DEMO_CHECK_BYTES,
        size_error_detail="Przekroczono maksymalny dozwolony rozmiar żądania demo (4 KB).",
    )
    q_lookup = _get_questions_lookup()
    _qid_str, question = _require_known_question(payload.question_id, q_lookup)
    option_id = str(payload.option_id)
    if option_id not in _option_ids_for_question(question):
        raise HTTPException(status_code=422, detail="Nieprawidłowa opcja odpowiedzi dla tego pytania.")
    correct_raw = question.get("correct_option_id")
    return DemoCheckResponse(
        correct=str(correct_raw).strip() == option_id,
        correct_option_id=correct_raw,
        explanation=question.get("explanation"),
    )


@app.get("/api/exam", response_model=ExamResponse)
def get_exam(
    scope: str = Query("ALL", description="Exam scope: E, D, ALL"),
    count: int = Query(15, ge=1, le=50, description="Total question count for exam (1-50)"),
    ctx: SessionContext = Depends(resolve_session_context),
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

    exam_id = f"exam-{secrets.token_urlsafe(16)}"
    database.issue_exam(
        session_id=ctx.session_id,
        exam_id=exam_id,
        scope=target_scope,
        question_ids=[str(q.get("id")).strip() for q in selected if q.get("id") is not None],
        duration_seconds=EXAM_DURATION_SECONDS,
    )

    return ExamResponse(
        examId=exam_id,
        scope=target_scope,
        total=len(selected),
        duration_minutes=EXAM_DURATION_SECONDS // 60,
        passing_score_percent=80,
        questions=[PublicQuestion(**_strip_answer_key(q)) for q in selected],
    )


# ============================================================================
# Google OAuth2 Authentication & Multi-User Session Context
# ============================================================================


_ALLOWED_OAUTH_ERROR_CODES = frozenset({
    "access_denied",
    "missing_params",
    "invalid_state",
    "oauth_not_configured",
    "oauth_failed",
    "token_exchange_failed",
    "userinfo_failed",
    "email_not_verified",
    "email_not_allowed",
})


def _auth_error_redirect(request: Request, error_code: str) -> RedirectResponse:
    safe_code = error_code if error_code in _ALLOWED_OAUTH_ERROR_CODES else "oauth_failed"
    resp = RedirectResponse(url=f"/?auth_error={quote(safe_code)}", status_code=302)
    resp.delete_cookie(
        key=auth.OAUTH_STATE_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=auth.should_use_secure_cookies(request),
    )
    return resp


@app.get("/api/auth/me", response_model=AuthMeResponse)
def get_auth_me(request: Request, response: Response) -> AuthMeResponse:
    """Returns current authentication status and user profile without exposing secrets."""
    existing_csrf = (request.cookies.get(auth.CSRF_COOKIE_NAME) or "").strip()
    if len(existing_csrf) < 16:
        _set_csrf_cookie(response, request)

    user = _get_authenticated_user(request)
    auth_user = (
        AuthUser(
            id=user["id"],
            email=user["email"],
            name=user.get("name"),
            picture=auth.sanitize_avatar_url(user.get("picture")) or None,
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
        logger.warning("Google OAuth login requested while OAuth client credentials are not configured")
        raise HTTPException(
            status_code=503,
            detail="Logowanie Google OAuth nie jest skonfigurowane na serwerze.",
        )

    try:
        redirect_uri = auth.get_redirect_uri(request)
    except auth.InvalidHostError:
        raise HTTPException(
            status_code=400,
            detail="Nieprawidłowy lub niezaufany nagłówek Host.",
        )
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
        secure=auth.should_use_secure_cookies(request),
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
        _audit_log(
            "auth_invalid_state",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            reason="missing_params",
        )
        return _auth_error_redirect(request, "missing_params")

    raw_oauth_cookie = request.cookies.get(auth.OAUTH_STATE_COOKIE_NAME)
    oauth_payload = auth.verify_cookie_payload(raw_oauth_cookie)
    if not oauth_payload:
        _audit_log(
            "auth_invalid_state",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            reason="missing_or_expired_state_cookie",
        )
        return _auth_error_redirect(request, "invalid_state")

    expected_state = str(oauth_payload.get("state") or "")
    code_verifier = str(oauth_payload.get("code_verifier") or "")
    redirect_uri = str(oauth_payload.get("redirect_uri") or "")
    if not redirect_uri:
        try:
            redirect_uri = auth.get_redirect_uri(request)
        except auth.InvalidHostError:
            raise HTTPException(
                status_code=400,
                detail="Nieprawidłowy lub niezaufany nagłówek Host.",
            )

    if not expected_state or not hmac.compare_digest(expected_state, str(state)):
        _audit_log(
            "auth_invalid_state",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            reason="state_mismatch",
        )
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
        if err_code == "email_not_allowed":
            _audit_log("auth_email_not_allowed", level=logging.WARNING, request=request, outcome="denied")
        elif err_code == "email_not_verified":
            _audit_log("auth_unverified_email", level=logging.WARNING, request=request, outcome="denied")
        return _auth_error_redirect(request, err_code or "oauth_failed")

    user = database.upsert_google_user(
        sub=profile["sub"],
        email=profile["email"],
        name=profile.get("name"),
        picture=profile.get("picture"),
    )

    ttl_seconds = auth.get_session_ttl_seconds()
    signed_session, jti_hash, created_at, expires_at = auth.create_session_token(
        user_id=user["id"],
        ttl_seconds=ttl_seconds,
    )
    database.create_auth_session(
        jti_hash=jti_hash,
        user_id=user["id"],
        expires_at=expires_at,
        created_at=created_at,
    )
    _audit_log(
        "auth_login_success",
        level=logging.INFO,
        request=request,
        outcome="success",
        actor_id=user["id"],
    )

    is_https = auth.should_use_secure_cookies(request)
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
        max_age=ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=is_https,
        path="/",
    )
    _set_csrf_cookie(response, request)
    return response


@app.post("/api/auth/logout")
def post_auth_logout(
    request: Request,
    _csrf: None = Depends(require_csrf),
):
    """Logs out the user by revoking the server-side session and clearing session/CSRF cookies."""
    raw_cookie = request.cookies.get(auth.SESSION_COOKIE_NAME)
    payload = auth.verify_cookie_payload(raw_cookie)
    actor_id = str(payload["uid"]) if payload and payload.get("uid") else None
    if payload and isinstance(payload.get("jti"), str) and payload["jti"].strip():
        database.revoke_auth_session(auth.hash_session_jti(payload["jti"]))

    _audit_log("auth_logout", level=logging.INFO, request=request, outcome="success", actor_id=actor_id)

    response = JSONResponse(content={"status": "ok", "authenticated": False})
    _clear_auth_cookies(response, request)
    return response


@app.post("/api/auth/logout-all")
def post_auth_logout_all(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
):
    """Revokes every server-side session of the current user (all devices) and clears cookies on this one."""
    revoked_count = database.revoke_all_auth_sessions_for_user(ctx.session_id)
    _audit_log(
        "auth_logout_all",
        level=logging.INFO,
        request=request,
        outcome="success",
        actor_id=ctx.session_id,
        revoked_count=revoked_count,
    )
    response = JSONResponse(content={"status": "ok", "authenticated": False, "revoked": revoked_count})
    _clear_auth_cookies(response, request)
    return response


def _clear_auth_cookies(response: Response, request: Request) -> None:
    is_secure = auth.should_use_secure_cookies(request)
    response.delete_cookie(
        key=auth.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=is_secure,
    )
    response.delete_cookie(
        key=auth.CSRF_COOKIE_NAME,
        path="/",
        httponly=False,
        samesite="lax",
        secure=is_secure,
    )


# ============================================================================
# Admin Panel Endpoints (Requires Authenticated Admin Email via ADMIN_EMAILS)
# ============================================================================


def resolve_admin_context(request: Request) -> SessionContext:
    """Requires an authenticated Google user whose email is listed in ADMIN_EMAILS."""
    user = _get_authenticated_user(request)
    if user is None:
        _audit_log(
            "auth_unauthorized",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            reason="admin_unauthenticated",
        )
        raise HTTPException(
            status_code=401,
            detail="Wymagane logowanie przez konto Google.",
        )
    if not auth.is_admin_email(user.get("email")):
        _audit_log(
            "auth_forbidden",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            actor_id=user["id"],
            reason="admin_role_required",
        )
        raise HTTPException(
            status_code=403,
            detail="Brak uprawnień administratora.",
        )
    return SessionContext(
        session_id=user["id"],
        session_name=user.get("name") or user.get("email") or user["id"],
        authenticated=True,
        user=user,
    )


def resolve_admin_mutation_context(request: Request) -> SessionContext:
    """Requires authenticated admin user (401/403) and enforces CSRF token (403)."""
    ctx = resolve_admin_context(request)
    require_csrf(request)
    return ctx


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
    request: Request,
    ctx: SessionContext = Depends(resolve_admin_mutation_context),
):
    """Resets learning/exam progress for the given user while keeping their Google account."""
    if not user_id or user_id != user_id.strip():
        _audit_log(
            "admin_user_reset",
            level=logging.WARNING,
            request=request,
            outcome="invalid",
            actor_id=ctx.session_id,
            target_user_id=user_id,
            reason="invalid_user_id",
        )
        raise HTTPException(status_code=400, detail="Nieprawidłowy identyfikator użytkownika.")

    if hasattr(database, "reset_existing_user_session"):
        reset_state = database.reset_existing_user_session(user_id)
        if reset_state is None:
            _audit_log(
                "admin_user_reset",
                level=logging.WARNING,
                request=request,
                outcome="not_found",
                actor_id=ctx.session_id,
                target_user_id=user_id,
            )
            raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
    else:
        target = database.get_user_by_id(user_id)
        if target is None:
            _audit_log(
                "admin_user_reset",
                level=logging.WARNING,
                request=request,
                outcome="not_found",
                actor_id=ctx.session_id,
                target_user_id=user_id,
            )
            raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
        database.reset_session(session_id=user_id)

    _audit_log(
        "admin_user_reset",
        level=logging.INFO,
        request=request,
        outcome="success",
        actor_id=ctx.session_id,
        target_user_id=user_id,
    )
    return {"status": "ok", "user_id": user_id, "reset": True}


@app.delete("/api/admin/users/{user_id}")
def delete_admin_user(
    user_id: str,
    request: Request,
    ctx: SessionContext = Depends(resolve_admin_mutation_context),
):
    """Deletes the given user account and all associated session data from SQLite."""
    if not user_id or user_id != user_id.strip():
        _audit_log(
            "admin_user_delete",
            level=logging.WARNING,
            request=request,
            outcome="invalid",
            actor_id=ctx.session_id,
            target_user_id=user_id,
            reason="invalid_user_id",
        )
        raise HTTPException(status_code=400, detail="Nieprawidłowy identyfikator użytkownika.")

    if user_id == ctx.session_id:
        _audit_log(
            "admin_user_delete",
            level=logging.WARNING,
            request=request,
            outcome="denied",
            actor_id=ctx.session_id,
            target_user_id=user_id,
            reason="self_delete_forbidden",
        )
        raise HTTPException(
            status_code=400,
            detail="Nie możesz usunąć aktualnie zalogowanego konta administratora.",
        )
    deleted = database.delete_user_and_session(user_id)
    if not deleted:
        _audit_log(
            "admin_user_delete",
            level=logging.WARNING,
            request=request,
            outcome="not_found",
            actor_id=ctx.session_id,
            target_user_id=user_id,
        )
        raise HTTPException(status_code=404, detail="Nie znaleziono użytkownika.")
    _audit_log(
        "admin_user_delete",
        level=logging.INFO,
        request=request,
        outcome="success",
        actor_id=ctx.session_id,
        target_user_id=user_id,
    )
    return {"status": "ok", "user_id": user_id, "deleted": True}


# ============================================================================
# Persistent Server Session Endpoints (SQLite - per-user or "default" session)
# ============================================================================


@app.get("/api/session", response_model=SessionStateResponse)
def get_session_state(ctx: SessionContext = Depends(resolve_session_context)) -> SessionStateResponse:
    """Returns full persistent session state from SQLite for the active user/session."""
    state = database.get_session(session_id=ctx.session_id)
    return _hydrate_session_response(state)


def _require_known_question(question_id: Any, q_lookup: Dict[str, Dict[str, Any]]) -> Tuple[str, Dict[str, Any]]:
    qid_str = str(question_id).strip() if question_id is not None else ""
    matched = q_lookup.get(qid_str)
    if not qid_str or matched is None:
        raise HTTPException(
            status_code=400,
            detail="Nieznany identyfikator pytania.",
        )
    return qid_str, matched


def _validate_and_project_exam_questions(
    raw_questions: List[Any],
    q_lookup: Dict[str, Dict[str, Any]],
) -> List[Dict[str, Any]]:
    if not raw_questions:
        raise HTTPException(
            status_code=422,
            detail="Egzamin musi zawierać co najmniej jedno pytanie.",
        )
    projected: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()
    for raw_q in raw_questions:
        if not isinstance(raw_q, dict) or raw_q.get("id") is None:
            raise HTTPException(status_code=400, detail="Nieprawidłowa struktura pytania w egzaminie.")
        qid_str, ref_q = _require_known_question(raw_q.get("id"), q_lookup)
        if qid_str in seen_ids:
            raise HTTPException(
                status_code=422,
                detail="Egzamin nie może zawierać zduplikowanych pytań.",
            )
        seen_ids.add(qid_str)
        projected.append(dict(ref_q))
    return projected


EXAM_DURATION_SECONDS = 20 * 60


def _iso_from_ts(ts: int) -> str:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()


def _require_issued_exam(
    session_id: str,
    exam_id: Optional[str],
    *,
    scope: str,
    question_ids: List[str],
) -> Dict[str, Any]:
    """Accepts only an exam the server issued for this session, still open, with the same scope and question ids."""
    issued = database.get_issued_exam(session_id, str(exam_id).strip()) if exam_id else None
    if issued is None:
        raise HTTPException(
            status_code=403,
            detail="Nieznany egzamin: nie został wydany przez serwer dla tej sesji.",
        )
    if issued["completed_at"] is not None:
        raise HTTPException(status_code=409, detail="Ten egzamin został już zakończony.")
    if issued["scope"] != scope or sorted(issued["question_ids"]) != sorted(question_ids):
        raise HTTPException(
            status_code=422,
            detail="Pytania lub zakres egzaminu nie zgadzają się z wydanym egzaminem.",
        )
    return issued


def _validate_exam_user_answers(
    raw_answers: Dict[str, Any],
    q_lookup: Dict[str, Dict[str, Any]],
) -> Dict[str, Optional[str]]:
    cleaned: Dict[str, Optional[str]] = {}
    for k, v in (raw_answers or {}).items():
        qid_str, _ = _require_known_question(k, q_lookup)
        cleaned[qid_str] = str(v) if v is not None else None
    return cleaned


async def _parse_bounded_model(
    request: Request,
    model_cls: type[BaseModel],
    max_bytes: int = MAX_ACTIVE_EXAM_BYTES,
    size_error_detail: str = "Przekroczono maksymalny dozwolony rozmiar żądania (256 KB).",
) -> Any:
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
        raise HTTPException(status_code=413, detail=size_error_detail)
    chunks: List[bytes] = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > max_bytes:
            raise HTTPException(status_code=413, detail=size_error_detail)
        chunks.append(chunk)
    raw_body = b"".join(chunks)
    if not raw_body or not raw_body.strip():
        parsed: Any = {}
    else:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
        except Exception:
            raise HTTPException(status_code=422, detail="Nieprawidłowy format JSON.")
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=422, detail="Dane żądania muszą być obiektem JSON.")
    try:
        return model_cls.model_validate(parsed)
    except ValidationError:
        raise HTTPException(status_code=422, detail="Nieprawidłowe dane żądania.")


@app.put("/api/session/learn-position", response_model=SessionStateResponse)
async def update_learn_position(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Updates learn mode filters (scope, category) and current question position."""
    payload: LearnPositionUpdate = await _parse_bounded_model(
        request,
        LearnPositionUpdate,
        max_bytes=MAX_LEARN_PAYLOAD_BYTES,
        size_error_detail="Przekroczono maksymalny dozwolony rozmiar danych nauki (16 KB).",
    )
    scope_val = None
    if payload.scope is not None:
        scope_val = payload.scope.strip().upper()
        if scope_val not in VALID_SCOPES:
            raise HTTPException(
                status_code=400,
                detail=f"Nieprawidłowy zakres '{payload.scope}'. Dopuszczalne wartości: E, D, ALL.",
            )

    category_val = None
    if payload.category is not None:
        cat_clean = payload.category.strip()
        if cat_clean.upper() == "ALL":
            category_val = "ALL"
        else:
            valid_categories = {
                str(q.get("category")).strip().lower(): str(q.get("category")).strip()
                for q in load_questions_data()
                if q.get("category") and str(q.get("category")).strip()
            }
            matched_cat = valid_categories.get(cat_clean.lower())
            if matched_cat is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"Nieprawidłowa kategoria '{payload.category}'.",
                )
            category_val = matched_cat

    update_qid = "currentQuestionId" in payload.model_fields_set
    qid_str = str(payload.currentQuestionId).strip() if payload.currentQuestionId is not None else None
    if update_qid and qid_str is not None:
        if qid_str == "":
            qid_str = None
        else:
            _require_known_question(qid_str, _get_questions_lookup())

    state = database.update_learn_position(
        scope=scope_val,
        category=category_val,
        current_index=payload.currentIndex,
        current_question_id=qid_str,
        update_question_id=update_qid,
        session_id=ctx.session_id,
    )
    return _hydrate_session_response(state)


@app.post("/api/session/learn-answer", response_model=SessionStateResponse)
async def post_learn_answer(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Saves an answer from Learn Mode, strictly validating question ID and correctness server-side."""
    payload: LearnAnswerRequest = await _parse_bounded_model(
        request,
        LearnAnswerRequest,
        max_bytes=MAX_LEARN_PAYLOAD_BYTES,
        size_error_detail="Przekroczono maksymalny dozwolony rozmiar danych odpowiedzi (16 KB).",
    )
    q_lookup = _get_questions_lookup()
    qid_str, matched_q = _require_known_question(payload.questionId, q_lookup)

    selected_option = str(payload.selectedOption).strip()
    valid_option_ids: Set[str] = set()
    for idx, opt in enumerate(matched_q.get("options") or []):
        if isinstance(opt, dict) and opt.get("id") is not None:
            valid_option_ids.add(str(opt["id"]).strip())
        elif not isinstance(opt, dict):
            valid_option_ids.add(str(idx))

    if not selected_option or selected_option not in valid_option_ids:
        raise HTTPException(
            status_code=422,
            detail="Nieprawidłowy identyfikator wybranej odpowiedzi.",
        )

    # Always compute correctness and category authoritatively on the server
    is_correct = selected_option == str(matched_q.get("correct_option_id")).strip()
    category = matched_q.get("category")

    state = database.record_learn_answer(
        question_id=qid_str,
        selected_option=selected_option,
        is_correct=bool(is_correct),
        category=category,
        session_id=ctx.session_id,
    )
    return _hydrate_session_response(state)


@app.post("/api/session/mistakes/batch", response_model=SessionStateResponse)
async def post_mistakes_batch(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Batch-adds a validated list of known question IDs to mistakes."""
    payload: MistakesBatchRequest = await _parse_bounded_model(
        request,
        MistakesBatchRequest,
        max_bytes=MAX_BATCH_MISTAKES_BYTES,
        size_error_detail="Przekroczono maksymalny dozwolony rozmiar listy błędów (64 KB).",
    )
    q_lookup = _get_questions_lookup()
    qids = [_require_known_question(qid, q_lookup)[0] for qid in payload.question_ids]
    state = database.add_mistakes_batch(qids, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.post("/api/session/mistakes/{question_id}", response_model=SessionStateResponse)
def post_mistake(
    question_id: str,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Adds or increments a mistake entry for a known question ID."""
    qid_str, _ = _require_known_question(question_id, _get_questions_lookup())
    state = database.add_mistake(qid_str, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.delete("/api/session/mistakes/{question_id}", response_model=SessionStateResponse)
def delete_mistake(
    question_id: str,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Removes a known question ID from mistakes."""
    qid_str, _ = _require_known_question(question_id, _get_questions_lookup())
    state = database.remove_mistake(qid_str, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.delete("/api/session/mistakes", response_model=SessionStateResponse)
def delete_all_mistakes(
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Clears all mistakes from the session."""
    state = database.clear_mistakes(session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.post("/api/session/bookmarks/{question_id}/toggle", response_model=SessionStateResponse)
def post_toggle_bookmark(
    question_id: str,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Toggles a known question ID in bookmarks and returns updated session state."""
    qid_str, _ = _require_known_question(question_id, _get_questions_lookup())
    state, is_bookmarked = database.toggle_bookmark(qid_str, session_id=ctx.session_id)
    state["bookmarked"] = is_bookmarked
    return _hydrate_session_response(state)


@app.put("/api/session/active-exam", response_model=SessionStateResponse)
@app.post("/api/session/active-exam", response_model=SessionStateResponse)
async def put_active_exam(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Saves or clears (active_exam: null) an ongoing exam on the server with size, schema, and question ID validation."""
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
            if "active_exam" in parsed:
                if set(parsed.keys()) != {"active_exam"}:
                    raise HTTPException(
                        status_code=422,
                        detail="Nieprawidłowe dane żądania.",
                    )
                active_exam = parsed["active_exam"]
            else:
                active_exam = parsed
        else:
            raise HTTPException(status_code=422, detail="Dane aktywnego egzaminu muszą być obiektem JSON lub null.")

        if active_exam is not None:
            if not isinstance(active_exam, dict):
                raise HTTPException(status_code=422, detail="Pole active_exam musi być obiektem lub null.")
            try:
                validated = ActiveExamPayload.model_validate(active_exam)
                active_exam = validated.model_dump()
            except ValidationError:
                raise HTTPException(
                    status_code=422,
                    detail="Nieprawidłowe dane aktywnego egzaminu.",
                )
            q_lookup = _get_questions_lookup()
            active_exam["questions"] = [
                _strip_answer_key(q)
                for q in _validate_and_project_exam_questions(active_exam.get("questions") or [], q_lookup)
            ]
            active_exam["userAnswers"] = _validate_exam_user_answers(
                active_exam.get("userAnswers") or {},
                q_lookup,
            )
            issued = _require_issued_exam(
                ctx.session_id,
                active_exam.get("examId"),
                scope=active_exam["scope"],
                question_ids=[str(q.get("id")).strip() for q in active_exam["questions"]],
            )
            # The client never sets the clock: start time and limit come from the server's issue record.
            duration = int(issued["duration_seconds"])
            active_exam["examId"] = issued["exam_id"]
            active_exam["startedAt"] = _iso_from_ts(issued["issued_at"])
            active_exam["durationSeconds"] = duration
            active_exam["remainingSeconds"] = max(0, min(int(active_exam.get("remainingSeconds") or 0), duration))

    state = database.set_active_exam(active_exam, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.post("/api/session/exams/complete", response_model=SessionStateResponse)
async def post_complete_exam(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Finalizes a completed exam using strictly validated and server-projected question data."""
    payload: ExamCompleteRequest = await _parse_bounded_model(
        request,
        ExamCompleteRequest,
        max_bytes=MAX_ACTIVE_EXAM_BYTES,
        size_error_detail="Przekroczono maksymalny dozwolony rozmiar danych egzaminu (256 KB).",
    )
    scope = (payload.scope or "ALL").strip().upper()
    if scope not in VALID_SCOPES:
        raise HTTPException(
            status_code=400,
            detail=f"Nieprawidłowy zakres egzaminu '{payload.scope}'. Dopuszczalne wartości: E, D, ALL.",
        )

    exam_id = str(payload.examId or "").strip()
    if not exam_id:
        raise HTTPException(status_code=422, detail="Brak identyfikatora egzaminu.")

    q_lookup = _get_questions_lookup()
    known_ids: Set[str] = set(q_lookup.keys())

    normalized_questions = _validate_and_project_exam_questions(payload.questions, q_lookup)
    user_answers_str = _validate_exam_user_answers(payload.userAnswers, q_lookup)
    issued = _require_issued_exam(
        ctx.session_id,
        exam_id,
        scope=scope,
        question_ids=[str(q.get("id")).strip() for q in normalized_questions],
    )

    question_outcomes: List[Dict[str, Any]] = []
    category_breakdown: Dict[str, Dict[str, int]] = {}

    for q_obj in normalized_questions:
        qid_str = str(q_obj.get("id", "")).strip()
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

    # Time comes only from the server's start time for this exam, capped at the exam limit.
    now_ts = int(time.time())
    now_iso = _iso_from_ts(now_ts)
    time_spent = min(max(0, now_ts - issued["issued_at"]), issued["duration_seconds"])

    history_entry = {
        "id": exam_id,
        "scope": scope,
        "score": score,
        "total": total,
        "percent": percent,
        "passed": passed,
        "timeSpentSeconds": time_spent,
        "startedAt": _iso_from_ts(issued["issued_at"]),
        "finishedAt": now_iso,
        "breakdown": category_breakdown,
        "questions": normalized_questions,
        "userAnswers": user_answers_str,
    }

    try:
        state = database.complete_issued_exam(
            exam_id=exam_id,
            history_entry=history_entry,
            question_outcomes=question_outcomes,
            passed=passed,
            known_question_ids=known_ids,
            session_id=ctx.session_id,
        )
    except database.IssuedExamNotFound:
        raise HTTPException(status_code=403, detail="Nieznany egzamin: nie został wydany przez serwer dla tej sesji.")
    except database.IssuedExamAlreadyCompleted:
        raise HTTPException(status_code=409, detail="Ten egzamin został już zakończony.")
    response = _hydrate_session_response(state)
    # Graded result for the review screen. Sent only now, after completion, so the key is never exposed earlier.
    response.exam_result = {
        "examId": history_entry["id"],
        "scope": scope,
        "score": score,
        "total": total,
        "percent": percent,
        "passed": passed,
        "timeSpentSeconds": time_spent,
        "userAnswers": user_answers_str,
        "outcomes": [{"id": item["id"], "is_correct": item["is_correct"]} for item in question_outcomes],
        "questions": normalized_questions,
    }
    return response


@app.delete("/api/session/stats", response_model=SessionStateResponse)
def delete_session_stats(
    include_history: bool = Query(False, description="Also clear completed exam history"),
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Resets session statistics (optionally clearing exam_history too)."""
    state = database.reset_stats(include_history=include_history, session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.delete("/api/session/exam-history", response_model=SessionStateResponse)
def delete_exam_history(
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Clears completed exam history."""
    state = database.clear_exam_history(session_id=ctx.session_id)
    return _hydrate_session_response(state)


@app.put("/api/session/theme", response_model=SessionStateResponse)
async def put_session_theme(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """Saves theme preference ('light', 'dark', or null)."""
    payload: ThemeUpdateRequest = await _parse_bounded_model(
        request,
        ThemeUpdateRequest,
        max_bytes=MAX_THEME_PAYLOAD_BYTES,
        size_error_detail="Przekroczono maksymalny dozwolony rozmiar danych motywu (1 KB).",
    )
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
async def post_session_import(
    request: Request,
    ctx: SessionContext = Depends(resolve_session_mutation_context),
) -> SessionStateResponse:
    """One-time migration of localStorage data if the server session is empty."""
    payload: SessionImportRequest = await _parse_bounded_model(
        request,
        SessionImportRequest,
        max_bytes=MAX_ACTIVE_EXAM_BYTES,
        size_error_detail="Przekroczono maksymalny dozwolony rozmiar importu sesji (256 KB).",
    )
    raw_data = payload.model_dump(exclude_none=True)
    q_lookup = _get_questions_lookup()
    known_ids = set(q_lookup.keys())

    if payload.active_exam is not None and isinstance(raw_data.get("active_exam"), dict):
        # Validate exactly as before (unknown or duplicate questions are still rejected) ...
        raw_data["active_exam"]["questions"] = [
            _strip_answer_key(q)
            for q in _validate_and_project_exam_questions(
                raw_data["active_exam"].get("questions") or [],
                q_lookup,
            )
        ]
        raw_data["active_exam"]["userAnswers"] = _validate_exam_user_answers(
            raw_data["active_exam"].get("userAnswers") or {},
            q_lookup,
        )
    # ... then drop it: an imported active exam has no server-issued record, so it cannot be verified or completed.
    raw_data.pop("active_exam", None)

    try:
        state, imported = database.import_session_data(
            raw_data,
            known_question_ids=known_ids,
            session_id=ctx.session_id,
        )
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="Nieprawidłowy format danych importu sesji.")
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
