"""Canonical worker acceptance must survive hostile, self-consistent local edits."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TIER = "tests/unit/test_greg_confinement_tier.py::"
OVERCLAIM = TIER + "test_the_appraiser_refuses_a_receipt_that_claims_more_than_its_evidence"
# A copy is reused, and Python trusts cached bytecode whose source has the same size and whole-second mtime: without
# this a mutant can be judged on the mutant before it (seen in CI: "a look-alike exception counted", -33 bytes twice).
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
APPRAISAL = "tests/unit/test_greg_workers.py::test_appraisal_binds_acceptance_to_the_original_commission"
FREEZE = "tests/unit/test_greg_worker_containment.py::"
FROZEN = FREEZE + "test_helpers_the_runner_and_shadowing_modules_are_part_of_the_frozen_evaluator"
NAMED = FREEZE + "test_scripts_and_configuration_are_frozen_but_named_code_is_not"
MUTANTS = [
    ("canonical commission binding", "greg/workers.py", "if ctx.journal is not None:", "if False:", APPRAISAL),
    ("worker world reobservation", "greg/appraisal.py", '"worker.appraise", "browser.trace"', '"browser.trace"',
     APPRAISAL),
    ("read-only journal propagation", "greg/appraisal.py", '"artifact.inspect", "worker.appraise", "daleobanks.outcome")',
     '"artifact.inspect", "daleobanks.outcome")'),
    ("a moved import root hides a frozen helper", "greg/workers.py", "or status == \"A\" and path in moving\n", "\n",
     FROZEN),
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
    # Frozen pytest commands held: positive per-item evidence from a parent that never runs the worker (I.G7).
    ("held frozen-test rejection ignored", "greg/workers.py",
     'if any(r["outcome"] in ("FAILED", "INCOMPLETE") for r in held_tests):', "if False:",
     "tests/unit/test_greg_held_out_acceptance.py::test_ablation_without_held_out_cases_the_same_subversion_is_now_rejected"),
    ("held frozen tests never run", "greg/workers.py",
     'for n, argv in enumerate(order["acceptance"].get("tests", [])):', "for n, argv in enumerate([]):",
     "tests/unit/test_greg_held_out_acceptance.py::test_ablation_without_held_out_cases_the_same_subversion_is_now_rejected"),
    ("uncovered frozen tests accepted", "greg/workers.py",
     'if unproven and verdict == "ACCEPTED":', "if False:",
     "tests/unit/test_greg_held_out_acceptance.py::test_an_object_that_decides_its_own_comparison_needs_the_founder"),
    ("held-test canaries not required", "greg/acceptance_oracle.py",
     'if seen != {"must_pass": "VERIFIED", "must_fail": "FAILED"}:', "if False:",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_the_verdict_comes_only_from_a_complete_report_of_this_run"),
    ("held-test report of another run", "greg/acceptance_oracle.py",
     'results.get("nonce") != nonce or ', "",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_the_verdict_comes_only_from_a_complete_report_of_this_run"),
    ("uncovered item counted as its phases", "greg/acceptance_oracle.py",
     '    if rec.get("uncovered"):\n        return "UNCOVERED"', '    if False:\n        return "UNCOVERED"',
     "tests/unit/test_greg_evaluator_sovereignty.py::test_a_frozen_test_that_swallows_the_refusal_is_still_uncovered"),
    ("named target not required", "greg/acceptance_oracle.py",
     "missing = [t for t in targets if not _target_collected(t, frozen)]", "missing = []",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_a_named_or_signed_expected_test_that_was_not_collected_is_incomplete"),
    ("skipped item verified", "greg/acceptance_oracle.py",
     'if rec.get("xfail") or "skipped" in phases.values():', "if False:",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_the_verdict_comes_only_from_a_complete_report_of_this_run"),
    ("unholdable command held", "greg/acceptance_oracle.py",
     "    if shape is None:\n", "    if False:\n",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_a_command_the_evaluator_cannot_hold_is_uncovered_never_accepted"),
    ("held objects decide comparisons", "greg/acceptance_held.py",
     "for _op in _DECIDING:", "for _op in ():",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_an_object_that_answers_its_own_comparison_is_uncovered_never_verified"),
    ("child left unconfined", "greg/acceptance_held.py",
     'iso.restrict(grants, scope=3 if int(status.get("abi") or 0) >= 6 else 0)', "pass",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_the_child_can_neither_forge_the_results_nor_kill_the_parent"),
    ("a held container's copy taken as the child's", "greg/acceptance_held.py",
     "        for _generation, value, wire in self.watched:", "        for _generation, value, wire in ():",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_a_change_to_a_table_read_from_the_code_under_test_never_passes_as_proof"),
    ("isinstance answered by the proxy", "greg/acceptance_held.py",
     "    @property\n    def __class__(self):", "    def _class(self):",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_isinstance_of_a_held_object_never_passes_as_proof"),
    ("a new proxy per answer", "greg/acceptance_held.py",
     "        if key not in self.proxies:\n            self.proxies[key] = Held(self, where)\n",
     "        self.proxies[key] = Held(self, where)\n",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_identity_is_decided_by_the_object_in_the_code_under_test"),
    ("a failure that inspected held objects excused", "greg/acceptance_held.py",
     '            if "failed" not in rec["phases"].values():', "            if True:",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_a_wrong_answer_still_fails_when_its_explanation_inspects_held_objects"),
    ("candidate code in the parent snapshot", "greg/acceptance_oracle.py",
     "            (snapshot / path).unlink(missing_ok=True)\n            mod = _module_of(path)\n",
     "            mod = None\n",
     "tests/unit/test_greg_evaluator_sovereignty.py::"
     "test_an_object_that_answers_its_own_comparison_is_uncovered_never_verified"),
    # The frozen evaluator (#173 I.G6 and the PR #184 port's review 0afd309): each guard of evaluator_findings/appraise.
    ("evaluator: helper directory of a named test", "greg/workers.py",
     'or any(path.startswith(d + "/") for d in helper_dirs)', "", FROZEN),
    ("evaluator: package test's nearest test directory", "greg/workers.py", 'part in TEST_DIRS), "")',
     'part in ()), "")', FREEZE + "test_a_test_inside_packages_freezes_its_test_directory_not_the_code"),
    ("evaluator: named test directory frozen whole", "greg/workers.py", "                helper_dirs.add(path)",
     "                pass", FREEZE + "test_a_named_test_directory_freezes_every_existing_file_in_it"),
    ("evaluator: interpreter hooks and plugin metadata", "greg/workers.py", "allowed(path, EVALUATOR_RUNTIME) or ", "",
     FROZEN),
    ("evaluator: -m and -p modules", "greg/workers.py", "or module(path) or shadows(path)", "or shadows(path)", NAMED),
    ("evaluator: shadowing modules", "greg/workers.py", "or module(path) or shadows(path)", "or module(path)", FROZEN),
    ("evaluator: shadowing packages", "greg/workers.py", 'elif entry + "/__init__.py" in after', "elif False", FROZEN),
    ("evaluator: standard-library shadows", "greg/workers.py", "SHADOWED_MODULES | {m.split",
     "RUNNER_MODULES | {m.split", FROZEN),
    ("evaluator: executed scripts and named configuration", "greg/workers.py",
     'frozen = {p for p in map(norm, targets["scripts"] | targets["config"]) if p}', "frozen = set()", NAMED),
    ("evaluator: shell -c commands", "greg/workers.py", "                            _acceptance_targets(command, out)",
     "                            pass", NAMED),
    ("evaluator: named code stays writable", "greg/workers.py", 'elif not path.endswith(".py"):', "else:", NAMED),
    ("evaluator: named non-Python files frozen", "greg/workers.py", 'elif not path.endswith(".py"):', "elif False:",
     NAMED),
    ("evaluator: shared files never override a rejection", "greg/workers.py",
     'if evaluator["shared"] and verdict == "ACCEPTED":', 'if evaluator["shared"]:',
     FREEZE + "test_a_project_file_change_never_turns_a_rejection_into_a_founder_decision"),
    # Acceptance D.G7: a worker's lease ends with its grant; a result after the expiry is never accepted.
    ("lease expiry re-derived from the ledger", "greg/workers.py",
     "if expiry is not None and stamped is not None and stamped >= expiry:", "if False:",
     "tests/integration/test_greg_mission_d_leases.py::"
     "test_the_appraisal_reads_the_lease_from_the_ledger_not_from_the_collector"),
    ("collector's lease reading ignored", "greg/workers.py",
     '"within_lease": expiry is None or (finished_at < expiry and not clock.expired()),',
     '"within_lease": True,',
     "tests/integration/test_greg_lease_governs_worker.py::"
     "test_a_worker_that_fails_after_its_lease_is_read_as_a_lease_expiry"),
    ("lease carries no grant expiry", "greg/workers.py",
     "expires_at = ctx.grant_expires_at or None", "expires_at = None",
     "tests/integration/test_greg_mission_d_leases.py::"
     "test_each_worker_lease_names_its_own_grant_and_carries_that_grants_expiry"),
    ("lease record not bound to the receipt", "greg/workers.py",
     '"base_commit", "commit", "spend", "lease"):', '"base_commit", "commit", "spend"):',
     "tests/integration/test_greg_mission_d_leases.py::"
     "test_an_edited_lease_record_is_refused_against_the_canonical_receipt"),
    ("grant expiry not passed to the capability", "greg/authority.py",
     "grant_id=grant['grant_id'],\n                                                grant_expires_at=grant[\"expires_at\"],",
     "grant_id=grant['grant_id'],",
     "tests/integration/test_greg_mission_d_leases.py::"
     "test_each_worker_lease_names_its_own_grant_and_carries_that_grants_expiry"),
    ("grant expiry not on the ledger", "greg/authority.py",
     '"authority_ref": command_digest, "expires_at": grant["expires_at"],', '"authority_ref": command_digest,',
     "tests/integration/test_greg_mission_d_leases.py::"
     "test_the_appraisal_reads_the_lease_from_the_ledger_not_from_the_collector"),
    # Decision 1 of 2026-12-15: a founder-signed bounded retry runs only when GREG's own evidence shows no result.
    ("retry proof ignores a collected result", "greg/retry.py",
     '"no_collected_result": root is not None and status in _RERUNNABLE_STATUS and commit is None,',
     '"no_collected_result": root is not None,',
     "tests/unit/test_greg_bounded_retry.py::test_an_interruption_that_may_have_left_its_result_is_never_retried_without_the_founder"),
    ("retry proof ignores a review branch", "greg/retry.py",
     '"no_review_branch": clone is not None and not _branch_exists(clone, order),', '"no_review_branch": True,',
     "tests/unit/test_greg_bounded_retry.py::test_an_interruption_that_may_have_left_its_result_is_never_retried_without_the_founder"),
    ("retry proof ignores the attempt count", "greg/retry.py",
     '"attempt_remaining": isinstance(attempt, int) and attempt + 1 < max_attempts,', '"attempt_remaining": True,',
     "tests/unit/test_greg_bounded_retry.py::test_the_proof_is_a_pure_function_of_retained_facts"),
    ("retry proof ignores the deadline", "greg/retry.py",
     '"before_deadline": deadline is not None and now < deadline,', '"before_deadline": True,',
     "tests/unit/test_greg_bounded_retry.py::test_after_the_deadline_the_founder_reconciles_and_no_retry_runs"),
    ("retry dispatch ignores the deadline", "greg/retry.py",
     "if next_attempt > 0 and (deadline is None or now >= deadline):", "if False:",
     "tests/unit/test_greg_bounded_retry.py::test_a_deadline_that_passes_after_the_reconciliation_stops_the_retry"),
    ("retry reconciliation books nothing", "greg/missions.py",
     'booked = reconciled_booking(manifest.capability_id, "reconcile_not_executed", reserved,\n                                    self._interrupted_output(record))["cost_usd"]', 'booked = 0.0',
     "tests/unit/test_greg_bounded_retry.py::test_with_the_retry_an_interruption_with_no_result_is_reconciled_by_evidence_and_retried_under_a_new_grant"),
    ("a reported overspend is hidden from the retry's signed ceiling", "greg/missions.py",
     "spent_on_strategy_usd=spent + max(booked, reserved), now=now)", "spent_on_strategy_usd=spent + reserved, now=now)",
     "tests/unit/test_greg_bounded_retry.py::"
     "test_a_run_that_reported_more_than_its_cap_leaves_no_room_for_the_retry_and_the_founder_is_told"),
    ("the appraiser takes a retry's booking at the cap whatever the run reported", "greg/appraisal.py",
     'if (by_founder or action.get("route") == "retry_reconciliation") and manifest is not None:',
     "if by_founder and manifest is not None:",
     "tests/unit/test_greg_bounded_retry.py::"
     "test_the_appraiser_refutes_a_retry_that_booked_the_cap_for_a_run_that_reported_more"),
    ("retry allowance ignored at signing", "greg/missions.py",
     "problems = retry.validate(strategy, cone.budget_usd, cone.horizon)", "problems = []",
     "tests/unit/test_greg_bounded_retry.py::test_an_inconsistent_retry_block_is_refused_at_signing"),
    # Decision 2 of 2026-12-15: the lease governs the worker.
    ('worker tree not swept', 'greg/workers.py',
     '    for _ in range(rounds):\n', '    for _ in range(0):\n',
     'tests/integration/test_greg_lease_governs_worker.py::test_supervised_runs_mark_their_children_and_kill_the_tree'),
    ('a detached child leaves the worker tree', 'greg/workers.py',
     '        libc.prctl(36, 1, 0, 0, 0) ', '        pass ',
     'tests/integration/test_greg_lease_governs_worker.py::test_a_detached_child_that_wiped_its_environment_dies_with_the_run'),
    ('the tree is killed before it is all frozen', 'greg/workers.py',
     '        for _scan in range(rounds):\n', '        for _scan in range(1):\n',
     'tests/integration/test_greg_lease_governs_worker.py::test_the_whole_tree_is_frozen_before_any_of_it_is_killed'),
    ('children carry no lease token', 'greg/workers.py',
     'env = {**(os.environ if env is None else env), LEASE_MARKER: token}', 'env = env',
     'tests/integration/test_greg_lease_governs_worker.py::test_supervised_runs_mark_their_children_and_kill_the_tree'),
    ('worker deadline not clamped to the lease', 'greg/workers.py',
     'run_order = replace(order, timeout_seconds=plan["worker_seconds"]) if plan["decision"] == "clamped" else order', 'run_order = order',
     'tests/integration/test_greg_lease_governs_worker.py::test_at_the_lease_deadline_the_whole_tree_dies_and_nothing_is_committed'),
    ('no abstention on a lease too short', 'greg/workers.py',
     '    if plan["decision"] == "abstained":\n        raise WorkerError(plan["why"])', '    if False:\n        raise WorkerError(plan["why"])',
     'tests/integration/test_greg_lease_governs_worker.py::test_a_lease_too_short_for_any_work_abstains_before_cloning_or_spending'),
    ('no lease check before the commit', 'greg/workers.py',
     'if not stopped and clock.expired():', 'if False:',
     'tests/integration/test_greg_lease_governs_worker.py::test_a_lease_that_ends_during_acceptance_leaves_nothing_committed'),
    ('lease read by the wall clock alone', 'greg/workers.py',
     '        return min(wall, mono)\n', '        return wall\n',
     'tests/integration/test_greg_lease_governs_worker.py::test_a_wall_clock_that_jumps_either_way_cannot_extend_the_lease'),
    ('a lease stop treated as an ordinary failure', 'greg/workers.py',
     'lease_stopped = (plan["decision"] == "clamped" and report.error is not None', 'lease_stopped = (False and report.error is not None',
     'tests/integration/test_greg_lease_governs_worker.py::test_at_the_lease_deadline_the_whole_tree_dies_and_nothing_is_committed'),
    ('template timeout not fitted to the lease', 'greg/templates.py',
     '    if timeout_seconds > fits:\n', '    if False:\n',
     'tests/integration/test_greg_lease_governs_worker.py::test_the_code_change_template_fits_its_worker_inside_the_grant'),
    # The frozen evaluator (#173 I.G6 and the PR #184 port's review 0afd309): each guard of evaluator_findings/appraise.
]
DEFAULT_TEST = "tests/unit/test_greg_workers.py::test_appraisal_binds_acceptance_to_the_original_commission"

def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-worker-appraisal-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        for name, relative, old, new, *test in MUTANTS:
            if len(test) > 1 or not all(t.startswith("tests/") for t in test):   # two merged entries, say
                print("MALFORMED", name); invalid += 1; continue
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
