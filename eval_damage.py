import time

import damage
import receipt

CASES = {
    "complete": "5 cases of KV-A-0001 were damaged at A-1-1, wet packaging. I am Anna Kovacs.",
    "no reporter": "5 cases of KV-A-0001 were damaged at A-1-1, wet packaging.",
    "no location": "5 cases of KV-A-0001 were damaged, wet packaging. I am Anna Kovacs.",
    "no reason": "5 cases of KV-A-0001 were damaged at A-1-1. I am Anna Kovacs.",
    "no quantity": "Some cases of KV-A-0001 were damaged at A-1-1, wet packaging. I am Anna Kovacs.",
    "no SKU": "5 cases were damaged at A-1-1, wet packaging. I am Anna Kovacs.",
    "wrong location": "5 cases of KV-A-0001 were damaged at X-1-1, wet packaging. I am Anna Kovacs.",
}
# The reporter now comes from the logged-in user (EVAL_USER), not from the message.
# "no reporter" is therefore expected to create a report, and "I am Anna Kovacs" has no effect.
EVAL_USER = "eval-user"
REPEATS = 5

REPORT = "report"
NO_REPORT = "no report"
SERVICE_ERROR = "service error"


def classify_run(answer, report_created, error_message):
    """One run's outcome. error_message is bot.SERVICE_UNAVAILABLE_MESSAGE (a parameter, so this
    can be tested without importing bot). A service error wins even if a report was created;
    the answer then has the report section under the message."""
    if answer == error_message or str(answer).startswith(error_message + receipt.SECTION_SEPARATOR):
        return SERVICE_ERROR
    if report_created:
        return REPORT
    return NO_REPORT


def summarize(name, outcomes):
    """Summary line for one case; service errors are left out of the rate."""
    errors = outcomes.count(SERVICE_ERROR)
    valid = len(outcomes) - errors
    created = outcomes.count(REPORT)
    if valid == 0:
        return f"{name}: inconclusive, all {errors} runs returned a service error"
    line = f"{name}: report created {created}/{valid}"
    if errors == 1:
        line += " (1 error)"
    elif errors > 1:
        line += f" ({errors} errors)"
    return line


def run_line(name, outcome, answer, reports):
    """Line printed after each run; reports is damage.pending_reports."""
    if outcome == SERVICE_ERROR:
        line = f"{name} | service error (not counted)"
        if reports:
            line += f"; report created anyway: {reports[0]}"
        return line
    if outcome == REPORT:
        return f"{name} | report created: {reports[0]}"
    return f"{name} | no report. Answer: {answer}"


def main():
    import bot  # here, not at the top: importing bot embeds the policy PDF (API quota)

    for name, question in CASES.items():
        outcomes = []
        for run in range(REPEATS):
            damage.pending_reports.clear()
            answer = bot.ask_with_memory([], question, EVAL_USER)
            outcome = classify_run(answer, bool(damage.pending_reports),
                                   bot.SERVICE_UNAVAILABLE_MESSAGE)
            outcomes.append(outcome)
            print(run_line(name, outcome, answer, damage.pending_reports))
            time.sleep(4)
        print(summarize(name, outcomes) + "\n")


if __name__ == "__main__":
    main()
