"""When the selected cognition route refuses the inputs, the next competent route answers (Mind item 1, 2026-11-22).

Each mutant removes one part of the change in a scratch copy of the tree; a behavioral test must then fail. Bytecode
is never written and every __pycache__ is purged before each run, so no mutant is judged against a stale module.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_next_route.py"
ANSWERS = f"{TESTS}::test_a_continuous_programme_the_integer_route_refuses_is_answered_by_the_attached_lp_engine"
UNFORMED = f"{TESTS}::test_without_an_attached_engine_the_refusal_is_recorded_and_nothing_is_formed_by_the_compile"
REFUTED = f"{TESTS}::test_only_a_refusal_of_the_inputs_moves_to_another_route[inner2-False]"
MIXED = f"{TESTS}::test_only_a_refusal_of_the_inputs_moves_to_another_route[inner1-False]"
BOTH_REFUSE = f"{TESTS}::test_when_the_attached_engine_also_refuses_the_receipt_keeps_the_refused_route_whole"
C, G, L = "greg/cognition/compiler.py", "greg/genesis.py", "greg/cognition/linear.py"
MUTANTS = [
    ("a refused input ends the compile (the behaviour before this change)", C,
     "            if refused:\n", "            if False:\n", ANSWERS),
    ("a refuted or uncertain answer is retried on another route", C,
     '    if inner.get("abstention_state") != "ABSTAIN":\n        return []\n', "", REFUTED),
    ("a refusal mixed with another finding moves to another route", C,
     'all(m.startswith("MODEL_INVALID") for m in why)', 'any(m.startswith("MODEL_INVALID") for m in why)', MIXED),
    ("the refused route is not recorded", C, '                receipt["routes_tried"] = [tried]\n', "", UNFORMED),
    ("the refused route's receipt is dropped from the chain", C,
     'receipt["intermediate_receipts"] = [inner["receipt_id"], *receipt["intermediate_receipts"]]', "pass", ANSWERS),
    ("the refused route's selection level is not restored when every formed engine refuses", C,
     'receipt["method_or_composition_selected"], receipt["selection_level"] = chosen["method"], level',
     'receipt["method_or_composition_selected"] = chosen["method"]', BOTH_REFUSE),
    ("lp.optimize has no cognition signature (no compile reaches it)", G,
     '    "signature": {"classes": ("optimization",), "required": ("variables", "objective", "constraints"),\n'
     '                  "optional": ()},\n', "", ANSWERS),
    ("the LP engine refuses the compiler's {name: [lower, upper]} variables", L,
     "    if isinstance(variables, dict):\n", "    if False:\n", ANSWERS),
]


def purge(repo: Path):
    for cache in repo.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def pytest(repo: Path, node: str):
    purge(repo)
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", node],
                          cwd=repo, env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=600)


def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-next-route-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        baseline = pytest(repo, TESTS)
        if baseline.returncode != 0:
            print("BASELINE_FAILS", baseline.stdout[-2000:])
            return 1
        print("BASELINE_PASSES")
        for name, relative, old, new, node in MUTANTS:
            path = repo / relative
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name); invalid += 1; continue
            path.write_text(original.replace(old, new))
            try:
                run = pytest(repo, node)
            finally:
                path.write_text(original)
            caught = (run.returncode == 1 and f"FAILED {node.split('::')[0]}::" in run.stdout
                      and "ERROR collecting" not in run.stdout)
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
