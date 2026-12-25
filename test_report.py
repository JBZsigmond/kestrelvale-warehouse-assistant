import inspect
import os
import shutil
import sqlite3
import tempfile
import threading
from datetime import datetime, timedelta

import audit
import config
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

def save_entry(cases, sku="KV-A-0003", location_code="A-3-1", logged_at="2026-03-09 10:00:00",
               reporter="tester"):
    db.insert_damage(logged_at, sku, location_code, cases, "crushed", reporter)
    return db.list_damage()[0][0]


def report_damage(cases, location_code="A-3-1", reason="wet"):
    """What the tool hands to the code: the report with its ID and warnings (the model gets less)."""
    seen = []
    result = make_damage_tool("anna", on_report=seen.append)(
        "kv-a-0003", location_code.lower(), cases, reason)
    return seen[-1] if seen else result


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


def own_text(*report_ids):
    ids = ", ".join(str(report_id) for report_id in report_ids)
    return (f"If one of the same reporter's pending reports (ID {ids}) corrects another, "
            f"withdraw the older one.")


def match_text(source, entry_id, cases, reported):
    level = "LIKELY" if cases == reported else "POSSIBLE"
    return f"{level} DUPLICATE: {source} ID {entry_id} ({cases} cases)."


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
    first = report_damage(8, reason="wet")
    second = report_damage(8, reason="torn")
    lines = panel()
    assert len(lines) == 2, lines
    for line, other in zip(lines, (second, first)):
        assert line.endswith(f" | WARNING: {warning_text(16, 12)} | "
                             f"LIKELY DUPLICATE: ID {other['report_id']}"), lines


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


# Possible duplicates. Saved entries get a time close to NOW, or the real time when the tool
# or the panel (which use the current time) must see them.
NOW = datetime(2026, 3, 9, 12, 0, 0)


def stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def queue(cases, reporter="anna", location_code="A-3-1", sku="KV-A-0003", reason="wet"):
    return create_damage_report(sku, location_code, cases, reason, reporter)


def case_duplicate_tolerance():
    pairs = [(40, 40, True), (40, 36, True), (40, 44, True), (40, 35, False), (40, 45, False),
             (8, 9, True), (8, 10, False)]
    for existing, new, close in pairs:
        pending_reports.clear()
        other = queue(existing, "sam", reason="secret reason")
        report = queue(new)
        expected = match_text("pending report", other["report_id"], existing, new) if close else None
        assert damage.duplicate_warning(report, now=NOW) == expected, (existing, new)

        pending_reports.clear()
        report = queue(new)
        entry_id = save_entry(existing, logged_at=stamp(NOW - timedelta(hours=1)))
        expected = match_text("saved entry", entry_id, existing, new) if close else None
        assert damage.duplicate_warning(report, now=NOW) == expected, (existing, new)
        db.delete_damage(entry_id)

    # Every match is listed: pending reports first, then saved entries, each by ID.
    pending_reports.clear()
    first = queue(10, "sam")
    second = queue(10, "kim")
    report = queue(10)
    saved = [save_entry(10, logged_at=stamp(NOW)) for _ in range(2)]
    expected = (f"LIKELY DUPLICATE: pending report ID {first['report_id']} (10 cases), "
                f"ID {second['report_id']} (10 cases), saved entry ID {saved[0]} (10 cases), "
                f"ID {saved[1]} (10 cases).")
    assert damage.duplicate_warning(report, now=NOW) == expected

    # The tolerance is read at call time; 1 case apart still counts with 0 percent.
    original = config.DUPLICATE_TOLERANCE_PERCENT
    try:
        config.DUPLICATE_TOLERANCE_PERCENT = 0
        for entry_id in saved:
            db.delete_damage(entry_id)
        for new_cases, close in ((11, True), (12, False)):
            pending_reports.clear()
            queue(10, "sam")
            text = damage.duplicate_warning(queue(new_cases), now=NOW)
            assert (text is not None) == close, (new_cases, text)
    finally:
        config.DUPLICATE_TOLERANCE_PERCENT = original


def case_duplicate_own():
    first = report_damage(4)
    second = report_damage(2, reason="torn")
    expected = (match_text("pending report", first["report_id"], 4, 2) + " "
                + own_text(first["report_id"], second["report_id"]))
    assert second.get("duplicate_warning") == expected, second
    assert all("duplicate_warning" not in report for report in pending_reports), pending_reports
    lines = panel()
    assert len(lines) == 2, lines
    for line, other in zip(lines, (second, first)):
        assert line.endswith(f" | POSSIBLE DUPLICATE: ID {other['report_id']}"), lines


def case_duplicate_other_place():
    now = stamp(datetime.now())
    save_entry(4, location_code="A-1-1", logged_at=now)
    save_entry(4, sku="KV-A-0001", logged_at=now)
    for reporter in ("sam", "anna"):
        queue(4, reporter, location_code="A-1-1")
        queue(4, reporter, sku="KV-A-0001")
    result = report_damage(4)
    assert "duplicate_warning" not in result, result
    assert "duplicate" not in panel()[-1].lower(), panel()


