from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from typing import Any, Dict, Optional, Set, Tuple
from urllib.parse import urlencode, urlsplit, urlunsplit

import httpx
from fastapi import Request

from backend import database

SESSION_COOKIE_NAME = "elektryk_session"
OAUTH_STATE_COOKIE_NAME = "elektryk_oauth_state"
CSRF_COOKIE_NAME = "elektryk_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"

DEFAULT_SESSION_TTL_SECONDS = 24 * 3600  # 24 hours
OAUTH_STATE_TTL_SECONDS = 10 * 60     # 10 minutes


def _parse_int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        val = int(raw)
        return val if val >= minimum else default
    except ValueError:
        return default


SESSION_TTL_SECONDS = _parse_int_env("SESSION_TTL_SECONDS", DEFAULT_SESSION_TTL_SECONDS)


def get_session_ttl_seconds() -> int:
    """Returns configured session TTL in seconds (env SESSION_TTL_SECONDS, default 24 hours)."""
    raw = os.environ.get("SESSION_TTL_SECONDS", "").strip()
    if raw:
        try:
            val = int(raw)
            if val >= 1:
                return val
        except ValueError:
            pass
    return int(SESSION_TTL_SECONDS) if SESSION_TTL_SECONDS >= 1 else DEFAULT_SESSION_TTL_SECONDS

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
    return _parse_bool_env("AUTH_REQUIRED", default=True)


def is_allow_all_google_accounts() -> bool:
    return _parse_bool_env("ALLOW_ALL_GOOGLE_ACCOUNTS", default=True)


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


def is_email_allowed(email: Optional[str]) -> bool:
    """Checks whether an email is permitted: ALLOWED_EMAILS restricts access when set; otherwise controlled by ALLOW_ALL_GOOGLE_ACCOUNTS / ADMIN_EMAILS."""
    if not email or not email.strip():
        return False
    normalized = email.strip().lower()
    allowed = get_allowed_emails()
    admins = get_admin_emails()
    if allowed:
        return normalized in allowed or normalized in admins
    if is_allow_all_google_accounts():
        return True
    return normalized in admins


def is_admin_email(email: Optional[str]) -> bool:
    """Checks whether the given email belongs to the configured ADMIN_EMAILS list."""
    if not email:
        return False
    return email.strip().lower() in get_admin_emails()


def is_https_request(request: Request) -> bool:
    if is_force_https_cookies():
        return True

    explicit = os.environ.get("GOOGLE_REDIRECT_URI", "").strip().lower()
    if explicit.startswith("https://"):
        return True

    app_base_url = os.environ.get("APP_BASE_URL", "").strip().lower()
    if app_base_url.startswith("https://"):
        return True

    if request.url.scheme.lower() == "https":
        return True

    try:
        return _get_trusted_forwarded_proto(request) == "https"
    except InvalidHostError:
        return False


_LOCAL_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})
HSTS_MAX_AGE_SECONDS = 31536000  # 1 year; deliberately no includeSubDomains


def is_local_request(request: Request) -> bool:
    """True when the request's host name is localhost, 127.0.0.1 or [::1] (plain-http local dev)."""
    try:
        host = (request.url.hostname or "").lower()
    except Exception:
        return False
    return host in _LOCAL_HOSTNAMES


def should_use_secure_cookies(request: Request) -> bool:
    """Secure cookie flag defaults to True; only local hosts get non-Secure cookies over plain http.

    FORCE_HTTPS_COOKIES=true always forces Secure. HTTPS detection goes through is_https_request,
    so a spoofed Host of 'localhost' cannot weaken a request that is really https.
    """
    if is_force_https_cookies():
        return True
    if is_https_request(request):
        return True
    return not is_local_request(request)


def should_send_hsts(request: Request) -> bool:
    """HSTS only on HTTPS requests (is_https_request logic, no raw header trust) and never for localhost."""
    if is_local_request(request):
        return False
    return is_https_request(request)


class InvalidHostError(ValueError):
    """Raised when Host, X-Forwarded-Host, or configured base URL is invalid or untrusted."""


_HOST_PORT_RE = re.compile(
    r"^(?:"
    r"(\[[0-9a-fA-F:]+\])"
    r"|"
    r"([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)"
    r")(?::([0-9]{1,5}))?$"
)


