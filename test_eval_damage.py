"""Tests for eval_damage.py: counting service errors. No API quota: bot and rag are never imported
(bot.py is only read as source text), and the eval itself is never started."""
import ast
import os
import sys

REPO_DIR = os.path.dirname(os.path.abspath(__file__))
EVAL_PATH = os.path.join(REPO_DIR, "eval_damage.py")
BOT_PATH = os.path.join(REPO_DIR, "bot.py")
REAL_AUDIT_DB = os.path.join(REPO_DIR, "audit.db")
EXPECTED_MESSAGE = "The service is currently unavailable. Please try again in a few moments."


def read_source(path):
    with open(path, encoding="utf-8") as file:
        return file.read()


def stat_state(path):
    """Existence, size and modification time only; the file's content is never read."""
    if not os.path.exists(path):
        return None
    info = os.stat(path)
    return info.st_size, info.st_mtime_ns


def is_main_guard(node):
    """`if __name__ == "__main__": main()` and nothing else."""
    if not isinstance(node, ast.If) or node.orelse:
        return False
    test = node.test
    if not (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
            and test.left.id == "__name__" and len(test.comparators) == 1
            and isinstance(test.comparators[0], ast.Constant)
            and test.comparators[0].value == "__main__"):
        return False
    return (len(node.body) == 1 and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Call)
            and isinstance(node.body[0].value.func, ast.Name)
            and node.body[0].value.func.id == "main")


# --- eval_damage.py is safe to import: checked in its source before importing it ---
eval_source = read_source(EVAL_PATH)
eval_tree = ast.parse(eval_source)
for node in eval_tree.body:
    if isinstance(node, ast.Import):
        names = [alias.name.split(".")[0] for alias in node.names]
    elif isinstance(node, ast.ImportFrom):
        names = [(node.module or "").split(".")[0]]
    elif isinstance(node, (ast.Assign, ast.FunctionDef)) or is_main_guard(node):
        continue
    elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
        continue  # docstring
    else:
        raise AssertionError(f"eval_damage.py line {node.lineno}: code that would run at import")
    assert "bot" not in names and "rag" not in names, f"eval_damage.py line {node.lineno} imports bot or rag"
print("test eval_damage.py runs nothing at import and does not import bot or rag at the top OK")

audit_before = stat_state(REAL_AUDIT_DB)
import eval_damage as ev  # noqa: E402  (only after the source check above)
assert "bot" not in sys.modules, "importing eval_damage imported bot (API quota)"
assert "rag" not in sys.modules, "importing eval_damage imported rag (API quota)"
assert stat_state(REAL_AUDIT_DB) == audit_before, "importing eval_damage changed the repo's audit.db"
print("test importing eval_damage loads neither bot nor rag and leaves audit.db alone OK")

# --- bot.py: the message is a module-level constant, and ask_with_memory returns that name ---
bot_source = read_source(BOT_PATH)
bot_tree = ast.parse(bot_source)
constant_values = [
    node.value.value for node in bot_tree.body
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
    and any(isinstance(t, ast.Name) and t.id == "SERVICE_UNAVAILABLE_MESSAGE" for t in node.targets)
]
assert constant_values == [EXPECTED_MESSAGE], constant_values
MESSAGE = constant_values[0]
assert bot_source.count(EXPECTED_MESSAGE) == 1, "the message text is copied somewhere else in bot.py"

ask_functions = [node for node in bot_tree.body
                 if isinstance(node, ast.FunctionDef) and node.name == "ask_with_memory"]
assert len(ask_functions) == 1
returns = [node for node in ast.walk(ask_functions[0]) if isinstance(node, ast.Return)]
assert any(isinstance(r.value, ast.Name) and r.value.id == "SERVICE_UNAVAILABLE_MESSAGE"
           for r in returns), "ask_with_memory does not return SERVICE_UNAVAILABLE_MESSAGE"
