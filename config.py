"""Settings that can be tuned per customer. Plain constants only.

Modules read them as config.NAME at call time (never import single names, no default arguments),
so a changed value takes effect everywhere. rag.py reads its values once at import, when it
chunks and embeds the policy document. app.py and bot.py refuse to start if validate() finds errors.
"""

# --- Login ---
MAX_FAILED_LOGINS = 5          # failed logins for one username that lock it; whole number > 0
LOCKOUT_WINDOW_MINUTES = 15    # minutes the failures are counted (and the lock lasts); > 0

# --- Sessions ---
IDLE_TIMEOUT_MINUTES = 5       # minutes without a user action (chat, button, page load) that end a session; > 0
ABSOLUTE_TIMEOUT_HOURS = 12    # hours after login that end a session even if it is in use; > 0
                               # IDLE_TIMEOUT_MINUTES must not be more than ABSOLUTE_TIMEOUT_HOURS * 60

# --- Damage reports ---
BLOCK_OWN_REPORT_ACTIONS = True  # a supervisor may not approve or delete their own report; True or False
DUPLICATE_WINDOW_HOURS = 24    # hours a saved entry is compared with a waiting report; whole number > 0
DUPLICATE_TOLERANCE_PERCENT = 10  # quantities this close (or 1 case apart) look like a duplicate; 0 to 100

# --- Server ---
SHUTDOWN_TIMEOUT_SECONDS = 10  # seconds app.py waits for open connections after Ctrl+C; whole number > 0

# --- Backup ---
KEEP_BACKUPS = 7               # newest backup folders kept after each backup; older ones are deleted; > 0

# --- Retention ---
CHAT_RETENTION_DAYS = 30       # days chat log lines are kept by retention.py; > 0
AUDIT_RETENTION_DAYS = 365     # days audit rows are kept; check legal/investigation needs first; > 0
OVERDUE_GRACE_DAYS = 7         # days after the limit before startup reminders appear; 0 = at once
BACKUP_REMINDER_DAYS = 7       # remind when the newest complete backup is older than this many days; > 0

# --- Chat model ---
CHAT_MODEL = "gemini-3.5-flash-lite"  # Gemini model for answers; must support tool calling
MAX_MESSAGES = 20              # chat history length in messages (question + answer = 2); > 0
MAX_ATTEMPTS = 3               # API tries on overload (429/5xx); RETRY_WAIT_SECONDS needs MAX_ATTEMPTS - 1 values
RETRY_WAIT_SECONDS = [5, 15]   # seconds to wait before the 2nd, 3rd, ... try; one value per retry, each >= 0

# --- RAG (policy document search) ---
POLICY_PDF_PATH = "kestrelvale_company_base.pdf"  # policy PDF embedded at startup (uses API quota)
EMBEDDING_MODEL = "gemini-embedding-001"  # changing it re-embeds everything; MIN_SCORE may need retuning
CHUNK_SIZE = 500               # characters per chunk; > 0
CHUNK_OVERLAP = 100            # characters shared by neighbouring chunks; >= 0 and < CHUNK_SIZE
TOP_K = 3                      # chunks returned per policy question; > 0
MIN_SCORE = 0.65               # cosine similarity below this means "not found"; between 0 and 1

_POSITIVE_INTS = ["MAX_FAILED_LOGINS", "LOCKOUT_WINDOW_MINUTES",
                  "IDLE_TIMEOUT_MINUTES", "ABSOLUTE_TIMEOUT_HOURS", "KEEP_BACKUPS",
                  "CHAT_RETENTION_DAYS", "AUDIT_RETENTION_DAYS", "BACKUP_REMINDER_DAYS",
                  "MAX_MESSAGES", "MAX_ATTEMPTS", "CHUNK_SIZE", "TOP_K", "SHUTDOWN_TIMEOUT_SECONDS",
                  "DUPLICATE_WINDOW_HOURS"]
