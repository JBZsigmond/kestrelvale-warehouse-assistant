"""Who may approve, reject or delete damage reports. Default: deny."""
import threading

import damage

SUPERVISOR = "supervisor"
ACTIONS = ("approve", "reject", "delete")

# Approve/reject act on the first pending report. The lock keeps "read the reporter,
# check, act" together, so another click cannot swap the first report in between.
_lock = threading.Lock()


def check_permission(action, role, username, report_reporter):
    """Pure rule check. Returns (allowed, message); no database access."""
    if action not in ACTIONS:
        return False, "Unknown action. Nothing was changed."
    if not username:
        return False, "You are not logged in. Nothing was changed."
    if role != SUPERVISOR:
        return False, f"Only a supervisor can {action} reports. Nothing was changed."
    if action == "approve" and report_reporter == username:
        return False, "You cannot approve your own report. Nothing was changed."
    return True, "Allowed."


def guarded_approve(username, role):
    with _lock:
        reporter = (damage.pending_reports[0]["reported_by_role"]
                    if damage.pending_reports else None)
        allowed, message = check_permission("approve", role, username, reporter)
        if not allowed:
            return message
        return damage.approve_first()


def guarded_reject(username, role):
    with _lock:
        reporter = (damage.pending_reports[0]["reported_by_role"]
                    if damage.pending_reports else None)
        allowed, message = check_permission("reject", role, username, reporter)
        if not allowed:
            return message
        return damage.reject_first()


def guarded_delete(username, role, damage_id, confirmed):
    # The delete rule does not depend on the reporter, so it is not looked up.
    with _lock:
        allowed, message = check_permission("delete", role, username, None)
        if not allowed:
            return message
        return damage.delete_entry(damage_id, confirmed)
