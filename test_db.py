from db import sku_exists          # importálás (import) a db.py fájlból

assert sku_exists("KV-A-0001") == True     # 1.
print("test 1 OK")

assert sku_exists("KV-X-0001") == False    # 2.
print("test 2 OK")

assert sku_exists("kv-a-0001") == True     # 3.
print("test 3 OK")