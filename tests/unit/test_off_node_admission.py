"""Directive 2026-10-28 section 15 (S15.A3): work off the one operationally primary node is admitted only when it
directly clears the active gate, preserves a necessary future seam, removes a blocker, protects validated
capability or produces decisive evidence. "Do not attempt Node 8 because the destination contains Node 8."

Admission is checked against the active node measured from the same ledger; it never moves that node."""
from __future__ import annotations

import pytest

from greg import path as devpath
from greg.body import Body
from tests.greg_fixtures import make_body

REFS = ["tests/unit/test_off_node_admission.py"]

# One admissible example per reason, against a fresh body whose path stops at N1 (only N0 achieved).
FIVE = {
    "CLEARS_ACTIVE_GATE": {"id": "w-gate", "node": "N2", "reason": "CLEARS_ACTIVE_GATE", "gate": "N1",
                           "evidence_refs": REFS},
    "PRESERVES_FUTURE_SEAM": {"id": "w-seam", "node": "N8", "reason": "PRESERVES_FUTURE_SEAM",
                              "seam": "presence decision kind", "needed_by": "N8", "evidence_refs": REFS},
    "REMOVES_BLOCKER": {"id": "w-blocker", "node": "N3", "reason": "REMOVES_BLOCKER",
                        "blocker": "no ledger predicate for the business loop", "blocks": "N3", "evidence_refs": REFS},
    "PROTECTS_VALIDATED_CAPABILITY": {"id": "w-protect", "node": "N0", "reason": "PROTECTS_VALIDATED_CAPABILITY",
                                      "protects": "N0", "evidence_refs": REFS},
    "PRODUCES_DECISIVE_EVIDENCE": {"id": "w-decide", "node": "N2", "reason": "PRODUCES_DECISIVE_EVIDENCE",
                                   "decides": "N2", "if_met": "build N2's predicate next",
                                   "if_not_met": "reroute N2 through capability acquisition",
                                   "evidence_refs": REFS},
}


