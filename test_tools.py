import ast
import sqlite3

import damage
import db
import fixtures
from fixtures import file_hash
from tools import (
    find_product, check_stock, check_order, check_order_items, check_shipment,
    check_shipment_items, check_low_stock, check_stock_by_category, check_available_stock
)

REAL_DB = "kestrelvale_warehouse.db"

real_db_before = file_hash(REAL_DB)
original_path, temp_dir = fixtures.setup_test_db()
try:
    result = find_product("basmati")
    matches = result["matches"]
    assert len(matches) == 1  # 1 Basmati product in fixtures.PRODUCTS
    print("test 1 OK")

    first = matches[0]
    assert first["sku"] == "KV-A-0002"  # Basmati Rice in fixtures.PRODUCTS
    print("test 2 OK")

    result = find_product("rice")
    matches = result["matches"]
    assert len(matches) == 2  # 2 rice products in fixtures.PRODUCTS
    print("test 3 OK")

    names = {match["product_name"] for match in matches}
    # the 2 rice products in fixtures.PRODUCTS, order not checked
    assert names == {"Long Grain White Rice (12 x 1kg)", "Basmati Rice (12 x 1kg)"}
    print("test 4 OK")

    stock = check_stock("KV-A-0001")
    assert type(stock["stock"]) == int
    assert stock["stock"] == 75  # 20 + 40 + 15 in fixtures.INVENTORY
    print("test 5 OK")

    result = check_stock("kv-a-0001")
    assert result["found"] == True
    print("test 6 OK")

    order1 = check_order("ORD-2026-0001")
    order2 = check_order("ORD-2026-9999")
    order3 = check_order("ord-2026-0001")
    assert order1["found"] == True  # ORD-2026-0001 in fixtures.ORDERS
    print("test 7 OK")

    assert type(order1["status"]) == str
    print("test 8 OK")

    assert order2["found"] == False  # ORD-2026-9999 not in fixtures.ORDERS
    print("test 9 OK")

    assert order3["found"] == True
    print("test 10 OK")

    assert order3["order_reference"] == "ORD-2026-0001"
    print("test 11 OK")

    order4 = check_order_items("ord-2026-0001")
    assert order4["found"] == True
    print("test 12 OK")

    assert len(order4["items"]) == 2  # 2 lines of order 1 in fixtures.ORDER_LINES
    print("test 13 OK")

    assert type(order4["items"][0]["quantity_cases"]) == int
    print("test 14 OK")

    order5 = check_order_items("ord-2026-9999")
    assert order5["found"] == False
    print("test 15 OK")

    assert "items" not in order5
    print("test 16 OK")

    shipment1 = check_shipment("received")
    assert shipment1["found"] == True
    print("test 17 OK")

    assert len(shipment1["shipments"]) == 2  # PO-2026-0001 and 0002 are Received in fixtures.SHIPMENTS
    print("test 18 OK")

    shipment2 = check_shipment("Lost")
    assert "error" in shipment2
    print("test 19 OK")

    assert "found" not in shipment2
    print("test 20 OK")

    shipment3 = check_shipment_items("po-2026-0001")
    assert len(shipment3["items"]) == 3  # 3 lines of shipment 1 in fixtures.SHIPMENT_LINES
    print("test 21 OK")

    assert shipment3["found"] == True
    print("test 22 OK")

    assert type(shipment3["items"][0]["received_cases"]) == int
    print("test 23 OK")

    shipment4 = check_shipment_items("po-2026-9999")
    assert shipment4["found"] == False
    print("test 24 OK")

    assert "items" not in shipment4
    print("test 25 OK")

    assert check_low_stock(100000)["found"] == True
    print("test 26 OK")

    assert len(check_low_stock(100000)["items"]) == 6  # 6 products in fixtures.PRODUCTS
    print("test 27 OK")

    # product totals in fixtures.INVENTORY, ascending: E-0001, A-0003, C-0002, A-0002, A-0001, C-0001
    quantities = [item["quantity_cases"] for item in check_low_stock(100000)["items"]]
    assert quantities == [5, 12, 18, 30, 75, 85]
    print("test 28 OK")

    assert check_low_stock(1)["found"] == False  # lowest product total is 5 (KV-E-0001)
    print("test 29 OK")

    assert check_stock_by_category("Beverages")["found"] == True
    assert check_stock_by_category("Beverages")["items"][0]["quantity_cases"] == 103  # 25 + 60 + 18 (KV-C-*)
    assert check_stock_by_category("beve")["items"][0]["quantity_cases"] == 103  # same category, partial name
    print("test 30 OK")

    assert check_stock_by_category("xyz")["found"] == False
    print("test 31 OK")

    assert len(check_stock_by_category("Beverages")["items"]) == 1  # only 1 name contains "Beverages"
    print("test 32 OK")

    assert len(check_stock_by_category("")["items"]) == 3  # 3 categories in fixtures.CATEGORIES, all stocked
    print("test 33 OK")

    # category totals: Pantry Staples 117, Beverages 103, Household Essentials 5
    totals = [item["quantity_cases"] for item in check_stock_by_category("")["items"]]
    assert totals == [117, 103, 5]
    print("test 34 OK")

    result = check_stock_by_category("")
    category_total = 0
    for item in result["items"]:
        category_total += item["quantity_cases"]
    assert category_total == 225  # 117 + 103 + 5, sum of fixtures.INVENTORY
    print("test 35 OK")

    category_test = check_stock_by_category("drinks")
    assert category_test["found"] == False
    print("test 36 OK")

    assert "Beverages" in category_test["allowed_values"]
    print("test 37 OK")

    TEST_SKU = "ZZ-TEST-0001"
    conn = sqlite3.connect(db.DB_PATH)  # the temporary fixture database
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
        assert len(check_low_stock(100000)["items"]) == 7  # 6 fixture products + TEST_SKU
        print("test 38 OK")

        # two categories without stock: one has a product but no inventory row, one has no product
        NO_INVENTORY = "Test Category No Inventory"
        NO_PRODUCT = "Test Category No Product"
        conn.executemany(
            "INSERT INTO categories (category_code, category_name, description) VALUES (?, ?, ?)",
            [("Y", NO_PRODUCT, "test"), ("Z", NO_INVENTORY, "test")])
        conn.execute(
            "INSERT INTO products (sku, product_name, category_code, supplier_id, unit, price_gbp) VALUES (?, ?, ?, ?, ?, ?)",
            ("ZZ-TEST-0002", "Temp product in a category without stock", "Z", 1, "case", 1.0))
        conn.commit()

        for name in (NO_INVENTORY, NO_PRODUCT):
            result = check_stock_by_category(name)
            assert result["found"] == True, result
            assert result["items"] == [{"category_name": name, "quantity_cases": 0}], result
        print("test 40 OK")

        # descending by stock, equal stock by name
        items = check_stock_by_category("")["items"]
        assert [(item["category_name"], item["quantity_cases"]) for item in items] == [
            ("Pantry Staples", 117), ("Beverages", 103), ("Household Essentials", 5),
            (NO_INVENTORY, 0), (NO_PRODUCT, 0)], items
        print("test 41 OK")

        result = check_stock_by_category("xyz")
        assert result["found"] == False
        assert NO_INVENTORY in result["allowed_values"]
        assert NO_PRODUCT in result["allowed_values"]
        print("test 42 OK")
    finally:
        conn.close()
