"""Canonical worker acceptance must survive hostile, self-consistent local edits."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
MUTANTS = [
    ("canonical commission binding", "greg/workers.py", "if ctx.journal is not None:", "if False:"),
    ("worker world reobservation", "greg/appraisal.py", '"worker.appraise", "browser.trace"', '"browser.trace"'),
    ("read-only journal propagation", "greg/appraisal.py", '"artifact.inspect", "worker.appraise", "daleobanks.outcome")',
     '"artifact.inspect", "daleobanks.outcome")'),
    # A worker's own tests cannot certify its own change (greg/evidence_strength.py).
    ("discrimination on the base", "greg/evidence_strength.py",
     'discriminates = on_base["returncode"] in (1, 2, -1)', "discriminates = True",
     "tests/unit/test_greg_worker_evidence_strength.py::test_a_vacuous_test_no_longer_certifies_a_corrupted_change"),
    ("mutation adversary threshold", "greg/evidence_strength.py",
     "else (killed >= MIN_KILLED and ratio >= MIN_KILL_RATIO)", "else True",
     "tests/unit/test_greg_worker_evidence_strength.py::"
     "test_a_test_that_cannot_tell_add_from_sub_is_refused_by_the_mutation_adversary"),
    ("sealed acceptance oracle", "greg/workers.py",
     'tampered = sorted(n for n in names if n in evidence_strength.sealed_paths(order["acceptance"], base_files))',
     "tampered = []",
     "tests/unit/test_greg_worker_evidence_strength.py::"
     "test_a_worker_that_rewrites_its_sealed_oracle_is_judged_by_the_founders_version"),
    ("strength step skipped", "greg/workers.py",
     'if verdict == "ACCEPTED" and order["acceptance"].get("run_changed_tests") and authored:', "if False:",
     "tests/unit/test_greg_worker_evidence_strength.py::test_a_vacuous_test_no_longer_certifies_a_corrupted_change"),
    ("compiled modules stand in for source", "greg/workers.py",
     "compiled = evidence_strength.compiled_modules(names)", "compiled = []",
     "tests/unit/test_greg_worker_evidence_strength.py::"
     "test_a_planted_bytecode_file_cannot_stand_in_for_the_source_under_review"),
    ("fallback mutation tier skipped", "greg/evidence_strength.py",
     'for tier in ("primary", "fallback"):', 'for tier in ("primary",):',
     "tests/unit/test_greg_worker_evidence_strength.py::"
     "test_an_alias_certified_only_by_importing_it_is_refused_by_the_fallback_tier"),
    ("nothing to corrupt counted as adequate", "greg/evidence_strength.py",
     "adequate = (oracle or not applicable) if not measured else", "adequate = True if not measured else",
     "tests/unit/test_greg_worker_evidence_strength.py::"
     "test_a_change_with_nothing_to_corrupt_needs_the_founders_acceptance_test"),
    ("data deliverable held to the Python rule", "greg/evidence_strength.py",
     "applicable = bool(sources)", "applicable = True",
     "tests/unit/test_greg_worker_evidence_strength.py::"
     "test_a_data_deliverable_is_outside_the_adversary_and_keeps_its_earlier_acceptance"),
    ("a one-mutant budget divides by zero", "greg/evidence_strength.py",
     "    elif limit == 1:", "    elif False:",
     "tests/unit/test_greg_worker_evidence_strength.py::"
     "test_a_sample_budget_of_one_or_none_never_crashes_the_appraisal"),
    # Held-out cases judged by a parent that never runs the worker's code (acceptance I.G7, I.G8).
    ("held-out failure ignored", "greg/workers.py",
     'if held["outcome"] in ("failed", "incomplete"):', "if False:",
     "tests/unit/test_greg_held_out_acceptance.py::test_the_appraisal_verdict_follows_the_oracle_outcome_on_any_host[failed-REJECTED]"),
    ("unconfined held-out run accepted", "greg/workers.py",
     'elif held["outcome"] == "unconfined" and verdict == "ACCEPTED":', "elif False:",
     "tests/unit/test_greg_held_out_acceptance.py::test_the_appraisal_verdict_follows_the_oracle_outcome_on_any_host[unconfined-NEEDS_FOUNDER_DECISION]"),
    ("held-out comparison skipped", "greg/acceptance_oracle.py",
     'passed = same(record["value"], case["expect"])', "passed = True",
     "tests/unit/test_greg_held_out_acceptance.py::test_a_misreported_canary_makes_the_oracle_incomplete"),
    ("canaries not required", "greg/acceptance_oracle.py",
     'if out["canaries"] != {"must_pass": True, "must_fail": False}:', "if False:",
     "tests/unit/test_greg_held_out_acceptance.py::test_a_misreported_canary_makes_the_oracle_incomplete"),
    ("an unconfined child counted", "greg/acceptance_oracle.py", "    if unconfined:", "    if False:",
     "tests/unit/test_greg_held_out_acceptance.py::test_a_child_the_operating_system_did_not_confine_cannot_accept"),
    ("record nonce not checked", "greg/acceptance_oracle.py",
     'if isinstance(record, dict) and record.get("nonce") == nonce:', "if isinstance(record, dict):",
     "tests/unit/test_greg_held_out_acceptance.py::test_a_record_without_this_runs_nonce_or_of_another_type_decides_nothing"),
    ("a look-alike exception counted", "greg/acceptance_oracle.py",
     'and record.get("builtin") is True)', ")",
     "tests/unit/test_greg_held_out_acceptance.py::test_an_exception_counts_only_when_it_is_the_builtin_one"),
    ("held-out file inside the repository", "greg/acceptance_oracle.py",
     "if repo is not None and _inside(path, [repo]):", "if False:",
     "tests/unit/test_greg_held_out_acceptance.py::test_an_unusable_held_out_spec_is_refused_before_any_worker_runs[in_repo]"),
]
DEFAULT_TEST = "tests/unit/test_greg_workers.py::test_appraisal_binds_acceptance_to_the_original_commission"

def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-worker-appraisal-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        for name, relative, old, new, *test in MUTANTS:
            path = repo / relative
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name); invalid += 1; continue
            path.write_text(original.replace(old, new))
            node = test[0] if test else DEFAULT_TEST
            run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", node],
                                 cwd=repo, env={**os.environ, "PYTHONPATH": str(repo)},
                                 capture_output=True, text=True, timeout=120)
            caught = (run.returncode == 1 and f"FAILED {node.split('::')[0]}::" in run.stdout
                      and "ERROR collecting" not in run.stdout)
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
            path.write_text(original)
    return int(bool(invalid))

if __name__ == "__main__":
    raise SystemExit(main())
