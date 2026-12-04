from damage import validate_damage, prepare_damage_report, pending_reports

print("import OK")
assert validate_damage("KV-A-0001", 2) == None
print("test 1 OK")
assert validate_damage("KV-A-0001", 0) == "Damaged cases must be positive. nothing was written."
print("test 2 OK")

result = prepare_damage_report("kv-a-0001", "A-1-1", 2, "Crushed box", "Picker")
print(result["status"])                  # 1.
print(result["sku"])                     # 2.
print(len(pending_reports))              # 3.

prepare_damage_report("KV-A-0001", "A-1-1", 0, "Wet box", "Picker")
print(len(pending_reports))

assert result["sku"] == "KV-A-0001"
print("test 3 OK")
assert pending_reports[0]["sku"] == "KV-A-0001"
print("test 4 OK")

prepare_damage_report("kv-a-0002", "A-2-1", 5, "Torn wrap", "Picker")
assert pending_reports[1]["sku"] == "KV-A-0002"
print("test 5 OK")
assert pending_reports[1]["damaged_cases"] == 5
print("test 6 OK")
print(len(pending_reports))
