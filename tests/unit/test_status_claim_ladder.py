"""One ladder over every typed status claim, each refused above what its own record cites (directive 2026-10-28
sections 1 and 56).

``greg.path`` evidence_status, ``foundry.completion`` states, the acceptance contract's words, the directive map's tiers
and ``greg.metrics`` closure levels are status words, not labels, so the reality-claim guard's reader could not see
them: "verified_by_execution" over a design note passed. Claims here are copies of the repository's own records with one
field inflated.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import yaml

from acceptance import LADDER, claims as rc, rank
from acceptance.directive import ask_nodes
from foundry.completion import STATES
from greg import metrics
from greg.path import EVIDENCE_STATUS

ROOT = rc.ROOT


@pytest.fixture(scope="module")
def tree() -> list:
    return rc.status_claims()


def put(root: Path, relative: str, text: str = "") -> None:
    (root / relative).parent.mkdir(parents=True, exist_ok=True)
    (root / relative).write_text(text)


def node(**over) -> dict:
    return {"nodes": [{"id": "N1", "evidence_status": "unresolved", "evidence_refs": [], **over}]}


def scan(tmp_path: Path, relative: str, data) -> dict:
    put(tmp_path, "docs/design.md", "a plan")
    put(tmp_path, "tests/unit/test_x.py", "def test_x():\n    pass\n")
    put(tmp_path, "greg/thing.py", "x = 1\n")
    put(tmp_path, "verifier/runs/r.json", "{}")
    put(tmp_path, relative, json.dumps(data) if relative.endswith(".json") else yaml.safe_dump(data))
    return rc.scan(tmp_path)


def test_every_source_is_on_the_one_ladder_and_this_tree_claims_nothing_above_its_evidence(tree):
    assert {(c["file"], c["field"]) for c in tree} == {
        ("greg/path.json", "evidence_status"), ("greg/path.json", "attested"),
        ("foundry/completion.yaml", "state"), ("foundry/completion.yaml", "evidence_tier"),
        ("acceptance/completion-contract.json", "implementation"),
        ("acceptance/completion-contract.json", "integration"),
        ("acceptance/directive-sections.json", "tier"), ("acceptance/directive-sections.json", "tests_tier")}
    assert all(c["rung"] in LADDER and c["ceiling"] in LADDER for c in tree)
    assert [c for c in tree if "why" in c] == []
    assert all(rank(c["rung"]) <= rank(c["ceiling"]) for c in tree)
    systems = [c for c in tree if c["file"] == "foundry/completion.yaml" and c["field"] == "state"
               and c["pointer"].count("/") == 2]
    assert len(systems) == 55
    assert len([c for c in tree if c["field"] == "evidence_status"]) == len(
        json.loads((ROOT / "greg/path.json").read_text())["nodes"])


def test_the_status_words_cross_totally_onto_the_ladder(monkeypatch):
    assert set(EVIDENCE_STATUS) == set(rc.PATH_CROSSWALK) and set(STATES) == set(rc.FOUNDRY_CROSSWALK)
    assert rc.crosswalk_problems() == []
    monkeypatch.setattr(rc, "EVIDENCE_STATUS", (*EVIDENCE_STATUS, "verified_in_the_world"))
    assert any("verified_in_the_world" in p for p in rc.crosswalk_problems())
    monkeypatch.undo()
    monkeypatch.setitem(rc.FOUNDRY_CROSSWALK, "OUTSTANDING", "FOUNDER_ACCEPTED")
    assert any("not monotone" in p for p in rc.crosswalk_problems())


@pytest.mark.parametrize("fields, why", [
    ({"evidence_status": "verified_by_execution", "evidence_refs": ["docs/design.md"]}, "is a document"),
    ({"evidence_status": "verified_by_execution", "evidence_refs": ["greg/thing.py"]}, "greg/thing.py exists"),
    ({"evidence_status": "verified_by_execution", "evidence_refs": ["tests/unit/test_gone.py"]}, "cites nothing"),
    ({"evidence_status": "verified_by_execution", "evidence_refs": ["tests/unit/test_x.py::test_gone"]},
     "cites nothing"),
    ({"evidence_status": "verified_by_execution", "evidence_refs": ["../test_x.py"]}, "cites nothing"),
    ({"evidence_status": "verified_by_inspection", "evidence_refs": ["docs/design.md"]}, "is a document"),
    ({"evidence_status": "asserted"}, "cites nothing"),
    ({"evidence_status": "verified_in_production", "evidence_refs": ["tests/unit/test_x.py"]}, "no evidence_status"),
    ({"attested": "ACHIEVED_ON_REVIEW_BRANCH", "evidence_refs": ["docs/design.md"]}, "is a document"),
    ({"attested": "ACHIEVED_BY_THE_FOUNDER", "evidence_refs": ["tests/unit/test_x.py"]}, "no attested"),
])
def test_a_path_status_above_its_references_is_refused(tmp_path, fields, why):
    report = scan(tmp_path, "greg/path.json", node(**fields))
    [bad] = report["violations"]
    assert why in bad["why"] and bad["file"] == "greg/path.json" and report["failing"] == [bad]
    assert rc.main(["--root", str(tmp_path)]) == 1


@pytest.mark.parametrize("fields", [
    {"evidence_status": "verified_by_execution", "evidence_refs": ["docs/design.md", "tests/unit/test_x.py"]},
    {"evidence_status": "verified_by_execution", "evidence_refs": ["verifier/runs/r.json"]},
    {"evidence_status": "verified_by_inspection", "evidence_refs": ["greg/thing.py"]},
    {"evidence_status": "asserted", "evidence_refs": ["docs/design.md"]}, {}])
def test_a_path_status_its_references_support_passes(tmp_path, fields):
    assert scan(tmp_path, "greg/path.json", node(**fields))["failing"] == []


def system(**over) -> dict:
    return {9: {"state": "COMPLETE", "tests": ["tests/unit/test_x.py"], "implementation": ["greg/thing.py"],
                "evidence": "verifier/runs/r.json", **over}}


@pytest.mark.parametrize("fields, why", [
    ({"evidence_tier": "BODY_VERIFIED"}, "in-process"),                 # unit tests never drive a real Body
    ({"tests": []}, "greg/thing.py exists"),
    ({"tests": ["tests/unit/test_gone.py"]}, "greg/thing.py exists"),
    ({"evidence": None}, "none is cited here"),
    ({"evidence": "foundry/evidence/gone.json"}, "none is cited here"),
    ({"state": "SHIPPED"}, "no state"),
    ({"state": "PARTIAL", "tests": [], "implementation": ["docs/design.md"]}, "is a document"),
])
def test_a_foundry_state_or_tier_above_its_row_is_refused(tmp_path, fields, why):
    report = scan(tmp_path, "foundry/completion.yaml", system(**fields))
    assert report["violations"] and all(why in v["why"] for v in report["violations"])


def test_a_foundry_alternate_is_held_to_its_own_references(tmp_path):
    assert scan(tmp_path, "foundry/completion.yaml", system())["failing"] == []
    row = system(alternates=[{"module": "greg/thing.py", "evidence_tier": "SANDBOX_VERIFIED"}])
    [bad] = scan(tmp_path, "foundry/completion.yaml", row)["violations"]
    assert bad["pointer"] == "/9/alternates/0/evidence_tier"


def _acceptance(change) -> list:
    """The acceptance records of this tree with one change, read against this tree's own files."""
    docs = {name: json.loads((ROOT / name).read_text()) for name in (
        "acceptance/missions.json", "acceptance/completion-contract.json", "acceptance/directive-sections.json")}
    change(*docs.values())
    claims = rc._acceptance_claims(*docs.values(), ROOT, {e["file"]: e for e in
                                                         docs["acceptance/missions.json"]["body_process_tests"]})
    return [c for c in claims if "why" in c]


