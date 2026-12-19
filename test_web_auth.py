"""Tests for web_auth.py: our own login and logout around a tiny Gradio app (not app.py).
No API quota: bot and rag are not imported. Uses temporary audit.db and users.db.
The session timeout part replaces web_auth.utc_now with a test clock and restores it."""
import asyncio
import os
import shutil
import tempfile
from datetime import datetime, timedelta, timezone

import gradio as gr
from fastapi.testclient import TestClient
from starlette.requests import Request

import audit
import auth
import config
import sessions
import web_auth

GOOD_PW = "test-only-pw-1"  # test values, not real passwords
BAD_PW = "wrong-test-pw"
UNKNOWN_NAME = "ghost-name-7d3f"
REPO_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_FILES = ("audit.db", "users.db")
CROSS_SITE = {"Sec-Fetch-Site": "cross-site"}
HTML_ACCEPT = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}


def repo_file_state():
    """Existence and os.stat (size, mtime) of the real files; their content is never read."""
    state = {}
    for name in REPO_FILES:
        path = os.path.join(REPO_DIR, name)
        if os.path.exists(path):
            info = os.stat(path)
            state[name] = (info.st_size, info.st_mtime_ns)
        else:
            state[name] = None
    return state


repo_before = repo_file_state()


def whoami(request: gr.Request):
    return request.username


with gr.Blocks() as demo:
    who_box = gr.Textbox()
    gr.Button("Who am I").click(whoami, outputs=who_box, api_name="whoami", queue=False)
    gr.Button("Ping").click(whoami, outputs=who_box, api_name="ping")  # queued: goes via queue/join

PING_FN = next(index for index, fn in demo.fns.items() if fn.api_name == "ping")
MIN = timedelta(minutes=1)
SEC = timedelta(seconds=1)


def new_client():
    # https base URL: otherwise the Secure cookie is not sent back.
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def login(client, username, password, headers=None):
    return client.post("/login", data={"username": username, "password": password}, headers=headers)


def session_cookie_headers(response):
    return [value for value in response.headers.get_list("set-cookie")
            if value.startswith(web_auth.SESSION_COOKIE + "=")]


def token_of(client):
    return client.cookies.get(web_auth.SESSION_COOKIE)


def who(client):
    response = client.post("/app/gradio_api/run/whoami", json={"data": []})
    return response.status_code, (response.json().get("data") if response.status_code == 200 else None)


def latest():
    return audit.list_events(limit=1)[0]


def event_count():
    return len(audit.list_events(limit=100000))


def session_user(token):
    """The username of a session at web_auth's current time, checked without marking activity."""
    return sessions.check_session(token, now=web_auth.utc_now())[0]


def join(client):
    """A user action: a queued Gradio event (chat, button, demo.load) is sent to queue/join."""
    response = client.post("/app/gradio_api/queue/join",
                           json={"data": [], "fn_index": PING_FN, "session_hash": "timeout-test"})
    return response.status_code


def heartbeat(client):
    """What Gradio's heartbeat endpoint does with our session: it calls the auth_dependency
    (web_auth.current_username) once, then streams "ALIVE" forever. The stream is not opened here:
    with some starlette versions the TestClient waits for the whole response and would hang.
    Returns the username the call found (None if the session is not valid)."""
    token = token_of(client)
    headers = [(b"cookie", f"{web_auth.SESSION_COOKIE}={token}".encode())] if token else []
    scope = {"type": "http", "method": "GET", "path": "/app/gradio_api/heartbeat/timeout-test",
             "query_string": b"", "headers": headers}
    return web_auth.current_username(Request(scope))


def run_send(wrap, messages):
    """Pass ASGI messages through wrap(send) and return what reached the real send."""
    sent = []

    async def send(message):
        sent.append(message)

    async def main():
        wrapped = wrap(send)
        for message in messages:
            await wrapped(message)

    asyncio.run(main())
    return sent


