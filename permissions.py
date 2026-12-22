"""Who may approve, reject or delete damage reports. Default: deny."""
import threading

import audit
import damage
import db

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


def _first_report_details():
    """(sku, details text, reporter) of the first pending report, or Nones if the queue is empty."""
    if not damage.pending_reports:
        return None, None, None
    report = damage.pending_reports[0]
    details = (f"reporter={report['reported_by_role']}; sku={report['sku']}; "
               f"cases={report['damaged_cases']}")
    return report["sku"], details, report["reported_by_role"]


def _report_text(sku, location, cases, reporter, reason):
    """Report fields for the audit log. The reason is free text, so it is
    logged with repr(): the quotes show where it ends and line breaks are escaped."""
    return (f"sku={sku}; location={location}; cases={cases}; "
            f"reporter={reporter}; reason={reason!r}")


def _entry_details(entry):
    """Text of a saved entry for the audit log."""
    if entry is None:
        return None
    logged_at, sku, location, cases, reason, reporter = entry
    return f"logged_at={logged_at}; {_report_text(sku, location, cases, reporter, reason)}"


def _with_message(details, message):
    return message if details is None else f"{details}; {message}"


def _guarded_first(action, username, role, run_action):
    """Shared body of approve/reject: check, act, and log, all under the lock."""
    with _lock:
        sku, details, reporter = _first_report_details()
        allowed, message = check_permission(action, role, username, reporter)
        if not allowed:
            audit.log_event(username, action, "denied", target=sku,
                            details=_with_message(details, message))
            return message
        if action == "reject" and sku is not None:
            # Read before the reject: afterwards the report is gone.
            report = damage.pending_reports[0]
            details = _report_text(report["sku"], report["location_code"],
                                   report["damaged_cases"], report["reported_by_role"],
                                   report["damage_reason"])
        result = run_action()
        outcome = "success" if sku is not None else "no_op"
        audit.log_event(username, action, outcome, target=sku,
                        details=_with_message(details, result))
        return result


def guarded_approve(username, role):
    return _guarded_first("approve", username, role, damage.approve_first)


def guarded_reject(username, role):
    return _guarded_first("reject", username, role, damage.reject_first)


def guarded_delete(username, role, damage_id, confirmed):
    # The delete rule does not depend on the reporter, so it is not looked up.
    # gr.Number may give 5.0; log it as 5.
    target = None if damage_id is None else int(damage_id)
    with _lock:
        allowed, message = check_permission("delete", role, username, None)
        if not allowed:
            audit.log_event(username, "delete", "denied", target=target, details=message)
            return message
        # Read before the delete: afterwards the content is gone.
        entry = None if target is None else db.get_damage(target)
        result = damage.delete_entry(damage_id, confirmed)
        deleted = target is not None and result == f"Entry {target} deleted."
        details = _with_message(_entry_details(entry), result) if deleted else result
        audit.log_event(username, "delete", "success" if deleted else "no_op",
                        target=target, details=details)
        return result
