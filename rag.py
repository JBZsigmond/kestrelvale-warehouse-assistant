import numpy as np
from google import genai
from google.genai import types
from pypdf import PdfReader
from dotenv import load_dotenv

load_dotenv()

reader = PdfReader("kestrelvale_company_base.pdf")
text = ""
for i, page in enumerate(reader.pages, start=1):
    page_text = page.extract_text()
    page_text = page_text.replace(f"Page {i}\n", "")
    text += page_text + "\n"

size, overlap = 500, 100
step = size - overlap
chunks = []
for start in range(0, len(text), step):
    chunks.append(text[start:start + size])

client = genai.Client()
res = client.models.embed_content(
    model="gemini-embedding-001",
    contents=chunks,
    config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT"),
)
chunk_vectors = [e.values for e in res.embeddings]

def cosine_similarity(a, b):
    dot_product = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    return dot_product / (norm_a * norm_b)

def search_chunks(question, k=3):
    res_q = client.models.embed_content(
        model="gemini-embedding-001",
        contents=[question],
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY"),
    )
    query_vec = res_q.embeddings[0].values
    scores = []
    for i, vec in enumerate(chunk_vectors):
        score = cosine_similarity(query_vec, vec)
        scores.append((score, i))
    top = sorted(scores, reverse=True)[:k]
    results = []
    for score, i in top:
        results.append({"index": i, "score": score, "text": chunks[i]})
    return results

MIN_SCORE = 0.65

def search_policy(question: str) -> dict:
    """Use this if the user has questions about policies,
    procedures, deadlines, opening hours or delivery windows.
    If the returned text does not answer the question, say you cannot find it in the documents.
    """
    print("search_policy TOOL CALLED:", question)
    answer = search_chunks(question)
    if answer[0]["score"] < MIN_SCORE:
        return {"found": False, "message": "No relevant policy text found."}
    sources = [{"source": r["index"], "score": r["score"], "text": r["text"]} for r in answer]
    return {"sources": sources, "found": True}


