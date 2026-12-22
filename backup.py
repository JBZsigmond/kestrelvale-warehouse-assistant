"""Backup of the three SQLite databases into a timestamped folder outside the repository.

Run by hand: python backup.py
The backup root comes from the KESTRELVALE_BACKUP_DIR environment variable (or .env).
Each file is copied with sqlite3's Connection.backup(), so a running app cannot leave a
half-written copy, and every copy must pass PRAGMA integrity_check.
"""
import contextlib
import os
import re
import shutil
import sqlite3
import sys
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

import audit
import auth
import config
import db

ENV_VAR = "KESTRELVALE_BACKUP_DIR"
TIMESTAMP_FORMAT = "%Y-%m-%d_%H%M%S"  # UTC, so names sort in time order all year
BACKUP_NAME_RE = re.compile(r"\d{4}-\d{2}-\d{2}_\d{6}")  # used with fullmatch
INCOMPLETE_FILE = "INCOMPLETE.txt"
REPO_DIR = Path(__file__).resolve().parent

BackupResult = namedtuple("BackupResult", "folder count deleted incomplete cleanup_errors")
# cleanup_errors: [(folder name, reason)] for old backups that could not be deleted


class BackupError(Exception):
    pass


def source_paths():
    """File name in the backup -> live path. Read at call time, so tests can point them elsewhere."""
    return {
        "kestrelvale_warehouse.db": db.DB_PATH,
        "users.db": auth.USERS_DB_PATH,
        "audit.db": audit.AUDIT_DB_PATH,
    }


def _resolve_now(now):
    return datetime.now(timezone.utc) if now is None else now


def backup_name(now=None):
    return _resolve_now(now).astimezone(timezone.utc).strftime(TIMESTAMP_FORMAT)


def is_backup_name(name):
    return BACKUP_NAME_RE.fullmatch(name) is not None


def _is_link(path):
    return path.is_symlink() or os.path.isjunction(path)


def get_backup_root(environ=None):
    """The backup root folder. Fails closed: no variable, no folder, or a folder inside the repository."""
    environ = os.environ if environ is None else environ
    value = (environ.get(ENV_VAR) or "").strip()
    if not value:
        raise BackupError(f"{ENV_VAR} is not set. Nothing was written.")
    root = Path(value).resolve()
    if not root.is_dir():
        raise BackupError(f"Backup folder does not exist: {root}. Nothing was written.")
    if root == REPO_DIR or REPO_DIR in root.parents:
        raise BackupError("The backup folder must be outside the repository. Nothing was written.")
    return root


def _connect_read_only(path):
    """Opens an existing file read-only; never creates it."""
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def integrity_ok(path):
    """True only if the file exists, is an SQLite database and integrity_check says exactly 'ok'."""
    if not os.path.isfile(path):
        return False
    try:
        with contextlib.closing(_connect_read_only(path)) as conn:
            return conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    except sqlite3.Error:
        return False


def copy_db(src, dest):
    """Copy src into dest with Connection.backup(). src is opened read-only."""
    with contextlib.closing(_connect_read_only(src)) as source:
        with contextlib.closing(sqlite3.connect(dest)) as target:
            source.backup(target)


def _remove_file(path):
    if os.path.exists(path):
        os.remove(path)


def create_backup(root, now=None, allow_incomplete=False):
    """Make one backup folder in root. Returns (folder, notes).

    Normal mode: every source must exist and every copy must pass integrity_check; on any
    failure only the folder made by this call is removed and BackupError is raised.
    allow_incomplete (used before a restore): a missing source is skipped and a copy that fails
    is replaced by a raw byte copy; these are listed in INCOMPLETE.txt (notes)."""
    root = Path(root)
    sources = source_paths()
    missing = [name for name, path in sources.items() if not os.path.isfile(path)]
    if missing and not allow_incomplete:
        raise BackupError("Source database missing: " + ", ".join(
            f"{name} ({sources[name]})" for name in missing) + ". Nothing was written.")

    folder = root / backup_name(now)
    try:
        folder.mkdir()
    except FileExistsError:
        raise BackupError(f"Backup folder already exists: {folder}. Nothing was overwritten.") from None

    notes = []
    try:
        for name, src in sources.items():
            dest = folder / name
            if name in missing:
                notes.append(f"{name}: missing, the live file {src} did not exist")
                continue
            try:
                copy_db(src, dest)
                ok = integrity_ok(dest)
            except sqlite3.Error:
                ok = False
            if ok:
                continue
            if not allow_incomplete:
                raise BackupError(f"Copy of {name} failed the integrity check.")
            _remove_file(dest)
            shutil.copy2(src, dest)
            notes.append(f"{name}: raw byte copy, the live file {src} is damaged")
        if notes:
            (folder / INCOMPLETE_FILE).write_text(
                "This backup is incomplete and cannot be restored with restore.py.\n"
                + "\n".join(notes) + "\n", encoding="utf-8")
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder, notes


def list_backups(root):
    """Backup folders in root (exact timestamp names, no links), oldest first."""
    return sorted(
        (entry for entry in Path(root).iterdir()
         if is_backup_name(entry.name) and entry.is_dir() and not _is_link(entry)),
        key=lambda entry: entry.name,
    )


def apply_retention(root, keep=None, errors=None):
    """Delete all but the newest `keep` backup folders (default: config.KEEP_BACKUPS, read at call time).
    Anything else in root is left alone. Returns the names of the deleted folders.
    errors: optional list; a folder that cannot be deleted is then added to it as (name, reason)
    and the others are still tried. Without it the OSError is raised."""
    if keep is None:
        keep = config.KEEP_BACKUPS
    backups = list_backups(root)
    old = backups[:-keep] if len(backups) > keep else []
    deleted = []
    for folder in old:
        try:
            shutil.rmtree(folder)
        except OSError as error:
            if errors is None:
                raise
            errors.append((folder.name, str(error)))
        else:
            deleted.append(folder.name)
    return deleted


def run_backup(now=None, environ=None, retention=True, allow_incomplete=False):
    """One full backup run. Retention runs only after a successful backup; an old folder
    that cannot be deleted does not make the run fail, it is listed in cleanup_errors."""
    root = get_backup_root(environ)
    folder, notes = create_backup(root, now=now, allow_incomplete=allow_incomplete)
    cleanup_errors = []
    deleted = apply_retention(root, errors=cleanup_errors) if retention else []
    return BackupResult(folder, len(list_backups(root)), deleted, notes, cleanup_errors)


def print_cleanup_warnings(cleanup_errors):
    for name, reason in cleanup_errors:
        print(f"WARNING: old backup {name} could not be deleted: {reason} "
              "(the next backup tries again)", file=sys.stderr)


def main():
    from dotenv import load_dotenv
    load_dotenv()
    try:
        result = run_backup()
    except (BackupError, OSError, sqlite3.Error) as error:
        print(f"Backup FAILED: {error}", file=sys.stderr)
        return 1
    print(f"Backup saved to: {result.folder}")
    print(f"Backups now kept: {result.count}")
    print("Deleted old backups: " + (", ".join(result.deleted) if result.deleted else "none"))
    print_cleanup_warnings(result.cleanup_errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
