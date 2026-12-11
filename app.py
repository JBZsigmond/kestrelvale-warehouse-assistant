import gradio as gr

import damage
from bot import ask_with_memory

history = [] 

def chat(message, gradio_history):
    answer = ask_with_memory(history, message)
    if answer is None:
        return "Please type a question."
    return answer


def pending_summary():
    if not damage.pending_reports:
        return "No pending reports."
    lines = []
    for number, report in enumerate(damage.pending_reports, start=1):
        lines.append(
            f"{number}. {report['sku']} | {report['location_code']} | "
            f"{report['damaged_cases']} cases | {report['damage_reason']} | "
            f"{report['reported_by_role']}"
        )
    return "\n".join(lines)


def refresh():
    return pending_summary()


def approve_and_refresh():
    message = damage.approve_first()
    return message, pending_summary()


def reject_and_refresh():
    message = damage.reject_first()
    return message, pending_summary()


with gr.Blocks() as demo:
    gr.Markdown("# Kestrelvale Warehouse Assistant")
    gr.ChatInterface(fn=chat)
    with gr.Accordion("Pending damage reports", open=True):
        pending_box = gr.Textbox(value=pending_summary(), lines=6,
                                 interactive=False, label="Pending")
        status_box = gr.Textbox(interactive=False, label="Status")
        refresh_btn = gr.Button("Refresh")
        approve_btn = gr.Button("Approve first")
        reject_btn = gr.Button("Reject first")
    refresh_btn.click(refresh, outputs=[pending_box])
    approve_btn.click(approve_and_refresh, outputs=[status_box, pending_box])
    reject_btn.click(reject_and_refresh, outputs=[status_box, pending_box])

if __name__ == "__main__":
    demo.launch()