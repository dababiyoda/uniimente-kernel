"""A re-assessed venture says what changed (founder directive of 2026-12-23, section 15: "WealthMachineIntelligence
should reassess venture hypotheses when new economic evidence arrives").

A standing mission already re-ran both organs on new evidence and left a second memo beside the first; nothing said
that the verdict moved, or on what. The organs here are the two small stand-ins of test_greg_ventures.py, on a real
Body; the real organs' outputs have the same fields.
"""
import copy
import json
from pathlib import Path

from greg import tribunal, ventures
from greg.body import Body, Layout
from greg.mission_control import render_view
from greg.console import Console
from greg.templates import venture_assessment
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_ventures import _manifest, _tick, organs  # noqa: F401 (fixture)


def _watch(tmp_path, organs, then):
    home, key, body_id, _ = make_body(tmp_path)
    spec = venture_assessment(**organs, standing=True, cadence_seconds=60, preauthorize_delivery=True)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        _tick(body, clock, 3)
        out = then(body, clock)
        out["runs"] = sum(e.payload["status"] == "DONE" for e in body.journal.replay("mission.action"))
    return home, spec["mission_id"], out


def _page(home, view="ventures"):
    return render_view(Console(home), view, {})


def test_new_evidence_says_the_verdict_moved_and_what_moved_it(tmp_path, organs):
    def then(body, clock):
        before = ventures.changes(body.journal)
        tribunal.mark_reviewed(body.journal, tribunal.morning_report(body.journal, body.engine))
        _manifest(Path(organs["source_root"]), buyer_evidenced=True, bottleneck_evidenced=True)
        _tick(body, clock, 5)
        report = tribunal.morning_report(body.journal, body.engine)
        tribunal.mark_reviewed(body.journal, report)
        return {"before": before, "after": ventures.changes(body.journal),
                "morning": report["q5_what_changed_in_reality"]["venture_verdicts"],
                "next": tribunal.morning_report(body.journal, body.engine)["q5_what_changed_in_reality"]["venture_verdicts"]}
    home, mid, out = _watch(tmp_path, organs, then)
    assert out["before"] == [], "a first assessment is not a change"
    [change] = out["after"]
    assert (change["mission_id"], change["verdict_before"], change["verdict"]) == (mid, "needs_more_evidence", "go")
    assert change["gaps_closed"] == ["buyer", "budget_owner"] and change["gaps_opened"] == []
    assert change["memo"] != change["memo_before"]
    assert change["summary"] == "the verdict moved from needs_more_evidence to go. gaps closed: buyer; budget_owner."
    assert out["morning"] == [change] and out["next"] == [], "reported once, in the morning after it happened"
    assert change["summary"] in _page(home)


def test_evidence_that_goes_back_is_reported_though_no_organ_runs_again(tmp_path, organs):
    signal = Path(organs["source_root"])

    def then(body, clock):
        _manifest(signal, buyer_evidenced=True, bottleneck_evidenced=True)
        _tick(body, clock, 5)
        _manifest(signal)                                   # the first memo answers this evidence already
        _tick(body, clock, 5)
        return {"after": ventures.changes(body.journal)}
    _, _, out = _watch(tmp_path, organs, then)
    assert out["runs"] == 2
    assert [(c["verdict_before"], c["verdict"]) for c in out["after"]] == [("needs_more_evidence", "go"),
                                                                          ("go", "needs_more_evidence")]
    assert out["after"][1]["gaps_opened"] == ["buyer", "budget_owner"]


def test_a_claim_that_changes_nothing_says_the_verdict_stands_and_source_text_is_escaped(tmp_path, organs):
    path = Path(organs["manifest"])

    def then(body, clock):
        manifest = json.loads(path.read_text())
        manifest["claims"].append({**manifest["claims"][0], "id": "C2", "stance": "challenges",
                                   "assertion": "a <b>cheaper</b> tool exists"})
        path.write_text(json.dumps(manifest))
        _tick(body, clock, 5)
        return {"after": ventures.changes(body.journal)}
    home, _, out = _watch(tmp_path, organs, then)
    [change] = out["after"]
    assert change["verdict_moved"] is False
    assert change["summary"] == ("the verdict is still needs_more_evidence. "
                                 "added: challenges [C2] a <b>cheaper</b> tool exists.")
    page = _page(home)
    assert "a &lt;b&gt;cheaper&lt;/b&gt; tool exists" in page and "<b>cheaper</b>" not in page


def _memo(verdict="go", claims=(("C1", "supports", "x"),), missing=(), wmi="1" * 40, conflicts=()):
    return {"verdict": verdict, "engine_verdict": "go", "inputs": {
        "binding": {"why": "w"}, "organs": {"railscout_head": "a" * 40, "wmi_head": wmi},
        "railscout": {"appraisal": {"question": "q", "missing": list(missing), "contradictions": list(conflicts),
                                   "claims": [
            {"id": i, "stance": s, "kind": "observation", "assertion": a, "excerpt": a} for i, s, a in claims]}}}}


def test_a_verdict_that_moved_with_new_organ_code_is_not_put_down_to_the_evidence():
    moved = ventures._difference(_memo("defer"), _memo("go", wmi="2" * 40))
    assert moved["organ_code_changed"] == ["wmi"]
    assert moved["summary"] == ("the verdict moved from defer to go. "
                                "the code of wmi also changed between the two.")


def test_a_conflict_in_the_evidence_is_named_when_it_opens_and_when_it_settles():
    """RailScout holds a signal at NEEDS_EVIDENCE for sources that contradict each other, with no gap to list."""
    clean, torn = _memo("go"), _memo("needs_more_evidence", conflicts=["demand"])
    assert ventures._difference(clean, torn)["summary"] == ("the verdict moved from go to needs_more_evidence. "
                                                            "evidence now conflicts on: demand.")
    assert ventures._difference(torn, clean)["conflicts_settled"] == ["demand"]


def test_a_claim_reworded_under_the_same_id_or_dropped_is_named():
    old = _memo(claims=(("C1", "supports", "x"), ("C2", "supports", "y")))
    new = _memo(claims=(("C1", "challenges", "x"),))
    out = ventures._difference(old, new)
    assert out["claims_changed"] == ["supports [C1] x -> challenges [C1] x"]
    assert out["claims_removed"] == ["supports [C2] y"] and out["claims_added"] == []
    assert ventures._difference(old, copy.deepcopy(old))["summary"].endswith(
        "No claim or gap differs; the signal file does.")
