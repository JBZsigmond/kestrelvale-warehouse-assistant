from tools import (
    find_product, check_stock, check_order, check_order_items, check_shipment,
    check_shipment_items, check_low_stock, check_stock_by_category
)

result = find_product("basmati")
matches = result["matches"]
assert len(matches) == 1
print("test 1 OK")

first = matches[0]
assert first["sku"] == "KV-A-0002"
print("test 2 OK")

result = find_product("rice")
matches = result["matches"]
assert len(matches) == 2
print("test 3 OK")

second = matches[1]
assert second["product_name"] == "Basmati Rice (12 x 1kg)"
print("test 4 OK")

stock = check_stock("KV-A-0001")
assert type(stock["stock"]) == int
print("test 5 OK")

result = check_stock("kv-a-0001") 
assert result["found"] == True 
print("test 6 OK")

print(check_order("ord-2026-0001"))
print(check_order("ORD-2026-9999"))

order1 = check_order("ORD-2026-0001")
order2 = check_order("ORD-2026-9999")
order3 = check_order("ord-2026-0001")
assert order1["found"] == True
print("test 7 OK")

assert type(order1["status"]) == str
print("test 8 OK")

assert order2["found"] == False
print("test 9 OK")

assert order3["found"] == True
print("test 10 OK")

assert order3["order_reference"] == "ORD-2026-0001"
print("test 11 OK")

print((check_order_items("ORD-2026-0001")), ("\n"))
print(len(check_order_items("ORD-2026-0001")), ("\n"))

order4 = check_order_items("ord-2026-0001")
assert order4["found"] == True
print("test 12 OK")

assert len(order4["items"]) == 2
print("test 13 OK")

assert type(order4["items"][0]["quantity_cases"]) == int
print("test 14 OK")

from tools import run_query
print(run_query("SELECT COUNT(*) FROM order_lines WHERE order_id = 1"))

print((check_order_items("ORD-2026-9999")), ("\n"))

order5 = check_order_items("ord-2026-9999")
assert order5["found"]  == False
print("test 15 OK")

assert "items" not in order5 
print("test 16 OK")

shipment1 = check_shipment("received")
assert shipment1["found"] == True
print("test 17 OK")

print(run_query("SELECT COUNT(*) FROM inbound_shipments WHERE status = 'Received'"))
assert len(shipment1["shipments"]) == 9
print("test 18 OK")

shipment2 = check_shipment("Lost")
assert "error" in shipment2
print("test 19 OK")

assert "found" not in shipment2
print("test 20 OK")

shipment3 = check_shipment_items("po-2026-0001")
print(run_query(("SELECT COUNT(*) FROM shipment_lines WHERE shipment_id = 1")))
assert len(shipment3["items"]) == 3
print("test 21 OK")

assert shipment3["found"] == True
print("test 22 OK")

print(type(shipment3["items"][0]["received_cases"]))
assert type(shipment3["items"][0]["received_cases"]) == int
print("test 23 OK")

shipment4 = check_shipment_items("po-2026-9999")
assert shipment4["found"] == False
print("test 24 OK")

assert "items" not in shipment4
print("test 25 OK")

print(len(check_low_stock(100000)["items"]))
print(run_query("SELECT COUNT(*) FROM (SELECT sku FROM inventory GROUP BY sku)"))

assert check_low_stock(100000)["found"] == True
print("test 26 OK")

assert len(check_low_stock(100000)["items"]) == 60
print("test 27 OK")

assert check_low_stock(100000)["items"][0]["quantity_cases"] <= check_low_stock(100000)["items"][1]["quantity_cases"]
print("test 28 OK")

assert check_low_stock(1)["found"] == False
print("test 29 OK")

print(check_stock_by_category("beve"))

beverage = check_stock_by_category("Beverages")["items"][0]["quantity_cases"]
assert check_stock_by_category("Beverages")["found"] == True
assert check_stock_by_category("beve")["items"][0]["quantity_cases"] == beverage
print("test 30 OK")

assert check_stock_by_category("xyz")["found"] == False
print("test 31 OK")

assert len(check_stock_by_category("Beverages")["items"]) == 1
print("test 32 OK")

categories = run_query("SELECT COUNT(*) FROM (SELECT category_name FROM categories GROUP BY category_name)")
assert len(check_stock_by_category("")["items"]) == categories[0][0]
print("test 33 OK")

assert check_stock_by_category("")["items"][0]["quantity_cases"] >= check_stock_by_category("")["items"][1]["quantity_cases"]
print("test 34 OK")

result = check_stock_by_category("")
category_total = 0
for item in result["items"]:
    category_total += item["quantity_cases"]

total = run_query("SELECT SUM(quantity_cases) FROM inventory")[0][0]
assert category_total == total
print("test 35 OK")

category_test = check_stock_by_category("drinks")
assert category_test["found"] == False
print("test 36 OK")

assert "Beverages" in category_test["allowed_values"]
print("test 37 OK")

import sqlite3
TEST_SKU = "ZZ-TEST-0001"
conn = sqlite3.connect("kestrelvale_warehouse.db")
try:
    conn.execute(
        "INSERT INTO products (sku, product_name, category_code, supplier_id, unit, price_gbp) VALUES (?, ?, ?, ?, ?, ?)",
        (TEST_SKU, "Temp product without inventory", "A", 1, "case", 1.0))
    conn.commit()
    result = check_low_stock(1)
    assert result["found"] == True
    row = [item for item in result["items"] if item["sku"] == TEST_SKU]
    assert len(row) == 1
    assert row[0]["quantity_cases"] == 0
    assert len(check_low_stock(100000)["items"]) == 61
    print("test 38 OK")
finally:
    conn.execute("DELETE FROM products WHERE sku = ?", (TEST_SKU,))
    conn.commit()
    conn.close()