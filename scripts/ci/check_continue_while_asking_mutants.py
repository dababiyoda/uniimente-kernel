"""Ask one precise question, then continue the parts that can move independently (Mind item 1, 2026-11-22).

Each mutant removes one part of the change in a scratch copy of the tree; a behavioral test must then fail. Bytecode
is never written and every __pycache__ is purged before each run, so no mutant is judged against a stale module.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_continue_while_asking.py"
REPAIRS = f"{TESTS}::test_while_the_founder_decides_an_unpulled_mission_repairs_its_other_check_in_cone"
CADENCE = f"{TESTS}::test_the_independent_work_keeps_the_missions_cadence"
ATTACH = f"{TESTS}::test_while_an_attach_is_asked_the_other_check_is_repaired_in_cone"
NO_STRATEGY = f"{TESTS}::test_while_no_strategy_is_asked_a_check_that_breaks_later_is_repaired_in_cone"
SENSING = f"{TESTS}::test_while_a_sensor_failure_is_asked_a_measured_check_that_breaks_is_repaired"
HUMAN = f"{TESTS}::test_while_a_person_is_asked_to_do_a_step_a_check_that_breaks_is_repaired_in_cone"
FIRST = f"{TESTS}::test_the_first_pass_waits_one_cadence_after_the_ask_not_the_next_tick"
APPROVE = f"{TESTS}::test_the_approve_still_runs_the_awaited_move_and_a_reject_never_does"
LATER = f"{TESTS}::test_passes_stay_one_per_cadence_long_after_the_first"
COGNITION = f"{TESTS}::test_while_a_cognition_deficit_is_asked_a_check_that_breaks_is_repaired_in_cone"
SENSOR_DEFICIT = f"{TESTS}::test_while_a_sensors_capability_is_asked_for_the_other_check_is_repaired_in_cone"
# the paid-move approval found this regression in development: a pushed slot left the approved move waiting a day
PAID_APPROVE = ("tests/unit/test_greg_goal_gravity.py::"
                "test_approving_a_goals_ask_for_a_paid_move_is_the_approval_the_mission_runs")
GATE = "                if self._awaiting_held(m) and (m.pull is not None or self._observation_due(m, now)):\n"
MUTANTS = [
    ("only a goal's pull prepares (the line before this change)", "greg/missions.py",
     GATE, "                if m.pull is not None and self._awaiting_approval(m):\n", REPAIRS),
    ("an open attach ask idles the mission again (only an APPROVAL lets independent work move)", "greg/missions.py",
     GATE, "                if self._awaiting_approval(m) and (m.pull is not None or self._observation_due(m, now)):\n",
     ATTACH),
    ("a capability blocker no longer names the strategy it holds", "greg/missions.py",
     'action_id=spec.get("action_id"), holds_checks=holds_checks)', 'holds_checks=holds_checks)', ATTACH),
    ("an open NO_STRATEGY ask idles a check that broke after it (watch only waits or withdraws)", "greg/missions.py",
     '        newly = failing - set(m.blocker["failing_checks"]) - set(self.sensor_errors)\n',
     '        newly = set()\n', NO_STRATEGY),
    ("an open SENSOR_FAILURE ask idles a measured check that broke after it", "greg/missions.py",
     '            if unread:\n                repaired = self._repair_independent(m, now, failing, evidence)\n',
     '            if unread:\n                repaired = None\n', SENSING),
    ("an open HUMAN_WORK ask idles a check that broke after it", "greg/missions.py",
     '        if waiting_on:\n            repaired = self._repair_independent(m, now, failing, evidence)\n',
     '        if waiting_on:\n            repaired = None if human else self._repair_independent(m, now, failing, evidence)\n',
     HUMAN),
    ("the first unpulled pass is due on the next tick after the ask (re-reads what the ask just read)",
     "greg/missions.py",
     '        since = last[-1] if last else (self.book.requests.get(rid) or {}).get("created_at")\n',
     '        since = last[-1] if last else None\n', FIRST),
    ("a cognition deficit's blocker no longer names the strategy that reported it", "greg/missions.py",
     '{"function": deficit["function"], "action_id": aid}', '{"function": deficit["function"]}', COGNITION),
    ("an attach ask that holds checks (not a strategy) idles the mission again", "greg/missions.py",
     'bool(b.get("action_id") or b.get("holds_checks"))', 'bool(b.get("action_id"))', SENSOR_DEFICIT),
    ("the capability blocker no longer records the checks it holds", "greg/missions.py",
     '**({"holds_checks": sorted(set(holds_checks))} if holds_checks else {})', '**{}', SENSOR_DEFICIT),
    ("preparation reads the held checks' sensor again (and stops at its missing capability)", "greg/missions.py",
     '            if check["check_id"] in skip:\n', '            if False:\n', SENSOR_DEFICIT),
    ("an unpulled pass is due on every tick", "greg/missions.py",
     '        since = last[-1] if last else (self.book.requests.get(rid) or {}).get("created_at")\n',
     '        since = None\n', CADENCE),
    ("unpulled passes share one record key, so only the first is ever timed", "greg/missions.py",
     'm.pull if m.pull is not None else ["cadence", iso(now)]', "m.pull", LATER),
    ("an unpulled pass pushes the mission's observation slot (an approve then waits a cadence)", "greg/missions.py",
     '        return {"state": "WAITING", "blocker": m.blocker, "prepared": True, "still_failing": sorted(failing)}\n',
     '        if m.pull is None:\n'
     '            self._schedule(m, now, m.spec["closure"].get("cadence_seconds", 3600))\n'
     '        return {"state": "WAITING", "blocker": m.blocker, "prepared": True, "still_failing": sorted(failing)}\n',
     APPROVE),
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
    with tempfile.TemporaryDirectory(prefix="greg-continue-while-asking-mutants-") as temp:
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
