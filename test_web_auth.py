"""Tests for web_auth.py: our own login and logout around a tiny Gradio app (not app.py).
No API quota: bot and rag are not imported. Uses temporary audit.db and users.db."""
import os
import shutil
import tempfile

import gradio as gr
from fastapi.testclient import TestClient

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


temp_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
original_users_path = auth.USERS_DB_PATH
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
    assert sessions.get_username(token_a) == "boss"
    assert latest()[2:5] == ("boss", "login", "success")
    print("test login: 303 /app/, cookie kestrelvale_session HttpOnly Secure SameSite=Strict Path=/ OK")

    # --- logged in: /login and / go to /app/, the page loads, gr.Request.username is the user ---
    assert client_a.get("/login").headers["location"] == "/app/"
    assert client_a.get("/").headers["location"] == "/app/"
    assert client_a.get("/app/", headers=HTML_ACCEPT).status_code == 200
    assert who(client_a) == (200, ["boss"])
    assert client_a.get("/app/gradio_api/user").json() == "boss"
    print("test logged in: app loads, gr.Request.username is the logged-in user OK")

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
    assert sessions.get_username(token_a) == "boss" and token_of(client_a) == token_a
    response = login(client_a, "other", GOOD_PW, headers=CROSS_SITE)
    assert response.status_code == 403 and not session_cookie_headers(response)
    assert sessions.get_username(token_a) == "boss"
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
    assert sessions.get_username(token_a) is None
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
    assert sessions.get_username(token_b) is None and token_of(client_b) is None
    assert client_b.get("/app/", headers=HTML_ACCEPT).headers["location"] == "/login"
    assert sessions.get_username(token_c) == "boss"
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
        assert sessions.get_username(token_c) == "boss", path
    assert event_count() == count
    print("test GET /logout and GET /app/logout show a confirmation page only OK")

    # --- page helpers ---
    assert web_auth.logged_in_html("<b>x</b>") == "Logged in as <strong>&lt;b&gt;x&lt;/b&gt;</strong>"
    assert web_auth.logged_in_html(None) == "Not logged in."
    assert 'action="/logout"' in web_auth.LOGOUT_BUTTON_HTML and 'method="post"' in web_auth.LOGOUT_BUTTON_HTML
    print("test logged-in text is escaped, logout button is a POST form OK")

    # --- no password in the audit log ---
    for row in audit.list_events(limit=100000):
        for value in row:
            assert GOOD_PW not in str(value) and BAD_PW not in str(value)
    print("test no password in the audit log OK")
finally:
    audit.AUDIT_DB_PATH = original_audit_path
    auth.USERS_DB_PATH = original_users_path
    sessions._sessions.clear()
    shutil.rmtree(temp_dir, ignore_errors=True)

assert repo_file_state() == repo_before, (repo_before, repo_file_state())
print("test no audit.db or users.db created or changed in the repo folder OK")
