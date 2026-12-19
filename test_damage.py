import fixtures
from fixtures import file_hash
from damage import validate_damage, create_damage_report
import damage
print("import OK")

REAL_DB = "kestrelvale_warehouse.db"

real_db_before = file_hash(REAL_DB)
original_path, temp_dir = fixtures.setup_test_db()
try:
    assert validate_damage("KV-A-0001", "A-1-1", 2) == None
    print("test 1 OK")
    assert validate_damage("KV-A-0001", "A-1-1", 0) == "Damaged cases must be positive. nothing was written."
    print("test 2 OK")

    assert validate_damage("KV-A-0001", "A-1-1", 1) is None
    print("test known location OK")
    assert validate_damage("KV-A-0001", "X-1-1", 1) == "Unknown location. Please check the location code, nothing was written."
    print("test unknown location OK")
    damage.pending_reports.clear()
    report = create_damage_report("KV-A-0001", "a-1-1", 2, "wet packaging", "picker")
    assert report["location_code"] == "A-1-1"
    print("test uppercase location OK")

    damage.pending_reports.clear()
    args = ("KV-A-0001", "A-1-1", 2, "wet packaging", "forklift driver")
    first = create_damage_report(*args)
    second = create_damage_report(*args)
    assert len(damage.pending_reports) == 1
    assert first == second
    print("test duplicate OK")

    damage.pending_reports.clear()
    create_damage_report("KV-A-0001", "A-1-1", 2, "wet packaging", "picker")
    create_damage_report("KV-A-0001", "A-1-1", 2, "wet packaging", "forklift driver")
    assert len(damage.pending_reports) == 2
    print("test different reporters OK")
finally:
    damage.pending_reports.clear()
    fixtures.cleanup_test_db(original_path, temp_dir)

assert file_hash(REAL_DB) == real_db_before
print("test real database unchanged OK")
