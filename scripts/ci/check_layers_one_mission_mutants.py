"""Mind item 3, "Make those layers useful on the same mission" (2026-11-22).

Once the founder has attached everything an ask named, the step that lacked it runs again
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
STEP = "tests/integration/test_greg_released_step_only.py"
LAYERS = f"{TESTS}::test_the_layers_answer_one_mission_once_the_founder_attaches_what_it_asked_for"
ONCE = f"{TESTS}::test_a_step_that_still_falls_short_with_its_method_runs_again_once_not_for_ever"
M = "greg/missions.py"
MUTANTS = [
    ("a chain that waited for its methods is blamed once they arrive", M,
     '                m.pending_effect.pop(m.blocker.get("action_id"), None)    # runs again now that every one can run\n',
     "                pass\n", LAYERS),
    ("an attach releases no retry while the mission is active", M,
     "        if self._release_attached(m, now):\n", "        if False:\n", LAYERS),
    ("an attach releases no retry from a sensor question", M,
     "            attached = self._release_attached(m, now)    # what they read may be a step that waited for its method\n",
     "            attached = []\n", LAYERS),
    ("a released step's old empty answer is taken for a broken sensor", M,
     '                    if s["action_id"] in m.rerun and set(s["advances"]) & errors}\n',
     "                    if False}\n", LAYERS),
    ("a release lets another route take the turn", M,
     '            if only is not None and s["action_id"] not in only:\n                continue\n', "",
     f"{STEP}::test_the_released_step_runs_before_any_other_route_to_the_same_check"),
    ("a release opens every unread check", M,
     "            step = self._pursue(m, now, errors & advanced, evidence, only=released)",
     "            step = self._pursue(m, now, errors, evidence)",
     f"{STEP}::test_attaching_a_method_never_repeats_an_outside_act_that_already_ran"),
    ("a chain that is the only work never resumes", M,
     '                    m.rerun.add(m.blocker.get("action_id"))\n', "                    pass\n",
     f"{STEP}::test_a_chain_that_is_the_only_work_resumes_once_its_methods_are_attached"),
    ("a chain gets a second retry", M,
     '        used |= {e.payload["blocker"].get("request_id") for e', '        _ = {e.payload["blocker"].get("request_id") for e',
     f"{STEP}::test_a_chain_that_still_falls_short_ran_once_without_its_methods_and_once_with_them"),
    ("a release cut short by a crash is lost", M,
     "        if unfinished:\n            return unfinished\n", "",
     f"{STEP}::test_a_body_stopped_between_the_release_and_the_unblock_finishes_the_release"),
    ("a declined chain waits for good", M,
     '            if (self.book.answers.get(b.get("request_id")) or {}).get("answer") == "reject":\n', "            if False:\n",
     f"{STEP}::test_declining_a_chains_methods_lets_the_mission_try_its_other_strategies"),
    ("a released step that cannot run asks for strategies", M,
     '        if not candidates and only is not None:\n', "        if False:\n",
     f"{STEP}::test_a_released_step_that_cannot_run_yet_leaves_a_broken_sensor_reported_as_one"),
    ("a step released early waits out the old slot", M,
     "            if attached:                             # released early: the step must not wait out the old slot\n",
     "            if False:\n", LAYERS),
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
     '                         and (self._unfinished_release(m) or self._attached_since(m))):',
     "                         and False):", LAYERS),
    ("one ask releases a retry again and again", M,
     "            if ask.get(\"request_id\") in used:\n                continue",
     "            if False:\n                continue", ONCE),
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
