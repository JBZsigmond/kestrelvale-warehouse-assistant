import itertools
import threading
from datetime import datetime, timedelta

import audit
import config
from db import run_query, sku_exists, location_exists, insert_damage, delete_damage

pending_reports = []

# Keeps "duplicate check, take an ID, add" and "find, remove" together.
_lock = threading.Lock()
DUPLICATE_LEVELS = ("LIKELY", "POSSIBLE")
# IDs are never reused while the process runs; they start at 1 after a restart.
_report_ids = itertools.count(1)

def location_warning(sku, location_code, damaged):
    """Text asking to check the location: the product has no inventory row there.
    Lists what is registered there and where the product is, rows with 0 cases included."""
    here = run_query("SELECT i.sku, p.product_name, SUM(i.quantity_cases) FROM inventory i "
                     "JOIN products p ON p.sku = i.sku WHERE i.location_code = ? "
                     "GROUP BY i.sku, p.product_name ORDER BY i.sku", (location_code,))
    places = run_query("SELECT location_code, SUM(quantity_cases) FROM inventory "
                       "WHERE sku = ? GROUP BY location_code ORDER BY location_code", (sku,))
    here_text = "; ".join(f"{other} {name} ({cases})" for other, name, cases in here)
    places_text = "; ".join(f"{code} ({cases})" for code, cases in places)
    return (f"Check the location {location_code}: {damaged} damaged cases of {sku}, "
            f"which is not registered there. "
            f"Registered at {location_code}: {here_text or 'nothing (empty location)'}. "
            f"{sku} is registered at: {places_text or 'no location'}.")

def stock_warning(sku, location_code):
    """Text asking to check the location or the stock, or None. A warning only: nothing is blocked.
    Counts saved entries and all pending reports of this product at this location."""
    saved = run_query("SELECT COALESCE(SUM(damaged_cases), 0) FROM damage_log "
                      "WHERE sku = ? AND location_code = ?", (sku, location_code))[0][0]
    pending = sum(report["damaged_cases"] for report in list(pending_reports)
                  if report["sku"] == sku and report["location_code"] == location_code)
    stock = run_query("SELECT SUM(quantity_cases) FROM inventory "
                      "WHERE sku = ? AND location_code = ?", (sku, location_code))[0][0]
    if stock is None:  # no inventory row here; a row with 0 cases counts as registered
        return location_warning(sku, location_code, saved + pending)
    if saved + pending <= stock:
        return None
    return (f"Check the stock at {location_code}: {saved + pending} damaged cases, "
            f"system stock {stock} cases.")

def _is_close(first, second):
    """At most 1 case apart, or within the tolerance of the larger number. Whole numbers only."""
    difference = abs(first - second)
    return (difference <= 1
            or difference * 100 <= max(first, second) * config.DUPLICATE_TOLERANCE_PERCENT)

def find_duplicates(report, now=None):
    """Possible duplicates of a pending report, as data; {} if there are none.
    {level: {"pending": [(report_id, cases, same_reporter)], "saved": [(damage_id, cases)]}},
    levels in the order of DUPLICATE_LEVELS (the same quantity is LIKELY, any other match POSSIBLE),
    each list by ID. Same product and location: the reporter's other pending reports (any quantity),
    others' pending reports and recently saved entries with a close quantity."""
    sku, location_code, cases = report["sku"], report["location_code"], report["damaged_cases"]
    found = {level: {"pending": [], "saved": []} for level in DUPLICATE_LEVELS}

    def level_of(other_cases):
        return "LIKELY" if other_cases == cases else "POSSIBLE"

    for other in sorted(list(pending_reports), key=lambda item: item["report_id"]):
        if (other["report_id"] == report["report_id"] or other["sku"] != sku
                or other["location_code"] != location_code):
            continue
        same_reporter = other["reported_by_role"] == report["reported_by_role"]
        if same_reporter or _is_close(cases, other["damaged_cases"]):
            found[level_of(other["damaged_cases"])]["pending"].append(
                (other["report_id"], other["damaged_cases"], same_reporter))
    # logged_at is local time as text, "YYYY-MM-DD HH:MM:SS", so it compares in time order.
    since = (now or datetime.now()) - timedelta(hours=config.DUPLICATE_WINDOW_HOURS)
    saved = run_query("SELECT damage_id, damaged_cases FROM damage_log "
                      "WHERE sku = ? AND location_code = ? AND logged_at >= ? ORDER BY damage_id",
                      (sku, location_code, since.strftime("%Y-%m-%d %H:%M:%S")))
    for damage_id, saved_cases in saved:
        if _is_close(cases, saved_cases):
            found[level_of(saved_cases)]["saved"].append((damage_id, saved_cases))
    return {level: matches for level, matches in found.items()
            if matches["pending"] or matches["saved"]}

