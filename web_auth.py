"""Our own login and logout around the Gradio app.

build_app(demo) returns a FastAPI app with:
- GET/POST /login: a plain HTML form; the lockout and audit rules are in audit.check_login()
- POST /logout: ends only this browser's session and logs it
- GET /logout, GET /app/logout: a confirmation page only (a GET never logs anyone out)
- the Gradio app mounted at /app, with current_username() as its auth_dependency,
  so gr.Request.username is the logged-in user; Gradio's run history is off
  (run_history=False: no runs kept in the browser, no Hugging Face bucket can be connected)

Session timeouts (idle and absolute, see config.py and sessions.py): only real user actions
(ACTIVITY_REQUESTS: a Gradio queue/join and loading the /app/ page) mark a session as active;
every other request (heartbeat, /config, /info, ...) only checks it. Each expired session gets
exactly one "timeout" audit row, written by the first request after it expired.
The /app/ page is sent with Cache-Control: no-store. Chrome may still show it again from its
back/forward cache after a logout, so PAGE_HEAD (a script in the page's <head>) hides the page
when it goes into that cache and, when it comes back, shows it only if the server says the
session is still valid (otherwise /login); it also removes old run-history keys.

IMPORTANT: sessions are kept in memory (sessions.py), so the server must run as ONE
process (uvicorn workers=1, the default). With several workers every process would have
its own sessions and a logged-in user would randomly look logged out.

This module does not import bot (no API quota), so it can be tested on its own.
"""
import html
import json
from datetime import datetime, timezone

import gradio as gr
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import Headers, MutableHeaders

import audit
import config
import sessions

SESSION_COOKIE = "kestrelvale_session"
APP_PATH = "/app"
LOGIN_PATH = "/login"
LOGOUT_PATH = "/logout"
ALLOWED_FETCH_SITES = ("same-origin", "none")
PAGE_PATHS = (APP_PATH, APP_PATH + "/")

# (method, full path) of the requests that count as user activity. A chat message, a button
# click and demo.load all go through queue/join (events with queue=False would use /run/...
# and would NOT count, so app.py keeps all events queued). The heartbeat, /config, /info and
# all other Gradio calls only check the session; the browser sends some of them by itself.
ACTIVITY_REQUESTS = {
    ("POST", APP_PATH + "/gradio_api/queue/join"),
    ("GET", APP_PATH + "/"),
}

FAILED_LOGIN_TEXT = "Wrong username or password."
CROSS_SITE_TEXT = "This request came from another website and was refused. Nothing was changed."

LOGOUT_BUTTON_HTML = (
    f'<form method="post" action="{LOGOUT_PATH}" style="margin:0">'
    '<button type="submit" style="padding:4px 14px;cursor:pointer;'
    "border:1px solid var(--border-color-primary);border-radius:var(--radius-md);"
    'background:var(--button-secondary-background-fill);color:var(--button-secondary-text-color)">'
    "Log out</button></form>"
)

RUN_HISTORY_PREFIX = "gradio:run-history:"
USER_CHECK_URL = APP_PATH + "/gradio_api/user"  # Gradio's /user: our username or null, only a check

# Put into the <head> of the Gradio page (mount_gradio_app head=...; the frontend adds it when the
# app starts). Cache-Control: no-store does not stop Chrome from showing the page again from its
# back/forward cache after a logout, so:
# - pagehide with event.persisted (the page goes into the back/forward cache): hide it, so it is
#   kept hidden and nothing old shows for a moment when it comes back;
# - pageshow with event.persisted (shown from the back/forward cache): keep the page hidden, ask
#   the server who is logged in, show it again only for a username, otherwise go to /login;
# - on every load: remove all run-history keys from localStorage. With run_history=False Gradio
#   removes only the key of the current app_id (gradio:run-history:v2:<app_id>[:user:<name>]),
#   so keys from earlier server starts would stay. No other key is touched.
PAGE_HEAD = (
    "<script>\n"
    "(function () {\n"
    "  try {\n"
    "    var store = window.localStorage, old = [];\n"
    "    for (var i = 0; i < store.length; i++) {\n"
    "      var key = store.key(i);\n"
    f"      if (key && key.indexOf({json.dumps(RUN_HISTORY_PREFIX)}) === 0) old.push(key);\n"
    "    }\n"
    "    old.forEach(function (key) { store.removeItem(key); });\n"
    "  } catch (e) {}\n"
    "  window.addEventListener(\"pagehide\", function (event) {\n"
    "    if (event.persisted) document.documentElement.style.visibility = \"hidden\";\n"
    "  });\n"
    "  window.addEventListener(\"pageshow\", function (event) {\n"
    "    if (!event.persisted) return;\n"
    "    var root = document.documentElement;\n"
    "    root.style.visibility = \"hidden\";\n"
    f"    fetch({json.dumps(USER_CHECK_URL)}, {{cache: \"no-store\", credentials: \"same-origin\"}})\n"
    "      .then(function (response) { return response.ok ? response.json() : null; })\n"
    "      .then(function (user) {\n"
    f"        if (!user) location.replace({json.dumps(LOGIN_PATH)});\n"
    "        else root.style.visibility = \"\";\n"
    "      })\n"
    f"      .catch(function () {{ location.replace({json.dumps(LOGIN_PATH)}); }});\n"
    "  });\n"
    "})();\n"
    "</script>"
)


