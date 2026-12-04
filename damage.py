from db import sku_exists 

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