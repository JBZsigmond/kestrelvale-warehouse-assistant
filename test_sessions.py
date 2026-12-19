"""Tests for sessions.py (in-memory login sessions and their timeouts). No API quota, no files."""
from datetime import datetime, timedelta, timezone

import config
import sessions
from sessions import Expired

T0 = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
MIN = timedelta(minutes=1)
SEC = timedelta(seconds=1)


def keep_active(token, until, step=4 * MIN):
    """User actions every `step` from T0 up to and including `until`; each must find the session."""
    moment = T0
    while moment <= until:
        assert sessions.check_session(token, now=moment, touch=True) == ("boss", []), moment
        moment += step
    if moment - step != until:
        assert sessions.check_session(token, now=until, touch=True) == ("boss", []), until


saved_settings = (config.IDLE_TIMEOUT_MINUTES, config.ABSOLUTE_TIMEOUT_HOURS)
config.IDLE_TIMEOUT_MINUTES, config.ABSOLUTE_TIMEOUT_HOURS = 5, 12  # this test's own values
sessions._sessions.clear()
try:
    # --- create and look up ---
    token = sessions.create_session("boss", now=T0)
    assert isinstance(token, str) and len(token) >= 40
    assert sessions.check_session(token, now=T0) == ("boss", [])
    record = sessions._sessions[token]
    assert record["created_at"] == T0 and record["last_activity"] == T0
    print("test create and look up a session OK")

    # --- only touch=True marks the session as active, created_at stays ---
    assert sessions.check_session(token, now=T0 + 3 * MIN) == ("boss", [])
    assert record["last_activity"] == T0
    assert sessions.check_session(token, now=T0 + 4 * MIN, touch=True) == ("boss", [])
    assert record["created_at"] == T0 and record["last_activity"] == T0 + 4 * MIN
    print("test a check-only lookup does not update last_activity, touch does OK")
    sessions._sessions.clear()

    # --- default time is the current UTC time ---
    token_now = sessions.create_session("boss")
    created = sessions._sessions[token_now]["created_at"]
    assert created.tzinfo is not None and created.utcoffset() == timedelta(0)
    assert abs(datetime.now(timezone.utc) - created) < timedelta(minutes=1)
    assert sessions.check_session(token_now) == ("boss", [])
    assert sessions.end_session(token_now) == ("boss", [])
    print("test default time is UTC now OK")

    # --- unknown, empty or wrong-type tokens ---
    for bad in (None, "", "no-such-token", 123, b"bytes"):
        assert sessions.check_session(bad, now=T0) == (None, []), bad
        assert sessions.check_session(bad, now=T0, touch=True) == (None, []), bad
        assert sessions.end_session(bad, now=T0) == (None, []), bad
    print("test unknown or empty token gives (None, []) OK")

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
    assert sessions.end_session(first, now=T0) == ("boss", [])
    assert sessions.check_session(first, now=T0) == (None, [])
    assert sessions.check_session(second, now=T0) == ("boss", [])
    print("test two sessions of one user are independent OK")

    # --- after end_session the token is invalid, a second end gives None ---
    assert sessions.end_session(second, now=T0) == ("boss", [])
    assert sessions.check_session(second, now=T0) == (None, [])
    assert sessions.end_session(second, now=T0) == (None, [])
    assert sessions._sessions == {}
    print("test ended session token is invalid OK")

    # --- idle limit: exactly 5:00 is still valid, 5:01 has expired ---
    token = sessions.create_session("boss", now=T0)
    assert sessions.check_session(token, now=T0 + 5 * MIN) == ("boss", [])
    assert sessions.check_session(token, now=T0 + 5 * MIN + SEC) == (None, [Expired("boss", "idle", T0 + 5 * MIN)])
    assert sessions._sessions == {}
    print("test idle limit: 5:00 valid, 5:00 + 1 s expired (idle, at 5:00) OK")

    # --- absolute limit: activity does not extend it; 12:00:00 valid, + 1 s expired ---
    token = sessions.create_session("boss", now=T0)
    keep_active(token, T0 + timedelta(hours=12))
    assert sessions.check_session(token, now=T0 + timedelta(hours=12) + SEC, touch=True) == (
        None, [Expired("boss", "absolute", T0 + timedelta(hours=12))])
    assert sessions._sessions == {}
    print("test absolute limit: activity every 4 min, 12:00:00 valid, + 1 s expired (absolute) OK")

    # --- an expired session cannot be revived and is returned only once ---
    token = sessions.create_session("boss", now=T0)
    expired_once = sessions.check_session(token, now=T0 + 6 * MIN, touch=True)
    assert expired_once == (None, [Expired("boss", "idle", T0 + 5 * MIN)])
    assert sessions.check_session(token, now=T0 + 6 * MIN, touch=True) == (None, [])
    assert sessions.check_session(token, now=T0 + 7 * MIN) == (None, [])
    assert token not in sessions._sessions
    print("test expired session cannot be revived, returned exactly once OK")

    # --- the reason is the limit passed first; a tie is "absolute" ---
    twelve = T0 + timedelta(hours=12)
    for last_action, reason, expired_at in (
            (twelve - 10 * MIN, "idle", twelve - 5 * MIN),   # idle at 11:55, before 12:00
            (twelve - 2 * MIN, "absolute", twelve),         # idle would be 12:03, after 12:00
            (twelve - 5 * MIN, "absolute", twelve)):        # idle at 12:00 = absolute: a tie
        token = sessions.create_session("boss", now=T0)
        keep_active(token, last_action)
        result = sessions.check_session(token, now=twelve + 10 * MIN)
        assert result == (None, [Expired("boss", reason, expired_at)]), (last_action, result)
    print("test the limit passed first gives the reason and time; tie -> absolute OK")

    # --- a lookup of another token (or of none) expires abandoned sessions ---
    abandoned = sessions.create_session("left", now=T0)
    active = sessions.create_session("boss", now=T0 + 4 * MIN)
    assert sessions.check_session(active, now=T0 + 6 * MIN, touch=True) == (
        "boss", [Expired("left", "idle", T0 + 5 * MIN)])
    assert abandoned not in sessions._sessions and active in sessions._sessions
    other = sessions.create_session("other", now=T0 + 6 * MIN)
    assert sessions.check_session(None, now=T0 + 20 * MIN) == (
        None, [Expired("boss", "idle", T0 + 11 * MIN), Expired("other", "idle", T0 + 11 * MIN)])
    assert other not in sessions._sessions and sessions._sessions == {}
    print("test abandoned sessions expire on any lookup, each returned once OK")

    # --- end_session on an expired session: no username, only the expiry ---
    token = sessions.create_session("boss", now=T0)
    assert sessions.end_session(token, now=T0 + 6 * MIN) == (None, [Expired("boss", "idle", T0 + 5 * MIN)])
    assert sessions.end_session(token, now=T0 + 6 * MIN) == (None, [])
    print("test end_session of an expired session gives no username, only the expiry OK")

    # --- the limits are read at call time ---
    config.IDLE_TIMEOUT_MINUTES = 1
    token = sessions.create_session("boss", now=T0)
    assert sessions.check_session(token, now=T0 + MIN) == ("boss", [])
    assert sessions.check_session(token, now=T0 + MIN + SEC) == (None, [Expired("boss", "idle", T0 + MIN)])
    print("test IDLE_TIMEOUT_MINUTES = 1 is used at once (read at call time) OK")
finally:
    config.IDLE_TIMEOUT_MINUTES, config.ABSOLUTE_TIMEOUT_HOURS = saved_settings
    sessions._sessions.clear()

assert config.validate() == []
print("All session tests passed.")
