# Kestrelvale Warehouse Assistant
An AI assistant for a fictional wholesaler, built as a learning project to practise SQL tools and RAG (retrieval-augmented generation) with the Gemini API.

## What it does
- Looks up stock, orders and inbound shipments in an SQLite database through tools (read-only).
- Answers questions about company policies and procedures from a PDF, with source references (RAG).
- Combines both sources in one answer when a question needs it.
- Keeps a limited conversation history.

It uses a Gemini API key, so keep API limits and costs in mind.

### Example questions

> How much basmati rice do we have in stock?

We have 141 cartons of Basmati Rice (12 x 1kg) in stock (SKU: KV-A-0002).

> Which products have less than 80 cartons in stock?

Rolled Porridge Oats (KV-A-0009): 66 cartons, Clear Sandwich & Food Bags (KV-E-0011): 73 cartons, Cellulose Non-Scratch Kitchen Sponges (KV-E-0012): 75 cartons.

> How many deliveries are we expecting?

1 expected shipment with 210 cartons (PO-2026-0012).

> What are the picking wave times?

Wave 1 runs from 08:00 to 11:30, Wave 2 from 12:00 to 15:00 (Source 21).

*Answers depend on the generated sample data and may differ.*

## How it works

**SQL tools**
1. The user's question is sent to Gemini, and the model decides which tool to call.
2. For questions about stock, products, orders or shipments, it calls a Python function that reads from the SQLite database.
3. The model gets the result and answers only from that data.

**RAG (policies)**
1. The policy PDF is split into chunks of 500 characters (with a 100-character overlap), and each chunk is embedded.
2. The question is embedded too, and cosine similarity finds the 3 most similar chunks.
3. The model answers only from those chunks and cites its sources, e.g. (Source 21).

**Safety and limits**
- No tool writes to the database. The bot only prepares damage reports, and saving one needs human approval.
- Queries are parameterized (`?`), and the model never writes free SQL.
- Inputs are checked: shipment statuses use an allowlist, and an unknown SKU returns "not found" instead of an invented number. Damage reports are checked for an existing SKU and location code.

## Write operations (damage log)

- The assistant does not write to the database directly. It only prepares a damage report that is pending approval.
- A human must approve every creation or deletion of an entry in `damage_log`.
- Before preparing a report, the code checks that the SKU and the location code exist and that the quantity is greater than 0.
- The system stock can differ from the real stock, so a report is never refused because of the quantity. If the damaged cases of a product at a location (saved entries plus all pending reports) are more than the system stock there, the report is still prepared, with a warning to check the stock and both numbers. If the product has no inventory row at the location (a row with 0 cases counts as registered), the warning asks to check the location instead: it gives the damaged cases, what is registered there (or that the location is empty) and where the reported product is registered, with case numbers. Only one of the two warnings is shown. The warning is written under the chat reply by the code (the model does not get it) and is shown in the pending panel, computed each time the panel is shown. Approval works as usual.
- A possible duplicate is also only a warning. It looks at the same product at exactly the same location and reports: another pending report of the same reporter (any quantity; if one corrects the other, withdraw the older one), a pending report of someone else with a close quantity, and an entry saved in the last 24 hours with a close quantity. Quantities are close if they differ by 1 case, or by at most 10% of the larger one (`DUPLICATE_WINDOW_HOURS` and `DUPLICATE_TOLERANCE_PERCENT` in `config.py`). A match with the same quantity is `LIKELY DUPLICATE`, any other match `POSSIBLE DUPLICATE`. Pending report and saved entry IDs are numbered separately. The pending panel shows at most one short part per level with the IDs only (`LIKELY DUPLICATE: ID 5 | POSSIBLE DUPLICATE: ID 3, 6, saved ID 12`). The text under the chat reply has one sentence per level with every ID and quantity, plus one sentence about withdrawing the older report if the reporter has other waiting reports there. The text never contains another user's name or damage reason. It is shown next to a stock or location warning, under the chat reply and in the pending panel.
- The model cannot run free SQL. All writes use parameterized queries (`?`).

## Available stock

