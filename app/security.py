import hashlib
import logging
import os
import re
import secrets
from typing import Any, Optional
from fastapi import Request

logger = logging.getLogger("observer.security")

SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"sk-or-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(r"(?i)(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp):\/\/[^\s:@'\"]+:[^\s@'\"]+@[^\s'\"/]+[^\s'\"]*"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"(?i)((?:api[_-]?key|secret|token|password|auth_token|client_secret)\s*[=:]\s*)['\"]?[^\s'\"]{8,}['\"]?"),
    re.compile(r"AIza[0-9A-Za-z\-_]{35}"),
    re.compile(r"hf_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)((?:aws_secret_access_key|aws_secret_key|secret_key|secret_access_key)\s*[=:]\s*)['\"]?[A-Za-z0-9/+=]{40}['\"]?"),
    re.compile(r"(?<![A-Za-z0-9/+=_\-])(?=[A-Za-z0-9/+=_\-]{32,})(?=[A-Za-z0-9/+=_\-]*[a-z])(?=[A-Za-z0-9/+=_\-]*[A-Z])(?=[A-Za-z0-9/+=_\-]*[0-9])[A-Za-z0-9/+=_\-]{32,}(?![A-Za-z0-9/+=_\-])"),
]


def scrub_text(s: Optional[str]) -> Optional[str]:
    """Redact known credentials and high-entropy secrets from text."""
    if not isinstance(s, str):
        return s
    for p in SECRET_PATTERNS:
        s = p.sub(lambda m: (m.group(1) if m.lastindex else "") + "[REDACTED]", s)
    return s


def scrub_json(o: Any) -> Any:
    """Recursively scrub strings within JSON data structures."""
    if isinstance(o, str):
        return scrub_text(o)
    if isinstance(o, list):
        return [scrub_json(x) for x in o]
    if isinstance(o, dict):
        return {k: scrub_json(v) for k, v in o.items()}
    return o


def scrub_record(rec: dict) -> dict:
    """Single scrubbing boundary for every persisted field."""
    if "request" in rec and rec["request"] is not None:
        rec["request"] = scrub_json(rec["request"])
    if "response_text" in rec and rec["response_text"] is not None:
        rec["response_text"] = scrub_text(rec["response_text"])
    if "tool_calls" in rec and rec["tool_calls"] is not None:
        rec["tool_calls"] = scrub_json(rec["tool_calls"])
    if "error" in rec and rec["error"] is not None:
        rec["error"] = scrub_text(str(rec["error"]))
    return rec


def extract_session_token(request: Request) -> Optional[str]:
    """Extract authenticated user session token from cookie, header, or query parameters."""
    cookie_token = request.cookies.get("volt_session")
    if cookie_token and cookie_token.startswith("volt_sess_"):
        return cookie_token

    auth_header = request.headers.get("authorization", "").strip()
    if auth_header:
        parts = auth_header.split(None, 1)
        token_candidate = parts[1] if (len(parts) == 2 and parts[0].lower() == "bearer") else auth_header
        if token_candidate.startswith("volt_sess_"):
            return token_candidate

    for h in ("x-session-token", "x-volt-session", "x-user-token"):
        val = request.headers.get(h, "").strip()
        if val.startswith("volt_sess_"):
            return val

    for q in ("session_token", "volt_session"):
        val = request.query_params.get(q, "").strip()
        if val.startswith("volt_sess_"):
            return val

    return None


def check_auth(request: Request) -> bool:
    """
    Verify shared-token authentication using constant-time comparison.
    If OBSERVER_AUTH_TOKEN is unset, verifies whether REQUIRE_AUTH is strictly enforced.
    Also honors active user sessions from Google Login.
    """
    token = os.environ.get("OBSERVER_AUTH_TOKEN") or os.environ.get("OBSERVER_TOKEN")
    require_auth = os.environ.get("REQUIRE_AUTH", "").lower() in ("true", "1")

    # Check for authenticated user session from Google Login
    sess_token = extract_session_token(request)
    if sess_token:
        try:
            from app.storage import _IN_MEMORY_SESSIONS
            if sess_token in _IN_MEMORY_SESSIONS:
                return True
        except Exception:
            pass

    if not token:
        if require_auth or os.environ.get("ENV", "").lower() == "production":
            logger.error("Authentication required but OBSERVER_AUTH_TOKEN is unset.")
            return False
        return True

    # Candidate 1: Authorization header
    auth_header = request.headers.get("authorization", "").strip()
    if auth_header:
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and secrets.compare_digest(parts[1], token):
            return True
        if secrets.compare_digest(auth_header, token):
            return True

    # Candidate 2: X-Observer-Token
    obs_token = request.headers.get("x-observer-token")
    if obs_token and secrets.compare_digest(obs_token, token):
        return True

    # Candidate 3: X-API-Key
    api_key = request.headers.get("x-api-key")
    if api_key and secrets.compare_digest(api_key, token):
        return True

    # Candidate 4: Query parameter (convenient for browser dashboard)
    param_token = request.query_params.get("token")
    if param_token and secrets.compare_digest(param_token, token):
        return True

    return False



