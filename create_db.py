#Databese generator - overwites existing kestrelvale_warehouse.db
"""
kestrelvale_setup.py

Self-contained Python 3 script that creates and populates the SQLite database
for Kestrelvale Wholesale Ltd based on the Company Base Document.
"""

import os
import random
import sqlite3
from datetime import date, timedelta

# Database file name
DB_FILENAME = "kestrelvale_warehouse.db"

# Map weekday names to Python weekday numbers (Monday = 0 ... Sunday = 6)
WEEKDAY_MAP = {
    "Monday": 0,
    "Tuesday": 1,
    "Wednesday": 2,
    "Thursday": 3,
    "Friday": 4,
    "Saturday": 5,
    "Sunday": 6,
}


def get_connection(db_path):
    """Connect to SQLite and enable foreign key constraint enforcement."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def create_tables(conn):
    """Create all 12 warehouse tables with PRIMARY KEY and FOREIGN KEY constraints."""
    cursor = conn.cursor()

    # 1. Product Categories (Zones A to E)
    cursor.execute("""
        CREATE TABLE categories (
            category_code TEXT PRIMARY KEY,
            category_name TEXT NOT NULL,
            description TEXT NOT NULL
        );
    """)

    # 2. Suppliers (1 per category)
    cursor.execute("""
        CREATE TABLE suppliers (
            supplier_id INTEGER PRIMARY KEY,
            supplier_name TEXT NOT NULL UNIQUE,
            category_code TEXT NOT NULL,
            lead_time_days INTEGER NOT NULL,
            delivery_days TEXT NOT NULL,
            phone TEXT NOT NULL,
            email TEXT NOT NULL,
            FOREIGN KEY (category_code) REFERENCES categories (category_code)
        );
    """)

    # 3. Third-Party Carriers
    cursor.execute("""
        CREATE TABLE carriers (
            carrier_id INTEGER PRIMARY KEY,
            carrier_name TEXT NOT NULL UNIQUE,
            areas_covered TEXT NOT NULL,
            collection_window TEXT NOT NULL,
            outbound_dock TEXT NOT NULL,
            phone TEXT NOT NULL,
            email TEXT NOT NULL
        );
    """)

    # 4. Customers (15 convenience stores)
    cursor.execute("""
        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            customer_name TEXT NOT NULL UNIQUE,
            town TEXT NOT NULL,
            street_address TEXT NOT NULL,
            postcode TEXT NOT NULL,
            preferred_delivery_day TEXT NOT NULL,
            carrier_id INTEGER NOT NULL,
            phone TEXT NOT NULL,
            email TEXT NOT NULL,
            FOREIGN KEY (carrier_id) REFERENCES carriers (carrier_id)
        );
    """)

    # 5. Warehouse Locations (400 slots: Zones A-E, Bays 1-20, Levels 1-4)
    cursor.execute("""
        CREATE TABLE locations (
            location_code TEXT PRIMARY KEY,
            zone TEXT NOT NULL,
            bay INTEGER NOT NULL,
            level INTEGER NOT NULL,
            location_type TEXT NOT NULL,
            category_code TEXT NOT NULL,
            FOREIGN KEY (category_code) REFERENCES categories (category_code)
        );
    """)

    # 6. Products (60 ambient SKUs sold in cases)
    cursor.execute("""
        CREATE TABLE products (
            sku TEXT PRIMARY KEY,
            product_name TEXT NOT NULL,
            category_code TEXT NOT NULL,
            supplier_id INTEGER NOT NULL,
            unit TEXT NOT NULL,
            price_gbp REAL NOT NULL,
            FOREIGN KEY (category_code) REFERENCES categories (category_code),
            FOREIGN KEY (supplier_id) REFERENCES suppliers (supplier_id)
        );
    """)

    # 7. Inventory (Stock held per location in outer cases)
    cursor.execute("""
        CREATE TABLE inventory (
            inventory_id INTEGER PRIMARY KEY AUTOINCREMENT,
            sku TEXT NOT NULL,
            location_code TEXT NOT NULL,
            quantity_cases INTEGER NOT NULL CHECK (quantity_cases >= 0),
            FOREIGN KEY (sku) REFERENCES products (sku),
            FOREIGN KEY (location_code) REFERENCES locations (location_code)
        );
    """)

    # 8. Inbound Shipments (Deliveries from suppliers at Docks 1 and 2)
    cursor.execute("""
        CREATE TABLE inbound_shipments (
            shipment_id INTEGER PRIMARY KEY,
            po_reference TEXT NOT NULL UNIQUE,
            supplier_id INTEGER NOT NULL,
            scheduled_date TEXT NOT NULL,
            inbound_dock TEXT NOT NULL,
            booking_slot TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY (supplier_id) REFERENCES suppliers (supplier_id)
        );
    """)

    # 9. Inbound Shipment Lines
    cursor.execute("""
        CREATE TABLE shipment_lines (
            shipment_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
            shipment_id INTEGER NOT NULL,
            sku TEXT NOT NULL,
            expected_cases INTEGER NOT NULL,
            received_cases INTEGER NOT NULL,
            FOREIGN KEY (shipment_id) REFERENCES inbound_shipments (shipment_id),
            FOREIGN KEY (sku) REFERENCES products (sku)
        );
    """)

    # 10. Customer Orders
    cursor.execute("""
        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            order_reference TEXT NOT NULL UNIQUE,
            customer_id INTEGER NOT NULL,
            order_date TEXT NOT NULL,
            delivery_date TEXT NOT NULL,
            picking_wave TEXT NOT NULL,
            carrier_id INTEGER NOT NULL,
            outbound_dock TEXT NOT NULL,
            status TEXT NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers (customer_id),
            FOREIGN KEY (carrier_id) REFERENCES carriers (carrier_id)
        );
    """)

    # 11. Customer Order Lines
    cursor.execute("""
        CREATE TABLE order_lines (
            order_line_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            sku TEXT NOT NULL,
            quantity_cases INTEGER NOT NULL,
            unit_price_gbp REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders (order_id),
            FOREIGN KEY (sku) REFERENCES products (sku)
        );
    """)

    # 12. Damage Log (Empty table prepared for a future feature)
    cursor.execute("""
        CREATE TABLE damage_log (
            damage_id INTEGER PRIMARY KEY AUTOINCREMENT,
            logged_at TEXT NOT NULL,
            sku TEXT NOT NULL,
            location_code TEXT NOT NULL,
            damaged_cases INTEGER NOT NULL,
            damage_reason TEXT NOT NULL,
            reported_by_role TEXT NOT NULL,
            FOREIGN KEY (sku) REFERENCES products (sku),
            FOREIGN KEY (location_code) REFERENCES locations (location_code)
        );
    """)

    conn.commit()


def insert_categories(conn):
    """Insert the 5 strict product categories from Section 3."""
    categories = [
        (
            "A",
            "Pantry Staples",
            "rice, pasta, flour, sugar, cereals, tinned vegetables, beans, tinned tomatoes",
        ),
        (
            "B",
            "Cooking Ingredients",
            "cooking oil, vinegar, salt, herbs and spices, stock cubes, cooking sauces",
        ),
        (
            "C",
            "Beverages",
            "soft drinks including cola, bottled water, juice, tea, coffee",
        ),
        (
            "D",
            "Snacks and Confectionery",
            "crisps, biscuits, chocolate, sweets",
        ),
        (
            "E",
            "Household Essentials",
            "kitchen roll, toilet tissue, bin bags, foil, food bags, sponges",
        ),
    ]
    conn.executemany(
        "INSERT INTO categories VALUES (?, ?, ?);",
        categories,
    )
    conn.commit()


def insert_suppliers(conn):
    """Insert the 5 suppliers from Section 4."""
    suppliers = [
        (
            1,
            "Amberfield Dry Foods Ltd",
            "A",
            3,
            "Monday, Thursday",
            "01632 960201",
            "orders.amberfield@example.com",
        ),
        (
            2,
            "CulinaCraft Condiments Ltd",
            "B",
            4,
            "Tuesday, Friday",
            "01632 960202",
            "dispatch.culinacraft@example.com",
        ),
        (
            3,
            "Pennine Spring Refreshments Ltd",
            "C",
            2,
            "Monday, Wednesday, Friday",
            "01632 960203",
            "trade.penninespring@example.com",
        ),
        (
            4,
            "Crumb & Crown Treatmakers Ltd",
            "D",
            3,
            "Tuesday, Thursday",
            "01632 960204",
            "sales.crumbandcrown@example.com",
        ),
        (
            5,
            "Hearthstone Paper & Disposables Ltd",
            "E",
            5,
            "Wednesday",
            "01632 960205",
            "supply.hearthstone@example.com",
        ),
    ]
    conn.executemany(
        "INSERT INTO suppliers VALUES (?, ?, ?, ?, ?, ?, ?);",
        suppliers,
    )
    conn.commit()


def insert_carriers(conn):
    """Insert the 3 third-party transport companies from Section 6."""
    carriers = [
        (
            1,
            "Nene Valley Freight Ltd",
            "Northamptonshire, Bedfordshire, and Cambridgeshire (Kettering, Corby, Wellingborough, Northampton, Daventry, Bedford, Huntingdon)",
            "15:30 - 16:30",
            "Dock 3",
            "01632 960301",
            "traffic.nenevalley@example.com",
        ),
        (
            2,
            "Soar Logistics & Distribution Ltd",
            "Leicestershire and Warwickshire (Market Harborough, Loughborough, Leicester, Melton Mowbray, Rugby)",
            "16:00 - 17:00",
            "Dock 4",
            "01632 960302",
            "bookings.soarlogistics@example.com",
        ),
        (
            3,
            "Welland Vale Haulage Ltd",
            "Rutland and South Lincolnshire (Oakham, Stamford, Grantham)",
            "16:45 - 17:45",
            "Dock 3",
            "01632 960303",
            "ops.wellandvale@example.com",
        ),
    ]
    conn.executemany(
        "INSERT INTO carriers VALUES (?, ?, ?, ?, ?, ?, ?);",
        carriers,
    )
    conn.commit()


def insert_customers(conn):
    """Insert the 15 convenience stores from Section 5."""
    customers = [
        (1, "Willowbrook Corner Store", "Kettering", "14 Bramble Way", "NN15 8LP", "Tuesday", 1, "01632 960401", "willowbrook.store@example.com"),
        (2, "Hazelwood Daily Mart", "Corby", "82 Cinderhill Road", "NN17 3RT", "Wednesday", 1, "01632 960402", "hazelwood.mart@example.com"),
        (3, "Redwell Village Shop", "Wellingborough", "5 Millers Close", "NN8 4GH", "Thursday", 1, "01632 960403", "redwell.shop@example.com"),
        (4, "Abington Park Grocers", "Northampton", "119 Fernleaf Avenue", "NN3 9DF", "Friday", 1, "01632 960404", "abington.grocers@example.com"),
        (5, "Danetre Express Convenience", "Daventry", "27 Abbeycroft Street", "NN11 6BW", "Tuesday", 1, "01632 960405", "danetre.express@example.com"),
        (6, "Ousebank Local Store", "Bedford", "63 Goldington Mead", "MK40 7SN", "Wednesday", 1, "01632 960406", "ousebank.local@example.com"),
        (7, "Cromwell Way Mini Market", "Huntingdon", "41 Hinchingbrooke Crescent", "PE29 8JL", "Thursday", 1, "01632 960407", "cromwell.minimarket@example.com"),
        (8, "Welland Rise Pantry", "Market Harborough", "18 Bowden Lane", "LE16 0PF", "Tuesday", 2, "01632 960408", "wellandrise.pantry@example.com"),
        (9, "Charnwood Lane Mini Mart", "Loughborough", "94 Beacon Croft", "LE11 7TR", "Wednesday", 2, "01632 960409", "charnwood.minimart@example.com"),
        (10, "Spinney Hill Everyday Store", "Leicester", "205 Evington Lea", "LE5 8MN", "Thursday", 2, "01632 960410", "spinneyhill.store@example.com"),
        (11, "Wreake Valley Convenience", "Melton Mowbray", "11 Egerton Walk", "LE13 2KX", "Friday", 2, "01632 960411", "wreakevalley.shop@example.com"),
        (12, "Rokeby Road Quick Stop", "Rugby", "56 Bilton Grange Road", "CV21 9HT", "Wednesday", 2, "01632 960412", "rokeby.quickstop@example.com"),
        (13, "Catmose Corner Shop", "Oakham", "9 Burley Garth", "LE15 8DA", "Tuesday", 3, "01632 960413", "catmose.corner@example.com"),
        (14, "Priory Gate Local Grocers", "Stamford", "33 Casterton Walk", "PE9 4VW", "Thursday", 3, "01632 960414", "priorygate.grocers@example.com"),
        (15, "Barrowby Road Convenience", "Grantham", "71 Gonerby Croft", "NG31 9PL", "Friday", 3, "01632 960415", "barrowby.convenience@example.com"),
    ]
    conn.executemany(
        "INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
        customers,
    )
    conn.commit()


def insert_locations(conn):
    """Create all 400 warehouse locations (5 zones x 20 bays x 4 levels)."""
    zones = ["A", "B", "C", "D", "E"]
    locations = []

    for zone in zones:
        for bay in range(1, 21):
            for level in range(1, 5):
                # Format matches ZONE-BAY-LEVEL (e.g. A-12-3)
                location_code = f"{zone}-{bay}-{level}"
                if level == 1:
                    location_type = "Pick Face"
                else:
                    location_type = "Reserve Pallet"
                locations.append((location_code, zone, bay, level, location_type, zone))

    conn.executemany(
        "INSERT INTO locations VALUES (?, ?, ?, ?, ?, ?);",
        locations,
    )
    conn.commit()


def insert_products(conn):
    """
    Insert 60 ambient products (12 per category) following all category rules
    and the 8 edge-case rulings in Section 3.
    """
    # Category A: Pantry Staples (Supplier 1: Amberfield Dry Foods Ltd)
    # Includes Edge-Case #2: Tinned tomatoes -> Category A
    cat_a_items = [
        ("Long Grain White Rice (12 x 1kg)", 14.40),
        ("Basmati Rice (12 x 1kg)", 18.60),
        ("Dried Penne Pasta (12 x 500g)", 10.80),
        ("Dried Spaghetti (12 x 500g)", 10.80),
        ("Plain White Flour (10 x 1.5kg)", 12.50),
        ("Self-Raising Flour (10 x 1.5kg)", 12.50),
        ("Granulated White Sugar (15 x 1kg)", 16.50),
        ("Cornflakes Breakfast Cereal (12 x 500g)", 19.20),
        ("Rolled Porridge Oats (12 x 1kg)", 15.60),
        ("Baked Beans in Tomato Sauce (24 x 400g)", 16.80),
        ("Chopped Tinned Tomatoes (24 x 400g)", 15.00),
        ("Whole Plum Tinned Tomatoes (24 x 400g)", 15.20),
    ]

    # Category B: Cooking Ingredients (Supplier 2: CulinaCraft Condiments Ltd)
    # Includes Edge-Case #3 (Stock cubes/bouillon -> B) and Edge-Case #6 (Jarred sauces -> B)
    cat_b_items = [
        ("Pure Sunflower Cooking Oil (12 x 1L)", 22.80),
        ("Refined Vegetable Oil (12 x 1L)", 21.00),
        ("Distilled Malt Vinegar (12 x 568ml)", 11.40),
        ("Fine Table Salt (12 x 750g)", 9.60),
        ("Ground Black Pepper (12 x 100g)", 18.00),
        ("Dried Mixed Herbs (12 x 50g)", 13.20),
        ("Vegetable Stock Cubes (24 x 12 pack)", 20.40),
        ("Beef Bouillon Granules (12 x 180g)", 21.60),
        ("Chicken Stock Cubes (24 x 12 pack)", 20.40),
        ("Tomato & Herb Pasta Bake Sauce (12 x 500g)", 16.80),
        ("Sweet & Sour Stir-Fry Sauce (12 x 480g)", 17.40),
        ("Tikka Masala Simmer Sauce (12 x 500g)", 18.00),
    ]

    # Category C: Beverages (Supplier 3: Pennine Spring Refreshments Ltd)
    # Includes Edge-Case #1 (Cola/carbonates -> C), #4 (Coffee -> C), #7 (Drinking chocolate/malt -> C)
    cat_c_items = [
        ("Classic Cola Cans (24 x 330ml)", 11.80),
        ("Diet Cola Bottles (12 x 1.5L)", 13.50),
        ("Sparkling Orange Carbonate Cans (24 x 330ml)", 11.50),
        ("Cloudy Lemonade Bottles (12 x 1.5L)", 12.60),
        ("Still Natural Spring Water (24 x 500ml)", 7.80),
        ("Sparkling Spring Water (24 x 500ml)", 8.40),
        ("Pressed Apple Juice Cartons (12 x 1L)", 14.40),
        ("Smooth Orange Juice Cartons (12 x 1L)", 15.00),
        ("Everyday Black Tea Bags (12 x 160 pack)", 26.40),
        ("Gold Freeze-Dried Instant Coffee Granules (6 x 200g)", 24.00),
        ("Medium Roast Ground Coffee (6 x 250g)", 21.60),
        ("Instant Drinking Chocolate & Malted Cocoa Powder (6 x 400g)", 16.20),
    ]

    # Category D: Snacks and Confectionery (Supplier 4: Crumb & Crown Treatmakers Ltd)
    # Includes Edge-Case #5 (Chocolate biscuits -> D) and Edge-Case #8 (Oat/cereal snack bars -> D)
    cat_d_items = [
        ("Ready Salted Potato Crisps (32 x 35g)", 14.40),
        ("Cheese & Onion Potato Crisps (32 x 35g)", 14.40),
        ("Salt & Vinegar Potato Crisps (32 x 35g)", 14.40),
        ("Rich Tea Biscuits (24 x 300g)", 18.00),
        ("All-Butter Shortbread Fingers (12 x 200g)", 19.80),
        ("Milk Chocolate Coated Digestives (12 x 250g)", 16.80),
        ("Dark Chocolate Coated Ginger Biscuits (12 x 250g)", 17.40),
        ("Smooth Milk Chocolate Bars (24 x 90g)", 22.80),
        ("Fruit & Nut Milk Chocolate Bars (24 x 90g)", 24.00),
        ("Fruit Pastille Sharing Bags (12 x 160g)", 13.20),
        ("Peppermint Chewy Mints (24 x 40g)", 10.80),
        ("Honey & Oat Cereal Snack Bars (18 x 5 pack)", 21.60),
    ]

    # Category E: Household Essentials (Supplier 5: Hearthstone Paper & Disposables Ltd)
    # Strictly dry paper, bags, foil, sponges (no chemical cleaning agents or aerosols)
    cat_e_items = [
        ("2-Ply White Kitchen Roll (12 x 2 rolls)", 15.60),
        ("Extra Absorbent Jumbo Kitchen Roll (12 x 1 roll)", 14.40),
        ("Soft 2-Ply Toilet Tissue (10 x 4 rolls)", 16.00),
        ("Quilted 3-Ply Toilet Tissue (8 x 9 rolls)", 24.80),
        ("Heavy Duty Black Refuse Sacks (20 x 20 bags)", 19.00),
        ("Drawstring Swing Bin Liners (24 x 15 bags)", 18.00),
        ("Pedal Bin Liner Bags (24 x 20 bags)", 15.60),
        ("Standard Catering Aluminium Foil (12 x 10m)", 18.60),
        ("Heavy Duty Roasting Foil (12 x 7.5m)", 19.80),
        ("Resealable Freezer & Food Storage Bags (24 x 25 bags)", 16.80),
        ("Clear Sandwich & Food Bags (24 x 40 bags)", 14.40),
        ("Cellulose Non-Scratch Kitchen Sponges (20 x 6 pack)", 17.00),
    ]

    category_groups = [
        ("A", 1, cat_a_items),
        ("B", 2, cat_b_items),
        ("C", 3, cat_c_items),
        ("D", 4, cat_d_items),
        ("E", 5, cat_e_items),
    ]

    products = []
    for cat_code, supplier_id, items in category_groups:
        for index, (name, price) in enumerate(items, start=1):
            sku = f"KV-{cat_code}-{index:04d}"
            products.append((sku, name, cat_code, supplier_id, "case", price))

    conn.executemany(
        "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?);",
        products,
    )
    conn.commit()


def insert_inventory(conn):
    """
    Stock every product in its matching zone ONLY.
    - Level 1 = Pick Face (1 slot per SKU in Bays 1 to 12)
    - Levels 2 to 4 = Reserve Pallets (1 or 2 reserve slots per SKU in the same zone)
    """
    cursor = conn.cursor()
    cursor.execute("SELECT sku, category_code FROM products ORDER BY sku;")
    all_products = cursor.fetchall()

    inventory_rows = []

    for sku, cat_code in all_products:
        # Extract item number (1 to 12) from SKU like KV-A-0001
        item_num = int(sku.split("-")[2])

        # Level 1 Pick Face in the product's own zone (Bays 1 to 12, Level 1)
        pick_location = f"{cat_code}-{item_num}-1"
        pick_qty = random.randint(15, 60)
        inventory_rows.append((sku, pick_location, pick_qty))

        # Reserve Pallet #1 on Level 2 or 3 in the same bay and zone
        reserve_level_1 = random.choice([2, 3])
        reserve_loc_1 = f"{cat_code}-{item_num}-{reserve_level_1}"
        reserve_qty_1 = random.randint(40, 100)
        inventory_rows.append((sku, reserve_loc_1, reserve_qty_1))

        # Reserve Pallet #2 in Bays 13 to 20 (Levels 2 to 4) for fast-moving items
        if item_num <= 8:
            overflow_bay = 12 + item_num
            overflow_level = random.choice([2, 3, 4])
            reserve_loc_2 = f"{cat_code}-{overflow_bay}-{overflow_level}"
            reserve_qty_2 = random.randint(50, 120)
            inventory_rows.append((sku, reserve_loc_2, reserve_qty_2))

    conn.executemany(
        "INSERT INTO inventory (sku, location_code, quantity_cases) VALUES (?, ?, ?);",
        inventory_rows,
    )
    conn.commit()


def find_date_for_weekday(reference_date, target_weekday_name, week_offset):
    """
    Return a date falling on target_weekday_name relative to reference_date's week.
    week_offset = -1 (last week), 0 (this week), +1 (next week).
    """
    target_weekday = WEEKDAY_MAP[target_weekday_name]
    start_of_current_week = reference_date - timedelta(days=reference_date.weekday())
    target_date = start_of_current_week + timedelta(days=target_weekday + (week_offset * 7))
    return target_date


def insert_inbound_shipments(conn, today):
    """
    Create 12 inbound shipments on the suppliers' actual delivery days
    (some in the past, some today/upcoming within 7 days) at Inbound Docks 1 and 2.
    """
    cursor = conn.cursor()

    # Planned schedule of 12 shipments: (supplier_id, delivery_day_name, week_offset, dock, slot)
    shipment_plan = [
        (1, "Monday", -1, "Dock 1", "07:00 - 08:00"),
        (1, "Thursday", -1, "Dock 2", "08:30 - 09:30"),
        (1, "Monday", 0, "Dock 1", "07:00 - 08:00"),
        (2, "Tuesday", -1, "Dock 2", "09:00 - 10:00"),
        (2, "Friday", 0, "Dock 1", "10:00 - 11:00"),
        (3, "Wednesday", -1, "Dock 1", "06:30 - 07:30"),
        (3, "Monday", 0, "Dock 2", "08:00 - 09:00"),
        (3, "Friday", 0, "Dock 2", "11:00 - 12:00"),
        (4, "Tuesday", 0, "Dock 1", "09:30 - 10:30"),
        (4, "Thursday", 0, "Dock 2", "10:30 - 11:30"),
        (5, "Wednesday", -1, "Dock 2", "11:00 - 12:00"),
        (5, "Wednesday", 1, "Dock 1", "11:00 - 12:00"),
    ]

    for idx, (supplier_id, day_name, week_offset, dock, slot) in enumerate(shipment_plan, start=1):
        sched_date = find_date_for_weekday(today, day_name, week_offset)

        # Keep future shipments within the next 7 days window
        if (sched_date - today).days > 7:
            sched_date = sched_date - timedelta(days=7)

        # Determine realistic shipment status relative to today
        if sched_date < today:
            status = "Received"
        elif sched_date == today:
            status = "Arrived"
        else:
            status = "Expected"

        po_reference = f"PO-2026-{idx:04d}"
        cursor.execute(
            "INSERT INTO inbound_shipments VALUES (?, ?, ?, ?, ?, ?, ?);",
            (idx, po_reference, supplier_id, sched_date.isoformat(), dock, slot, status),
        )

        # Pick 3 products belonging to this supplier for shipment_lines
        cursor.execute("SELECT sku FROM products WHERE supplier_id = ? ORDER BY sku;", (supplier_id,))
        supplier_skus = [row[0] for row in cursor.fetchall()]
        chosen_skus = random.sample(supplier_skus, 3)

        for sku in chosen_skus:
            expected_cases = random.choice([30, 40, 50, 60, 80])
            if status == "Received":
                received_cases = expected_cases
            else:
                received_cases = 0

            cursor.execute(
                """
                INSERT INTO shipment_lines (shipment_id, sku, expected_cases, received_cases)
                VALUES (?, ?, ?, ?);
                """,
                (idx, sku, expected_cases, received_cases),
            )

    conn.commit()


def previous_working_day(target_date):
    """Return the previous working day (Monday-Friday) before target_date."""
    prev_day = target_date - timedelta(days=1)
    while prev_day.weekday() >= 5:  # 5 = Saturday, 6 = Sunday
        prev_day = prev_day - timedelta(days=1)
    return prev_day


def insert_orders(conn, today):
    """
    Create 40 customer orders from the 15 customers.
    Delivery date is always on the customer's preferred delivery day,
    carrier is the customer's assigned carrier, and outbound dock matches the carrier.
    """
    cursor = conn.cursor()

    # Load customers and their assigned carrier's outbound dock
    cursor.execute("""
        SELECT c.customer_id, c.preferred_delivery_day, c.carrier_id, cr.outbound_dock
        FROM customers c
        JOIN carriers cr ON c.carrier_id = cr.carrier_id
        ORDER BY c.customer_id;
    """)
    customers = cursor.fetchall()

    # Load all products and their prices
    cursor.execute("SELECT sku, price_gbp FROM products ORDER BY sku;")
    all_products = cursor.fetchall()

    # Create 40 orders spread across past 2 weeks, current week, and next week
    week_offsets = [-2, -1, 0, 1]
    order_id = 1

    while order_id <= 40:
        customer_id, pref_day, carrier_id, outbound_dock = customers[(order_id - 1) % len(customers)]
        week_offset = week_offsets[(order_id - 1) % len(week_offsets)]

        delivery_date = find_date_for_weekday(today, pref_day, week_offset)
        order_date = previous_working_day(delivery_date)
        picking_wave = random.choice(["Wave 1", "Wave 2"])

        # Determine realistic order status based on delivery_date vs today
        days_diff = (delivery_date - today).days
        if days_diff < -1:
            status = "Delivered"
        elif days_diff == -1:
            status = random.choice(["Delivered", "Dispatched"])
        elif days_diff == 0:
            status = random.choice(["Picked", "Staged", "Dispatched"])
        elif days_diff == 1:
            status = random.choice(["Received", "Picking"])
        else:
            status = "Received"

        order_ref = f"ORD-2026-{order_id:04d}"

        cursor.execute(
            """
            INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                order_id,
                order_ref,
                customer_id,
                order_date.isoformat(),
                delivery_date.isoformat(),
                picking_wave,
                carrier_id,
                outbound_dock,
                status,
            ),
        )

        # Add 2 to 4 order lines per order
        num_lines = random.randint(2, 4)
        selected_products = random.sample(all_products, num_lines)
        for sku, price_gbp in selected_products:
            qty = random.randint(2, 15)
            cursor.execute(
                """
                INSERT INTO order_lines (order_id, sku, quantity_cases, unit_price_gbp)
                VALUES (?, ?, ?, ?);
                """,
                (order_id, sku, qty, price_gbp),
            )

        order_id += 1

    conn.commit()


