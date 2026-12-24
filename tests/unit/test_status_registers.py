"""Directive asks S1.A2 and S56.A1 (WU-13): one ladder for every machine-readable status claim, none above its evidence.

``acceptance/registers.py`` maps each status vocabulary onto the acceptance ladder and holds each claim to what it
cites. The first tests run it on this repository. The rest plant one defect each in a small tree and require the
finding, so a guard that stops looking fails here (``scripts/ci/check_status_register_mutants.py`` removes each
safeguard and expects that).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from acceptance import __main__ as cli
from acceptance import LADDER, MANIFEST, TEST_TIERS, load, registers

ROOT = Path(__file__).resolve().parents[2]
KEPT = 16                       # acceptance/status-exceptions.json. Shrink-only: lower it when one closes, never raise it
PATH, SPEC = "greg/path.json", "acceptance/missions.json"
UNIT = "tests/unit/test_small.py::test_one"


@pytest.fixture(scope="module")
def repository():
    return registers.audit()


def tree(tmp_path, files: dict) -> Path:
    for name, content in {"tests/unit/test_small.py": "def test_one():\n    pass\n", "greg/code.py": "X = 1\n",
                          "docs/note.md": "# A note\n", "docs/evidence/run/README.md": "ran\n", **files}.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if isinstance(content, str) else json.dumps(content))
    return tmp_path


def horizon(reality, refs=None, **more):
    return {"horizons": [{"id": "h", "current_reality": reality, **({"evidence_refs": refs} if refs else {}), **more}]}


def findings(tmp_path, files, **kwargs):
    return registers.audit(tree(tmp_path, files), registry=kwargs.pop("registry", {}), **kwargs)["findings"]


def kinds(tmp_path, files, **kwargs):
    return [f["kind"] for f in findings(tmp_path, files, **kwargs)]


# -- this repository ----------------------------------------------------------------------------------------------------

def test_no_status_claim_in_this_repository_is_above_what_it_cites(repository):
    assert registers.problems(result=repository) == []


def test_the_exceptions_only_shrink_and_each_says_why():
    kept = registers.exceptions()
    assert len(kept) <= KEPT, "a new inflated, uncited or unmapped claim is corrected, not listed"
    assert all(set(k) == {"file", "pointer", "kind", "value", "reason"} and len(k["reason"]) > 40
               and k["kind"] in registers.KINDS for k in kept)


def test_the_audit_reads_the_registers_the_ask_names(repository):
    seen = {c.file for c in repository["claims"]}
    assert {"foundry/completion.yaml", PATH, SPEC, "acceptance/completion-contract.json",
            "acceptance/directive-sections.json", "organs/kernel.manifest.yaml",
            "docs/collaboration/requirements-greg-seed-genome-20261001.json",
            "docs/collaboration/MIND-COVERAGE-2026-10-21.json"} <= seen
    assert len(repository["claims"]) > 1500
    assert all(c.level in LADDER and c.strongest in LADDER for c in repository["claims"])


def test_every_file_left_out_exists_and_every_register_matches_a_file():
    assert [f for f in registers.DATED if not (ROOT / f).is_file()] == []
    files = registers._files(ROOT)
    assert [r.files for r in registers.REGISTERS if not any(registers._glob(r.files).match(f) for f in files)] == []


# -- (a) above its evidence ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("reality,refs,ceiling", [
    ("INTEGRATION-TESTED", None, "DESIGNED"),                       # cites nothing
    ("INTEGRATION-TESTED", ["docs/note.md"], "DESIGNED"),           # prose
    ("INTEGRATION-TESTED", ["greg/code.py"], "INTEGRATED"),         # code that no cited test ran
    ("REBOOT-VERIFIED", [UNIT], "SANDBOX_VERIFIED"),                # an in-process test
    ("FOUNDER-USED", ["docs/evidence/run/README.md"], TEST_TIERS[-1]),
    ("IMPLEMENTED and later EXTERNALLY-VERIFIED", [UNIT], "SANDBOX_VERIFIED"),
])
def test_a_claim_above_what_it_cites_is_refused(tmp_path, reality, refs, ceiling):
    root = tree(tmp_path, {PATH: horizon(reality, refs)})
    result = registers.audit(root, registry={})
    [finding] = result["findings"]
    assert finding["kind"] == "ABOVE_EVIDENCE" and f"at most {ceiling}" in finding["detail"]
    [claim] = result["claims"]
    assert (claim.ceiling, claim.strongest) == (ceiling, ceiling)
    assert registers.problems(kept=[], result=result)


@pytest.mark.parametrize("reality,refs,level", [
    ("INTEGRATION-TESTED", [UNIT], "SANDBOX_VERIFIED"),
    ("IMPLEMENTED; not FOUNDER-USED", ["greg/code.py"], "IMPLEMENTED"),
    ("PARTIAL (one interface)", ["greg/code.py"], "IMPLEMENTED"),
    ("LOCAL-REAL", ["docs/evidence/run/README.md"], "BODY_VERIFIED"),
    ("PROPOSED", None, "INTENDED"),
])
def test_a_claim_its_evidence_can_establish_is_read_at_its_own_level(tmp_path, reality, refs, level):
    result = registers.audit(tree(tmp_path, {PATH: horizon(reality, refs)}), registry={})
    assert result["findings"] == []
    assert [c.strongest for c in result["claims"]] == [level]


def test_only_a_test_that_starts_a_body_process_establishes_body_verified():
    registry = {e["file"]: e["starts"] for e in load(MANIFEST)["body_process_tests"]}
    process = "tests/integration/test_greg_body_midflight_kill.py"
    assert process in registry
    assert registers.establishes(process, registry=registry) == "BODY_VERIFIED"
    assert registers.establishes(process, registry={}) == "SANDBOX_VERIFIED"
    assert registers.establishes("tests/unit/test_greg_models.py", registry=registry) == "SANDBOX_VERIFIED"


def test_a_level_no_test_can_establish_needs_a_record_even_where_the_register_cites_none(tmp_path):
    record = {"evidence": [{"claim": "CI passed", "claimed_tier": "real_external_effect"}]}
    assert kinds(tmp_path, {"docs/x/deliberation-x.json": record}) == ["ABOVE_EVIDENCE"]


def test_foundry_and_path_statuses_are_held_to_their_own_evidence_fields(tmp_path):
    assert kinds(tmp_path / "a", {"foundry/completion.yaml": [{"id": 1, "state": "COMPLETE", "implementation":
                                                               ["greg/code.py"]}]}) == ["ABOVE_EVIDENCE"]
    assert kinds(tmp_path / "b", {"foundry/completion.yaml": [{"id": 1, "state": "COMPLETE", "tests": [UNIT]}]}) == []
    node = {"nodes": [{"id": "N", "evidence_status": "verified_by_execution", "evidence_refs": ["docs/note.md"]}]}
    assert kinds(tmp_path / "c", {PATH: node}) == ["ABOVE_EVIDENCE"]


@pytest.mark.parametrize("basis,expected", [
    ({"evidence_index": "docs/evidence/run/README.md"}, []),
    ({"trace": "docs/evidence/run/README.md", "prior": "docs/note.md"}, []),
    ({"prior": "docs/note.md"}, ["ABOVE_EVIDENCE"]),                        # the earlier record alone is prose
    ({"trace": "docs/evidence/gone.json"}, ["MISSING_EVIDENCE", "ABOVE_EVIDENCE"]),
    ({}, ["ABOVE_EVIDENCE"]),
])
def test_a_carried_forward_coverage_record_rests_on_the_index_or_trace_it_names_once(tmp_path, basis, expected):
    record = {**basis, "layers": {"3": {"items": [{"id": "L3.con.csp", "status": "EXERCISED"}]}}}
    assert kinds(tmp_path, {"docs/collaboration/MIND-COVERAGE-2026-12-23.json": record}) == expected


def test_a_mission_or_contract_reference_is_worth_the_tests_it_cites(tmp_path):
    files = {SPEC: {"missions": [{"id": "A", "requirements": [{"id": "R1", "tests": [UNIT]}]}]},
             "acceptance/completion-contract.json": {"functions": [{"id": "F", "evidence": ["A.R1"]}]}}
    ask = {"sections": [{"asks": [{"tier": "BODY_VERIFIED", "evidence": ["mission:A.R1", "contract:F"]}]}]}
    [finding] = findings(tmp_path, {**files, "acceptance/directive-sections.json": ask})
    assert finding["kind"] == "ABOVE_EVIDENCE" and "SANDBOX_VERIFIED" in finding["detail"]
    ask["sections"][0]["asks"][0].update(tier="SANDBOX_VERIFIED", evidence=["mission:A.R9"])
    assert "MISSING_EVIDENCE" in kinds(tmp_path, {**files, "acceptance/directive-sections.json": ask})


# -- (b) evidence that is not there ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("ref", [
    "greg/gone.py", "tests/unit/test_small.py::test_gone", "greg/code.py::gone", "greg/code.py:9", "tests/unit/test_z*.py",
    "docs/note.md#no-such-heading", "docs/data.json#/a/9", "../outside.py", "/etc/hostname",
])
def test_a_cited_reference_that_is_not_there_is_refused(tmp_path, ref):
    files = {"docs/data.json": {"a": [1]}, PATH: horizon("IMPLEMENTED", [ref, "greg/code.py"])}
    assert kinds(tmp_path, files) == ["MISSING_EVIDENCE"]


@pytest.mark.parametrize("ref", [
    "greg/code.py", "greg/code.py:1", UNIT, "tests/unit/test_s*.py", "docs/note.md#a-note", "docs/data.json#/a/0",
    "DALEOBANKS:services/x.py", "git:0067be6:greg/x.py:3", "greg/code.py (the constant)",
])
def test_a_reference_that_resolves_or_is_elsewhere_is_not_a_finding(tmp_path, ref):
    files = {"docs/data.json": {"a": [1]}, PATH: horizon("IMPLEMENTED", [ref, "greg/code.py"])}
    assert kinds(tmp_path, files) == []


def test_a_file_in_another_repository_shows_no_more_than_that_code_is_named_there(tmp_path):
    assert kinds(tmp_path, {PATH: horizon("INTEGRATION-TESTED", ["DALEOBANKS:tests/test_x.py"])}) == ["ABOVE_EVIDENCE"]


def test_missing_evidence_is_refused_on_a_status_that_states_no_level_too(tmp_path):
    record = {"state": "active", "implementation_refs": ["greg/gone.py"]}
    assert kinds(tmp_path, {"docs/intent/INTENT-X.json": record}) == ["MISSING_EVIDENCE"]


# -- (c) a status nothing maps --------------------------------------------------------------------------------------------

def test_a_new_status_value_is_refused(tmp_path):
    row = [{"id": 1, "state": "MOSTLY_DONE", "tests": [UNIT]}]
    assert kinds(tmp_path, {"foundry/completion.yaml": row}) == ["UNMAPPED_VALUE"]


@pytest.mark.parametrize("file,record", [
    (PATH, horizon("IMPLEMENTED", ["greg/code.py"], maturity="SUPERB")),          # a new field in a known file
    ("docs/new-register.json", {"rows": [{"overallStatus": "COMPLETE"}]}),        # a new file, camelCase
    ("greg/registry.yaml", {"rows": [{"readiness_level": "READY"}]}),             # outside docs/ too
])
def test_a_new_status_field_is_refused_until_it_is_registered(tmp_path, file, record):
    assert kinds(tmp_path, {file: record}) == ["UNREGISTERED_FIELD"]


def test_a_status_file_nothing_can_read_is_refused(tmp_path):
    assert kinds(tmp_path, {"docs/broken.json": "{"}) == ["UNREGISTERED_FIELD"]


@pytest.mark.parametrize("reality", ["works well", "not FOUNDER-USED", "the quorum exists"])
def test_prose_that_names_no_level_is_refused(tmp_path, reality):
    assert kinds(tmp_path, {PATH: horizon(reality, ["greg/code.py"])}) == ["NAMES_NO_LEVEL"]


def test_recorded_run_output_is_not_read_as_a_claim(tmp_path):
    assert kinds(tmp_path, {"docs/evidence/run/r.json": {"status": "OPTIMAL"}, "verifier/runs/r.json": {"state": "x"}}) == []
    assert not registers.is_run_output("docs/evidence.json") and not registers.is_run_output("greg/path.json")


# -- the crosswalk and the exceptions --------------------------------------------------------------------------------------

def test_the_crosswalk_is_total_over_the_enumerations_code_and_records_hold(monkeypatch):
    assert registers.vocabulary_problems() == []
    import foundry.completion
    monkeypatch.setattr(foundry.completion, "STATES", (*foundry.completion.STATES, "ALMOST"))
    [problem] = registers.vocabulary_problems()
    assert "'ALMOST', which the crosswalk does not map" in problem


def test_a_vocabulary_may_not_name_a_rung_the_ladder_does_not_have_or_a_value_its_source_dropped():
    bad = {"v": registers.Vocabulary({"COMPLETE": "PERFECT", "PARTIAL": None, "OUTSTANDING": None, "OLD": None},
                                     "foundry.completion:STATES")}
    first, second = registers.vocabulary_problems(bad)
    assert "'PERFECT', not a rung" in first and "'OLD' is not in" in second


def test_an_exception_excuses_one_wording_at_one_place_and_a_stale_one_fails(tmp_path):
    root = tree(tmp_path, {PATH: horizon("works well")})
    result = registers.audit(root, registry={})
    [f] = result["findings"]
    kept = [{**{k: f[k] for k in ("file", "pointer", "kind", "value")}, "reason": "known"}]
    assert registers.problems(kept=kept, result=result) == []
    (root / PATH).write_text(json.dumps(horizon("works superbly")))
    again = registers.problems(kept=kept, result=registers.audit(root, registry={}))
    assert len(again) == 2 and again[0].startswith("NAMES_NO_LEVEL") and again[1].startswith("stale exception")


# -- the command ------------------------------------------------------------------------------------------------------------

def test_the_view_prints_every_claim_and_check_and_claims_fail_on_a_finding(repository, monkeypatch, capsys):
    monkeypatch.setattr(registers, "audit", lambda *a, **k: repository)
    assert cli.main(["claims"]) == 0
    out = capsys.readouterr().out
    assert f"{len(repository['claims'])} claims in " in out and sum(line.startswith("  ") for line in out.splitlines()) \
        >= len(repository["claims"])
    assert "[states UNIT_VERIFIED: above its evidence]" in out
    bad = {"kind": "ABOVE_EVIDENCE", "file": "x.json", "pointer": "/s", "value": "COMPLETE", "detail": "d"}
    monkeypatch.setattr(registers, "audit", lambda *a, **k: {**repository, "findings": [*repository["findings"], bad]})
    assert cli.main(["claims"]) == 1
    assert cli.main(["check"]) == 2
    assert "ABOVE_EVIDENCE x.json#/s" in capsys.readouterr().out


def test_the_crosswalk_prints_every_mapped_value(capsys):
    assert cli.main(["claims", "--crosswalk"]) == 0
    out = capsys.readouterr().out
    for word in ("verified_by_execution", "OUTSTANDING", "FOUNDER-TIER", "ADMITTED", "QUARANTINED"):
        assert word in out
