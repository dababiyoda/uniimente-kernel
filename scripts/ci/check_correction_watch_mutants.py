"""Each way of letting a corrected output be consumed or credited again must fail the correction-watch tests
(directive S43.A4 and S45.A3, unit S45-A).

Every mutant runs in a scratch copy of the repository, with bytecode off, so a stale compiled module can never
stand in for the mutated source. A mutant whose anchor text is not found exactly once is STALE and fails the gate.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TEST = "tests/unit/test_greg_correction_watch.py"
MISSIONS, CORRECTIONS, SETTLEMENT = "greg/missions.py", "greg/corrections.py", "greg/cognition/settlement.py"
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
     '(answers.get(c["request_id"]) or {}).get("answer") == "approve":\n                continue\n            return {**c, "receipt": r}',
     '(answers.get(c["request_id"]) or {}).get("answer") == "never":\n                continue\n            return {**c, "receipt": r}'),
    ("a re-read of the rejected content is consumed", CORRECTIONS,
     '            found += [{**c, "by": "the same content"} for c in holds.get("content:" + json.dumps(contents[r]), ())]\n',
     "            found += []\n"),
    ("a held step is never put to the founder", CORRECTIONS,
     "        elif consumers:                  # nothing else asks", "        elif False:                  # nothing else asks"),
    ("the impugned content is not recorded", CORRECTIONS,
     "        if content is not None:          # the impugned output itself",
     "        if False:          # the impugned output itself"),
    ("settlement credits a contaminated outcome", SETTLEMENT,
     '        if appraisal is None or not data.get("receipt") or contained(data["receipt"]):\n',
     '        if appraisal is None or not data.get("receipt"):\n'),
    ("a re-observation of impugned content is credited", CORRECTIONS,
     "        return by_content.get(json.dumps(content)) if content else None\n", "        return None\n"),
    ("the invalidation does not name its contaminating cause", SETTLEMENT,
     "            if cause is not None:       # contaminated", "            if False:       # contaminated"),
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
