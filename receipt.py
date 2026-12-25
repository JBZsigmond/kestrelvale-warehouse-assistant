"""One chat turn, and the damage report section the code writes under the reply.

The section comes from what the tools really did, never from the model's text, and it is not
put into the model's history. No bot or rag import: the model call and the log are parameters,
so this can be tested without API quota.
"""
import functools

import config

DAMAGE_TOOL = "prepare_damage_report"
# A reply with one of these (any case) may claim that a report is waiting for approval.
CLAIM_WORDS = ("approv", "jóváhagy")
# After this tool those words are about the policies, not about a report.
POLICY_TOOL = "search_policy"
SECTION_SEPARATOR = "\n\n---\n"
NO_REPORT_MESSAGE = "No damage report was created by this message."


class TurnRecorder:
    """The tools run and the reports waiting after them, in one turn (retries included)."""

    def __init__(self):
        self.called = set()
        self.reports = {}  # report_id -> data, so each report appears once

    def add_report(self, data):
        self.reports.setdefault(data["report_id"], {}).update(data)

    def wrap(self, tool):
        """The same tool for the model (name, docstring, signature), but its run is recorded."""
        @functools.wraps(tool)
        def recorded(*args, **kwargs):
            self.called.add(tool.__name__)
            return tool(*args, **kwargs)

        return recorded

    def section(self, answer):
        """The text under the model's answer, or None."""
        if self.reports:
            return "\n\n".join(_report_block(self.reports[key]) for key in sorted(self.reports))
        # The damage tool ran and left no report: it refused it, or failed.
        if DAMAGE_TOOL in self.called:
            return NO_REPORT_MESSAGE
        claims = any(word in answer.casefold() for word in CLAIM_WORDS)
        if claims and POLICY_TOOL not in self.called:
            return NO_REPORT_MESSAGE
        return None


def _report_block(report):
    lines = [f"Damage report ID {report['report_id']} is waiting for approval: "
             f"SKU {report['sku']}, location {report['location_code']}, "
             f"{report['damaged_cases']} cases."]
    if report.get("warning"):
        lines.append(f"WARNING: {report['warning']}")
    if report.get("duplicate_warning"):
        lines.append(report["duplicate_warning"])
    return "\n".join(lines)


def run_turn(history, question, username, make_tools, call_model, log, error_message):
    """Ask the model and return the reply to show, or None if the call failed and there is no
    report to tell about.

    make_tools(username, on_report) gives this turn's tools; call_model(history, tools) gives the
    model's text or "error"; log(question, reply, username) writes the chat log. history keeps
    only the model's own text. With no username (terminal chat) there is no section.
    """
    while len(history) >= config.MAX_MESSAGES:
        del history[:2]
    history.append({"role": "user", "parts": [{"text": question}]})
    recorder = TurnRecorder()
    tools = [recorder.wrap(tool) for tool in make_tools(username, recorder.add_report)]
    answer = call_model(history, tools)
    if answer == "error":
        history.pop()
        if not (username and recorder.reports):
            return None
        answer = error_message
    else:
        history.append({"role": "model", "parts": [{"text": answer}]})
    section = recorder.section(answer) if username else None
    reply = answer + SECTION_SEPARATOR + section if section else answer
    log(question, reply, username)
    return reply
