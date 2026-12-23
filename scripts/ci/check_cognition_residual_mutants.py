"""Source mutations that remove the residual safeguards; each targeted test must fail.

Mirrors check_greg_cognition_mutants.py: mutations happen in an isolated copy, never in the
checkout, and an import error or crash never counts as a caught safeguard.
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = 'tests/unit/test_cognition_residual_safeguards.py'
DISCLOSURE = 'tests/unit/test_cognition_disclosure.py'
CHARACTERIZE = 'tests/unit/test_cognition_characterize.py'
BUDGET = 'tests/unit/test_cognition_thinking_budget.py'
VENTURES = 'tests/unit/test_greg_ventures.py'
CONSTRUCTED = 'tests/unit/test_greg_constructed_route_rules.py'
WINDOW = 'tests/unit/test_cognition_compile_grant_window.py'
ECONOMICS_BINDING = 'tests/unit/test_greg_ventures_economics_binding.py'
OUTAGE = 'tests/unit/test_greg_outage_retry_cognition.py'
SECRET_FILES = 'tests/integration/test_greg_mcp_secret_files_review.py'
MEDIA = 'tests/unit/test_greg_media_case.py'
FABRIC = 'tests/unit/test_greg_task_fabric.py'
RESTORE = 'tests/unit/test_greg_restore.py'
FAILURES = 'tests/unit/test_greg_failure_closure.py'
CONSTRUCTION_SETTLED = 'tests/unit/test_greg_construction_settlement.py'
CONSTRUCTION_DECISION = 'tests/unit/test_greg_construction_decision.py'
ADVERSARIAL = 'tests/integration/test_greg_adversarial_machine.py'
RECONCILIATION = 'tests/unit/test_greg_mission_reconciliation.py'
RESERVATION = 'tests/unit/test_greg_reservation_release.py'
BUILD_RESERVATION = 'tests/unit/test_greg_genesis_build_reservation.py'
REDELEGATION = 'tests/unit/test_greg_device_redelegation.py'
MUTANTS = [
 ('a construction answer is never settled', 'greg/cognition/settlement.py',
  'built = _constructed(receipt, constructed) if compiled is None else None', 'built = None',
  'test_a_constructions_verified_answer_settles_once_and_reaches_the_compilers_counts', CONSTRUCTION_SETTLED),
 ('any compile receipt is credited as a construction', 'greg/cognition/settlement.py',
  '            or value.get("method_or_composition_selected") not in constructed\n', '',
  'test_a_compile_receipt_naming_anything_but_a_registered_construction_credits_nothing', CONSTRUCTION_SETTLED),
 ('a relaxed construction answers the capped question', 'greg/cognition/compiler.py',
  '        elif fuller:\n            ignored = ', '        elif False:\n            ignored = ',
  'test_settled_construction_outcomes_reorder_the_ranking_and_the_relaxation_cannot_win_the_capped_question',
  CONSTRUCTION_DECISION),
 ('a relaxed construction is offered while the fuller one is unattached', 'greg/cognition/compiler.py',
  '        elif fuller:\n            ignored = ',
  '        elif fuller and registry.by_function(fuller[0].function):\n            ignored = ',
  'test_a_capped_question_after_an_uncapped_one_constructs_the_capped_capability_instead_of_the_relaxed_answer',
  CONSTRUCTION_DECISION),
 ('optimality not attacked by a second engine', 'greg/cognition/verification.py',
  'checks[OBLIGATIONS[claim] + "_found"] = certificate["status"] == "CERTIFIED"', 'checks[OBLIGATIONS[claim] + "_found"] = True',
  'test_a_feasible_but_not_optimal_claim_is_refuted_by_a_second_engine'),
 ('infeasibility taken on trust', 'greg/cognition/verification.py',
  'checks[OBLIGATIONS[claim] + "_found"] = certificate["status"] == "CERTIFIED"', 'checks[OBLIGATIONS[claim] + "_found"] = True',
  'test_an_infeasibility_claim_about_a_feasible_model_is_refuted'),
 # Review 2026-11-17: a check named for a finding exists only when Z3 decided; a certificate binds what it settled.
 ('an unrun second engine reported as a finding', 'greg/cognition/verification.py',
  'if certificate["status"] in ("CERTIFIED", "REFUTED"):\n                ' + 'checks[OBLIGATIONS[claim] + "_found"] = certificate["status"] == "CERTIFIED"',
  'if True:\n                ' + 'checks[OBLIGATIONS[claim] + "_found"] = certificate["status"] != "REFUTED"',
  'test_the_real_verifier_worker_without_z3_certifies_nothing_and_claims_no_finding'),
 ('certification read from a status alone', 'greg/cognition/composition.py',
  'return certified_for(solved.get("evaluator_result"), model, solved.get("proof_artifact"), claim)',
  'return ((solved.get("evaluator_result") or {}).get("certificate") or {}).get("status") == "CERTIFIED"',
  'test_a_certificate_counts_only_for_its_own_problem_candidate_claim_and_verifier'),
 ('a certificate for another problem accepted', 'greg/cognition/verification.py',
  'and binding.get("problem") == digest(data) ', '',
  'test_a_certificate_counts_only_for_its_own_problem_candidate_claim_and_verifier'),
 ('a certificate for another candidate accepted', 'greg/cognition/verification.py',
  'and binding.get("candidate") == digest(proof)', 'and True',
  'test_a_certificate_counts_only_for_its_own_problem_candidate_claim_and_verifier'),
 ('a certificate from a changed verifier accepted', 'greg/cognition/verification.py',
  'and binding.get("verifier") == {"module": __name__, "source": VERIFIER_SOURCE}', '',
  'test_a_certificate_counts_only_for_its_own_problem_candidate_claim_and_verifier'),
 ('a certificate for another obligation accepted', 'greg/cognition/verification.py',
  'and binding.get("obligation") == OBLIGATIONS[claim]', 'and True',
  'test_a_certificate_counts_only_for_its_own_problem_candidate_claim_and_verifier'),
 ('an unrun certificate dropped from the report', 'greg/cognition/characterize.py',
  'outcomes = {s: sum(c["status"] == s for c in certified)',
  'outcomes = {s: sum(c["status"] == s for c in certified) if s != "NOT_RUN" else 0',
  'test_the_report_keeps_the_actual_status_when_the_second_engine_is_missing', CHARACTERIZE),
 ('unsat core taken on trust', 'greg/cognition/verification.py',
  'checks["unsat_core_recheck"] = cross["unsat_core"]["core_unsat"]', 'checks["unsat_core_recheck"] = True',
  'test_unsat_cores_are_rechecked_and_tested_for_minimality'),
 ('bare assertion permits again', 'greg/cognition/protection.py',
  'blocked = hard or gates["verdict"] != "PASS"',
  'blocked = hard or not (option.get("lawful") is True and option.get("consent") is True)',
  'test_a_bare_lawful_and_consent_assertion_no_longer_permits'),
 ('context settles a gate', 'greg/cognition/legitimacy.py',
  'bearing = [r for r in live if r.permission_bearing]', 'bearing = list(live)',
  'test_records_are_typed_and_context_never_settles_a_gate'),
 ('law without a reviewer', 'greg/cognition/legitimacy.py',
  '(gate != "law" or r.reviewer)', 'True', 'test_records_are_typed_and_context_never_settles_a_gate'),
 ('expired record still counts', 'greg/cognition/legitimacy.py',
  'live = [r for r in mine if r.expires_at is None or _timestamp(r.expires_at, "expires_at") > now]', 'live = list(mine)',
  'test_permission_bearing_records_unblock_and_prohibitions_still_block'),
 # Selective-disclosure evidence packages (directive section 9).
 ('a disagreeing same-input receipt can be left out', 'greg/cognition/disclosure.py',
  '    related = [r for r in journal.ledger.by_type("receipt")', '    related = [r for r in []',
  'test_a_disagreeing_receipt_over_the_same_input_cannot_be_left_out', DISCLOSURE),
 ('a revealed value is not checked against the commitments', 'greg/cognition/disclosure.py',
  'elif disclosure_digest(text) not in item.get("digests", []):', 'elif False:',
  'test_tampering_is_detected_on_the_recipient_side', DISCLOSURE),
 ('weak salts accepted', 'greg/cognition/disclosure.py',
  'salt_ok = len(_unb64(salt)) >= SALT_BYTES', 'salt_ok = True',
  'test_tampering_is_detected_on_the_recipient_side', DISCLOSURE),
 ('a package issued from a broken chain', 'greg/cognition/disclosure.py',
  '    if not intact:', '    if False:', 'test_custody_is_stated_and_a_broken_chain_issues_nothing', DISCLOSURE),
 ('an invented authorized-action reference accepted', 'greg/cognition/disclosure.py',
  'if record is None or record.record_type not in ACTION_RECORD_TYPES:', 'if False:',
  'test_only_valid_retained_receipts_and_real_action_records_are_accepted', DISCLOSURE),
 ('a forged receipt packaged', 'greg/cognition/disclosure.py',
  'return output if _valid_receipt(output) else None', 'return output',
  'test_only_valid_retained_receipts_and_real_action_records_are_accepted', DISCLOSURE),
 ('a dispute recorded without grounds', 'greg/cognition/disclosure.py',
  'if response in ("disputed", "declined", "partially_accepted") and not grounds and not note:', 'if False:',
  'test_an_institutional_response_is_appended_never_edited_in_and_grants_nothing', DISCLOSURE),
 ('a package shortens the limits the recipient is told', 'greg/cognition/disclosure.py',
  '            "does_not_prove": list(LIMITATIONS)}', '            "does_not_prove": list(package.get("limitations", []))}',
  'test_an_unsigned_package_reports_the_verifiers_own_limits', DISCLOSURE),
 # Characterization harness (directive section 5): the measurement must notice a weakened verifier.
 ('error correction counted without the verifier', 'greg/cognition/characterize.py',
  'corrections.append(verdict == "REFUTED")', 'corrections.append(True)',
  'test_a_verifier_that_accepts_everything_shows_up_as_zero_error_correction', CHARACTERIZE),
 # Thinking budget (directive section 12): one budget per decision; required steps kept, optional ones priced.
 ('an optional step starts without room to finish', 'greg/cognition/budget.py',
  'elif not required and cost is not None and cost[1] > remaining:', 'elif False:',
  'test_required_steps_are_never_priced_away_and_optional_ones_must_fit_their_measured_tail', BUDGET),
 ('a step runs below the minimum that can still verify', 'greg/cognition/budget.py',
  'if remaining < MIN_STEP_SECONDS:', 'if False:',
  'test_a_spent_budget_narrows_the_result_instead_of_skipping_required_evidence', BUDGET),
 ('planning time reaches the first step and so the settled claim', 'greg/cognition/budget.py',
  '        self.started = None\n', '        self.started = clock()\n',
  'test_planning_time_before_the_first_step_never_reaches_its_limit', BUDGET),
 ('the first step reads the clock twice and loses microseconds', 'greg/cognition/budget.py',
  'remaining, cost = self.remaining(now), self.cost_range()', 'remaining, cost = self.remaining(), self.cost_range()',
  'test_planning_time_before_the_first_step_never_reaches_its_limit', BUDGET),
 ('an optional re-run is treated as required', 'greg/cognition/compiler.py',
  'limit = budget.allot(f"sensitivity:{key}", required=False)', 'limit = budget.allot(f"sensitivity:{key}", required=True)',
  'test_one_budget_covers_the_whole_compiled_decision', BUDGET),
 ('every re-run gets the whole budget again', 'greg/cognition/compiler.py',
  '                      "geometry": {**hint, "latency_limit": limit}, **extra}, registry=registry, journal=journal,',
  '                      "geometry": hint, **extra}, registry=registry, journal=journal,',
  'test_one_budget_covers_the_whole_compiled_decision', BUDGET),
 # #192's receipt-level counter, kept on the joined tree beside Track B's compiler-level one (2026-10-22 join review)
 ('a direct capability call is priced as free', 'greg/cognition/cortex.py',
  '"cpu_seconds": _cpu_delta(cpu_started),', '"cpu_seconds": 0.0,',
  'test_local_compute_is_measured_not_assumed_free', BUDGET),
 ('local compute recorded as free', 'greg/cognition/compiler.py',
  'budget.done("answer", cpu_seconds=_cpu_delta(cpu_started))', 'budget.done("answer", cpu_seconds=0.0)',
  'test_local_compute_is_measured_not_assumed_free', BUDGET),
 # The Capability Genesis route on the convergence branch: a formed engine is a required step on the same budget.
 ('a formed engine starts on a spent budget', 'greg/cognition/compiler.py',
  '            receipt["method_or_composition_selected"] = receipt["selection_level"] = None\n'
  '            return "ABSTAIN", None',
  '            limit, budget._open = 0.0, {"step": step, "required": True, "decision": "RUN", "_at": budget.clock()}',
  'test_a_formed_mechanism_is_a_required_step_on_the_same_budget', BUDGET),
 ('a formed engine\'s spend goes unrecorded', 'greg/cognition/compiler.py',
  '            budget.done(step)\n            spent = budget.ledger[-1]["spent_s"]',
  '            budget._open = None\n            spent = 0.0',
  'test_a_formed_mechanism_is_a_required_step_on_the_same_budget', BUDGET),
 ('a formed engine\'s overrun is hidden', 'greg/cognition/compiler.py',
  '            if spent > limit:', '            if False:',
  'test_a_formed_mechanism_is_a_required_step_on_the_same_budget', BUDGET),
 # Fourth review of the Track B merge: a construction answering inside the compiler meets every compile route's rules.
 ('a construction answers a high-consequence request without a formal model', 'greg/cognition/compiler.py',
  '        return finish("FORMALIZATION_INCOMPLETE")\n    request = {key: data[key] for key in chosen["inputs"]}',
  '    request = {key: data[key] for key in chosen["inputs"]}',
  'test_a_high_consequence_construction_answer_needs_a_formal_model_and_is_conditional', CONSTRUCTED),
 ('a high-consequence construction answer is labelled ANSWERED', 'greg/cognition/compiler.py',
  'return finish("WORLD_UNVERIFIED" if high else "ANSWERED", out)', 'return finish("ANSWERED", out)',
  'test_a_high_consequence_construction_answer_needs_a_formal_model_and_is_conditional', CONSTRUCTED),
 ('a construction runs off the decision budget', 'greg/cognition/compiler.py',
  'finish, high=high, budget=budget,', 'finish, high=high, budget=None,',
  'test_the_construction_call_is_a_required_step_on_the_decision_budget', CONSTRUCTED),
 ('the implied geometry ignores constructions', 'greg/cognition/compiler.py',
  '                      + constructed_candidates(data, replace(g, geometry=None), registry)\n', '',
  'test_the_implied_geometry_counts_a_construction_the_declaration_excludes', CONSTRUCTED),
 # The compile and chain routes carry the caller's grant window into every inner run (COG-5).
 ('the compile route drops the caller window', 'greg/cognition/cortex.py',
  'model_config=model_config,\n                            caller_window=caller_window, shared_deadline=shared_deadline,\n'
  '                            shared_compute_limit=shared_compute_limit)', 'model_config=model_config)',
  'test_an_expired_grant_runs_no_mechanism_on_the_compile_route', WINDOW),
 ('the window does not bound the compiled decision', 'greg/cognition/budget.py',
  '            self.total = min(self.total, self.window["seconds"])', '            pass',
  'test_a_live_grant_is_named_on_the_compiled_answer_and_bounds_the_decision', WINDOW),
 ('the compiled answer runs outside the live grant', 'greg/cognition/compiler.py',
  '**extra}, registry=registry, journal=journal, model_config=model_config, **budget.inner)',
  '**extra}, registry=registry, journal=journal, model_config=model_config)',
  'test_a_live_grant_is_named_on_the_compiled_answer_and_bounds_the_decision', WINDOW),
 ('the compiled decision ignores the grant horizon and expiry', 'greg/cognition/budget.py',
  'for bound in ("horizon", "grant_expires_at"):', 'for bound in ():',
  'test_an_expired_grant_runs_no_mechanism_on_the_compile_route', WINDOW),
 ('a chain stage runs outside the caller window', 'greg/cognition/composition.py',
  'kw = dict(registry=registry, journal=journal, model_config=model_config, **inner)',
  'kw = dict(registry=registry, journal=journal, model_config=model_config)',
  'test_the_chain_route_carries_the_window_into_every_stage', WINDOW),
 # Section 16 venture case (carried from #143): a revenue figure may not outrun its causal support.
 ('a revenue conclusion drawn from any causal receipt', 'greg/ventures.py',
  '    identified = bool(causal and causal.get("abstention_state") == "NONE"',
  '    identified = bool(causal or causal.get("abstention_state") == "NONE"',
  'test_a_revenue_figure_never_outruns_its_causal_support', VENTURES),
 ('an estimate the Mind abstained on is still shown', 'greg/ventures.py',
  '    if revenue is None or revenue.get("abstention_state") != "NONE":', '    if revenue is None:',
  'test_a_revenue_figure_never_outruns_its_causal_support', VENTURES),
 ('an off-ledger receipt is accepted in a memo', 'greg/ventures.py',
  'if ledger is not None and not any(', 'if False and not any(',
  'test_identified_randomized_support_is_stated_with_its_assumptions_and_a_forged_receipt_is_refuted', VENTURES),
 ('a memo from other economics closes a venture mission', 'greg/ventures.py',
  'if marker in text and _same_economics(text, params):', 'if marker in text:',
  'test_a_memo_from_other_economics_does_not_close_a_mission', ECONOMICS_BINDING),
 ('venture missions with different economics share their cognition questions', 'greg/templates.py',
  'ids = {"revenue": f"venture-revenue-{thread}{suffix}", "causal": f"venture-causal-{thread}{suffix}"}',
  'ids = {"revenue": f"venture-revenue-{thread}", "causal": f"venture-causal-{thread}"}',
  'test_missions_with_different_economics_are_different_missions_with_their_own_questions', ECONOMICS_BINDING),
 ('an outage retry forgets the compile deficit', 'greg/missions.py',
  '                blocker["deficit"] = deficit', '                pass',
  'test_a_mechanism_attached_during_an_outage_backoff_serves_the_waiting_mission[True]', OUTAGE),
 ('Genesis marks as tried what became usable after the compile', 'greg/genesis.py',
  '        tried = compiler_tried(deficit)', '        tried = None',
  'test_a_mechanism_attached_during_an_outage_backoff_serves_the_waiting_mission[True]', OUTAGE),
 # mcp.act's secret_files (#169 46719e4): credentials stay out of records, readable workspaces and bindings.
 ('a server echoing its key writes it into the ledger', 'greg/mcp_tools.py',
  '        tail = _scrub(log.read_text(errors="replace"), handed)[-300:].strip() if log.exists() else ""\n'
  '        what = _scrub(str(cause) if isinstance(cause, GatewayError) else f"{type(cause).__name__}: {cause}", handed)\n'
  '        what, tail = _scrub(" ".join(what.split()), handed), _scrub(" ".join(tail.split()), handed)[-200:]',
  '        tail = log.read_text(errors="replace")[-300:].strip() if log.exists() else ""\n'
  '        what = str(cause) if isinstance(cause, GatewayError) else f"{type(cause).__name__}: {cause}"\n'
  '        what, tail = " ".join(what.split()), " ".join(tail.split())[-200:]',
  'test_a_failed_call_scrubs_the_key_from_its_error_and_stderr_on_any_host', SECRET_FILES),
 ('a killed call leaves its key file in the workspace', 'greg/body.py',
  'removed = sweep_leftovers(self.layout.workspace)', 'removed = []',
  'test_the_body_removes_call_leftovers_when_it_opens_and_keeps_everything_else', SECRET_FILES),
 ('an earlier output chooses the credential file', 'greg/pipeline.py',
  '"secrets", "secret_files", "bearer", "hosts", "writable"})', '"secrets", "bearer", "hosts", "writable"})',
  'test_an_earlier_actions_output_cannot_choose_a_servers_reach[secret_files]', SECRET_FILES),
 ('a malformed scope is asked about instead of refused', 'greg/missions.py',
  '            if problem is not None:          # refused before anyone is asked: the signed scope cannot run as written',
  '            if False:',
  'test_a_malformed_secret_files_is_refused_before_anyone_is_asked[malformed2]', SECRET_FILES),
 ('the organ bridge is handed the writable journal', 'greg/missions.py',
  'journal=self._ledger_reader() if manifest.capability_id in ("venture.assess",',
  'journal=self.journal if manifest.capability_id in ("venture.assess",',
  'test_the_organ_bridge_reads_receipts_through_a_handle_with_no_write_method', VENTURES),
 # Section 16 media case: a restatement may not change what its supporting spans say.
 ('a supporting span is accepted without comparing the claim', 'greg/cognition/evidence.py',
  'changed = distortions(claim, support) if support else []', 'changed = []',
  'test_each_kind_of_change_is_refuted_and_the_claim_is_not_answered', MEDIA),
 ('a dropped hedge goes unnoticed', 'greg/cognition/evidence.py',
  'if (hedged_support and not hedged_claim) or stronger:', 'if stronger:',
  'test_a_paraphrase_that_drops_a_hedge_is_held_back_with_the_minds_reason', MEDIA),
 ('negation polarity is not compared', 'greg/cognition/evidence.py',
  'if _negated(cw, claim) != _negated(sw, joined):', 'if False:',
  'test_each_kind_of_change_is_refuted_and_the_claim_is_not_answered', MEDIA),
 ('the verifier trusts the reported changes', 'greg/cognition/verification.py',
  'checks["restatement_rechecked"] = (not figure_gap', 'checks["restatement_rechecked"] = True or (not figure_gap',
  'test_the_verifier_refutes_an_answer_that_hides_a_change', MEDIA),
 ("DALEOBANKS ignores the Mind's answer", 'greg/cognition/restatement.py',
  '        if receipt.get("abstention_state") != "NONE":', '        if False:',
  'test_a_paraphrase_that_drops_a_hedge_is_held_back_with_the_minds_reason', MEDIA),
 ('a sentence no receipt covers passes', 'greg/cognition/restatement.py',
  'if any(ch.isalnum() for ch in uncovered):', 'if False:',
  'test_a_sentence_no_receipt_covers_is_held_back', MEDIA),
 ('DALEOBANKS is handed the writable journal', 'greg/missions.py',
  'journal=self._ledger_reader() if manifest.capability_id in ("venture.assess",',
  'journal=self.journal if manifest.capability_id in ("venture.assess",',
  'test_a_faithful_paraphrase_is_verified_claim_by_claim', MEDIA),
 # Section 16 Task Fabric: the evaluator of a worker's document asks the Mind about every sentence.
 # On the joined tree the evaluator reads a deliverable only after HEAD's workspace confinement (_inside) admits it.
 ('the evaluator never asks the Mind', 'greg/workers.py',
  '            if spec is not None and out is not None:', '            if False:',
  'test_a_document_that_changes_what_its_input_says_is_rejected_with_the_minds_reason', FABRIC),
 ("the inputs are read from the worker's tree", 'greg/workers.py',
  'shown = _git(fresh, "show", f"{base}:inputs/{name}", check=False, text=False)',
  'shown = _git(fresh, "show", f":inputs/{name}", check=False, text=False)',
  'test_the_worker_cannot_make_a_distortion_supported_by_editing_its_copy_of_the_input', FABRIC),
 ('the signed contract is not compared with the record', 'greg/workers.py',
  'if signed != order["acceptance"].get("bound_claims"):', 'if False:',
  'test_an_edited_record_rejects_even_a_faithful_document', FABRIC),
 ("the record's contract replaces the signed one", 'greg/workers.py',
  'spec = signed if signed is not None else order["acceptance"].get("bound_claims")',
  'spec = order["acceptance"].get("bound_claims")',
  'test_the_signed_contract_applies_when_the_record_is_edited', FABRIC),
 ("the evaluator ignores the body's registry", 'greg/workers.py',
  'registry=ctx.capability_registry)', 'registry=None)',
  'test_a_quarantined_evidence_family_cannot_accept_a_document', FABRIC),
 ('the engine hands the evaluator no registry', 'greg/missions.py',
  'or manifest.capability_id == "worker.appraise" else None,', 'else None,',
  'test_the_evaluator_gets_the_bodys_registry_and_no_ledger', FABRIC),
 # 2026-10-22 join review: the claims file is held to #184's containment rule (a symlink out of the clone is not read)
 ('a claims file outside the clone is read', 'greg/workers.py',
  'claims_file = _inside(fresh / spec["claims"], (fresh,))', 'claims_file = fresh / spec["claims"]',
  'test_a_claims_file_that_leaves_the_clone_is_never_read', FABRIC),
 ('the lease omits what the worker is judged by', 'greg/workers.py',
  '             "acceptance": order.acceptance,\n', '',
  'test_the_lease_names_the_acceptance_contract_and_its_evaluator', FABRIC),
 ('the publish request skips the Mind-appraised acceptance', 'greg/templates.py',
  'gates = [c["check_id"] for c in checks]', 'gates = ["draft_verified"]',
  'test_a_worker_drafted_post_that_drops_a_hedge_never_reaches_the_publish_request', FABRIC),
 ("a worker's non-text bytes crash the commission", 'greg/workers.py',
  'patch = _git(clone, "diff", "--cached", "--binary", base_commit, text=False).stdout',
  'patch = _git(clone, "diff", "--cached", "--binary", base_commit).stdout',
  'test_bytes_that_are_not_text_are_a_finding_never_a_crash', FABRIC),
 ("GREG's copy of an input is read in another encoding", 'greg/workers.py',
  'text = shown.stdout.decode("utf-8")', 'text = shown.stdout.decode("latin-1")',
  'test_inputs_are_decoded_as_utf8_whatever_the_bodys_locale', FABRIC),
 # Section 14 restore from a tested backup: a restored body holds, and stale authority cannot drive it.
 ('a restore keeps the device delegations it cannot vouch for', 'greg/recovery.py',
  '        for kid in devices:', '        for kid in []:',
  'test_no_device_delegation_from_before_the_restore_is_usable', RESTORE),
 ('a restore keeps approvals the original may have used', 'greg/recovery.py',
  '        for rid in approvals:', '        for rid in []:',
  'test_an_approval_granted_before_the_restore_is_asked_again', RESTORE),
 ('the engine ignores a voided approval', 'greg/missions.py',
  'if data.get("voids_approval") and request:', 'if False:',
  'test_an_approval_granted_before_the_restore_is_asked_again', RESTORE),
 ('a restored body acts at once', 'greg/recovery.py',
  'body.journal.record("body.paused", {"reason": RESTORE_HOLD, "restore_id": restore_id}, key=[restore_id, "hold"])',
  'pass', 'test_a_restored_body_boots_held_and_takes_no_action', RESTORE),
 ('a command issued before the restore is accepted', 'greg/body.py',
  'if instant(env["issued_at"]) < instant(restore["restored_at"]):', 'if False:',
  'test_a_command_issued_before_the_restore_is_refused_however_it_arrives', RESTORE),
 ('a device releases the restore hold', 'greg/body.py',
  'if kind == "BODY_RESUME" and principal != "founder" and self._restore_hold():', 'if False:',
  'test_only_the_founder_key_releases_the_restore_hold', RESTORE),
 ("the seed's recorded head is not compared", 'greg/recovery.py',
  'if recorded is not None and head != recorded:', 'if False:',
  'test_a_tampered_or_inconsistent_seed_never_boots', RESTORE),
 ('a broken chain is restored', 'greg/recovery.py',
  'raise RestoreError(f"the restored ledger does not verify: {exc}") from exc', 'return None',
  'test_a_tampered_or_inconsistent_seed_never_boots', RESTORE),
 ("the body's layout is not restored", 'greg/recovery.py',
  '    for d in (layout.inbox, layout.processed, layout.rejected, layout.outbox, layout.workspace):',
  '    for d in ():', 'test_a_restored_body_boots_held_and_takes_no_action', RESTORE),
 ('a crafted seed writes outside its target', 'foundry/systems/seed.py',
  'if Path(rel).is_absolute() or root not in (root / rel).resolve().parents:', 'if False:',
  'test_a_seed_someone_else_built_cannot_write_outside_or_plant_keys', RESTORE),
 # Sections 11 and 14: the outcome plane hears failures, each independently appraised, each once.
 ('a failed mission never closes', 'greg/missions.py',
  '            if m.actions_done and not held:', '            if False:',
  'test_a_failed_mission_closes_unmet_and_is_appraised_as_a_verified_failure', FAILURES),
 ('a failure closure is recorded again when the mission fails again after a lifted blocker', 'greg/missions.py',
  'if not split and failing - unread and not closed:', 'if not split and failing - unread:',
  'test_a_failure_closure_is_recorded_once_when_the_mission_fails_again_after_a_lifted_blocker', FAILURES),
 ('one failure closure per mission ever: a later failure at a higher action count is never closed', 'greg/missions.py',
  'closed = self.journal.retained("mission.unmet", [m.mission_id, "unmet", m.actions_done]) is not None',
  'closed = any(e.payload["mission_id"] == m.mission_id for e in self.journal.replay("mission.unmet"))',
  'test_a_mission_that_fails_again_after_more_work_closes_unmet_a_second_time', FAILURES),
 ('settlement hears successes only', 'greg/cognition/settlement.py',
  'if (data.get("verdict") in ("VERIFIED", "VERIFIED_UNMET")', 'if (data.get("verdict") == "VERIFIED"',
  'test_settlement_hears_each_failure_once_and_reconciles_idempotently', FAILURES),
 ('a re-observed failure settles again', 'greg/cognition/settlement.py',
  '"input_digest": digest(check["sensor"].get("params", {})), "problem_id": receipt["problem_id"]}',
  '"input_digest": receipt["input_digest"], "problem_id": receipt["problem_id"]}',
  'test_a_run_dependent_inner_request_never_settles_one_claim_twice', FAILURES),
 ('a forged failure is taken on its word', 'greg/appraisal.py',
  '            if passed == unmet:', '            if not passed and not unmet:',
  'test_a_forged_failure_closure_on_a_passing_mission_is_refuted', FAILURES),
 ('a failure the world no longer shows is accepted', 'greg/appraisal.py',
  '                elif now_ok is None or now_ok == unmet:',
  '                elif now_ok is None or (now_ok is False and not unmet):',
  'test_a_failure_the_world_no_longer_shows_is_refuted', FAILURES),
 ('a verified failure reads as a success', 'greg/appraisal.py',
  '"verdict": ("VERIFIED_UNMET" if unmet else "VERIFIED") if verified else "REFUTED",',
  '"verdict": "VERIFIED" if verified else "REFUTED",',
  'test_a_verified_failure_is_never_read_as_a_success', FAILURES),
 # Unknown completion of a paid WorkOrder (#173 H.G4 and H.G11): the port branch's review (522eb87..1876401).
 ('the engine appraisal sensor is handed the writable journal', 'greg/missions.py',
  '"worker.appraise")\n'
  '                                 else self.journal if manifest.capability_id in ("memory.precedents", "daleobanks.outcome")',
  '"no.such.capability")\n'
  '                                 else self.journal if manifest.capability_id in ("memory.precedents", "daleobanks.outcome", "worker.appraise")',
  'test_the_engine_sensor_reads_receipts_through_a_reader_that_cannot_write', RECONCILIATION),
 ('the engine appraisal sensor runs without the ledger', 'greg/missions.py',
  '"worker.appraise")\n'
  '                                 else self.journal if manifest.capability_id in ("memory.precedents", "daleobanks.outcome")',
  '"no.such.capability")\n'
  '                                 else self.journal if manifest.capability_id in ("memory.precedents", "daleobanks.outcome")',
  'test_a_body_lost_after_the_work_order_evidence_but_before_its_receipt_is_recommissioned_not_closed',
  RECONCILIATION),
 ('a metered not-executed answer releases the cap', 'greg/missions.py',
  'booked = executed or capability in METERED_SPEND', 'booked = executed',
  'test_an_interrupted_paid_worker_reconciled_not_executed_books_its_cap_and_the_budget_bounds_a_rerun',
  RECONCILIATION),
 ('the ask tells the founder a metered "not executed" books nothing', 'greg/missions.py',
  '"reconcile_not_executed": reserved if metered else 0.0}', '"reconcile_not_executed": 0.0}',
  'test_an_interrupted_paid_worker_reconciled_not_executed_books_its_cap_and_the_budget_bounds_a_rerun',
  RECONCILIATION),
 ('a not-executed booking is not folded into spend', 'greg/missions.py',
  '                m.spent_usd += data.get("cost_usd", 0.0)   # a metered run\'s unmeasured spend; 0.0 otherwise',
  '                pass', 'test_a_metered_reconciled_not_executed_booking_replaces_the_hold_once', RESERVATION),
 ('the settlement books from the strategy, not the dispatched capability', 'greg/missions.py',
  '        capability = m.blocker.get("capability") or dispatch.get("capability") or strategy.get("capability")',
  '        capability = strategy.get("capability")',
  'test_a_function_named_paid_strategy_is_disclosed_and_booked_from_the_dispatched_capability', RECONCILIATION),
 ('the ask discloses from the strategy, not the dispatched capability', 'greg/missions.py',
  '        capability = manifest.capability_id if manifest is not None else record.get("capability")',
  '        capability = next((x.get("capability") for x in m.spec["strategies"] if x["action_id"] == aid), None)',
  'test_a_function_named_paid_strategy_is_disclosed_and_booked_from_the_dispatched_capability', RECONCILIATION),
 ('every ask names attempt 0', 'greg/missions.py',
  'dispatch = {"attempt": attempt, "proposal_id": record.get("proposal_id"), "grant_id": record.get("grant_id")}',
  'dispatch = {"attempt": 0, "proposal_id": record.get("proposal_id"), "grant_id": record.get("grant_id")}',
  'test_a_function_named_paid_strategy_is_disclosed_and_booked_from_the_dispatched_capability', RECONCILIATION),
 ('an undisclosed not-executed answer books the metered cap', 'greg/missions.py',
  'if not executed and booked and disclosed != worst:', 'if False:',
  'test_a_legacy_ask_answered_not_executed_is_asked_again_with_the_booking_before_anything_is_booked',
  RECONCILIATION),
 ('the second question is the answered one', 'greg/missions.py',
  'instance=dispatch if terms is None else {**dispatch, "terms": terms},', 'instance=dispatch,',
  'test_a_legacy_ask_answered_not_executed_is_asked_again_with_the_booking_before_anything_is_booked',
  RECONCILIATION),
 ("a receipted interrupt's provider report is dropped", 'greg/missions.py',
  'settled.update(cost_cap_usd=worst, provider_reported_usd=reported, spend_basis="signed_cap: " + (',
  'settled.update(cost_cap_usd=worst, provider_reported_usd=None, spend_basis="signed_cap: " + (',
  'test_a_receipted_interrupt_carries_its_provider_report_into_the_settlement[reconcile_not_executed]',
  RECONCILIATION),
    # PR #184 96c7859e, carried onto the line: H.G4 overspend, appraiser re-derivation, billed build settlement
    ('a receipted report over the cap is booked at the cap', 'greg/missions.py',
     '    if booked and reported is not None and reported > worst + 1e-9:\n',
     '    if False:\n',
     'test_a_receipted_interrupt_that_reported_spending_over_its_cap_books_what_it_reported', RECONCILIATION),
    ('the appraiser takes the engine reconciliation booking as given', 'greg/appraisal.py',
     '                if abs(recorded - expected) > 1e-9:\n',
     '                if False:\n',
     'test_the_appraiser_refutes_a_closure_that_released_a_metered_not_executed_cap_and_retried', RECONCILIATION),
    ('the appraiser does not count a not-executed booking as spend so far', 'greg/appraisal.py',
     '            if action["status"] != "DONE":\n                booked += expected\n                continue\n',
     '            if action["status"] != "DONE":\n                continue\n',
     'test_the_appraiser_counts_a_kept_reconciliation_booking_as_spend_so_far', RECONCILIATION),
    # Where #396's rule meets the line's H.G12 re-derivation: a truthful overspend is not refuted as a false account.
    ('the appraiser re-derives a reported overspend at the cap', 'greg/appraisal.py',
     '                        worst, output)["cost_usd"]\n', '                        worst, None)["cost_usd"]\n',
     'test_the_appraiser_verifies_a_closure_that_booked_a_reported_overspend', RECONCILIATION),
    ('a billed build failure is not a settlement', 'greg/genesis.py',
     'SETTLES_BUILD = ("genesis.built", "genesis.unbuilt", "genesis.build_failed")',
     'SETTLES_BUILD = ("genesis.built", "genesis.build_failed")',
     'test_a_billed_failure_survives_a_kill_between_its_two_records_and_the_budget_bounds_the_next_call', BUILD_RESERVATION),
    ('the mission book keeps a billed failure reserved', 'greg/missions.py',
     '                payer.reserved.pop(("genesis", data["deficit_id"], data.get("build")), None)\n            return',
     '                if kind == "genesis.built":\n                    payer.reserved.pop(("genesis", data["deficit_id"], data.get("build")), None)\n            return',
     'test_a_billed_failure_survives_a_kill_between_its_two_records_and_the_budget_bounds_the_next_call', BUILD_RESERVATION),
    ('an unused off-turn billed failure drops its bill', 'greg/genesis.py',
     '            if getattr(exc, "cost_usd", None):\n                self.journal.record("genesis.unbuilt"',
     '            if False:\n                self.journal.record("genesis.unbuilt"',
     'test_an_unused_off_turn_billed_failure_books_its_bill_before_its_failure_so_a_kill_keeps_it', BUILD_RESERVATION),
 # An old token of a re-delegated device key never reactivates: PR #184 eb0065f6 (the #173 port branch's review,
 # 855b668), carried onto the line's own founder_facts anchor (6c33c726).
 ('the founder key rotates to a revoked device key', 'greg/body.py',
  'if key_id(new_hex) in {e.payload["device_key_id"] for e in self.journal.replay("device.enrolled")}:',
  'if key_id(new_hex) in self.device_keys():',
  'test_the_founder_key_never_rotates_to_a_device_key_so_its_old_tokens_stay_dead[True]', REDELEGATION),
 ('founder_facts honours a rotation to a revoked device key', 'greg/goal_gravity.py',
  'if new in devices or new in facts.revoked:',
  'if new in devices:',
  'test_the_founder_key_never_rotates_to_a_device_key_so_its_old_tokens_stay_dead[True]', REDELEGATION),
 ('an unreadable re-delegation anchor verifies everything', 'greg/founder.py',
  '    except (TypeError, ValueError):\n        return True',
  '    except (TypeError, ValueError):\n        return False',
  'test_the_body_refuses_every_command_of_a_re_delegation_recorded_with_no_time[False]', REDELEGATION),
 ('founder_facts gives a re-delegation no anchor', 'greg/goal_gravity.py',
  '                devices[kid]["signed_not_before"] = max(stated, key=_when) if stated else None',
  '                pass',
  'test_founder_facts_never_counts_an_old_token_smuggled_in_as_accepted', REDELEGATION),
 ('founder_facts ignores the anchor it carries', 'greg/goal_gravity.py',
  'if signed_before_delegation(grant, instant(env["issued_at"])):',
  'if False:',
  'test_a_token_issued_at_the_re_delegation_instant_verifies_and_one_a_microsecond_earlier_does_not', REDELEGATION),
 ('founder_facts forgets a revocation record when the key is delegated again', 'greg/goal_gravity.py',
  '            facts.revoked.add(p.get("device_key_id"))\n            devices.pop',
  '            devices.pop',
  'test_a_key_delegated_again_after_a_revocation_record_carries_the_anchor_in_both_derivations', REDELEGATION),
 ('founder_facts anchors a timeless re-delegation at its issue time', 'greg/goal_gravity.py',
  'max(stated, key=_when) if stated else None',
  'max(stated, key=_when) if stated else env["issued_at"]',
  'test_founder_facts_refuses_every_token_of_a_re_delegation_accepted_with_no_time', REDELEGATION),
 ('the enrollment time is a second clock reading', 'greg/body.py',
  '"at": iso(now if now is not None else self.clock())},',
  '"at": iso(self.clock())},',
  'test_a_re_delegation_anchor_is_the_instant_its_command_was_accepted', REDELEGATION),
 ('device_delegations reads a missing anchor as a crash', 'greg/body.py',
  '"signed_not_before": event.payload.get("at")}',
  '"signed_not_before": event.payload["at"]}',
  'test_the_body_refuses_every_command_of_a_re_delegation_recorded_with_no_time', REDELEGATION),
]


def main():
    bad = 0
    with tempfile.TemporaryDirectory(prefix='greg-residual-mutants-') as temp:
        repo = Path(temp) / 'repo'
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns('.git', '__pycache__', '.pytest_cache'))
        # A mutant is caught only by a test that passes without it: a test already failing would "catch" anything.
        nodes = sorted({f'{tests[0] if tests else TESTS}::{test}' for _, _, _, _, test, *tests in MUTANTS})
        clean = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-rs', '-p', 'no:cacheprovider', *nodes],
                               cwd=repo, env={**os.environ, 'PYTHONPATH': str(repo)}, capture_output=True, text=True,
                               timeout=1800)
        if clean.returncode != 0:
            print('BASELINE_FAILS: the targeted tests must pass on the unmutated tree first')
            print('\n'.join(line for line in clean.stdout.splitlines() if line.startswith(('FAILED', 'ERROR'))))
            return 1
        # A test that skips on this host cannot catch its mutant here either: say so, instead of a survivor.
        skipped = [line for line in clean.stdout.splitlines() if line.startswith('SKIPPED')]
        if skipped:
            print('BASELINE_SKIPPED: every targeted test must run on this host; these skip, so their mutants are unguarded')
            print('\n'.join(skipped))
            return 1
        for name, rel, old, new, test, *tests in MUTANTS:
            target = tests[0] if tests else TESTS
            path = repo / rel
            original = path.read_text()
            if original.count(old) != 1:
                print('STALE', name); bad += 1; continue
            path.write_text(original.replace(old, new))
            try:
                run = subprocess.run([sys.executable, '-m', 'pytest', '-q', '-x', '-p', 'no:cacheprovider',
                                      f'{target}::{test}'], cwd=repo, env={**os.environ, 'PYTHONPATH': str(repo)},
                                     capture_output=True, text=True, timeout=120)
                caught = run.returncode == 1 and f'FAILED {target}::' in run.stdout and 'ERROR collecting' not in run.stdout
                print('CAUGHT' if caught else 'SURVIVED_OR_INVALID', name, run.stdout.strip().splitlines()[-1:])
                bad += not caught
            finally:
                path.write_text(original)
    print(f'{len(MUTANTS)} mutants; {bad} survived, stale, or invalid')
    return int(bool(bad))


if __name__ == '__main__':
    raise SystemExit(main())
