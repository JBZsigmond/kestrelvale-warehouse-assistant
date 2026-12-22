import hashlib
import hmac
import os
import sqlite3
from datetime import datetime

USERS_DB_PATH = "users.db"
ALLOWED_ROLES = ("staff", "supervisor")

# scrypt parameters (about 16 MB memory per hash)
SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
KEY_BYTES = 64


def _connect(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users ("
        "username TEXT PRIMARY KEY, "
        "password_hash TEXT NOT NULL, "
        "role TEXT NOT NULL, "
        "created_at TEXT NOT NULL)"
    )
    return conn


def _scrypt(password, salt, n, r, p):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=KEY_BYTES)


def hash_password(password):
    """Return 'scrypt$n$r$p$salt_hex$key_hex'. The salt is stored inside the hash."""
    salt = os.urandom(SALT_BYTES)
    key = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${key.hex()}"


def check_password(password, stored_hash):
    try:
        scheme, n, r, p, salt_hex, key_hex = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        key = _scrypt(password, bytes.fromhex(salt_hex), int(n), int(r), int(p))
        stored_key = bytes.fromhex(key_hex)
    except (ValueError, TypeError, OverflowError):
        return False
    return hmac.compare_digest(key, stored_key)


# Used for unknown usernames, so that the answer takes about as long as for a real user.
_DUMMY_HASH = hash_password(os.urandom(16).hex())


def create_user(username, password, role, db_path=USERS_DB_PATH):
    """Create a user. Raises ValueError for invalid input or an existing username."""
    username = (username or "").strip()
    if not username:
        raise ValueError("Username must not be empty.")
    if not password:
        raise ValueError("Password must not be empty.")
    if role not in ALLOWED_ROLES:
        raise ValueError("Role must be one of: " + ", ".join(ALLOWED_ROLES) + ".")
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO users (username, password_hash, role, created_at) VALUES (?, ?, ?, ?)",
                (username, hash_password(password), role,
                 datetime.now().isoformat(timespec="seconds")),
            )
    except sqlite3.IntegrityError:
        raise ValueError("User already exists, nothing was changed.") from None
    finally:
        conn.close()


def verify_login(username, password, db_path=USERS_DB_PATH):
    """True only for an existing user with the right password. No error details."""
    if not username or not password:
        return False
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        check_password(password, _DUMMY_HASH)
        return False
    return check_password(password, row[0])


def get_role(username, db_path=USERS_DB_PATH):
    """The stored role of a user, or None for an unknown or empty username."""
    if not username:
        return None
    conn = _connect(db_path)
    try:
        row = conn.execute(
            "SELECT role FROM users WHERE username = ?", (username,)
        ).fetchone()
    finally:
        conn.close()
    return row[0] if row else None


def count_users(db_path=USERS_DB_PATH):
    conn = _connect(db_path)
    try:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    finally:
        conn.close()


def username_from_request(request):
    """The logged-in username from a gr.Request, or None if there is none."""
    if request is None:
        return None
    username = getattr(request, "username", None)
    if not isinstance(username, str) or not username.strip():
        return None
    return username
