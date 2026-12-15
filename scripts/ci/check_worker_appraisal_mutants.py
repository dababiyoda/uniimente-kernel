"""Canonical worker acceptance must survive hostile, self-consistent local edits."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TIER = "tests/unit/test_greg_confinement_tier.py::"
OVERCLAIM = TIER + "test_the_appraiser_refuses_a_receipt_that_claims_more_than_its_evidence"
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
    # Graduated confinement (R2-A, port of #204): each claim check of worker.appraise and the one tier derivation.
    ("tier: a stronger claimed tier", "greg/workers.py", 'TIER_RANK[tier] > TIER_RANK[derived["tier"]]', "False",
     OVERCLAIM),
    ("tier: a different Landlock ABI", "greg/workers.py",
     'claim["landlock_abi"] != derived["landlock_abi"]', "False", OVERCLAIM),
    ("tier: claimed signal scoping", "greg/workers.py",
     'if claim.get("signals_scoped") is True and not derived["signals_scoped"]:', "if False:", OVERCLAIM),
    ("tier: evidence scoping beyond its ABI", "greg/workers.py",
     'isolation.signals_record(isolation.SCOPE_SIGNAL) and not derived["signals_scoped"]:', "False:", OVERCLAIM),
    ("tier: an unknown tier", "greg/workers.py", "tier not in CONFINEMENT_TIERS", "False", OVERCLAIM),
    ("tier: implied by the confinement record", "greg/workers.py",
     '{"tier": implied, **record}', "record", OVERCLAIM),
    ("tier: acceptance records checked", "greg/workers.py",
     'findings += _claim_findings(f"acceptance record {index}", test, test_evidence)', "pass", OVERCLAIM),
    ("tier: overclaims reject", "greg/workers.py", "    if overclaims:\n        findings += overclaims\n"
     "        verdict = \"REJECTED\"", "    if overclaims:\n        findings += overclaims", OVERCLAIM),
    ("tier: required body, worker", "greg/workers.py",
     'if required and from_evidence["tier"] in ("landlock", "supervised_unconfined"):', "if False:",
     TIER + "test_a_required_body_refuses_a_receipt_below_the_envelope"),
    ("tier: required body, acceptance", "greg/workers.py",
     'if required and any(t["tier"] in ("landlock", "supervised_unconfined") for t in tiers):', "if False:",
     TIER + "test_a_required_body_refuses_a_receipt_below_the_envelope"),
    ("tier: an old receipt is not refused for absence", "greg/workers.py",
     "if tier is not None and tier not in CONFINEMENT_TIERS", "if tier not in CONFINEMENT_TIERS",
     TIER + "test_an_old_receipt_without_tiers_still_appraises_from_its_evidence"),
    ("tier: scoping needs ABI >= 6", "greg/workers.py", "and bool(isolation.signal_scope(abi)))", ")",
     TIER + "test_the_tier_is_derived_from_the_evidence_alone"),
    ("tier: never a provider's claim", "greg/workers.py", "    tier = confinement_tier(report.isolation if isinstance(",
     "    tier = confinement_tier(report.isolation if True or isinstance(",
     TIER + "test_a_provider_greg_did_not_launch_never_records_the_tier_it_claims"),
    # Review of ee6b496: acceptance records are checked against the mode GREG wrote beside them, an in-process
    # provider's own isolation is never re-derived, malformed records reject, and both canonical bindings hold.
    ("tier: acceptance isolation against its written mode", "greg/workers.py",
     'if paths[0] != paths[1] and paths != ("envelope", None) or (', "if False and (",
     TIER + "test_an_acceptance_record_whose_isolation_contradicts_its_written_mode_is_refused"),
    ("tier: required body, acceptance written mode", "greg/workers.py",
     'any(t["tier"] in ("landlock", "supervised_unconfined") for t in tiers)',
     'tiers[0]["tier"] in ("landlock", "supervised_unconfined")',
     TIER + "test_a_required_body_refuses_a_supervised_acceptance_mode_with_empty_isolation"),
    ("tier: an in-process provider's isolation is not re-derived", "greg/workers.py",
     'if worker.get("tier") == "not_reported" else from_evidence', "if False else from_evidence",
     TIER + "test_a_provider_greg_did_not_launch_never_records_the_tier_it_claims"),
    ("tier: required body judges the evidence, not a claimed downgrade", "greg/workers.py",
     'if required and from_evidence["tier"] in', 'if required and derived["tier"] in',
     TIER + "test_a_claimed_downgrade_to_not_reported_does_not_hide_a_supervised_worker"),
    ("tier: malformed acceptance records reject", "greg/workers.py",
     "if not isinstance(records, list) or not all(isinstance(t, dict) for t in records):", "if False:",
     TIER + "test_malformed_acceptance_records_reject_and_never_crash"),
    ("tier: canonical worker tier binding", "greg/workers.py",
     'for field in ("isolation", "tier", "landlock_abi", "signals_scoped"):', "for field in ():",
     TIER + "test_a_consistent_rewrite_is_refused_against_the_canonical_receipt"),
    ("tier: canonical acceptance records binding", "greg/workers.py",
     'if canonical.get("greg_tests") != summary.get("greg_tests"):', "if False:",
     TIER + "test_a_consistent_rewrite_is_refused_against_the_canonical_receipt"),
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
