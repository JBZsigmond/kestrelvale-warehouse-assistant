import sys

import config

# Check the settings first: importing bot imports rag, which embeds the policy PDF (API quota).
_config_errors = config.validate()
if _config_errors:
    print("Invalid settings in config.py, the app does not start:")
    for _error in _config_errors:
        print(f"  - {_error}")
    sys.exit(1)

import gradio as gr
import uvicorn

import damage
import web_auth
from auth import count_users, get_role, username_from_request
from bot import ask_with_memory
from db import list_damage
from permissions import guarded_approve, guarded_delete, guarded_reject, guarded_withdraw
from retention import check_status


histories = {}  # username -> that user's chat history


def chat(message, gradio_history, request: gr.Request):
    username = username_from_request(request)
    if username is None:
        return "You are not logged in. Please log in and try again."
    history = histories.setdefault(username, [])
    answer = ask_with_memory(history, message, username)
    if answer is None:
        return "Please type a question."
    return answer


def refresh():
    return damage.pending_summary()

def saved_summary():
    rows = list_damage()
    if not rows:
        return "No saved entries."
    lines = []
    for damage_id, logged_at, sku, location_code, cases in rows:
        lines.append(f"ID {damage_id} | {logged_at} | {sku} | {location_code} | {cases} cases")
    return "\n".join(lines)

def refresh_saved():
    return saved_summary()

def current_user(request):
    """(username, role) of the logged-in user; (None, None) if not logged in."""
    username = username_from_request(request)
    return username, get_role(username)


def show_user(request: gr.Request):
    return web_auth.logged_in_html(username_from_request(request))


def delete_and_refresh(damage_id, confirmed, request: gr.Request):
    username, role = current_user(request)
    message = guarded_delete(username, role, damage_id, confirmed)
    return message, saved_summary(), False


def approve_and_refresh(request: gr.Request):
    username, role = current_user(request)
    message = guarded_approve(username, role)
    return message, damage.pending_summary()


def reject_and_refresh(request: gr.Request):
    username, role = current_user(request)
    message = guarded_reject(username, role)
    return message, damage.pending_summary()


def withdraw_and_refresh(report_id, confirmed, request: gr.Request):
    username, role = current_user(request)
    message = guarded_withdraw(username, role, report_id, confirmed)
    return message, damage.pending_summary(), False


with gr.Blocks() as demo:
    gr.Markdown("# Kestrelvale Warehouse Assistant")
    with gr.Row():
        user_html = gr.HTML()
        gr.HTML(web_auth.LOGOUT_BUTTON_HTML)  # a real POST form to /logout (gr.HTML does not sanitize)
    demo.load(show_user, outputs=[user_html])
    gr.ChatInterface(fn=chat)
    with gr.Accordion("Pending damage reports", open=True):
        pending_box = gr.Textbox(value=damage.pending_summary, lines=6,
                                 interactive=False, label="Pending")
        status_box = gr.Textbox(interactive=False, label="Status")
        refresh_btn = gr.Button("Refresh")
        approve_btn = gr.Button("Approve first")
        reject_btn = gr.Button("Reject first")
        report_id_input = gr.Number(label="Pending report ID to withdraw", precision=0)
        withdraw_confirm = gr.Checkbox(label="I confirm the withdrawal")
        withdraw_btn = gr.Button("Withdraw")
    refresh_btn.click(refresh, outputs=[pending_box])
    approve_btn.click(approve_and_refresh, outputs=[status_box, pending_box])
    reject_btn.click(reject_and_refresh, outputs=[status_box, pending_box])
    withdraw_btn.click(withdraw_and_refresh, inputs=[report_id_input, withdraw_confirm],
                       outputs=[status_box, pending_box, withdraw_confirm])
    with gr.Accordion("Saved entries / delete", open=False):
        saved_box = gr.Textbox(value=saved_summary(), lines=8,
                               interactive=False, label="Saved")
        refresh_saved_btn = gr.Button("Refresh list")
        id_input = gr.Number(label="Entry ID to delete", precision=0)
        confirm_box = gr.Checkbox(label="I confirm the deletion")
        delete_btn = gr.Button("Delete")
        delete_status = gr.Textbox(interactive=False, label="Delete status")
    refresh_saved_btn.click(refresh_saved, outputs=[saved_box])
    delete_btn.click(delete_and_refresh, inputs=[id_input, confirm_box],
                     outputs=[delete_status, saved_box, confirm_box])

if __name__ == "__main__":
    if count_users() == 0:
        print("WARNING: users.db has no users, so nobody can log in. "
              "Create one with: python create_user.py")
    for warning in check_status():  # .env is already loaded by the bot import
        print(f"WARNING: {warning}")
    # One process only (workers=1, the default): sessions are kept in memory, see web_auth.py.
    # Port 7860 stays: Tailscale Serve points to it.
    # Without a limit, Ctrl+C waits forever for the heartbeat connection of an open page.
    uvicorn.run(web_auth.build_app(demo), host="127.0.0.1", port=7860,
                timeout_graceful_shutdown=config.SHUTDOWN_TIMEOUT_SECONDS)