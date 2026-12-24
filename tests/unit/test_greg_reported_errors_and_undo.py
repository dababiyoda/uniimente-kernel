"""Failed tool answers, public posts, the graded cycle's undo rule and organ names: small gaps kept closed."""
from __future__ import annotations

import copy
import json

import pytest

from capital.metabolism import MetabolismError, OrganMetrics, evaluate_organ
from greg import brief_forms as bf
from greg import templates
from greg.missions import MissionError, validate_mission
from greg.tools import ReaAdapter, VoiceStudioAdapter
from provenance.ledger import EvidenceLedger

FAILED = json.dumps({"error": "backend request failed"})


# -- tools -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("answer", [
    {"content": [{"type": "text", "text": FAILED}]},
    {"content": [{"type": "text", "text": "partial"}, {"type": "text", "text": FAILED}], "isError": False},
    {"structuredContent": {"result": FAILED}},
    {"structuredContent": {"result": {"error": "x"}}, "content": []},
    {"content": [{"type": "text", "text": "{not json"}], "structuredContent": {"result": FAILED}},
])
def test_voicestudio_errors_in_the_standard_mcp_shapes_are_not_ok(tmp_path, answer):
    adapter = VoiceStudioAdapter(base_path=tmp_path, transport=lambda *a, **k: answer)
    result = adapter.invoke("list_voices", {}, dry_run=False)
    assert (result["ok"], result.get("error_code")) == (False, "TOOL_REPORTED_ERROR")


@pytest.mark.parametrize("answer", [
    {"content": [{"type": "text", "text": '{"voices": []}'}], "structuredContent": {"result": '{"voices": []}'}},
    {"content": [{"type": "text", "text": "an error was described"}, "odd", {"type": "image"}]},
    {"content": None, "structuredContent": None},
])
def test_voicestudio_ordinary_answers_stay_ok(tmp_path, answer):
    adapter = VoiceStudioAdapter(base_path=tmp_path, transport=lambda *a, **k: answer)
    assert adapter.invoke("list_voices", {}, dry_run=False)["ok"]


@pytest.mark.parametrize("flag, ok", [({"isError": True}, False), ({"is_error": True}, False), ({"isError": False}, True)])
def test_rea_does_not_report_a_failed_answer_as_ok(tmp_path, flag, ok):
    (tmp_path / "a.bin").write_bytes(b"\x7fELF")
    adapter = ReaAdapter(target_root=tmp_path, node_version_probe=lambda: "v22.19.0", sandbox_probe=lambda: True,
                         transport=lambda *a, **k: {**flag, "content": [{"type": "text", "text": "boom"}]})
    result = adapter.invoke("analyze_artifact", {"target_path": "a.bin"}, dry_run=False)
    assert result["ok"] is ok
    assert ok or result["error_code"] == "TOOL_REPORTED_ERROR"


# -- public posts ----------------------------------------------------------------------------------------------------

def _post(tmp_path) -> dict:
    source = tmp_path / "source.txt"
    source.write_text("source")
    return templates.daleobanks_post(daleobanks_root=str(tmp_path), source=str(source), brief="b", order="o1")


def _use_internal(spec: dict) -> dict:
    checks = [c for c in spec["success_checks"] if c["sensor"].get("capability") == "daleobanks.verify"]
    assert checks
    for check in checks:
        check["predicate"]["field"] = "internal_verdict"
    return spec


def test_a_mission_that_can_publish_may_not_rest_on_internal_verdict(tmp_path):
    spec = _post(tmp_path)
    validate_mission(copy.deepcopy(spec))
    internal = _use_internal(spec)
    with pytest.raises(MissionError, match="internal_verdict"):
        validate_mission(copy.deepcopy(internal))
    publish = next(s for s in internal["strategies"] if s.get("capability") == "daleobanks.publish")
    del publish["capability"]
    publish["function"] = "media.publish_request"           # the same action, asked for by what it does
    with pytest.raises(MissionError, match="internal_verdict"):
        validate_mission(copy.deepcopy(internal))


def test_a_mission_that_publishes_nothing_may_use_internal_verdict(tmp_path):
    spec = _use_internal(_post(tmp_path))
    spec["strategies"] = [s for s in spec["strategies"] if s.get("capability") != "daleobanks.publish"]
    validate_mission(spec)


# -- the graded cycle's undo -----------------------------------------------------------------------------------------

A, B, C = "verdict_first", "next_action_first", "objection_first"


def _rows(current, challenger, wins, ties):
    def one(a, b):
        return {"phase": "later", "current": current, "challenger": challenger,
                "grades": {current: a, challenger: b}, "same_facts": True, "items": []}
    return [one("reject", "approve")] * wins + [one("approve", "approve")] * ties


ADOPT_B, UNDO_B, ADOPT_B_AGAIN = _rows(A, B, 5, 0), _rows(B, A, 1, 4), _rows(A, B, 5, 0)


def test_only_the_latest_adoption_of_a_new_form_is_undone_on_weak_evidence():
    undo = bf.learn(ADOPT_B + UNDO_B, B)["proposal"]
    assert (undo["form"], undo["going_back"]) == (A, True)
    # B was abandoned: one win and four ties is chance 0.5, not enough to bring it back
    assert bf.learn(ADOPT_B + UNDO_B + _rows(A, B, 1, 4), A)["proposal"] is None
    state = bf.learn(ADOPT_B + UNDO_B + ADOPT_B_AGAIN, A)
    assert (state["proposal"]["form"], state["proposal"]["going_back"]) == (B, False)
    assert state["says"].startswith("PROPOSAL ONLY")
    # and the two forms cannot take turns on weak evidence after that either
    assert bf.learn(ADOPT_B + UNDO_B + ADOPT_B_AGAIN + _rows(B, A, 1, 4), B)["proposal"] is None


def test_a_later_new_form_can_be_undone_but_not_the_way_back():
    adopted_c = ADOPT_B + _rows(B, C, 5, 0)
    undo = bf.learn(adopted_c + _rows(C, B, 1, 4), C)["proposal"]
    assert (undo["form"], undo["going_back"]) == (B, True)
    assert bf.learn(adopted_c + _rows(C, B, 1, 4) + _rows(B, C, 1, 4), B)["proposal"] is None


# -- one organ, one name ---------------------------------------------------------------------------------------------

def _metrics(name: str, revenue: str = "100") -> OrganMetrics:
    return OrganMetrics(organ_id=name, settled_revenue_usd=revenue, burn_usd="50", budget_cap_usd="80",
                        runway_months="12")


def test_a_padded_organ_name_is_the_same_organ_in_the_fingerprint(tmp_path):
    ledger = EvidenceLedger(str(tmp_path / "l.jsonl"))
    first = evaluate_organ(_metrics("organ-a"), ledger=ledger, evaluated_at="2026-01-01")
    assert evaluate_organ(_metrics("  organ-a\n"), ledger=ledger, evaluated_at="2026-01-01") == first
    with pytest.raises(MetabolismError, match="other figures"):
        evaluate_organ(_metrics(" organ-a", "101"), ledger=ledger, evaluated_at="2026-01-01")
    recorded = [r.payload for r in ledger.by_type("event") if r.payload["type"] == "metabolism.evaluated"]
    assert [r["organ_id"] for r in recorded] == ["organ-a"]
