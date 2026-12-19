import contextlib
import io
import os
import shutil
import tempfile
import threading
from datetime import datetime, timedelta, timezone

import audit
import auth
import config

GOOD_PW = "test-only-pw-1"    # test values, not real passwords
BAD_PW = "wrong-test-pw"
T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def at(seconds):
    return T0 + timedelta(seconds=seconds)


def login(username, password, seconds):
    return audit.audited_login(username, password, now=at(seconds))


def last_row():
    return audit.list_events(limit=1)[0]


def fail_times(username, times, start):
    for i in range(times):
        assert login(username, BAD_PW, start + i) is False


temp_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
original_users_path = auth.USERS_DB_PATH
audit.AUDIT_DB_PATH = os.path.join(temp_dir, "audit.db")
auth.USERS_DB_PATH = os.path.join(temp_dir, "users.db")
try:
    auth.create_user("boss", GOOD_PW, "supervisor", db_path=auth.USERS_DB_PATH)
    auth.create_user("other", GOOD_PW, "staff", db_path=auth.USERS_DB_PATH)

    # --- 4 failures: still allowed; 5 failures: locked, even with the right password ---
    fail_times("boss", 4, start=0)
    assert login("boss", GOOD_PW, 10) is True
    assert last_row()[2:5] == ("boss", "login", "success")
    print("test 4 failures still allow login OK")

    fail_times("boss", 1, start=11)
    assert audit._count_recent_failures("boss", now=at(12)) == 5
    assert login("boss", GOOD_PW, 12) is False
    assert last_row()[2:5] == ("boss", "login", "locked")
    print("test 5 failures lock the name, right password refused OK")

    # --- locked rows do not count ---
    for i in range(3):
        assert login("boss", GOOD_PW, 20 + i) is False
        assert last_row()[4] == "locked"
    assert audit._count_recent_failures("boss", now=at(30)) == 5
    print("test locked rows do not increase the counter OK")

    # --- another name is not affected ---
    fail_times("other", 5, start=40)
    assert login("other", GOOD_PW, 50) is False
    assert last_row()[2:5] == ("other", "login", "locked")
    assert audit._count_recent_failures("boss", now=at(50)) == 5
    print("test other name has its own counter OK")

    # --- after the window, login works again ---
    # boss failures were at 0, 1, 2, 3 and 11 s. At exactly 0 s + window the oldest one still
    # counts (5 failures, locked); one second later it drops out (4 failures, allowed).
    window = config.LOCKOUT_WINDOW_MINUTES * 60
    assert login("boss", GOOD_PW, window) is False
    assert last_row()[4] == "locked"
    assert login("boss", GOOD_PW, window + 1) is True
    assert last_row()[2:5] == ("boss", "login", "success")
    print("test login works again after the lockout window OK")

    # --- unknown names count and lock the same way ---
    fail_times("ghost", 5, start=100)
    assert login("ghost", GOOD_PW, 110) is False
    assert last_row()[2:5] == ("ghost", "login", "locked")
    print("test unknown name locked after 5 tries OK")

    # --- names are normalized: stripped and cut to 50 characters ---
    start = 2 * window
    fail_times(" other ", 2, start=start)
    fail_times("other", 3, start=start + 2)
    assert audit._count_recent_failures("other", now=at(start + 5)) == 5
    assert audit._count_recent_failures("  other  ", now=at(start + 5)) == 5
    assert login(" other ", GOOD_PW, start + 6) is False
    assert last_row()[2:5] == ("other", "login", "locked")
    print("test name with spaces counted and logged as stripped OK")

    long_name = "L" * 60
    fail_times(long_name, 5, start=start + 10)
    assert last_row()[2] == "L" * 50
    assert audit._count_recent_failures("L" * 50, now=at(start + 15)) == 5
    assert audit._count_recent_failures("L" * 55, now=at(start + 15)) == 5
    assert login(long_name, GOOD_PW, start + 16) is False
    assert last_row()[2:5] == ("L" * 50, "login", "locked")
    print("test 60-character name counted and logged as 50 characters OK")

    # --- the password is checked for the full name, not the cut one ---
    start = 4 * window
    user_50 = "M" * 50
    auth.create_user(user_50, GOOD_PW, "staff", db_path=auth.USERS_DB_PATH)
    assert login(user_50 + "X", GOOD_PW, start) is False
    assert last_row()[2:5] == (user_50, "login", "failure")
    assert login(user_50, GOOD_PW, start + 1) is True
    assert last_row()[2:5] == (user_50, "login", "success")
    print("test longer name cannot log in as the 50-character user OK")

    # --- no password in any row ---
    for row in audit.list_events(limit=10000):
        for value in row:
            assert GOOD_PW not in str(value) and BAD_PW not in str(value)
    print("test no password in the audit log OK")

    # --- audit.db cannot be read: fail closed ---
    good_audit_path = audit.AUDIT_DB_PATH
    audit.AUDIT_DB_PATH = os.path.join(temp_dir, "no_such_folder", "audit.db")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        result = audit.audited_login("boss", GOOD_PW)
    audit.AUDIT_DB_PATH = good_audit_path
    assert result is False
    assert "login lockout check failed" in stderr.getvalue()
    print("test unreadable audit.db refuses login OK")
finally:
    audit.AUDIT_DB_PATH = original_audit_path
    auth.USERS_DB_PATH = original_users_path
    shutil.rmtree(temp_dir, ignore_errors=True)

# --- parallel wrong passwords cannot pass the limit (audit._login_lock) ---
# Without the lock every thread would count 0 failures before any of them logs one,
# so all 20 would get "failure" and none "locked".
THREADS = 20
temp_dir = tempfile.mkdtemp()
audit.AUDIT_DB_PATH = os.path.join(temp_dir, "audit.db")
auth.USERS_DB_PATH = os.path.join(temp_dir, "users.db")
try:
    auth.create_user("racer", GOOD_PW, "staff", db_path=auth.USERS_DB_PATH)
    assert THREADS > config.MAX_FAILED_LOGINS
    start = threading.Barrier(THREADS)
    results = []
    results_lock = threading.Lock()

    def try_wrong_password():
        start.wait()  # all threads call check_login at the same moment
        result = audit.check_login("racer", BAD_PW, now=T0)
        with results_lock:
            results.append(result)

    threads = [threading.Thread(target=try_wrong_password) for _ in range(THREADS)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    assert not any(thread.is_alive() for thread in threads)

    expected_failures = config.MAX_FAILED_LOGINS
    expected_locked = THREADS - expected_failures
    assert len(results) == THREADS
    assert results.count("failure") == expected_failures, results
    assert results.count("locked") == expected_locked, results
    outcomes = [row[4] for row in audit.list_events(limit=1000)
                if row[2] == "racer" and row[3] == "login"]
    assert len(outcomes) == THREADS
    assert outcomes.count("failure") == expected_failures, outcomes
    assert outcomes.count("locked") == expected_locked, outcomes
    print(f"test {THREADS} parallel wrong passwords: {expected_failures} failure, "
          f"{expected_locked} locked (lock works) OK")
finally:
    audit.AUDIT_DB_PATH = original_audit_path
    auth.USERS_DB_PATH = original_users_path
    shutil.rmtree(temp_dir, ignore_errors=True)
