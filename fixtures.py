"""Small hand-made test database for test_db.py and test_tools.py.

setup_test_db() builds it in a temporary folder with the real schema
(create_db.create_tables) and points db.DB_PATH to it. cleanup_test_db()
restores db.DB_PATH and deletes the folder. Call them with try/finally.
Only get_connection and create_tables are used from create_db; main() is never called.
"""
import hashlib
import os
import shutil
import tempfile

import db
from create_db import get_connection, create_tables

# (category_code, category_name, description)
CATEGORIES = [
    ("A", "Pantry Staples", "rice, pasta"),
    ("C", "Beverages", "cola, water"),
    ("E", "Household Essentials", "kitchen roll"),
]

# (supplier_id, supplier_name, category_code, lead_time_days, delivery_days, phone, email)
SUPPLIERS = [
    (1, "Fixture Pantry Supplier Ltd", "A", 3, "Monday", "01632 960901", "pantry@example.com"),
    (2, "Fixture Beverage Supplier Ltd", "C", 2, "Tuesday", "01632 960902", "beverage@example.com"),
    (3, "Fixture Household Supplier Ltd", "E", 5, "Wednesday", "01632 960903", "household@example.com"),
]

# (carrier_id, carrier_name, areas_covered, collection_window, outbound_dock, phone, email)
CARRIERS = [
    (1, "Fixture Freight Ltd", "Test area", "15:30 - 16:30", "Dock 3", "01632 960911", "freight@example.com"),
]

# (customer_id, customer_name, town, street_address, postcode, preferred_delivery_day, carrier_id, phone, email)
CUSTOMERS = [
    (1, "Fixture Corner Store", "Testtown", "1 Test Street", "NN1 1AA", "Tuesday", 1, "01632 960921", "store@example.com"),
]

# (location_code, zone, bay, level, location_type, category_code)
LOCATIONS = [
    ("A-1-1", "A", 1, 1, "Pick Face", "A"),
    ("A-1-2", "A", 1, 2, "Reserve Pallet", "A"),
    ("A-1-3", "A", 1, 3, "Reserve Pallet", "A"),
    ("A-2-1", "A", 2, 1, "Pick Face", "A"),
    ("A-3-1", "A", 3, 1, "Pick Face", "A"),
    ("C-1-1", "C", 1, 1, "Pick Face", "C"),
    ("C-1-2", "C", 1, 2, "Reserve Pallet", "C"),
    ("C-2-1", "C", 2, 1, "Pick Face", "C"),
    ("E-1-1", "E", 1, 1, "Pick Face", "E"),
]

# (sku, product_name, category_code, supplier_id, unit, price_gbp)
PRODUCTS = [
    ("KV-A-0001", "Long Grain White Rice (12 x 1kg)", "A", 1, "case", 14.40),
    ("KV-A-0002", "Basmati Rice (12 x 1kg)", "A", 1, "case", 18.60),
    ("KV-A-0003", "Dried Penne Pasta (12 x 500g)", "A", 1, "case", 10.80),
    ("KV-C-0001", "Classic Cola Cans (24 x 330ml)", "C", 2, "case", 11.80),
    ("KV-C-0002", "Still Natural Spring Water (24 x 500ml)", "C", 2, "case", 7.80),
    ("KV-E-0001", "2-Ply White Kitchen Roll (12 x 2 rolls)", "E", 3, "case", 15.60),
]

# (sku, location_code, quantity_cases)
# Totals per product: A-0001 75, A-0002 30, A-0003 12, C-0001 85, C-0002 18, E-0001 5
# Totals per category: Pantry Staples 117, Beverages 103, Household Essentials 5; all 225
INVENTORY = [
    ("KV-A-0001", "A-1-1", 20),
    ("KV-A-0001", "A-1-2", 40),
    ("KV-A-0001", "A-1-3", 15),
    ("KV-A-0002", "A-2-1", 30),
    ("KV-A-0003", "A-3-1", 12),
    ("KV-C-0001", "C-1-1", 25),
    ("KV-C-0001", "C-1-2", 60),
    ("KV-C-0002", "C-2-1", 18),
    ("KV-E-0001", "E-1-1", 5),
]

