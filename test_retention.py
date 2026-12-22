import contextlib
import getpass
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone

import dotenv

import audit
import auth
import backup
import db
import retention
from retention import RetentionError

NOW = datetime(2027, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
SECOND = timedelta(seconds=1)
GARBAGE = b"this is not an sqlite database " * 100

temp_dir = tempfile.mkdtemp(prefix="kv retention test ")  # space in the name on purpose
live_dir = os.path.join(temp_dir, "live data")
os.mkdir(live_dir)
original_paths = (db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH, retention.CHAT_LOG_PATH)
db.DB_PATH = os.path.join(live_dir, "warehouse.db")
auth.USERS_DB_PATH = os.path.join(live_dir, "users.db")
audit.AUDIT_DB_PATH = os.path.join(live_dir, "audit.db")
retention.CHAT_LOG_PATH = os.path.join(live_dir, "chat_log.jsonl")
repo_before = sorted(name for name in os.listdir(backup.REPO_DIR) if name != "__pycache__")


def local_naive(moment):
    """A timestamp the way bot.py writes it: local time, no time zone."""
    return moment.astimezone().replace(tzinfo=None).isoformat()


def chat_line(moment, text="vége", ending=b"\r\n"):
    entry = {"timestamp": local_naive(moment), "username": "alice",
             "user_query": f"kérdés {text}", "assistant_response": f"válasz {text}"}
    return json.dumps(entry, ensure_ascii=False).encode("utf-8") + ending


def read_bytes(path):
    with open(path, "rb") as file:
        return file.read()


def write_bytes(path, data):
    with open(path, "wb") as file:
        file.write(data)


def make_live():
    """Fresh small databases (backup.py needs all three) and no chat log."""
    for path in (db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH, retention.CHAT_LOG_PATH):
        if os.path.exists(path):
            os.remove(path)
    for path in (db.DB_PATH, auth.USERS_DB_PATH):
        with contextlib.closing(sqlite3.connect(path)) as conn:
            with conn:
                conn.execute("CREATE TABLE t (x INTEGER)")
                conn.execute("INSERT INTO t VALUES (1)")


def audit_rows():
    with contextlib.closing(sqlite3.connect(audit.AUDIT_DB_PATH)) as conn:
        return conn.execute(
            "SELECT timestamp_utc, username, action, outcome, details FROM audit_log ORDER BY id"
        ).fetchall()


def new_root(label):
    path = os.path.join(temp_dir, "root " + label)
    os.mkdir(path)
    return path


def env(root):
    return {backup.ENV_VAR: root}


def listing():
    return sorted(os.listdir(live_dir))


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


@contextlib.contextmanager
def failing_sql(keyword, message):
    """Every SQL statement that starts with keyword raises OperationalError(message); others run normally."""
    original_connect = sqlite3.connect

    class FailingConnection(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql.lstrip().upper().startswith(keyword):
                raise sqlite3.OperationalError(message)
            return super().execute(sql, *args)

    sqlite3.connect = lambda *args, **kwargs: original_connect(*args, factory=FailingConnection, **kwargs)
    try:
        yield
    finally:
        sqlite3.connect = original_connect


def run_main(module, root, *args):
    """module.main() with args, without the real .env and with YES typed. Returns (exit code, stdout, stderr)."""
    original_load_dotenv = dotenv.load_dotenv
    original_argv = sys.argv
    original_env = os.environ.get(backup.ENV_VAR)
    stdout, stderr = io.StringIO(), io.StringIO()
    dotenv.load_dotenv = lambda *args, **kwargs: False
    sys.argv = [module.__name__ + ".py", *args]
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
    # --- audit cutoff uses audit.py's exact text format ---
    assert retention.audit_cutoff(NOW) == "2026-06-01T12:00:00+00:00"
    assert retention.audit_cutoff(NOW) == audit._timestamp(NOW - timedelta(days=365))
    print("test audit cutoff format OK")

    # --- chat: old line deleted; boundary, new and invalid lines kept byte for byte ---
    make_live()
    cutoff = retention.chat_cutoff(NOW)
    old = chat_line(cutoff - SECOND, "régi")
    boundary = chat_line(cutoff, "határ")
    new = chat_line(NOW - timedelta(days=1), "új")
    not_json = "nem JSON sor, vége\r\n".encode("utf-8")
    no_timestamp = json.dumps({"username": "bob", "user_query": "vége"}, ensure_ascii=False).encode("utf-8") + b"\r\n"
    bad_utf8 = b"\xff\xfe broken bytes\r\n"
    last_without_ending = chat_line(NOW, "utolsó", ending=b"")
    write_bytes(retention.CHAT_LOG_PATH,
                old + boundary + not_json + new + no_timestamp + bad_utf8 + last_without_ending)
    assert retention.scan_chat_log(cutoff)[:2] == (1, 3)
    assert retention.delete_old_chat_lines(cutoff) == (1, 3)
    assert read_bytes(retention.CHAT_LOG_PATH) == (
        boundary + not_json + new + no_timestamp + bad_utf8 + last_without_ending)
    assert [name for name in listing() if name.endswith(".tmp")] == []
    print("test chat lines: old deleted, others kept byte for byte (\\r\\n, UTF-8) OK")

    # --- chat: missing file -> 0, nothing created ---
    os.remove(retention.CHAT_LOG_PATH)
    assert retention.delete_old_chat_lines(cutoff) == (0, 0)
    assert not os.path.exists(retention.CHAT_LOG_PATH)
    print("test missing chat log gives 0 and creates nothing OK")

    # --- full run: backup first, old audit rows deleted, VACUUM, retention row ---
    make_live()
    root = new_root("run")
    audit_cut = NOW - timedelta(days=365)
    for index in range(300):  # enough old rows that deleting them frees pages
        audit.log_event("old", "login", "failure", details="x" * 200, now=audit_cut - SECOND * (index + 1))
    audit.log_event("edge", "login", "success", now=audit_cut)
    audit.log_event("recent", "login", "success", now=NOW - timedelta(days=1))
    write_bytes(retention.CHAT_LOG_PATH, old + boundary + new)
    assert retention.count_due(NOW) == (300, 1, 0)
    result = retention.run_retention(now=NOW, environ=env(root))
    assert (result.audit_deleted, result.chat_deleted, result.chat_invalid_kept) == (300, 1, 0)
    assert result.backup_name in [folder.name for folder in backup.list_backups(root)]
    rows = audit_rows()
    assert [row[1] for row in rows] == ["edge", "recent", getpass.getuser()]
    assert rows[-1][2:] == ("retention", "success", "audit: 300 rows, chat: 1 lines")
    assert rows[-1][0] == audit._timestamp(NOW)
    with contextlib.closing(sqlite3.connect(audit.AUDIT_DB_PATH)) as conn:
        assert conn.execute("PRAGMA freelist_count").fetchone()[0] == 0
    assert read_bytes(retention.CHAT_LOG_PATH) == boundary + new
    backup_audit = os.path.join(root, result.backup_name, "audit.db")
    with contextlib.closing(sqlite3.connect(backup_audit)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 302
    print("test run: backup, old audit rows deleted, VACUUM, retention row OK")

    # --- failed backup: nothing is deleted ---
    make_live()
    audit.log_event("old", "login", "failure", now=audit_cut - SECOND)
    write_bytes(retention.CHAT_LOG_PATH, old + new)
    chat_before = read_bytes(retention.CHAT_LOG_PATH)
    audit_before = read_bytes(audit.AUDIT_DB_PATH)
    for environ in ({}, {backup.ENV_VAR: os.path.join(temp_dir, "not there")}):
        try:
            retention.run_retention(now=NOW, environ=environ)
            assert False, "retention must fail when the backup fails"
        except RetentionError as error:
            assert "nothing was deleted" in str(error)
    assert read_bytes(retention.CHAT_LOG_PATH) == chat_before
    assert read_bytes(audit.AUDIT_DB_PATH) == audit_before
    print("test failed backup deletes nothing OK")

    # --- an old backup cannot be deleted: retention still runs, main() prints the WARNING ---
    make_live()
    root = new_root("cleanup error")
    audit.log_event("recent", "login", "success", now=NOW)  # audit.db must exist for the backups
    old_backups = [datetime(2020, 1, 1, tzinfo=timezone.utc) + SECOND * index for index in range(8)]
    for moment in old_backups:
        backup.run_backup(now=moment, environ=env(root), retention=False)
    stuck, other = (backup.backup_name(moment) for moment in old_backups[:2])
    audit.log_event("old", "login", "failure", now=audit_cut - SECOND)
    write_bytes(retention.CHAT_LOG_PATH, old + new)
    with undeletable(stuck):
        result = retention.run_retention(now=NOW, environ=env(root))
    assert [name for name, _ in result.backup_cleanup_errors] == [stuck]
    assert (result.audit_deleted, result.chat_deleted) == (1, 1)
    assert [row[1] for row in audit_rows()] == ["recent", getpass.getuser()]
    assert read_bytes(retention.CHAT_LOG_PATH) == new
    left = [folder.name for folder in backup.list_backups(root)]
    assert stuck in left and other not in left and result.backup_name in left

    root = new_root("cleanup error main")  # main() uses the real time
    for moment in old_backups:
        backup.run_backup(now=moment, environ=env(root), retention=False)
    real_now = datetime.now(timezone.utc)
    audit.log_event("old", "login", "failure", now=real_now - timedelta(days=400))
    recent_line = chat_line(real_now)
    write_bytes(retention.CHAT_LOG_PATH, chat_line(real_now - timedelta(days=40)) + recent_line)
    with undeletable(stuck):
        code, out, err = run_main(retention, root)
    assert code == 0, (code, out, err)
    assert "Deleted: 1 audit rows, 1 chat log lines" in out
    assert err.startswith(f"WARNING: old backup {stuck} could not be deleted: ")
    assert len(err.splitlines()) == 1 and "FAILED" not in out + err
    assert "old" not in [row[1] for row in audit_rows()]
    assert read_bytes(retention.CHAT_LOG_PATH) == recent_line
    print("test undeletable old backup does not stop retention, main prints WARNING OK")

    # --- only the VACUUM fails: the run finishes as incomplete, --compact then removes the data ---
    make_live()
    root = new_root("vacuum error")
    marker = "deleted-row-marker"
    real_now = datetime.now(timezone.utc)
    for index in range(3):
        audit.log_event("old", "login", "failure", details=f"{marker} {index} " + "x" * 100,
                        now=real_now - timedelta(days=400))
    audit.log_event("recent", "login", "success", now=real_now)
    recent_line = chat_line(real_now)
    write_bytes(retention.CHAT_LOG_PATH, chat_line(real_now - timedelta(days=40)) + recent_line)
    with failing_sql("VACUUM", "database or disk is full"):
        code, out, err = run_main(retention, root)
    assert code == 1, (code, out, err)
    assert "Deleted: 3 audit rows, 1 chat log lines" in out
    assert err.startswith("Retention INCOMPLETE: 3 audit rows were deleted. audit.db was not compacted")
    assert "database or disk is full" in err and "python retention.py --compact" in err
    assert "Stop the app" in err and "FAILED" not in err
    assert read_bytes(retention.CHAT_LOG_PATH) == recent_line
    rows = audit_rows()
    assert [row[1] for row in rows] == ["recent", getpass.getuser()]
    assert rows[-1][2:] == ("retention", "incomplete", "audit: 3 rows, chat: 1 lines, audit.db not compacted")
    with contextlib.closing(sqlite3.connect(audit.AUDIT_DB_PATH)) as conn:
        assert conn.execute("PRAGMA freelist_count").fetchone()[0] == 0  # so it cannot be the condition
    assert marker.encode() in read_bytes(audit.AUDIT_DB_PATH)  # the deleted text is still in the file
    print("test failed VACUUM: chat log done, incomplete row, exit 1, text still in the file OK")

    backups_before = sorted(os.listdir(root))
    code, out, err = run_main(retention, root, "--compact")
    assert (code, out, err) == (0, f"Compacted: {audit.AUDIT_DB_PATH}\n", "")  # no question
    assert marker.encode() not in read_bytes(audit.AUDIT_DB_PATH)
    after = audit_rows()
    assert after[:-1] == rows  # only the new row was added
    assert after[-1][1:] == (getpass.getuser(), "retention", "compacted", None)
    assert read_bytes(retention.CHAT_LOG_PATH) == recent_line and sorted(os.listdir(root)) == backups_before
    print("test --compact removes the deleted text and writes a compacted row OK")

    with failing_sql("VACUUM", "database is locked"):
        code, out, err = run_main(retention, root, "--compact")
    assert code == 1 and out == "" and "database is locked" in err, (code, out, err)
    assert audit_rows() == after  # no row for a failed --compact
    print("test failing --compact: message, exit 1, no audit row OK")

    # --- --compact without audit.db: exit 1, no file created ---
    os.remove(audit.AUDIT_DB_PATH)
    before = listing()
    code, out, err = run_main(retention, root, "--compact")
    assert code == 1 and out == "" and "not found" in err, (code, out, err)
    assert listing() == before
    print("test --compact without audit.db creates nothing OK")

    # --- the DELETE fails: audit rows and chat lines stay ---
    make_live()
    audit.log_event("old", "login", "failure", now=audit_cut - SECOND)
    rows = audit_rows()
    write_bytes(retention.CHAT_LOG_PATH, old + new)
    for message, expected in (("database is locked", RetentionError), ("disk I/O error", sqlite3.OperationalError)):
        root = new_root("delete error " + expected.__name__)
        with failing_sql("DELETE", message):
            try:
                retention.run_retention(now=NOW, environ=env(root))
                assert False, "retention must fail when the DELETE fails"
            except expected:
                pass
        assert audit_rows() == rows
        assert read_bytes(retention.CHAT_LOG_PATH) == old + new
    print("test failed DELETE keeps the audit rows and the chat log OK")

    # --- VACUUM and the chat log both fail: the error also says what to do about audit.db ---
    root = new_root("vacuum and chat error")
    original_replace = os.replace

    def failing_replace(src, dest):
        raise PermissionError("simulated: chat log in use")

    os.replace = failing_replace
    try:
        with failing_sql("VACUUM", "database is locked"):
            try:
                retention.run_retention(now=NOW, environ=env(root))
                assert False, "retention must fail when the chat log cannot be replaced"
            except RetentionError as error:
                assert "already deleted (1)" in str(error) and "not compacted" in str(error)
                assert "python retention.py --compact" in str(error)
    finally:
        os.replace = original_replace
    print("test failed VACUUM and chat log: error names --compact OK")

    # --- check_status: nothing at the limits, all three one second later ---
    make_live()
    root = new_root("check")
    chat_limit = NOW - timedelta(days=30 + 7)
    audit_limit = NOW - timedelta(days=365 + 7)
    backup_limit = NOW - timedelta(days=7)
    write_bytes(retention.CHAT_LOG_PATH, chat_line(chat_limit) + chat_line(NOW) + not_json)
    audit.log_event("edge", "login", "success", now=audit_limit)
    audit.log_event("recent", "login", "success", now=NOW)
    os.mkdir(os.path.join(root, backup.backup_name(backup_limit)))
    newer_incomplete = os.path.join(root, backup.backup_name(NOW))
    os.mkdir(newer_incomplete)  # an incomplete backup does not count as a backup
    write_bytes(os.path.join(newer_incomplete, backup.INCOMPLETE_FILE), b"test")
    before = listing()
    assert retention.check_status(now=NOW, environ=env(root)) == []
    warnings = retention.check_status(now=NOW + SECOND, environ=env(root))
    assert len(warnings) == 3, warnings
    assert warnings[0].startswith("chat log has entries older than 37 days")
    assert warnings[1].startswith("audit log has rows older than 372 days")
    assert warnings[2].startswith("newest backup is older than 7 days")
    assert listing() == before
    print("test check_status: nothing at the limits, three reminders one second later OK")

    # --- check_status: backup folder not set, or no backup yet ---
    assert any("is not set" in w for w in retention.check_status(now=NOW, environ={}))
    assert any(w.startswith("no backup yet")
               for w in retention.check_status(now=NOW, environ=env(new_root("empty"))))
    print("test check_status backup reminders OK")

    # --- check_status: missing audit.db vs unreadable audit.db ---
    os.remove(audit.AUDIT_DB_PATH)
    before = listing()
    warnings = retention.check_status(now=NOW, environ=env(root))
    assert "audit.db not found yet (no logins so far)" in warnings
    assert not any(w.startswith("could not check") for w in warnings)
    assert listing() == before
    write_bytes(audit.AUDIT_DB_PATH, GARBAGE)
    before = listing()
    warnings = retention.check_status(now=NOW, environ=env(root))
    assert any(w.startswith("could not check audit: ") for w in warnings), warnings
    assert "audit.db not found yet (no logins so far)" not in warnings
    assert read_bytes(audit.AUDIT_DB_PATH) == GARBAGE
    assert listing() == before
    print("test check_status: missing and unreadable audit.db, no exception, no file created OK")

    # --- the chat log name in bot.py matches (text check, bot is not imported) ---
    with open(os.path.join(backup.REPO_DIR, "bot.py"), encoding="utf-8") as file:
        bot_source = file.read()
    assert re.findall(r'open\(\s*"([^"]+\.jsonl)"', bot_source) == [original_paths[3]]
    print("test bot.py chat log name matches CHAT_LOG_PATH OK")

    # --- main(["--check"]) prints reminders and returns 0; unknown argument returns 1 ---
    original_load_dotenv = dotenv.load_dotenv
    original_env = os.environ.get(backup.ENV_VAR)
    dotenv.load_dotenv = lambda *args, **kwargs: False  # never load the real .env in tests
    os.environ[backup.ENV_VAR] = root
    output = io.StringIO()
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            assert retention.main(["--check"]) == 0
            assert retention.main(["--bogus"]) == 1
    finally:
        dotenv.load_dotenv = original_load_dotenv
        if original_env is None:
            del os.environ[backup.ENV_VAR]
        else:
            os.environ[backup.ENV_VAR] = original_env
    assert "WARNING: could not check audit: " in output.getvalue()
    assert read_bytes(audit.AUDIT_DB_PATH) == GARBAGE
    print("test main --check OK")

    # --- the repository folder is unchanged ---
    assert sorted(name for name in os.listdir(backup.REPO_DIR) if name != "__pycache__") == repo_before
    print("test nothing created in the repository folder OK")
finally:
    db.DB_PATH, auth.USERS_DB_PATH, audit.AUDIT_DB_PATH, retention.CHAT_LOG_PATH = original_paths
    shutil.rmtree(temp_dir)

print("All retention tests passed.")
