from db import run_query, sku_exists

def get_stock(sku):
    return run_query("""
        SELECT SUM(quantity_cases)
        FROM inventory
        WHERE sku = ?;
    """, (sku,))

def check_stock(sku: str) -> dict:
    """Check this for SKU searches. SKU format is "**-*-****".
    if found is False, we dont have that product.
    This is the total stock, including reserved and damaged cases; for the quantity
    available to sell use check_available_stock."""
    sku = sku.upper()
    print("check_stock TOOL CALLED:", sku)
    row = run_query("""
        SELECT COUNT(*)
        FROM products
        WHERE sku = ?;
        """, (sku,))
    if not row or row[0][0] == 0:
        return {"sku": sku, "found": False}
    else:
        row = get_stock(sku)
        stock = row[0][0] if row and row[0][0] is not None else 0
        return {"sku": sku, "found": True, "stock": stock}

def get_reserved(sku):
    return run_query("""
        SELECT COALESCE(SUM(ol.quantity_cases), 0)
        FROM order_lines ol
        JOIN orders o ON o.order_id = ol.order_id
        WHERE ol.sku = ? AND o.status IN (?, ?, ?, ?);
    """, (sku, "Received", "Picking", "Picked", "Staged"))[0][0]

def get_damaged(sku):
    return run_query("""
        SELECT COALESCE(SUM(damaged_cases), 0)
        FROM damage_log
        WHERE sku = ?;
    """, (sku,))[0][0]

def check_available_stock(sku: str) -> dict:
    """Use this for how many cases of a product are available to sell (SKU format "**-*-****").
    This is NOT the total stock: available = stock - reserved - damaged, never below 0.
    stock: total cases in all locations.
    reserved: cases on orders with status Received, Picking, Picked or Staged.
    Dispatched and Delivered orders are not counted, those goods have left the warehouse.
    damaged: cases in saved damage log entries; reports waiting for approval are not counted.
    shortage: reserved cases that the undamaged stock cannot cover. It is above 0 only when
    customer orders cannot be supplied; damage without such orders is not a shortage.
    If shortage is greater than 0, report it to the user as an urgent stock shortage,
    with the number of missing cases.
    If found is False, we dont have that product.
    """
    sku = sku.upper()
    print("check_available_stock TOOL CALLED:", sku)
    if not sku_exists(sku):
        return {"sku": sku, "found": False}
    stock = get_stock(sku)[0][0] or 0
    reserved = get_reserved(sku)
    damaged = get_damaged(sku)
    return {"sku": sku, "found": True, "stock": stock, "reserved": reserved, "damaged": damaged,
            "available": max(0, stock - reserved - damaged),
            "shortage": max(0, reserved - max(0, stock - damaged))}

def find_product(name: str) -> dict:
    """Search products by name. Use this when the user gives a product name
    (not a SKU). Returns matching products with their SKU. Use the SKU
    with check_stock for the total stock, or with check_available_stock for the
    quantity available to sell."""
    print("find_product TOOL CALLED:", name)
    rows = run_query(
        """
        SELECT sku, product_name
        FROM products
        WHERE product_name LIKE ?;
    """, ("%" + name + "%",))
    matches = [{"sku": row[0], "product_name": row[1]} for row in rows]
    return {"matches": matches}

def get_order_status(order_reference):
    rows = run_query("""
        SELECT status, delivery_date
        FROM orders
        WHERE order_reference = ?;
    """, (order_reference,))
    if not rows:
        return None
    return rows[0]

def check_order(order_reference: str) -> dict:
    """Check this when searched by order reference for status. Reference format starts: ORD-*
    This is the status of the customer's order. Statuses, in workflow order:
    Received: the order is in the system, picking has not started.
    Picking: a warehouse operative is picking the order, not finished yet.
    Picked: all items are picked, not yet moved to the outbound area.
    Staged: picked goods are in the staging area at the outbound dock, waiting to be loaded.
    Dispatched: loaded and handed over to the carrier; departure and arrival times depend
    on the carrier's schedule, and we have no tracking or delivery time for it.
    Delivered: delivered to the customer.
    If found is False, we don't have that order.
    """
    print("check_order TOOL CALLED:", order_reference)
    order_reference = order_reference.upper()
    rows = run_query("""
        SELECT COUNT(*)
        FROM orders
        WHERE order_reference = ?;
        """, (order_reference,))
    if not rows or rows[0][0] == 0:
        return {"order_reference": order_reference, "found": False}
    else:
        row = get_order_status(order_reference)
        status = row[0] if row and row[0] is not None else "Unknown"
        delivery_date = row[1] if row and row[1] is not None else "Unknown"
        return {"order_reference": order_reference, "found": True, "status": status, "delivery_date": delivery_date}

def get_order_items(order_reference):
    rows = run_query("""
        SELECT ol.sku, p.product_name, ol.quantity_cases
        FROM orders o
        JOIN order_lines ol ON o.order_id = ol.order_id
        JOIN products p ON ol.sku = p.sku
        WHERE o.order_reference = ?;
    """, (order_reference,))
    result = []
    for r in rows:
        result.append({"sku": r[0], "product_name": r[1], "quantity_cases": r[2]})
    return result

def check_order_items(order_reference: str) -> dict:
    """Check this when searched by order reference for items. Reference format starts: ORD-*
    This is a list of items in the order for the customers.
    If found is False, we dont have that order
    """
    print("check_order_items TOOL CALLED:", order_reference)
    order_reference = order_reference.upper()
    row = run_query("""
        SELECT COUNT(*)
        FROM orders
        WHERE order_reference = ?;
        """, (order_reference,))
    if row[0][0] == 0:
        return {"order_reference": order_reference, "found": False}
    else:
        items = get_order_items(order_reference)
        return {"order_reference": order_reference, "found": True, "items": items}

