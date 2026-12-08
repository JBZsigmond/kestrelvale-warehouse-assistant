from rag import search_policy

good = search_policy("What are the opening hours?")
bad = search_policy("What is the capital of France?")

assert good["found"] == True
assert len(good["sources"]) == 3
print("test_rag 1 OK")

assert bad["found"] == False
assert "sources" not in bad
print("test_rag 2 OK")