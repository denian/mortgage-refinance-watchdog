"""Password sign-in for the web UI.

One shared password, WEB_PASSWORD in .env (read on each request, so changing
it there takes effect without a restart and signs every device out). A
successful sign-in sets a signed cookie that lasts SESSION_DAYS. Standard
library only: the cookie is "<expiry>.<HMAC-SHA256 of expiry>", keyed by a
hash of the password.
"""
import hashlib
import hmac
import time
from pathlib import Path

from dotenv import dotenv_values

COOKIE_NAME = "mm_session"
SESSION_DAYS = 30
SESSION_SECONDS = SESSION_DAYS * 24 * 3600

# Failed sign-ins per client address: more than MAX_FAILURES within
# FAILURE_WINDOW seconds locks that address out until the window passes.
MAX_FAILURES = 10
FAILURE_WINDOW = 15 * 60
_failures: dict[str, list[float]] = {}

_cache: dict = {"key": None, "password": ""}


def load_password(env_path: Path) -> str:
    """WEB_PASSWORD from .env, re-read only when the file changes."""
    try:
        mtime = env_path.stat().st_mtime_ns
    except OSError:
        return ""
    if _cache["key"] != (str(env_path), mtime):
        _cache["password"] = (dotenv_values(env_path).get("WEB_PASSWORD") or "").strip()
        _cache["key"] = (str(env_path), mtime)
    return _cache["password"]


def _signing_key(password: str) -> bytes:
    return hashlib.sha256(b"mortgage-monitor-session\0" + password.encode()).digest()


def _sign(password: str, expiry: int) -> str:
    return hmac.new(_signing_key(password), str(expiry).encode(), hashlib.sha256).hexdigest()


def make_token(password: str, now: float | None = None) -> str:
    expiry = int((now or time.time()) + SESSION_SECONDS)
    return f"{expiry}.{_sign(password, expiry)}"


def token_valid(token: str | None, password: str, now: float | None = None) -> bool:
    if not token or not password:
        return False
    expiry_text, _, sig = token.partition(".")
    if not expiry_text.isdigit() or int(expiry_text) < (now or time.time()):
        return False
    return hmac.compare_digest(sig, _sign(password, int(expiry_text)))


def password_matches(attempt: str, password: str) -> bool:
    if not password:
        return False
    return hmac.compare_digest(attempt.strip().encode(), password.encode())


def locked_out(client: str, now: float | None = None) -> bool:
    now = now or time.time()
    recent = [t for t in _failures.get(client, []) if now - t < FAILURE_WINDOW]
    _failures[client] = recent
    return len(recent) >= MAX_FAILURES


def record_failure(client: str, now: float | None = None) -> None:
    _failures.setdefault(client, []).append(now or time.time())


def clear_failures(client: str) -> None:
    _failures.pop(client, None)


def safe_next(target: str | None) -> str:
    """Only same-site paths are allowed as the post-sign-in destination."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target
