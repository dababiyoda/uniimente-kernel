"""One approval must end at its limits: one run, or 7 days, 20 runs or the first failed run for repeatable work.

Each mutant removes one safeguard of greg/approval_limits.py, or its hook in the mission engine, in a scratch copy of
the tree; a behavioral test must then fail. Bytecode is never written and every __pycache__ is purged before each run,
so no mutant is judged against a stale compiled module.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_approval_limits.py"
RULE, ENGINE = "greg/approval_limits.py", "greg/missions.py"
TWENTY = f"{TESTS}::test_an_approval_ends_after_its_twentieth_run"
WEEK = f"{TESTS}::test_an_approval_ends_seven_days_after_it_was_signed"
SIGNED = f"{TESTS}::test_the_seven_days_run_from_the_signature_not_from_when_the_body_read_it"
FAILED = f"{TESTS}::test_the_first_failed_run_ends_an_approval"
COUNTED = f"{TESTS}::test_a_refusal_before_anything_ran_is_not_a_failed_run"
ONCE = f"{TESTS}::test_an_excluded_kind_runs_once_per_approval"
LISTED = f"{TESTS}::test_only_reviewed_local_writes_and_free_reads_without_credentials_repeat"
UNUSED = f"{TESTS}::test_an_unused_one_run_approval_still_funds_its_run_after_a_restart"
LOOKS = f"{TESTS}::test_an_approved_observation_ends_after_twenty_looks"
SETTLED = f"{TESTS}::test_an_interrupted_run_counts_as_what_the_founder_says_it_was"
REPEAT = f"{TESTS}::test_a_reversible_local_action_repeats_without_a_new_ask"
NARROW = f"{TESTS}::test_the_withdrawal_only_narrows"
MUTANTS = [
    ("the engine never ends an approval", ENGINE,
     "        if approval_limits.end_used(self.journal, self.book, self.registry, m.mission_id, now):\n",
     "        if False:\n", ONCE),
    ("twenty-one runs", RULE, "if len(runs) >= MAX_RUNS:", "if len(runs) > MAX_RUNS:", TWENTY),
    ("nineteen runs", RULE, "if len(runs) >= MAX_RUNS:", "if len(runs) >= MAX_RUNS - 1:", TWENTY),
    ("runs of an earlier approval counted", RULE, "or pos.get(e.event_id, -1) <= after:", "or False:", TWENTY),
    ("no age limit", RULE, "if signed_at is not None and now >= signed_at + MAX_AGE:", "if False:", WEEK),
    ("the seventh day still covered", RULE, "now >= signed_at + MAX_AGE:", "now > signed_at + MAX_AGE + MAX_AGE / 9999:",
     WEEK),
    ("a longer week", RULE, "MAX_AGE = timedelta(days=7)", "MAX_AGE = timedelta(days=8)", REPEAT),
    ("the age runs from the body's reading", ENGINE,
     'return self._signed_at.get(digest), instant(cmd["envelope"]["issued_at"])',
     'return self._signed_at.get(digest), instant(cmd["envelope"]["issued_at"]) + timedelta(seconds=3000)', SIGNED),
    ("a failed run ignored", RULE, "    if failed is not None:\n", "    if False:\n", FAILED),
    ("a refusal before the Gate counted as a run", RULE,
     'elif p.get("receipt") or status in ("DONE", "UNCERTAIN"):', "else:", COUNTED),
    ("an unknown outcome not counted", RULE, 'status in ("DONE", "UNCERTAIN"):', 'status in ("DONE",):', COUNTED),
    ("one run becomes two", RULE, 'and that run happened" if runs else None', 'and that run happened" if len(runs) > 1 '
     "else None", ONCE),
    ("an unused one-run approval ends", RULE, 'and that run happened" if runs else None', 'and that run happened"',
     UNUSED),
    ("contact repeats", RULE, 'return manifest.consequence_class == "read_only" or (',
     'return manifest.consequence_class in ("read_only", "external_contact") or (', f"{ONCE}[external_contact]"),
    ("money repeats", RULE, 'return manifest.consequence_class == "read_only" or (',
     'return manifest.consequence_class in ("read_only", "financial") or (', f"{ONCE}[financial]"),
    ("the irreversible repeats", RULE, 'return manifest.consequence_class == "read_only" or (',
     'return manifest.consequence_class in ("read_only", "irreversible") or (', f"{ONCE}[irreversible]"),
    ("credentials repeat", RULE, "    if manifest.credentials:\n", "    if False:\n", f"{ONCE}[credentials]"),
    ("an interrupted run ends the approval before it is settled", RULE,
     'status == "UNCERTAIN" and not retry_safe:', "False:", f"{SETTLED}[reconcile_not_executed-1]"),
    ("a run reconciled as executed is not counted", RULE, '    if not repeatable:\n        return "it covered one run, and '
     'that run happened" if runs else None', '    if not repeatable:\n        return None', f"{SETTLED}[reconcile_executed-1]"),
    ("every capability treated as a retry-safe read", RULE, "retry_safe=bool(manifest is not None and manifest.retry_safe)",
     "retry_safe=True", f"{SETTLED}[reconcile_not_executed-1]"),
    ("a networked local write repeats", RULE, ' and manifest.network == "none"', "", f"{ONCE}[network]"),
    ("any internal write repeats", RULE, "        and manifest.capability_id in REVERSIBLE_LOCAL)", "        )", LISTED),
    ("a paid action repeats", RULE, "manifest is None or float(cost_usd or 0.0) > 0:", "manifest is None:", LISTED),
    ("reversible work gets one run", RULE, 'frozenset({"fs.write", ', "frozenset({", REPEAT),
    ("observations not counted", ENGINE,
     "            if outcome.scope_digest in m.approved_scopes:    # a run of that approval",
     "            if False:    # a run of that approval", LOOKS),
    ("the withdrawal does not void", RULE, '"voids_approval": True,', '"voids_approval": False,', NARROW),
    ("the ask does not say how long it lasts", ENGINE, '"approval_lasts": approval_limits.ONE_RUN if compensation',
     '"lasts": approval_limits.ONE_RUN if compensation', REPEAT),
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
    with tempfile.TemporaryDirectory(prefix="greg-approval-limits-mutants-") as temp:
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
            caught = (run.returncode == 1 and f"FAILED {TESTS}::" in run.stdout
                      and "ERROR collecting" not in run.stdout)
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
