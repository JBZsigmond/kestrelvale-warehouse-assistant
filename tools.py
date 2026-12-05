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