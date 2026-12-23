"""The organ exchange's binding verdict must survive hostile, self-consistent local edits.

Each mutant removes one safeguard of greg/organs.py's verdict, of the DALEOBANKS bridge's narrowing of the Kernel grant
(acceptance E.G7) or of the separate organ observer's reconciliation with each organ's own record (E.G5), and must be caught by its named test in a separate copy
of the repository. Each named test is first run unmutated in that copy: a test that does not pass there (for example
because the organs are missing) cannot catch anything, so it counts as invalid, not caught. The live-exchange test
needs the real organs (CI job 8's environment).
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
T = "tests/unit/test_greg_organ_exchange_verdict.py::"
N = "tests/unit/test_greg_organ_authority_narrowing.py::"
O = "tests/unit/test_greg_organ_observer.py::"
C = "tests/unit/test_greg_organ_correlation.py::"
MUTANTS = [
    ("the engine's verdict is stated uncapped", "greg/organs.py",
     'return binding_verdict(assessment.get("go_no_go"), unresolved, packet.get("evidence", []))',
     'return assessment.get("go_no_go"), ""',
     T + "test_an_engine_go_on_a_packet_with_unevidenced_canonical_fields_is_capped"),
    ("unreadable wire messages leave every field evidenced", "greg/organs.py",
     'unresolved = [f"every field: the Kernel could not read the wire messages ({str(exc)[:160]})"]',
     "unresolved = []",
     T + "test_messages_the_kernel_cannot_read_leave_nothing_evidenced"),
    ("the receipt states the engine's verdict", "greg/organs.py",
     '"verdict": verdict, "verdict_why": why,',
     '"verdict": original.get("go_no_go"), "verdict_why": why,',
     T + "test_live_exchange_states_the_capped_verdict_beside_the_engines"),
    ("a live claim DALEOBANKS makes while disarmed counts as a post", "greg/daleobanks_bridge.py",
     "    posted = live if armed else {}\n", "    posted = live\n",
     N + "test_a_publish_is_live_only_with_the_kernel_grant_and_organ_arming"),
    ("daleobanks.publish runs without a Kernel grant", "greg/daleobanks_bridge.py",
     "    if not ctx.grant_id:\n", "    if False:\n",
     N + "test_a_publish_is_live_only_with_the_kernel_grant_and_organ_arming"),
    ("an organ answer's authority claim travels into the receipt", "greg/daleobanks_bridge.py",
     '            "daleobanks_ledger": result.get("ledger"), "checks": {k: result[k] for k in ("ethics", "critic")},\n'
     '            "authority_created": False}\n',
     '            "daleobanks_ledger": result.get("ledger"), "checks": {k: result[k] for k in ("ethics", "critic")},\n'
     '            **result, "authority_created": False}\n',
     N + "test_an_organ_authority_field_in_the_publish_answer_does_not_travel"),
    ("the observer accepts an organ record naming another grant", "greg/organ_observer.py",
     'if payload.get("greg_mission") != item["mission_id"] or payload.get("greg_grant") != grant:', "if False:",
     O + "test_an_organ_record_naming_another_grant_is_a_contradiction"),
    ("the observer accepts a receipted post the organ never recorded live", "greg/organ_observer.py",
     "if published - live_in_organ:", "if False:",
     O + "test_a_receipted_post_the_organ_never_recorded_live_is_a_contradiction"),
    ("the observer accepts an assessment WealthMachine did not record", "greg/organ_observer.py",
     'if record.get("assessment_digest") != sha256_json(inputs.get("assessment")):', "if False:",
     C + "test_an_organ_record_that_disagrees_with_the_receipt_is_a_contradiction[assessment-is not the one "
         "WealthMachine recorded]"),
    ("the observer ignores a performed assessment no receipt witnesses", "greg/organ_observer.py",
     'if grant not in receipted.get(mission_id, set()) and record.get("outcome") == "assessment_performed":',
     "if False:", C + "test_an_unreceipted_assessment_and_a_claim_never_completed_are_reported"),
    ("the observer accepts a post whose outcome the organ recorded as unknown", "greg/organ_observer.py",
     'if a["state"] == "OUTCOME_UNKNOWN" and a["platform"] in published:', "if False:",
     C + "test_a_post_counted_while_the_organ_recorded_an_unknown_outcome_is_a_contradiction"),
    ("the observer accepts a provider acknowledgment the receipt does not count", "greg/organ_observer.py",
     'if a["state"] == "ACKNOWLEDGED" and a["platform"] not in published and output.get("status") != "ORGAN_CONTRADICTION":',
     "if False:", C + "test_a_provider_acknowledgment_the_receipt_does_not_count_is_a_contradiction"),
    ("the observer reports a live claim the receipt already holds as a contradiction a second time",
     "greg/organ_observer.py",
     'and a["platform"] not in published and output.get("status") != "ORGAN_CONTRADICTION":',
     'and a["platform"] not in published and output.get("status") != "CONTRADICTED":',
     C + "test_a_live_claim_the_receipt_already_holds_as_a_contradiction_is_not_reported_twice"),
    ("the observer accepts an organ content check of other content", "greg/organ_observer.py",
     'if "sha256:" + str(p.get("content_sha256")) != output.get("draft_sha256"):', "if False:",
     C + "test_an_organ_content_check_of_other_content_is_a_contradiction"),
]


def _run(repo: Path, node: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", node],
                          cwd=repo, env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=600)


def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-organ-verdict-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        for name, relative, old, new, node in MUTANTS:
            path = repo / relative
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name); invalid += 1; continue
            base = _run(repo, node)
            if base.returncode != 0 or " passed" not in base.stdout:
                print("INVALID (the test does not pass unmutated)", name, base.stdout[-400:]); invalid += 1; continue
            path.write_text(original.replace(old, new))
            run = _run(repo, node)
            caught = (run.returncode == 1 and f"FAILED {node}" in run.stdout and "ERROR collecting" not in run.stdout)
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
            path.write_text(original)
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
