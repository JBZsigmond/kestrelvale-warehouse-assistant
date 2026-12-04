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