- The assistant can tell how many cases of a product are available to sell, not only the total stock.
- Available = total stock - reserved - damaged, never below 0. Reserved are the cases on orders with status Received, Picking, Picked or Staged. Damaged are the cases in saved `damage_log` entries; reports waiting for approval are not counted.
- A shortage is shown only when customer orders cannot be supplied: shortage = reserved - (total stock - damaged, never below 0), never below 0. The assistant is told to report it as urgent. Damaged cases without reserved orders are not a shortage.
- When damaged goods are removed from stock, delete their `damage_log` entry too, otherwise they are subtracted twice. With `BLOCK_OWN_REPORT_ACTIONS = True` (the default) a supervisor cannot delete their own entry: another supervisor has to do it. Where there is only one supervisor, such an entry cannot be deleted and the available stock stays lower than the real one; set the switch to `False` there.

## Web interface (demo)

- The interface contains a chat window and a collapsible "Pending damage reports" panel.
- The bot only prepares the entry. A human then approves or rejects it with the buttons provided.
- Under the reply the code, not the model, writes what really happened to a damage report, based on the tools that ran. A waiting report is listed with its ID, SKU, location, cases and warnings (for an identical report sent again, the ID of the one already waiting). If there is none, `No damage report was created by this message.` is written when the report tool refused the report (or failed), or when the model's reply contains `approv` or `jóváhagy` (in any case) and the policy search did not run; other tools do not matter. The section is not part of the model's chat memory, and the model is told not to state IDs. If the service fails after a report was prepared, the section is shown under the error message and the turn is written to `chat_log.jsonl`.
- A waiting report can be withdrawn, for example after a typo: the corrected report is a new one, so withdraw the wrong one, otherwise both can be approved. Every pending report has an ID, shown in the panel (`ID 7 | SKU | location | cases | reason | reporter`). Enter it, tick the confirmation box and click **Withdraw**; nothing is written to the database. IDs are not reused while the app runs and start at 1 again after a restart. An identical report is not added twice: the waiting one is kept with its ID. Other likely doubles get a duplicate warning (see above).
- A login is required. Users are stored in `users.db`, a separate SQLite file that is not in the repository. Passwords are stored only as salted scrypt hashes.
- The login page (`/login`) is a plain HTML form of the app itself, not Gradio's built-in login. A wrong password and an unknown username get the same message; a locked username gets its own message. After login the assistant opens at `/app/`.
- The top of the page shows "Logged in as <name>" and a **Log out** button. Logging out ends only the session of that browser; other browsers or tabs logged in with the same username stay logged in. Opening `/logout` or `/app/logout` in the address bar does not log you out; it only shows a page with the button.
- The session cookie (`kestrelvale_session`) is `HttpOnly`, `Secure` and `SameSite=Strict`, with no expiry date: the server decides when a session ends. Login and logout requests that a browser marks as coming from another website are refused.
- Session time limits (defaults, see `config.py`): a session ends after 5 minutes without a user action, and 12 hours after login even if it is in use. User actions are sending a chat message, clicking a button and loading the page; the requests the page sends by itself in the background do not count. After a timeout, loading the page leads to the login page; a click on a page that is still open only shows an error, so reload the page and log in again.
- The assistant page (`/app/`) is sent with `Cache-Control: no-store`. Some browsers (Chrome, for example) can still show the page again from their back/forward cache when you press Back after logging out, so the page carries a small script: when you leave the page and the browser keeps it in that cache, the script hides it, so it comes back hidden. When it comes back, the script asks the server whether you are still logged in and shows the page again only if you are. If you are not, or the server cannot be reached, it goes to the login page. The session cookie is also deleted when a timed-out browser is sent to the login page.
- Gradio's run history is switched off: the inputs and outputs of the runs are not kept in the browser (on a shared computer the next person could read them), and no Hugging Face storage can be connected from the app, so warehouse data is not sent to an outside service. Gradio itself removes only the stored runs of the current server start, so on every page load the same script removes all run-history entries (`gradio:run-history:...`) from the browser's local storage; nothing else stored there is touched.
- Each logged-in user has their own chat history.
- The reporter of a damage report is the logged-in user. It is filled in by the code, not by the model, so it cannot be changed by typing another name in the chat.
- The terminal chat (`python bot.py`) has no login, so it cannot prepare damage reports.
- Roles: both `staff` and `supervisor` can report damage in the chat. Only a `supervisor` can approve, reject or delete. By default a supervisor can neither approve their own report nor delete their own saved entry, so only another supervisor can do that; rejecting and withdrawing their own waiting report is allowed. With `BLOCK_OWN_REPORT_ACTIONS = False` in `config.py` a supervisor can approve and delete their own too. `staff` can withdraw only their own pending reports, a `supervisor` any of them. The check runs on the server before any change, so a denied click changes nothing and only shows a message.
- This is a demo only and must not be used with real customer data.