# (shipment_id, po_reference, supplier_id, scheduled_date, inbound_dock, booking_slot, status)
SHIPMENTS = [
    (1, "PO-2026-0001", 1, "2026-03-02", "Dock 1", "07:00 - 08:00", "Received"),
    (2, "PO-2026-0002", 2, "2026-03-03", "Dock 2", "09:00 - 10:00", "Received"),
    (3, "PO-2026-0003", 3, "2026-03-04", "Dock 1", "11:00 - 12:00", "Arrived"),
    (4, "PO-2026-0004", 1, "2026-03-05", "Dock 2", "07:00 - 08:00", "Expected"),
]

# (shipment_id, sku, expected_cases, received_cases)
SHIPMENT_LINES = [
    (1, "KV-A-0001", 40, 40),
    (1, "KV-A-0002", 30, 30),
    (1, "KV-A-0003", 50, 50),
    (2, "KV-C-0001", 60, 60),
    (2, "KV-C-0002", 30, 30),
    (3, "KV-E-0001", 20, 0),
    (4, "KV-A-0001", 40, 0),
    (4, "KV-A-0002", 20, 0),
]

# (order_id, order_reference, customer_id, order_date, delivery_date, picking_wave, carrier_id, outbound_dock, status)
ORDERS = [
    (1, "ORD-2026-0001", 1, "2026-03-02", "2026-03-03", "Wave 1", 1, "Dock 3", "Delivered"),
    (2, "ORD-2026-0002", 1, "2026-03-09", "2026-03-10", "Wave 2", 1, "Dock 3", "Received"),
]

# (order_id, sku, quantity_cases, unit_price_gbp)
ORDER_LINES = [
    (1, "KV-A-0001", 4, 14.40),
    (1, "KV-C-0001", 6, 11.80),
    (2, "KV-A-0002", 3, 18.60),
    (2, "KV-E-0001", 2, 15.60),
    (2, "KV-C-0002", 5, 7.80),
]


def _fill(conn):
    conn.executemany("INSERT INTO categories VALUES (?, ?, ?)", CATEGORIES)
    conn.executemany("INSERT INTO suppliers VALUES (?, ?, ?, ?, ?, ?, ?)", SUPPLIERS)
    conn.executemany("INSERT INTO carriers VALUES (?, ?, ?, ?, ?, ?, ?)", CARRIERS)
    conn.executemany("INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", CUSTOMERS)
    conn.executemany("INSERT INTO locations VALUES (?, ?, ?, ?, ?, ?)", LOCATIONS)
    conn.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?)", PRODUCTS)
    conn.executemany(
        "INSERT INTO inventory (sku, location_code, quantity_cases) VALUES (?, ?, ?)", INVENTORY)
    conn.executemany("INSERT INTO inbound_shipments VALUES (?, ?, ?, ?, ?, ?, ?)", SHIPMENTS)
    conn.executemany(
        "INSERT INTO shipment_lines (shipment_id, sku, expected_cases, received_cases) "
        "VALUES (?, ?, ?, ?)", SHIPMENT_LINES)
    conn.executemany("INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", ORDERS)
    conn.executemany(
        "INSERT INTO order_lines (order_id, sku, quantity_cases, unit_price_gbp) "
        "VALUES (?, ?, ?, ?)", ORDER_LINES)
    conn.commit()


def setup_test_db():
    """Create the test database in a temporary folder and point db.DB_PATH to it.
    Returns (original_path, temp_dir) for cleanup_test_db."""
    temp_dir = tempfile.mkdtemp()
    try:
        path = os.path.join(temp_dir, "warehouse.db")
        conn = get_connection(path)
        try:
            create_tables(conn)
            _fill(conn)
        finally:
            conn.close()
    except BaseException:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    original_path = db.DB_PATH
    db.DB_PATH = path
    return original_path, temp_dir


def cleanup_test_db(original_path, temp_dir):
    """Restore db.DB_PATH and delete the temporary folder."""
    db.DB_PATH = original_path
    shutil.rmtree(temp_dir, ignore_errors=True)


def file_hash(path):
    """sha256 of a file's bytes; tests compare the real database before and after a run."""
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()
