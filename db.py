import sqlite3

def run_query(sql, params=()):
    conn = sqlite3.connect("kestrelvale_warehouse.db")
    local_cur = conn.cursor()
    local_cur.execute(sql, params)
    result = local_cur.fetchall()
    conn.close()
    return result

def sku_exists(sku):
    sku = sku.upper()
    rows = run_query("SELECT COUNT(*) FROM products WHERE sku = ?", (sku,))
    return rows[0][0] > 0

## SQL Write

def insert_damage(logged_at, sku, location_code, damaged_cases, damage_reason, reported_by_role):
    conn = sqlite3.connect("kestrelvale_warehouse.db")
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO damage_log (logged_at, sku, location_code, damaged_cases, damage_reason, reported_by_role) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (logged_at, sku, location_code, damaged_cases, damage_reason, reported_by_role)
    )
    conn.commit()
    conn.close()