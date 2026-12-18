import inspect
import os
import shutil
import tempfile

import audit
from damage import create_damage_report, make_damage_tool, pending_reports

# Keep audit rows out of the repo folder
audit_dir = tempfile.mkdtemp()
audit.AUDIT_DB_PATH = os.path.join(audit_dir, "audit.db")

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
pending_reports.clear()
shutil.rmtree(audit_dir, ignore_errors=True)