def duplicate_panel_text(found):
    """Short text for the Pending panel: one part per level, IDs only. None if nothing was found."""
    parts = []
    for level, matches in found.items():
        groups = [label + ", ".join(str(match[0]) for match in matches[source])
                  for source, label in (("pending", "ID "), ("saved", "saved ID "))
                  if matches[source]]
        parts.append(f"{level} DUPLICATE: " + ", ".join(groups))
    return " | ".join(parts) or None

def duplicate_chat_text(report, found):
    """Text for the chat reply (added by the code, the model does not get it): one sentence per
    level with IDs and quantities, then one about withdrawing if the reporter has other pending
    reports there. None if nothing was found. No reason or other username."""
    sentences = []
    own_ids = []
    for level, matches in found.items():
        groups = [name + ", ".join(f"ID {match[0]} ({match[1]} cases)" for match in matches[source])
                  for source, name in (("pending", "pending report "), ("saved", "saved entry "))
                  if matches[source]]
        sentences.append(f"{level} DUPLICATE: " + ", ".join(groups) + ".")
        own_ids += [report_id for report_id, _, same_reporter in matches["pending"] if same_reporter]
    if own_ids:
        ids = ", ".join(str(report_id) for report_id in sorted(own_ids + [report["report_id"]]))
        sentences.append(f"If one of the same reporter's pending reports (ID {ids}) corrects "
                         f"another, withdraw the older one.")
    return " ".join(sentences) or None

def duplicate_warning(report, now=None):
    """The chat text about possible duplicates, or None. A warning only: nothing is blocked."""
    return duplicate_chat_text(report, find_duplicates(report, now))

def pending_summary():
    """Text of the Pending panel. The warnings are computed on every call."""
    reports = list(pending_reports)  # a copy: a withdrawal must not shift the loop
    if not reports:
        return "No pending reports."
    lines = []
    for report in reports:
        line = (f"ID {report['report_id']} | {report['sku']} | {report['location_code']} | "
                f"{report['damaged_cases']} cases | {report['damage_reason']} | "
                f"{report['reported_by_role']}")
        warning = stock_warning(report["sku"], report["location_code"])
        if warning:
            line += f" | WARNING: {warning}"
        duplicate = duplicate_panel_text(find_duplicates(report))
        if duplicate:
            line += f" | {duplicate}"
        lines.append(line)
    return "\n".join(lines)

def validate_damage(sku, location_code, damaged_cases):
    if not sku_exists(sku):
        return "Unknown SKU, nothing was written."
    if not location_exists(location_code):
        return "Unknown location. Please check the location code, nothing was written."
    if damaged_cases <= 0:
        return "Damaged cases must be positive. nothing was written."
    return None

