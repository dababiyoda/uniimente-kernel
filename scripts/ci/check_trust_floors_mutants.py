"""Each trust-floor safeguard must fail its tests when removed (directive S44.A2).

    python scripts/ci/check_trust_floors_mutants.py

A venture's reinvestable surplus counted for good once a case had been accepted: a later signed rejection, a refuted
appraisal, or a second customer who paid and was never served left it unchanged. The mutants below remove, one at a
time, what ends that (greg/trust_floors.py) and the readers that apply it. Applied to a scratch copy, never to the
working tree. Exit status 1 if any survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_trust_floors.py"
T, B, P = "greg/trust_floors.py", "greg/venture_books.py", "greg/path.py"
MUTANTS = [
    (T, "a founder rejection breaks nothing", '        if e.payload["verdict"] == "reject":', "        if False:"),
    (T, "an earlier acceptance outlives a later rejection", "            verdicts[mid] = e\n",
     "            verdicts.setdefault(mid, e)\n"),
    (T, "a rejected appraisal is not a rejected outcome", '("mission.achieved", "mission.appraised")',
     '("mission.achieved",)'),
    (T, "a refuted appraisal breaks nothing", '("REPLICATION_FAILED", "APPRAISAL_REFUTED")', '("REPLICATION_FAILED",)'),
    (T, "a failed replication breaks nothing", '("REPLICATION_FAILED", "APPRAISAL_REFUTED")', '("APPRAISAL_REFUTED",)'),
    (T, "a source that moved on breaks the floor", 'if p["class"] in IMPUGNING and ', "if "),
    (T, "a requalified cause still breaks the floor", ' and p["cause_id"] not in requalified', ""),
    (T, "a paid case abandoned without its outcome breaks nothing", "        if m.status in TERMINAL:", "        if False:"),
    (T, "a paid case past its horizon is still only owed", '"+00:00")) <= now:', '"+00:00")) <= now and False:'),
    (T, "a payment delivered by a later case stays broken",
     '        if any(missions[mid].status == "ACHIEVED" for mid in carried):', "        if False:"),
    (T, "a broken floor leaves the surplus in place", '            row["surplus_for_reinvestment"] = None\n', ""),
    (T, "the surplus trust cost is not shown",
     '            row["surplus_before_trust_floors"] = row.get("surplus_for_reinvestment")\n', ""),
    (T, "a broken floor does not refuse the claim", '"REFUSED" if why else "SUPPORTED"', '"SUPPORTED"'),
    (T, "one venture's broken floor is another's", 'by_venture.get(row["venture"])', "next(iter(by_venture.values()), None)"),
    (T, "what is not measured is not said", '"not_measured": list(NOT_MEASURED)', '"not_measured": []'),
    (B, "the books ignore the floors", "    return trust_floors.hold(out, trust_floors.floors(journal, now))\n",
     "    return out\n"),
    (P, "N7 does not name the broken floor", 'if distrusted else ""', 'if False else ""'),
]


if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="trust-floors-mutants-", root=ROOT))
