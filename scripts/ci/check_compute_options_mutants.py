"""Each safeguard of the COMPUTE ask's options (S48.A2, S71.A2) must fail a behavioural test when removed."""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_compute_options.py"
M, COMPUTE, BODY = "greg/compute_options.py", "greg/compute.py", "greg/body.py"
MUTANTS = [
    (M, "capacity is recommended before the optimization was tested", 'if tested["result"] == "UNTESTED":', "if False:"),
    (M, "an optimization that did nothing is called an improvement",
     '"result": "IMPROVED" if faster else "NOT_IMPROVED"', '"result": "IMPROVED"'),
    (M, "a handful of steps decides", "if min(len(before), len(after)) < compute.MIN_REPLICATES:",
     "if min(len(before), len(after)) < 1:"),
    (M, "steps from before the answer count as after it", 'if s["position"] > standing["closed_at"]]', "if True]"),
    (M, "the dearer option is named", '"cloud" if hours < out["break_even_hours"] else "node"',
     '"node" if hours < out["break_even_hours"] else "cloud"'),
    (M, "a stale price decides", "    if stale:\n", "    if False:\n"),
    (M, "an unpriced option is compared", "    if missing:\n", "    if missing and False:\n"),
    (M, "a full disk is answered with cloud", 'if use["resource"] not in COMPARABLE:', "if False:"),
    (M, "downtime counts as constrained time", "if 0 < g <= GAP_FACTOR * usual and", "if 0 < g and"),
    (M, "an interval is constrained by one end", "held(a[1]) and held(b[1])", "held(b[1])"),
    (M, "an hour of history is projected to a month", "    if span < MIN_HISTORY_HOURS:", "    if span <= 0:"),
    (M, "a non-number is a price", "if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value",
     "if not isinstance(value, (int, float)) or not 0 < value"),
    (M, "a price needs no source", "if not isinstance(source, str) or not source.strip():",
     "if not isinstance(source, str):"),
    (M, "a price may be dated tomorrow", "    if as_of > today:", "    if False:"),
    (M, "a deeply nested file stops the body", "except (OSError, ValueError, RecursionError) as exc:",
     "except (OSError, json.JSONDecodeError) as exc:"),
    (M, "an oversized file is read", "path.stat().st_size > PRICES_MAX_BYTES", "False"),
    (COMPUTE, "the ask ignores the price file", "standing, home)", "standing, None)"),
    (BODY, "the running body passes no home", "compute.recommend(self.journal, self.layout.home)",
     "compute.recommend(self.journal)"),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="compute-options-mutants-", root=ROOT))