def mask_api_key(key: Optional[str]) -> str:
    """
    Safely mask an API key for identification without exposing secret credentials.
    Example: 'AIzaSyBC1234567890abcdef1234567890' -> 'AIzaSy...7890'
    """
    if not key or not isinstance(key, str):
        return "not-configured"
    clean = key.strip()
    if clean.lower().startswith("bearer "):
        clean = clean[7:].strip()
    if not clean or clean in ("none", "test", "test-key"):
        return "not-configured"
    if len(clean) <= 10:
        return clean[:2] + "••••" + clean[-2:]
    return f"{clean[:6]}...{clean[-4:]}"


def hash_api_key(key: Optional[str]) -> str:
    """Deterministic hash of API key for safe indexing and collision matching."""
    if not key or not isinstance(key, str):
        return "anonymous"
    clean = key.strip()
    if clean.lower().startswith("bearer "):
        clean = clean[7:].strip()
    if not clean:
        return "anonymous"
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:16]


ADMIN_LOGIN_EMAIL = os.environ.get("ADMIN_LOGIN_EMAIL", "sanjaidhonicsk@gmail.com").strip().lower()
DEFAULT_ADMIN_PASSWORD_HASH = "volt_admin_salt_2026:5a4c62da668973ce405dd14125feed909bddff5a87a3c8931dda1fd934494cf6"


def verify_admin_credentials(email: str, password: str) -> bool:
    """Verify administrator email and password using constant-time PBKDF2-SHA256 comparison."""
    clean_email = (email or "").strip().lower()
    if not clean_email or not password:
        return False
    expected_email = os.environ.get("ADMIN_LOGIN_EMAIL", ADMIN_LOGIN_EMAIL).strip().lower()
    if not secrets.compare_digest(clean_email, expected_email):
        return False

    env_pw = os.environ.get("ADMIN_PASSWORD")
    if env_pw:
        return secrets.compare_digest(password, env_pw)

    stored_hash = os.environ.get("ADMIN_PASSWORD_HASH", DEFAULT_ADMIN_PASSWORD_HASH)
    if ":" not in stored_hash:
        return False
    salt, expected_hex = stored_hash.split(":", 1)
    computed_hex = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200000).hex()
    return secrets.compare_digest(computed_hex, expected_hex)


def check_admin_auth(request: Request) -> bool:
    """
    Verify whether the incoming request has valid Administrator access.
    Checks VOLT_ADMIN_KEY / OBSERVER_ADMIN_KEY tokens OR an authenticated admin
    session belonging strictly to ADMIN_LOGIN_EMAIL.
    """
    # Candidate 0: Authenticated admin user session from /api/auth/admin/login
    sess_token = extract_session_token(request)
    if sess_token:
        try:
            from app.storage import _IN_MEMORY_SESSIONS
            sess = _IN_MEMORY_SESSIONS.get(sess_token)
            expected_email = os.environ.get("ADMIN_LOGIN_EMAIL", ADMIN_LOGIN_EMAIL).strip().lower()
            if sess and sess.get("role") == "admin" and sess.get("email", "").strip().lower() == expected_email:
                return True
        except Exception:
            pass

    admin_key = (
        os.environ.get("VOLT_ADMIN_KEY")
        or os.environ.get("VOLT_ADMIN_TOKEN")
        or os.environ.get("OBSERVER_ADMIN_KEY")
        or os.environ.get("OBSERVER_ADMIN_TOKEN")
        or os.environ.get("OBSERVER_AUTH_TOKEN")
    )
    if not admin_key or not admin_key.strip():
        # Strict security: If admin key is not configured, NO ONE can authenticate as admin
        return False

    admin_key = admin_key.strip()

    # Candidate 1: X-Volt-Token, X-Volt-Key, X-Admin-Token, or X-Admin-Key headers
    for h_name in ("x-volt-token", "x-volt-key", "x-admin-token", "x-admin-key"):
        h_val = request.headers.get(h_name, "").strip()
        if h_val and secrets.compare_digest(h_val, admin_key):
            return True

    # Candidate 2: Authorization header
    auth_header = request.headers.get("authorization", "").strip()
    if auth_header:
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer" and secrets.compare_digest(parts[1], admin_key):
            return True
        if secrets.compare_digest(auth_header, admin_key):
            return True

    # Candidate 3: X-Observer-Token
    obs_token = request.headers.get("x-observer-token", "").strip()
    if obs_token and secrets.compare_digest(obs_token, admin_key):
        return True

    # Candidate 4: Query parameter ?admin_token=... or ?admin_key=... or ?token=...
    for q_name in ("admin_token", "admin_key", "token"):
        q_val = request.query_params.get(q_name, "").strip()
        if q_val and secrets.compare_digest(q_val, admin_key):
            return True

    return False

