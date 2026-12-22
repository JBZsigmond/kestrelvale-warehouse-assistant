"""Log retention: deletes old chat log lines and audit rows, and reminds about overdue work.

Run by hand, with the app stopped:
    python retention.py           shows what would be deleted, asks YES, backs up, then deletes
    python retention.py --check   only prints reminders; deletes and writes nothing
"""
import contextlib
import getpass
import json
import os
import sqlite3
import sys
import tempfile
from collections import namedtuple
from datetime import datetime, timedelta, timezone

import audit
import backup
import config
from backup import BackupError

# Retention periods and reminder limits are in config.py (read at call time).
CHAT_LOG_PATH = "chat_log.jsonl"  # must match bot.py; read at call time, so tests can point it elsewhere

RetentionResult = namedtuple("RetentionResult", "backup_name audit_deleted chat_deleted chat_invalid_kept "
                                                "backup_cleanup_errors")


class RetentionError(Exception):
    pass


def _resolve_now(now):
    return datetime.now(timezone.utc) if now is None else now


def chat_cutoff(now=None):
    """Chat lines older than this are deleted."""
    return _resolve_now(now) - timedelta(days=config.CHAT_RETENTION_DAYS)


def audit_cutoff(now=None):
    """Audit rows older than this are deleted. Text in audit.py's format, since rows are compared as text."""
    return audit._timestamp(_resolve_now(now) - timedelta(days=config.AUDIT_RETENTION_DAYS))


# --- chat log ---------------------------------------------------------------
# The file is handled in binary mode: lines are split at b"\n" only, and kept lines are written
# back as the exact same bytes (\r\n endings, UTF-8 text, even undecodable bytes stay unchanged).

def _parse_chat_time(line):
    """The line's timestamp as an aware datetime, or None if the line cannot be used.
    bot.py writes local time without a time zone, so a naive timestamp is read as local time."""
    try:
        entry = json.loads(line.decode("utf-8"))
        moment = datetime.fromisoformat(entry["timestamp"])
        return moment.astimezone() if moment.tzinfo is None else moment
    except (UnicodeDecodeError, ValueError, TypeError, KeyError, OverflowError, OSError):
        return None


def _read_chat_lines():
    """The chat log's lines as bytes, or None if the file does not exist."""
    if not os.path.exists(CHAT_LOG_PATH):
        return None
    with open(CHAT_LOG_PATH, "rb") as file:
        return file.readlines()


def scan_chat_log(cutoff):
    """(lines older than cutoff, lines without a usable timestamp, oldest usable time or None). Read-only."""
    lines = _read_chat_lines() or []
    old = invalid = 0
    oldest = None
    for line in lines:
        moment = _parse_chat_time(line)
        if moment is None:
            invalid += 1
            continue
        if moment < cutoff:
            old += 1
        if oldest is None or moment < oldest:
            oldest = moment
    return old, invalid, oldest


def delete_old_chat_lines(cutoff):
    """Remove lines older than cutoff; keep everything else byte for byte. Returns (deleted, invalid kept).
    The new content goes to a temporary file in the same folder, then os.replace swaps it in."""
    lines = _read_chat_lines()
    if lines is None:
        return 0, 0
    kept = []
    deleted = invalid = 0
    for line in lines:
        moment = _parse_chat_time(line)
        if moment is None:
            invalid += 1
            kept.append(line)
        elif moment < cutoff:
            deleted += 1
        else:
            kept.append(line)
    if deleted == 0:
        return 0, invalid
    folder = os.path.dirname(os.path.abspath(CHAT_LOG_PATH))
    fd, temp_path = tempfile.mkstemp(dir=folder, prefix=".chat_log.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(b"".join(kept))
        os.replace(temp_path, CHAT_LOG_PATH)
    except PermissionError as error:
        raise RetentionError(f"{CHAT_LOG_PATH} is in use ({error}). Stop the app first.") from error
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
    return deleted, invalid


# --- audit log --------------------------------------------------------------

def _count_old_audit_rows(cutoff_text):
    if not os.path.isfile(audit.AUDIT_DB_PATH):
        return 0
    with contextlib.closing(backup._connect_read_only(audit.AUDIT_DB_PATH)) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM audit_log WHERE timestamp_utc < ?", (cutoff_text,)
        ).fetchone()[0]


def delete_old_audit_rows(cutoff_text):
    """DELETE rows older than cutoff_text, then VACUUM so the deleted data leaves the file. Returns the count."""
    if not os.path.isfile(audit.AUDIT_DB_PATH):
        raise RetentionError(f"{audit.AUDIT_DB_PATH} not found. Nothing was deleted.")
    try:
        with contextlib.closing(sqlite3.connect(audit.AUDIT_DB_PATH)) as conn:
            with conn:
                deleted = conn.execute(
                    "DELETE FROM audit_log WHERE timestamp_utc < ?", (cutoff_text,)
                ).rowcount
            conn.execute("VACUUM")
    except sqlite3.OperationalError as error:
        if "locked" in str(error) or "busy" in str(error):
            raise RetentionError(f"{audit.AUDIT_DB_PATH} is locked. Stop the app first.") from error
        raise
    return deleted


def count_due(now=None):
    """(audit rows, chat lines, chat lines without a usable timestamp) that a run would handle. Read-only."""
    now = _resolve_now(now)
    old_chat, invalid, _ = scan_chat_log(chat_cutoff(now))
    return _count_old_audit_rows(audit_cutoff(now)), old_chat, invalid


