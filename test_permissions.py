import os
import shutil
import sqlite3
import tempfile
import threading

import audit
import config
import damage
import db
import fixtures
import permissions
from auth import create_user, get_role
from fixtures import file_hash

REAL_DB = "kestrelvale_warehouse.db"

real_db_before = file_hash(REAL_DB)
original_block_own = config.BLOCK_OWN_REPORT_ACTIONS

# Keep audit rows out of the repo folder
audit_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
audit.AUDIT_DB_PATH = os.path.join(audit_dir, "audit.db")
original_db_path, fixture_dir = fixtures.setup_test_db()
temp_db = db.DB_PATH  # the temporary fixture database
from permissions import check_permission, guarded_approve, guarded_reject, guarded_delete
from permissions import guarded_withdraw


def queue_three(reporters=("anna", "sam", "anna")):
    """A fresh queue of three different reports; returns their IDs."""
    damage.pending_reports.clear()
    return [damage.create_damage_report("KV-A-0001", "A-1-1", cases, "wet", reporter)["report_id"]
            for cases, reporter in enumerate(reporters, start=1)]


def queue_copy():
    return [dict(report) for report in damage.pending_reports]


def last_audit_row():
    """(username, action, outcome, target, details) of the newest audit row."""
    return audit.list_events(1)[0][2:]


def add_entry(reporter):
    """Save one damage entry in the fixture database and return its ID."""
    db.insert_damage("2026-01-01 00:00:00", "KV-A-0001", "A-1-1", 1, "temp test row", reporter)
    return db.list_damage(1)[0][0]


def row_snapshot(path, damage_id):
    conn = sqlite3.connect(path)
    try:
        row = conn.execute("SELECT * FROM damage_log WHERE damage_id = ?", (damage_id,)).fetchone()
        count = conn.execute("SELECT COUNT(*) FROM damage_log").fetchone()[0]
        return row, count
    finally:
        conn.close()


