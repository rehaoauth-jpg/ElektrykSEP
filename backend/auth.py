from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import urlencode

import httpx
from fastapi import Request

from backend import database

SESSION_COOKIE_NAME = "elektryk_session"
OAUTH_STATE_COOKIE_NAME = "elektryk_oauth_state"

SESSION_TTL_SECONDS = 30 * 24 * 3600  # 30 days
OAUTH_STATE_TTL_SECONDS = 10 * 60     # 10 minutes

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

_secret_lock = threading.Lock()


def get_google_client_id() -> str:
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def get_google_client_secret() -> str:
    return os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()


def is_google_enabled() -> bool:
    return bool(get_google_client_id() and get_google_client_secret())


def is_auth_required() -> bool:
    raw = os.environ.get("AUTH_REQUIRED", "").strip().lower()
    if raw in {"true", "1", "yes", "on"}:
        return True
    if raw in {"false", "0", "no", "off"}:
        return False
    return is_google_enabled()


def get_allowed_emails() -> Set[str]:
    raw = os.environ.get("ALLOWED_EMAILS", "").strip()
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def get_admin_emails() -> Set[str]:
    """Returns lowercased set of admin email addresses configured in ADMIN_EMAILS."""
    raw = os.environ.get("ADMIN_EMAILS", "").strip()
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def is_admin_email(email: Optional[str]) -> bool:
    """Checks whether the given email belongs to the configured ADMIN_EMAILS list."""
    if not email:
        return False
    return email.strip().lower() in get_admin_emails()


def is_https_request(request: Request) -> bool:
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    if forwarded_proto:
        first_proto = forwarded_proto.split(",")[0].strip().lower()
        if first_proto == "https":
            return True
    return request.url.scheme.lower() == "https"


def get_redirect_uri(request: Request) -> str:
    explicit = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
    if explicit:
        return explicit

    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    proto = (
        forwarded_proto.split(",")[0].strip().lower()
        if forwarded_proto
        else request.url.scheme
    ) or "http"

    forwarded_host = request.headers.get("x-forwarded-host", "")
    host = (
        forwarded_host.split(",")[0].strip()
        if forwarded_host
        else (request.headers.get("host") or request.url.netloc)
    )
    return f"{proto}://{host}/api/auth/google/callback"


def get_session_secret() -> str:
    env_secret = os.environ.get("SESSION_SECRET", "").strip()
    if env_secret:
        return env_secret

    with _secret_lock:
        secret_file = database.get_db_path().parent / ".session_secret"
        secret_file.parent.mkdir(parents=True, exist_ok=True)
        if secret_file.exists():
            stored = secret_file.read_text(encoding="utf-8").strip()
            if stored:
                return stored

        generated = secrets.token_urlsafe(48)
        secret_file.write_text(generated, encoding="utf-8")
        try:
            os.chmod(secret_file, 0o600)
        except OSError:
            pass
        return generated


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def sign_cookie_payload(payload: Dict[str, Any], ttl_seconds: int) -> str:
    """Serializes and HMAC-SHA256 signs a JSON payload with an expiration timestamp."""
    data = dict(payload)
    data["exp"] = int(time.time()) + int(ttl_seconds)
    raw_json = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    payload_b64 = _b64url_encode(raw_json)
    secret_bytes = get_session_secret().encode("utf-8")
    sig = hmac.new(secret_bytes, payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_cookie_payload(token: Optional[str]) -> Optional[Dict[str, Any]]:
    """Verifies HMAC-SHA256 signature and expiration of a signed cookie token."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        secret_bytes = get_session_secret().encode("utf-8")
        expected_sig = hmac.new(secret_bytes, payload_b64.encode("ascii"), hashlib.sha256).digest()
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        parsed = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if not isinstance(parsed, dict):
            return None
        exp = parsed.get("exp")
        if exp is None or int(exp) < int(time.time()):
            return None
        return parsed
    except Exception:
        return None


def generate_pkce_pair() -> Tuple[str, str]:
    """Generates a PKCE (code_verifier, code_challenge) pair using S256."""
    code_verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = _b64url_encode(digest)
    return code_verifier, code_challenge


def build_google_authorize_url(
    redirect_uri: str,
    state: str,
    code_challenge: str,
) -> str:
    params = {
        "client_id": get_google_client_id(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_userinfo(
    code: str,
    code_verifier: str,
    redirect_uri: str,
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Exchanges authorization code with PKCE for Google tokens and fetches OpenID userinfo."""
    token_payload = {
        "client_id": get_google_client_id(),
        "client_secret": get_google_client_secret(),
        "code": code,
        "code_verifier": code_verifier,
        "grant_type": "authorization_code",
        "redirect_uri": redirect_uri,
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(GOOGLE_TOKEN_URL, data=token_payload)
        if token_resp.status_code != 200:
            return None, "token_exchange_failed"
        try:
            token_data = token_resp.json()
        except Exception:
            return None, "token_exchange_failed"

        access_token = token_data.get("access_token") if isinstance(token_data, dict) else None
        if not access_token:
            return None, "token_exchange_failed"

        userinfo_resp = await client.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if userinfo_resp.status_code != 200:
            return None, "userinfo_failed"
        try:
            userinfo = userinfo_resp.json()
        except Exception:
            return None, "userinfo_failed"

    if not isinstance(userinfo, dict):
        return None, "userinfo_failed"

    sub = str(userinfo.get("sub") or "").strip()
    email = str(userinfo.get("email") or "").strip()
    email_verified = userinfo.get("email_verified")
    is_verified = email_verified is True or str(email_verified).lower() == "true"

    if not sub or not email:
        return None, "userinfo_failed"
    if not is_verified:
        return None, "email_not_verified"

    allowed = get_allowed_emails()
    admins = get_admin_emails()
    if allowed and email.lower() not in allowed and email.lower() not in admins:
        return None, "email_not_allowed"

    return {
        "sub": sub,
        "email": email,
        "name": str(userinfo.get("name") or email),
        "picture": userinfo.get("picture"),
    }, None
