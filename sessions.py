"""Login sessions kept in memory: token -> username, created_at, last_activity (UTC).
The store is empty after a restart, so everyone has to log in again. No expiry yet:
get_username() is the place where idle and absolute timeouts will be checked."""
import secrets
import threading
from datetime import datetime, timezone

_lock = threading.Lock()
_sessions = {}  # token -> {"username": str, "created_at": datetime, "last_activity": datetime}


def _resolve_now(now):
    """The given time, or the current UTC time. Resolved at call time, never at definition."""
    return datetime.now(timezone.utc) if now is None else now


def create_session(username, now=None):
    """Start a new session for username and return its token. Raises ValueError for an empty name."""
    if not isinstance(username, str) or not username.strip():
        raise ValueError("Username must not be empty.")
    now = _resolve_now(now)
    token = secrets.token_urlsafe(32)
    with _lock:
        _sessions[token] = {"username": username, "created_at": now, "last_activity": now}
    return token


def get_username(token, now=None):
    """The username of a valid session, or None. Marks the session as active at `now`."""
    if not isinstance(token, str) or not token:
        return None
    now = _resolve_now(now)
    with _lock:
        session = _sessions.get(token)
        if session is None:
            return None
        session["last_activity"] = now
        return session["username"]


def end_session(token):
    """End one session. Returns its username, or None if the token was not a valid session."""
    if not isinstance(token, str) or not token:
        return None
    with _lock:
        session = _sessions.pop(token, None)
    return None if session is None else session["username"]
