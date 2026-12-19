# CLAUDE.md

Kestrelvale Warehouse Assistant: a learning project for a fictional wholesaler. A Gemini chatbot answers stock, order and shipment questions from SQLite through tools, answers policy questions from a PDF (RAG), and prepares damage reports that a human approves.

## Files
- `config.py`: tunable settings per customer (login lockout, session timeouts `IDLE_TIMEOUT_MINUTES` / `ABSOLUTE_TIMEOUT_HOURS` (idle <= absolute * 60), backups kept, retention days, chat model, retries, RAG chunking/threshold, policy PDF); `validate()` returns a list of problems (empty = OK), never raises
- `app.py`: Gradio web UI (chat with per-user history, approve/reject damage reports, delete saved entries, "Logged in as" text and a static `<form>` logout button); mounted at `/app` by `web_auth.build_app(demo)` and run with `uvicorn.run(..., host="127.0.0.1", port=7860)` (one process); runs `config.validate()` first and does not start on errors; at start prints `retention.check_status()` reminders
- `bot.py`: Gemini client, system instructions, per-call tool list, chat memory, logging (with username) to `chat_log.jsonl`; terminal chat (no login, no damage report tool); runs `config.validate()` before importing `rag` and exits on errors
- `auth.py`: users in `users.db` (separate SQLite file, gitignored), scrypt password hashes, `create_user`, `verify_login`, `get_role`, `ALLOWED_ROLES`
- `permissions.py`: `check_permission` (only supervisors approve/reject/delete; no approving your own report; default deny) and `guarded_*` wrappers that `app.py` calls before any change; they also write the audit log
- `audit.py`: append-only audit log in `audit.db` (separate SQLite file, gitignored): `log_event` (never raises), `list_events`, `check_login` (returns `"success"` / `"failure"` / `"locked"`; runs under a `threading.Lock`; a failing lockout check gives `"failure"`), `audited_login` (`check_login(...) == "success"`). `AUDIT_DB_PATH` is read at call time; login lockout by username (`MAX_FAILED_LOGINS`, `LOCKOUT_WINDOW_MINUTES` in `config.py`)
- `sessions.py`: in-memory login sessions under a `threading.Lock` (token `secrets.token_urlsafe(32)` -> username, `created_at`, `last_activity` in UTC; `now=None` for tests); does not import `audit`. `create_session`; `check_session(token, now, touch=False)` and `end_session(token, now)` both return `(username or None, [Expired(username, reason, expired_at)])`: every call first removes ALL expired sessions and returns them (each exactly once), then looks up the token; `touch=True` updates `last_activity` only after that check, so an expired session is never revived; `end_session` gives no username for a session that has just expired. Expired: `now - last_activity > IDLE_TIMEOUT_MINUTES` or `now - created_at > ABSOLUTE_TIMEOUT_HOURS` (exactly at the limit still valid); the reason is the limit passed first (tie: `"absolute"`), `expired_at` its moment. Empty after a restart
- `web_auth.py`: `build_app(demo)`: FastAPI app with GET/POST `/login` (own HTML form, `audit.check_login`, always 303 to `/app/`), POST `/logout` (ends this session only, `logout` audit row), GET `/logout` and GET `/app/logout` (confirmation page only, registered before the mount), CSRF check (`Sec-Fetch-Site` not `same-origin`/`none` -> 403), `LoginRedirectMiddleware` (logged-out page load under `/app` -> 303 `/login`, deleting a leftover session cookie; API calls keep Gradio's 401; GET/HEAD `/app` and `/app/` HTML responses get `Cache-Control: no-store` by changing only the start message, streams are never wrapped), Gradio mounted at `/app` with `current_username` as `auth_dependency` and `run_history=False` (no runs in the browser's localStorage, no Hugging Face bucket) and `head=PAGE_HEAD` (a script, because Chrome's back/forward cache ignores no-store: on `pagehide` with `event.persisted` it hides the page (it goes into the cache hidden); on `pageshow` with `event.persisted` it keeps it hidden, fetches `/app/gradio_api/user` (`cache: "no-store"`; only a check, not activity) and goes to `/login` unless it gets a username or if the fetch fails; on every load it removes all `gradio:run-history:` localStorage keys, because Gradio removes only the current app_id's key; no other key). Session activity: only `ACTIVITY_REQUESTS` (POST `/app/gradio_api/queue/join`, GET `/app/`) call `check_session(touch=True)`; heartbeat, `/config`, `/info` and everything else only check. Every expired session returned by `sessions` gets exactly one audit row (`action="timeout"`, outcome `idle`/`absolute`, details = expiry time, UTC ISO); a logout or new login with an expired session writes no logout row. The clock is the module-level `utc_now()` (tests replace `web_auth.utc_now`). Gradio calls `current_username` in its event loop, so a timeout audit write briefly blocks other requests (accepted). Cookie `kestrelvale_session` (HttpOnly, Secure, SameSite=Strict, path=/, no Max-Age). A new login ends an open session in that browser and logs it (`replaced by new login`). Sessions are in memory, so uvicorn must run with one process (workers=1). Does not import `bot` (no quota)
- `create_user.py`: run by hand to create a login (asks for the password with getpass)
- `backup.py`: run by hand; copies the 3 DBs (`db.DB_PATH`, `auth.USERS_DB_PATH`, `audit.AUDIT_DB_PATH`, read at call time) with `Connection.backup()` into a UTC-timestamped folder under `KESTRELVALE_BACKUP_DIR` (fails closed if unset or inside the repo), runs `integrity_check`, keeps the newest backups (count: see `config.py`). `allow_incomplete=True` (only for restore's safety backup) skips missing files, raw-copies damaged ones and writes `INCOMPLETE.txt`
- `restore.py`: run by hand with a backup folder name; asks for `YES`, checks the backup, saves the current state first (no retention), restores with `Connection.backup()`, writes a `restore` audit row; refuses folders with `INCOMPLETE.txt`
- `retention.py`: run by hand; asks for `YES`, runs `backup.run_backup()` first (fails closed), deletes old audit rows (then `VACUUM`) and old `chat_log.jsonl` lines (days: see `config.py`; binary mode, kept lines byte for byte, temp file + `os.replace`), writes a `retention` audit row. `--check` / `check_status(now, environ)`: reminder texts only, never raises, never writes (audit.db opened `mode=ro`). `CHAT_LOG_PATH` must match `bot.py`. The only code that deletes audit rows
- `tools.py`: read-only SQL tools the model calls
- `damage.py`: damage report validation, pending queue, approve/reject/delete; `make_damage_tool(username)` builds the model tool, the reporter is always the logged-in user
- `db.py`: SQLite access, including all writes to `damage_log`
- `rag.py`: chunks and embeds the policy PDF at import (settings read once at import, after `config.validate()`, which raises `RuntimeError` on errors), `search_policy`
- `fixtures.py`: not a test; `setup_test_db()` builds a small hand-made database in a temporary folder and points `db.DB_PATH` to it, `cleanup_test_db()` restores it, `file_hash()` gives a file's sha256. From `create_db.py` it imports only `get_connection` and `create_tables`; `main()` is never called
- `test_db.py`, `test_tools.py`, `test_damage.py`, `test_report.py`, `test_auth.py`, `test_permissions.py`, `test_audit.py`, `test_rate_limit.py`, `test_backup.py`, `test_retention.py`, `test_smoke.py`, `test_config.py`, `test_sessions.py`, `test_web_auth.py`, `test_rag.py`: tests (plain scripts)
- `test_config.py`: `config.validate()` rules, no `from config import` and no hard-coded settings in the source, settings read at call time; does not import `bot` or `rag`
- `test_web_auth.py`: FastAPI `TestClient` (`base_url="https://testserver"`) on a tiny `gr.Blocks`, not `app.py`; temporary `audit.db` and `users.db`; the timeout part replaces `web_auth.utc_now` with a test clock and pins the timeout settings, then restores both; never opens a real heartbeat stream (it never ends, and some starlette TestClient versions wait for the whole response): `heartbeat()` calls `web_auth.current_username` directly with a starlette `Request` (heartbeat path, session cookie header); `_with_no_store` and the middleware's PAGE_PATHS-only wrapping are tested directly with ASGI messages; the `/app/` HTML must carry `PAGE_HEAD` (markers, the exact `pagehide` listener, Gradio's `toorjson` form, `/app/config` head); the browser behaviour of the script is tested by hand; checks the repo's real `audit.db` / `users.db` only with `os.path.exists` / `os.stat`, never reads them
- `test_smoke.py`: read-only invariant checks on the real database (no counts from the current data); fails if the file is missing, checks with sha256 that it did not change
- `eval_rag.py`: prints retrieval scores for sample questions
- `eval_damage.py`: checks how often the model creates a damage report
- `create_db.py`: regenerates the database from scratch (deletes the existing one after confirmation; order and shipment dates depend on the run date)