_NON_NEGATIVE_INTS = ["OVERDUE_GRACE_DAYS", "CHUNK_OVERLAP"]
_TEXTS = ["CHAT_MODEL", "EMBEDDING_MODEL", "POLICY_PDF_PATH"]
_BOOLS = ["BLOCK_OWN_REPORT_ACTIONS"]
_OTHERS = ["MIN_SCORE", "RETRY_WAIT_SECONDS", "DUPLICATE_TOLERANCE_PERCENT"]
_ALL_SETTINGS = _POSITIVE_INTS + _NON_NEGATIVE_INTS + _TEXTS + _BOOLS + _OTHERS
_MISSING = object()  # marks a setting that is not defined (e.g. a misspelt name)


def _is_int(value):
    return type(value) is int  # bool is a subclass of int, so isinstance would accept True


def _is_number(value):
    return type(value) in (int, float)


def validate():
    """List of problems with the current settings; an empty list means all is well. Never raises."""
    module = globals()
    values = {name: module.get(name, _MISSING) for name in _ALL_SETTINGS}
    errors = [f"{name} is missing from config.py" for name in _ALL_SETTINGS
              if values[name] is _MISSING]
    present = {name for name in _ALL_SETTINGS if values[name] is not _MISSING}

    for name in _POSITIVE_INTS:
        if name in present and not (_is_int(values[name]) and values[name] > 0):
            errors.append(f"{name} must be a whole number greater than 0 (now {values[name]!r})")
    for name in _NON_NEGATIVE_INTS:
        if name in present and not (_is_int(values[name]) and values[name] >= 0):
            errors.append(f"{name} must be a whole number, 0 or more (now {values[name]!r})")
    for name in _TEXTS:
        if name in present and not (isinstance(values[name], str) and values[name].strip()):
            errors.append(f"{name} must be a non-empty text (now {values[name]!r})")
    for name in _BOOLS:
        if name in present and type(values[name]) is not bool:
            errors.append(f"{name} must be True or False (now {values[name]!r})")

    score = values["MIN_SCORE"]
    if "MIN_SCORE" in present and not (_is_number(score) and 0 < score < 1):
        errors.append(f"MIN_SCORE must be a number between 0 and 1 (now {score!r})")

    percent = values["DUPLICATE_TOLERANCE_PERCENT"]
    if "DUPLICATE_TOLERANCE_PERCENT" in present and not (_is_int(percent) and 0 <= percent <= 100):
        errors.append(f"DUPLICATE_TOLERANCE_PERCENT must be a whole number from 0 to 100 (now {percent!r})")

    # Checks that combine two settings run only when both are present and whole numbers.
    size, overlap = values["CHUNK_SIZE"], values["CHUNK_OVERLAP"]
    if _is_int(size) and _is_int(overlap) and overlap >= size:
        errors.append(f"CHUNK_OVERLAP ({overlap}) must be smaller than CHUNK_SIZE ({size})")

    idle, absolute = values["IDLE_TIMEOUT_MINUTES"], values["ABSOLUTE_TIMEOUT_HOURS"]
    if _is_int(idle) and _is_int(absolute) and idle > 0 and absolute > 0 and idle > absolute * 60:
        errors.append(f"IDLE_TIMEOUT_MINUTES ({idle}) must not be more than "
                      f"ABSOLUTE_TIMEOUT_HOURS * 60 ({absolute * 60})")

    waits, attempts = values["RETRY_WAIT_SECONDS"], values["MAX_ATTEMPTS"]
    if "RETRY_WAIT_SECONDS" in present:
        if not isinstance(waits, (list, tuple)):
            errors.append(f"RETRY_WAIT_SECONDS must be a list (now {waits!r})")
        else:
            if _is_int(attempts) and len(waits) != attempts - 1:
                errors.append(f"RETRY_WAIT_SECONDS needs MAX_ATTEMPTS - 1 = {attempts - 1} values "
                              f"(now {len(waits)})")
            if not all(_is_number(wait) and wait >= 0 for wait in waits):
                errors.append(f"every RETRY_WAIT_SECONDS value must be a number, 0 or more (now {waits!r})")
    return errors