finally:
    fixtures.cleanup_test_db(original_path, temp_dir)

assert file_hash(REAL_DB) == real_db_before
print("test real database unchanged OK")

doc = check_order.__doc__
assert doc is not None
ORDER_STATUSES = ["Received", "Picking", "Picked", "Staged", "Dispatched", "Delivered"]
for status in ORDER_STATUSES:
    assert status in doc, status  # every status is explained
positions = [doc.index(status) for status in ORDER_STATUSES]
assert positions == sorted(positions), positions  # in workflow order (first occurrence)
print("test 39 OK")


# check_available_stock: every case runs on a fresh fixture database

def execute(sql, params=()):
    conn = sqlite3.connect(db.DB_PATH)
    try:
        row_id = conn.execute(sql, params).lastrowid
        conn.commit()
        return row_id
    finally:
        conn.close()


def add_order(sku, cases, status="Received"):
    order_id = db.run_query("SELECT MAX(order_id) FROM orders")[0][0] + 1
    execute("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (order_id, f"ORD-TEST-{order_id:04d}", 1, "2026-03-09", "2026-03-10",
             "Wave 1", 1, "Dock 3", status))
    execute("INSERT INTO order_lines (order_id, sku, quantity_cases, unit_price_gbp) VALUES (?, ?, ?, ?)",
            (order_id, sku, cases, 1.0))


def add_damage(sku, location_code, cases):
    db.insert_damage("2026-03-09 10:00:00", sku, location_code, cases, "crushed", "tester")


def add_six_statuses():
    # a different quantity per status, so a wrong filter shows in the sum
    for status, cases in zip(ORDER_STATUSES, (1, 2, 4, 8, 16, 32)):
        add_order("KV-A-0001", cases, status)


def expected(sku, stock, reserved, damaged, available, shortage):
    return {"sku": sku, "found": True, "stock": stock, "reserved": reserved, "damaged": damaged,
            "available": available, "shortage": shortage}


def case_six_statuses():
    add_six_statuses()
    result = check_available_stock("KV-A-0001")
    assert result == expected("KV-A-0001", 75, 15, 0, 60, 0), result  # 1 + 2 + 4 + 8


def case_many_rows():
    add_six_statuses()
    add_damage("KV-A-0001", "A-1-1", 3)
    add_damage("KV-A-0001", "A-1-2", 2)
    result = check_available_stock("KV-A-0001")
    assert result == expected("KV-A-0001", 75, 15, 5, 55, 0), result