## Run (from the repo root; paths are relative)
- Install: `pip install -r requirements.txt`; put `GEMINI_API_KEY` in `.env` (see `.env.example`)
- Web UI: `python app.py`, then open `http://127.0.0.1:7860/` (redirects to `/login`, after login to `/app/`)
- Terminal chat: `python bot.py` (type `vége` to quit)
- Tests: `python <test file>`, e.g. `python test_tools.py`
- Never run `create_db.py` or `create_user.py`.
- Never run `backup.py` or `restore.py`; they read `users.db` and `audit.db` and restore overwrites real data.
- Never run `retention.py`, also not with `--check`; it reads `audit.db` and deletes real data.

## API quota
- Uses quota: `app.py`, `bot.py`, `test_rag.py`, `eval_rag.py`, `eval_damage.py` (5 chat runs per active case). Anything importing `rag` or `bot` embeds the PDF at import.
- No quota: `test_db.py`, `test_tools.py`, `test_damage.py`, `test_report.py`, `test_auth.py`, `test_permissions.py`, `test_audit.py`, `test_rate_limit.py`, `test_backup.py`, `test_retention.py`, `test_smoke.py`, `test_config.py`, `test_sessions.py`, `test_web_auth.py`

## Rules
- Never read, print or commit `.env`.
- The model never writes to the database; saving needs human approval.
- The reporter of a damage report is set by the code from the logged-in user; the model never provides it.
- Never put real passwords in code, tests or docs; never read or commit `users.db` or `audit.db`.
- Tests that call the damage tool or `guarded_*` must point `audit.AUDIT_DB_PATH` (and `db.DB_PATH` when they write) to a temporary file, so no `audit.db` is created in the repo folder.
- All SQL uses `?` parameters.
- Tunable settings live in config.py; modules read them as config.NAME at call time (no 'from config import', no default arguments)
- Tests use their own fixture database (fixtures.py); only test_smoke.py reads the real database, read-only.
- Permission checks run in the server-side handler before any change; hiding a button is not enough.
- Gradio events in `app.py` stay queued (no `queue=False`): only queue/join counts as session activity, `queue=False` events go via `/run/...` and would not keep a session alive.
- Ask before installing packages, committing or pushing.
- Explain each change in Hungarian before making it.
- Do not open `DC_database.ipynb`: it is an outdated notebook version. The `.py` files are the source of truth.