assert not any(isinstance(node, ast.Constant) and node.value == EXPECTED_MESSAGE
               for node in ast.walk(ask_functions[0])), "ask_with_memory has the text pasted in"
print("test bot.SERVICE_UNAVAILABLE_MESSAGE is the exact text and ask_with_memory returns it OK")

assert EXPECTED_MESSAGE not in eval_source, "eval_damage.py has the text pasted in"
assert any(isinstance(node, ast.Attribute) and node.attr == "SERVICE_UNAVAILABLE_MESSAGE"
           and isinstance(node.value, ast.Name) and node.value.id == "bot"
           for node in ast.walk(eval_tree)), "eval_damage.py does not use bot.SERVICE_UNAVAILABLE_MESSAGE"
print("test eval_damage.py compares with bot.SERVICE_UNAVAILABLE_MESSAGE OK")

# --- classification: exactly equal to the message -> service error, even if a report exists ---
assert ev.classify_run(MESSAGE, False, MESSAGE) == ev.SERVICE_ERROR
assert ev.classify_run(MESSAGE, True, MESSAGE) == ev.SERVICE_ERROR
assert ev.classify_run(MESSAGE + " Extra.", False, MESSAGE) == ev.NO_REPORT  # == , not "in"
# With a report section under it (receipt.py) it is still a service error.
assert ev.classify_run(MESSAGE + "\n\n---\nDamage report ID 1 is waiting for approval.", True,
                       MESSAGE) == ev.SERVICE_ERROR
assert ev.classify_run("Sorry. " + MESSAGE + "\n\n---\nx", True, MESSAGE) == ev.REPORT
assert ev.classify_run("The service is currently unavailable.", False, MESSAGE) == ev.NO_REPORT
assert ev.classify_run("Which SKU was damaged?", False, MESSAGE) == ev.NO_REPORT
assert ev.classify_run("The report is waiting for approval.", True, MESSAGE) == ev.REPORT
assert ev.classify_run(None, False, MESSAGE) == ev.NO_REPORT
assert len({ev.REPORT, ev.NO_REPORT, ev.SERVICE_ERROR}) == 3
print("test classify_run marks only an exact service message as an error OK")

# --- summary per case ---
R, N, E = ev.REPORT, ev.NO_REPORT, ev.SERVICE_ERROR
assert ev.summarize("complete", [R] * 5) == "complete: report created 5/5"
assert ev.summarize("no SKU", [N] * 5) == "no SKU: report created 0/5"
assert ev.summarize("no SKU", [N, E, N, E, N]) == "no SKU: report created 0/3 (2 errors)"
assert ev.summarize("complete", [R, R, E, R, E]) == "complete: report created 3/3 (2 errors)"
assert ev.summarize("no SKU", [N, N, E, N, N]) == "no SKU: report created 0/4 (1 error)"
assert ev.summarize("complete", [R, N, E, R, R]) == "complete: report created 3/4 (1 error)"
assert ev.summarize("no SKU", [E] * 5) == "no SKU: inconclusive, all 5 runs returned a service error"
print("test summarize leaves service errors out of the rate OK")

# --- classification and summary together, as main() uses them ---
answers = [MESSAGE, "Which SKU?", MESSAGE, "Which SKU?", "Which SKU?"]
outcomes = [ev.classify_run(answer, False, MESSAGE) for answer in answers]
assert ev.summarize("no SKU", outcomes) == "no SKU: report created 0/3 (2 errors)"
answers = [MESSAGE, "Waiting for approval.", "Waiting for approval.", MESSAGE, "Waiting for approval."]
outcomes = [ev.classify_run(answer, True, MESSAGE) for answer in answers]
assert ev.summarize("complete", outcomes) == "complete: report created 3/3 (2 errors)"
print("test a service error is neither a missing report nor counted in the rate OK")

# --- per-run line ---
report = {"status": "pending_approval", "sku": "KV-A-0001"}
assert ev.run_line("no SKU", E, MESSAGE, []) == "no SKU | service error (not counted)"
assert ev.run_line("complete", E, MESSAGE, [report]) == \
    f"complete | service error (not counted); report created anyway: {report}"
