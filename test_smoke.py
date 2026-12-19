"""Smoke test on the REAL database, read-only.

Checks only invariants (no counts or quantities from the current data), so it also
runs on a regenerated or customer database. No API quota (does not import rag or bot).
Own queries open the file with mode=ro; the tools.py functions open it normally,
and the sha256 check at the end proves the file did not change.
"""
import contextlib
import io
import os
import sqlite3
from pathlib import Path

import db
from db import sku_exists, location_exists
from fixtures import file_hash
from tools import (
    ALLOWED_STATUSES, category_names, check_low_stock, check_order, check_shipment,
    check_stock, check_stock_by_category
)

# Order statuses that create_db.py (insert_orders) can produce
ORDER_STATUSES = ["Received", "Picking", "Picked", "Staged", "Dispatched", "Delivered"]

REAL_DB = db.DB_PATH

# sqlite3.connect would create an empty database if the file were missing
if not os.path.isfile(REAL_DB):
    raise AssertionError(f"{REAL_DB} not found. The smoke test needs the real database.")

real_db_before = file_hash(REAL_DB)


def query(sql, params=()):
    uri = Path(REAL_DB).resolve().as_uri() + "?mode=ro"
    with contextlib.closing(sqlite3.connect(uri, uri=True)) as conn:
        return conn.execute(sql, params).fetchall()


def quietly(function, *args):
    """Call a tool without its 'TOOL CALLED' print."""
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args)


# 1. file integrity
assert query("PRAGMA integrity_check") == [("ok",)]
print("test integrity_check OK")

# 2. foreign keys resolve
assert query("PRAGMA foreign_key_check") == []
print("test foreign_key_check OK")

# 3. every product: check_stock finds it, stock is a whole number >= 0
skus = [row[0] for row in query("SELECT sku FROM products ORDER BY sku")]
assert skus, "no products in the database"
stocks = {}
for sku in skus:
    result = quietly(check_stock, sku)
    assert result["found"] is True, sku
    assert type(result["stock"]) == int and result["stock"] >= 0, (sku, result)
    stocks[sku] = result["stock"]
print("test check_stock for every product OK")

# 4. check_low_stock with a huge threshold lists every product, ascending
low = quietly(check_low_stock, 10**9)
assert low["found"] is True
quantities = [item["quantity_cases"] for item in low["items"]]
assert len(low["items"]) == len(skus)
assert quantities == sorted(quantities)
print("test check_low_stock lists all products ascending OK")

# 8. check_low_stock and check_stock agree for every product
for item in low["items"]:
    assert item["quantity_cases"] == stocks[item["sku"]], item
print("test check_low_stock matches check_stock OK")

# 5. category totals add up to all inventory, descending, names are real categories
categories = quietly(check_stock_by_category, "")
assert categories["found"] is True
totals = [item["quantity_cases"] for item in categories["items"]]
inventory_total = query("SELECT COALESCE(SUM(quantity_cases), 0) FROM inventory")[0][0]
assert sum(totals) == inventory_total
assert totals == sorted(totals, reverse=True)
known_names = category_names()
for item in categories["items"]:
    assert item["category_name"] in known_names, item
print("test check_stock_by_category totals, order and names OK")

# 6. every order is found and has a status create_db.py can produce
for (reference,) in query("SELECT order_reference FROM orders ORDER BY order_reference"):
    result = quietly(check_order, reference)
    assert result["found"] is True, reference
    assert result["status"] in ORDER_STATUSES, (reference, result["status"])
print("test check_order for every order OK")

# 10. damage validation accepts every real SKU and location, also in lowercase
for sku in skus:
    assert sku_exists(sku) and sku_exists(sku.lower()), sku
for (location_code,) in query("SELECT location_code FROM locations"):
    assert location_exists(location_code) and location_exists(location_code.lower()), location_code
print("test sku_exists and location_exists for every row OK")

# shipments: every status is allowed, and check_shipment returns every shipment of each status
for (status,) in query("SELECT DISTINCT status FROM inbound_shipments"):
    assert status in ALLOWED_STATUSES, status
for status in ALLOWED_STATUSES:
    expected = query("SELECT COUNT(*) FROM inbound_shipments WHERE status = ?", (status,))[0][0]
    result = quietly(check_shipment, status)
    assert "error" not in result, (status, result)
    if expected == 0:
        assert result["found"] is False, status
    else:
        assert result["found"] is True, status
        assert len(result["shipments"]) == expected, (status, len(result["shipments"]), expected)
print("test check_shipment for every allowed status OK")

assert file_hash(REAL_DB) == real_db_before
print("test real database unchanged OK")
