import os
import shutil
import sqlite3
import tempfile
from types import SimpleNamespace

from auth import create_user, verify_login, count_users, username_from_request

TEST_PASSWORD = "test-only-pw-1"  # test value, not a real password

temp_dir = tempfile.mkdtemp()
db_path = os.path.join(temp_dir, "users.db")
try:
    assert count_users(db_path) == 0
    create_user("tester", TEST_PASSWORD, "staff", db_path=db_path)
    assert count_users(db_path) == 1
    print("create user OK")

    assert verify_login("tester", TEST_PASSWORD, db_path=db_path) is True
    print("test correct password OK")

    assert verify_login("tester", "wrong-pw", db_path=db_path) is False
    print("test wrong password OK")

    assert verify_login("nobody", TEST_PASSWORD, db_path=db_path) is False
    print("test unknown user OK")

    try:
        create_user("tester", "other-test-pw", "supervisor", db_path=db_path)
        raise AssertionError("existing user was created again")
    except ValueError:
        pass
    assert verify_login("tester", TEST_PASSWORD, db_path=db_path) is True
    assert verify_login("tester", "other-test-pw", db_path=db_path) is False
    print("test existing user not overwritten OK")

    conn = sqlite3.connect(db_path)
    stored_hash, role = conn.execute(
        "SELECT password_hash, role FROM users WHERE username = ?", ("tester",)
    ).fetchone()
    conn.close()
    assert stored_hash != TEST_PASSWORD
    assert TEST_PASSWORD not in stored_hash
    assert stored_hash.startswith("scrypt$")
    assert role == "staff"
    print("test stored hash is not the password OK")

    for bad_role in ("admin", "", None, "Staff"):
        try:
            create_user("role-test", TEST_PASSWORD, bad_role, db_path=db_path)
            raise AssertionError(f"role {bad_role!r} was accepted")
        except ValueError:
            pass
    assert verify_login("role-test", TEST_PASSWORD, db_path=db_path) is False
    create_user("boss", TEST_PASSWORD, "supervisor", db_path=db_path)
    print("test allowed roles OK")

    # --- damaged stored hash: login refused, no exception ---
    def set_hash(value):
        conn = sqlite3.connect(db_path)
        try:
            with conn:
                cursor = conn.execute(
                    "UPDATE users SET password_hash = ? WHERE username = ?", (value, "tester"))
            assert cursor.rowcount == 1
        finally:
            conn.close()

    scheme, n, r, p, salt_hex, key_hex = stored_hash.split("$")
    damaged_hashes = {
        "key_hex with a non-hex character": [scheme, n, r, p, salt_hex, "zz" + key_hex[2:]],
        "key_hex with odd length": [scheme, n, r, p, salt_hex, key_hex[:-1]],
        "key_hex empty": [scheme, n, r, p, salt_hex, ""],
        "salt_hex with a non-hex character": [scheme, n, r, p, "zz" + salt_hex[2:], key_hex],
        "missing field": [scheme, n, r, p, salt_hex],
        "n too large": [scheme, str(2 ** 70), r, p, salt_hex, key_hex],
    }
    for case, fields in damaged_hashes.items():
        set_hash("$".join(fields))
        assert verify_login("tester", TEST_PASSWORD, db_path=db_path) is False, case
    print("test damaged stored hash gives False OK")

    set_hash(stored_hash)
    assert verify_login("tester", TEST_PASSWORD, db_path=db_path) is True
    print("test restored hash works again OK")

    for bad_user, bad_pw in (("", TEST_PASSWORD), ("   ", TEST_PASSWORD), ("empty-pw", "")):
        try:
            create_user(bad_user, bad_pw, "staff", db_path=db_path)
            raise AssertionError("empty username or password was accepted")
        except ValueError:
            pass
    print("test empty username/password rejected OK")

    assert username_from_request(None) is None
    assert username_from_request(SimpleNamespace(username=None)) is None
    assert username_from_request(SimpleNamespace(username="")) is None
    assert username_from_request(SimpleNamespace()) is None
    assert username_from_request(SimpleNamespace(username="tester")) == "tester"
    print("test username_from_request OK")
finally:
    shutil.rmtree(temp_dir, ignore_errors=True)
