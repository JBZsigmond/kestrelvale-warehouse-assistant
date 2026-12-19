"""Restore the three SQLite databases from a backup folder made by backup.py.

Run by hand, with the app stopped: python restore.py <backup folder name>
Before anything is written, the current state is saved as a new backup, so a restore can be undone.
"""
import getpass
import os
import sqlite3
import sys
from collections import namedtuple

import audit
import backup
from backup import BackupError

RestoreResult = namedtuple("RestoreResult", "restored_from safety_backup safety_notes")


class RestoreError(Exception):
    pass


def check_backup_folder(name, environ=None):
    """The folder of a restorable backup, or RestoreError. Writes nothing."""
    root = backup.get_backup_root(environ)
    if not backup.is_backup_name(name):
        raise RestoreError(f"Not a backup folder name: {name!r} (expected e.g. 2026-12-19_121530).")
    folder = root / name
    if not folder.is_dir() or backup._is_link(folder):
        raise RestoreError(f"Backup folder not found: {folder}")
    if (folder / backup.INCOMPLETE_FILE).exists():
        raise RestoreError(f"{name} is an incomplete backup ({backup.INCOMPLETE_FILE}); it cannot be restored.")
    bad = [file_name for file_name in backup.source_paths()
           if not backup.integrity_ok(folder / file_name)]
    if bad:
        raise RestoreError(f"Backup {name} failed the integrity check: {', '.join(bad)}. Nothing was written.")
    return folder


def restore_backup(name, now=None, environ=None):
    """Check the backup, save the current state, then write the backup over the live files."""
    folder = check_backup_folder(name, environ)
    safety = backup.run_backup(now=now, environ=environ, retention=False, allow_incomplete=True)
    safety_name = safety.folder.name
    if safety.incomplete:
        undo = (f"The state from before is in {safety.folder} ({backup.INCOMPLETE_FILE}); "
                "it can only be copied back by hand.")
    else:
        undo = f"Restore the state from before with: python restore.py {safety_name}"
    try:
        for file_name, live in backup.source_paths().items():
            if os.path.exists(live) and not backup.integrity_ok(live):
                os.remove(live)  # damaged; its raw copy is in the safety backup
            backup.copy_db(folder / file_name, live)
    except (OSError, sqlite3.Error) as error:
        raise RestoreError(
            f"Restore stopped part way: {error}. The live files may be mixed. {undo}") from error
    bad = [file_name for file_name, live in backup.source_paths().items()
           if not backup.integrity_ok(live)]
    if bad:
        raise RestoreError(
            f"Restored files failed the integrity check: {', '.join(bad)}. {undo}")
    audit.log_event(getpass.getuser(), "restore", "success", target=name, details=safety_name)
    return RestoreResult(name, safety_name, safety.incomplete)


def main(argv=None):
    from dotenv import load_dotenv
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("Usage: python restore.py <backup folder name>, e.g. 2026-12-19_121530", file=sys.stderr)
        return 1
    load_dotenv()
    name = argv[0]
    try:
        check_backup_folder(name)
    except (BackupError, RestoreError) as error:
        print(f"Restore FAILED: {error}", file=sys.stderr)
        return 1
    print("Stop the app first. Check in PowerShell that no python process runs it: Get-Process python")
    print(f"This overwrites kestrelvale_warehouse.db, users.db and audit.db with backup {name}.")
    print("The current state is saved as a new backup first, so this can be undone.")
    print("Type YES to continue:")
    if input().strip() != "YES":
        print("Restore was aborted. Nothing was written.")
        return 1
    try:
        result = restore_backup(name)
    except (BackupError, RestoreError, OSError, sqlite3.Error) as error:
        print(f"Restore FAILED: {error}", file=sys.stderr)
        return 1
    print(f"Restored from: {result.restored_from}")
    print(f"State before the restore saved as: {result.safety_backup}")
    for note in result.safety_notes:
        print(f"  note: {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