def create_damage_report(sku, location_code, damaged_cases, damage_reason, reported_by,
                         on_created=None):
    """Validate a damage report and add it to the pending queue. Not a model tool:
    reported_by always comes from the code (the logged-in username), never from the model.
    on_created(report) is called only when a new report is added (not for a duplicate)."""
    if reported_by is None or str(reported_by).strip() == "":
        return {"status": "rejected",
                "reason": "No logged-in user, so no report can be prepared."}
    values = {"sku": sku, "location_code": location_code, "damaged_cases": damaged_cases,
              "damage_reason": damage_reason}
    missing = [name for name, value in values.items()
               if value is None or str(value).strip() == ""]
    if missing:
        return {"status": "rejected",
                "reason": "Missing values: " + ", ".join(missing) + ". Ask the user for them."}
    error = validate_damage(sku, location_code, damaged_cases)
    if error:
        return {"status": "rejected", "reason": error}
    else:
        report = {
            "status": "pending_approval",
            "sku": sku.upper(),
            "location_code": location_code.upper(),
            "damaged_cases": damaged_cases,
            "damage_reason": damage_reason,
            "reported_by_role": reported_by
        }
        with _lock:
            # A copy: approve/reject remove reports without this lock, which would shift the loop.
            for queued in list(pending_reports):
                # The ID is not part of the comparison: the queued report has one, the new one not yet.
                if {key: value for key, value in queued.items() if key != "report_id"} == report:
                    return queued
            report["report_id"] = next(_report_ids)
            pending_reports.append(report)
        if on_created is not None:
            on_created(report)
        return report


def find_report(report_id):
    """The pending report with this ID, or None."""
    for report in list(pending_reports):
        if report["report_id"] == report_id:
            return report
    return None


def remove_report(report_id):
    """Remove the pending report with this ID. True if there was one."""
    with _lock:
        for index, report in enumerate(pending_reports):
            if report["report_id"] == report_id:
                pending_reports.pop(index)
                return True
    return False


def make_damage_tool(username, on_report=None):
    """Return the prepare_damage_report tool for one logged-in user.
    The model sees only the four parameters below; the reporter is always `username`.
    on_report(data) gets a copy of the waiting report for the code (the model gets neither the ID
    nor the warnings): first as soon as it is queued, then again with "warning" and
    "duplicate_warning" if there are any, so a failing warning cannot hide the report."""

    def prepare_damage_report(sku: str | None = None, location_code: str | None = None,
                              damaged_cases: int | None = None,
                              damage_reason: str | None = None) -> dict:
        """Prepare a damage report for a product. This tool does NOT save anything to the database.
        Use this tool only when the user reports damaged goods.
        Pass only values the user explicitly stated in this conversation and leave out the others;
        never guess. The tool itself reports which values are missing.
        Never use placeholders such as "unknown", "N/A" or "damaged".
        The reporter is filled in automatically from the logged-in user.
        Args:
            sku: Product identifier exactly as the user stated it. Leave out if the user did not state it.
            location_code: Warehouse location exactly as the user stated it (letter-number-number). Leave out if the user did not state it.
            damaged_cases: Number of damaged outer cases (cartons), a positive whole number. Leave out if the user did not state it.
            damage_reason: Short description of what happened, in the user's words. Leave out if the user did not state it.

        Returns:
            A dictionary with a "status" field:
            - "pending_approval": the report is valid but NOT saved yet. A human must approve it
              separately. Tell the user that the report is waiting for approval, never that it is saved.
              The app shows the report ID and any warnings below your reply: never state or guess them.
            - "rejected": no report was prepared, because a value is missing, the SKU or the location
              code is unknown, or the number of cases is not positive. The "reason" field explains why;
              pass it on to the user and ask them for the missing or corrected information.
        """
        print("prepare_damage_report TOOL CALLED:", sku, location_code, damaged_cases)

        def log_created(report):
            audit.log_event(username, "report_created", "success", target=report["sku"],
                            details=f"location={report['location_code']}; "
                                    f"cases={report['damaged_cases']}; "
                                    f"reporter={report['reported_by_role']}")

        result = create_damage_report(sku, location_code, damaged_cases, damage_reason, username,
                                      on_created=log_created)
        if result["status"] != "pending_approval":
            return result
        # Copies only: the queued report must not change (duplicate check).
        if on_report is not None:
            on_report(dict(result))
            warnings = {"warning": stock_warning(result["sku"], result["location_code"]),
                        "duplicate_warning": duplicate_warning(result)}
            on_report({**result, **{key: text for key, text in warnings.items() if text}})
        return {key: value for key, value in result.items() if key != "report_id"}

    return prepare_damage_report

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