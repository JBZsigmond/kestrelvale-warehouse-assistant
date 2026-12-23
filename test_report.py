import inspect
import os
import shutil
import sqlite3
import tempfile
import threading

import audit
import damage
import db
import fixtures
from fixtures import file_hash
from damage import create_damage_report, make_damage_tool, pending_reports

REAL_DB = "kestrelvale_warehouse.db"

real_db_before = file_hash(REAL_DB)

# Keep audit rows out of the repo folder
audit_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
audit.AUDIT_DB_PATH = os.path.join(audit_dir, "audit.db")
original_path, temp_dir = fixtures.setup_test_db()
try:
    result = create_damage_report("kv-a-0001", "A-1-1", 2, "Crushed box", "Picker")
    assert result["sku"] == "KV-A-0001"
    print("test 1 OK")
    assert pending_reports[0]["damaged_cases"] == 2
    print("test 2 OK")

    count_before = len(pending_reports)
    rejected = create_damage_report("KV-A-0001", "A-1-1", 0, "Wet box", "Picker")
    assert rejected["status"] == "rejected"
    print("test 3 OK")
    assert len(pending_reports) == count_before
    print("test 4 OK")

    create_damage_report("kv-a-0002", "A-2-1", 5, "Torn wrap", "Picker")
    assert pending_reports[1]["sku"] == "KV-A-0002"
    print("test 5 OK")
    assert pending_reports[1]["damaged_cases"] == 5
    print("test 6 OK")

    # Reporter comes from the logged-in user, never from the model
    pending_reports.clear()
    tool = make_damage_tool("anna")
    assert tool.__name__ == "prepare_damage_report"
    params = list(inspect.signature(tool).parameters)
    assert params == ["sku", "location_code", "damaged_cases", "damage_reason"]
    assert "reported_by" not in tool.__doc__
    print("test tool has no reporter parameter OK")

    report = tool("KV-A-0001", "A-1-1", 3, "Wet packaging")
    assert report["status"] == "pending_approval"
    assert report["reported_by_role"] == "anna"
    assert pending_reports[0]["reported_by_role"] == "anna"
    print("test reporter is the logged-in user OK")

    try:
        tool("KV-A-0001", "A-1-1", 3, "Wet packaging", reported_by_role="Boss")
        raise AssertionError("the tool accepted a reporter from the caller")
    except TypeError:
        pass
    assert len(pending_reports) == 1
    assert all(r["reported_by_role"] == "anna" for r in pending_reports)
    print("test model-given reporter is not accepted OK")

    no_user = create_damage_report("KV-A-0001", "A-1-1", 3, "Wet packaging", None)
    assert no_user["status"] == "rejected"
    assert len(pending_reports) == 1
    print("test no logged-in user rejected OK")
finally:
    pending_reports.clear()
    fixtures.cleanup_test_db(original_path, temp_dir)
    audit.AUDIT_DB_PATH = original_audit_path
    shutil.rmtree(audit_dir, ignore_errors=True)


# Stock warning: every case runs on a fresh fixture database and an empty queue.
# Fixtures: KV-A-0003 has 12 cases at A-3-1 and none at A-1-1.

def save_entry(cases, sku="KV-A-0003", location_code="A-3-1"):
    db.insert_damage("2026-03-09 10:00:00", sku, location_code, cases, "crushed", "tester")


def report_damage(cases, location_code="A-3-1", reason="wet"):
    return make_damage_tool("anna")("kv-a-0003", location_code.lower(), cases, reason)


def warning_text(damaged, stock, location_code="A-3-1"):
    return (f"Check the stock at {location_code}: {damaged} damaged cases, "
            f"system stock {stock} cases.")


RICE_AT_A11 = "KV-A-0001 Long Grain White Rice (12 x 1kg) (20)"


def location_text(damaged, location_code, here, places):
    return (f"Check the location {location_code}: {damaged} damaged cases of KV-A-0003, "
            f"which is not registered there. Registered at {location_code}: {here}. "
            f"KV-A-0003 is registered at: {places}.")