def login_message():
    return (
        f"After {config.MAX_FAILED_LOGINS} failed logins within {config.LOCKOUT_WINDOW_MINUTES} minutes, "
        f"the username is locked for up to {config.LOCKOUT_WINDOW_MINUTES} minutes. "
        "Wait and try again, or contact a supervisor if the problem continues."
    )


def locked_message():
    return (
        "This username is locked because of too many failed logins. "
        f"Try again in up to {config.LOCKOUT_WINDOW_MINUTES} minutes, "
        "or contact a supervisor if the problem continues."
    )


def logged_in_html(username):
    """The "Logged in as" text for the Gradio page; the name is HTML-escaped (gr.HTML does not sanitize)."""
    if not username:
        return "Not logged in."
    return f"Logged in as <strong>{html.escape(username)}</strong>"


def utc_now():
    """The current UTC time. Looked up at call time, so tests can replace web_auth.utc_now."""
    return datetime.now(timezone.utc)


def _is_user_action(request):
    return (request.method, request.scope.get("path", "")) in ACTIVITY_REQUESTS


def _log_timeouts(expired):
    """One "timeout" audit row per expired session; details = the moment it expired (UTC, ISO)."""
    for item in expired:
        audit.log_event(item.username, "timeout", item.reason,
                        details=item.expired_at.astimezone(timezone.utc).isoformat(timespec="seconds"),
                        now=utc_now())


def current_username(request):
    """The auth_dependency for Gradio: the username of this browser's session, or None.
    Only a user action (ACTIVITY_REQUESTS) marks the session as active; other calls only check it.

    Gradio calls this directly in its event loop (its get_current_user is async), so writing a
    timeout audit row briefly holds up the other requests. That happens rarely and is accepted."""
    username, expired = sessions.check_session(request.cookies.get(SESSION_COOKIE),
                                               now=utc_now(), touch=_is_user_action(request))
    _log_timeouts(expired)
    return username


def _is_cross_site(headers):
    """True if the browser says the request came from another site (Sec-Fetch-Site).
    A missing header is allowed (older browsers, scripts)."""
    value = headers.get("sec-fetch-site")
    return value is not None and value.strip().lower() not in ALLOWED_FETCH_SITES


def _is_app_path(path):
    return path == APP_PATH or path.startswith(APP_PATH + "/")


