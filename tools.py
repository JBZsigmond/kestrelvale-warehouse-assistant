from db import run_query

def get_stock(sku):
    return run_query("""
        SELECT SUM(quantity_cases)
        FROM inventory
        WHERE sku = ?;
    """, (sku,))

def check_stock(sku: str) -> dict:
    """Check this for SKU searches. SKU format is "**-*-****".
    if found is False, we dont have that product."""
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

def find_product(name: str) -> dict:
    """Search products by name. Use this when the user gives a product name
    (not a SKU). Returns matching products with their SKU. Use the SKU
    with check_stock to look up stock."""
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
    Received means arrived, but not yet picked, Picked means ready for dispatch.
    Dispatched means ready for delivery, Delivered means already delivered.
    This is the status of the customers orders.
    If found is False, we dont have that order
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
    