from damage import prepare_damage_report, pending_reports

result = prepare_damage_report("kv-a-0001", "A-1-1", 2, "Crushed box", "Picker")
assert result["sku"] == "KV-A-0001"
print("test 1 OK")
assert pending_reports[0]["damaged_cases"] == 2 
print("test 2 OK")

count_before = len(pending_reports)
rejected = prepare_damage_report("KV-A-0001", "A-1-1", 0, "Wet box", "Picker")
assert rejected["status"] == "rejected" 
print("test 3 OK")
assert len(pending_reports) == count_before
print("test 4 OK")

prepare_damage_report("kv-a-0002", "A-2-1", 5, "Torn wrap", "Picker")
assert pending_reports[1]["sku"] == "KV-A-0002"
print("test 5 OK")
assert pending_reports[1]["damaged_cases"] == 5
print("test 6 OK")