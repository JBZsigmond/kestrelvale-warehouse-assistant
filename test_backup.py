import contextlib
import getpass
import io
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import dotenv

import audit
import auth
import backup
import db
import restore
from backup import BackupError
from restore import RestoreError

BASE = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
GARBAGE = b"this is not an sqlite database " * 100
WAREHOUSE_ROWS = [(1, "KV-A-0001", 10), (2, "KV-B-0002", 20), (3, "KV-C-0003", 30)]
USER_ROWS = [("alice", "staff"), ("bob", "supervisor")]
AUDIT_SQL = "SELECT username, action, outcome, target, details FROM audit_log ORDER BY id"
AUDIT_ROWS = [("alice", "login", "success", None, None), ("bob", "approve", "denied", "7", "test")]


def at(seconds):
    return BASE + timedelta(seconds=seconds)


temp_dir = tempfile.mkdtemp(prefix="kv backup test ")  # space in the name on purpose
live_dir = os.path.join(temp_dir, "live data")
os.mkdir(live_dir)
original_paths = (db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH)
db.DB_PATH = os.path.join(live_dir, "warehouse.db")
auth.USERS_DB_PATH = os.path.join(live_dir, "users.db")
audit.AUDIT_DB_PATH = os.path.join(live_dir, "audit.db")
repo_before = sorted(name for name in os.listdir(backup.REPO_DIR) if name != "__pycache__")


def rows(path, sql):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        return conn.execute(sql).fetchall()


def execute(path, sql, params=()):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        with conn:
            conn.execute(sql, params)


def make_live():
    """Fresh live databases with the known test rows."""
    for path in (db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH):
        if os.path.exists(path):
            os.remove(path)
    with contextlib.closing(sqlite3.connect(db.DB_PATH)) as conn:
        with conn:
            conn.execute("CREATE TABLE stock (id INTEGER PRIMARY KEY, sku TEXT, cases INTEGER)")
            conn.executemany("INSERT INTO stock VALUES (?, ?, ?)", WAREHOUSE_ROWS)
    with contextlib.closing(sqlite3.connect(auth.USERS_DB_PATH)) as conn:
        with conn:
            conn.execute("CREATE TABLE users (username TEXT PRIMARY KEY, role TEXT)")
            conn.executemany("INSERT INTO users VALUES (?, ?)", USER_ROWS)
    for index, (username, action, outcome, target, details) in enumerate(AUDIT_ROWS):
        audit.log_event(username, action, outcome, target=target, details=details, now=at(-100 + index))


def check_known(folder=None):
    """The three databases (live, or the copies in folder) hold exactly the known rows."""
    if folder is None:
        paths = (db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH)
    else:
        paths = tuple(os.path.join(folder, name) for name in backup.source_paths())
    assert rows(paths[0], "SELECT * FROM stock ORDER BY id") == WAREHOUSE_ROWS
    assert rows(paths[1], "SELECT * FROM users ORDER BY username") == USER_ROWS
    assert rows(paths[2], AUDIT_SQL) == AUDIT_ROWS


def live_bytes():
    result = {}
    for path in (db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH):
        if os.path.exists(path):
            with open(path, "rb") as file:
                result[path] = file.read()
        else:
            result[path] = None
    return result


def new_root(label):
    path = os.path.join(temp_dir, "root " + label)
    os.mkdir(path)
    return path


def env(root):
    return {backup.ENV_VAR: root}


def names(root):
    return [folder.name for folder in backup.list_backups(root)]


OLD_TIME = datetime(2020, 1, 1, tzinfo=timezone.utc)  # main() uses the real time; no clash


def run_main_with_failing_second_restore_copy(root, name):
    """restore.main([name]) with YES typed, where the 2nd copy INTO a live file raises OSError.
    Copies into the safety backup are not counted. Returns (exit code, printed text)."""
    original_copy_db = backup.copy_db
    original_load_dotenv = dotenv.load_dotenv
    original_env = os.environ.get(backup.ENV_VAR)
    live_writes = []

    def failing_copy_db(src, dest):
        if Path(dest).resolve().parent == Path(live_dir).resolve():
            live_writes.append(dest)
            if len(live_writes) == 2:
                raise OSError("simulated failure on the 2nd live file")
        original_copy_db(src, dest)

    output = io.StringIO()
    backup.copy_db = failing_copy_db
    dotenv.load_dotenv = lambda *args, **kwargs: False  # never load the real .env in tests
    restore.input = lambda *args: "YES"
    os.environ[backup.ENV_VAR] = root
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = restore.main([name])
    finally:
        backup.copy_db = original_copy_db
        dotenv.load_dotenv = original_load_dotenv
        del restore.input
        if original_env is None:
            del os.environ[backup.ENV_VAR]
        else:
            os.environ[backup.ENV_VAR] = original_env
    assert len(live_writes) == 2, live_writes
    return code, output.getvalue()


