"""receipt.py: the damage report section under the reply. The model call is a fake: no API.
The wiring in bot.py is tested with its own functions, taken from the source: importing bot
would embed the policy PDF (API quota)."""
import ast
import inspect
import os
import shutil
import sys
import tempfile
from datetime import datetime

import audit
import config
import damage
import db
import fixtures
import receipt
import tools as tools_module
from damage import pending_reports
from tools import check_stock, find_product

BOT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bot.py")
UNAVAILABLE = "The service is unavailable."
NOTHING = "\n\n---\nNo damage report was created by this message."
CLAIM = "The report is waiting for approval."

logged = []
results = []  # what the fake model got back from the tools


def search_policy(query: str) -> dict:
    """Stands in for rag.search_policy (importing rag uses API quota)."""
    return {"sources": []}


def make_tools(username, on_report):
    tools = [find_product, check_stock, search_policy]
    if username:
        tools.append(damage.make_damage_tool(username, on_report))
    return tools


def model(*calls, answer="Report created."):
    """A fake model call: runs the tools in order, then returns the answer ("error": failure).
    Like the real library, a tool that raises gives the model an error instead."""
    def call_model(history, tools):
        by_name = {tool.__name__: tool for tool in tools}
        for name, *args in calls:
            try:
                results.append(by_name[name](*args))
            except Exception as error:
                results.append({"error": str(error)})
        return answer

    return call_model


def report(cases, location="A-3-1", reason="wet"):
    return ("prepare_damage_report", "KV-A-0003", location, cases, reason)


def turn(*calls, answer="Report created.", history=None, username="anna"):
    return receipt.run_turn(
        [] if history is None else history, "question", username, make_tools,
        model(*calls, answer=answer), lambda *entry: logged.append(entry), UNAVAILABLE)


def block(cases, location="A-3-1", index=0):
    report_id = pending_reports[index]["report_id"]
    return (f"Damage report ID {report_id} is waiting for approval: SKU KV-A-0003, "
            f"location {location}, {cases} cases.")


def case_1_claim_without_tool():
    for answer in (CLAIM, "APPROVAL is pending.", "A supervisor must Approve it.",
                   "A jelentés JÓVÁHAGYÁSRA vár.", "Jóváhagyásra elküldtem."):
        assert turn(answer=answer) == answer + NOTHING, answer
    assert logged[0] == ("question", CLAIM + NOTHING, "anna"), logged


def case_2_claim_after_lookup():
    for call in (("find_product", "pasta"), ("check_stock", "KV-A-0003")):
        assert turn(call, answer=CLAIM) == CLAIM + NOTHING, call


def case_3_policy_answer():
    answer = "Returns need the approval of a supervisor (Source 1)."
    assert turn(("search_policy", "returns"), answer=answer) == answer
    assert turn(("check_stock", "KV-A-0003"), ("search_policy", "returns"), answer=answer) == answer


def case_4_report_with_both_warnings():
    db.insert_damage(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "KV-A-0003", "A-3-1", 9,
                     "crushed", "sam")
    entry_id = db.list_damage()[0][0]
    history = []
    reply = turn(report(9), answer="It is waiting.", history=history)
    expected = ("It is waiting.\n\n---\n" + block(9) + "\n"
                "WARNING: Check the stock at A-3-1: 18 damaged cases, system stock 12 cases.\n"
                f"LIKELY DUPLICATE: saved entry ID {entry_id} (9 cases).")
    assert reply == expected, reply
    assert [item["parts"][0]["text"] for item in history] == ["question", "It is waiting."], history
    assert logged == [("question", expected, "anna")], logged


def case_5_failure_after_report():
    history = [{"role": "user", "parts": [{"text": "hi"}]},
               {"role": "model", "parts": [{"text": "hello"}]}]
    before = list(history)
    reply = turn(report(2), answer="error", history=history)
    expected = UNAVAILABLE + "\n\n---\n" + block(2)
    assert reply == expected, reply
    assert history == before, history
    assert logged == [("question", expected, "anna")], logged


def case_6_failure_without_report():
    history = []
    for calls in ((), (("prepare_damage_report", "KV-A-0003"),)):
        assert turn(*calls, answer="error", history=history) is None, calls
    assert history == [] and logged == [], (history, logged)


def case_7_identical_report_once():
    first = turn(report(2), report(2))
    assert len(pending_reports) == 1, pending_reports
    assert first == "Report created.\n\n---\n" + block(2), first
    assert turn(report(2)) == first


def case_8_two_reports():
    reply = turn(report(2), report(5, "A-1-1"))
    first, second = reply.split("\n\n---\n")[1].split("\n\n")
    assert first == block(2), first
    assert second.startswith(block(5, "A-1-1", 1) + "\nWARNING: Check the location A-1-1"), second


def case_9_rejected():
    missing = ("prepare_damage_report", "KV-A-0003", "A-3-1")
    for calls in ((missing,), (("check_stock", "KV-A-0003"), missing),
                  (("search_policy", "damage"), missing)):
        assert turn(*calls) == "Report created." + NOTHING, calls
    assert pending_reports == []


