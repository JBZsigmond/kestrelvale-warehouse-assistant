"""Our own login and logout around the Gradio app.

build_app(demo) returns a FastAPI app with:
- GET/POST /login: a plain HTML form; the lockout and audit rules are in audit.check_login()
- POST /logout: ends only this browser's session and logs it
- GET /logout, GET /app/logout: a confirmation page only (a GET never logs anyone out)
- the Gradio app mounted at /app, with current_username() as its auth_dependency,
  so gr.Request.username is the logged-in user

IMPORTANT: sessions are kept in memory (sessions.py), so the server must run as ONE
process (uvicorn workers=1, the default). With several workers every process would have
its own sessions and a logged-in user would randomly look logged out.

This module does not import bot (no API quota), so it can be tested on its own.
"""
import html

import gradio as gr
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import Headers

import audit
import config
import sessions

SESSION_COOKIE = "kestrelvale_session"
APP_PATH = "/app"
LOGIN_PATH = "/login"
LOGOUT_PATH = "/logout"
ALLOWED_FETCH_SITES = ("same-origin", "none")

FAILED_LOGIN_TEXT = "Wrong username or password."
CROSS_SITE_TEXT = "This request came from another website and was refused. Nothing was changed."

LOGOUT_BUTTON_HTML = (
    f'<form method="post" action="{LOGOUT_PATH}" style="margin:0">'
    '<button type="submit" style="padding:4px 14px;cursor:pointer;'
    "border:1px solid var(--border-color-primary);border-radius:var(--radius-md);"
    'background:var(--button-secondary-background-fill);color:var(--button-secondary-text-color)">'
    "Log out</button></form>"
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


def current_username(request):
    """The auth_dependency for Gradio: the username of this browser's session, or None."""
    return sessions.get_username(request.cookies.get(SESSION_COOKIE))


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


class LoginRedirectMiddleware:
    """A page load (GET/HEAD, Accept: text/html) under /app without a valid session goes to /login.
    API and queue calls are passed on, so Gradio still answers them with 401.
    A plain ASGI middleware, so Gradio's streaming responses are not wrapped."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._needs_login_page(scope):
            await _redirect(LOGIN_PATH)(scope, receive, send)
            return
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
        return _redirect(APP_PATH + "/" if current_username(request) else LOGIN_PATH)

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
        old_username = sessions.end_session(request.cookies.get(SESSION_COOKIE))
        if old_username is not None:
            audit.log_event(old_username, "logout", "success", details="replaced by new login")
        token = sessions.create_session(str(username).strip())
        response = _redirect(APP_PATH + "/")  # always /app/: no "next" parameter, no open redirect
        _set_session_cookie(response, token)
        return response

    @app.post(LOGOUT_PATH)
    def logout_submit(request: Request):
        if _is_cross_site(request.headers):
            return _forbidden()
        username = sessions.end_session(request.cookies.get(SESSION_COOKIE))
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
            return _redirect(LOGIN_PATH)
        return _logout_confirm_page()

    gr.mount_gradio_app(app, demo, path=APP_PATH, auth_dependency=current_username)
    return app
