"""Audit log of logins and damage report actions, in a separate SQLite file.
Append-only: this module only inserts and reads rows."""
import sqlite3
import sys
from datetime import datetime, timezone

import auth

AUDIT_DB_PATH = "audit.db"  # read at call time, so tests can point it elsewhere
MAX_USERNAME_LENGTH = 50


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


def log_event(username, action, outcome, target=None, details=None):
    """Insert one audit row. Never raises: on failure it prints a warning instead."""
    try:
        conn = _connect()
        try:
            with conn:
                conn.execute(
                    "INSERT INTO audit_log (timestamp_utc, username, action, outcome, target, details) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (datetime.now(timezone.utc).isoformat(timespec="seconds"),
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


def audited_login(username, password):
    """Login check for demo.launch(auth=...). Logs success or failure, never the password."""
    ok = auth.verify_login(username, password, db_path=auth.USERS_DB_PATH)
    log_event(username, "login", "success" if ok else "failure")
    return ok
