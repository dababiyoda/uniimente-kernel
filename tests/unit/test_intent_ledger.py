"""Directive sections 6, 8, 11 and 54: one intent ledger, one validator, and nothing founder-intended silently lost.

S11.A1  every founder intention normalizes to the fifteen section-11 fields through declared dialect adapters, and a
        record in an undeclared dialect fails the validator.
S6.A3 / S54.A2
        an intent id or a greg/path.json horizon id present at a base commit cannot vanish unless a current record
        names it in supersedes; a base that cannot be read fails closed in CI.
S8.A2   every horizon that is not CURRENTLY_BUILDABLE is checked for effect, dependency chain, precursor, enabling
        interfaces, evidence, feasible-when and falsified-by; what is missing is listed below and may only shrink.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from greg import intent_ledger as L

ROOT = Path(__file__).resolve().parents[2]

# Section-11 fields the current records do not carry. Shrink-only: a new gap fails, and a closed gap must be removed.
# Filling one means the record's owner adds the field; this validator never fills it in.
UNRESOLVED_ALLOWLIST = {
    "GREG-INTENT-1": ["superseded_by", "implementation_refs"],
    "INTENT-0030": ["statement", "constitutional_constraints", "success_evidence", "failure_evidence",
                    "dependencies", "conflicts", "next_review_trigger", "implementation_refs"],
    "INTENT-2026-09-22-FIRST-BODY": ["binding_scope", "constitutional_constraints", "failure_evidence",
                                     "dependencies", "supersedes", "superseded_by"],
    "INTENT-2026-10-01-POLYINTELLIGENCE-SEED": ["binding_scope", "constitutional_constraints", "failure_evidence",
                                                "dependencies", "supersedes", "superseded_by"],
    "INTENT-20260930-MASTER-BUILD-GATE": ["failure_evidence", "dependencies"],
    "INTENT-20261001-FULL-MACHINE-COMPLETION": ["constitutional_constraints", "conflicts", "supersedes",
                                                "superseded_by"],
    "INTENT-20261007-VERIFIED-POLYINTELLIGENCE-LIFT": ["constitutional_constraints", "conflicts", "supersedes",
                                                       "superseded_by"],
    "INTENT-20261019-UPWARD-ASCENT": ["constitutional_constraints", "success_evidence", "failure_evidence",
                                      "dependencies", "conflicts", "supersedes", "superseded_by",
                                      "implementation_refs"],
    "INTENT-20261021-MIND-MAXIMUM-CONTINUATION": ["binding_scope", "constitutional_constraints", "success_evidence",
                                                  "failure_evidence", "dependencies", "implementation_refs"],
    "INTENT-20261022-GREG-FULL-MACHINE-COORDINATION": ["binding_scope", "constitutional_constraints",
                                                       "success_evidence", "failure_evidence", "dependencies",
                                                       "implementation_refs"],
}

# Section-8 fields horizons beyond CURRENTLY_BUILDABLE lack (no record states them yet). Shrink-only, as above.
_BOTH = ["enabling_interfaces", "falsified_by"]
HORIZON_GAP_ALLOWLIST = {
    **{h: _BOTH for h in ("remote_interface_iphone", "voice", "computer_use", "mac_support", "workflows_and_sops",
                          "agent_organizations", "business_operation", "community_feedback",
                          "decision_relevant_knowledge", "daleobanks_media_engine", "research_in_organ",
                          "pumpstation_rail", "selective_web3_settlement", "compute_growth", "continuity",
                          "multimodal_perception", "sensors_actuators", "scientific_embodiments",
                          "multispecies_horizon", "regenerative_civilization", "learned_cognitive_routing",
                          "immune_function")},
    # Each of these has a frontier backcast whose nearest_falsifiable_experiment supplies falsified_by.
    **{h: ["enabling_interfaces"] for h in ("persistent_organs", "human_work_fabric", "economic_compounding",
                                            "multi_body", "robotics", "situational_awareness",
                                            "developmental_research", "jarvis_integration", "cognitive_ecology")},
}


def _write(root: Path, rel: str, data) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(data if isinstance(data, str) else json.dumps(data, indent=1))


COMPLETE = {f: f"{f} text" for f in L.LEDGER_FIELDS}


def _record(ident: str, **extra) -> dict:
    return {**COMPLETE, "intent_id": ident, "supersedes": [], "superseded_by": [], **extra}


# -- S11.A1 --------------------------------------------------------------------------------------------------------

def test_every_current_intent_record_is_covered_by_a_dialect_adapter_and_meets_the_contract():
    report = L.ledger(ROOT)
    assert report["errors"] == []
    assert L.contract_errors(report, ROOT) == []
    # every JSON and Markdown record file in docs/intent is one of the normalized intents
    files = {p.stem for p in (ROOT / "docs/intent").glob("INTENT-*.json")}
    assert files <= set(report["intents"])
    for md in (ROOT / "docs/intent").glob("INTENT-*.md"):
        assert any(f["where"] == f"docs/intent/{md.name}" for r in report["intents"].values() for f in r["forms"]), md
    # the ledger's own record tables and field lists are read too, not only docs/intent
    ledger_only = {"SR-INTENT-1", "SR-INTENT-2", "SR-INTENT-3", "GREG-INTENT-1", "INTENT-CONTRADICTION-0002-A",
                   "INTENT-20261021-PROFESSIONAL-PARALLEL-TEAM", "INTENT-20261023-ORGAN-PINS-UPGRADED",
                   "INTENT-20261021-seed-cortex-on-greg-path"}
    assert ledger_only <= set(report["intents"])
    assert report["intents"]["SR-INTENT-3"]["lifecycle_state"] == "prohibited"
    assert report["intents"]["INTENT-0001"]["lifecycle_state"] == "prohibited"
    assert all(r["lifecycle_state"] for r in report["intents"].values())
    assert report["authority_created"] is False


def test_unresolved_section_11_fields_match_the_shrink_only_allowlist():
    actual = L.unresolved_fields(L.ledger(ROOT))
    new = {i: [f for f in fs if f not in UNRESOLVED_ALLOWLIST.get(i, [])] for i, fs in actual.items()}
    assert {i: fs for i, fs in new.items() if fs} == {}, "a record lost or lacks section-11 fields"
    closed = {i: [f for f in fs if f not in actual.get(i, [])] for i, fs in UNRESOLVED_ALLOWLIST.items()}
    assert {i: fs for i, fs in closed.items() if fs} == {}, "a gap closed: remove it from the allowlist"


def test_a_record_in_an_undeclared_dialect_fails_the_validator(tmp_path):
    _write(tmp_path, "docs/intent/INTENT-X.json", _record("INTENT-X", founder_mood="urgent"))
    report = L.ledger(tmp_path)
    assert "INTENT-X" not in report["intents"]
    assert any("founder_mood" in e and "no dialect adapter" in e for e in report["errors"])
    _write(tmp_path, "docs/intent/INTENT-Y.md", "# Intent Record INTENT-Y\n\n| Field | Value |\n|---|---|\n"
           "| `intent_id` | `INTENT-Y` |\n| `vibe` | high |\n")
    assert any("INTENT-Y.md" in e and "vibe" in e for e in L.ledger(tmp_path)["errors"])


def test_aliases_map_with_provenance_and_missing_fields_stay_unresolved(tmp_path):
    _write(tmp_path, "docs/intent/INTENT-E.json", {
        "intent_id": "INTENT-E", "exact_source_excerpt": "Build it.", "canonical_owner": "Alfonso",
        "lifecycle_state": "active", "review_trigger": "next correction", "tests": ["tests/unit/test_x.py"],
        "supersedes": []})
    rec = L.ledger(tmp_path)["intents"]["INTENT-E"]
    assert rec["fields"]["statement"] == "Build it."
    assert rec["provenance"]["statement"] == "docs/intent/INTENT-E.json#exact_source_excerpt (effect-record)"
    assert rec["fields"]["success_evidence"] == ["tests/unit/test_x.py"]
    assert rec["fields"]["supersedes"] == []                       # an explicit "none" answers supersedes
    # nothing the record does not carry is filled in
    assert set(rec["unresolved"]) == {"source_refs", "binding_scope", "constitutional_constraints",
                                      "failure_evidence", "dependencies", "conflicts", "superseded_by",
                                      "implementation_refs"}
    assert all(f not in rec["fields"] for f in rec["unresolved"])
    # an empty value is not content for a field that needs content
    _write(tmp_path, "docs/intent/INTENT-E.json", {"intent_id": "INTENT-E", "statement": "", "owner": "—"})
    assert {"statement", "owner"} <= set(L.ledger(tmp_path)["intents"]["INTENT-E"]["unresolved"])


def test_a_record_whose_id_differs_from_its_file_name_is_an_error(tmp_path):
    _write(tmp_path, "docs/intent/INTENT-A.json", _record("INTENT-B"))
    assert any("differs from its file name" in e for e in L.ledger(tmp_path)["errors"])


# -- S6.A3 / S54.A2 ------------------------------------------------------------------------------------------------

def _git(root: Path, *args) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


@pytest.fixture
def history(tmp_path):
    """A repository whose base commit holds two intents, one horizon and one frontier backcast."""
    _git(tmp_path, "init", "-q")
    _write(tmp_path, "docs/intent/INTENT-A.json", _record("INTENT-A"))
    _write(tmp_path, "docs/intent/INTENT-B.json", {"intent_id": "INTENT-B", "unknown_dialect_key": 1})
    _write(tmp_path, "greg/path.json", {"horizons": [{"id": "voice"}, {"id": "robotics"}],
                                        "frontier_backcasts": [{"id": "fb1", "horizon": "robotics"}]})
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-q", "-m", "base")
    return tmp_path


def test_an_intent_deleted_since_the_base_is_lost(history):
    start = L.continuity(history, "HEAD")
    assert start["lost"] == [] and not start["ok"]       # INTENT-B's undeclared dialect is itself an error
    (history / "docs/intent/INTENT-B.json").write_text(json.dumps(_record("INTENT-B")))
    assert L.continuity(history, "HEAD")["ok"]
    (history / "docs/intent/INTENT-A.json").unlink()
    result = L.continuity(history, "HEAD")
    assert result["lost"] == [{"kind": "intents", "id": "INTENT-A"}] and not result["ok"]


def test_a_base_record_no_adapter_can_parse_still_counts_when_it_disappears(history):
    (history / "docs/intent/INTENT-B.json").unlink()
    assert {"kind": "intents", "id": "INTENT-B"} in L.continuity(history, "HEAD")["lost"]


def test_a_horizon_or_frontier_deleted_since_the_base_is_lost(history):
    _write(history, "greg/path.json", {"horizons": [{"id": "voice"}], "frontier_backcasts": []})
    lost = L.continuity(history, "HEAD")["lost"]
    assert {"kind": "horizons", "id": "robotics"} in lost and {"kind": "frontier_backcasts", "id": "fb1"} in lost


def test_a_current_superseding_record_releases_the_old_id(history):
    (history / "docs/intent/INTENT-A.json").unlink()
    _write(history, "docs/intent/INTENT-C.json", _record("INTENT-C", supersedes=["INTENT-A (merged into C)"]))
    assert L.continuity(history, "HEAD")["lost"] == []
    # a mention elsewhere, or of a longer id, is not a supersession
    _write(history, "docs/intent/INTENT-C.json", _record("INTENT-C", supersedes=["INTENT-AB"],
                                                         statement="replaces INTENT-A"))
    assert L.continuity(history, "HEAD")["lost"] == [{"kind": "intents", "id": "INTENT-A"}]
    _write(history, "greg/path.json", {"horizons": [{"id": "voice"}, {"id": "embodiment", "supersedes": ["robotics"]}],
                                       "frontier_backcasts": [{"id": "fb1", "horizon": "embodiment"}]})
    assert {"kind": "horizons", "id": "robotics"} not in L.continuity(history, "HEAD")["lost"]


def test_an_unreadable_base_fails_closed_in_ci_and_is_reported_locally(history, monkeypatch):
    monkeypatch.delenv("GREG_CONTINUITY_BASE", raising=False)
    monkeypatch.delenv("GITHUB_BASE_REF", raising=False)
    with pytest.raises(L.ContinuityUnavailable):
        L.resolve_base(history, "no-such-revision", ci=True)
    assert L.check(history, base="no-such-revision", ci=True)["ok"] is False
    local = L.check(history, base="no-such-revision", ci=False)
    assert "unavailable" in local["continuity"] and local["continuity"]["ok"] is True
    # CI on a single-commit history has no HEAD~1: that is unreadable too, never a silent pass
    assert L.check(history, ci=True)["continuity"]["ok"] is False
    monkeypatch.setenv("GITHUB_BASE_REF", "main")
    with pytest.raises(L.ContinuityUnavailable):
        L.resolve_base(history, ci=True)
    monkeypatch.setenv("GREG_CONTINUITY_BASE", "HEAD")
    assert L.resolve_base(history, ci=True) == _git(history, "rev-parse", "HEAD")


def test_the_cli_exits_nonzero_when_an_intent_is_lost(history, capsys):
    (history / "docs/intent/INTENT-A.json").unlink()
    assert L.main(["--root", str(history), "--base", "HEAD"]) == 1
    assert '"INTENT-A"' in capsys.readouterr().out


def test_nothing_was_lost_in_this_repository_against_its_parent_commit(tmp_path):
    if not (ROOT / ".git").exists():                        # a copied tree without history (e.g. a mutant gate)
        result = L.check(ROOT, ci=False)
        assert "unavailable" in result["continuity"] and result["ok"] is True
        return
    result = L.continuity(ROOT, L.resolve_base(ROOT, "HEAD"))
    assert result["lost"] == [] and result["counts"]["horizons"][1] >= 40


# -- S8.A2 ---------------------------------------------------------------------------------------------------------

def test_horizon_section_8_gaps_match_the_shrink_only_allowlist():
    actual = L.horizon_gaps(ROOT)
    assert actual == HORIZON_GAP_ALLOWLIST


def test_a_frontier_backcast_supplies_falsified_by_and_buildable_horizons_are_not_checked():
    base = {"id": "h", "feasibility": "REQUIRES_RESEARCH", "intended_effect": "e", "prerequisite": "p",
            "nearest_precursor": ["greg/x.py"], "current_reality": "PROPOSED", "enabling_interfaces": ["contracts/x"]}
    data = {"horizons": [base, {"id": "now", "feasibility": "CURRENTLY_BUILDABLE"}], "frontier_backcasts": []}
    assert L.horizon_gaps(data=data) == {"h": ["falsified_by"]}
    data["frontier_backcasts"] = [{"horizon": "h", "nearest_falsifiable_experiment": "run X on fresh seeds"}]
    assert L.horizon_gaps(data=data) == {}
    data["horizons"][0] = {**base, "enabling_interfaces": []}
    assert L.horizon_gaps(data=data) == {"h": ["enabling_interfaces"]}


def test_greg_intents_reports_the_ledger_read_only(tmp_path, capsys):
    from greg import cli
    assert cli.main(["--home", str(tmp_path / "home"), "intents", "--base", "HEAD"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["authority_created"] is False and out["errors"] == []
    assert out["unresolved_fields"] == UNRESOLVED_ALLOWLIST and out["horizon_gaps"] == HORIZON_GAP_ALLOWLIST
    assert not (tmp_path / "home").exists()                  # reading the ledger creates no body