def middleware_wraps(method, path):
    """True if LoginRedirectMiddleware hands the inner app a wrapped send for this request
    (no Accept: text/html, so no login redirect and no session lookup happens)."""
    received = []

    async def inner_app(scope, receive, send):
        received.append(send)

    async def receive():
        return {"type": "http.request", "body": b""}

    async def original_send(message):
        pass

    scope = {"type": "http", "method": method, "path": path, "query_string": b"", "headers": []}
    asyncio.run(web_auth.LoginRedirectMiddleware(inner_app)(scope, receive, original_send))
    return received[0] is not original_send


def page_status(client):
    return client.get("/app/", headers=HTML_ACCEPT).status_code


def timeout_rows():
    return [row[2:7] for row in audit.list_events(limit=100000) if row[3] == "timeout"]


def rows_since(count):
    """(username, action, outcome, target, details) of the rows added after `count` rows, oldest first."""
    rows = audit.list_events(limit=100000)
    return [row[2:7] for row in reversed(rows[:len(rows) - count])]


temp_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
original_users_path = auth.USERS_DB_PATH
original_utc_now = web_auth.utc_now
original_timeouts = (config.IDLE_TIMEOUT_MINUTES, config.ABSOLUTE_TIMEOUT_HOURS)
audit.AUDIT_DB_PATH = os.path.join(temp_dir, "audit.db")
auth.USERS_DB_PATH = os.path.join(temp_dir, "users.db")
sessions._sessions.clear()
try:
    auth.create_user("boss", GOOD_PW, "supervisor", db_path=auth.USERS_DB_PATH)
    auth.create_user("other", GOOD_PW, "staff", db_path=auth.USERS_DB_PATH)
    auth.create_user("locky", GOOD_PW, "staff", db_path=auth.USERS_DB_PATH)
    app = web_auth.build_app(demo)

    # --- login page ---
    anon = new_client()
    response = anon.get("/login")
    assert response.status_code == 200
    assert '<form method="post" action="/login">' in response.text
    assert web_auth.login_message() in response.text
    assert response.headers["cache-control"] == "no-store"
    print("test GET /login shows the form and the lockout text OK")

    # --- not logged in: page loads go to /login, API calls get 401 ---
    assert anon.get("/").headers["location"] == "/login"
    for path in ("/app/", "/app"):
        response = anon.get(path, headers=HTML_ACCEPT)
        assert (response.status_code, response.headers["location"]) == (303, "/login"), path
    response = anon.post("/app/gradio_api/queue/join",
                         json={"data": [], "fn_index": 0, "session_hash": "test"})
    assert response.status_code == 401
    assert who(anon)[0] == 401
    assert anon.get("/app/gradio_api/info").status_code == 401
    assert anon.get("/app/", headers={"Accept": "application/json"}).status_code == 401
    assert anon.get("/logout").headers["location"] == "/login"
    print("test logged out: page -> /login, API -> 401 OK")

    # --- successful login: 303 to /app/, cookie name and attributes ---
    client_a = new_client()
    response = login(client_a, "boss", GOOD_PW)
    assert (response.status_code, response.headers["location"]) == (303, "/app/")
    cookies = session_cookie_headers(response)
    assert len(cookies) == 1, response.headers.get_list("set-cookie")
    attributes = [part.strip().lower() for part in cookies[0].split(";")[1:]]
    assert "httponly" in attributes and "secure" in attributes, attributes
    assert "samesite=strict" in attributes and "path=/" in attributes, attributes
    assert not any(a.startswith(("max-age", "expires", "domain")) for a in attributes), attributes
    token_a = token_of(client_a)
    assert session_user(token_a) == "boss"
    assert latest()[2:5] == ("boss", "login", "success")
    print("test login: 303 /app/, cookie kestrelvale_session HttpOnly Secure SameSite=Strict Path=/ OK")

    # --- logged in: /login and / go to /app/, the page loads, gr.Request.username is the user ---
    assert client_a.get("/login").headers["location"] == "/app/"
    assert client_a.get("/").headers["location"] == "/app/"
    assert client_a.get("/app/", headers=HTML_ACCEPT).status_code == 200
    assert who(client_a) == (200, ["boss"])
    assert client_a.get("/app/gradio_api/user").json() == "boss"
    print("test logged in: app loads, gr.Request.username is the logged-in user OK")

    # --- the /app/ page is not kept in the cache ---
    response = client_a.get("/app/", headers=HTML_ACCEPT)
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == "no-store"
    print("test /app/ page has Cache-Control: no-store OK")

    # --- _with_no_store: only an HTML start message is changed, the body passes unchanged ---
    stream_start = {"type": "http.response.start", "status": 200,
                    "headers": [(b"content-type", b"text/event-stream; charset=utf-8")]}
    html_start = {"type": "http.response.start", "status": 200,
                  "headers": [(b"content-type", b"text/html; charset=utf-8"),
                              (b"cache-control", b"public, max-age=60")]}
    body = {"type": "http.response.body", "body": b"data: ALIVE\n\n", "more_body": True}
    sent = run_send(web_auth._with_no_store, [stream_start, body, html_start])
    assert sent[0]["headers"] == [(b"content-type", b"text/event-stream; charset=utf-8")]
    assert sent[1] is body and sent[1]["body"] == b"data: ALIVE\n\n"
    assert sent[2]["headers"] == [(b"content-type", b"text/html; charset=utf-8"),
                                  (b"cache-control", b"no-store")]
    print("test _with_no_store: event-stream unchanged, HTML gets no-store, body passed on unchanged OK")

    # --- the middleware wraps send only for GET/HEAD on PAGE_PATHS ---
    assert web_auth.PAGE_PATHS == ("/app", "/app/")
    for method, path, wrapped in (
            ("GET", "/app/", True), ("HEAD", "/app/", True), ("GET", "/app", True),
            ("POST", "/app/", False), ("GET", "/app/gradio_api/heartbeat/x", False),
            ("GET", "/app/gradio_api/queue/data", False), ("POST", "/app/gradio_api/queue/join", False),
            ("GET", "/app/gradio_api/info", False), ("GET", "/login", False)):
        assert middleware_wraps(method, path) is wrapped, (method, path)
    print("test the middleware wraps send only for GET/HEAD /app and /app/ OK")

    # --- Gradio's run history is off (gradio/routes.py run_history route and run-history routes,
    #     blocks.py config "run_history"): nothing kept in the browser, no bucket can be connected ---
    assert client_a.get("/app/gradio_api/runs", headers=HTML_ACCEPT).status_code == 404
    assert client_a.post("/app/gradio_api/run-history/connect",
                         json={"bucket_id": "someone/bucket"}).status_code == 404
    app_config = client_a.get("/app/config").json()
    assert app_config["run_history"] is False and "runs" not in app_config["footer_links"]
    print("test run history is off: /runs 404, no run-history routes, config run_history False OK")

    # --- the page head script: mount_gradio_app(head=...) sets blocks.head (gradio/routes.py:2996),
    #     it goes into the config (blocks.py:2832) that the page embeds with toorjson
    #     (templates/frontend/index.html:76), and the frontend adds it to <head> ---
    page_html = client_a.get("/app/", headers=HTML_ACCEPT).text
    for marker in ("pagehide", "pageshow", "persisted", "/login", "gradio:run-history:"):
        assert marker in web_auth.PAGE_HEAD and marker in page_html, marker
    # pagehide hides the page as it goes into the back/forward cache
    assert ('window.addEventListener("pagehide", function (event) {\n'
            '    if (event.persisted) document.documentElement.style.visibility = "hidden";\n'
            '  });') in web_auth.PAGE_HEAD
    assert str(gr.routes.toorjson(web_auth.PAGE_HEAD)) in page_html
    assert client_a.get("/app/config").json()["head"] == web_auth.PAGE_HEAD
    print("test /app/ page carries the back/forward cache and run-history cleanup script OK")

    # --- wrong password and unknown name: exactly the same answer ---
    wrong = login(new_client(), "boss", BAD_PW)
    unknown = login(new_client(), UNKNOWN_NAME, BAD_PW)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.text == unknown.text
    assert web_auth.FAILED_LOGIN_TEXT in wrong.text
    assert UNKNOWN_NAME not in unknown.text
    assert not session_cookie_headers(wrong) and not session_cookie_headers(unknown)
    assert latest()[2:5] == (UNKNOWN_NAME, "login", "failure")
    print("test wrong password and unknown name give the same answer, name not echoed OK")

    # --- lockout message ---
    for _ in range(config.MAX_FAILED_LOGINS):
        assert login(new_client(), "locky", BAD_PW).status_code == 401
    response = login(new_client(), "locky", GOOD_PW)
    assert response.status_code == 429
    assert web_auth.locked_message() in response.text
    assert web_auth.FAILED_LOGIN_TEXT not in response.text
    assert not session_cookie_headers(response)
    assert latest()[2:5] == ("locky", "login", "locked")
    print("test locked username gets the lockout message, no session OK")

    # --- CSRF: cross-site POST is refused and changes nothing ---
    count = event_count()
    response = client_a.post("/logout", headers=CROSS_SITE)
    assert response.status_code == 403
    assert session_user(token_a) == "boss" and token_of(client_a) == token_a
    response = login(client_a, "other", GOOD_PW, headers=CROSS_SITE)
    assert response.status_code == 403 and not session_cookie_headers(response)
    assert session_user(token_a) == "boss"
    assert event_count() == count
    assert who(client_a) == (200, ["boss"])
    for site in ("same-origin", "none"):
        client = new_client()
        response = login(client, "boss", GOOD_PW, headers={"Sec-Fetch-Site": site})
        assert response.status_code == 303, site
        response = client.post("/logout", headers={"Sec-Fetch-Site": site})
        assert response.status_code == 303 and token_of(client) is None, site
    print("test cross-site login/logout refused with 403, same-origin/none/no header allowed OK")

    # --- a new login in the same browser ends (and logs) the old session ---
    response = login(client_a, "other", GOOD_PW)
    assert response.status_code == 303
    assert session_user(token_a) is None
    assert latest()[2:7] == ("boss", "logout", "success", None, "replaced by new login")
    assert audit.list_events(limit=2)[1][2:5] == ("other", "login", "success")
    assert who(client_a) == (200, ["other"])
    print("test new login replaces the old session and logs its end OK")

    # --- logout: only this session ends, it is logged, the other session stays ---
    client_b, client_c = new_client(), new_client()
    login(client_b, "boss", GOOD_PW)
    login(client_c, "boss", GOOD_PW)
    token_b, token_c = token_of(client_b), token_of(client_c)
    response = client_b.post("/logout")
    assert (response.status_code, response.headers["location"]) == (303, "/login")
    deleted = session_cookie_headers(response)
    assert len(deleted) == 1 and "max-age=0" in deleted[0].lower()
    assert latest()[2:7] == ("boss", "logout", "success", None, None)
    assert session_user(token_b) is None and token_of(client_b) is None
    assert client_b.get("/app/", headers=HTML_ACCEPT).headers["location"] == "/login"
    assert session_user(token_c) == "boss"
    assert client_c.get("/app/", headers=HTML_ACCEPT).status_code == 200
    assert who(client_c) == (200, ["boss"])
    print("test logout ends only this session, logged, other session still valid OK")

    count = event_count()
    client_b.cookies.set(web_auth.SESSION_COOKIE, token_b, domain="testserver")  # old, ended token
    response = client_b.post("/logout")
    assert (response.status_code, response.headers["location"]) == (303, "/login")
    assert event_count() == count
    assert new_client().post("/logout").status_code == 303
    assert event_count() == count
    print("test logout without a valid session only redirects, no audit row OK")

    # --- GET /logout and Gradio's GET /app/logout do not log out ---
    for path in ("/logout", "/app/logout"):
        response = client_c.get(path, headers=HTML_ACCEPT)
        assert response.status_code == 200, path
        assert '<form method="post" action="/logout"' in response.text, path
        assert not response.headers.get_list("set-cookie"), path
        assert session_user(token_c) == "boss", path
    assert event_count() == count
    print("test GET /logout and GET /app/logout show a confirmation page only OK")

    # --- page helpers ---
    assert web_auth.logged_in_html("<b>x</b>") == "Logged in as <strong>&lt;b&gt;x&lt;/b&gt;</strong>"
    assert web_auth.logged_in_html(None) == "Not logged in."
    assert 'action="/logout"' in web_auth.LOGOUT_BUTTON_HTML and 'method="post"' in web_auth.LOGOUT_BUTTON_HTML
    print("test logged-in text is escaped, logout button is a POST form OK")

    # ================= session timeouts, with a test clock =================
    clock = [datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc)]
    web_auth.utc_now = lambda: clock[0]
    config.IDLE_TIMEOUT_MINUTES, config.ABSOLUTE_TIMEOUT_HOURS = 5, 12

    def start_at(moment):
        """A fresh scenario: no sessions left over, the clock set to `moment`."""
        sessions._sessions.clear()
        clock[0] = moment
        return moment

    # --- heartbeat and other background calls do not keep a session alive ---
    t0 = start_at(datetime(2026, 1, 1, 8, 0, 0, tzinfo=timezone.utc))
    client = new_client()
    assert login(client, "boss", GOOD_PW).status_code == 303
    assert join(client) == 200
    count = event_count()
    for minute in range(1, 7):
        clock[0] = t0 + minute * MIN
        assert heartbeat(client) == ("boss" if minute <= 5 else None), minute
        expected = 200 if minute <= 5 else 401
        assert client.get("/app/config").status_code == expected, minute
        assert client.get("/app/gradio_api/info").status_code == expected, minute
    assert join(client) == 401
    assert who(client)[0] == 401
    assert rows_since(count) == [("boss", "timeout", "idle", None, "2026-01-01T08:05:00+00:00")]
    assert audit.list_events(limit=1)[0][1] == "2026-01-01T08:06:00+00:00"  # written by the next request
    print("test heartbeat, /config and /info for 6 minutes do not keep the session alive OK")

    # --- after the timeout: page load -> /login (cookie deleted), API 401, still exactly one row ---
    response = client.get("/app/", headers=HTML_ACCEPT)
    assert (response.status_code, response.headers["location"]) == (303, "/login")
    deleted = session_cookie_headers(response)
    assert len(deleted) == 1 and "max-age=0" in deleted[0].lower()
    assert token_of(client) is None
    assert client.get("/app/", headers=HTML_ACCEPT).headers["location"] == "/login"
    assert client.get("/app/gradio_api/info").status_code == 401
    assert client.post("/logout").status_code == 303
    assert rows_since(count) == [("boss", "timeout", "idle", None, "2026-01-01T08:05:00+00:00")]
    assert login(client, "boss", GOOD_PW).status_code == 303
    assert who(client) == (200, ["boss"]) and page_status(client) == 200
    print("test after timeout: page -> /login with cookie deleted, API 401, one timeout row, new login works OK")

    # --- user actions (queue/join, loading the page) keep the session alive ---
    t0 = start_at(datetime(2026, 1, 2, 8, 0, 0, tzinfo=timezone.utc))
    client = new_client()
    assert login(client, "boss", GOOD_PW).status_code == 303
    count = event_count()
    for minute in range(4, 21, 4):
        clock[0] = t0 + minute * MIN
        assert join(client) == 200, minute
    assert who(client) == (200, ["boss"])
    clock[0] = t0 + 24 * MIN
    assert page_status(client) == 200
    clock[0] = t0 + 29 * MIN
    assert client.get("/app/gradio_api/info").status_code == 200
    clock[0] = t0 + 29 * MIN + SEC
    assert client.get("/app/gradio_api/info").status_code == 401
    assert rows_since(count) == [("boss", "timeout", "idle", None, "2026-01-02T08:29:00+00:00")]
    print("test queue/join every 4 minutes and a page load keep the session alive OK")

    # --- absolute limit (1 hour here): activity does not extend it ---
    config.ABSOLUTE_TIMEOUT_HOURS = 1
    t0 = start_at(datetime(2026, 1, 3, 8, 0, 0, tzinfo=timezone.utc))
    client = new_client()
    assert login(client, "boss", GOOD_PW).status_code == 303
    count = event_count()
    for minute in range(4, 61, 4):
        clock[0] = t0 + minute * MIN
        assert join(client) == 200, minute
    clock[0] = t0 + 60 * MIN + SEC
    assert join(client) == 401
    assert rows_since(count) == [("boss", "timeout", "absolute", None, "2026-01-03T09:00:00+00:00")]
    config.ABSOLUTE_TIMEOUT_HOURS = 12
    print("test absolute limit: active session ends after the limit, outcome absolute OK")

    # --- logout with an expired session: the timeout row only, no logout row ---
    t0 = start_at(datetime(2026, 1, 4, 8, 0, 0, tzinfo=timezone.utc))
    client = new_client()
    assert login(client, "boss", GOOD_PW).status_code == 303
    count = event_count()
    clock[0] = t0 + 6 * MIN
    response = client.post("/logout")
    assert (response.status_code, response.headers["location"]) == (303, "/login")
    assert token_of(client) is None
    assert client.post("/logout").status_code == 303
    assert rows_since(count) == [("boss", "timeout", "idle", None, "2026-01-04T08:05:00+00:00")]
    print("test logout with an expired session writes only the timeout row OK")

    # --- new login with an expired session in the same browser: no "replaced by new login" row ---
    t0 = start_at(datetime(2026, 1, 5, 8, 0, 0, tzinfo=timezone.utc))
    client = new_client()
    assert login(client, "boss", GOOD_PW).status_code == 303
    count = event_count()
    clock[0] = t0 + 6 * MIN
    assert login(client, "other", GOOD_PW).status_code == 303
    assert rows_since(count) == [("other", "login", "success", None, None),
                                 ("boss", "timeout", "idle", None, "2026-01-05T08:05:00+00:00")]
    assert who(client) == (200, ["other"])
    print("test new login with an expired session writes no logout row, new session works OK")

    web_auth.utc_now = original_utc_now
    config.IDLE_TIMEOUT_MINUTES, config.ABSOLUTE_TIMEOUT_HOURS = original_timeouts
    sessions._sessions.clear()

    # --- no password in the audit log ---
    for row in audit.list_events(limit=100000):
        for value in row:
            assert GOOD_PW not in str(value) and BAD_PW not in str(value)
    print("test no password in the audit log OK")
finally:
    audit.AUDIT_DB_PATH = original_audit_path
    auth.USERS_DB_PATH = original_users_path
    web_auth.utc_now = original_utc_now
    config.IDLE_TIMEOUT_MINUTES, config.ABSOLUTE_TIMEOUT_HOURS = original_timeouts
    sessions._sessions.clear()
    shutil.rmtree(temp_dir, ignore_errors=True)

assert repo_file_state() == repo_before, (repo_before, repo_file_state())
print("test no audit.db or users.db created or changed in the repo folder OK")