def execute(sql, params):
    conn = sqlite3.connect(db.DB_PATH)  # the temporary fixture database
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def add_inventory(location_code, cases, sku="KV-A-0003"):
    execute("INSERT INTO inventory (sku, location_code, quantity_cases) VALUES (?, ?, ?)",
            (sku, location_code, cases))


def panel():
    return damage.pending_summary().split("\n")


def case_no_stock_at_location():
    result = report_damage(3, "A-1-1")
    assert result["status"] == "pending_approval", result
    expected = location_text(3, "A-1-1", RICE_AT_A11, "A-3-1 (12)")
    assert result["warning"] == expected, result
    assert "warning" not in pending_reports[0], list(pending_reports)
    assert panel() == [f"ID {result['report_id']} | KV-A-0003 | A-1-1 | 3 cases | wet | anna"
                       f" | WARNING: {expected}"], panel()


def case_exactly_equal():
    save_entry(8)
    result = report_damage(4)
    assert "warning" not in result, result
    assert panel() == [f"ID {result['report_id']} | KV-A-0003 | A-3-1 | 4 cases | wet | anna"], (
        panel())


def case_one_more():
    save_entry(9)
    result = report_damage(4)
    assert result.get("warning") == warning_text(13, 12), result


def case_several_saved_entries():
    save_entry(5)
    save_entry(5)
    result = report_damage(3)
    assert result.get("warning") == warning_text(13, 12), result


def case_other_location_or_product():
    save_entry(20, location_code="A-1-1")
    save_entry(20, sku="KV-A-0001")
    result = report_damage(4)
    assert "warning" not in result, result
    assert "WARNING" not in damage.pending_summary(), panel()


def case_two_pending_reports():
    report_damage(8, reason="wet")
    report_damage(8, reason="torn")
    lines = panel()
    assert len(lines) == 2, lines
    assert all(line.endswith(" | WARNING: " + warning_text(16, 12)) for line in lines), lines


def case_duplicate_report():
    first = report_damage(13)
    second = report_damage(13)
    assert len(pending_reports) == 1, list(pending_reports)
    assert first["report_id"] == second["report_id"] == pending_reports[0]["report_id"]
    assert first["warning"] == second["warning"] == warning_text(13, 12), (first, second)


def case_approve_with_warning():
    report_damage(13)
    assert damage.approve_first() == "Damage entry saved."
    assert damage.pending_summary() == "No pending reports."


def case_other_pending_reports():
    create_damage_report("KV-A-0001", "A-3-1", 20, "wet", "anna")  # other product
    create_damage_report("KV-A-0003", "A-1-1", 20, "wet", "anna")  # other location
    result = report_damage(4)
    assert "warning" not in result, result
    assert "WARNING" not in panel()[2], panel()


def case_two_inventory_rows():
    add_inventory("A-3-1", 8)
    assert "warning" not in report_damage(20), panel()  # 12 + 8
    result = report_damage(1)
    assert result.get("warning") == warning_text(21, 20), result


def case_empty_location():
    execute("DELETE FROM inventory WHERE location_code = ?", ("A-1-2",))
    result = report_damage(3, "A-1-2")
    assert result.get("warning") == location_text(
        3, "A-1-2", "nothing (empty location)", "A-3-1 (12)"), result


def case_product_nowhere():
    execute("DELETE FROM inventory WHERE sku = ?", ("KV-A-0003",))
    result = report_damage(3, "A-1-1")
    assert result.get("warning") == location_text(3, "A-1-1", RICE_AT_A11, "no location"), result


def case_wrong_location_counts_saved():
    save_entry(5, location_code="A-1-1")
    result = report_damage(3, "A-1-1")
    assert result.get("warning") == location_text(8, "A-1-1", RICE_AT_A11, "A-3-1 (12)"), result


def case_zero_row_at_location():
    execute("UPDATE inventory SET quantity_cases = 0 WHERE sku = ?", ("KV-A-0003",))
    result = report_damage(3)
    assert result.get("warning") == warning_text(3, 0), result


