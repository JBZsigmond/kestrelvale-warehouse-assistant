from rag import search_chunks

tests = [
    ("What are the opening hours?", "Opening Hours"),
    ("When is the warehouse open on Saturday?", "Opening Hours"),
    ("What is the order cut-off time for next-day delivery?", "11:30"),
    ("How long do customers have to report transit damage?", "48 hours"),
    ("What is the capital of France?", None),
    ("How many holiday days do order pickers get?", None),
]

for question, expected in tests:
    print(question)
    for r in search_chunks(question):
        hit = expected is not None and expected in r["text"]
        print("  ", r["index"], round(r["score"], 3), hit)