def _parse_bool_env(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if raw in {"true", "1", "yes", "on"}:
        return True
    if raw in {"false", "0", "no", "off"}:
        return False
    return default


def is_trust_proxy_headers_enabled() -> bool:
    return _parse_bool_env("TRUST_PROXY_HEADERS", default=False)


def is_force_https_cookies() -> bool:
    return _parse_bool_env("FORCE_HTTPS_COOKIES", default=False)


def is_rate_limit_enabled() -> bool:
    return _parse_bool_env("RATE_LIMIT_ENABLED", default=True)


def get_trusted_proxy_ips() -> Tuple[str, ...]:
    raw = os.environ.get("TRUSTED_PROXY_IPS")
    if raw is None or not raw.strip():
        raw = "127.0.0.1,::1"
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def get_trusted_hosts() -> Set[str]:
    raw = os.environ.get("TRUSTED_HOSTS", "").strip()
    if not raw:
        return set()
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _is_trusted_proxy_entry(client_host: str) -> bool:
    """Matches an IP or proxy identifier against TRUSTED_PROXY_IPS."""
    clean_host = (client_host or "").strip()
    if not clean_host:
        return False

    try:
        parsed_ip = ipaddress.ip_address(clean_host)
        normalized_ip = (
            parsed_ip.ipv4_mapped
            if isinstance(parsed_ip, ipaddress.IPv6Address) and parsed_ip.ipv4_mapped is not None
            else parsed_ip
        )
    except ValueError:
        parsed_ip = None
        normalized_ip = None

    for entry in get_trusted_proxy_ips():
        if entry == "*":
            continue
        if parsed_ip is not None and normalized_ip is not None:
            try:
                net = ipaddress.ip_network(entry, strict=False)
                if normalized_ip in net or parsed_ip in net:
                    return True
                continue
            except ValueError:
                pass
        if clean_host == entry:
            return True
    return False


def is_trusted_proxy_client(request: Request) -> bool:
    client = getattr(request, "client", None)
    client_host = (getattr(client, "host", None) or "").strip() if client else ""
    return _is_trusted_proxy_entry(client_host)


def get_client_ip(request: Request) -> str:
    """Extracts client IP safely: honors X-Forwarded-For / X-Real-IP ONLY from trusted proxies."""
    client = getattr(request, "client", None)
    peer_host = (getattr(client, "host", None) or "").strip() if client else ""

    if is_trust_proxy_headers_enabled() and is_trusted_proxy_client(request):
        raw_xff = request.headers.get("x-forwarded-for", "").strip()
        if raw_xff:
            hops = [part.strip() for part in raw_xff.split(",") if part.strip()]
            last_valid_ip: Optional[str] = None
            for hop in reversed(hops):
                try:
                    parsed = ipaddress.ip_address(hop)
                    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
                        parsed = parsed.ipv4_mapped
                    norm_hop = str(parsed)
                except ValueError:
                    continue
                last_valid_ip = norm_hop
                if not _is_trusted_proxy_entry(norm_hop):
                    return norm_hop
            if last_valid_ip:
                return last_valid_ip

        raw_xri = request.headers.get("x-real-ip", "").strip()
        if raw_xri:
            try:
                parsed = ipaddress.ip_address(raw_xri)
                if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
                    parsed = parsed.ipv4_mapped
                return str(parsed)
            except ValueError:
                pass

    return peer_host or "unknown"


def _validate_host(raw_host: str) -> str:
    if not raw_host or any(ch.isspace() or ord(ch) < 32 for ch in raw_host):
        raise InvalidHostError("Malformed host header")
    host = raw_host.lower()
    if len(host) > 255 or any(ch in host for ch in "@/\\?#;,"):
        raise InvalidHostError("Malformed host header")

    match = _HOST_PORT_RE.fullmatch(host)
    if not match:
        raise InvalidHostError("Malformed host header")

    ipv6_part, name_part, port_part = match.groups()
    if ipv6_part:
        try:
            ipaddress.IPv6Address(ipv6_part[1:-1])
        except ValueError as exc:
            raise InvalidHostError("Invalid IPv6 host header") from exc
    elif name_part and len(name_part) > 253:
        raise InvalidHostError("Hostname exceeds 253 characters")

    if port_part is not None:
        port = int(port_part)
        if port < 1 or port > 65535:
            raise InvalidHostError("Invalid port in host header")

    return host


def _validate_configured_url(raw_url: str, *, allow_path: bool) -> str:
    if not raw_url or any(ch.isspace() or ord(ch) < 32 for ch in raw_url):
        raise InvalidHostError("Malformed configured URL")
    parsed = urlsplit(raw_url)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise InvalidHostError("Configured URL must use http or https")
    if not parsed.netloc or parsed.username is not None or parsed.password is not None:
        raise InvalidHostError("Configured URL has invalid authority")
    if parsed.query or parsed.fragment:
        raise InvalidHostError("Configured URL must not contain query or fragment")

    validated_host = _validate_host(parsed.netloc)
    clean_path = parsed.path if allow_path else parsed.path.rstrip("/")
    if ".." in clean_path.split("/"):
        raise InvalidHostError("Configured URL path contains traversal segment")
    if allow_path:
        return f"{scheme}://{validated_host}{clean_path}"
    return f"{scheme}://{validated_host}{clean_path}"


def _get_trusted_forwarded_proto(request: Request) -> Optional[str]:
    """Reads and validates X-Forwarded-Proto ('http' or 'https') only from trusted proxies."""
    if not (is_trust_proxy_headers_enabled() and is_trusted_proxy_client(request)):
        return None
    raw_fwd_proto = request.headers.get("x-forwarded-proto", "").strip()
    if not raw_fwd_proto:
        return None
    proto = raw_fwd_proto.split(",")[0].strip().lower()
    if proto not in {"http", "https"}:
        raise InvalidHostError("Invalid X-Forwarded-Proto header")
    return proto


def get_redirect_uri(request: Request) -> str:
    explicit = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
    if explicit:
        return _validate_configured_url(explicit, allow_path=True)

    app_base_url = os.environ.get("APP_BASE_URL", "").strip()
    if app_base_url:
        base = _validate_configured_url(app_base_url, allow_path=False)
        return f"{base}/api/auth/google/callback"

    trusted_hosts = get_trusted_hosts()
    forwarded_proto = _get_trusted_forwarded_proto(request)
    scheme = forwarded_proto or (request.url.scheme or "http").lower()
    if scheme not in {"http", "https"}:
        raise InvalidHostError("Invalid request scheme")

    if is_trust_proxy_headers_enabled() and is_trusted_proxy_client(request):
        raw_fwd_host = request.headers.get("x-forwarded-host", "").strip()
        if raw_fwd_host and trusted_hosts:
            parts = [p.strip() for p in raw_fwd_host.split(",")]
            if not parts or any(not p for p in parts):
                raise InvalidHostError("Malformed X-Forwarded-Host header")
            validated_parts = [_validate_host(p) for p in parts]
            if any(h not in trusted_hosts for h in validated_parts):
                raise InvalidHostError("Untrusted X-Forwarded-Host")
            fwd_host = validated_parts[0]
            return f"{scheme}://{fwd_host}/api/auth/google/callback"

    raw_host = (request.headers.get("host") or request.url.netloc or "").strip()
    host = _validate_host(raw_host)
    if trusted_hosts and host not in trusted_hosts:
        raise InvalidHostError("Untrusted Host header")
    return f"{scheme}://{host}/api/auth/google/callback"


def generate_csrf_token() -> str:
    """Generates a cryptographically random token for double-submit CSRF protection."""
    return secrets.token_urlsafe(32)


def _normalize_origin_from_parts(scheme: str, netloc: str) -> str:
    clean_scheme = scheme.lower()
    validated = _validate_host(netloc)
    if validated.startswith("["):
        bracket_end = validated.find("]")
        host_part = validated[: bracket_end + 1]
        port_part = validated[bracket_end + 2 :] if validated[bracket_end + 1 :].startswith(":") else None
    elif ":" in validated:
        host_part, port_part = validated.rsplit(":", 1)
    else:
        host_part, port_part = validated, None

    if (clean_scheme == "http" and port_part == "80") or (clean_scheme == "https" and port_part == "443"):
        return f"{clean_scheme}://{host_part}"
    return f"{clean_scheme}://{validated}"


def get_expected_origin(request: Request) -> str:
    """Resolves the canonical expected origin (scheme://host[:port]) for same-origin CSRF checks."""
    explicit = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
    if explicit:
        parsed = urlsplit(_validate_configured_url(explicit, allow_path=True))
        return _normalize_origin_from_parts(parsed.scheme, parsed.netloc)

    app_base_url = os.environ.get("APP_BASE_URL", "").strip()
    if app_base_url:
        parsed = urlsplit(_validate_configured_url(app_base_url, allow_path=False))
        return _normalize_origin_from_parts(parsed.scheme, parsed.netloc)

    redirect_uri = get_redirect_uri(request)
    parsed = urlsplit(redirect_uri)
    forwarded_proto = _get_trusted_forwarded_proto(request)
    scheme = forwarded_proto or ("https" if is_https_request(request) else parsed.scheme.lower())
    return _normalize_origin_from_parts(scheme, parsed.netloc)


def is_same_origin_header(raw_value: str, expected_origin: str, *, allow_path: bool) -> bool:
    """Validates an Origin or Referer header strictly against the expected origin."""
    val = (raw_value or "").strip()
    if not val or val.lower() == "null" or any(ch.isspace() or ord(ch) < 32 for ch in val):
        return False
    try:
        parsed = urlsplit(val)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"} or not parsed.netloc:
            return False
        if parsed.username is not None or parsed.password is not None:
            return False
        if not allow_path and (parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            return False
        return _normalize_origin_from_parts(scheme, parsed.netloc) == expected_origin
    except Exception:
        return False


_session_secret_cache: Dict[str, str] = {}


def is_require_session_secret() -> bool:
    return _parse_bool_env("REQUIRE_SESSION_SECRET", default=False)


def _get_session_secret_file() -> Path:
    override = os.environ.get("SESSION_SECRET_FILE", "").strip()
    if override:
        p = Path(override)
        return p if p.is_absolute() else (database.PROJECT_ROOT / p)
    return database.get_db_path().parent / ".session_secret"


def clear_session_secret_cache() -> None:
    """Clears the in-memory session secret cache (intended for tests)."""
    with _secret_lock:
        _session_secret_cache.clear()


def get_session_secret() -> str:
    env_secret = os.environ.get("SESSION_SECRET", "").strip()
    if env_secret:
        if is_require_session_secret() and len(env_secret) < 32:
            raise RuntimeError(
                "SESSION_SECRET must be at least 32 characters when REQUIRE_SESSION_SECRET=true."
            )
        return env_secret

    if is_require_session_secret():
        raise RuntimeError(
            "SESSION_SECRET environment variable must be set when REQUIRE_SESSION_SECRET=true."
        )

    with _secret_lock:
        secret_file = _get_session_secret_file()
        cache_key = str(secret_file.resolve())
        cached = _session_secret_cache.get(cache_key)
        if cached:
            return cached

        if not secret_file.parent.exists():
            secret_file.parent.mkdir(parents=True, exist_ok=True)

        generated = secrets.token_urlsafe(48)
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        try:
            fd = os.open(str(secret_file), flags, 0o600)
        except FileExistsError:
            stored = ""
            for _ in range(5):
                stored = secret_file.read_text(encoding="utf-8").strip()
                if stored:
                    break
                time.sleep(0.01)
            if not stored:
                raise RuntimeError(f"Existing session secret file '{secret_file}' is empty.")
            try:
                os.chmod(secret_file, 0o600)
            except OSError:
                pass
            _session_secret_cache[cache_key] = stored
            return stored

        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(generated)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
        finally:
            try:
                os.chmod(secret_file, 0o600)
            except OSError:
                pass

        _session_secret_cache[cache_key] = generated
        return generated


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def sign_cookie_payload(
    payload: Dict[str, Any],
    ttl_seconds: int,
    now_ts: Optional[int] = None,
) -> str:
    """Serializes and HMAC-SHA256 signs a JSON payload with an expiration timestamp."""
    data = dict(payload)
    base_ts = int(time.time()) if now_ts is None else int(now_ts)
    data["exp"] = base_ts + int(ttl_seconds)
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


def hash_session_jti(jti: str) -> str:
    """Returns the SHA-256 hex digest of a session token identifier (jti)."""
    return hashlib.sha256(str(jti).encode("utf-8")).hexdigest()


def create_session_token(
    user_id: str,
    ttl_seconds: Optional[int] = None,
) -> Tuple[str, str, int, int]:
    """Creates a signed session cookie carrying a unique jti.

    Returns (signed_cookie_token, jti_hash, created_at, expires_at).
    """
    ttl = int(ttl_seconds) if ttl_seconds is not None else get_session_ttl_seconds()
    now_ts = int(time.time())
    expires_at = now_ts + ttl
    jti = secrets.token_urlsafe(32)
    token = sign_cookie_payload(
        {"uid": str(user_id), "jti": jti},
        ttl_seconds=ttl,
        now_ts=now_ts,
    )
    return token, hash_session_jti(jti), now_ts, expires_at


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


MAX_AVATAR_URL_LENGTH = 2048


def sanitize_avatar_url(raw_url: Any) -> str:
    """Allows only valid https:// avatar URLs with non-empty host, no whitespace/control chars, and max 2048 chars."""
    if not isinstance(raw_url, str):
        return ""
    candidate = raw_url.strip()
    if not candidate or len(candidate) > MAX_AVATAR_URL_LENGTH:
        return ""
    if "\\" in candidate or any(ord(ch) < 0x20 or ord(ch) == 0x7F or ch.isspace() for ch in candidate):
        return ""
    try:
        parsed = urlsplit(candidate)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https":
        return ""
    if not parsed.netloc or not hostname:
        return ""
    if parsed.username is not None or parsed.password is not None:
        return ""
    return urlunsplit(("https", parsed.netloc, parsed.path, parsed.query, parsed.fragment))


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

    if not is_email_allowed(email):
        return None, "email_not_allowed"

    return {
        "sub": sub,
        "email": email,
        "name": str(userinfo.get("name") or email),
        "picture": sanitize_avatar_url(userinfo.get("picture")),
    }, None
