import os
import shutil
import sqlite3
import tempfile

import audit
import damage
import db
from auth import create_user, get_role

# Keep audit rows out of the repo folder
audit_dir = tempfile.mkdtemp()
audit.AUDIT_DB_PATH = os.path.join(audit_dir, "audit.db")
from permissions import check_permission, guarded_approve, guarded_reject, guarded_delete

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
assert check_permission("delete", "supervisor", "boss", "boss")[0] is True
assert check_permission("delete", "supervisor", "boss", None)[0] is True
print("test supervisor rejects/deletes own report OK")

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

# --- guarded actions on a temporary copy of the database ---
def row_snapshot(path, damage_id):
    conn = sqlite3.connect(path)
    try:
        row = conn.execute("SELECT * FROM damage_log WHERE damage_id = ?", (damage_id,)).fetchone()
        count = conn.execute("SELECT COUNT(*) FROM damage_log").fetchone()[0]
        return row, count
    finally:
        conn.close()

original_db_path = db.DB_PATH
temp_dir = tempfile.mkdtemp()
temp_db = os.path.join(temp_dir, "warehouse.db")
shutil.copyfile(original_db_path, temp_db)
db.DB_PATH = temp_db
try:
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
finally:
    db.DB_PATH = original_db_path
    damage.pending_reports.clear()
    shutil.rmtree(temp_dir, ignore_errors=True)
    shutil.rmtree(audit_dir, ignore_errors=True)
