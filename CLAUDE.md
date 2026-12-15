# CLAUDE.md

Kestrelvale Warehouse Assistant: a learning project for a fictional wholesaler. A Gemini chatbot answers stock, order and shipment questions from SQLite through tools, answers policy questions from a PDF (RAG), and prepares damage reports that a human approves.

## Files
- `app.py`: Gradio web UI (chat, approve/reject damage reports, delete saved entries)
- `bot.py`: Gemini client, system instructions, tool list, chat memory, logging to `chat_log.jsonl`; terminal chat
- `tools.py`: read-only SQL tools the model calls
- `damage.py`: damage report validation, pending queue, approve/reject/delete
- `db.py`: SQLite access, including all writes to `damage_log`
- `rag.py`: chunks and embeds the policy PDF at import, `search_policy`
- `test_db.py`, `test_tools.py`, `test_damage.py`, `test_report.py`, `test_rag.py`: tests (plain scripts)
- `eval_rag.py`: prints retrieval scores for sample questions
- `eval_damage.py`: checks how often the model creates a damage report
- `create_db.py`: regenerates the database from scratch (deletes the existing one after confirmation; order and shipment dates depend on the run date)

## Run (from the repo root; paths are relative)
- Install: `pip install -r requirements.txt`; put `GEMINI_API_KEY` in `.env` (see `.env.example`)
- Web UI: `python app.py`
- Terminal chat: `python bot.py` (type `vége` to quit)
- Tests: `python <test file>`, e.g. `python test_tools.py`
- Never run `create_db.py`.

## API quota
- Uses quota: `app.py`, `bot.py`, `test_rag.py`, `eval_rag.py`, `eval_damage.py` (5 chat runs per active case). Anything importing `rag` or `bot` embeds the PDF at import.
- No quota: `test_db.py`, `test_tools.py`, `test_damage.py`, `test_report.py`

## Rules
- Never read, print or commit `.env`.
- The model never writes to the database; saving needs human approval.
- All SQL uses `?` parameters.
- After tests that write to the database (`test_db.py`), run: `git restore kestrelvale_warehouse.db`
- Ask before installing packages, committing or pushing.
- Explain each change in Hungarian before making it.
- Do not open `DC_database.ipynb`: it is an outdated notebook version. The `.py` files are the source of truth.
