import sqlite3

DB_PATH = "kestrelvale_warehouse.db"

def run_query(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    try:
        local_cur = conn.cursor()
        local_cur.execute(sql, params)
        return local_cur.fetchall()
    finally:
        conn.close()

def sku_exists(sku):
    sku = sku.upper()
    rows = run_query("SELECT COUNT(*) FROM products WHERE sku = ?", (sku,))
    return rows[0][0] > 0

def location_exists(location_code):
    location_code = location_code.upper()
    rows = run_query("SELECT COUNT(*) FROM locations WHERE location_code = ?", (location_code,))
    return rows[0][0] > 0

## SQL Write

def insert_damage(logged_at, sku, location_code, damaged_cases, damage_reason, reported_by_role):
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO damage_log (logged_at, sku, location_code, damaged_cases, damage_reason, reported_by_role) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (logged_at, sku, location_code, damaged_cases, damage_reason, reported_by_role)
        )
        conn.commit()
    finally:
        conn.close()

def get_damage(damage_id: int):
    """One saved damage entry as a tuple, or None if there is no such entry."""
    rows = run_query(
        "SELECT logged_at, sku, location_code, damaged_cases, damage_reason, reported_by_role "
        "FROM damage_log WHERE damage_id = ?", (damage_id,)
    )
    return rows[0] if rows else None


def delete_damage(damage_id: int) -> bool:
    connection = sqlite3.connect(DB_PATH)
    try:
        cursor = connection.execute(
            "DELETE FROM damage_log WHERE damage_id = ?", (damage_id,)
        )
        connection.commit()
        return cursor.rowcount > 0
    finally:
        connection.close()


def list_damage(limit: int = 20) -> list:
    connection = sqlite3.connect(DB_PATH)
    try:
        cursor = connection.execute(
            "SELECT damage_id, logged_at, sku, location_code, damaged_cases "
            "FROM damage_log ORDER BY damage_id DESC LIMIT ?", (limit,)
        )
        return cursor.fetchall()
    finally:
        connection.close()