### Audit log

- Logins (success, failure or locked), logouts (also when a new login in the same browser replaces an open session: details `replaced by new login`), session timeouts (action `timeout`, outcome `idle` or `absolute`, details: the UTC time the session expired; a later logout or new login in that browser writes no logout row for it), created damage reports, and approve, reject, withdraw and delete clicks (`success`, `denied`, or `no_op` when nothing changed) are written to `audit.db`, a separate SQLite file that is not in the repository.
- Each row has a UTC timestamp, the username (at most 50 characters), the action, the outcome, the target (SKU or entry ID) and details. Passwords are never logged.
- For a successful delete, the details contain the whole deleted entry: time, SKU, location, cases, reporter and reason (free text). They stay in the audit log until retention removes the row. `logged_at` is local time, unlike the row's own UTC timestamp.
- For a successful reject, the details contain the whole rejected report: SKU, location, cases, reporter and reason (free text). They stay in the audit log until retention removes the row.
- A `withdraw` row has the SKU of the report as target (empty if no report was found) and its details start with `report_id=` (if an ID was entered). For a successful withdrawal they also contain the whole report, as for a reject. The `report_created` row has no ID.
- The app only adds rows; it never changes or removes them. Rows older than 12 months are removed only by `python retention.py`, run by hand after a backup (see "Log retention"). If writing the log fails, a warning is printed and the action still runs.
- Login lockout: after 5 failed logins for the same username within 15 minutes, that username is locked. Further logins are refused, even with the right password, and are logged as `locked` (these do not count as failures). The lock ends when the oldest of those failures is more than 15 minutes old. If `audit.db` cannot be read, all logins are refused.

### Known limitations

