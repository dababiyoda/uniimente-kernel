"""Mind item 3, "Make those layers useful on the same mission" (2026-11-22): all five layers on one signed mission.

One test joins the layers: an acquired engine, a sensed number, a collective's choice through the founder's table, a
refused route followed by the next competent one, a challenge and an overlooked-requirement audit. Each mutant removes
one join in a scratch copy of the tree; the five-layers test must then fail. Bytecode is never written and every
__pycache__ is purged before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_mind_five_layers_one_mission.py"
NODE = f"{TESTS}::test_all_five_layers_serve_one_signed_mission"
C = "greg/cognition/compiler.py"
MUTANTS = [
    ("the next competent route is not tried after a refusal", C,
     "                if formed is not None:\n                    receipt[\"intermediate_receipts\"] = [inner",
     "                if False:\n                    receipt[\"intermediate_receipts\"] = [inner", NODE),
    ("the best answer is not challenged", C,
     "    if hinges:\n        receipt[\"dissent\"].append(f\"challenge:",
     "    if False:\n        receipt[\"dissent\"].append(f\"challenge:", NODE),
    ("the plan's own tail-bound requirement is never audited", C,
     '    plan["requirements"].append("tail bound: report',
     '    (lambda *_: None)("tail bound: report', NODE),
    ("the collective's raw choice reaches the plan instead of the founder's entry", "greg/pipeline.py",
     "                return copy.deepcopy(cases[output])\n", "                return copy.deepcopy(output)\n", NODE),
]

def purge(repo: Path):
    for cache in repo.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def pytest(repo: Path, node: str):
    purge(repo)
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", node],
                          cwd=repo, env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=600, check=False)


def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-five-layers-mutants-") as temp:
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