@contextlib.contextmanager
def undeletable(name):
    """shutil.rmtree removes one file of the backup folder `name`, then raises PermissionError
    (as with a file in use). Other folders are deleted normally."""
    original_rmtree = shutil.rmtree

    def failing_rmtree(path, *args, **kwargs):
        if os.path.basename(path) == name:
            os.remove(os.path.join(path, "users.db"))
            raise PermissionError(f"simulated: {name} is in use")
        return original_rmtree(path, *args, **kwargs)

    shutil.rmtree = failing_rmtree
    try:
        yield
    finally:
        shutil.rmtree = original_rmtree


def run_main(module, root):
    """module.main() without the real .env and with YES typed. Returns (exit code, stdout, stderr)."""
    original_load_dotenv = dotenv.load_dotenv
    original_argv = sys.argv
    original_env = os.environ.get(backup.ENV_VAR)
    stdout, stderr = io.StringIO(), io.StringIO()
    dotenv.load_dotenv = lambda *args, **kwargs: False
    sys.argv = [module.__name__ + ".py"]
    module.input = lambda *args: "YES"
    os.environ[backup.ENV_VAR] = root
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = module.main()
    finally:
        dotenv.load_dotenv = original_load_dotenv
        sys.argv = original_argv
        del module.input
        if original_env is None:
            del os.environ[backup.ENV_VAR]
        else:
            os.environ[backup.ENV_VAR] = original_env
    return code, stdout.getvalue(), stderr.getvalue()


