"""Each way of letting a corrected output be consumed or credited again must fail the correction-watch tests
(directive S43.A4 and S45.A3, unit S45-A).

Every mutant runs in a scratch copy of the repository, with bytecode off, so a stale compiled module can never
stand in for the mutated source. A mutant whose anchor text is not found exactly once is STALE and fails the gate.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TEST = "tests/unit/test_greg_correction_watch.py"
MISSIONS, CORRECTIONS = "greg/missions.py", "greg/corrections.py"
MUTANTS = [
    ("a step consumes a corrected output", MISSIONS,
     "        if corrected is not None:       # an output corrected after delivery is never consumed silently\n",
     "        if False:\n"),
    ("a held step asks for a new strategy instead of naming the correction", MISSIONS,
     "        if not candidates and corrected:\n", "        if False:\n"),
    ("the correction blocker lifts while its input is still held", MISSIONS,
     "        except CorrectionHold as exc:\n            return False, str(exc)\n",
     "        except CorrectionHold as exc:\n            return True, str(exc)\n"),
    ("the founder's approve does not re-confirm", CORRECTIONS,
     '            if hold["scope_digest"] not in approved:\n', "            if True:\n"),
    ("an approve covers every step", CORRECTIONS,
     '"role": role, "step": step,\n', '"role": role, "step": "any",\n'),
    ("an action and a check of one name share an approve", CORRECTIONS,
     '"mission": mission_id, "role": role,', '"mission": mission_id,'),
    ("a held step keeps another signed way from running", MISSIONS,
     "            other = None if resolved else self._other_route(m, now, failing)\n", "            other = None\n"),
    ("a check this rung does not pursue counts as another way", MISSIONS,
     'set(s["advances"]) & pursued', 'set(s["advances"]) - {c for c, o in m.observations.items() if (o or {}).get("passed")}'),
    ("a check the reading could not decide counts as another way", MISSIONS,
     "        pursued = failing - self.inconclusive -", "        pursued = failing -"),
    ("an ask outlives its mission", MISSIONS,
     '("CAPABILITY_ATTACH", "CORRECTED_INPUT") and request', '("CAPABILITY_ATTACH",) and request'),
    ("a revoked phone's approve still releases the step", MISSIONS,
     'GATE_SCOPE_ASKS += ("CORRECTED_INPUT",)', 'NO_AUTHORITY_ASKS += ("CORRECTED_INPUT",)'),
    ("an ask stays open after another way met its checks", MISSIONS,
     '                    self._close_corrected_input(m, step, now)\n', "                    pass\n"),
    ("a re-read of the rejected content is consumed", CORRECTIONS,
     '                      if c["cause_id"] not in direct]\n', "                      if False]\n"),
    ("a held step is never put to the founder", MISSIONS,
     '"request_id": self._ask_corrected_input(m, aid, hold, now),', '"request_id": "none",'),
    ("the impugned content is not recorded", CORRECTIONS,
     "        if content is not None:          # the impugned output itself",
     "        if False:          # the impugned output itself"),
    ("the watch copies a sensor that is not read-only", CORRECTIONS,
     '                   "its sensor is not a read-only capability" if manifest is None\n'
     '                   or getattr(manifest, "consequence_class", None) != "read_only" else\n',
     '                   "its sensor is not a read-only capability" if manifest is None else\n'),
    ("the watch keeps its own holds as claims to watch", CORRECTIONS,
     "        if claim[\"mission_id\"] == mission_id:\n            continue                        # the watch's own",
     "        if False:\n            continue                        # the watch's own"),
]


def main() -> int:
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-correction-watch-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"}
        base = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST],
                              cwd=repo, env=env, capture_output=True, text=True, timeout=900)
        if base.returncode != 0:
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
                run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST],
                                     cwd=repo, env=env, capture_output=True, text=True, timeout=900)
            finally:
                path.write_text(original)
            caught = run.returncode == 1 and f"FAILED {TEST}::" in run.stdout and "ERROR collecting" not in run.stdout
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} mutants caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