def test_the_acceptance_records_are_held_to_what_their_evidence_computes():
    def ask(doc, tier):
        return next(a for s in doc["sections"] for a in s["asks"] if a.get("tier") == tier)

    [bad] = _acceptance(lambda m, c, d: ask(d, "UNIT_VERIFIED").update(tier="EXTERNALLY_VERIFIED"))
    assert bad["ceiling"] == "UNIT_VERIFIED" and bad["field"] == "tier"
    [bad] = _acceptance(lambda m, c, d: c["functions"][0].update(owner_paths=["docs/CATALOG.md"]))
    assert bad["field"] == "implementation" and bad["ceiling"] == "DESIGNED"
    bad, *cites_it = _acceptance(lambda m, c, d: c["functions"][0].update(evidence=[]))
    assert bad["field"] == "integration" and bad["ceiling"] == "INTENDED"
    assert {b["field"] for b in cites_it} == {"tier"}             # and every ask that rests on that function falls

    def in_process_body(m, c, d):
        found = next(a for s in d["sections"] for a in s["asks"] if a.get("tests_tier") == "SANDBOX_VERIFIED"
                     and a["evidence"] == ask_nodes(a))
        found.update(tests_tier="BODY_VERIFIED")
    assert {b["field"] for b in _acceptance(in_process_body)} == {"tests_tier"}


