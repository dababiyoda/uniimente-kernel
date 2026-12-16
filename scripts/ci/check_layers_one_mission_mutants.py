"""Mind item 3, "Make those layers useful on the same mission" (2026-11-22).

A chain stage that abstains for want of a built-but-unattached family is traced to the families serving its
declared operation, the mission asks the founder to attach exactly those, and once the founder has attached everything an ask named, the step that lacked it runs again
(each ask releasing one retry), so sensing, the collective and the specialist plan close one signed mission. Each
mutant removes one part of that in a scratch copy of the tree; the named test must then fail. Bytecode is never
written and every __pycache__ is purged before each run.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/integration/test_greg_mind_layers_one_mission.py"
ASKS = f"{TESTS}::test_a_sensing_stage_missing_its_tracker_asks_the_founder_to_attach_it_not_for_new_strategies"
LAYERS = f"{TESTS}::test_the_layers_answer_one_mission_once_the_founder_attaches_what_it_asked_for"
M = "greg/missions.py"
MUTANTS = [
    ("a chain stage's waiting families are never found", M,
     '            if not usable and reason.startswith("state "):', "            if False:", ASKS),
    ("a chain stage asks for families that serve another operation", M,
     ("            if operation not in CognitiveCapabilityProfile.from_dict(manifest.cognitive_profile).operations:\n"
      "                continue\n"), "", ASKS),
    ("a chain abstention makes no attach ask", M,
     '                and outcome.output.get("state") == "STAGE_ABSTAINED":', "                and False:", ASKS),
    ("an attach releases no retry", M,
     "        attached = [] if human or not failing else self._attached_since(m)",
     "        attached = []", LAYERS),
    ("a retry leaves the step marked as failed", M,
     "            if m.failed.get(data[\"action_id\"], \"\").startswith(\"executed but \"):\n                m.failed.pop(data[\"action_id\"])\n",
     "            if False:\n                m.failed.pop(data[\"action_id\"])\n", LAYERS),
    ("a retry leaves the pending effect to re-mark it", M,
     "                m.pending_effect.pop(data[\"action_id\"], None)    # else the next failing look re-marks it at once\n",
     "", LAYERS),
    ("an attach retries before every named family is attached", M,
     '            if all(self.registry.state.get(c) == "ATTACHED" for c in caps):',
     '            if any(self.registry.state.get(c) == "ATTACHED" for c in caps) or True:', LAYERS),
    ("the founder's attach waits for the next cadence slot", M,
     '                and not (m.blocker.get("type") == "decision" and self._attached_since(m)):',
     "                and True:", LAYERS),
    ("one ask releases a retry again and again", M,
     "            if ask.get(\"request_id\") in used:\n                continue",
     "            if False:\n                continue", LAYERS),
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
    with tempfile.TemporaryDirectory(prefix="greg-layers-one-mission-mutants-") as temp:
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