ALLOWED_STATUSES = ["Expected", "Arrived", "Received"]

def get_shipment_by_status(status):
    rows = run_query("""
        SELECT ibs.shipment_id, po_reference, supplier_name, scheduled_date, booking_slot, SUM(sl.expected_cases), SUM(sl.received_cases)
        FROM inbound_shipments ibs
        JOIN shipment_lines sl ON ibs.shipment_id = sl.shipment_id
        JOIN suppliers s ON ibs.supplier_id = s.supplier_id
        WHERE ibs.status = ?
        GROUP BY ibs.shipment_id;
    """, (status,))
    result = []
    for r in rows:
        result.append({
            "shipment_id": r[0],
            "po_reference": r[1],
            "supplier_name": r[2],
            "scheduled_date": r[3],
            "booking_slot": r[4],
            "expected_cases": r[5],
            "received_cases": r[6]
        })
    return result

def check_shipment(status: str) -> dict:
    """Check this when searched by inbound shipment status.
    Arrived means arrived, but not yet unloaded, Received means already unloaded. Expected means not yet arrived.
    If found is False, we dont have that shipment
    """
    status = status.strip().capitalize()
    print("check_shipment TOOL CALLED:", status)
    rows = run_query("""
        SELECT COUNT(*)
        FROM inbound_shipments
        WHERE status = ?;
        """, (status,))
    if status not in ALLOWED_STATUSES:
        return {"error": "Not a valid status", "allowed_values": ALLOWED_STATUSES}
    if not rows or rows[0][0] == 0:
        return {"status": status, "found": False}
    else:
        shipments = get_shipment_by_status(status)
        return {"status": status, "found": True, "shipments": shipments}

def get_shipment_items(po_reference):
    rows = run_query("""
        SELECT sl.sku, product_name, ibs.po_reference, expected_cases, received_cases
        FROM shipment_lines sl
        JOIN inbound_shipments ibs ON sl.shipment_id = ibs.shipment_id
        JOIN products p ON sl.sku = p.sku
        WHERE ibs.po_reference = ?;
    """, (po_reference,))
    result = []
    for r in rows:
        result.append({
            "sku": r[0],
            "product_name": r[1],
            "po_reference": r[2],
            "expected_cases": r[3],
            "received_cases": r[4]
        })
    return result

def check_shipment_items(po_reference: str) -> dict:
    """Use this for check items in inbound shipments by PO reference. Format starts: PO-*
    If found is False, we dont have that shipment
    """
    po_reference = po_reference.upper()
    print("check_shipment_items TOOL CALLED:", po_reference)
    rows = run_query("""
        SELECT COUNT(*)
        FROM inbound_shipments
        WHERE po_reference = ?;
        """, (po_reference,))
    if not rows or rows[0][0] == 0:
        return {"po_reference": po_reference, "found": False}
    else:
        items = get_shipment_items(po_reference)
        return {"po_reference": po_reference, "found": True, "items": items}

def low_stock(threshold):
    return run_query("""
        SELECT p.sku, p.product_name, COALESCE(SUM(i.quantity_cases), 0)
        FROM products p
        LEFT JOIN inventory i ON i.sku = p.sku
        GROUP BY p.sku, p.product_name
        HAVING COALESCE(SUM(i.quantity_cases), 0) < ?
        ORDER BY COALESCE(SUM(i.quantity_cases), 0) ASC;
    """, (threshold,))

def check_low_stock(threshold: int) -> dict:
    """Use this to list products whose total stock across all locations is below a threshold.
    Quantities are in cases. A product is listed only if its total is strictly below the
    threshold (below 10 means 9 or fewer). Results are sorted from lowest to highest stock.

    Args:
        threshold: Number of cases. Products with a total stock below this number are returned.
    """
    print("check_low_stock TOOL CALLED:", threshold)
    rows = low_stock(threshold)
    if not rows:
        return {"threshold": threshold, "found": False}
    else:
        items = [{"sku": row[0], "product_name": row[1], "quantity_cases": row[2]} for row in rows]
        return {"threshold": threshold, "found": True, "items": items}

def stock_by_category(category_name):
    return run_query("""
        SELECT c.category_name, COALESCE(SUM(i.quantity_cases), 0)
        FROM categories c
        LEFT JOIN products p ON p.category_code = c.category_code
        LEFT JOIN inventory i ON i.sku = p.sku
        WHERE c.category_name LIKE ?
        GROUP BY c.category_name
        ORDER BY COALESCE(SUM(i.quantity_cases), 0) DESC, c.category_name;
    """, ("%" + category_name + "%",))

def category_names():
    rows = run_query("SELECT category_name FROM categories ORDER BY category_name;")
    return [row[0] for row in rows]

def check_stock_by_category(category_name: str) -> dict:
    """Use this to check the total stock of a product category, in cases, summed across all locations.
    The category name is matched partially and ignoring case, so one search may match
    more than one category. Returns one entry per matching category.
    A quantity of 0 means the category exists but has no stock.
    If no category matches, the result lists the valid category names in allowed_values;
    retry with one of them.

    Args:
        category_name: Full or partial category name.
    """
    print("check_stock_by_category TOOL CALLED:", category_name)
    rows = stock_by_category(category_name)
    if not rows:
        return {"category_name": category_name, "found": False,
                "allowed_values": category_names()}
    else:
        items = [{"category_name": row[0], "quantity_cases": row[1]} for row in rows]
        return {"category_name": category_name, "found": True, "items": items}