assert ev.run_line("complete", R, "Waiting.", [report]) == f"complete | report created: {report}"
assert ev.run_line("no SKU", N, "Which SKU?", []) == "no SKU | no report. Answer: Which SKU?"
print("test run_line shows service errors OK")

# --- main() with a fake bot module: no API, no real damage tool, no db or audit.db writes ---
# Set up only here, after the sys.modules checks above. Each fake report carries its case and
# run number, so the output shows which run's report is printed.
import contextlib  # noqa: E402
import io  # noqa: E402
import time  # noqa: E402
import types  # noqa: E402

import damage  # noqa: E402

NO_SKU_ANSWER = "Which SKU was damaged?"
SCRIPT = {  # one step per run; REPEATS is set to 4 below
    "complete": ["error", "report", "error+report", "report"],
    "no SKU": ["error", "none", "none", "none"],
}
test_cases = {name: ev.CASES[name] for name in SCRIPT}
case_of_question = {question: name for name, question in test_cases.items()}
calls = []
sleeps = []


def fake_report(case, run):
    return {"status": "pending_approval", "case": case, "run": run}


def fake_ask_with_memory(history, question, username=None):
    case = case_of_question[question]
    run = sum(1 for _, asked, _ in calls if asked == question) + 1
    calls.append((list(history), question, username))
    step = SCRIPT[case][run - 1]
    if step in ("report", "error+report"):
        damage.pending_reports.append(fake_report(case, run))  # only the in-memory list
    if step.startswith("error"):
        return MESSAGE
    if step == "report":
        return "The report is waiting for approval."
    return NO_SKU_ANSWER


fake_bot = types.ModuleType("bot")
fake_bot.SERVICE_UNAVAILABLE_MESSAGE = MESSAGE
fake_bot.ask_with_memory = fake_ask_with_memory

saved_cases, saved_repeats, saved_sleep = ev.CASES, ev.REPEATS, time.sleep
assert "bot" not in sys.modules
audit_before = stat_state(REAL_AUDIT_DB)
output = io.StringIO()
try:
    sys.modules["bot"] = fake_bot
    ev.CASES = test_cases
    ev.REPEATS = 4
    time.sleep = sleeps.append
    damage.pending_reports.clear()
    try:
        with contextlib.redirect_stdout(output):
            ev.main()
    except Exception as error:
        raise AssertionError(f"main() raised {error!r}; output so far:\n{output.getvalue()}") from error
finally:
    sys.modules.pop("bot", None)
    ev.CASES, ev.REPEATS, time.sleep = saved_cases, saved_repeats, saved_sleep
    damage.pending_reports.clear()

expected = (
    "complete | service error (not counted)\n"
    f"complete | report created: {fake_report('complete', 2)}\n"
    f"complete | service error (not counted); report created anyway: {fake_report('complete', 3)}\n"
    f"complete | report created: {fake_report('complete', 4)}\n"
    "complete: report created 2/2 (2 errors)\n"
    "\n"
    "no SKU | service error (not counted)\n"
    + f"no SKU | no report. Answer: {NO_SKU_ANSWER}\n" * 3
    + "no SKU: report created 0/3 (1 error)\n"
    "\n"
)
assert output.getvalue() == expected, "\n--- got ---\n" + output.getvalue() + "--- expected ---\n" + expected
assert calls == ([([], test_cases["complete"], ev.EVAL_USER)] * 4
                 + [([], test_cases["no SKU"], ev.EVAL_USER)] * 4), calls
assert sleeps == [4] * 8, sleeps
assert "rag" not in sys.modules
assert stat_state(REAL_AUDIT_DB) == audit_before, "main() with the fake bot changed the repo's audit.db"
assert ev.CASES is saved_cases and ev.REPEATS == saved_repeats and time.sleep is saved_sleep
print("test main() with a fake bot prints each run and the summary, service errors not counted OK")
