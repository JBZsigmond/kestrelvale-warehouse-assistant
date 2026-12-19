"""Tests for sessions.py (in-memory login sessions). No API quota, no files."""
from datetime import datetime, timedelta, timezone

import sessions

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)

sessions._sessions.clear()
try:
    # --- create and look up ---
    token = sessions.create_session("boss", now=T0)
    assert isinstance(token, str) and len(token) >= 40
    assert sessions.get_username(token, now=T0) == "boss"
    record = sessions._sessions[token]
    assert record["created_at"] == T0 and record["last_activity"] == T0
    print("test create and look up a session OK")

    # --- a lookup marks the session as active, created_at stays ---
    later = T0 + timedelta(minutes=5)
    assert sessions.get_username(token, now=later) == "boss"
    assert record["created_at"] == T0 and record["last_activity"] == later
    print("test lookup updates last_activity only OK")

    # --- default time is the current UTC time ---
    token_now = sessions.create_session("boss")
    created = sessions._sessions[token_now]["created_at"]
    assert created.tzinfo is not None and created.utcoffset() == timedelta(0)
    assert abs(datetime.now(timezone.utc) - created) < timedelta(minutes=1)
    sessions.end_session(token_now)
    print("test default time is UTC now OK")

    # --- unknown, empty or wrong-type tokens ---
    for bad in (None, "", "no-such-token", 123, b"bytes"):
        assert sessions.get_username(bad) is None, bad
        assert sessions.end_session(bad) is None, bad
    print("test unknown or empty token gives None OK")

    # --- empty username is refused ---
    for bad_name in ("", "   ", None):
        try:
            sessions.create_session(bad_name)
        except ValueError:
            pass
        else:
            raise AssertionError(f"create_session({bad_name!r}) did not raise")
    print("test empty username refused OK")

    # --- two sessions with the same name are independent ---
    first = sessions.create_session("boss", now=T0)
    second = sessions.create_session("boss", now=T0)
    assert first != second
    assert sessions.end_session(first) == "boss"
    assert sessions.get_username(first) is None
    assert sessions.get_username(second) == "boss"
    print("test two sessions of one user are independent OK")

    # --- after end_session the token is invalid, a second end gives None ---
    assert sessions.end_session(second) == "boss"
    assert sessions.get_username(second) is None
    assert sessions.end_session(second) is None
    assert sessions.end_session(token) == "boss"
    assert sessions._sessions == {}
    print("test ended session token is invalid OK")
finally:
    sessions._sessions.clear()