- The "no damage report" line is decided by two word parts when the report tool did not run. It is missing if the model claims a report without them (for example "The report is ready."), or after a policy search. It can appear under a reply that only mentions approval (for example about who approves reports). A report exists only if the reply has a section with its ID, or it is listed in the pending panel.
- The duplicate warning misses goods moved and reported again at another location, and a report with a mistyped SKU or location. The 24 hours are counted in local time, so they are an hour longer or shorter around a clock change.
- The pending damage reports are one shared queue kept in memory: when the app is shut down, the reports still waiting for approval are lost. **Approve first** and **Reject first** always act on the first report. On shutdown (Ctrl+C) the app waits at most 10 seconds for open connections, for example a page that is still open.
- The buttons are shown to every user; staff users get a "not allowed" message when they click one they may not use.
- Several browser tabs logged in with the same username share one chat history.
- The app itself serves plain HTTP on `127.0.0.1:7860`, so without an HTTPS proxy in front of it (for example Tailscale Serve) the login is only suitable on your own machine. The session cookie is `Secure`: browsers keep it over HTTPS and on `http://localhost` / `http://127.0.0.1`; if a browser does not, login leads straight back to the login page.
- Sessions are kept in memory: when the app restarts, everyone is logged out. For the same reason the server must run as a single process.
- There is no warning before a session times out. The `timeout` audit row is written only by the next request to the app (from any user), so it can appear later than the timeout itself; its details give the time the session really expired.
- After a timeout, a page that is still open keeps showing what was on it (for example the chat) until the next click or reload; only the actions stop working.
- When the page loses its connection to the server and reloads itself, that reload counts as a user action.
- The Back-button check runs in the browser: with JavaScript switched off, or for the short moment before the script runs, a page shown again from the back/forward cache can still show its old content. Nothing on it works without a valid session.
- Because the cookie is `SameSite=Strict`, opening the app from a link on another website (for example a chat message) shows the login page even if you are logged in; open it from a bookmark or the address bar instead.
- The audit log can only be viewed outside the app (for example with an SQLite viewer). It is a plain local file, so anyone with access to the file could change it.
- The login lockout is per username, not per IP address. Anyone who can reach the login page can lock out any username for 15 minutes by entering a wrong password 5 times, and there is no limit on how many different usernames one address can try.
- With `BLOCK_OWN_REPORT_ACTIONS = True` (the default), a supervisor's own report at the front of the queue blocks the reports behind it until another supervisor approves it, or it is rejected or withdrawn.
- **Approve first** and **Reject first** act on the report that is first on the server at the moment of the click. This can differ from what a panel that was refreshed earlier shows, for example after the first report was withdrawn.
- A supervisor should click **Refresh** before approving or rejecting.
- The final solution will be a button on each row that works by ID; it is a separate task.
- Backups are local only: they are not encrypted (they contain the password hashes and the audit log), there is no automatic schedule (run `python backup.py` yourself), and no copy is kept off the machine. A backup folder on the same physical disk does not protect against a disk failure.
- If a restore stops part way (for example a file is locked), the live files can be a mix of old and new; restore the safety backup it names.
- Log retention runs only by hand. Audit rows it deletes stay in the backups for up to 7 more backups (longer if an old backup folder cannot be deleted; a `WARNING` names it); restoring an older backup brings them back, so run `python retention.py` again after a restore.
- If `audit.db` cannot be compacted because it is locked or the disk is full, the `incomplete` audit row can be missing too (writing it can fail for the same reason); the message on the screen and exit code 1 still show it.
- Chat log lines deleted by retention are gone: `chat_log.jsonl` is not part of the backups.
- Chat log timestamps are local time without a time zone (the audit log uses UTC), so around a daylight saving change the 30-day limit can be off by an hour.

## Backup and restore

`kestrelvale_warehouse.db`, `users.db` and `audit.db` can be backed up and restored with two scripts. Both copy with SQLite's own backup function, not by copying files, and check every copy with `PRAGMA integrity_check`.

1. Create an empty folder **outside** the repository and set it in `.env` (see `.env.example`):

   ```
   KESTRELVALE_BACKUP_DIR=C:\path\outside\the\repo\kestrelvale-backups
   ```

   If the variable is missing, the folder does not exist or it is inside the repository, nothing is written and the script exits with code 1.

2. Make a backup:

   ```
   python backup.py
   ```

   Each run makes a new folder named after the time in **UTC**, for example `2026-12-19_121530`. If any database is missing or any copy fails the check, the run fails and old backups are not touched. After a successful run only the newest 7 backup folders are kept; other files and folders in the backup folder are never deleted. If an old backup folder cannot be deleted (for example a file in it is open), the new backup is still good: the script prints a `WARNING` with the folder name, exits with code 0, and the next backup tries to delete the folder again. Such a folder may already be missing files; `restore.py` refuses it then.

3. Restore a backup (stop the app first; `Get-Process python` shows running Python processes):

   ```
   python restore.py 2026-12-19_121530
   ```

   It asks you to type `YES`. It checks the chosen backup first, then saves the current state as a new backup (so the restore can be undone with `python restore.py <that folder>`), then overwrites the three databases and adds a `restore` row to the audit log. If a live database is missing or damaged, the safety backup keeps what it can and gets an `INCOMPLETE.txt` file; such a folder cannot be restored with `restore.py`.

## Log retention

Both logs contain usernames and free text, so they are not kept forever:

| Log | Kept for | Why |
| --- | --- | --- |
| `chat_log.jsonl` (chat questions and answers) | 30 days | Enough to debug problems and check answer quality. |
| `audit.db` (logins and damage report actions) | 12 months | Needed for later investigations, for example a stock difference found at the yearly inventory count. |

