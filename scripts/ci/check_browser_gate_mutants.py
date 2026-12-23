"""Each way of weakening browser.session's consequence gate or its signed action program must fail its test.

S31.A3 (method-level consequence gate) and S34.A3 (external content never writes the action program). The test drives a
real headless Chromium against a loopback page, so a run without Playwright or Chromium cannot pass: the unmutated run
is executed under GREG_REQUIRE_BROWSER=1, where a missing browser fails instead of skipping. Every mutant runs in a
scratch copy of the repository, with bytecode off. A mutant whose anchor text is not found exactly once is STALE and
fails the gate.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TEST = "tests/unit/test_greg_browser_consequence_gate.py"
MUTANTS = [
    ("the gate lets unknown methods through", "greg/computer.py",
     "        if kind not in (READ, INPUT):\n", "        if kind == CONSEQUENTIAL:\n"),
    ("a consequential method reclassified as page input", "greg/computer.py",
     '    "set_input_files": CONSEQUENTIAL, "evaluate": CONSEQUENTIAL, "evaluate_handle"',
     '    "set_input_files": INPUT, "evaluate": INPUT, "evaluate_handle"'),
    ("the program reaches the raw page", "greg/computer.py",
     "value = _run_step(gated, step,", "value = _run_step(page, step,"),
    ("validation stops checking each op's methods", "greg/computer.py",
     "        refused = [m for m in OP_METHODS.get(step[\"op\"], (\"?\",)) if method_class(m) not in (READ, INPUT)]\n",
     "        refused = []\n"),
    ("writes other than GET/HEAD leave the browser", "greg/computer.py",
     "        if request.method not in SAFE_METHODS or line.sealed:\n", "        if line.sealed:\n"),
    ("a worker's socket sends what the session types", "greg/computer.py",
     'for (const name of ["Worker", "SharedWorker",', 'for (const name of ['),
    ("a page's socket sends what the session types", "greg/computer.py",
     '                if not current["input"]:\n', "                if True:\n"),
    ("a beacon leaves while the page is left", "greg/computer.py",
     'fixed(Navigator.prototype, "sendBeacon", () => false);\n', ""),
    ("a page that rewrites itself gets its leave-page handlers back", "greg/computer.py",
     "    guard();\n    return out;\n", "    return out;\n"),
    ("the browser's own reports leave", "greg/computer.py",
     '",".join(FEATURES_OFF)', '",".join(FEATURES_OFF[3:])'),
    ("the network stays open after a credential is typed", "greg/computer.py",
     "                        line.seal()          # before the page can see it", "                        pass  # before"),
    ("a redirect reaches an unsigned origin", "greg/computer.py",
     '            if address not in self.origins or not (tunnel or parts.scheme == "http"):\n',
     '            if not (tunnel or parts.scheme == "http"):\n'),
    ("a typed credential may leave", "greg/computer.py",
     "    if not typed:\n        return False\n", "    if True:\n        return False\n"),
    ("a write that page input caused does not stop the session", "greg/computer.py",
     '(current["op"] in INPUT_OPS\n', '(False\n'),
    ("a refused write navigation reads as a failed step", "greg/computer.py",
     "                        if _write_stop(writes, index):      # the aborted write is why the step failed\n",
     "                        if False:\n"),
    ("any path is a data slot", "greg/computer.py",
     "        if not (isinstance(op, str) and path[2] in DATA_SLOTS.get(op, ())):\n",
     "        if not isinstance(op, str):\n"),
    ("a data slot takes structure", "greg/computer.py",
     '        elif not isinstance(ref, dict) or ref.get("type") not in SLOT_TYPES:\n', "        elif False:\n"),
    ("bind edges may write the program", "greg/computer.py",
     '"program; only an inline $from_action in a step\'s value is data" for edge in strategy.get("bind", [])]',
     '"program; only an inline $from_action in a step\'s value is data" for edge in ()]'),
    ("signing does not check the program", "greg/missions.py",
     "        refused = program_refusals(strategy)\n        if refused:\n",
     "        refused = program_refusals(strategy)\n        if False:\n"),
    ("a retained mission's program is not checked before it runs", "greg/missions.py",
     "        refused = program_refusals(s)        # a mission retained from before the program gate: held, never run\n"
     "        if refused:\n",
     "        refused = program_refusals(s)\n        if False:\n"),
]


def main() -> int:
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-browser-gate-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1", "GREG_REQUIRE_BROWSER": "1"}
        base = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-k", "not behind", TEST],
                              cwd=repo, env=env, capture_output=True, text=True, timeout=600)
        if base.returncode != 0 or " skipped" in base.stdout:
            print("UNMUTATED FAIL\n" + base.stdout[-2000:])
            return 1
        print("UNMUTATED PASS")
        for name, rel, old, new in MUTANTS:
            path = repo / rel
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name)
                invalid += 1
                continue
            path.write_text(original.replace(old, new))
            try:
                run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-k", "not behind", "-x", TEST],
                                     cwd=repo, env=env, capture_output=True, text=True, timeout=600)
            finally:
                path.write_text(original)
            caught = run.returncode == 1 and f"FAILED {TEST}::" in run.stdout and "ERROR collecting" not in run.stdout
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} mutants caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
