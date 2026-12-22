import contextlib
import inspect
import io
import os
import re
import shutil
import sqlite3
import tempfile

import audit
import auth
import damage
import db
import fixtures
from fixtures import file_hash
from permissions import guarded_approve, guarded_delete

TEST_PASSWORD = "test-only-pw-1"  # test value, not a real password
REAL_DB = "kestrelvale_warehouse.db"

real_db_before = file_hash(REAL_DB)
temp_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
original_users_path = auth.USERS_DB_PATH
audit.AUDIT_DB_PATH = os.path.join(temp_dir, "audit.db")
auth.USERS_DB_PATH = os.path.join(temp_dir, "users.db")
original_db_path, fixture_dir = fixtures.setup_test_db()
temp_db = db.DB_PATH  # the temporary fixture database


def latest():
    return audit.list_events(limit=1)[0]


try:
    # --- log_event / list_events ---
    audit.log_event("tester", "test_action", "success", target="T-1", details="hello")
    event_id, timestamp, username, action, outcome, target, details = latest()
    assert (username, action, outcome, target, details) == (
        "tester", "test_action", "success", "T-1", "hello")
    assert timestamp.endswith("+00:00")
    print("test log_event and list_events (UTC) OK")

    # --- report_created: logged once, not for a duplicate or a failed validation ---
    damage.pending_reports.clear()
    tool = damage.make_damage_tool("sam")
    count_before = len(audit.list_events(limit=1000))
    tool("KV-A-0001", "A-1-1", 2, "wet packaging")
    tool("KV-A-0001", "A-1-1", 2, "wet packaging")
    tool("KV-A-0001", "X-9-9", 2, "wet packaging")
    events = audit.list_events(limit=1000)
    assert len(events) == count_before + 1
    _, _, username, action, outcome, target, details = events[0]
    assert (username, action, outcome, target) == ("sam", "report_created", "success", "KV-A-0001")
    assert "location=A-1-1" in details and "cases=2" in details and "reporter=sam" in details
    print("test report_created logged once OK")

    # --- approve: denied (staff), then success (another supervisor) ---
    pending_before = list(damage.pending_reports)
    message = guarded_approve("sam", "staff")
    assert "supervisor" in message
    assert damage.pending_reports == pending_before
    _, _, username, action, outcome, target, details = latest()
    assert (username, action, outcome, target) == ("sam", "approve", "denied", "KV-A-0001")
    assert "reporter=sam" in details and "cases=2" in details and message in details
    print("test denied approve logged, report unchanged OK")

    message = guarded_approve("lead", "supervisor")
    assert message == "Damage entry saved."
    assert damage.pending_reports == []
    _, _, username, action, outcome, target, details = latest()
    assert (username, action, outcome, target) == ("lead", "approve", "success", "KV-A-0001")
    assert "reporter=sam" in details
    print("test allowed approve logged OK")

    guarded_approve("lead", "supervisor")
    assert latest()[3:5] == ("approve", "no_op")
    print("test approve on empty queue logged as no_op OK")

    # --- delete: denied, then success ---
    conn = sqlite3.connect(temp_db)
    saved_id = conn.execute("SELECT MAX(damage_id) FROM damage_log").fetchone()[0]
    conn.close()
    message = guarded_delete("sam", "staff", saved_id, True)
    assert "supervisor" in message
    assert latest()[2:6] == ("sam", "delete", "denied", str(saved_id))
    message = guarded_delete("lead", "supervisor", float(saved_id), True)
    assert message == f"Entry {saved_id} deleted."
    assert latest()[2:6] == ("lead", "delete", "success", str(saved_id))
    guarded_delete("lead", "supervisor", saved_id, True)
    assert latest()[3:6] == ("delete", "no_op", str(saved_id))
    print("test delete denied/success/no_op logged OK")

    # --- login wrapper ---
    auth.create_user("boss", TEST_PASSWORD, "supervisor", db_path=auth.USERS_DB_PATH)
    assert audit.audited_login("boss", TEST_PASSWORD) is True
    assert latest()[2:5] == ("boss", "login", "success")
    assert audit.audited_login("boss", "wrong-test-pw") is False
    assert latest()[2:5] == ("boss", "login", "failure")
    assert audit.audited_login("nobody", TEST_PASSWORD) is False
    assert latest()[2:5] == ("nobody", "login", "failure")
    for row in audit.list_events(limit=1000):
        for value in row:
            assert TEST_PASSWORD not in str(value) and "wrong-test-pw" not in str(value)
    print("test login success/failure logged, no password stored OK")

    long_name = "x" * 80
    assert audit.audited_login(long_name, TEST_PASSWORD) is False
    assert latest()[2] == "x" * 50
    print("test long username cut to 50 characters OK")

    # --- check_login: "success", "failure", "locked" ---
    assert audit.check_login("boss", TEST_PASSWORD) == "success"
    assert latest()[2:5] == ("boss", "login", "success")
    assert audit.check_login("boss", "wrong-test-pw") == "failure"
    assert audit.check_login("nobody", TEST_PASSWORD) == "failure"
    auth.create_user("lockme", TEST_PASSWORD, "staff", db_path=auth.USERS_DB_PATH)
    for _ in range(audit.config.MAX_FAILED_LOGINS):
        assert audit.check_login("lockme", "wrong-test-pw") == "failure"
    assert audit.check_login("lockme", TEST_PASSWORD) == "locked"
    assert latest()[2:5] == ("lockme", "login", "locked")
    print("test check_login returns success/failure/locked OK")

    # --- damaged key in the stored hash: "failure" and exactly one failure row, no exception ---
    auth.create_user("damaged", TEST_PASSWORD, "staff", db_path=auth.USERS_DB_PATH)
    assert audit.check_login("damaged", TEST_PASSWORD) == "success"
    conn = sqlite3.connect(auth.USERS_DB_PATH)
    try:
        with conn:
            stored_hash = conn.execute(
                "SELECT password_hash FROM users WHERE username = ?", ("damaged",)).fetchone()[0]
            start, key_hex = stored_hash.rsplit("$", 1)
            conn.execute("UPDATE users SET password_hash = ? WHERE username = ?",
                         (start + "$zz" + key_hex[2:], "damaged"))
    finally:
        conn.close()
    count_before = len(audit.list_events(limit=1000))
    assert audit.check_login("damaged", TEST_PASSWORD) == "failure"
    assert len(audit.list_events(limit=1000)) == count_before + 1
    assert latest()[2:5] == ("damaged", "login", "failure")
    print("test damaged stored hash logged as one failure OK")

    good_audit_path = audit.AUDIT_DB_PATH
    audit.AUDIT_DB_PATH = os.path.join(temp_dir, "no_such_folder", "audit.db")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        result = audit.check_login("boss", TEST_PASSWORD)
    audit.AUDIT_DB_PATH = good_audit_path
    assert result == "failure"
    assert "login lockout check failed" in stderr.getvalue()
    print("test check_login gives failure when the lockout check fails OK")

    # --- a broken audit log does not stop the action ---
    good_audit_path = audit.AUDIT_DB_PATH
    audit.AUDIT_DB_PATH = os.path.join(temp_dir, "no_such_folder", "audit.db")
    damage.create_damage_report("KV-A-0002", "A-2-1", 1, "torn wrap", "sam")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        message = guarded_approve("lead", "supervisor")
    audit.AUDIT_DB_PATH = good_audit_path
    assert message == "Damage entry saved."
    assert damage.pending_reports == []
    assert "WARNING: audit log failed" in stderr.getvalue()
    print("test failing audit log does not stop the action OK")

    # --- append-only module ---
    source = inspect.getsource(audit)
    assert not re.search(r"\bUPDATE\b|\bDELETE\b", source)
    public = sorted(name for name, obj in vars(audit).items()
                    if inspect.isfunction(obj) and obj.__module__ == "audit"
                    and not name.startswith("_"))
    assert public == ["audited_login", "check_login", "list_events", "log_event"]
    print("test audit module has no UPDATE/DELETE OK")
finally:
    audit.AUDIT_DB_PATH = original_audit_path
    auth.USERS_DB_PATH = original_users_path
    fixtures.cleanup_test_db(original_db_path, fixture_dir)
    damage.pending_reports.clear()
    shutil.rmtree(temp_dir, ignore_errors=True)

assert file_hash(REAL_DB) == real_db_before
print("test real database unchanged OK")
