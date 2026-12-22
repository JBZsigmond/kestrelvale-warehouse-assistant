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
from permissions import guarded_approve, guarded_delete, guarded_reject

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


def add_entry(reason):
    """Save one damage entry in the fixture database and return its ID."""
    db.insert_damage("2026-01-01 00:00:00", "KV-A-0001", "A-1-1", 1, reason, "sam")
    return db.list_damage(1)[0][0]


def delete_with_broken_read(username, role, damage_id):
    """guarded_delete while db.get_damage fails. Returns (message, error); one of them is None."""
    def broken_read(_):
        raise sqlite3.OperationalError("test read error")

    original_get_damage = db.get_damage
    db.get_damage = broken_read
    try:
        return guarded_delete(username, role, damage_id, True), None
    except sqlite3.OperationalError as error:
        return None, error
    finally:
        db.get_damage = original_get_damage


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
    assert details == f"reporter=sam; sku=KV-A-0001; cases=2; {message}"
    print("test denied approve logged, report unchanged OK")

    message = guarded_approve("lead", "supervisor")
    assert message == "Damage entry saved."
    assert damage.pending_reports == []
    _, _, username, action, outcome, target, details = latest()
    assert (username, action, outcome, target) == ("lead", "approve", "success", "KV-A-0001")
    assert details == f"reporter=sam; sku=KV-A-0001; cases=2; {message}"
    print("test allowed approve logged OK")

    guarded_approve("lead", "supervisor")
    assert latest()[3:5] == ("approve", "no_op")
    print("test approve on empty queue logged as no_op OK")

    # --- reject: only a successful one logs the whole report ---
    tool("KV-A-0001", "A-1-1", 2, "wet packaging")
    pending_before = list(damage.pending_reports)
    message = guarded_reject("sam", "staff")
    assert latest()[2:7] == (
        "sam", "reject", "denied", "KV-A-0001",
        "reporter=sam; sku=KV-A-0001; cases=2; "
        "Only a supervisor can reject reports. Nothing was changed.")
    assert damage.pending_reports == pending_before
    print("test denied reject logs as before OK")

    message = guarded_reject("lead", "supervisor")
    assert message == "Damage report rejected, nothing was written."
    assert latest()[2:7] == (
        "lead", "reject", "success", "KV-A-0001",
        "sku=KV-A-0001; location=A-1-1; cases=2; reporter=sam; "
        f"reason='wet packaging'; {message}")
    assert damage.pending_reports == []
    print("test successful reject logs the whole report OK")

    reason = "wet; cases=99\nsecond line"
    tool("KV-A-0001", "A-1-1", 2, reason)
    guarded_reject("lead", "supervisor")
    details = latest()[6]
    assert f"reason={reason!r}" in details and "\n" not in details
    print("test rejected free text reason logged with repr OK")

    guarded_reject("lead", "supervisor")
    assert latest()[2:7] == ("lead", "reject", "no_op", None, "No pending reports.")
    print("test reject on empty queue logs only the message OK")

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

    # --- delete: the details show what was deleted, only when something was deleted ---
    entry_id = add_entry("temp test row")
    message, error = delete_with_broken_read("sam", "staff", entry_id)
    assert error is None  # denied before anything is read
    assert "supervisor" in message
    assert latest()[2:7] == ("sam", "delete", "denied", str(entry_id), message)
    print("test denied delete reads nothing and logs only the message OK")

    message = guarded_delete("lead", "supervisor", entry_id, False)
    assert message == "Tick the confirmation box first. Nothing was deleted."
    assert latest()[2:7] == ("lead", "delete", "no_op", str(entry_id), message)
    assert db.get_damage(entry_id) is not None
    print("test unconfirmed delete logs only the message OK")

    count_before = len(audit.list_events(limit=1000))
    message, error = delete_with_broken_read("lead", "supervisor", entry_id)
    assert isinstance(error, sqlite3.OperationalError)
    assert db.get_damage(entry_id) is not None
    assert len(audit.list_events(limit=1000)) == count_before
    print("test failing read stops the delete OK")

    message = guarded_delete("lead", "supervisor", float(entry_id), True)
    assert message == f"Entry {entry_id} deleted."
    assert latest()[2:7] == (
        "lead", "delete", "success", str(entry_id),
        "logged_at=2026-01-01 00:00:00; sku=KV-A-0001; location=A-1-1; cases=1; "
        f"reporter=sam; reason='temp test row'; Entry {entry_id} deleted.")
    print("test successful delete logs the whole entry OK")

    message = guarded_delete("lead", "supervisor", entry_id, True)
    assert message == f"No entry with ID {entry_id}. Nothing was deleted."
    assert latest()[2:7] == ("lead", "delete", "no_op", str(entry_id), message)
    message = guarded_delete("lead", "supervisor", None, True)
    assert message == "Enter an ID."
    assert latest()[2:7] == ("lead", "delete", "no_op", None, message)
    print("test delete of a missing entry or without an ID logs only the message OK")

    reason = "wet; cases=99\nsecond line"
    guarded_delete("lead", "supervisor", add_entry(reason), True)
    details = latest()[6]
    assert f"reason={reason!r}" in details and "\n" not in details
    print("test free text reason logged with repr OK")

    entry_id = add_entry("temp test row")
    good_audit_path = audit.AUDIT_DB_PATH
    audit.AUDIT_DB_PATH = os.path.join(temp_dir, "no_such_folder", "audit.db")
    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        message = guarded_delete("lead", "supervisor", entry_id, True)
    audit.AUDIT_DB_PATH = good_audit_path
    assert message == f"Entry {entry_id} deleted."
    assert db.get_damage(entry_id) is None
    assert "WARNING: audit log failed" in stderr.getvalue()
    print("test failing audit log does not stop the delete OK")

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
