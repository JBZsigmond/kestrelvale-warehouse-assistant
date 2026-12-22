import sqlite3

import db
import fixtures
from fixtures import file_hash
from tools import (
    find_product, check_stock, check_order, check_order_items, check_shipment,
    check_shipment_items, check_low_stock, check_stock_by_category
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
