from damage import validate_damage, prepare_damage_report
import damage
print("import OK")
assert validate_damage("KV-A-0001", "A-1-1", 2) == None
print("test 1 OK")
assert validate_damage("KV-A-0001", "A-1-1", 0) == "Damaged cases must be positive. nothing was written."
print("test 2 OK")

assert validate_damage("KV-A-0001", "A-1-1", 1) is None
print("test known location OK")
assert validate_damage("KV-A-0001", "X-1-1", 1) == "Unknown location. Please check the location code, nothing was written."
print("test unknown location OK")
damage.pending_reports.clear()
report = prepare_damage_report("KV-A-0001", "a-1-1", 2, "wet packaging", "picker")
assert report["location_code"] == "A-1-1"
print("test uppercase location OK")



damage.pending_reports.clear()
args = ("KV-A-0001", "A-1-1", 2, "wet packaging", "forklift driver")
first = prepare_damage_report(*args)
second = prepare_damage_report(*args)
assert len(damage.pending_reports) == 1
assert first == second
print("test duplicate OK")

damage.pending_reports.clear()
prepare_damage_report("KV-A-0001", "A-1-1", 2, "wet packaging", "picker")
prepare_damage_report("KV-A-0001", "A-1-1", 2, "wet packaging", "forklift driver")
assert len(damage.pending_reports) == 2
print("test different reporters OK")
damage.pending_reports.clear()