@pytest.mark.parametrize("relative, text", [("greg/path.json", "[1]"), ("foundry/completion.yaml", "- a"),
                                            ("acceptance/completion-contract.json", '{"functions": [{}]}')])
def test_a_source_that_cannot_be_read_as_its_owner_writes_it_is_refused(tmp_path, relative, text):
    put(tmp_path, relative, text)
    assert any(v["file"] == relative and "cannot be read" in v["why"] for v in rc.scan(tmp_path)["violations"])


def _row(**over) -> dict:
    return {"mission_id": "m:1", **dict.fromkeys(metrics.CONDITIONS, True), "fixture_evidence": False,
            "evidence_level": metrics.FOUNDER_TIER, **over}


def test_a_closure_level_is_held_to_the_ledgers_own_facts():
    tier = {"m:1": {"tier": metrics.FOUNDER_TIER}}
    [good] = rc.closure_claims([_row()], tier)
    assert "why" not in good and good["rung"] == "FOUNDER_ACCEPTED"
    for row, tiers in ((_row(), {}), (_row(founder_body=False), tier), (_row(fixture_evidence=True), tier),
                       (_row(evidence_level=metrics.STRUCTURAL_CANDIDATE, founder_accepted=False), tier),
                       (_row(evidence_level="EXTERNAL"), tier)):
        [bad] = rc.closure_claims([copy.deepcopy(row)], tiers)
        assert bad["why"]
    [candidate] = rc.closure_claims([_row(evidence_level=metrics.STRUCTURAL_CANDIDATE)], {})
    assert "why" not in candidate


def test_a_bodys_closure_levels_are_checked_from_its_ledger(tmp_path, capsys, monkeypatch):
    from tests.greg_fixtures import Clock, make_body
    from tests.unit.test_cathedral_detector import close_mission
    home, key, body_id, _ = make_body(tmp_path)
    close_mission(home, key, body_id, "m:one", Clock())
    empty = tmp_path / "empty"
    empty.mkdir()
    assert rc.main(["--root", str(empty), "--home", str(home)]) == 0
    assert [c["value"] for c in json.loads(capsys.readouterr().out)["status_claims"]] == ["NONE"]
    honest = metrics.vepmc

    def inflated(journal):
        out = honest(journal)
        out["missions"][0]["evidence_level"] = metrics.FOUNDER_TIER
        return out
    monkeypatch.setattr(metrics, "vepmc", inflated)
    assert rc.main(["--root", str(empty), "--home", str(home)]) == 1
