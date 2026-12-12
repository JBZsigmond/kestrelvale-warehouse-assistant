from db import sku_exists, location_exists, delete_damage, insert_damage, list_damage

assert sku_exists("KV-A-0001") == True
print("test 1 OK")

assert sku_exists("KV-X-0001") == False
print("test 2 OK")

assert sku_exists("kv-a-0001") == True
print("test 3 OK")

assert delete_damage(999) is False
print("test 4 OK")

insert_damage("2026-01-01 00:00:00", "KV-A-0001", "A-1-1", 1, "test", "picker")
new_id = list_damage(1)[0][0]
assert delete_damage(new_id) is True
assert delete_damage(new_id) is False
print("test 5 OK")

assert location_exists("A-1-1") is True
print("test 6 OK")

assert location_exists("Z-9-9") is False
print("test 7 OK")

assert location_exists("a-1-1") is True
print("test 8 OK")