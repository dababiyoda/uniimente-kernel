"""Canonical worker acceptance must survive hostile, self-consistent local edits."""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

# Python reuses bytecode when a source has the same size and whole-second time: one mutant could run as the last one.
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"

ROOT = Path(__file__).resolve().parents[2]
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
     "        if key not in self.proxies:\n            self.proxies[key] = Held(self, key)\n",
     "        self.proxies[key] = Held(self, key)\n",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_identity_is_decided_by_the_object_in_the_code_under_test"),
    ("a failure that inspected held objects excused", "greg/acceptance_held.py",
     '            if "failed" not in rec["phases"].values():', "            if True:",
     "tests/unit/test_greg_evaluator_sovereignty.py::test_a_wrong_answer_still_fails_when_its_explanation_inspects_held_objects"),
    # A list or dict the test passes is one object on both sides (I.G12).
    *((name, "greg/acceptance_held.py", old, new, "tests/unit/test_greg_evaluator_sovereignty.py::" + test)
      for test, group in {
          "test_a_change_that_alters_its_arguments_is_seen_by_the_frozen_test": (
              ("what the code did to an argument not reported", 'send({**reply, "changed": changed()})', "send(reply)"),
              ("a change made by a call that raised is lost", 'send({**reply, "changed": changed()})',
               'send({**reply, "changed": [] if "raised" in reply else changed()})'),
              ("what the test did to an argument not sent", "if agreed is None or self._content(box) != agreed:",
               "if agreed is None:"),
              ("one list passed twice crosses as two", "        if id(box) not in self.numbers:", "        if True:")),
          "test_a_correct_change_that_works_in_place_is_verified": (
              ("an argument handed back as a copy", "        if t in (list, dict) and id(v) in numbers:",
               "        if False:"),),
          "test_an_argument_changed_to_what_cannot_cross_is_uncovered": (
              ("an argument that cannot cross back is ignored", '                _flag("uncovered", "the code under test put '
               'something in an argument that cannot cross to the test")\n', ""),),
      }.items() for name, old, new in group),
    # Questions Python never puts to the proxy (I.G11).
    *((name, "greg/acceptance_held.py", old, new, "tests/unit/test_greg_evaluator_sovereignty.py::" + test)
      for test, group in {
          "test_no_question_the_proxy_would_answer_by_itself_passes_as_proof": (
              ("type() answered by the proxy", "if len(args) == 1 and type(args[0]) is Held:", "if False:"),
              ("aliases of type() not followed", "return _SWAP.get(id(function), function)",
               "return function"),
              ("type handed to a builtin", "_SWAP.update({id(f): _handing(f) for f in", "dict({id(f): 0 for f in"),
              ("callable() answered by the proxy", "    builtins.callable = _callable\n", ""),
              ("id() of a copy", "if type(value) is Held or id(value) in CHANNEL.copies:\n        _undecided(\"id()\")",
               "if False:\n        pass"),
              ("identity of a copy", "(id(x) in CHANNEL.copies or", "(False or"),
              ("identity in a chain", "        _undecided(\"its identity in a chained comparison\")", "        pass"),
              ("imported names not pinned", "            self._pin()\n", ""),
              ("a rebound name resolved again", "        value = self.request(\"get\", target, name=name)\n",
               "        value = self.request(\"get\", target, name=name)\n"
               "        value = self.names.get((*path, name), value) if path else value\n"),
              ("the proxy's own names", "if name in _DESCRIBING:", "if False:"),
              ("the proxy's own methods", '_undecided(f"whether it has {name}")', "pass"),
              ("a held module's own docstring", 'if name == "__doc__" and _asked_by_test():', "if False:"),
              ("the proxy's own repr", "            return Held._text(self, \"repr\")\n", "            pass\n"),
              ("the proxy's own shape", '_undecided("its shape by a match statement")', "pass"),
              ("a caught proxy TypeError", '        node.body.insert(0, ast.copy_location(', '        ('),
              ("a swallowed proxy TypeError", "        node.body = [ast.Try(node.body, [handler], [], [])]\n", ""),
              ("a handed call's proxy TypeError", "*map(seen, args[first:first + 1])", "*args[first:first + 1]"),
              ("assertIsNot over proxies", "self.assertFalse(_same(a, b), msg)", "self.assertFalse(a is b, msg)")),
          "test_a_correct_change_is_not_failed_by_the_proxys_own_answers": (
              ("a proxy TypeError fails the change", "                _caught(call.excinfo.value)\n",
               "                pass\n"),
              ("a TypeError of the change excused", "        exc.__held_remote__ = True ",
               "        exc = type(exc)('Held')\n        exc.other = True "),
              ("any TypeError excused", "    if re.search(r\"\\bHeld\\b\", str(exc)) or \\\n",
               "    if True or \\\n")),
          "test_a_question_asked_while_collecting_is_uncovered": (
              ("a question while collecting unrecorded", "    _flag(\"uncovered\", f\"a held object was asked {question}\")",
               "    STATE.current is not None and _flag(\"uncovered\", question)"),),
          "test_a_test_file_whose_questions_were_not_routed_is_uncovered": (
              ("unrouted file unnoticed", "            for path in _unrouted():", "            for path in ():"),),
          "test_a_process_a_test_starts_loads_the_helpers_as_they_are_written": (
              ("compiled files cached", "loader.path_stats = rewrite_asserts, source_to_code, path_stats",
               "loader.path_stats = rewrite_asserts, source_to_code, stats"),),
      }.items() for name, old, new in group),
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
    # Acceptance I.G10: worker-authored tests are never the only proof; the founder's signed answer about the exact
    # patch is the one thing that stands in for independent evidence.
    ('worker-authored tests accept alone', 'greg/workers.py',
     'verdict == "ACCEPTED" and not _independently_judged(held, held_tests):', 'False:',
     'tests/unit/test_greg_work_acceptance.py::test_a_change_only_its_own_worker_tested_waits_for_one_founder_question'),
    ("the founder's reject accepts", 'greg/workers.py',
     'elif judged["answer"] == "reject":', 'elif False:',
     'tests/unit/test_greg_work_acceptance.py::test_the_founders_signed_reject_ends_it_without_a_loop'),
    ('the judgment is not bound to the patch', 'greg/workers.py',
     '                        "patch_sha256": summary.get("patch_sha256")})', '                        "patch_sha256": None})',
     'tests/unit/test_greg_work_acceptance.py::test_the_judgment_is_bound_to_the_order_and_the_exact_patch'),
    ('a protected change is offered to the judgment', 'greg/workers.py',
     'verdict == "ACCEPTED" and not _independently_judged(held, held_tests):', 'verdict != "REJECTED" and not _independently_judged(held, held_tests):',
     'tests/unit/test_greg_work_acceptance.py::test_a_protected_change_is_not_offered_to_the_judgment'),
    ('the question becomes a generic strategy ask', 'greg/missions.py',
     '        if not candidates and unjudged:\n', '        if False:\n',
     'tests/unit/test_greg_work_acceptance.py::test_a_change_only_its_own_worker_tested_waits_for_one_founder_question'),
    ("an undecided change is booked as the worker's failure", 'greg/missions.py',
     'detail = f"sensor inconclusive ({declined}): {detail}"', 'detail = f"{detail}"',
     'tests/unit/test_greg_work_acceptance.py::test_a_change_only_its_own_worker_tested_waits_for_one_founder_question'),
    ('work the world frees waits for the judgment', 'greg/missions.py',
     '"held_by_precondition": waits} if waits else {})})', '"held_by_precondition": waits} if False else {})})',
     'tests/unit/test_greg_work_acceptance.py::test_a_consumer_runs_only_after_the_judgment_and_unrelated_work_runs_meanwhile'),
    ('the open question is withdrawn when other work is freed', 'greg/missions.py',
     ' and not (unheld and m.blocker.get("held_by_precondition")):', ':',
     'tests/unit/test_greg_work_acceptance.py::test_a_consumer_runs_only_after_the_judgment_and_unrelated_work_runs_meanwhile'),
    ('a device key judges the change', 'greg/asks.py',
     '    "WORK_ACCEPTANCE": "only the founder key judges', '    "WORK_ACCEPTANCE_": "only the founder key judges',
     'tests/unit/test_greg_work_acceptance.py::test_only_a_signed_founder_key_answer_counts'),
    ('the proposal hides that no independent test is named', 'greg/templates.py',
     '                        *([] if tests or held_out else [NO_INDEPENDENT_TEST])],', '                        ],',
     'tests/unit/test_greg_work_acceptance.py::test_plain_words_with_no_test_say_the_change_will_need_the_founders_judgment'),
    ('a named test is not looked up', 'greg/planner.py',
     '        if found.returncode or acceptance_oracle', '        if acceptance_oracle',
     'tests/unit/test_greg_work_acceptance.py::test_evidence_greg_cannot_use_is_one_precise_question_never_an_invented_test'),
    ('an appraisal the body stopped is certified as a rejection', 'greg/workers.py',
     'if verdict != "ACCEPTED" and ctx.stop_check is not None and ctx.stop_check():', 'if False:',
     'tests/unit/test_greg_work_acceptance.py::test_an_appraisal_the_body_stopped_is_no_rejection'),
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
