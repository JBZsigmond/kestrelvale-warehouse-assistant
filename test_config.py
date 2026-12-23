"""Tests for config.py. No API quota: bot and rag are never imported (their source is only read as text)."""
import ast
import glob
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone

import audit
import auth
import backup
import config

REPO_DIR = os.path.dirname(os.path.abspath(__file__))
T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def errors_with(**overrides):
    """config.validate() with some values temporarily replaced; the originals are always restored."""
    saved = {name: getattr(config, name) for name in overrides}
    try:
        for name, value in overrides.items():
            setattr(config, name, value)
        return config.validate()
    finally:
        for name, value in saved.items():
            setattr(config, name, value)


def assert_flagged(name, **overrides):
    errors = errors_with(**overrides)
    assert any(name in error for error in errors), (overrides, errors)


# --- the shipped settings are valid ---
assert config.validate() == []
print("test real config is valid OK")

# --- whole numbers greater than 0 ---
for name in config._POSITIVE_INTS:
    for bad in (0, -1, True, 2.5, "5", None):
        assert_flagged(name, **{name: bad})
print("test positive whole numbers: 0, -1, bool, float, text, None flagged OK")

# --- whole numbers 0 or more ---
for name in config._NON_NEGATIVE_INTS:
    assert errors_with(**{name: 0}) == []
    for bad in (-1, True, 1.5, None):
        assert_flagged(name, **{name: bad})
print("test OVERDUE_GRACE_DAYS and CHUNK_OVERLAP: 0 accepted, -1/bool/float/None flagged OK")

# --- non-empty texts ---
for name in config._TEXTS:
    for bad in ("", "   ", None, 5):
        assert_flagged(name, **{name: bad})
print("test model names and POLICY_PDF_PATH must be non-empty text OK")

# --- MIN_SCORE strictly between 0 and 1 ---
for bad in (0, 1, 1.5, -0.1, True, "0.5", None):
    assert_flagged("MIN_SCORE", MIN_SCORE=bad)
assert errors_with(MIN_SCORE=0.5) == []
print("test MIN_SCORE between 0 and 1 OK")

# --- CHUNK_OVERLAP smaller than CHUNK_SIZE ---
assert_flagged("CHUNK_OVERLAP", CHUNK_OVERLAP=500, CHUNK_SIZE=500)
assert_flagged("CHUNK_OVERLAP", CHUNK_OVERLAP=600, CHUNK_SIZE=500)
assert errors_with(CHUNK_OVERLAP=499, CHUNK_SIZE=500) == []
print("test CHUNK_OVERLAP < CHUNK_SIZE OK")

# --- RETRY_WAIT_SECONDS: MAX_ATTEMPTS - 1 values, each a number >= 0 ---
assert_flagged("RETRY_WAIT_SECONDS", RETRY_WAIT_SECONDS=[5])
assert_flagged("RETRY_WAIT_SECONDS", RETRY_WAIT_SECONDS=[5, 15, 30])
assert_flagged("RETRY_WAIT_SECONDS", MAX_ATTEMPTS=4)
assert_flagged("RETRY_WAIT_SECONDS", RETRY_WAIT_SECONDS=[5, -1])
assert_flagged("RETRY_WAIT_SECONDS", RETRY_WAIT_SECONDS=[5, True])
assert_flagged("RETRY_WAIT_SECONDS", RETRY_WAIT_SECONDS=[5, "15"])
assert_flagged("RETRY_WAIT_SECONDS", RETRY_WAIT_SECONDS="5, 15")
assert errors_with(MAX_ATTEMPTS=4, RETRY_WAIT_SECONDS=[5, 15, 0]) == []
assert errors_with(MAX_ATTEMPTS=1, RETRY_WAIT_SECONDS=[]) == []
print("test RETRY_WAIT_SECONDS length and values OK")