def run_validation_queries(conn):
    """Run read-only validation queries and print the verification report."""
    cursor = conn.cursor()

    print("=" * 72)
    print("1. ROW COUNTS PER TABLE")
    print("=" * 72)
    table_names = [
        "categories",
        "suppliers",
        "carriers",
        "customers",
        "locations",
        "products",
        "inventory",
        "inbound_shipments",
        "shipment_lines",
        "orders",
        "order_lines",
        "damage_log",
    ]
    for table in table_names:
        cursor.execute(f"SELECT COUNT(*) FROM {table};")
        count = cursor.fetchone()[0]
        print(f"  {table:<20} : {count} rows")

    print("\n" + "=" * 72)
    print("2. PRODUCTS PER CATEGORY (60 SKUs WITH CATEGORY & SUPPLIER CHECK)")
    print("=" * 72)
    cursor.execute("""
        SELECT c.category_code, c.category_name, COUNT(p.sku)
        FROM categories c
        LEFT JOIN products p ON c.category_code = p.category_code
        GROUP BY c.category_code, c.category_name
        ORDER BY c.category_code;
    """)
    for cat_code, cat_name, prod_count in cursor.fetchall():
        print(f"\nCategory {cat_code} - {cat_name} ({prod_count} products):")
        cursor.execute("""
            SELECT p.sku, p.product_name, p.unit, p.price_gbp, s.supplier_name
            FROM products p
            JOIN suppliers s ON p.supplier_id = s.supplier_id
            WHERE p.category_code = ?
            ORDER BY p.sku;
        """, (cat_code,))
        for sku, name, unit, price, supplier_name in cursor.fetchall():
            print(f"  {sku} | {name:<58} | £{price:>5.2f}/{unit} | {supplier_name}")

    print("\n" + "=" * 72)
    print("3. FOREIGN KEY RESOLUTION CHECK")
    print("=" * 72)
    cursor.execute("PRAGMA foreign_key_check;")
    fk_errors = cursor.fetchall()
    print(f"  PRAGMA foreign_key_check violations : {len(fk_errors)}")

    # Explicit join resolution checks across child tables
    fk_checks = [
        ("suppliers -> categories", "SELECT COUNT(*) FROM suppliers WHERE category_code NOT IN (SELECT category_code FROM categories);"),
        ("customers -> carriers", "SELECT COUNT(*) FROM customers WHERE carrier_id NOT IN (SELECT carrier_id FROM carriers);"),
        ("locations -> categories", "SELECT COUNT(*) FROM locations WHERE category_code NOT IN (SELECT category_code FROM categories);"),
        ("products -> categories", "SELECT COUNT(*) FROM products WHERE category_code NOT IN (SELECT category_code FROM categories);"),
        ("products -> suppliers", "SELECT COUNT(*) FROM products WHERE supplier_id NOT IN (SELECT supplier_id FROM suppliers);"),
        ("inventory -> products", "SELECT COUNT(*) FROM inventory WHERE sku NOT IN (SELECT sku FROM products);"),
        ("inventory -> locations", "SELECT COUNT(*) FROM inventory WHERE location_code NOT IN (SELECT location_code FROM locations);"),
        ("inbound_shipments -> suppliers", "SELECT COUNT(*) FROM inbound_shipments WHERE supplier_id NOT IN (SELECT supplier_id FROM suppliers);"),
        ("shipment_lines -> inbound_shipments", "SELECT COUNT(*) FROM shipment_lines WHERE shipment_id NOT IN (SELECT shipment_id FROM inbound_shipments);"),
        ("shipment_lines -> products", "SELECT COUNT(*) FROM shipment_lines WHERE sku NOT IN (SELECT sku FROM products);"),
        ("orders -> customers", "SELECT COUNT(*) FROM orders WHERE customer_id NOT IN (SELECT customer_id FROM customers);"),
        ("orders -> carriers", "SELECT COUNT(*) FROM orders WHERE carrier_id NOT IN (SELECT carrier_id FROM carriers);"),
        ("order_lines -> orders", "SELECT COUNT(*) FROM order_lines WHERE order_id NOT IN (SELECT order_id FROM orders);"),
        ("order_lines -> products", "SELECT COUNT(*) FROM order_lines WHERE sku NOT IN (SELECT sku FROM products);"),
    ]
    for label, query in fk_checks:
        cursor.execute(query)
        orphan_count = cursor.fetchone()[0]
        print(f"  Unresolved {label:<36} : {orphan_count}")

    print("\n" + "=" * 72)
    print("4. ZONE PLACEMENT & STOCK VALIDATION")
    print("=" * 72)
    cursor.execute("""
        SELECT COUNT(*)
        FROM inventory i
        JOIN products p ON i.sku = p.sku
        JOIN locations l ON i.location_code = l.location_code
        WHERE p.category_code != l.zone;
    """)
    wrong_zone_count = cursor.fetchone()[0]
    print(f"  Inventory rows in wrong zone (product category != location zone) : {wrong_zone_count}")

    cursor.execute("SELECT COUNT(*) FROM inventory WHERE quantity_cases < 0;")
    negative_stock_count = cursor.fetchone()[0]
    cursor.execute("SELECT MIN(quantity_cases), MAX(quantity_cases), SUM(quantity_cases) FROM inventory;")
    min_qty, max_qty, total_qty = cursor.fetchone()
    print(f"  Inventory rows with negative stock (< 0)                         : {negative_stock_count}")
    print(f"  Inventory stock range (cases)                                    : min={min_qty}, max={max_qty}, total={total_qty}")
    print("=" * 72)


def main():
    """Build the SQLite database from scratch and run validation checks."""
    random.seed(42)
    today = date.today()
        # Remove old database file if it exists so the script always starts fresh
    if os.path.exists(DB_FILENAME):
        print("This deletes the existing database, including damage_log.")
        print("Orders and inbound shipment dates will be regenerated from today's date.")
        print("Type YES to continue:")
        answer = input()
        if answer.strip().lower() == "yes":
            os.remove(DB_FILENAME)
        else: 
            print("Database overwrite was aborted. Nothing was written.")
            return
    conn = get_connection(DB_FILENAME)
    try:
        create_tables(conn)
        insert_categories(conn)
        insert_suppliers(conn)
        insert_carriers(conn)
        insert_customers(conn)
        insert_locations(conn)
        insert_products(conn)
        insert_inventory(conn)
        insert_inbound_shipments(conn, today)
        insert_orders(conn, today)
        run_validation_queries(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()