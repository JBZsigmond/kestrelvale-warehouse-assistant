from tools import find_product, check_stock, get_order_status, check_order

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