- `python retention.py --check` only prints reminders (or `nothing due`). It deletes and writes nothing. The app prints the same reminders when it starts: when a log has entries more than 7 days past its limit, when `KESTRELVALE_BACKUP_DIR` is not set, or when the newest complete backup is older than 7 days.
- `python retention.py` (stop the app first) shows how many entries would be deleted and asks you to type `YES`. It then makes a backup with `backup.py`; if that fails, nothing is deleted. An old backup folder that cannot be deleted is only a `WARNING`; the run continues. Next it deletes audit rows older than 12 months (and compacts `audit.db`, so the deleted data leaves the file) and chat log lines older than 30 days, and adds a `retention` row to the audit log. Chat log lines that cannot be read (no valid timestamp) are kept and counted. If only the compacting fails, the rest of the run is still done, but the deleted audit data can still be read in the file: the `retention` row gets the outcome `incomplete`, and the script says what to do and exits with code 1.
- `python retention.py --compact` (stop the app first) finishes such a run: it only compacts `audit.db`, deletes no rows and asks nothing. On success it adds a `retention` row with the outcome `compacted`; if it fails, it prints the reason and exits with code 1.

## Settings

Values that may differ per customer are in `config.py`: login lockout, session time limits, whether a supervisor is blocked from approving or deleting their own reports, the shutdown wait, number of backups kept, retention days and reminders, the time window and quantity tolerance of the duplicate warning, the chat model and its retries, the policy PDF and the RAG settings (chunk size, overlap, number of chunks, minimum score). The numbers in this README are the default values; they can be changed in `config.py`. Each value has a short comment there. The app and the terminal chat check the settings when they start and do not start if a value is invalid.

## Data & limitations

- All data is fictional (company, products, orders, policies).
- The bot has no tool that returns phone numbers or email addresses.
- It uses a Gemini API key on the free tier, which is only suitable for fictional data. Real customer data would require a paid plan and a review of Google's current terms.
- Answers can be wrong, so important information should always be checked.
- This is a learning project and not production software. Before real use, legal and data protection advice is needed.

## Setup

Tested with Python 3.15.2 on Windows (PowerShell).

1. Clone the repository and enter the folder:

   ```
   git clone https://github.com/JBZsigmond/kestrelvale-warehouse-assistant.git
   cd kestrelvale-warehouse-assistant
   ```

2. Install the dependencies:

   ```
   pip install -r requirements.txt
   ```

3. Create a file named `.env` in the project folder (copy `.env.example`) and put your Gemini API key in it:

   ```
   GEMINI_API_KEY=your-key-here
   ```

   You can get a key in Google AI Studio. The key must never be committed: `.env` is listed in `.gitignore`.
   This project uses a free-tier key, so use it **with fictional data only**.

   If the key is ever leaked (committed, in a screenshot, pasted somewhere), delete it in Google AI Studio immediately, create a new one and update `.env`. **Removing it from the git history is not enough on its own.**

4. Create a login for the web interface:

   ```
   python create_user.py
   ```

   It asks for a username, a role (`staff` or `supervisor`) and the password twice. The password is not shown while you type. An existing username is never overwritten. Run it again for each user.

5. Start the web interface:

   ```
   python app.py
   ```

   The app runs on `http://127.0.0.1:7860` (only on this machine). Open it in your browser: you are sent to the login page, and after login to the assistant at `/app/`. Use the **Log out** button at the top to log out. If there are no users yet, `app.py` prints a warning. If port 7860 is already in use, the app does not start.
   The first start takes a moment: the company policy PDF is split into chunks and embedded through the API when `rag.py` is imported, which also uses API quota.

### Optional

- Terminal chat instead of the web interface: `python bot.py` (type `vége` to quit).
- Tests are plain scripts, for example `python test_db.py`. They run on their own temporary database (`fixtures.py`); only `test_smoke.py` reads `kestrelvale_warehouse.db`, read-only.
- Regenerate the database:

  ```
  python create_db.py
  ```

  It asks for confirmation, then deletes the existing database, including `damage_log`. Order and shipment dates depend on the day you run it, so example answers may differ. You do not need this for normal use: a ready database is in the repository.

---

*`DC_database.ipynb` is the archived original Colab version. It is outdated; the `.py` files are the source of truth.*
