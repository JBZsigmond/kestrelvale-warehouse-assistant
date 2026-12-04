from datetime import datetime
from db import sku_exists, insert_damage

pending_reports = []

def validate_damage(sku, damaged_cases):
    if not sku_exists(sku):
        return "Unknown SKU, nothing was written."
    if damaged_cases <= 0:
        return "Damaged cases must be positive. nothing was written."
    return None

def prepare_damage_report(sku, location_code, damaged_cases, damage_reason, reported_by_role):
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
        return "No pending reports to approve."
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