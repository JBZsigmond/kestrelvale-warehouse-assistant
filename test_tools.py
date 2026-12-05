from tools import find_product
from tools import check_stock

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