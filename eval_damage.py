import time

import bot
import damage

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

for name, question in CASES.items():
    created = 0
    for run in range(REPEATS):
        damage.pending_reports.clear()
        answer = bot.ask_with_memory([], question, EVAL_USER)
        if damage.pending_reports:
            created += 1
            print(name, "| report created:", damage.pending_reports[0])
        else:
            print(name, "| no report. Answer:", answer)
        time.sleep(4)
    print(f"{name}: report created {created}/{REPEATS}\n")