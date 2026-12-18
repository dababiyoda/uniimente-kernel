"""The 19 section-6 mental-model operators compute what they claim: each computation, slot and wire removed.

    python scripts/ci/check_compiler_operator_mutants.py

One mutant per operator of ``greg.cognition.compiler`` that v11 lane D made executable (about one per computing
operator, one per stance, the routed Fermi operator excepted: it adds no computation of its own), plus the three wires
that put them on the compile path: the ``compile.models`` key check, the receipt's ``operator_analyses`` and the
models-only ``ANALYZED`` route. Each is applied in a scratch copy of the repository (never the working tree) and must
make a test of ``tests/unit/test_greg_compiler_operators.py`` FAIL (an import or collection error does not count).
Exit status 1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
COMPILER = "greg/cognition/compiler.py"
TESTS = "tests/unit/test_greg_compiler_operators.py"

MUTANTS = [
    (COMPILER, "expected value ignores the probabilities",
     "    ev = {k: sum(p * x for p, x in d) for k, d in options.items()}",
     "    ev = {k: sum(x for p, x in d) for k, d in options.items()}"),
    (COMPILER, "opportunity cost forgets the forgone alternative",
     "    profit = values[chosen] - values[forgone]", "    profit = values[chosen]"),
    (COMPILER, "optionality ignores the cost of delay",
     "    wait = sum(probs[s] * max(row[s] for row in actions.values()) for s in probs) - delay",
     "    wait = sum(probs[s] * max(row[s] for row in actions.values()) for s in probs)"),
    (COMPILER, "counterfactuals add the baseline instead of subtracting it",
     '        effect[k] = outcome[k] - _num(row["counterfactual"]', '        effect[k] = outcome[k] + _num(row["counterfactual"]'),
    (COMPILER, "constraint analysis names the loosest constraint as binding",
     "    binding = _best(limits, low=True)", "    binding = _best(limits)"),
    (COMPILER, "systems thinking inverts loop polarity",
     '"polarity": "reinforcing" if gain > 0 else "balancing"', '"polarity": "reinforcing" if gain < 0 else "balancing"'),
    (COMPILER, "control points ignore a vertex-cut declaration",
     '    vertex = "target" in raw', "    vertex = False"),
    (COMPILER, "dependency analysis counts direct dependents only",
     "        out[n] = seen - {n}", "        out[n] = users[n] - {n}"),
    (COMPILER, "backcasting re-plans finished tasks",
     "        if t in needed or t in done:", "        if t in needed:"),
    (COMPILER, "weakest-link reasoning names the strongest link",
     "    weakest = _best(chain, low=True)", "    weakest = _best(chain)"),
    (COMPILER, "marginal analysis does not stop where marginal cost first exceeds marginal benefit",
     '        if step["marginal_benefit"] < step["marginal_cost"]:\n            break',
     '        if step["marginal_benefit"] < step["marginal_cost"]:\n            continue'),
    (COMPILER, "the Hill estimator divides by k + 1",
     "    h = sum(math.log(x / xs[k]) for x in xs[:k]) / k", "    h = sum(math.log(x / xs[k]) for x in xs[:k]) / (k + 1)"),
    (COMPILER, "concentration is the mean share, not the Herfindahl-Hirschman index",
     "    hhi = sum(s * s for s in shares.values())", "    hhi = sum(shares.values()) / len(shares)"),
    (COMPILER, "asymmetry ignores the ruin bound",
     '        eligible = {k: r["expected_value"] for k, r in rows.items() if r["max_loss"] <= bound}',
     '        eligible = {k: r["expected_value"] for k, r in rows.items()}'),
    (COMPILER, "regenerative impact misses a participant made slightly worse off",
     '"worse_off": sorted(p for p, v in changes.items() if v < 0),',
     '"worse_off": sorted(p for p, v in changes.items() if v < -1),'),
    (COMPILER, "Bayesian updating ignores the evidence",
     "            joint[h] *= p\n", "            joint[h] *= 1.0\n"),
    (COMPILER, "first principles verifies only the first premise",
     "               for i, p in enumerate(premises)]", "               for i, p in enumerate(premises[:1])]"),
    (COMPILER, "steelmanning marks an unstated opposing case as stated",
     '"status": "STATED" if case is not None else "OPEN"', '"status": "STATED"'),
    (COMPILER, "an unknown mental model is accepted",
     "not models or set(models) - set(MODEL_KEYS)):", "not models):"),
    (COMPILER, "the receipt drops the operator analyses",
     '            receipt["operator_analyses"] = plan["analyses"]', "            pass"),
    (COMPILER, "a models-only request falls through to the method routes",
     '    if body.get("models") and not data:', "    if False:"),
]


def main() -> int:
    return run(MUTANTS, TESTS, "greg-compiler-operator-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