# --- session timeouts: whole numbers > 0, idle not longer than the absolute limit ---
for name in ("IDLE_TIMEOUT_MINUTES", "ABSOLUTE_TIMEOUT_HOURS"):
    assert name in config._POSITIVE_INTS
    for bad in (0, -5, True, False, "5", 1.5, None):
        assert_flagged(name, **{name: bad})
assert_flagged("IDLE_TIMEOUT_MINUTES", IDLE_TIMEOUT_MINUTES=721, ABSOLUTE_TIMEOUT_HOURS=12)
assert_flagged("IDLE_TIMEOUT_MINUTES", IDLE_TIMEOUT_MINUTES=61, ABSOLUTE_TIMEOUT_HOURS=1)
assert errors_with(IDLE_TIMEOUT_MINUTES=720, ABSOLUTE_TIMEOUT_HOURS=12) == []
assert errors_with(IDLE_TIMEOUT_MINUTES=1, ABSOLUTE_TIMEOUT_HOURS=1) == []
print("test IDLE_TIMEOUT_MINUTES and ABSOLUTE_TIMEOUT_HOURS rules OK")

# --- shutdown timeout: a whole number > 0 ---
assert "SHUTDOWN_TIMEOUT_SECONDS" in config._POSITIVE_INTS
for bad in (0, -1, True, False, 2.5, "10", None):
    assert_flagged("SHUTDOWN_TIMEOUT_SECONDS", SHUTDOWN_TIMEOUT_SECONDS=bad)
assert errors_with(SHUTDOWN_TIMEOUT_SECONDS=1) == []
print("test SHUTDOWN_TIMEOUT_SECONDS rules OK")

# --- BLOCK_OWN_REPORT_ACTIONS: a real bool only, on by default ---
assert config.BLOCK_OWN_REPORT_ACTIONS is True
assert "BLOCK_OWN_REPORT_ACTIONS" in config._ALL_SETTINGS
for good in (True, False):
    assert errors_with(BLOCK_OWN_REPORT_ACTIONS=good) == []
for bad in (0, 1, "False", "True", None):
    assert_flagged("BLOCK_OWN_REPORT_ACTIONS", BLOCK_OWN_REPORT_ACTIONS=bad)
print("test BLOCK_OWN_REPORT_ACTIONS must be True or False OK")

# --- duplicate warning: a window of whole hours > 0, a tolerance from 0 to 100 percent ---
assert config.DUPLICATE_WINDOW_HOURS == 24 and config.DUPLICATE_TOLERANCE_PERCENT == 10
assert "DUPLICATE_WINDOW_HOURS" in config._POSITIVE_INTS
for good in (0, 100):
    assert errors_with(DUPLICATE_TOLERANCE_PERCENT=good) == []
for bad in (-1, 101, True, 10.0, "10", None):
    assert_flagged("DUPLICATE_TOLERANCE_PERCENT", DUPLICATE_TOLERANCE_PERCENT=bad)
print("test duplicate warning settings rules OK")

assert config.validate() == []
print("test all values restored after the checks OK")

# --- a missing setting is reported, never raised ---
CHECKED_NAMES = [
    "MAX_FAILED_LOGINS", "LOCKOUT_WINDOW_MINUTES", "IDLE_TIMEOUT_MINUTES", "ABSOLUTE_TIMEOUT_HOURS",
    "KEEP_BACKUPS", "SHUTDOWN_TIMEOUT_SECONDS", "BLOCK_OWN_REPORT_ACTIONS",
    "DUPLICATE_WINDOW_HOURS", "DUPLICATE_TOLERANCE_PERCENT",
    "CHAT_RETENTION_DAYS", "AUDIT_RETENTION_DAYS", "OVERDUE_GRACE_DAYS", "BACKUP_REMINDER_DAYS",
    "CHAT_MODEL", "MAX_MESSAGES", "MAX_ATTEMPTS", "RETRY_WAIT_SECONDS",
    "POLICY_PDF_PATH", "EMBEDDING_MODEL", "CHUNK_SIZE", "CHUNK_OVERLAP", "TOP_K", "MIN_SCORE",
]
assert sorted(CHECKED_NAMES) == sorted(config._ALL_SETTINGS)
for name in CHECKED_NAMES:
    saved = getattr(config, name)
    delattr(config, name)
    try:
        errors = config.validate()  # must not raise
    finally:
        setattr(config, name, saved)
    assert f"{name} is missing from config.py" in errors, (name, errors)
