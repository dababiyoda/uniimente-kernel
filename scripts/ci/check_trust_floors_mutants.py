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
T, B, P, C = "greg/trust_floors.py", "greg/venture_books.py", "greg/path.py", "greg/tribunal.py"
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
    (T, "a paid case abandoned without its outcome breaks nothing", "        elif m.status in TERMINAL:", "        elif False:"),
    (T, "a paid case past its horizon is still only owed", '"+00:00")) <= now:', '"+00:00")) <= now and False:'),
    (T, "a payment delivered by a later case stays broken",
     '        if any(missions[mid].status == "ACHIEVED" and _served(journal, mid, missions[mid].spec) for mid in carried):',
     "        if False:"),
    (T, "a broken floor leaves the surplus in place", '            row["surplus_for_reinvestment"] = None\n', ""),
    (T, "the surplus trust cost is not shown",
     ", surplus_before_trust_floors=surplus)", ")"),
    (T, "a broken floor does not refuse the claim", '"REFUSED" if why else "SUPPORTED"', '"SUPPORTED"'),
    (T, "one venture's broken floor is another's", 'by_venture.get(row["venture"]), row', "next(iter(by_venture.values()), None), row"),
    (T, "what is not measured is not said", '"not_measured": list(NOT_MEASURED)', '"not_measured": []'),
    (B, "the books ignore the floors", "    return trust_floors.hold(out, trust_floors.floors(journal, now), cases)\n",
     "    return out\n"),
    (T, "one immaterial failure ends the claim", "    return (BROKEN if material else IMPAIRED), material",
     "    return BROKEN, material"),
    (T, "no failure is ever material", "    return (BROKEN if material else IMPAIRED), material", "    return IMPAIRED, material"),
    (T, "a marked breach is not material", ' for b in causes if b.get("breach")]', " for b in ()]"),
    (T, "a broken case counts as a sound one", "len(failed) >= len(sound - failed)", "len(failed) >= len(sound)"),
    (T, "two causes of one case count as two cases", "len(failed) >= len(sound - failed)", "len(causes) >= len(sound - failed)"),
    (T, "a broken case's revenue stays in the surplus", "Decimal(surplus) - at_risk", "Decimal(surplus)"),
    (T, "the surplus goes below zero", 'max(Decimal(surplus) - at_risk, Decimal("0.00"))', "Decimal(surplus) - at_risk"),
    (T, "another currency's case is priced here", ' and c[1] == row["currency"]', ""),
    (T, "a refunded case is taken off the surplus twice", "Decimal(kept.get(mid, c[2]))", "Decimal(c[2])"),
    (T, "a buyer refunded in full is still owed", "        if _returned(m.spec):", "        if False:"),
    (T, "any refund settles the case", '["state"] == TERMINATED', '["state"] != "RETAINED"'),
    (T, "a broken case is not listed", "broken_cases=why, ", ""),
    (T, "an accept without the founder key lifts a rejection", 'or e.payload["command_digest"] in by_founder', "or True"),
    (T, "a confirmation GREG wrote counts as the buyer's", ' and _served(journal, mid, missions[mid].spec)', ""),
    (T, "a step of GREG's may claim the confirmation", '"outcome_confirmed" not in own and ', ""),
    (P, "a venture whose floor is broken may still teach", ' if t["from_venture"] not in broken]', "]"),
    (C, "any word marks a breach", 'or body["breach"] not in BREACHES', ""),
    (C, "an acceptance may carry a breach", 'body["verdict"] != "reject" or ', ""),
    (C, "a marked breach is not recorded", '**({"breach": body["breach"]} if "breach" in body else {})}', "}"),
    (P, "N7 does not name the broken floor", 'if distrusted else ""', 'if False else ""'),
]


if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="trust-floors-mutants-", root=ROOT))
