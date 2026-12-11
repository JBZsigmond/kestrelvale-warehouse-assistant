from datetime import datetime
from db import sku_exists, insert_damage, delete_damage

pending_reports = []

def validate_damage(sku, damaged_cases):
    if not sku_exists(sku):
        return "Unknown SKU, nothing was written."
    if damaged_cases <= 0:
        return "Damaged cases must be positive. nothing was written."
    return None

def prepare_damage_report(sku: str, location_code: str, damaged_cases: int,
                          damage_reason: str, reported_by_role: str) -> dict:
    """Prepare a damage report for a product. This tool does NOT save anything to the database.

    Args:
        sku: Product identifier, for example "KV-A-0001".
        location_code: Warehouse location where the damage was found, for example "A-1-1".
        damaged_cases: Number of damaged cartons (must be a positive whole number).
        damage_reason: Short description of what happened.
        reported_by_role: Role of the person reporting, for example "Picker".

    Returns:
        A dictionary with a "status" field:
        - "pending_approval": the report is valid but NOT saved yet. A human must approve it
          separately. Tell the user that the report is waiting for approval, never that it is saved.
        - "rejected": the report is invalid. The "reason" field explains why; pass it on to the user.
    """   
    error = validate_damage(sku, damaged_cases)
    if error:
        return {"status": "rejected", "reason": error}
    else:
        report = {
            "status": "pending_approval",
            "sku": sku.upper(),
            "location_code": location_code,
            "damaged_cases": damaged_cases,
            "damage_reason": damage_reason,
            "reported_by_role": reported_by_role
        }
        pending_reports.append(report)
        return report

def approve_first():
    if not pending_reports:
        return "No pending reports."
    report = pending_reports[0]
    insert_damage(
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        report["sku"],
        report["location_code"],
        report["damaged_cases"],
        report["damage_reason"],
        report["reported_by_role"]
    )
    pending_reports.pop(0)
    return "Damage entry saved."

def delete_entry(damage_id, confirmed):
    if damage_id is None:
        return "Enter an ID."
    if not confirmed:
        return "Tick the confirmation box first. Nothing was deleted."
    if delete_damage(int(damage_id)):
        return f"Entry {int(damage_id)} deleted."
    return f"No entry with ID {int(damage_id)}. Nothing was deleted."

def reject_first():
    if not pending_reports:
        return "No pending reports."
    pending_reports.pop(0)
    return "Damage report rejected, nothing was written."