def case_reserved_equals_stock():
    add_order("KV-A-0002", 27, "Picking")  # fixtures already reserve 3 of the 30
    result = check_available_stock("KV-A-0002")
    assert result == expected("KV-A-0002", 30, 30, 0, 0, 0), result


def case_reserved_shortage():
    add_order("KV-A-0003", 20, "Staged")
    result = check_available_stock("KV-A-0003")
    assert result == expected("KV-A-0003", 12, 20, 0, 0, 8), result


def case_damage_shortage():
    add_damage("KV-A-0003", "A-3-1", 15)
    result = check_available_stock("KV-A-0003")
    assert result == expected("KV-A-0003", 12, 0, 15, 0, 0), result


def case_combined_shortage():
    add_order("KV-A-0003", 8, "Picked")
    add_damage("KV-A-0003", "A-3-1", 7)
    result = check_available_stock("KV-A-0003")
    assert result == expected("KV-A-0003", 12, 8, 7, 0, 3), result


def case_pending_and_deleted_damage():
    before = expected("KV-A-0003", 12, 0, 0, 12, 0)
    damage.pending_reports.clear()
    try:
        damage.create_damage_report("kv-a-0003", "a-3-1", 4, "wet", "tester")
        assert len(damage.pending_reports) == 1
        result = check_available_stock("KV-A-0003")
        assert result == before, result  # waiting for approval: not counted
        damage.approve_first()
        result = check_available_stock("KV-A-0003")
        assert result == expected("KV-A-0003", 12, 0, 4, 8, 0), result
        damage.delete_entry(db.list_damage()[0][0], True)
        result = check_available_stock("KV-A-0003")
        assert result == before, result
    finally:
        damage.pending_reports.clear()


def case_unknown_sku():
    result = check_available_stock("KV-A-9999")
    assert result == {"sku": "KV-A-9999", "found": False}, result


def case_no_inventory_row():
    execute("INSERT INTO products (sku, product_name, category_code, supplier_id, unit, price_gbp) VALUES (?, ?, ?, ?, ?, ?)",
            ("ZZ-TEST-0001", "Temp product without inventory", "A", 1, "case", 1.0))
    add_order("ZZ-TEST-0001", 4)
    result = check_available_stock("ZZ-TEST-0001")
    assert result == expected("ZZ-TEST-0001", 0, 4, 0, 0, 4), result


def case_lower_case_sku():
    add_six_statuses()
    assert check_available_stock("kv-a-0001") == check_available_stock("KV-A-0001")


def case_same_stock_as_check_stock():
    for product in fixtures.PRODUCTS:
        sku = product[0]
        assert check_available_stock(sku)["stock"] == check_stock(sku)["stock"], sku


def case_damage_per_product():
    add_damage("KV-A-0001", "A-1-1", 3)
    add_damage("KV-A-0003", "A-3-1", 5)
    result = check_available_stock("KV-A-0001")
    assert result == expected("KV-A-0001", 75, 0, 3, 72, 0), result
    result = check_available_stock("KV-A-0003")
    assert result == expected("KV-A-0003", 12, 0, 5, 7, 0), result


def case_equal_quantities():
    for _ in range(2):
        add_order("KV-A-0003", 2)
        add_damage("KV-A-0003", "A-3-1", 3)
    result = check_available_stock("KV-A-0003")
    assert result == expected("KV-A-0003", 12, 4, 6, 2, 0), result


def case_damage_over_stock_with_order():
    execute("UPDATE inventory SET quantity_cases = 10 WHERE sku = ?", ("KV-A-0003",))
    add_order("KV-A-0003", 4)
    add_damage("KV-A-0003", "A-3-1", 15)
    result = check_available_stock("KV-A-0003")
    assert result == expected("KV-A-0003", 10, 4, 15, 0, 4), result


CASES = [case_six_statuses, case_many_rows, case_reserved_equals_stock, case_reserved_shortage,
         case_damage_shortage, case_combined_shortage, case_pending_and_deleted_damage,
         case_unknown_sku, case_no_inventory_row, case_lower_case_sku,
         case_same_stock_as_check_stock, case_damage_per_product, case_equal_quantities,
         case_damage_over_stock_with_order]

for number, case in enumerate(CASES, start=1):
    original_path, temp_dir = fixtures.setup_test_db()
    try:
        case()
    finally:
        fixtures.cleanup_test_db(original_path, temp_dir)
    print(f"test available T{number} OK")

assert file_hash(REAL_DB) == real_db_before

# bot.py is only read as source: importing it would use API quota
with open("bot.py", encoding="utf-8") as file:
    bot_tree = ast.parse(file.read())
tool_names = [
    [element.id for element in node.value.elts]
    for node in bot_tree.body
    if isinstance(node, ast.Assign) and node.targets[0].id == "READ_ONLY_TOOLS"
]
assert len(tool_names) == 1 and "check_available_stock" in tool_names[0], tool_names
print("test available T15 OK")