def _where(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        return body.journal, devpath.position(body.journal)


def test_off_node_work_is_admitted_for_each_of_the_five_reasons_and_the_primary_node_does_not_move(tmp_path):
    assert set(devpath.OFF_NODE_REASONS) == set(FIVE)
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        before = devpath.position(body.journal)
        assert before["active"]["id"] == "N1" and before["achieved"] == ["N0"]
        out = devpath.admit_all(list(FIVE.values()) + [{"id": "w-on", "node": "N1"}], body.journal)
        after = devpath.position(body.journal)
    assert out["refused"] == [] and out["active"] == "N1"
    assert {d["id"]: d["basis"] for d in out["admitted"]} == {
        **{w["id"]: reason for reason, w in FIVE.items()}, "w-on": devpath.ON_ACTIVE_NODE}
    assert after["active"]["id"] == before["active"]["id"] and after["achieved"] == before["achieved"]


@pytest.mark.parametrize("reason", [None, "", "DESTINATION_CONTAINS_IT", "INTERESTING", "clears_active_gate"])
def test_off_node_work_without_one_of_the_five_reasons_is_refused(tmp_path, reason):
    journal, where = _where(tmp_path)
    work = {"id": "w-x", "node": "N8", "evidence_refs": REFS, "needed_by": "N8", "seam": "s", "gate": "N1"}
    if reason is not None:
        work["reason"] = reason
    got = devpath.admit_work(work, journal, where=where)
    assert not got["admitted"] and got["active"] == "N1"
    if reason == "DESTINATION_CONTAINS_IT":
        assert got["why"] == devpath.DESTINATION_IS_NOT_A_REASON


@pytest.mark.parametrize("reason,change", [
    ("CLEARS_ACTIVE_GATE", {"gate": "N8"}),                           # not the active gate
    ("CLEARS_ACTIVE_GATE", {"gate": ""}),                             # names no gate
    ("PRESERVES_FUTURE_SEAM", {"needed_by": "N1"}),                   # the active node is not a future seam
    ("PRESERVES_FUTURE_SEAM", {"needed_by": "N0"}),                   # behind the active node
    ("PRESERVES_FUTURE_SEAM", {"needed_by": "N99"}),                  # not on the path
    ("PRESERVES_FUTURE_SEAM", {"seam": " "}),                         # names no seam
    ("REMOVES_BLOCKER", {"blocks": "N0"}),                            # an achieved node is not blocked
    ("REMOVES_BLOCKER", {"blocker": None}),
    ("PROTECTS_VALIDATED_CAPABILITY", {"protects": "N1"}),            # not validated on this ledger
    ("PROTECTS_VALIDATED_CAPABILITY", {"protects": "N7"}),
    ("PRODUCES_DECISIVE_EVIDENCE", {"if_not_met": "build N2's predicate next"}),   # both outcomes the same
    ("PRODUCES_DECISIVE_EVIDENCE", {"decides": "N0"}),                # already achieved: decides nothing open
    ("PRODUCES_DECISIVE_EVIDENCE", {"if_met": ""}),
    ("CLEARS_ACTIVE_GATE", {"evidence_refs": []}),                    # 'directly' is not shown
    ("REMOVES_BLOCKER", {"evidence_refs": "tests/x.py"}),
    ("PROTECTS_VALIDATED_CAPABILITY", {"evidence_refs": [""]}),
    ("CLEARS_ACTIVE_GATE", {"gate": ["N1"]}),                         # malformed facts are refused, not a crash
    ("PRESERVES_FUTURE_SEAM", {"needed_by": ["N8"]}),
    ("REMOVES_BLOCKER", {"blocks": ["N3"]}),
    ("PROTECTS_VALIDATED_CAPABILITY", {"protects": ["N0"]}),
    ("PRODUCES_DECISIVE_EVIDENCE", {"decides": {"node": "N2"}}),
])
def test_a_named_reason_is_checked_against_the_path_not_trusted(tmp_path, reason, change):
    journal, where = _where(tmp_path)
    assert devpath.admit_work(FIVE[reason], journal, where=where)["admitted"]
    got = devpath.admit_work({**FIVE[reason], **change}, journal, where=where)
    assert not got["admitted"] and got["why"].startswith(reason) and got["active"] == "N1"


def test_malformed_work_is_refused_and_work_on_the_active_node_needs_no_reason(tmp_path):
    journal, where = _where(tmp_path)
    assert devpath.admit_work({"id": "w", "node": "N1"}, journal, where=where)["basis"] == devpath.ON_ACTIVE_NODE
    for bad in ({"node": "N1"}, {"id": " ", "node": "N1"}, {"id": "w", "node": "N99", "reason": "REMOVES_BLOCKER"},
                {"id": "w"}, "N1", {"id": "w", "node": "N2", "reason": ["CLEARS_ACTIVE_GATE"], "gate": "N1",
                                    "evidence_refs": REFS}):
        assert not devpath.admit_work(bad, journal, where=where)["admitted"]


def test_a_seam_already_pulled_forward_by_an_open_decision_is_reported_open(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        assert not devpath.admit_work(FIVE["PRESERVES_FUTURE_SEAM"], body.journal)["pull_forward_seam_open"]
        body.journal.record("decision.requested", {"request_id": "req-presence-y", "kind": "BODY_AVAILABILITY",
                                                   "mission_id": None}, key="req-presence-y")
        got = devpath.admit_work(FIVE["PRESERVES_FUTURE_SEAM"], body.journal)
    assert got["admitted"] and got["pull_forward_seam_open"] and got["active"] == "N1"


def test_admission_is_read_only_and_says_it_grants_no_authority(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        before = len(list(body.journal.ledger.by_type("event")))
        devpath.admit_all(list(FIVE.values()), body.journal)
        assert len(list(body.journal.ledger.by_type("event"))) == before
    assert "grants no installation, activation or consequence authority" in devpath.OFF_NODE_RULE