def _page(title, body, status_code=200):
    content = (
        "<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:26rem;margin:4rem auto;padding:0 1rem}"
        "label{display:block;margin:.8rem 0}input{display:block;width:100%;padding:.4rem;box-sizing:border-box}"
        "button{padding:.5rem 1.2rem;margin-top:.5rem;cursor:pointer}"
        ".error{color:#b00020}.hint{color:#555;font-size:.9rem}</style>"
        f"</head><body><h1>Kestrelvale Warehouse Assistant</h1>{body}</body></html>"
    )
    return HTMLResponse(content, status_code=status_code,
                        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"})


def _login_page(error=None, status_code=200):
    # The typed username is never written back into the page.
    error_html = f'<p class="error" role="alert">{html.escape(error)}</p>' if error else ""
    body = (
        "<h2>Log in</h2>"
        f"{error_html}"
        f'<form method="post" action="{LOGIN_PATH}">'
        '<label>Username<input name="username" autocomplete="username" required autofocus></label>'
        '<label>Password<input type="password" name="password" autocomplete="current-password" required></label>'
        '<button type="submit">Log in</button></form>'
        f'<p class="hint">{html.escape(login_message())}</p>'
    )
    return _page("Log in", body, status_code)


def _logout_confirm_page():
    body = (
        "<h2>Log out</h2>"
        "<p>Opening this address does not log you out. Use the button to end this session.</p>"
        f"{LOGOUT_BUTTON_HTML}"
        f'<p><a href="{APP_PATH}/">Back to the assistant</a></p>'
    )
    return _page("Log out", body)


def _forbidden():
    return _page("Request refused", f"<p class=\"error\">{html.escape(CROSS_SITE_TEXT)}</p>", 403)


def _redirect(url):
    # Relative Location: works the same on 127.0.0.1 and behind Tailscale Serve (HTTPS).
    return RedirectResponse(url, status_code=303)


def _set_session_cookie(response, token):
    # No Max-Age / Expires: the server decides when a session ends.
    response.set_cookie(SESSION_COOKIE, token, path="/", secure=True, httponly=True, samesite="strict")


def _delete_session_cookie(response):
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def _to_login(request):
    """Redirect to /login for a request without a valid session. A leftover (ended or expired)
    session cookie is deleted, so the browser sees a cookie change and stops sending it."""
    response = _redirect(LOGIN_PATH)
    if request.cookies.get(SESSION_COOKIE) is not None:
        _delete_session_cookie(response)
    return response


def _with_no_store(send):
    """Wraps send for the /app/ page only: an HTML response gets Cache-Control: no-store.
    Only the start message (headers) is changed; the body is passed on unchanged."""
    async def send_no_store(message):
        if message["type"] == "http.response.start":
            headers = MutableHeaders(scope=message)
            if headers.get("content-type", "").lower().startswith("text/html"):
                headers["Cache-Control"] = "no-store"
        await send(message)
    return send_no_store


class LoginRedirectMiddleware:
    """A page load (GET/HEAD, Accept: text/html) under /app without a valid session goes to /login.
    API and queue calls are passed on, so Gradio still answers them with 401.
    The /app/ page itself gets Cache-Control: no-store.
    A plain ASGI middleware: Gradio's streaming responses (heartbeat, queue/data) are not wrapped."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._needs_login_page(scope):
            await _to_login(Request(scope))(scope, receive, send)
            return
        if scope["type"] == "http" and scope.get("method") in ("GET", "HEAD") \
                and scope.get("path") in PAGE_PATHS:
            send = _with_no_store(send)
        await self.app(scope, receive, send)

    @staticmethod
    def _needs_login_page(scope):
        if scope.get("method") not in ("GET", "HEAD") or not _is_app_path(scope.get("path", "")):
            return False
        if "text/html" not in Headers(scope=scope).get("accept", "").lower():
            return False
        return current_username(Request(scope)) is None


def build_app(demo):
    """The FastAPI app with our login routes and the Gradio app mounted at /app."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(LoginRedirectMiddleware)

    @app.get("/")
    def root(request: Request):
        return _redirect(APP_PATH + "/") if current_username(request) else _to_login(request)

    @app.get(LOGIN_PATH)
    def login_form(request: Request):
        if current_username(request):
            return _redirect(APP_PATH + "/")
        return _login_page()

    # A plain def: FastAPI runs it in its thread pool, so the scrypt check does not block
    # the event loop. audit.check_login() holds a lock around the lockout check.
    @app.post(LOGIN_PATH)
    def login_submit(request: Request, username: str = Form(""), password: str = Form("")):
        if _is_cross_site(request.headers):
            return _forbidden()
        result = audit.check_login(username, password)
        if result == "locked":
            return _login_page(locked_message(), 429)
        if result != "success":
            return _login_page(FAILED_LOGIN_TEXT, 401)
        # A session still open in this browser is ended (and logged) before the new one starts.
        # An expired one only gets its timeout row, no logout row.
        old_username, expired = sessions.end_session(request.cookies.get(SESSION_COOKIE), now=utc_now())
        _log_timeouts(expired)
        if old_username is not None:
            audit.log_event(old_username, "logout", "success", details="replaced by new login")
        token = sessions.create_session(str(username).strip(), now=utc_now())
        response = _redirect(APP_PATH + "/")  # always /app/: no "next" parameter, no open redirect
        _set_session_cookie(response, token)
        return response

    @app.post(LOGOUT_PATH)
    def logout_submit(request: Request):
        if _is_cross_site(request.headers):
            return _forbidden()
        username, expired = sessions.end_session(request.cookies.get(SESSION_COOKIE), now=utc_now())
        _log_timeouts(expired)  # an expired session gets its timeout row, no logout row
        if username is not None:
            audit.log_event(username, "logout", "success")
        response = _redirect(LOGIN_PATH)
        _delete_session_cookie(response)
        return response

    # Registered before the mount, so it hides Gradio's own GET /app/logout, which would
    # not end our session and would only send the user back to the app.
    @app.get(LOGOUT_PATH)
    @app.get(APP_PATH + LOGOUT_PATH)
    def logout_confirm(request: Request):
        if not current_username(request):
            return _to_login(request)
        return _logout_confirm_page()

    # run_history=False: Gradio would otherwise keep each run's inputs and outputs in the
    # browser's localStorage (a shared computer) and offer to store them in a Hugging Face bucket.
    # head=PAGE_HEAD: the back/forward cache check and the run-history cleanup (see PAGE_HEAD).
    gr.mount_gradio_app(app, demo, path=APP_PATH, auth_dependency=current_username,
                        run_history=False, head=PAGE_HEAD)
    return app
