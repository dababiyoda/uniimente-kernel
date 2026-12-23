"""Each safeguard of the forecast_then_pack composition must fail its tests when removed (P6 v7: GREG lays one CI
run's jobs onto K runners from each job's duration history).

    python scripts/ci/check_pack_recipe_mutants.py

Mutants are applied to greg/cognition/composition.py in a scratch copy of the repository, never to the working tree.
A mutant is caught only when tests/unit/test_greg_composition_pack.py reports a FAILED test (an import or collection
error does not count). Exit status 1 if any mutant survives or no longer applies.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

COMPOSITION = "greg/cognition/composition.py"
TESTS = "tests/unit/test_greg_composition_pack.py"
MUTANTS = [
    (COMPOSITION, "a packing that drops a job is accepted",
     "    return loads if sorted(seen) == list(range(len(sizes))) else None",
     "    return loads"),
    (COMPOSITION, "a packing over the capacity is accepted",
     "        if loads is None or max(loads) > mid or out.get(\"bins\") != len(loads):",
     "        if loads is None or out.get(\"bins\") != len(loads):"),
    (COMPOSITION, "more runners than declared count as fitting",
     "        if len(loads) <= count:",
     "        if len(loads) <= count + 1:"),
    (COMPOSITION, "the bisection stops one capacity short of the optimum",
     "            best, hi = (mid, out[\"packing\"]), mid - 1",
     "            best, hi = (mid, out[\"packing\"]), mid - 2"),
    (COMPOSITION, "the forecast quantile is ignored (the median is always planned)",
     "                       {\"history\": j[\"history\"], \"horizon\": 1, \"levels\": [level]}, **kw)\n        receipt[\"stages\"].append(_op_summary(f\"forecast:{j['job']}\", f))",
     "                       {\"history\": j[\"history\"], \"horizon\": 1, \"levels\": [0.5]}, **kw)\n        level = 0.5\n        receipt[\"stages\"].append(_op_summary(f\"forecast:{j['job']}\", f))"),
    (COMPOSITION, "an abstaining forecast is planned as a zero-second job",
     "        if not _answered(f):\n            return finish(\"STAGE_ABSTAINED\", f\"forecast {j['job']}: {f['abstention_state']}\")",
     "        if not _answered(f):\n            sizes.append(1)\n            continue"),
    (COMPOSITION, "duplicate job names are accepted",
     "    if len({j[\"job\"] for j in jobs}) != len(jobs):",
     "    if False:"),
    (COMPOSITION, "a boolean runner count is accepted",
     "    if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= PACK_MAX_RUNNERS:",
     "    if not isinstance(count, int) or not 1 <= count <= PACK_MAX_RUNNERS:"),
    (COMPOSITION, "a non-positive duration is accepted",
     "            if not _real(x, \"a duration\") > 0:",
     "            if not _real(x, \"a duration\") >= 0:"),
    (COMPOSITION, "the plan pads no empty runners (fewer runners than declared)",
     "    runners = [[jobs[i][\"job\"] for i in runner] for runner in packing] + [[]] * (count - len(packing))",
     "    runners = [[jobs[i][\"job\"] for i in runner] for runner in packing]"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, "pack-recipe-mutants-"))