try:
    # --- successful backup: 3 files with the known rows ---
    make_live()
    root = new_root("ok")
    result = backup.run_backup(now=at(0), environ=env(root))
    assert result.folder.name == "2026-12-19_120000"
    assert sorted(os.listdir(result.folder)) == ["audit.db", "kestrelvale_warehouse.db", "users.db"]
    check_known(result.folder)
    assert (result.count, result.deleted, result.incomplete) == (1, [], [])
    print("test successful backup OK")

    # --- retention: after the 8th backup 7 remain; other files and folders stay ---
    make_live()
    root = new_root("retention")
    open(os.path.join(root, "notes.txt"), "w").close()
    os.mkdir(os.path.join(root, "manual copy"))
    os.mkdir(os.path.join(root, "2026-01-01_000000_old"))
    for second in range(8):
        result = backup.run_backup(now=at(second), environ=env(root))
    assert result.deleted == [backup.backup_name(at(0))]
    assert result.count == 7
    assert names(root) == [backup.backup_name(at(second)) for second in range(1, 8)]
    for other in ("notes.txt", "manual copy", "2026-01-01_000000_old"):
        assert os.path.exists(os.path.join(root, other))
    print("test retention keeps 7 and leaves other entries OK")

    # --- an old backup cannot be deleted: the backup is good, the other old one is deleted ---
    make_live()
    root = new_root("cleanup error")
    for second in range(8):
        backup.run_backup(now=at(second), environ=env(root), retention=False)
    stuck, other = backup.backup_name(at(0)), backup.backup_name(at(1))
    with undeletable(stuck):
        result = backup.run_backup(now=at(8), environ=env(root))
    check_known(result.folder)
    assert result.deleted == [other]
    assert [name for name, _ in result.cleanup_errors] == [stuck]
    assert "is in use" in result.cleanup_errors[0][1]
    assert names(root) == [stuck] + [backup.backup_name(at(second)) for second in range(2, 9)]
    assert result.count == 8
    print("test undeletable old backup is reported, the others are deleted OK")

    # --- the next backup deletes the folder that stayed ---
    result = backup.run_backup(now=at(9), environ=env(root))
    assert result.deleted == [stuck, backup.backup_name(at(2))]
    assert (result.cleanup_errors, result.count) == ([], 7)
    print("test next backup deletes the leftover folder OK")

    # --- main(): cleanup error -> exit 0 and WARNING; real backup error -> exit 1, nothing deleted ---
    make_live()
    root = new_root("cleanup error main")
    old_names = [backup.backup_name(OLD_TIME + timedelta(seconds=second)) for second in range(8)]
    for second in range(8):
        backup.run_backup(now=OLD_TIME + timedelta(seconds=second), environ=env(root), retention=False)
    saved_audit_path = audit.AUDIT_DB_PATH
    audit.AUDIT_DB_PATH = os.path.join(live_dir, "does not exist.db")
    try:
        code, out, err = run_main(backup, root)
    finally:
        audit.AUDIT_DB_PATH = saved_audit_path
    assert code == 1 and err.startswith("Backup FAILED: "), (code, out, err)
    assert names(root) == old_names
    with undeletable(old_names[0]):
        code, out, err = run_main(backup, root)
    assert code == 0, (code, out, err)
    assert "Backup saved to: " in out and f"Deleted old backups: {old_names[1]}\n" in out
    assert err.startswith(f"WARNING: old backup {old_names[0]} could not be deleted: ")
    assert len(err.splitlines()) == 1
    assert "FAILED" not in out + err
    print("test main: cleanup error is a warning (exit 0), backup error is FAILED (exit 1) OK")

    # --- missing source: run fails, old backups untouched, no new folder ---
    make_live()
    root = new_root("missing source")
    for second in range(8):
        backup.run_backup(now=at(second), environ=env(root), retention=False)
    before = sorted(os.listdir(root))
    saved_audit_path = audit.AUDIT_DB_PATH
    audit.AUDIT_DB_PATH = os.path.join(live_dir, "does not exist.db")
    try:
        try:
            backup.run_backup(now=at(100), environ=env(root))
            assert False, "backup with a missing source must fail"
        except BackupError as error:
            assert "missing" in str(error)
        assert not os.path.exists(audit.AUDIT_DB_PATH)
    finally:
        audit.AUDIT_DB_PATH = saved_audit_path
    assert sorted(os.listdir(root)) == before
    print("test missing source fails and deletes nothing OK")

    # --- missing or bad KESTRELVALE_BACKUP_DIR: error, nothing created ---
    root = new_root("no env")
    not_there = os.path.join(temp_dir, "not there")
    for environ in ({}, {backup.ENV_VAR: "   "}, {backup.ENV_VAR: not_there},
                    {backup.ENV_VAR: str(backup.REPO_DIR)}):
        try:
            backup.run_backup(now=at(0), environ=environ)
            assert False, f"backup must fail for {environ}"
        except BackupError:
            pass
    assert os.listdir(root) == [] and not os.path.exists(not_there)
    print("test missing backup dir fails closed OK")

    # --- same timestamp: error, existing backup not overwritten ---
    make_live()
    root = new_root("same time")
    first = backup.run_backup(now=at(0), environ=env(root))
    execute(db.DB_PATH, "INSERT INTO stock VALUES (?, ?, ?)", (99, "KV-X-9999", 1))
    try:
        backup.run_backup(now=at(0), environ=env(root))
        assert False, "a second backup with the same timestamp must fail"
    except BackupError as error:
        assert "already exists" in str(error)
    check_known(first.folder)
    assert names(root) == [first.folder.name]
    print("test same timestamp does not overwrite OK")

    # --- restore: known state comes back, safety backup and audit row exist ---
    make_live()
    root = new_root("restore")
    good = backup.run_backup(now=at(0), environ=env(root))
    execute(db.DB_PATH, "INSERT INTO stock VALUES (?, ?, ?)", (99, "KV-X-9999", 1))
    execute(auth.USERS_DB_PATH, "DELETE FROM users WHERE username = ?", ("alice",))
    audit.log_event("mallory", "login", "failure", now=at(5))
    result = restore.restore_backup(good.folder.name, now=at(10), environ=env(root))
    assert rows(db.DB_PATH, "SELECT * FROM stock ORDER BY id") == WAREHOUSE_ROWS
    assert rows(auth.USERS_DB_PATH, "SELECT * FROM users ORDER BY username") == USER_ROWS
    audit_rows = rows(audit.AUDIT_DB_PATH, AUDIT_SQL)
    assert audit_rows[:-1] == AUDIT_ROWS
    assert audit_rows[-1] == (getpass.getuser(), "restore", "success",
                              good.folder.name, backup.backup_name(at(10)))
    assert result.safety_backup == backup.backup_name(at(10)) and result.safety_notes == []
    safety = os.path.join(root, result.safety_backup)
    assert not os.path.exists(os.path.join(safety, backup.INCOMPLETE_FILE))
    assert (99, "KV-X-9999", 1) in rows(os.path.join(safety, "kestrelvale_warehouse.db"),
                                        "SELECT * FROM stock")
    assert names(root) == [good.folder.name, result.safety_backup]
    print("test restore brings back the known state, makes a safety backup and an audit row OK")

    # --- damaged backup file: restore writes nothing ---
    make_live()
    root = new_root("damaged")
    good = backup.run_backup(now=at(0), environ=env(root))
    with open(os.path.join(good.folder, "users.db"), "wb") as file:
        file.write(GARBAGE)
    execute(db.DB_PATH, "INSERT INTO stock VALUES (?, ?, ?)", (99, "KV-X-9999", 1))
    before = live_bytes()
    for name in (good.folder.name, "..", r"..\root ok\2026-12-19_120000", "2026-12-19_235959"):
        try:
            restore.restore_backup(name, now=at(10), environ=env(root))
            assert False, f"restore of {name!r} must fail"
        except RestoreError:
            pass
    assert live_bytes() == before
    assert names(root) == [good.folder.name]
    print("test damaged or invalid backup: restore writes nothing OK")

    # --- 1B: missing and damaged live files; safety backup gets INCOMPLETE.txt ---
    make_live()
    root = new_root("incomplete")
    good = backup.run_backup(now=at(0), environ=env(root))
    os.remove(audit.AUDIT_DB_PATH)
    with open(auth.USERS_DB_PATH, "wb") as file:
        file.write(GARBAGE)
    result = restore.restore_backup(good.folder.name, now=at(10), environ=env(root))
    assert rows(db.DB_PATH, "SELECT * FROM stock ORDER BY id") == WAREHOUSE_ROWS
    assert rows(auth.USERS_DB_PATH, "SELECT * FROM users ORDER BY username") == USER_ROWS
    assert rows(audit.AUDIT_DB_PATH, AUDIT_SQL)[:-1] == AUDIT_ROWS
    safety = os.path.join(root, result.safety_backup)
    assert len(result.safety_notes) == 2
    with open(os.path.join(safety, backup.INCOMPLETE_FILE), encoding="utf-8") as file:
        incomplete_text = file.read()
    assert "audit.db: missing" in incomplete_text and "users.db: raw byte copy" in incomplete_text
    assert not os.path.exists(os.path.join(safety, "audit.db"))
    with open(os.path.join(safety, "users.db"), "rb") as file:
        assert file.read() == GARBAGE
    print("test restore with missing/damaged live files writes INCOMPLETE.txt OK")

    # --- a backup with INCOMPLETE.txt cannot be restored: nothing is written ---
    before = live_bytes()
    backups_before = names(root)
    try:
        restore.restore_backup(result.safety_backup, now=at(20), environ=env(root))
        assert False, "restore of an incomplete backup must fail"
    except RestoreError as error:
        assert backup.INCOMPLETE_FILE in str(error)
    assert live_bytes() == before
    assert names(root) == backups_before
    print("test incomplete backup: restore writes nothing OK")

    # --- restore stops part way, full safety backup: message names restore.py ---
    make_live()
    root = new_root("partial full")
    good = backup.run_backup(now=OLD_TIME, environ=env(root))
    execute(db.DB_PATH, "INSERT INTO stock VALUES (?, ?, ?)", (99, "KV-X-9999", 1))
    code, text = run_main_with_failing_second_restore_copy(root, good.folder.name)
    assert code == 1, text
    safety_names = [name for name in names(root) if name != good.folder.name]
    assert len(safety_names) == 1
    safety = os.path.join(root, safety_names[0])
    assert not os.path.exists(os.path.join(safety, backup.INCOMPLETE_FILE))
    assert "Restore stopped part way" in text
    assert f"python restore.py {safety_names[0]}" in text
    assert "copied back by hand" not in text
    print("test partial restore with a full safety backup suggests restore.py (exit 1) OK")

    # --- restore stops part way, INCOMPLETE safety backup: message says copy by hand ---
    make_live()
    root = new_root("partial incomplete")
    good = backup.run_backup(now=OLD_TIME, environ=env(root))
    os.remove(audit.AUDIT_DB_PATH)
    code, text = run_main_with_failing_second_restore_copy(root, good.folder.name)
    assert code == 1, text
    safety_names = [name for name in names(root) if name != good.folder.name]
    assert len(safety_names) == 1
    safety = os.path.join(root, safety_names[0])
    assert os.path.exists(os.path.join(safety, backup.INCOMPLETE_FILE))
    assert "Restore stopped part way" in text
    assert "copied back by hand" in text and safety in text
    assert "python restore.py" not in text
    print("test partial restore with an incomplete safety backup suggests copying by hand (exit 1) OK")

    # --- the repository folder is unchanged ---
    assert sorted(name for name in os.listdir(backup.REPO_DIR) if name != "__pycache__") == repo_before
    print("test nothing created in the repository folder OK")
finally:
    db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH = original_paths
    shutil.rmtree(temp_dir)

print("All backup tests passed.")
