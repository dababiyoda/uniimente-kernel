"""Each part of the black-start obligation inventory must fail its tests when removed (directive S47.A4).

    python scripts/ci/check_black_start_obligations_mutants.py

After a body is lost, repeating an action whose outcome nobody knows is the mistake that cannot be undone, and a
question or mission left off the list is one nobody goes back to. The mutants below remove, one at a time, what
greg/black_start.py reads to say so. Applied to a scratch copy, never to the working tree. Exit status 1 if any survives
or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_black_start.py"
B = "greg/black_start.py"
MUTANTS = [
    (B, "an action begun with no recorded outcome is not listed",
     'not in recorded]\n', 'not in recorded and False]\n'),
    (B, "an action whose outcome was recorded is listed as unknown", '                if (p["mission_id"], p["action_id"], '
     'p["attempt"]) not in recorded]', "                ]"),
    (B, "an UNCERTAIN action is not listed", "sorted(m.uncertain.items())]", "()]"),
    (B, "a finished mission is still owed", " if m.status not in TERMINAL]", "]"),
    (B, "what a mission waits on is not said", '"waits_on": waits_on(m.blocker or {})', '"waits_on": None'),
    (B, "unanswered questions are not listed", "    open_asks = book.open_requests()", "    open_asks = []"),
    (B, "an answered question is still listed", "    open_asks = book.open_requests()",
     "    open_asks = list(book.requests.values())"),
    (B, "an expired mandate is not said", '"+00:00")) <= now}', '"+00:00")) <= now and False}'),
    (B, "the notification leaves out what is owed", '    if owed is not None:', "    if False:"),
    (B, "the report leaves out what is owed", '        report["obligations"] = _obligations(journal, now)\n',
     '        report["obligations"] = None\n'),
]


if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="black-start-obligations-mutants-", root=ROOT))
