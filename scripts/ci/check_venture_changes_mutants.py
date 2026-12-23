"""A re-assessed venture must say what changed: each mutant here makes the report miss, invent or misattribute a change,
and tests/unit/test_greg_venture_changes.py must fail for it. Exit status 1 if any mutant survives or is stale.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

V, T, M = "greg/ventures.py", "greg/tribunal.py", "greg/mission_control.py"
TESTS = "tests/unit/test_greg_venture_changes.py"
MUTANTS = [
    (V, "a first assessment is reported as a change", "        if before is not None:\n            found",
     "        if True:\n            before = before or name\n            found"),
    (V, "evidence that goes back to an earlier memo is missed", "        if name not in memos or name == before:",
     "        if name not in memos or name == before or list(memos).index(name) < list(memos).index(before or name):"),
    (V, "every look at an unchanged memo is a change", "name not in memos or name == before:", "name not in memos:"),
    (V, "the verdicts are swapped", '"verdict_before": old["verdict"], "verdict": new["verdict"],',
     '"verdict_before": new["verdict"], "verdict": old["verdict"],'),
    (V, "the line always says the verdict moved", 'if out["verdict_moved"] else', "if True else"),
    (V, "a closed gap is not named", 'if m not in b["missing"]]', "if False]"),
    (V, "an opened gap is not named", 'if m not in a["missing"]]', "if False]"),
    (V, "a new conflict in the evidence is not named", 'if t not in a.get("contradictions", [])]', "if False]"),
    (V, "a settled conflict is not named", 'if t not in b.get("contradictions", [])]', "if False]"),
    (V, "an added claim is not named", "for i, c in now.items() if i not in was]", "for i, c in now.items() if False]"),
    (V, "a dropped claim is not named", "for i, c in was.items() if i not in now]", "for i, c in was.items() if False]"),
    (V, "a claim that turned against the venture under the same id is not named", "if i in was and was[i] != c]",
     "if False]"),
    (V, "new organ code is not mentioned, so the evidence takes the credit", "    if code:  ", "    if False:  "),
    (T, "the morning report repeats an old change every day", 'if c["event_id"] in fresh]', "if True]"),
    (M, "Mission Control does not show it", 'if p["venture_changes"] else "")', 'if False else "")'),
    (M, "Mission Control prints source text as markup", '_e(c["summary"])', 'c["summary"]'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="venture-changes-mutants-"))
