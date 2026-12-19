import numpy as np
from google import genai
from google.genai import types
from pypdf import PdfReader
from dotenv import load_dotenv

import config

# Settings are checked before any chunking or embedding (API quota).
_config_errors = config.validate()
if _config_errors:
    raise RuntimeError("Invalid settings in config.py: " + "; ".join(_config_errors))

load_dotenv()

# Read once at import: the query must be embedded with the same model as the chunks.
embedding_model = config.EMBEDDING_MODEL

reader = PdfReader(config.POLICY_PDF_PATH)
text = ""
for i, page in enumerate(reader.pages, start=1):
    page_text = page.extract_text()
    page_text = page_text.replace(f"Page {i}\n", "")
    text += page_text + "\n"

size, overlap = config.CHUNK_SIZE, config.CHUNK_OVERLAP
step = size - overlap
chunks = []
for start in range(0, len(text), step):
    chunks.append(text[start:start + size])

client = genai.Client()
res = client.models.embed_content(
    model=embedding_model,
    contents=chunks,
    config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT"),
)
chunk_vectors = [e.values for e in res.embeddings]

def cosine_similarity(a, b):
    dot_product = np.dot(a, b)
    norm_a = np.linalg.norm(a)
    norm_b = np.linalg.norm(b)
    return dot_product / (norm_a * norm_b)

def search_chunks(question, k=None):
    if k is None:
        k = config.TOP_K
    res_q = client.models.embed_content(
        model=embedding_model,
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

def search_policy(question: str) -> dict:
    """Use this if the user has questions about policies,
    procedures, deadlines, opening hours or delivery windows.
    If the returned text does not answer the question, say you cannot find it in the documents.
    """
    print("search_policy TOOL CALLED:", question)
    answer = search_chunks(question)
    if answer[0]["score"] < config.MIN_SCORE:
        return {"found": False, "message": "No relevant policy text found."}
    sources = [{"source": r["index"], "score": r["score"], "text": r["text"]} for r in answer]
    return {"sources": sources, "found": True}