def case_duplicate_window():
    entry_id = save_entry(4, logged_at=stamp(NOW))
    report = queue(4)
    expected = match_text("saved entry", entry_id, 4, 4)
    day = timedelta(hours=24)
    assert damage.duplicate_warning(report, now=NOW + day) == expected
    assert damage.duplicate_warning(report, now=NOW + day + timedelta(microseconds=500000)) == expected
    assert damage.duplicate_warning(report, now=NOW + day + timedelta(seconds=1)) is None

    # The window is read at call time.
    original = config.DUPLICATE_WINDOW_HOURS
    try:
        config.DUPLICATE_WINDOW_HOURS = 2
        hours = timedelta(hours=2)
        assert damage.duplicate_warning(report, now=NOW + hours) == expected
        assert damage.duplicate_warning(report, now=NOW + hours + timedelta(seconds=1)) is None
    finally:
        config.DUPLICATE_WINDOW_HOURS = original

    # Without `now` the window ends at the local time, the clock logged_at is written with.
    # (On a machine set to UTC the two clocks are the same, so this cannot tell them apart.)
    db.delete_damage(entry_id)
    edge = datetime.now() - day
    save_entry(4, logged_at=stamp(edge - timedelta(minutes=1)))
    assert damage.duplicate_warning(report) is None
    entry_id = save_entry(4, logged_at=stamp(edge + timedelta(minutes=1)))
    assert damage.duplicate_warning(report) == match_text("saved entry", entry_id, 4, 4)


def case_duplicate_own_saved():
    # A typo corrected after approval: the reporter's own saved entry counts like anyone's.
    entry_id = save_entry(40, logged_at=stamp(NOW), reporter="anna")
    report = queue(38)
    expected = match_text("saved entry", entry_id, 40, 38)
    assert damage.duplicate_warning(report, now=NOW) == expected


def case_duplicate_removed():
    other = queue(4, "sam")
    report = queue(4)
    assert damage.duplicate_warning(report) is not None
    assert damage.remove_report(other["report_id"])  # withdrawn
    assert damage.duplicate_warning(report) is None

    pending_reports.clear()
    queue(4, "sam")
    report = queue(4)
    damage.reject_first()
    assert damage.duplicate_warning(report) is None

    entry_id = save_entry(4, logged_at=stamp(datetime.now()))
    assert damage.duplicate_warning(report) is not None
    damage.delete_entry(entry_id, True)
    assert damage.duplicate_warning(report) is None


def case_duplicate_both_warnings():
    entry_id = save_entry(9, logged_at=stamp(datetime.now()))
    result = report_damage(9)
    duplicate = match_text("saved entry", entry_id, 9, 9)
    assert result.get("warning") == warning_text(18, 12), result
    assert result.get("duplicate_warning") == duplicate, result
    assert panel()[0].endswith(f" | WARNING: {warning_text(18, 12)} | "
                               f"LIKELY DUPLICATE: saved ID {entry_id}"), panel()

    pending_reports.clear()
    other = queue(3, "sam", location_code="A-1-1")
    result = report_damage(3, "A-1-1")
    location = location_text(6, "A-1-1", RICE_AT_A11, "A-3-1 (12)")
    duplicate = match_text("pending report", other["report_id"], 3, 3)
    assert result.get("warning") == location, result
    assert result.get("duplicate_warning") == duplicate, result
    assert panel()[1].endswith(
        f" | WARNING: {location} | LIKELY DUPLICATE: ID {other['report_id']}"), panel()


def case_duplicate_single():
    for _ in range(2):  # the second time the identical report is not added again
        result = report_damage(4)
        assert "duplicate_warning" not in result, result
        assert panel() == [f"ID {result['report_id']} | KV-A-0003 | A-3-1 | 4 cases | wet | anna"], (
            panel())


def case_duplicate_five_own():
    # One part per level in every row, however many reports there are.
    quantities = [10, 10, 2, 3, 4]
    ids = [report_damage(cases, reason=f"box {number}")["report_id"]
           for number, cases in enumerate(quantities)]
    entry_id = save_entry(10, logged_at=stamp(datetime.now()))
    a, b, c, d, e = ids
    expected = [f"LIKELY DUPLICATE: ID {b}, saved ID {entry_id} | POSSIBLE DUPLICATE: ID {c}, {d}, {e}",
                f"LIKELY DUPLICATE: ID {a}, saved ID {entry_id} | POSSIBLE DUPLICATE: ID {c}, {d}, {e}",
                f"POSSIBLE DUPLICATE: ID {a}, {b}, {d}, {e}",
                f"POSSIBLE DUPLICATE: ID {a}, {b}, {c}, {e}",
                f"POSSIBLE DUPLICATE: ID {a}, {b}, {c}, {d}"]
    lines = panel()
    assert len(lines) == 5, lines
    for line, ending in zip(lines, expected):
        assert line.count("LIKELY DUPLICATE") <= 1 and line.count("POSSIBLE DUPLICATE") <= 1, line
        assert line.endswith(" | " + ending), (line, ending)

    assert damage.find_duplicates(pending_reports[0]) == {
        "LIKELY": {"pending": [(b, 10, True)], "saved": [(entry_id, 10)]},
        "POSSIBLE": {"pending": [(c, 2, True), (d, 3, True), (e, 4, True)], "saved": []}}
    chat = damage.duplicate_warning(pending_reports[0])
    assert chat == (f"LIKELY DUPLICATE: pending report ID {b} (10 cases), "
                    f"saved entry ID {entry_id} (10 cases). "
                    f"POSSIBLE DUPLICATE: pending report ID {c} (2 cases), ID {d} (3 cases), "
                    f"ID {e} (4 cases). " + own_text(*ids)), chat


DUPLICATE_CASES = [case_duplicate_tolerance, case_duplicate_own, case_duplicate_other_place,
                   case_duplicate_window, case_duplicate_removed, case_duplicate_both_warnings,
                   case_duplicate_single, case_duplicate_own_saved,
                   case_duplicate_five_own]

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
    for case in DUPLICATE_CASES + ID_CASES:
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
