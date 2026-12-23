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
    (B, "a dispatch with no receipt is not listed", "            unknown.append({**row,", "            ({**row,"),
    (B, "an action whose outcome was recorded is listed as unknown",
     '        if (mid, aid, p["attempt"]) in recorded:', "        if False:"),
    (B, "an intent the Gate never dispatched is listed as unknown",
     "            continue                 # the Gate never dispatched it: nothing happened",
     '            claims = [type("C", (), {"payload": {}})]'),
    (B, "a free read is listed as unknown", "        elif not _free_read(", "        elif True or not _free_read("),
    (B, "a step its mission does not name passes as a free read", "    return (step is not None and", "    return ("),
    (B, "a capability nobody registered passes as a free read", " and manifest is not None and manifest.consequence_class "
     '== "read_only"', ' and (manifest is None or manifest.consequence_class == "read_only")'),
    (B, "a write passes as a free read", 'manifest.consequence_class == "read_only"', "True"),
    (B, "a paid read passes as a free read", ' <= 0)\n', ' <= 1e9)\n'),
    (B, "a receipt nobody recorded is not listed", "            unrecorded.append({**row,", "            ({**row,"),
    (B, "an inventory that fails loses the whole report", "        except Exception as exc:       # one record",
     "        except ZeroDivisionError as exc:       # one record"),
    (B, "a failed inventory is not said", '    if owed is not None and "unavailable" in owed:',
     '    if owed is not None and "unavailable" in owed and False:'),
    (B, "a command nobody read is not listed", 'layout.inbox.glob("*.json")', 'layout.inbox.glob("*.none")'),
    (B, "an UNCERTAIN action is not listed", "sorted(m.uncertain.items())]", "()]"),
    (B, "a finished mission is still owed", " if m.status not in TERMINAL]", "]"),
    (B, "what a mission waits on is not said", '"waits_on": waits_on(m.blocker or {})', '"waits_on": None'),
    (B, "unanswered questions are not listed", "    open_asks = book.open_requests()", "    open_asks = []"),
    (B, "an answered question is still listed", "    open_asks = book.open_requests()",
     "    open_asks = list(book.requests.values())"),
    (B, "an expired mandate is not said", '"+00:00")) <= now}', '"+00:00")) <= now and False}'),
    (B, "the notification leaves out what is owed", "    elif owed is not None:", "    elif False:"),
    (B, "the report leaves out what is owed", "            report[\"obligations\"] = _obligations(journal, layout, now)\n",
     "            report[\"obligations\"] = None\n"),
]


if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="black-start-obligations-mutants-", root=ROOT))
