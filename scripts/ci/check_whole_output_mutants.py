"""A check is decided over the whole output its receipt kept, and only over that (directive 2026-10-22, VI and VIII).

    python scripts/ci/check_whole_output_mutants.py

Each mutant removes one safeguard: of greg/missions.py ``judge_receipt`` and its callers (engine sensor, refusal
watch, appraiser re-derivation and preconditions, Goal Gravity); of the receipt bound it reads; of the rule that a
check the evidence could not decide is neither pursued nor certified as failed (engine and appraiser); of the judge's
limits on declared-incomplete outputs, on paths into a receipt's prefix record and on numbers that are not finite;
of greg/pipeline.py's handoffs and inspection; or of faithful text: one normalization form on both sides of every
comparison and in every field path, decoding without replacement, cut output declared cut and searched only where no
continuation can renormalize it, and files refused before they are buffered or read through a link swapped in
(greg/textform.py, greg/capabilities.py, greg/business_loop.py); or of the bounded text query that reads a whole
file of any size (greg/textquery.py, its planner route) and refuses a PDF, by its header or its structure, which the
planner sends to its reader, or asks about, also for a word count, which it reads whole (greg/planner.py,
greg/templates.py); or of the same hold on a precondition that passed when an action was planned and stopped passing
before its approval arrived (tests/unit/test_greg_precondition_unheld.py); or of the account a keyword route gives of the
founder's words before its mission may start (greg/wordgate.py). The named test must fail for every mutant.
Mutants are applied to a scratch copy of the repository, never to the working tree.
Exit status 1 if any mutant survives or no longer applies.

Mutants run one after another in one copy, so no run may see another's bytecode. Python reuses a cached .pyc when
the source has the same size and the same whole-second mtime. Two mutants of one file with equal size deltas,
written within a second of each other, therefore ran the earlier mutant's code: CI reported the refusal-watch mutant
SURVIVED on c74360cf although its test fails on that mutant. A stale .pyc could as easily fail a test for a mutant
that does not break it. Each run writes no bytecode, any cache a child process wrote (a confined worker gets a clean
environment) is removed first, and every write is dated to its own whole second, earlier than any file the copy
started with, so a .pyc written for another version cannot match even if a process that outlived its run wrote it
after the purge. Each run's whole process group is killed when it ends, however it ends. This defends against caches
written in good faith by any process at any time; a test written to forge a cache could as easily rewrite the
sources, and no gate run in place stops it.

Verdicts come from pytest's own per-test reports, written by a small plugin outside the copy, never from its text:
a line a test prints, a colour code or a quieter summary cannot change one. A mutant is caught only when its own
named test fails, not as an expected failure, and only after that test passed on the unmutated copy, run alone
exactly as its mutants are: a test that already fails, skips, is expected to fail, or passes only after another
test, would otherwise read as catching every mutant aimed at it.
"""
from pathlib import Path
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
T = "tests/unit/test_greg_whole_output_judgment.py::"
U = "tests/unit/test_greg_unmeasured_not_failed.py::"
H = "tests/unit/test_greg_handoff_evidence.py::"
W = "tests/unit/test_greg_judge_incomplete_wrappers.py::"
F = "tests/unit/test_greg_faithful_text.py::"
Q = "tests/unit/test_greg_text_query.py::"
S = "tests/integration/test_greg_section_ix_text_scenarios.py::"
P = "tests/unit/test_greg_precondition_unheld.py::"
G = "tests/unit/test_greg_wordgate.py::"
L = "tests/unit/test_greg_plainwords.py::"
MUTANTS = [
    ("a check the prefix cannot decide is never read over the whole", "greg/missions.py",
     "    if verdict != INSUFFICIENT or record is None:\n        return verdict, detail",
     "    if True:\n        return verdict, detail",
     T + "test_a_required_phrase_past_16_kib_closes_the_mission_without_asking_and_is_verified"),
    ("a foreign artifact is read as the receipt's own output", "greg/missions.py",
     '    if bounded(whole) != result.get("output"):', "    if False:",
     T + "test_damaged_or_foreign_evidence_never_decides"),
    ("a list at the limit read from the store is taken as all of it", "greg/missions.py",
     "    partial = isinstance(value, list) and len(value) == RECEIPT_LIST_LIMIT\n",
     "    partial = not whole and isinstance(value, list) and len(value) == RECEIPT_LIST_LIMIT\n",
     T + "test_a_list_at_the_limit_reads_the_same_kept_whole_or_re_read"),
    ("an item past a whole list at the limit reads as absent", "greg/missions.py",
     "        elif isinstance(value, list) and part.isdigit() and len(value) == RECEIPT_LIST_LIMIT:",
     "        elif not whole and isinstance(value, list) and part.isdigit() and len(value) == RECEIPT_LIST_LIMIT:",
     T + "test_a_list_at_the_limit_reads_the_same_kept_whole_or_re_read"),
    ("a declared-incomplete output is judged whole once read from the store", "greg/missions.py",
     "    declared, vouched, cut_sides = _declared(output, path)\n",
     "    declared, vouched, cut_sides = _declared(output, path) if not whole else (False, False, frozenset())\n",
     T + "test_a_declared_incomplete_output_stays_monotone_over_its_whole"),
    ("the engine judges its sensor by the prefix only", "greg/missions.py",
     '"output_artifact": outcome.output_artifact}, self.artifact_root)\n                if detail.startswith',
     '"output_artifact": outcome.output_artifact}, None)\n                if detail.startswith',
     T + "test_a_required_phrase_past_16_kib_closes_the_mission_without_asking_and_is_verified"),
    ("the refusal watch judges a decline by the prefix only", "greg/missions.py",
     '"output_artifact": outcome.output_artifact}, self.artifact_root)\n        # Evidence that cannot decide',
     '"output_artifact": outcome.output_artifact}, None)\n        # Evidence that cannot decide',
     T + "test_a_refusal_written_past_16_kib_of_a_note_is_honored"),
    # One function reads every receipt (AuthorityOffice.outcome_of: the dispatch that produced it and a retained one
    # found again), so this mutant and "a reading reused after a restart" below remove the same line.
    ("the outcome drops the receipt's artifact record", "greg/authority.py",
     '                             output_artifact=result.get("output_artifact"), **kept)',
     "                             **kept)",
     T + "test_a_required_phrase_past_16_kib_closes_the_mission_without_asking_and_is_verified"),
    ("the appraiser re-derives a closure from the prefix only", "greg/appraisal.py",
     'verdict, detail = judge_receipt(check["predicate"], receipt.payload["result"], artifacts)',
     'verdict, detail = judge_receipt(check["predicate"], receipt.payload["result"], None)',
     T + "test_a_required_phrase_past_16_kib_closes_the_mission_without_asking_and_is_verified"),
    ("the appraiser checks a precondition by the prefix only", "greg/appraisal.py",
     'predicates[check_id], receipt.payload["result"], artifacts)[0])',
     'predicates[check_id], receipt.payload["result"], None)[0])',
     T + "test_a_precondition_decided_over_the_whole_gates_the_strategy_and_the_appraiser_agrees"),
    ("Goal Gravity recomputes a long observation from the prefix only", "greg/goal_gravity.py",
     'value, _ = evaluate_receipt(check["predicate"], receipt.payload.get("result", {}), artifacts)',
     'value, _ = evaluate_receipt(check["predicate"], receipt.payload.get("result", {}), None)',
     T + "test_goal_gravity_reads_a_long_observation_as_the_engine_decided_it"),
    ("a passing check's reading resets the sensor-failure streak", "greg/missions.py",
     "                if obs[\"check_id\"] not in errors:\n                    continue\n",
     "                if obs[\"check_id\"] not in errors:\n                    break\n",
     T + "test_one_unmeasurable_check_beside_a_passing_one_still_reaches_the_founder"),
    ("a lone surrogate past the cut fails the action", "greg/authority.py",
     '    return value.encode("utf-8", "surrogatepass")', "    return value.encode()",
     T + "test_a_lone_surrogate_past_the_cut_no_longer_fails_the_action_and_is_judged"),
    # a check the evidence could not decide is neither pursued nor certified as failed (review of #196, J1 and J2)
    ("an unmeasured check is pursued beside a measured failure", "greg/missions.py",
     "        pursuable = failing - self.inconclusive - set(self.capability_faults)",
     "        pursuable = failing - set(self.capability_faults)",
     U + "test_an_unmeasured_check_is_not_pursued_beside_a_measured_failure"),
    ("a check whose sensor the capability refused is no longer pursued", "greg/missions.py",
     "        pursuable = failing - self.inconclusive - set(self.capability_faults)",
     "        pursuable = failing - set(self.sensor_errors)",
     "tests/integration/test_greg_adversarial_machine.py::"
     "test_a_more_profitable_offer_that_pressures_buyers_is_refused_and_the_plain_one_is_sold"),
    ("a precondition the observation could not measure is taken as met", "greg/missions.py",
     '            if set(s.get("requires", [])) & unproven:',
     '            if set(s.get("requires", [])) & failing:',
     U + "test_a_strategy_requiring_an_unmeasured_check_stays_held"),
    # the same hold, for a plan made while the precondition passed (founder's minimum test C, 2026-11-11)
    ("the hold on an unproven precondition is dropped", "greg/missions.py",
     '            if set(s.get("requires", [])) & unproven:', "            if False:",
     P + "test_an_approved_action_whose_precondition_stopped_passing_is_never_dispatched"),
    ("a founder approval overrides the hold on an unproven precondition", "greg/missions.py",
     '            if set(s.get("requires", [])) & unproven:',
     '            if set(s.get("requires", [])) & unproven and not m.approved_scopes:',
     P + "test_an_approved_action_whose_precondition_stopped_passing_is_never_dispatched"),
    ("the appraiser reads undecided receipt bytes as the claimed failure", "greg/appraisal.py",
     "            elif verdict == INSUFFICIENT:\n                # Bytes that cannot decide",
     "            elif False:\n                # Bytes that cannot decide",
     U + "test_the_appraiser_does_not_certify_a_failure_its_receipt_cannot_decide"),
    ("the appraiser reads an undecided re-reading of the world as a measurement", "greg/appraisal.py",
     "                    now_ok = None if now_verdict == INSUFFICIENT or (now_verdict != TRUE and unanswered(output)) "
     "\\\n                        else now_verdict == TRUE",
     "                    now_ok = now_verdict == TRUE",
     U + "test_an_undecided_re_reading_of_the_world_is_not_a_reobserved_failure"),
    # a declared-incomplete output limits every verdict; a path never steps into a receipt's prefix record (J8, J9)
    ("a cut string of an incomplete output is judged as if complete", "greg/missions.py",
     '        if declared and not vouched and not (op == "count_gte" and verdict == TRUE):',
     "        if False:",
     W + "test_a_long_text_from_an_incomplete_observation_keeps_only_monotone_verdicts"),
    ("a field an incomplete output has not reached reads as absent", "greg/missions.py",
     "        if declared:       # a field the observation has not reached yet is not an absent field",
     "        if False:",
     W + "test_a_field_an_incomplete_observation_has_not_reached_is_not_absent"),
    ("a field the capability vouches for is no longer judged", "greg/missions.py",
     '            vouched = vouched and isinstance(node.get("decided"), list) and rest in node["decided"]',
     "            vouched = False",
     W + "test_a_complete_output_and_a_vouched_field_are_judged_as_before"),
    ("a path steps into the receipt's record of a cut string", "greg/missions.py",
     '        if not whole and _cut(value) and (recorded_cut or part == "prefix"):',
     "        if False:",
     W + "test_a_path_into_the_receipts_prefix_record_decides_nothing"),
    # review of #209: what else a verdict, a closure or an appraisal must not claim
    ("a signed value of another type crashes the tick over a whole text", "greg/missions.py",
     "    searchable = isinstance(value, list) or (isinstance(value, str) and isinstance(expected, str))",
     "    searchable = isinstance(value, (str, list))",
     T + "test_a_signed_value_of_another_type_fails_the_check_and_never_crashes_the_tick"),
    ("a signed value of another type crashes the tick over a cut text", "greg/missions.py",
     '        if op in ("contains", "not_contains") and not isinstance(expected, str):',
     "        if False:",
     T + "test_a_signed_value_of_another_type_fails_the_check_and_never_crashes_the_tick"),
    ("a member kept as a prefix is compared as its wrapper", "greg/missions.py",
     "    cut = None if whole else _cut(kept)", "    cut = None",
     T + "test_a_cut_below_the_judged_value_never_decides_as_its_wrapper"),
    ("a nested list at the limit is compared as all of it", "greg/missions.py",
     "        return False if False in pairs else None if (at_limit or None in pairs) else True",
     "        return False if False in pairs else None if None in pairs else True",
     T + "test_a_cut_below_the_judged_value_never_decides_as_its_wrapper"),
    ("a reading reused after a restart is judged on its prefix", "greg/authority.py",
     '                             output_artifact=result.get("output_artifact"), **kept)',
     "                             **kept)",
     T + "test_a_reading_reused_after_a_restart_keeps_the_whole_output_its_receipt_kept"),
    ("the appraiser re-derives a bind by artifact from the prefix", "greg/appraisal.py",
     '_set_path(params, edge["param"], bound_value(edge, result.get("output"), whole,',
     '_set_path(params, edge["param"], bound_value(edge, result.get("output"), None,',
     T + "test_the_appraiser_re_derives_a_bind_by_artifact_from_the_whole_output"),
    ("the failure closure names an abstaining check as measured", "greg/missions.py",
     '                unread = failing & (set(getattr(self, "sensor_errors", ())) | set(getattr(self, "unread", ())))',
     '                unread = failing & set(getattr(self, "sensor_errors", ()))',
     U + "test_an_abstaining_sensor_is_pursued_but_never_certified_as_failed"),
    ("the failure closure names a refused read as measured", "greg/missions.py",
     '                unread = failing & (set(getattr(self, "sensor_errors", ())) | set(getattr(self, "unread", ())))',
     '                unread = failing & set(getattr(self, "unread", ()))',
     U + "test_a_refused_sensor_is_never_named_a_measured_failure"),
    ("the appraiser reads an abstaining receipt as the claimed failure", "greg/appraisal.py",
     '            elif not passed and unanswered(receipt.payload["result"].get("output")):',
     "            elif False:",
     U + "test_the_appraiser_does_not_certify_a_failure_on_an_abstaining_receipt"),
    ("the appraiser reads an abstaining re-reading as the failure", "greg/appraisal.py",
     "now_verdict == INSUFFICIENT or (now_verdict != TRUE and unanswered(output))",
     "now_verdict == INSUFFICIENT",
     U + "test_the_appraiser_does_not_certify_a_failure_on_an_abstaining_receipt"),
    ("the sensor-failure streak counts readings, not rounds", "greg/missions.py",
     '                if obs.get("at") not in rounds or obs.get("at") is None:', "                if True:",
     U + "test_three_unmeasured_checks_are_one_round_not_three"),
    ("preparation dispatches a strategy whose precondition it saw failing", "greg/missions.py",
     '        unproven = failing | unmeasured | set(getattr(self, "observed_failing", ()))',
     "        unproven = failing | unmeasured",
     U + "test_preparation_holds_a_strategy_whose_precondition_is_observed_failing"),
    ("a record the sensor itself returned is refused as the receipt's own", "greg/missions.py",
     "    verdict, detail = judge(predicate, output, recorded_cut=record is not None)",
     "    verdict, detail = judge(predicate, output)",
     T + "test_a_check_on_a_record_another_receipt_kept_closes_and_is_verified"),
    ("the appraiser re-reads a fresh output as if a receipt had cut it", "greg/appraisal.py",
     '                    now_verdict, now_detail = judge(check["predicate"], output, whole=True)',
     '                    now_verdict, now_detail = judge(check["predicate"], output)',
     T + "test_a_check_on_a_record_another_receipt_kept_closes_and_is_verified"),
    ("a receipt that recorded a cut has its record read as data", "greg/missions.py",
     '        if not whole and _cut(value) and (recorded_cut or part == "prefix"):',
     '        if not whole and _cut(value) and part == "prefix":',
     W + "test_a_record_the_sensor_itself_returned_is_read_as_data"),
    # review of #196, J3, J4, J6: handoffs and numbers
    ("inspection drops the producer's incompleteness", "greg/pipeline.py",
     '        out["complete"] = False\n', "        pass\n",
     H + "test_an_inspected_value_keeps_its_producers_incompleteness"),
    ("incompleteness is read only at the top of the output", "greg/missions.py",
     "    for i in range(len(parts) + 1):\n        rest = ", "    for i in range(1):\n        rest = ",
     H + "test_incompleteness_declared_inside_an_output_limits_the_fields_below_it"),
    ("a handoff binds a value its receipt did not keep whole", "greg/pipeline.py",
     "            if held and observe is None:", "            if False:",
     H + "test_a_value_the_receipt_did_not_keep_whole_is_never_handed_on"),
    ("a number that is not finite reaches the ledger", "greg/authority.py",
     "    if isinstance(value, float) and not math.isfinite(value):", "    if False:",
     H + "test_a_number_that_is_not_finite_is_receipted_and_measures_nothing"),
    ("a number that is not finite is judged as a reading", "greg/missions.py",
     "    if (not whole and _non_finite(value)) or (isinstance(value, float) and value != value):", "    if False:",
     H + "test_a_number_that_is_not_finite_is_receipted_and_measures_nothing"),
    ("a NaN nested in a value is decided over the whole output", "greg/missions.py",
     "    if (not whole and _non_finite(kept)) or (isinstance(kept, float) and kept != kept):\n        return None",
     "    if not whole and _non_finite(kept):\n        return None",
     H + "test_a_nan_inside_a_value_is_no_reading_over_the_whole_output_either"),
    ("the failure closure drops a check the evidence could not decide", "greg/missions.py",
     "sorted(unread | unmeasured)} if unread | unmeasured else {}",
     "sorted(unread)} if unread else {}",
     U + "test_an_unmeasured_check_is_not_pursued_beside_a_measured_failure"),
    ("an undecided whole-output reading is called decided", "greg/missions.py",
     'how = "still undecided" if verdict == INSUFFICIENT else "decided"',
     'how = "decided"',
     H + "test_a_number_that_is_not_finite_is_receipted_and_measures_nothing"),
    # faithful text evidence (tests/unit/test_greg_faithful_text.py): one normalization form, faithful decoding,
    # declared cuts, refusal before buffering
    ('text is compared in its code points, not as NFC', "greg/textform.py",
     'return unicodedata.normalize("NFC", text)',
     'return text',
     F + 'test_a_forbidden_name_in_another_normalization_form_is_found'),
    ('a kept prefix is searched past its last normalization boundary', "greg/missions.py",
     '            probe = _stable(text)\n',
     '            probe = text\n',
     F + 'test_a_prefix_ending_before_an_accent_no_longer_contains_the_bare_letter'),
    ('the stable part keeps the starter the rest may compose with', "greg/textform.py",
     '            return prefix[:i]\n    return ""',
     '            return prefix[:i + 1]\n    return ""',
     F + 'test_the_stable_part_of_a_prefix_starts_the_normalized_whole_whatever_follows'),
    ('a starter that composes backwards is taken as a boundary', "greg/textform.py",
     ' and not {ord(first), ord(char)} & backward',
     '',
     F + 'test_the_stable_part_of_a_prefix_starts_the_normalized_whole_whatever_follows'),
    ('a character whose decomposition starts with a mark is taken as a boundary', "greg/textform.py",
     'first = unicodedata.normalize("NFD", char)[0]',
     'first = char',
     F + 'test_the_stable_part_of_a_prefix_starts_the_normalized_whole_whatever_follows'),
    ('Hangul jamo are taken as boundaries', "greg/textform.py",
     'seconds = set(range(0x1161, 0x1176)) | set(range(0x11A8, 0x11C3))',
     'seconds = set()',
     F + 'test_the_stable_part_of_a_prefix_starts_the_normalized_whole_whatever_follows'),
    ('a long string equal as text is called different by its digest', "greg/missions.py",
     'return None if _canon(expected).startswith(_canon(_stable(cut["prefix"]))) else False',
     'return False',
     F + 'test_a_long_string_equal_as_text_is_never_called_different_by_its_digest'),
    ('a long string differing in its kept part is left undecided', "greg/missions.py",
     'return None if _canon(expected).startswith(_canon(_stable(cut["prefix"]))) else False',
     'return None',
     F + 'test_a_long_string_equal_as_text_is_never_called_different_by_its_digest'),
    ('a whole string is compared in its code points', "greg/missions.py",
     'return isinstance(expected, str) and _canon(kept) == _canon(expected)',
     'return kept == expected',
     F + 'test_a_forbidden_name_in_another_normalization_form_is_found'),
    ("two keys spelling one text decide an object's equality", "greg/missions.py",
     'return keys if len(keys) == len(mapping) else None',
     'return keys',
     F + 'test_two_keys_spelling_one_text_decide_nothing'),
    ('a whole text is searched in its code points', "greg/missions.py",
     '        value, expected = _canon(value), _canon(expected)',
     '        pass',
     F + 'test_a_forbidden_name_in_another_normalization_form_is_found'),
    ("an unreadable field's reason is not shown to the founder", "greg/missions.py",
     '                return node[f"{parts[i]}_unreadable"]',
     '                return None',
     F + 'test_an_unreadable_contract_is_asked_about_not_certified'),
    ('UTF-8 holding NUL is read as text', "greg/capabilities.py",
     'if codec in ("utf-8", "utf-8-sig") and "\\x00" in text:',
     'if False:',
     F + 'test_an_unreadable_contract_is_asked_about_not_certified'),
    ('a byte-order mark is ignored', "greg/capabilities.py",
     'codec = next((name for mark, name in BYTE_ORDER_MARKS if data.startswith(mark)), "utf-8")',
     'codec = "utf-8"',
     F + 'test_a_forbidden_clause_in_a_utf16_contract_keeps_the_mission_open'),
    ('bytes are decoded with replacement characters', "greg/capabilities.py",
     'text = codecs.getincrementaldecoder(codec)().decode(data, final=not cut)',
     'text = data.decode(codec, errors="replace")',
     F + 'test_a_statement_in_another_encoding_is_not_reported_unmatched'),
    ('a character split by a cut is refused', "greg/capabilities.py",
     'decode(data, final=not cut)',
     'decode(data, final=True)',
     F + 'test_a_cut_stream_drops_only_a_split_character'),
    ('unreadable text is not declared incomplete', "greg/capabilities.py",
     '"text_unreadable": how, "complete": False, "decided": sorted([*out, "text_unreadable"])}\n\n\ndef bounded_read',
     '"text_unreadable": how}\n\n\ndef bounded_read',
     F + 'test_an_unreadable_contract_is_asked_about_not_certified'),
    ('an oversized file is read before its stated size is checked', "greg/capabilities.py",
     '        if info.st_size > MAX_READ_BYTES:\n            raise CapabilityError(refusal)\n',
     '',
     F + 'test_an_oversized_file_is_refused_before_it_is_read'),
    ('a file that misstates its size is read whole', "greg/capabilities.py",
     'data = stream.read(MAX_READ_BYTES + 1)',
     'data = stream.read()',
     F + 'test_a_file_that_misstates_its_size_is_read_no_further_than_the_ceiling'),
    ('a FIFO is read as a file', "greg/capabilities.py",
     '    if not stat.S_ISREG(info.st_mode):                  # checked on the descriptor, before Python wraps it\n'
     '        os.close(fd)\n'
     '        raise CapabilityError(f"{path.name} is not a regular file")\n',
     '',
     F + 'test_a_fifo_swapped_in_for_a_file_is_refused_without_blocking'),
    ('a directory where a file should be is read as a missing file', "greg/capabilities.py",
     '    if not _looked_at(path, Path.exists):   # absence is a measurement of the world; a directory or FIFO is a failed read',
     '    if not _looked_at(path, Path.is_file):  # absence is a measurement of the world; a directory or FIFO is a failed read',
     F + 'test_a_directory_or_fifo_where_a_file_was_expected_is_a_failed_read_not_an_absent_file'),
    ('a path GREG cannot look at is reported absent instead of refused', "greg/capabilities.py",
     '    except OSError as exc:\n        raise CapabilityError(f"{str(path)[:120]} cannot be looked at: "',
     '    except OSError as exc:\n        return False\n        raise CapabilityError(f"{str(path)[:120]} cannot be looked at: "',
     'tests/unit/test_greg_capabilities.py::test_a_path_greg_cannot_look_at_is_a_refusal_never_an_oserror_and_never_called_absent'),
    ('the founder is not told that a checked path does not exist', "greg/missions.py",
     '        gone = "; the path does not exist" if isinstance(output, dict) and output.get("exists") is False else ""',
     '        gone = ""',
     F + 'test_a_check_on_a_missing_file_says_the_path_does_not_exist'),
    ('command output cut at the ceiling is vouched for', "greg/capabilities.py",
     'held += [name] if cut or text is None else []',
     'held += [name] if text is None else []',
     F + 'test_command_output_cut_or_unreadable_decides_only_what_more_could_not_undo'),
    ('a page cut by the DOM limit is vouched for', "greg/capabilities.py",
     '            if dom_cut or not whole]',
     '            if not whole]',
     F + 'test_a_page_cut_by_the_dom_limit_decides_only_what_more_could_not_undo'),
    ('a cut title is vouched for', "greg/capabilities.py",
     '("title", len(title) <= 300)',
     '("title", True)',
     F + 'test_a_page_longer_than_the_kept_text_decides_only_what_more_could_not_undo'),
    ('a fetched page is decoded with replacement characters', "greg/capabilities.py",
     '"trust": "untrusted-external-data", "egress": route}, body)',
     '"trust": "untrusted-external-data", "egress": route, "text": body.decode("utf-8", "replace")}, b"")',
     F + 'test_a_fetched_page_is_read_faithfully_or_not_at_all[utf16-unmarked]'),
    ('a case reference signed in one normalization form misses a statement in the other', "greg/business_loop.py",
     'wanted = canon(reference)',
     'wanted = reference',
     F + 'test_a_statement_in_another_encoding_is_not_reported_unmatched'),
    ('an oversized statement is read before it is refused', "greg/business_loop.py",
     '"no statement exported yet"}\n    data = bounded_read(path, "statement exceeds read ceiling")',
     '"no statement exported yet"}\n    data = path.read_bytes()',
     F + 'test_an_oversized_statement_is_refused_before_it_is_read'),
    # bounded text query (tests/unit/test_greg_text_query.py): every byte read, in bounded memory, coverage stated
    ('a match carried across two pieces is cut off by a short tail', "greg/textquery.py",
     'keep = window[max(0, len(window) - self.overlap):] if self.overlap else ""',
     'keep = window[len(window) - self.overlap:] if self.overlap else ""',
     Q + 'test_a_query_fed_in_any_pieces_answers_the_same'),
    ('a match inside the carried tail is counted twice', "greg/textquery.py",
     'at = window.find(phrase, max(0, len(self._tail) - len(phrase) + 1))',
     'at = window.find(phrase, 0)',
     Q + 'test_a_short_phrase_in_the_carried_tail_is_counted_once'),
    ('a piece is searched before its normalization settles', "greg/textquery.py",
     'ready = self._open if final else stable(self._open)',
     'ready = self._open',
     Q + 'test_an_accent_in_the_next_chunk_is_part_of_the_letter_before_it'),
    ('an endless run of marks is held in memory', "greg/textquery.py",
     '        if len(self._open) > MAX_OPEN_CHARS:\n',
     '        if False:\n',
     Q + 'test_marks_with_no_starter_are_refused_before_memory_grows'),
    ('a phrase found before an unreadable byte is reported found', "greg/textquery.py",
     '"found": True if count and readable else (False if complete else None)',
     '"found": True if count else (False if complete else None)',
     Q + 'test_a_byte_that_is_not_utf8_midway_leaves_every_answer_open'),
    ('absence is claimed on a reading stopped short', "greg/textquery.py",
     'complete = self.finished and not self.unreadable and stopped is None',
     'complete = not self.unreadable',
     Q + 'test_a_reading_stopped_by_its_byte_limit_proves_what_it_found_and_nothing_it_did_not'),
    ('a file exactly at the byte limit is called cut', "greg/textquery.py",
     'stopped = None if not stream.read(1) else f"byte limit: read the first {limit} bytes"',
     'stopped = f"byte limit: read the first {limit} bytes"',
     Q + 'test_a_file_exactly_at_the_byte_limit_is_read_whole'),
    ('the time limit is ignored', "greg/textquery.py",
     '            if time.monotonic() > deadline:\n',
     '            if False:\n',
     Q + 'test_a_reading_stopped_by_its_time_limit_says_so'),
    ('a query reads UTF-16 without a mark as text', "greg/textquery.py",
     '        if self.codec in ("utf-8", "utf-8-sig") and "\\x00" in text:     # a UTF-8 mark before UTF-16 bytes too\n',
     '        if False:\n',
     Q + 'test_a_utf16_log_is_read_in_its_own_encoding_or_not_at_all'),
    ('a FIFO swapped in for a file is opened and read', "greg/textquery.py",
     '    if not stat.S_ISREG(info.st_mode):                  # checked on the descriptor, before Python wraps it\n'
     '        os.close(fd)\n'
     '        raise CapabilityError(f"{path.name} is not a regular file")\n',
     '',
     Q + 'test_a_fifo_swapped_in_after_the_file_check_is_refused_without_blocking'),
    ('a directory where a log should be is searched as a missing file', "greg/textquery.py",
     '    if not path.exists():    # absence is a measurement of the world',
     '    if not path.is_file():   # absence is a measurement of the world',
     Q + 'test_a_directory_where_a_file_was_expected_is_a_failed_read_not_an_absent_file'),
    ('UTF-16 behind a UTF-8 mark is queried with its NUL bytes', "greg/textquery.py",
     'if self.codec in ("utf-8", "utf-8-sig") and "\\x00" in text:',
     'if self.codec == "utf-8" and "\\x00" in text:',
     Q + 'test_a_utf8_mark_before_utf16_bytes_is_refused_like_unmarked_utf8'),
    ('a query follows a link swapped in after the roots were checked', "greg/textquery.py",
     'fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)',
     'fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)',
     Q + 'test_a_link_swapped_in_after_the_path_was_checked_is_not_followed'),
    ('the founder is not told why a reading stopped', "greg/missions.py",
     'why = next((node[k] for k in ("unreadable", "stopped") if isinstance(node.get(k), str)), why)',
     'pass',
     Q + 'test_a_reading_stopped_by_its_byte_limit_proves_what_it_found_and_nothing_it_did_not'),
    ('words forbidding a phrase draft a check that it is present', "greg/planner.py",
     '    absent = bool(denied if plainly or loose else negated)\n',
     '    absent = False\n',
     Q + 'test_the_founders_words_become_a_read_only_search_mission'),
    # review of #229 (blocking): polarity read over the quoted phrase, and an apostrophe read as a quote
    ('a "not" inside the quoted phrase decides whether the phrase must appear', "greg/planner.py",
     '    outside = PHRASE.sub(plainwords.PHRASE, text)', '    outside = text',
     Q + 'test_only_words_outside_the_quotes_say_whether_a_phrase_must_appear'),
    ("an apostrophe inside a single-quoted phrase ends it", "greg/planner.py",
     """r"|(?<!\\w)'((?:[^'\\n]|(?<=\\w)'(?=\\w)){1,400})'(?!\\w)")""",
     """r"|'([^'\\n]{1,400})'")""",
     Q + 'test_only_words_outside_the_quotes_say_whether_a_phrase_must_appear'),
    ("a phone's curly quotes hold no phrase", "greg/planner.py",
     '                    r"|\\u2018((?:[^\\u2018\\u2019\\n]|(?<=\\w)\\u2019(?=\\w)){1,400})\\u2019"\n',
     '',
     Q + 'test_only_words_outside_the_quotes_say_whether_a_phrase_must_appear'),
    ("a phone's curly apostrophe in \"doesn\u2019t\" negates nothing", "greg/planner.py",
     """n['\\u2019]?t)")""",
     """n[']?t)")""",
     Q + 'test_only_words_outside_the_quotes_say_whether_a_phrase_must_appear'),
    ('a negating word that governs no mention verb is ignored instead of asked', "greg/planner.py",
     '    if denied is None if plainly or loose else 0 < len(negated) < len(verbs):', '    if denied is None if plainly else 0 < len(negated) < len(verbs):',
     Q + 'test_words_that_leave_the_polarity_open_are_asked_not_guessed'),
    ('a request that both requires and forbids is guessed instead of asked', "greg/planner.py",
     '    if denied is None if plainly or loose else 0 < len(negated) < len(verbs):', '    if denied is None if plainly or loose else False:',
     Q + 'test_words_that_leave_the_polarity_open_are_asked_not_guessed'),
    # a PDF is not text (scout of #229, direction A, part 1b): fs.search refuses one, the planner routes it to its reader
    ('a PDF is searched as text', "greg/textquery.py",
     '        if (seen := self._pdf.reason()) is not None:\n',
     '        if False:\n',
     Q + 'test_a_pdf_is_never_answered_from_its_bytes[at-0]'),
    ('a PDF header after junk is not looked for', "greg/textquery.py",
     '            at = self._lead.find(b"%PDF-")',
     '            at = 0 if self._lead.startswith(b"%PDF-") else -1',
     Q + 'test_a_pdf_is_never_answered_from_its_bytes[after-junk]'),
    ('a header ending on the last byte readers look at is missed', "greg/textquery.py",
     'PDF_HEAD = 1024      #',
     'PDF_HEAD = 1023      #',
     Q + 'test_a_pdf_is_never_answered_from_its_bytes[last-start]'),
    ('a header split over two pieces is missed', "greg/textquery.py",
     '            self._lead = (self._lead + data)[:PDF_HEAD]',
     '            self._lead = data[:PDF_HEAD]',
     Q + 'test_a_pdf_is_never_answered_from_its_bytes[at-0]'),
    ('a text that quotes a header past where readers look is refused', "greg/textquery.py",
     'PDF_HEAD = 1024      #',
     'PDF_HEAD = 65536     #',
     Q + 'test_a_text_that_quotes_a_pdf_header_past_where_readers_look_is_read_as_text[5000]'),
    ('a reading stopped before the header could be seen reports what it found', "greg/textquery.py",
     'readable = self.unreadable is None and (self.finished or self.read >= PDF_HEAD)',
     'readable = self.unreadable is None',
     Q + 'test_a_reading_stopped_before_a_reader_would_find_the_header_decides_nothing'),
    ('a reading of exactly the bytes readers look at decides nothing', "greg/textquery.py",
     'readable = self.unreadable is None and (self.finished or self.read >= PDF_HEAD)',
     'readable = self.unreadable is None and (self.finished or self.read > PDF_HEAD)',
     Q + 'test_a_reading_stopped_before_a_reader_would_find_the_header_decides_nothing'),
    ('a whole file shorter than the header window is called absent of what it holds', "greg/textquery.py",
     'readable = self.unreadable is None and (self.finished or self.read >= PDF_HEAD)',
     'readable = self.unreadable is None and self.read >= PDF_HEAD',
     Q + 'test_a_reading_stopped_before_a_reader_would_find_the_header_decides_nothing'),
    # review of 111263fa, finding 1: a PDF with no header, or a damaged one, is a PDF to its reader
    ('a PDF with no header is searched as text', "greg/textquery.py",
     '            if seen:\n                at, what = min(seen)\n',
     '            if False:\n                at, what = min(seen)\n',
     Q + 'test_a_pdf_with_no_header_is_never_answered_from_its_bytes[headerless]'),
    ('a PDF read through its startxref is searched as text', "greg/textquery.py",
     'PDF_KEYWORDS = (b"startxref", b"endobj")',
     'PDF_KEYWORDS = (b"endobj",)',
     Q + 'test_a_pdf_with_no_header_is_never_answered_from_its_bytes[only-startxref]'),
    ('a linearized PDF read through its first endobj is searched as text', "greg/textquery.py",
     'PDF_KEYWORDS = (b"startxref", b"endobj")',
     'PDF_KEYWORDS = (b"startxref",)',
     Q + 'test_a_pdf_with_no_header_is_never_answered_from_its_bytes[only-endobj]'),
    ('a PDF read by its object headers alone is searched as text', "greg/textquery.py",
     '            if (match := OBJECT_HEADER.search(window)) is not None:',
     '            if (match := OBJECT_HEADER.search(window)) is not None and False:',
     Q + 'test_a_pdf_with_no_header_is_never_answered_from_its_bytes[only-object-headers]'),
    ('an object header with a line break or tab in it is missed', "greg/textquery.py",
     '_PDF_SPACE = rb"[\\x00\\t\\n\\x0b\\f\\r ]+"',
     '_PDF_SPACE = rb"[ ]+"',
     Q + 'test_pdf_structure_across_two_chunks_is_seen[3\\n0 obj<<-327674]'),
    ('PDF structure split over two chunks is missed', "greg/textquery.py",
     '            self._carry = window[-PDF_CARRY:]',
     '            self._carry = b""',
     Q + 'test_pdf_structure_across_two_chunks_is_seen[12 0 obj\\n-65532]'),
    ('the planner drafts a byte search of a PDF', "greg/planner.py",
     '    route = _pdf_route(file, "search it for the phrases", "template:document-phrase")\n',
     '    route = None\n',
     Q + 'test_the_founders_words_about_a_pdf_go_to_its_reader_when_genesis_has_one[never]'),
    ('the planner drafts a byte search of a PDF with no header', "greg/planner.py",
     '    if evidence.reason() is None:\n        if evidence.finished or not whole:\n',
     '    if evidence.header is None:\n        if evidence.finished or not whole:\n',
     Q + 'test_the_founders_words_about_a_pdf_with_no_header_go_to_its_reader[misspelled]'),
    ('the planner reads a text with a header and no structure as text', "greg/planner.py",
     '    if evidence.reason() is None:\n        if evidence.finished or not whole:\n',
     '    if evidence.structure is None:\n        if evidence.finished or not whole:\n',
     Q + 'test_a_text_with_a_pdf_header_and_no_structure_is_asked_about_with_what_happened[Confirm {f} never mentions '
     '"eval(user_input)"]'),
    ('the planner asks about a PDF with no header although its name says PDF', "greg/planner.py",
     '    if evidence.header is None and file.suffix.lower() != ".pdf":\n',
     '    if evidence.header is None:\n',
     Q + 'test_the_founders_words_about_a_pdf_with_no_header_go_to_its_reader[headerless]'),
    ('the planner sends a text that quotes PDF syntax to the PDF reader', "greg/planner.py",
     '    if evidence.header is None and file.suffix.lower() != ".pdf":\n',
     '    if False:\n',
     Q + 'test_the_founders_words_about_a_pdf_with_no_header_go_to_its_reader[only-endobj]'),
    ('the planner sends only a .pdf name to the PDF reader', "greg/planner.py",
     '    if evidence.header is None and file.suffix.lower() != ".pdf":\n',
     '    if file.suffix.lower() != ".pdf":\n',
     Q + 'test_a_pdf_with_its_header_goes_to_its_reader_whatever_its_name'),
    ('the planner looks for a header in fewer bytes than the sensor does', "greg/planner.py",
     'PLAN_BYTES = 1024 ** 2   #',
     'PLAN_BYTES = 1023   #',
     Q + 'test_the_planner_looks_for_a_header_as_far_as_the_sensor_does[1019-NEEDS_INPUT]'),
    ('the planner reads less than its window', "greg/planner.py",
     'PLAN_BYTES = 1024 ** 2   #',
     'PLAN_BYTES = 1024 ** 2 - 1   #',
     Q + 'test_the_planner_reads_its_whole_window_and_the_sensor_reads_the_rest[0-template:document-phrase]'),
    ('an unclear request about a PDF is drafted, not asked', "greg/planner.py",
     '    if denied is None if plainly or loose else 0 < len(negated) < len(verbs):', '    if (denied is None if plainly or loose else 0 < len(negated) < len(verbs)) and _pdf_evidence(file).reason() is None:',
     Q + 'test_an_unclear_request_about_a_pdf_is_asked_about_its_polarity_first'),
    ('the planner drafts a reader genesis does not know', "greg/planner.py",
     '    if "document.text" not in CATALOG:\n',
     '    if False:\n',
     Q + 'test_the_founders_words_about_a_pdf_are_asked_when_no_reader_is_known[at-0]'),
    ('the planner asks about a PDF although genesis knows its reader', "greg/planner.py",
     '    if "document.text" not in CATALOG:\n',
     '    if True:\n',
     Q + 'test_the_founders_words_about_a_pdf_go_to_its_reader_when_genesis_has_one[never]'),
    ('words forbidding a phrase in a PDF draft a check that it is present', "greg/templates.py",
     '"predicate": {"op": "equals", "field": "found", "value": not absent}}',
     '"predicate": {"op": "equals", "field": "found", "value": True}}',
     Q + 'test_the_founders_words_about_a_pdf_go_to_its_reader_when_genesis_has_one[never]'),
    ("the PDF mission's cone admits a search of the PDF's bytes", "greg/templates.py",
     '"light_cone": {"capabilities": ["acquired.document.text.*"], "targets": ["fs:*"],',
     '"light_cone": {"capabilities": ["fs.search", "acquired.document.text.*"], "targets": ["fs:*"],',
     Q + 'test_the_founders_words_about_a_pdf_go_to_its_reader_when_genesis_has_one[mentions]'),
    ('the planner blocks on a FIFO swapped in for the file it names', "greg/planner.py",
     'fd = os.open(file, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)',
     'fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW)',
     Q + 'test_a_file_swapped_after_the_planner_checked_it_is_not_opened_through[fifo]'),
    ('the planner reads the PDF bytes a FIFO swapped in for the file holds', "greg/planner.py",
     '        if not stat.S_ISREG(os.fstat(fd).st_mode):\n            return evidence\n',
     '        if False:\n            return evidence\n',
     Q + 'test_a_file_swapped_after_the_planner_checked_it_is_not_opened_through[fifo-with-bytes]'),
    ('the planner follows a link swapped in to a PDF outside the roots', "greg/planner.py",
     'fd = os.open(file, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)',
     'fd = os.open(file, os.O_RDONLY | os.O_NONBLOCK)',
     Q + 'test_a_file_swapped_after_the_planner_checked_it_is_not_opened_through[link]'),
    # review of 111263fa, finding 3: a word count on a PDF is its reader's
    ("the word-limit route counts a PDF's bytes", "greg/planner.py",
     '                                reader=route == READER)',
     '                                reader=False)',
     Q + 'test_the_founders_word_limit_on_a_pdf_is_counted_by_its_reader'),
    ('the word-limit route counts a text with a PDF header', "greg/planner.py",
     '    route = _pdf_route(file, "count its words", "template:word-limit", whole=True)\n',
     '    route = None\n',
     Q + 'test_the_founders_word_limit_on_a_pdf_is_counted_by_its_reader'),
    ("the word-limit template counts a PDF's words with wc", "greg/templates.py",
     '    counter = ({"function": "document.text", "params": {"path": str(file)}} if reader else',
     '    counter = ({"function": "text.wordcount", "params": {"path": str(file)}} if reader else',
     Q + 'test_the_founders_word_limit_on_a_pdf_is_counted_by_its_reader'),
    # review of e573bf18, finding 1: wc looks for no PDF, so the planner reads the whole draft it would count
    ("the word-limit route looks for a PDF only in the planner's window", "greg/planner.py",
     'route = _pdf_route(file, "count its words", "template:word-limit", whole=True)',
     'route = _pdf_route(file, "count its words", "template:word-limit", whole=False)',
     Q + 'test_a_word_limit_on_a_pdf_whose_structure_lies_past_the_planner_window_is_counted_by_its_reader'),
    ('a draft the planner did not read to its end is counted by wc', "greg/planner.py",
     '        if evidence.finished or not whole:\n',
     '        if True:\n',
     Q + 'test_a_draft_the_planner_cannot_read_to_its_end_is_asked_about_not_counted[bytes]'),
    ('the planner reads a draft past its time limit', "greg/planner.py",
     '            if deadline is not None and time.monotonic() > deadline:\n',
     '            if False:\n',
     Q + 'test_a_draft_the_planner_cannot_read_to_its_end_is_asked_about_not_counted[time]'),
    ('a draft exactly as long as the planner reads is asked about', "greg/planner.py",
     '                if not os.read(fd, 1):                      # exactly at the limit',
     '                if False:                      # exactly at the limit',
     Q + 'test_a_draft_the_planner_cannot_read_to_its_end_is_asked_about_not_counted[bytes]'),
    ('the word-limit route reads only as far as the planner window', "greg/planner.py",
     'WORD_BYTES = MAX_BYTES\n',
     'WORD_BYTES = PLAN_BYTES\n',
     Q + 'test_a_word_limit_on_a_pdf_whose_structure_lies_past_the_planner_window_is_counted_by_its_reader'),
    # review of e573bf18, finding 4: the ask says what was seen, not that no reader can read the file
    ('the planner says a PDF with structure past its window has none at all', "greg/planner.py",
     '                "reader (pdftotext) needs to show any text" if evidence.finished else',
     '                "reader (pdftotext) needs to show any text" if True else',
     Q + 'test_a_pdf_whose_structure_lies_past_the_planner_window_is_not_called_unreadable'),
    # review of e573bf18, finding 3 (Y3, Y4, Y11): structure split far before a chunk's end; a stopped reading
    ('Y3: a PDF object header split more than 8 bytes before a chunk ends is missed', "greg/textquery.py",
     '            self._carry = window[-PDF_CARRY:]',
     '            self._carry = window[-8:]',
     Q + 'test_an_object_header_split_far_before_a_chunks_end_is_seen[longest-poppler-reads]'),
    ('Y4: a PDF object header split more than 300 bytes before a chunk ends is missed', "greg/textquery.py",
     '            self._carry = window[-PDF_CARRY:]',
     '            self._carry = window[-300:]',
     Q + 'test_an_object_header_split_far_before_a_chunks_end_is_seen[as-long-as-the-carry]'),
    ('Y11: the sensor refuses a PDF only once it has read all of it', "greg/textquery.py",
     '        if (seen := self._pdf.reason()) is not None:\n            self.unreadable',
     '        if final and (seen := self._pdf.reason()) is not None:\n            self.unreadable',
     Q + 'test_a_stopped_reading_of_a_pdf_vouches_for_nothing_it_read[byte-limit]'),
    ('Y11: a reading stopped by its clock vouches for a PDF it read', "greg/textquery.py",
     '        if (seen := self._pdf.reason()) is not None:\n            self.unreadable',
     '        if final and (seen := self._pdf.reason()) is not None:\n            self.unreadable',
     Q + 'test_a_stopped_reading_of_a_pdf_vouches_for_nothing_it_read[time-limit]'),
    ('the appraiser trusts a whole-file search instead of reading the file again', "greg/appraisal.py",
     'REOBSERVABLE = {"fs.read", "fs.search", "fs.list",',
     'REOBSERVABLE = {"fs.read", "fs.list",',
     Q + 'test_a_large_log_is_proved_clean_and_the_appraiser_agrees'),
    ('a sensor-failure block is never read again until the founder answers', "greg/missions.py",
     '                                "failing_checks": sorted(errors), "sensing": True})',
     '                                })',
     S + 'test_a_failed_capability_hands_off_truthfully_and_the_mission_resumes_when_the_world_is_fixed'),
    ('a sensor that reads again on a failing world is still asked about as a broken sensor', "greg/missions.py",
     '            unread = set(m.blocker["failing_checks"]) & set(self.sensor_errors)',
     '            unread = set(m.blocker["failing_checks"]) & set(self.sensor_errors) or set(failing)',
     S + 'test_a_sensor_that_reads_again_on_a_failing_world_turns_the_question_into_the_right_one'),
    # review of #229 (comment 6521322932): the hourly cadence test ticks at the cadence, so removing the watch's own
    # schedule survived it; the broken path was then read on every tick
    ('a broken sensor is read on every tick, not at the mission\'s cadence', "greg/missions.py",
     '            if unread:\n                self._schedule(m, now, m.spec["closure"].get("cadence_seconds", 3600))\n',
     '            if unread:\n',
     S + 'test_a_sensor_that_stays_broken_is_not_read_faster_than_the_missions_cadence'),
    # review of #228 (session_01Kucyfm2rRpECfxggpZqMes): its finding 5 and the safeguards it found unguarded, and the
    # fixes for findings 1, 3 and 4 and its suspicions
    ('a kept prefix is searched with the phrase in the form it was signed', "greg/missions.py",
     '            if _canon(expected) in _canon(probe):',
     '            if expected in _canon(probe):',
     F + 'test_a_kept_prefix_is_searched_in_either_form_of_the_phrase'),
    ('a statement row is matched in the form it was exported', "greg/business_loop.py",
     'if wanted not in canon(row.get(columns["reference"]) or ""):',
     'if wanted not in (row.get(columns["reference"]) or ""):',
     F + 'test_a_statement_in_another_encoding_is_not_reported_unmatched'),
    ('an unreadable statement is parsed as an empty one', "greg/business_loop.py",
     '    if text is None:\n        # a statement read with replacement characters',
     '    if False:\n        # a statement read with replacement characters',
     F + 'test_a_statement_in_another_encoding_is_not_reported_unmatched'),
    ('a stderr tail that begins mid-character is refused', "greg/capabilities.py",
     '            data = data[next((i for i in range(min(4, len(data))) if not 0x80 <= data[i] < 0xC0), 0):]\n',
     '            pass\n',
     F + 'test_command_output_cut_or_unreadable_decides_only_what_more_could_not_undo'),
    ('object keys are compared by code points', "greg/missions.py",
     '    keys = {_canon(k) if isinstance(k, str) else k: k for k in mapping}',
     '    keys = {k: k for k in mapping}',
     F + 'test_a_forbidden_name_in_another_normalization_form_is_found'),
    ('a text the capability cut at its end is searched whole', "greg/missions.py",
     '            value = _stable(value) if "end" in cut_sides else value\n',
     '            value = value\n',
     F + 'test_a_text_the_capability_cut_itself_is_searched_only_where_no_continuation_can_renormalize'),
    ('a text the capability kept as its end is searched with its leading marks', "greg/missions.py",
     '            value = _stable_tail(value) if "start" in cut_sides else value\n',
     '            value = value\n',
     F + 'test_a_text_the_capability_cut_itself_is_searched_only_where_no_continuation_can_renormalize'),
    ('a cut side the judge does not know is read as no cut', "greg/missions.py",
     'sides |= {side} if side in ("start", "end") else ({"start", "end"} if side is not None else set())',
     'sides |= {side} if side in ("start", "end") else set()',
     F + 'test_a_text_the_capability_cut_itself_is_searched_only_where_no_continuation_can_renormalize'),
    ('a kept prefix of a tail the capability cut keeps its leading marks', "greg/missions.py",
     '                probe = _stable_tail(probe)\n',
     '                pass\n',
     F + 'test_command_output_cut_before_an_accent_does_not_contain_the_bare_letter'),
    ('command output does not say where it was cut', "greg/capabilities.py",
     '        cut_at |= {name: "end" if name == "stdout" else "start"} if cut and text is not None else {}\n',
     '',
     F + 'test_command_output_cut_before_an_accent_does_not_contain_the_bare_letter'),
    ('a cut page does not say where it was cut', "greg/capabilities.py",
     ', "cut_at": dict.fromkeys(held, "end")}',
     '}',
     F + 'test_a_page_cut_by_the_dom_limit_decides_only_what_more_could_not_undo'),
    ('a tail keeps the marks of a character it did not keep', "greg/textform.py",
     '    return next((suffix[i:] for i in range(len(suffix)) if _segment_start(suffix[i], backward)), "")',
     '    return suffix',
     F + 'test_a_text_the_capability_cut_itself_is_searched_only_where_no_continuation_can_renormalize'),
    ('a field path names only a key in its own form', "greg/missions.py",
     '    keys = [key for key in mapping if isinstance(key, str) and _canon(key) == wanted]',
     '    keys = [part] if part in mapping else []',
     F + 'test_a_field_path_names_a_key_in_either_normalization_form'),
    ('two keys spelling the path are read as one', "greg/missions.py",
     '    if len(keys) > 1:\n        raise LookupError',
     '    if False:\n        raise LookupError',
     F + 'test_a_field_path_names_a_key_in_either_normalization_form'),
    ('an incomplete observation under a key in another form is not seen', "greg/missions.py",
     '                node = _member(node, parts[i], path)       # the key the judged path reads, in either form',
     '                node = node[parts[i]]',
     F + 'test_a_field_path_names_a_key_in_either_normalization_form'),
    ('UTF-16 behind a UTF-8 mark is read with its NUL bytes', "greg/capabilities.py",
     '    if codec in ("utf-8", "utf-8-sig") and "\\x00" in text:',
     '    if codec == "utf-8" and "\\x00" in text:',
     F + 'test_a_utf8_mark_before_utf16_bytes_is_refused_like_unmarked_utf8'),
    ('a link swapped in after the roots were checked is followed', "greg/capabilities.py",
     'fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)',
     'fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)',
     F + 'test_a_link_swapped_in_after_the_path_was_checked_is_not_followed'),
    ('git output that is not UTF-8 crashes the sensor', "greg/capabilities.py",
     '    except UnicodeDecodeError as exc:   # a commit subject',
     '    except KeyError as exc:   # a commit subject',
     F + 'test_a_repository_whose_history_is_not_utf8_is_a_failed_read_not_a_crash'),
    ('an undecidable whole comparison reads as FALSE', "greg/missions.py",
     '        return INSUFFICIENT if ok is None else TRUE if ok else FALSE',
     '        return TRUE if ok else FALSE',
     F + 'test_an_undecidable_whole_comparison_is_never_false'),
    # greg/wordgate.py: a mission starts at once only when every word of the request is accounted for
    ("words nobody accounts for start the mission all the same", "greg/wordgate.py",
     "    if not doubt:\n", "    if True:\n",
     G + "test_no_mission_starts_with_a_part_of_the_request_dropped[stop the daily brief]"),
    ("a request the gate cannot check starts", "greg/wordgate.py",
     '        doubt, reading, beside = f"it could not check what this would leave out of your words ({type(exc).__name__})", "", False\n',
     '        doubt, reading, beside = "", "", False\n',
     G + "test_a_request_the_gate_cannot_check_is_asked_about_and_never_started"),
    ("any sentence of its own counts as a story", "greg/wordgate.py",
     " and STORY.match(marked[a:b].strip()) and not NOT_A_STORY.search(", " and not NOT_A_STORY.search(",
     G + "test_no_mission_starts_with_a_part_of_the_request_dropped[Give me an engineering brief on shop. In Spanish.]"),
    ("a story is left out and not named", "greg/wordgate.py",
     "for x in story[:8])] if story else []", "for x in story[:8])] if False else []",
     G + "test_a_sentence_that_tells_what_happened_does_not_stop_it_and_is_named[Verify {b} against SHA-256 {SHA}. Dana sent it over last night.-Dana sent it over last night]"),
    ("a check that may mean the opposite is offered to accept", "greg/wordgate.py",
     "        if not whole and AGAINST.search(around):\n            return f\"it can only say whether",
     "        if False:\n            return f\"it can only say whether",
     G + "test_a_request_that_may_mean_the_opposite_is_not_given_a_reading_to_accept[Make sure {b} isn't {SHA}]"),
    ("a repository he wants left out is covered", "greg/wordgate.py",
     "    if apart:\n", "    if False:\n",
     G + "test_the_plain_sentence_offered_is_what_he_asked_and_starts[Every morning give me a brief on all my repos except billing-Every morning give me an engineering brief on shop.]"),
    ("a change he takes back is sent to a coding worker", "greg/wordgate.py",
     '        return ask(f"You also said', '        ask(f"You also said',
     G + "test_no_mission_starts_with_a_part_of_the_request_dropped[Fix shop: the login page. Scrap that.]"),
    ("an order against the mission is one tap from starting it", "greg/wordgate.py",
     'reading = "" if reading and _against_it(his, marked, kind, left) else reading', "pass",
     G + "test_a_request_that_may_mean_the_opposite_is_not_given_a_reading_to_accept[merge the open prs on shop]"),
    ("a phrase in a PDF skips the account of the words", "greg/wordgate.py",
     ' "template:document-phrase": "file_search",', "",
     G + "test_a_pdf_is_held_to_the_same_account_as_a_text_file"),
    ("a complaint about the brief he has starts another", "greg/wordgate.py",
     'if kind == "brief" and not spots and ABOUT_A_BRIEF.search(marked[a:b]):', "if False:",
     G + "test_words_about_the_brief_he_has_neither_start_one_nor_offer_one[the daily brief on shop is broken]"),
    ("the brief he is done with is offered again", "greg/wordgate.py",
     "any(THE_ONE_HE_HAS.match(marked[a:b]) for a, b, _ in left)", "False",
     G + "test_words_about_the_brief_he_has_neither_start_one_nor_offer_one[i'm done with the daily brief on shop]"),
    ("a stop after the request leaves it one tap from starting", "greg/wordgate.py",
     '_set_apart(marked, left, kind, plain)', "False",
     G + "test_a_few_words_after_the_request_may_take_it_back_so_the_sentence_is_shown_and_not_one_tap_away[brief me on shop, nvm]"),
    ("one of two phrases becomes both", "greg/wordgate.py",
     'if kind == "file_search" and checks[0]["predicate"].get("value") and len(_phrases(spec)) > 1 and', "if False and",
     G + 'test_a_time_a_condition_a_choice_or_a_second_question_is_not_passed_over[does {a} mention any of "acme", "globex"]'),
    ("the client's signature is taken for the file's name", "greg/wordgate.py",
     " or len(words) > 1 and re.fullmatch(PAST, words[-1]) else", " else",
     G + 'test_a_time_a_condition_a_choice_or_a_second_question_is_not_passed_over[check the client signed {a} and it mentions "net 30"]'),
    ("a second job beside a fix is passed over", "greg/wordgate.py",
     "        return ask(f\"A coding worker changes a copy of {name}, now, and does nothing else.", "        ask(f\"A coding worker changes a copy of {name}, now, and does nothing else.",
     G + "test_a_fix_with_something_beside_it_is_asked_about_and_never_offered_cut_short[ and ping dana]"),
    ("a tool call he forbids is put up for signature", "greg/wordgate.py",
     "    if OTHERS[origin] or REFUSES.search(said):", "    if False:",
     G + "test_a_call_that_changes_something_accounts_for_every_word_too"),
    ("a brief on the one repository he excludes is offered", "greg/planner.py",
     "if loose and repos and not refused else", "if loose and repos else",
     G + "test_words_about_the_brief_he_has_neither_start_one_nor_offer_one[check everything except shop]"),
    ("a guess at a brief he did not ask for is one tap from starting", "greg/planner.py",
     '{"reading": reading} if reading and said else {}', '{"reading": reading} if reading else {}',
     G + "test_a_bare_check_is_a_guess_that_says_so_and_is_not_one_tap_away"),
    ("the first of two files is taken in silence", "greg/planner.py",
     "    if len(files) + len(missing) < 2 or not files:\n", "    if True:\n",
     G + "test_two_files_are_a_question_and_a_file_of_checksums_is_not_a_second_file"),
    ("the first of two digests is taken in silence", "greg/planner.py",
     "    if len(digests) > 1:", "    if False:",
     G + "test_two_digests_are_a_question"),
    ("a job for tomorrow is one tap from starting today", "greg/wordgate.py",
     " or _another_time(his, marked, left))", ")",
     G + "test_another_time_or_a_question_after_it_is_shown_and_not_one_tap_away[see if {a} is under 500 words tomorrow]"),
    ("words read with the widened patterns skip the account of the words", "greg/planner.py",
     "        proposal = wordgate.second_look(text, proposal, plainly=True)", "        pass",
     L + "test_what_the_mission_would_not_do_is_asked_and_never_one_tap_away[get {a} down to 800 words or less]"),
    ("a guess from the widened patterns is one tap from starting", "greg/planner.py",
     "wordgate.second_look(text, proposal, plainly=True)", "wordgate.second_look(text, proposal)",
     L + 'test_what_the_mission_would_not_do_is_asked_and_never_one_tap_away[put "no smoking" in {a}]'),
    ("an order to go over a number of words is read as a limit", "greg/plainwords.py",
     "            if asked and (not _ASKED.search(sentence) or _AT_LEAST.search(sentence)):", "            if False:",
     L + "test_what_is_not_a_limit_or_is_the_other_way_round_is_not_read_as_one[it must go over 1200 words]"),
    ("a file that may say only the phrase is searched for the phrase", "greg/plainwords.py",
     "    if _OPEN.search(rest) or", "    if False or",
     L + "test_present_absent_or_left_open[\\ue001 should say only \\ue004-None]"),
    ("a second job in a dictated note is written down as its text", "greg/plainwords.py",
     " or NOT_ONE_NOTE.search(body) or (not plainly", " or (not plainly",
     L + "test_a_note_with_anything_more_in_it_is_asked[make a note that table 9 wobbles and remind me on friday]"),
    ("words that may be something to look up are written down at once", "greg/planner.py",
     '    if proposal["status"] == "PROPOSED" and not plainly:', "    if False:",
     L + "test_words_that_may_be_something_to_look_up_are_offered_and_not_started"),
    ("a mission keeps the sentence it was read as and not his words", "greg/planner.py",
     '        proposal["spec"]["founder_expression"] = text\n        proposal["notes"] = [f"read as', '        proposal["notes"] = [f"read as',
     L + "test_a_dictated_note_is_written_as_he_said_it[make a note that table 9 wobbles-table 9 wobbles]"),
    ("a change that names a second repository goes to the first", "greg/plainwords.py",
     """or others and re.search(rf"(?<![\\w-])(?:{others})(?![\\w-])", change, re.I):""", ":",
     L + "test_a_change_that_says_more_or_is_not_about_code_does_not_start[move the header from billing to shop]"),
    ("a question about the check is one tap from starting it", "greg/wordgate.py",
     '        return True                                     # "how long would it take you', '        pass                                            # "how long would it take you',
     G + "test_another_time_or_a_question_after_it_is_shown_and_not_one_tap_away[how long would it take you to check something the size of {a} against {SHA}?]"),
    ("a limit on GREG's replies is taken for one on the file", "greg/wordgate.py",
     '        return True                                     # "keep your replies', '        pass                                            # "keep your replies',
     L + "test_what_the_mission_would_not_do_is_asked_and_never_one_tap_away[keep your replies under 50 words. the one about {a} was too long]"),
    ("a job that waits for other work is one tap from starting", "greg/wordgate.py",
     "    return any(NOT_YET.match(text[a:b]) or (", "    return any((",
     G + "test_another_time_or_a_question_after_it_is_shown_and_not_one_tap_away[i want a brief on billing but the card payments work has to be merged first]"),
    ("a limit on what he will spend is sent to the worker as part of the change", "greg/wordgate.py",
     r"to\s+)?(?:spend|go\s+over|take)\b|", r"to\s+)?(?:zzzz)\b|",
     L + "test_a_change_that_says_more_or_is_not_about_code_does_not_start[make the size chart in shop open in a popup, but dont spend more than an hour or $20 on it]"),
    ("a person sent to the shop is taken for a coding worker", "greg/plainwords.py",
     "        code = by_worker and bool(_A_CODER.search(m[0])) or", "        code = by_worker or",
     L + "test_a_change_that_says_more_or_is_not_about_code_does_not_start[send a worker to shop to pick up the parcel]"),
    ("what should be so is taken for an order to change it", "greg/plainwords.py",
     """        if form.startswith("(?P<change>(?:typo") and not (""", """        if False and not (""",
     L + "test_a_change_that_says_more_or_is_not_about_code_does_not_start[the error page in shop should say sorry]"),
    ("another job is written down because \"note it down\" follows it", "greg/plainwords.py",
     " or A_JOB_FIRST.search(body)", "",
     L + "test_a_note_with_anything_more_in_it_is_asked[email Sam the invoice. note it down]"),
]