def case_zero_row_elsewhere():
    add_inventory("A-2-1", 0)
    result = report_damage(3, "A-1-1")
    assert result.get("warning") == location_text(
        3, "A-1-1", RICE_AT_A11, "A-2-1 (0); A-3-1 (12)"), result


def case_full_list_at_location():
    add_inventory("A-1-1", 0, sku="KV-A-0002")
    add_inventory("A-1-1", 5, sku="KV-A-0001")  # 20 + 5
    add_inventory("A-3-1", 3)                   # 12 + 3
    result = report_damage(3, "A-1-1")
    here = ("KV-A-0001 Long Grain White Rice (12 x 1kg) (25); "
            "KV-A-0002 Basmati Rice (12 x 1kg) (0)")
    assert result.get("warning") == location_text(3, "A-1-1", here, "A-3-1 (15)"), result


def case_parallel_ids():
    threads = [threading.Thread(target=create_damage_report,
                                args=("KV-A-0001", "A-1-1", cases, "wet", "anna"))
               for cases in range(1, 21)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    ids = [report["report_id"] for report in pending_reports]
    assert len(ids) == len(set(ids)) == 20, ids


def case_create_waits_for_lock():
    thread = threading.Thread(target=create_damage_report,
                              args=("KV-A-0001", "A-1-1", 1, "wet", "anna"), daemon=True)
    with damage._lock:
        thread.start()
        thread.join(timeout=0.5)
        assert thread.is_alive(), "create_damage_report did not wait for damage._lock"
        assert pending_reports == [], list(pending_reports)
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert len(pending_reports) == 1, list(pending_reports)


class ApprovedWhileCompared(dict):
    """A queued report that gets approved in the middle of the duplicate check."""
    approved = False

    def items(self):
        if not self.approved:
            self.approved = True
            assert damage.approve_first() == "Damage entry saved."
        return super().items()


def case_duplicate_during_approve():
    create_damage_report("KV-A-0001", "A-1-1", 1, "wet", "anna")
    waiting = create_damage_report("KV-A-0001", "A-1-1", 2, "wet", "sam")
    pending_reports[0] = ApprovedWhileCompared(pending_reports[0])
    again = create_damage_report("KV-A-0001", "A-1-1", 2, "wet", "sam")
    assert pending_reports == [waiting], list(pending_reports)
    assert again["report_id"] == waiting["report_id"], again


ID_CASES = [case_parallel_ids, case_create_waits_for_lock, case_duplicate_during_approve]

WARNING_CASES = [case_no_stock_at_location, case_exactly_equal, case_one_more,
                 case_several_saved_entries, case_other_location_or_product,
                 case_two_pending_reports, case_duplicate_report, case_approve_with_warning,
                 case_other_pending_reports, case_two_inventory_rows,
                 case_empty_location, case_product_nowhere, case_wrong_location_counts_saved,
                 case_zero_row_at_location, case_zero_row_elsewhere,
                 case_full_list_at_location]

audit_dir = tempfile.mkdtemp()
audit.AUDIT_DB_PATH = os.path.join(audit_dir, "audit.db")
try:
    for number, case in enumerate(WARNING_CASES, start=1):
        original_path, temp_dir = fixtures.setup_test_db()
        pending_reports.clear()
        try:
            case()
        finally:
            pending_reports.clear()
            fixtures.cleanup_test_db(original_path, temp_dir)
        print(f"test warning W{number} OK")
    for case in ID_CASES:
        original_path, temp_dir = fixtures.setup_test_db()
        pending_reports.clear()
        try:
            case()
        finally:
            pending_reports.clear()
            fixtures.cleanup_test_db(original_path, temp_dir)
        print(f"test {case.__name__} OK")
finally:
    audit.AUDIT_DB_PATH = original_audit_path
    shutil.rmtree(audit_dir, ignore_errors=True)

assert file_hash(REAL_DB) == real_db_before
print("test real database unchanged OK")
