"""Audit log of logins and damage report actions, in a separate SQLite file.
Append-only: this module only inserts and reads rows."""
import sqlite3
import sys
from datetime import datetime, timedelta, timezone

import auth

AUDIT_DB_PATH = "audit.db"  # read at call time, so tests can point it elsewhere
MAX_USERNAME_LENGTH = 50
MAX_FAILED_LOGINS = 5         # this many failed logins for one username ...
LOCKOUT_WINDOW_MINUTES = 15   # ... within this many minutes locks that username


def _connect():
    conn = sqlite3.connect(AUDIT_DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_log ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "timestamp_utc TEXT, "
        "username TEXT, "
        "action TEXT, "
        "outcome TEXT, "
        "target TEXT, "
        "details TEXT)"
    )
    return conn


def _short_username(username):
    if username is None:
        return None
    return str(username)[:MAX_USERNAME_LENGTH]


def _resolve_now(now):
    """The given time, or the current UTC time. Resolved at call time, never at definition."""
    return datetime.now(timezone.utc) if now is None else now


def _timestamp(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def log_event(username, action, outcome, target=None, details=None, now=None):
    """Insert one audit row. Never raises: on failure it prints a warning instead.
    now: optional timezone-aware time (for tests); default is the current UTC time."""
    try:
        conn = _connect()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO audit_log (timestamp_utc, username, action, outcome, target, details) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (_timestamp(_resolve_now(now)),
                     _short_username(username), action, outcome,
                     None if target is None else str(target),
                     None if details is None else str(details)),
                )
        finally:
            conn.close()
    except Exception as error:
        print(f"WARNING: audit log failed ({action}/{outcome}): {error}", file=sys.stderr)


def list_events(limit=50):
    """Newest events first, as tuples in table column order."""
    conn = _connect()
    try:
        return conn.execute(
            "SELECT id, timestamp_utc, username, action, outcome, target, details "
            "FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()


def _normalize_username(username):
    """The name as it is counted and logged: stripped, at most MAX_USERNAME_LENGTH characters."""
    return str(username or "").strip()[:MAX_USERNAME_LENGTH]


def _count_recent_failures(username, now=None):
    """Failed logins for this (normalized) username within the lockout window.
    'locked' rows do not count. Raises on database errors (the caller fails closed)."""
    cutoff = _resolve_now(now) - timedelta(minutes=LOCKOUT_WINDOW_MINUTES)
    conn = _connect()
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM audit_log "
            "WHERE username = ? AND action = 'login' AND outcome = 'failure' "
            "AND timestamp_utc >= ?",
            (_normalize_username(username), _timestamp(cutoff)),
        ).fetchone()[0]
    finally:
        conn.close()


def _is_locked(username, now=None):
    return _count_recent_failures(username, now) >= MAX_FAILED_LOGINS


# No lock around "count, check, log": Gradio 6.33 calls a plain (non-async) auth function
# directly inside its async /login handler (gradio/routes.py, login()), so logins run one
# after another on the event loop. Revisit this if Gradio or the auth function changes.
def audited_login(username, password, now=None):
    """Login check for demo.launch(auth=...). Logs success, failure or locked; never the password.
    A username with MAX_FAILED_LOGINS failures in the last LOCKOUT_WINDOW_MINUTES is locked:
    the password is not checked at all. If the lockout check fails, the login is refused."""
    now = _resolve_now(now)
    # Gradio puts the typed name into the session token, so the password is checked for the
    # full name. The cut name is only for counting and logging; checking it instead would let
    # "<50-char user>X" log in as that user while the session carries a different name.
    full_name = str(username or "").strip()
    name = _normalize_username(full_name)
    try:
        locked = _is_locked(name, now)
    except Exception as error:
        print(f"WARNING: login lockout check failed, login refused: {error}", file=sys.stderr)
        return False
    if locked:
        log_event(name, "login", "locked", now=now)
        return False
    ok = auth.verify_login(full_name, password, db_path=auth.USERS_DB_PATH)
    log_event(name, "login", "success" if ok else "failure", now=now)
    return ok