try:
    # The tests set the switch themselves, whatever config.py says; finally restores it.
    config.BLOCK_OWN_REPORT_ACTIONS = True

    # --- check_permission: every branch ---
    for action in ("approve", "reject", "delete"):
        allowed, message = check_permission(action, "staff", "sam", "other")
        assert allowed is False and "supervisor" in message
    print("test staff denied for approve/reject/delete OK")

    assert check_permission("approve", "supervisor", "boss", "sam") == (True, "Allowed.")
    print("test supervisor approves someone else's report OK")

    allowed, message = check_permission("approve", "supervisor", "boss", "boss")
    assert allowed is False and "own report" in message
    print("test supervisor cannot approve own report OK")

    assert check_permission("reject", "supervisor", "boss", "boss")[0] is True
    assert check_permission("delete", "supervisor", "boss", None)[0] is True
    print("test supervisor rejects own report, deletes without a reporter OK")

    # --- BLOCK_OWN_REPORT_ACTIONS: approve and delete, own and another user's ---
    refusals = {"approve": "You cannot approve your own report. Nothing was changed.",
                "delete": "You cannot delete your own report. Nothing was deleted."}
    for block in (True, False):
        config.BLOCK_OWN_REPORT_ACTIONS = block
        for action in ("approve", "delete"):
            for reporter in ("boss", "sam"):
                expected = ((False, refusals[action]) if block and reporter == "boss"
                            else (True, "Allowed."))
                got = check_permission(action, "supervisor", "boss", reporter)
                assert got == expected, (block, action, reporter, got)
    print("test own/other approve and delete follow the switch OK")

    config.BLOCK_OWN_REPORT_ACTIONS = False
    for action in ("approve", "reject", "delete"):
        for reporter in ("sam", "other"):
            allowed, message = check_permission(action, "staff", "sam", reporter)
            assert allowed is False and "supervisor" in message, (action, reporter)
    print("test staff stays denied with the switch off OK")
    config.BLOCK_OWN_REPORT_ACTIONS = True

    for role in ("admin", "Supervisor", "", None):
        for action in ("approve", "reject", "delete"):
            assert check_permission(action, role, "boss", "sam")[0] is False
    print("test unknown/None role denied OK")

    for action in ("update", "", None, "APPROVE"):
        allowed, message = check_permission(action, "supervisor", "boss", "sam")
        assert allowed is False and "Unknown action" in message
    print("test unknown action denied OK")

    for username in (None, ""):
        allowed, message = check_permission("approve", "supervisor", username, "sam")
        assert allowed is False and "not logged in" in message
    print("test missing username denied OK")

    # --- get_role ---
    temp_users = tempfile.mkdtemp()
    users_path = os.path.join(temp_users, "users.db")
    try:
        create_user("boss", "test-only-pw-1", "supervisor", db_path=users_path)
        assert get_role("boss", db_path=users_path) == "supervisor"
        assert get_role("nobody", db_path=users_path) is None
        assert get_role(None, db_path=users_path) is None
        assert get_role("", db_path=users_path) is None
        print("test get_role OK")
    finally:
        shutil.rmtree(temp_users, ignore_errors=True)

    # --- guarded actions on the temporary fixture database ---
    db.insert_damage("2026-01-01 00:00:00", "KV-A-0001", "A-1-1", 1, "temp test row", "sam")
    conn = sqlite3.connect(temp_db)
    temp_id = conn.execute("SELECT MAX(damage_id) FROM damage_log").fetchone()[0]
    conn.close()
    before = row_snapshot(temp_db, temp_id)
    assert before[0] is not None

    damage.pending_reports.clear()
    damage.create_damage_report("KV-A-0001", "A-1-1", 2, "wet packaging", "boss")
    pending_before = list(damage.pending_reports)

    message = guarded_delete("sam", "staff", temp_id, True)
    assert "supervisor" in message
    message = guarded_approve("sam", "staff")
    assert "supervisor" in message
    message = guarded_reject("sam", "staff")
    assert "supervisor" in message
    message = guarded_approve("boss", "supervisor")
    assert "own report" in message
    message = guarded_delete(None, None, temp_id, True)
    assert "not logged in" in message
    assert row_snapshot(temp_db, temp_id) == before
    assert damage.pending_reports == pending_before
    print("test denied actions leave database and pending list unchanged OK")

    message = guarded_approve("lead", "supervisor")
    assert message == "Damage entry saved."
    assert row_snapshot(temp_db, temp_id)[1] == before[1] + 1
    assert damage.pending_reports == []
    print("test supervisor approve saves OK")

    damage.create_damage_report("KV-A-0001", "A-1-1", 3, "torn wrap", "boss")
    message = guarded_reject("boss", "supervisor")
    assert "rejected" in message
    assert damage.pending_reports == []
    print("test supervisor rejects own report OK")

    message = guarded_delete("boss", "supervisor", temp_id, True)
    assert message == f"Entry {temp_id} deleted."
    assert row_snapshot(temp_db, temp_id)[0] is None
    print("test supervisor delete OK")

    # --- guarded approve/delete with the switch on and off ---
    for block in (True, False):
        config.BLOCK_OWN_REPORT_ACTIONS = block
        for reporter in ("boss", "sam"):
            refused = block and reporter == "boss"

            damage.pending_reports.clear()
            damage.create_damage_report("KV-A-0001", "A-1-1", 2, "wet", reporter)
            queued = queue_copy()
            saved = db.list_damage(100)
            message = guarded_approve("boss", "supervisor")
            if refused:
                assert message == "You cannot approve your own report. Nothing was changed."
                assert queue_copy() == queued and db.list_damage(100) == saved
                assert last_audit_row()[1:3] == ("approve", "denied")
            else:
                assert message == "Damage entry saved.", (block, reporter, message)
                assert queue_copy() == [] and len(db.list_damage(100)) == len(saved) + 1
                assert last_audit_row()[1:3] == ("approve", "success")

            entry_id = add_entry(reporter)
            entry_before = row_snapshot(temp_db, entry_id)
            message = guarded_delete("boss", "supervisor", entry_id, True)
            if refused:
                assert message == "You cannot delete your own report. Nothing was deleted.", message
                assert row_snapshot(temp_db, entry_id) == entry_before
                assert last_audit_row() == ("boss", "delete", "denied", str(entry_id), message)
            else:
                assert message == f"Entry {entry_id} deleted.", (block, reporter, message)
                assert db.get_damage(entry_id) is None
                assert last_audit_row()[1:3] == ("delete", "success")
    print("test guarded approve/delete follow the switch OK")

    config.BLOCK_OWN_REPORT_ACTIONS = True
    entry_id = add_entry("boss")
    message = guarded_delete("boss", "supervisor", entry_id, False)
    assert message == "You cannot delete your own report. Nothing was deleted.", message
    assert last_audit_row()[2] == "denied" and db.get_damage(entry_id) is not None
    print("test own delete is refused before the tick OK")

    for block in (True, False):
        config.BLOCK_OWN_REPORT_ACTIONS = block
        for damage_id, expected in ((999999, "No entry with ID 999999. Nothing was deleted."),
                                    (None, "Enter an ID.")):
            assert guarded_delete("boss", "supervisor", damage_id, True) == expected
            assert last_audit_row()[2] == "no_op"

        damage.pending_reports.clear()
        damage.create_damage_report("KV-A-0001", "A-1-1", 2, "wet", "boss")
        assert "rejected" in guarded_reject("boss", "supervisor")
        assert damage.pending_reports == [] and last_audit_row()[2] == "success"

        report = damage.create_damage_report("KV-A-0001", "A-1-1", 2, "wet", "boss")
        guarded_withdraw("boss", "supervisor", report["report_id"], True)
        assert damage.pending_reports == [] and last_audit_row()[2] == "success"
    print("test missing/empty ID, own reject and own withdraw in both states OK")

    config.BLOCK_OWN_REPORT_ACTIONS = False
    damage.pending_reports.clear()
    damage.create_damage_report("KV-A-0001", "A-1-1", 2, "wet", "sam")
    entry_id = add_entry("sam")
    queued = queue_copy()
    saved = db.list_damage(100)
    assert "supervisor" in guarded_approve("sam", "staff")
    assert "supervisor" in guarded_delete("sam", "staff", entry_id, True)
    assert queue_copy() == queued and db.list_damage(100) == saved
    print("test staff cannot approve or delete with the switch off OK")
    config.BLOCK_OWN_REPORT_ACTIONS = True

    # --- withdraw ---
    ids = queue_three()
    before = queue_copy()
    message = guarded_withdraw("sam", "staff", float(ids[1]), True)
    assert message == f"Report {ids[1]} withdrawn, nothing was written.", message
    assert queue_copy() == [before[0], before[2]], queue_copy()
    assert last_audit_row() == (
        "sam", "withdraw", "success", "KV-A-0001",
        f"report_id={ids[1]}; sku=KV-A-0001; location=A-1-1; cases=2; reporter=sam; "
        f"reason='wet'; {message}"), last_audit_row()
    print("test staff withdraws own report from the middle OK")

    ids = queue_three()
    before = queue_copy()
    message = guarded_withdraw("sam", "staff", ids[0], True)
    assert message == "You can only withdraw your own reports. Nothing was changed.", message
    assert queue_copy() == before
    assert last_audit_row() == ("sam", "withdraw", "denied", "KV-A-0001",
                                f"report_id={ids[0]}; {message}"), last_audit_row()
    assert guarded_withdraw("sam", "staff", ids[0], False) == message  # permission before the tick
    assert last_audit_row()[2] == "denied"
    print("test staff cannot withdraw another user's report OK")

    message = guarded_withdraw("boss", "supervisor", ids[2], True)
    assert message == f"Report {ids[2]} withdrawn, nothing was written.", message
    assert queue_copy() == before[:2]
    assert last_audit_row()[:3] == ("boss", "withdraw", "success")
    print("test supervisor withdraws another user's report OK")

    ids = queue_three()
    before = queue_copy()
    no_name = "You are not logged in. Nothing was changed."
    bad_role = "Your role cannot withdraw reports. Nothing was changed."
    for username, role, expected in ((None, None, no_name), ("", "supervisor", no_name),
                                     ("anna", None, bad_role), ("anna", "admin", bad_role),
                                     ("anna", "Staff", bad_role)):
        for report_id in (ids[0], None, 999999):
            assert guarded_withdraw(username, role, report_id, True) == expected
            assert last_audit_row()[2] == "denied"
        assert check_permission("withdraw", role, username, "anna") == (False, expected)
    assert queue_copy() == before
    assert check_permission("withdraw", "staff", "anna", "anna") == (True, "Allowed.")
    assert check_permission("withdraw", "staff", "anna", None)[0] is False
    print("test withdraw without name or known role denied OK")

    for role in ("staff", "supervisor"):
        assert guarded_withdraw("anna", role, None, True) == "Enter a report ID."
        assert last_audit_row() == ("anna", "withdraw", "no_op", None, "Enter a report ID.")
        for unknown in (999999, 0, -1):
            message = f"No pending report with ID {unknown}. Nothing was withdrawn."
            assert guarded_withdraw("anna", role, unknown, True) == message
            assert last_audit_row() == ("anna", "withdraw", "no_op", None,
                                        f"report_id={unknown}; {message}")
        message = guarded_withdraw("anna", role, ids[0], False)
        assert message == "Tick the confirmation box first. Nothing was withdrawn.", message
        assert last_audit_row()[2:4] == ("no_op", "KV-A-0001")
    assert queue_copy() == before
    print("test empty/unknown ID and missing tick change nothing OK")

    ids = queue_three()
    guarded_withdraw("sam", "staff", ids[1], True)
    again = damage.create_damage_report("KV-A-0001", "A-1-1", 2, "wet", "sam")
    waiting = [report["report_id"] for report in damage.pending_reports[:-1]]
    assert len(damage.pending_reports) == 3
    assert again["report_id"] not in [ids[1], *waiting], (again["report_id"], ids, waiting)
    print("test new report after a withdrawal gets a new ID OK")

    ids = queue_three()
    before = queue_copy()
    results = []
    thread = threading.Thread(
        target=lambda: results.append(guarded_withdraw("sam", "staff", ids[1], True)),
        daemon=True)
    with permissions._lock:
        thread.start()
        thread.join(timeout=0.5)
        assert thread.is_alive(), "guarded_withdraw did not wait for permissions._lock"
        assert queue_copy() == before and results == []
    thread.join(timeout=10)
    assert results == [f"Report {ids[1]} withdrawn, nothing was written."], results
    assert queue_copy() == [before[0], before[2]]
    print("test guarded_withdraw waits for permissions._lock OK")

    # The reporter must be read under the lock too: otherwise an approve could create the
    # entry between the read and the delete, and the own-entry check would be skipped.
    entry_id = add_entry("sam")
    reads, results = [], []
    original_get_damage = db.get_damage

    def recording_get_damage(damage_id):
        reads.append(damage_id)
        return original_get_damage(damage_id)

    thread = threading.Thread(
        target=lambda: results.append(guarded_delete("boss", "supervisor", entry_id, True)),
        daemon=True)
    db.get_damage = recording_get_damage
    try:
        with permissions._lock:
            thread.start()
            thread.join(timeout=0.5)
            assert thread.is_alive(), "guarded_delete did not wait for permissions._lock"
            assert reads == [], "guarded_delete read the entry without permissions._lock"
            assert results == []
        thread.join(timeout=10)
    finally:
        db.get_damage = original_get_damage
    assert results == [f"Entry {entry_id} deleted."], results
    assert reads == [entry_id], reads
    print("test guarded_delete reads and deletes under permissions._lock OK")
finally:
    config.BLOCK_OWN_REPORT_ACTIONS = original_block_own
    damage.pending_reports.clear()
    fixtures.cleanup_test_db(original_db_path, fixture_dir)
    audit.AUDIT_DB_PATH = original_audit_path
    shutil.rmtree(audit_dir, ignore_errors=True)

assert file_hash(REAL_DB) == real_db_before
print("test real database unchanged OK")
