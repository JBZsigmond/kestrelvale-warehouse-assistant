"""Who may approve, reject, withdraw or delete damage reports. Default: deny."""
import threading

import audit
import config
import damage
import db
from auth import ALLOWED_ROLES

SUPERVISOR = "supervisor"
ACTIONS = ("approve", "reject", "delete", "withdraw")

# Approve/reject act on the first pending report. The lock keeps "read the reporter,
# check, act" together, so another click cannot swap the first report in between.
# Withdraw uses it too. Lock order: this one, then damage._lock, never the other way.
_lock = threading.Lock()


def _withdraw_refusal(role, username):
    """Why this user may not withdraw anything at all, or None."""
    if not username:
        return "You are not logged in. Nothing was changed."
    if role not in ALLOWED_ROLES:
        return "Your role cannot withdraw reports. Nothing was changed."
    return None


def check_permission(action, role, username, report_reporter):
    """Pure rule check. Returns (allowed, message); no database access."""
    if action not in ACTIONS:
        return False, "Unknown action. Nothing was changed."
    if not username:
        return False, "You are not logged in. Nothing was changed."
    if action == "withdraw":
        refusal = _withdraw_refusal(role, username)
        if refusal:
            return False, refusal
        if role != SUPERVISOR and report_reporter != username:
            return False, "You can only withdraw your own reports. Nothing was changed."
        return True, "Allowed."
    if role != SUPERVISOR:
        return False, f"Only a supervisor can {action} reports. Nothing was changed."
    if (action in ("approve", "delete") and config.BLOCK_OWN_REPORT_ACTIONS
            and report_reporter == username):
        done = "deleted" if action == "delete" else "changed"
        return False, f"You cannot {action} your own report. Nothing was {done}."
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


def guarded_withdraw(username, role, report_id, confirmed):
    """Remove one pending report by its ID: staff only their own, a supervisor any."""
    # gr.Number may give 5.0; log it as 5.
    report_id = None if report_id is None else int(report_id)
    with _lock:
        report = None if report_id is None else damage.find_report(report_id)
        sku = None if report is None else report["sku"]
        details = None if report_id is None else f"report_id={report_id}"
        outcome = "no_op"
        refusal = _withdraw_refusal(role, username)
        if refusal:
            outcome, message = "denied", refusal
        elif report_id is None:
            message = "Enter a report ID."
        elif report is None:
            message = f"No pending report with ID {report_id}. Nothing was withdrawn."
        else:
            allowed, message = check_permission("withdraw", role, username,
                                                report["reported_by_role"])
            if not allowed:
                outcome = "denied"
            elif not confirmed:
                message = "Tick the confirmation box first. Nothing was withdrawn."
            elif damage.remove_report(report_id):
                outcome = "success"
                message = f"Report {report_id} withdrawn, nothing was written."
                text = _report_text(report["sku"], report["location_code"],
                                    report["damaged_cases"], report["reported_by_role"],
                                    report["damage_reason"])
                details = f"{details}; {text}"
            else:  # not expected: everything that removes a report runs under _lock
                message = f"No pending report with ID {report_id}. Nothing was withdrawn."
        audit.log_event(username, "withdraw", outcome, target=sku,
                        details=_with_message(details, message))
        return message


def guarded_delete(username, role, damage_id, confirmed):
    # gr.Number may give 5.0; log it as 5.
    target = None if damage_id is None else int(damage_id)
    with _lock:
        # Name and role first: nothing is read for a user who may not delete at all.
        allowed, message = check_permission("delete", role, username, None)
        entry = None
        if allowed and target is not None:
            # Read before the delete: afterwards the content is gone.
            entry = db.get_damage(target)
            if entry is not None:
                reporter = entry[5]
                allowed, message = check_permission("delete", role, username, reporter)
        if not allowed:
            audit.log_event(username, "delete", "denied", target=target, details=message)
            return message
        result = damage.delete_entry(damage_id, confirmed)
        deleted = target is not None and result == f"Entry {target} deleted."
        details = _with_message(_entry_details(entry), result) if deleted else result
        audit.log_event(username, "delete", "success" if deleted else "no_op",
                        target=target, details=details)
        return result