def run_retention(now=None, environ=None):
    """Back up, then delete old audit rows and chat lines, then log the run. Fails closed on a failed backup.
    An old backup folder that cannot be deleted is not a failed backup: see backup_cleanup_errors."""
    now = _resolve_now(now)
    try:
        saved = backup.run_backup(now=now, environ=environ)
    except (BackupError, OSError, sqlite3.Error) as error:
        raise RetentionError(f"Backup failed, nothing was deleted: {error}") from error
    audit_deleted = delete_old_audit_rows(audit_cutoff(now))
    try:
        chat_deleted, invalid = delete_old_chat_lines(chat_cutoff(now))
    except (RetentionError, OSError) as error:
        raise RetentionError(
            f"{error} Audit rows were already deleted ({audit_deleted}); "
            f"they are in backup {saved.folder.name}.") from error
    audit.log_event(getpass.getuser(), "retention", "success",
                    details=f"audit: {audit_deleted} rows, chat: {chat_deleted} lines", now=now)
    return RetentionResult(saved.folder.name, audit_deleted, chat_deleted, invalid, saved.cleanup_errors)


# --- reminders --------------------------------------------------------------

def check_status(now=None, environ=None):
    """Reminder texts; an empty list means nothing is due. Never raises (fail-open, it is only a
    reminder) and never writes or creates a file: audit.db is opened read-only."""
    now = _resolve_now(now)
    environ = os.environ if environ is None else environ
    warnings = []

    try:
        _, _, oldest = scan_chat_log(chat_cutoff(now))
        limit = config.CHAT_RETENTION_DAYS + config.OVERDUE_GRACE_DAYS
        if oldest is not None and oldest < now - timedelta(days=limit):
            warnings.append(f"chat log has entries older than {limit} days "
                            f"(oldest {oldest:%Y-%m-%d}); run: python retention.py")
    except Exception as error:
        warnings.append(f"could not check chat log: {error}")

    try:
        if not os.path.isfile(audit.AUDIT_DB_PATH):
            warnings.append("audit.db not found yet (no logins so far)")
        else:
            with contextlib.closing(backup._connect_read_only(audit.AUDIT_DB_PATH)) as conn:
                oldest_text = conn.execute("SELECT MIN(timestamp_utc) FROM audit_log").fetchone()[0]
            limit = config.AUDIT_RETENTION_DAYS + config.OVERDUE_GRACE_DAYS
            if oldest_text is not None and oldest_text < audit._timestamp(now - timedelta(days=limit)):
                warnings.append(f"audit log has rows older than {limit} days "
                                f"(oldest {oldest_text[:10]}); run: python retention.py")
    except Exception as error:
        warnings.append(f"could not check audit: {error}")

    try:
        if not (environ.get(backup.ENV_VAR) or "").strip():
            warnings.append(f"{backup.ENV_VAR} is not set, so no backups are made")
        else:
            try:
                root = backup.get_backup_root(environ)
            except BackupError as error:
                root = None
                warnings.append(f"backup folder not usable: {error}")
            if root is not None:
                complete = [folder for folder in backup.list_backups(root)
                            if not (folder / backup.INCOMPLETE_FILE).exists()]
                if not complete:
                    warnings.append("no backup yet; run: python backup.py")
                else:
                    newest = datetime.strptime(complete[-1].name, backup.TIMESTAMP_FORMAT)
                    newest = newest.replace(tzinfo=timezone.utc)
                    if newest < now - timedelta(days=config.BACKUP_REMINDER_DAYS):
                        warnings.append(f"newest backup is older than {config.BACKUP_REMINDER_DAYS} days "
                                        f"({complete[-1].name} UTC); run: python backup.py")
    except Exception as error:
        warnings.append(f"could not check backups: {error}")

    return warnings


def main(argv=None):
    from dotenv import load_dotenv
    argv = sys.argv[1:] if argv is None else argv
    load_dotenv()
    if argv == ["--check"]:
        warnings = check_status()
        for warning in warnings:
            print(f"WARNING: {warning}")
        if not warnings:
            print("nothing due")
        return 0
    if argv:
        print("Usage: python retention.py [--check]", file=sys.stderr)
        return 1

    now = _resolve_now(None)
    try:
        audit_rows, chat_lines, invalid = count_due(now)
    except (OSError, sqlite3.Error) as error:
        print(f"Retention FAILED: could not count old entries: {error}", file=sys.stderr)
        return 1
    print(f"Would delete: {audit_rows} audit rows older than {config.AUDIT_RETENTION_DAYS} days, "
          f"{chat_lines} chat log lines older than {config.CHAT_RETENTION_DAYS} days.")
    print(f"Chat log lines without a usable timestamp (kept): {invalid}")
    if audit_rows == 0 and chat_lines == 0:
        print("Nothing to delete.")
        return 0
    print("Stop the app first. Check in PowerShell that no python process runs it: Get-Process python")
    print("A backup of the databases is made first (the chat log is not part of backups).")
    print("Type YES to continue:")
    if input().strip() != "YES":
        print("Retention was aborted. Nothing was deleted.")
        return 1
    try:
        result = run_retention(now)
    except (RetentionError, OSError, sqlite3.Error) as error:
        print(f"Retention FAILED: {error}", file=sys.stderr)
        return 1
    print(f"Backup made: {result.backup_name}")
    print(f"Deleted: {result.audit_deleted} audit rows, {result.chat_deleted} chat log lines")
    print(f"Chat log lines without a usable timestamp (kept): {result.chat_invalid_kept}")
    backup.print_cleanup_warnings(result.backup_cleanup_errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