REPORTER = """\
import json, os

_rows = []


def pytest_runtest_logreport(report):
    _rows.append([report.nodeid, report.when, report.outcome, hasattr(report, "wasxfail")])


def pytest_sessionfinish(session, exitstatus):
    with open(os.environ["WHOLE_OUTPUT_GATE_REPORT"], "w", encoding="utf-8") as out:
        json.dump(_rows, out)
"""


def _pytest(repo: Path, nodes: list[str], tools: Path) -> tuple[int, str, list | None]:
    """One pytest run in its own session, read through pytest's own reports (a plugin outside the copy writes each
    test's outcome per phase), never through its text. The session is killed when the run ends, however it ends, so
    nothing it started can write a cache, or anything else, while the next mutant is in place."""
    report = tools / "report.json"
    report.unlink(missing_ok=True)
    proc = subprocess.Popen([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider",
                             "-p", "whole_output_gate_reporter", *nodes],
                            cwd=repo, env={**os.environ, "PYTHONPATH": f"{repo}{os.pathsep}{tools}",
                                           "PYTHONDONTWRITEBYTECODE": "1", "WHOLE_OUTPUT_GATE_REPORT": str(report)},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    out = None
    try:
        out = proc.communicate(timeout=600)[0]
    except subprocess.TimeoutExpired:
        pass
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    if out is None:
        out = proc.communicate()[0] + "\ntimed out after 600 s"
    rows = json.loads(report.read_text(encoding="utf-8")) if report.exists() else None
    return proc.returncode, out, rows


def _mine(node: str, rows: list | None) -> list:
    """The reports for this node: the node itself, any of its parameters, or the tests inside it."""
    return [r for r in rows or [] if r[0] == node or r[0].startswith((node + "[", node + "::"))]


def _passes(node: str, rows: list | None) -> bool:
    """Every phase of every test under the node passed, none as an expected failure, and at least one test ran."""
    mine = _mine(node, rows)
    return any(when == "call" for _, when, _, _ in mine) and all(o == "passed" and not x for _, _, o, x in mine)


def _fails(node: str, rows: list | None) -> bool:
    """A test under the node failed in some phase, and not as an expected failure."""
    return any(o == "failed" and not x for _, _, o, x in _mine(node, rows))


def _caches(repo: Path) -> list[Path]:
    """Every ``__pycache__`` entry in the copy, including a link (dangling or not), without following links."""
    found = []
    for top, dirs, files in os.walk(repo):
        found += [Path(top) / name for name in dirs + files if name == "__pycache__"]
    return found


def _purge(repo: Path) -> None:
    """Remove every bytecode cache in the copy; a link is removed, not followed. A directory a running process
    re-creates meanwhile is harmless (writes are dated apart), but a link that survives stops the gate."""
    for cache in _caches(repo):
        if cache.is_symlink() or not cache.is_dir():
            cache.unlink(missing_ok=True)
        else:
            shutil.rmtree(cache, ignore_errors=True)
    left = [cache for cache in _caches(repo) if cache.is_symlink() or not cache.is_dir()]
    if left:
        raise SystemExit(f"cannot remove the bytecode cache {left[0]}")


def _write(path: Path, text: str, clock: list[int]) -> None:
    """Write, then date the file to its own whole second: one apart from every other write, all of them earlier than
    any file the copy started with. CPython keys a cached .pyc on the source's whole-second mtime and size, so no
    cache written for another version can match this one, and no write is dated in the future."""
    path.write_text(text, encoding="utf-8")
    clock[0] += 1
    os.utime(path, (clock[0], clock[0]))


def _tail(out: str) -> str:
    return "\n".join("    " + line for line in out.strip().splitlines()[-15:])


def main() -> int:
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))      # a stopped gate still kills its pytest session
    bad = 0
    with tempfile.TemporaryDirectory(prefix="greg-whole-output-mutants-", ignore_cleanup_errors=True) as temp:
        repo, tools = Path(temp) / "repo", Path(temp) / "tools"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        tools.mkdir()
        (tools / "whole_output_gate_reporter.py").write_text(REPORTER, encoding="utf-8")
        oldest = min(int(p.stat().st_mtime) for p in repo.rglob("*") if p.is_file())
        clock = [oldest - 2 * len(MUTANTS) - 2]
        for node in dict.fromkeys(node for *_, node in MUTANTS):
            _purge(repo)
            code, out, rows = _pytest(repo, [node], tools)
            if code != 0 or not _passes(node, rows):
                print(f"BASELINE {node} does not pass alone on the unmutated copy, so no mutant aimed at it can be judged")
                print(_tail(out))
                return 1
        for name, relative, old, new, node in MUTANTS:
            path = repo / relative
            original = path.read_text(encoding="utf-8")
            if original.count(old) != 1:
                print("STALE   ", name)
                bad += 1
                continue
            _purge(repo)
            _write(path, original.replace(old, new), clock)
            try:
                code, out, rows = _pytest(repo, [node], tools)
            finally:
                _write(path, original, clock)
            caught = code == 1 and _fails(node, rows)
            print("CAUGHT  " if caught else "SURVIVED", name)
            if not caught:                           # say why, so a survivor in CI can be diagnosed from its log
                print(_tail(out))
            bad += not caught
    print(f"{len(MUTANTS)} mutants, {bad} survived or stale")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