assert config.validate() == []
print("test each missing setting is reported without an exception OK")

# --- source text checks (bot and rag are not imported) ---
forbidden_import = "from config " + "import"
for path in glob.glob(os.path.join(REPO_DIR, "*.py")):
    if os.path.basename(path) == "test_config.py":
        continue
    with open(path, encoding="utf-8") as file:
        assert forbidden_import not in file.read(), path
print("test no module uses 'from config import' OK")

for name in ("bot.py", "rag.py"):
    with open(os.path.join(REPO_DIR, name), encoding="utf-8") as file:
        source = file.read()
    for old in ('"gemini-3.5-flash-lite"', '"gemini-embedding-001"', "wait_times",
                "size, overlap = 500, 100"):
        assert old not in source, (name, old)
print("test bot.py and rag.py have no hard-coded settings left OK")

# --- app.py starts uvicorn with the shutdown limit (source only: importing app.py uses API quota) ---
with open(os.path.join(REPO_DIR, "app.py"), encoding="utf-8") as file:
    app_tree = ast.parse(file.read())
runs = [node for node in ast.walk(app_tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "uvicorn.run"]
assert len(runs) == 1
options = {keyword.arg: ast.unparse(keyword.value) for keyword in runs[0].keywords}
assert options.get("timeout_graceful_shutdown") == "config.SHUTDOWN_TIMEOUT_SECONDS", options
assert options.get("host") == "'127.0.0.1'", options
assert options.get("port") == "7860", options
assert "workers" not in options and "reload" not in options, options
assert None not in options, options  # no **kwargs that could add any of them
print("test app.py passes the shutdown limit to uvicorn, same host, port and one process OK")

# --- values are read at call time ---
temp_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
original_users_path = auth.USERS_DB_PATH
original_max_failed = config.MAX_FAILED_LOGINS
original_keep = config.KEEP_BACKUPS
audit.AUDIT_DB_PATH = os.path.join(temp_dir, "audit.db")
auth.USERS_DB_PATH = os.path.join(temp_dir, "users.db")
try:
    config.MAX_FAILED_LOGINS = 2
    for second in range(2):
        assert audit.audited_login("ghost", "wrong-test-pw", now=T0 + timedelta(seconds=second)) is False
        assert audit.list_events(limit=1)[0][4] == "failure"
    assert audit.audited_login("ghost", "wrong-test-pw", now=T0 + timedelta(seconds=2)) is False
    assert audit.list_events(limit=1)[0][4] == "locked"  # with the default 5 this would be "failure"
    print("test MAX_FAILED_LOGINS = 2 locks after 2 failures (read at call time) OK")

    config.KEEP_BACKUPS = 2
    root = os.path.join(temp_dir, "backups")
    os.mkdir(root)
    names = [backup.backup_name(T0 + timedelta(seconds=second)) for second in range(4)]
    for name in names:
        os.mkdir(os.path.join(root, name))
    deleted = backup.apply_retention(root)  # no keep argument: uses config.KEEP_BACKUPS
    assert deleted == names[:2]
    assert sorted(os.listdir(root)) == names[2:]
    print("test KEEP_BACKUPS = 2 keeps 2 backups (read at call time) OK")
finally:
    config.MAX_FAILED_LOGINS = original_max_failed
    config.KEEP_BACKUPS = original_keep
    audit.AUDIT_DB_PATH = original_audit_path
    auth.USERS_DB_PATH = original_users_path
    shutil.rmtree(temp_dir, ignore_errors=True)

assert config.validate() == []
print("All config tests passed.")
