"""Login sessions kept in memory: token -> username, created_at, last_activity (UTC).
The store is empty after a restart, so everyone has to log in again.

A session expires (see config.py, read at call time):
- "idle":     now - last_activity > IDLE_TIMEOUT_MINUTES
- "absolute": now - created_at   > ABSOLUTE_TIMEOUT_HOURS
Exactly at the limit it is still valid. The reason is the limit that was passed first
(on a tie: "absolute"); expired_at is the moment of that limit.

Every lookup (check_session, end_session) first removes ALL expired sessions and returns
them, so the caller can log each one exactly once. This module does not import audit."""
import secrets
import threading
from collections import namedtuple
from datetime import datetime, timedelta, timezone

import config

Expired = namedtuple("Expired", "username reason expired_at")

_lock = threading.Lock()
_sessions = {}  # token -> {"username": str, "created_at": datetime, "last_activity": datetime}


def _resolve_now(now):
    """The given time, or the current UTC time. Resolved at call time, never at definition."""
    return datetime.now(timezone.utc) if now is None else now


def _expiry(session, now):
    """(reason, expired_at) if the session has expired at `now`, else None."""
    idle_at = session["last_activity"] + timedelta(minutes=config.IDLE_TIMEOUT_MINUTES)
    absolute_at = session["created_at"] + timedelta(hours=config.ABSOLUTE_TIMEOUT_HOURS)
    reason, expired_at = ("absolute", absolute_at) if absolute_at <= idle_at else ("idle", idle_at)
    return (reason, expired_at) if now > expired_at else None


def _reap(now):
    """Remove every expired session and return them as Expired tuples. Call with _lock held."""
    expired = []
    for token, session in list(_sessions.items()):
        result = _expiry(session, now)
        if result is not None:
            del _sessions[token]
            expired.append(Expired(session["username"], *result))
    return expired


def create_session(username, now=None):
    """Start a new session for username and return its token. Raises ValueError for an empty name."""
    if not isinstance(username, str) or not username.strip():
        raise ValueError("Username must not be empty.")
    now = _resolve_now(now)
    token = secrets.token_urlsafe(32)
    with _lock:
        _sessions[token] = {"username": username, "created_at": now, "last_activity": now}
    return token


def check_session(token, now=None, touch=False):
    """(username or None, expired sessions removed by this call).
    touch=True marks a valid session as active at `now` (only for real user actions).
    Expired sessions are removed before the update, so activity never revives one."""
    now = _resolve_now(now)
    with _lock:
        expired = _reap(now)
        session = _sessions.get(token) if isinstance(token, str) and token else None
        if session is None:
            return None, expired
        if touch:
            session["last_activity"] = now
        return session["username"], expired


def end_session(token, now=None):
    """End one session. (username or None, expired sessions removed by this call).
    The username is None if the token was not a valid session, also when it had just expired."""
    now = _resolve_now(now)
    with _lock:
        expired = _reap(now)
        session = _sessions.pop(token, None) if isinstance(token, str) and token else None
    return (None if session is None else session["username"]), expired