def case_10_rejected_and_created():
    reply = turn(("prepare_damage_report", "KV-A-0003"), report(2))
    assert reply == "Report created.\n\n---\n" + block(2), reply


def case_11_warning_fails():
    def broken(sku, location_code):
        raise RuntimeError("database is locked")

    original = damage.stock_warning
    damage.stock_warning = broken
    try:
        reply = turn(report(2))
    finally:
        damage.stock_warning = original
    assert "error" in results[0], results
    assert reply == "Report created.\n\n---\n" + block(2), reply


def case_12_no_username():
    assert turn(answer=CLAIM, username=None) == CLAIM
    assert turn(("find_product", "pasta"), answer=CLAIM, username=None) == CLAIM
    assert turn(answer="error", username=None) is None


def case_13_model_result():
    db.insert_damage(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "KV-A-0003", "A-3-1", 20,
                     "crushed", "sam")
    reply = turn(report(20))
    assert "WARNING: " in reply and "DUPLICATE" in reply, reply
    assert results == [{key: value for key, value in pending_reports[0].items()
                        if key != "report_id"}], results


def case_14_wrapped_tools():
    recorder = receipt.TurnRecorder()
    for tool in make_tools("anna", recorder.add_report):
        wrapped = recorder.wrap(tool)
        assert inspect.isfunction(wrapped)
        assert wrapped.__name__ == tool.__name__
        assert wrapped.__doc__ == tool.__doc__
        assert inspect.signature(wrapped) == inspect.signature(tool)


def load_bot(call_gemini):
    """The real build_tools and ask_with_memory of bot.py (with its tool list and message),
    compiled from the source. Only the model call, the log and search_policy are fakes."""
    with open(BOT_PATH, encoding="utf-8") as file:
        tree = ast.parse(file.read())
    wanted = ["SERVICE_UNAVAILABLE_MESSAGE", "READ_ONLY_TOOLS", "build_tools", "ask_with_memory"]
    found = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [target.id for target in node.targets if isinstance(target, ast.Name)]
        else:
            continue
        found.update({name: node for name in names if name in wanted})
    missing = [name for name in wanted if name not in found]
    assert not missing, f"not found at module level in bot.py: {missing}"

    namespace = {name: getattr(tools_module, name) for name in dir(tools_module)}
    namespace.update(config=config, receipt=receipt, search_policy=search_policy,
                     make_damage_tool=damage.make_damage_tool, call_gemini=call_gemini,
                     log_interaction=lambda *entry: logged.append(entry))
    module = ast.Module(body=[found[name] for name in wanted], type_ignores=[])
    exec(compile(module, BOT_PATH, "exec"), namespace)
    return namespace


def case_15_bot_wiring_report():
    bot = load_bot(model(report(2), answer="Done."))
    reply = bot["ask_with_memory"]([], "question", "anna")
    assert len(pending_reports) == 1, (pending_reports, results)
    assert "No damage report was created" not in reply, reply
    assert "is waiting for approval" in reply, reply
    assert reply == "Done.\n\n---\n" + block(2), reply


def case_16_bot_wiring_claim_without_tool():
    bot = load_bot(model(answer=CLAIM))
    reply = bot["ask_with_memory"]([], "question", "anna")
    assert reply == CLAIM + NOTHING, reply
    assert pending_reports == []


def case_17_small_talk():
    for answer in ("Hello", "Thank you"):
        for calls in ((), (("find_product", "pasta"),), (("check_stock", "KV-A-0003"),)):
            assert turn(*calls, answer=answer) == answer, (answer, calls)


CASES = [case_1_claim_without_tool, case_2_claim_after_lookup, case_3_policy_answer,
         case_4_report_with_both_warnings, case_5_failure_after_report,
         case_6_failure_without_report, case_7_identical_report_once, case_8_two_reports,
         case_9_rejected, case_10_rejected_and_created, case_11_warning_fails,
         case_12_no_username, case_13_model_result, case_14_wrapped_tools,
         case_15_bot_wiring_report, case_16_bot_wiring_claim_without_tool,
         case_17_small_talk]

audit_dir = tempfile.mkdtemp()
original_audit_path = audit.AUDIT_DB_PATH
audit.AUDIT_DB_PATH = os.path.join(audit_dir, "audit.db")
try:
    for case in CASES:
        original_path, temp_dir = fixtures.setup_test_db()
        pending_reports.clear()
        logged.clear()
        results.clear()
        try:
            case()
        finally:
            pending_reports.clear()
            fixtures.cleanup_test_db(original_path, temp_dir)
        print(f"test {case.__name__} OK")
finally:
    audit.AUDIT_DB_PATH = original_audit_path
    shutil.rmtree(audit_dir, ignore_errors=True)

assert "bot" not in sys.modules and "rag" not in sys.modules
print("test neither bot nor rag was imported OK")
