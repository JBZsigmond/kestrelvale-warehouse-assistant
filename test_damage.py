from damage import validate_damage

print("import OK")
assert validate_damage("KV-A-0001", 2) == None
print("test 1 OK")
assert validate_damage("KV-A-0001", 0) == "Damaged cases must be positive. nothing was written."
print("test 2 OK")

