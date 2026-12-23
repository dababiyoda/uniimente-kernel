"""A re-assessed venture says what changed (founder directive of 2026-12-23, section 15: "WealthMachineIntelligence
should reassess venture hypotheses when new economic evidence arrives").

A standing mission already re-ran both organs on new evidence and left a second memo beside the first; nothing said
that the verdict moved, or on what. The organs here are the two small stand-ins of test_greg_ventures.py, on a real
Body; the real organs' outputs have the same fields.
"""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from greg import tribunal, ventures
from greg.body import Body, Layout
from greg.capabilities import CapabilityError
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


def _record(organs, text, **row):
    """The signal file now names ``text`` as the bytes of its source; the source itself is not touched."""
    path = Path(organs["manifest"])
    manifest = json.loads(path.read_text())
    manifest["sources"][0].update(sha256=hashlib.sha256(text.encode()).hexdigest(), **row)
    path.write_text(json.dumps(manifest))


def _said(body):
    return [c["summary"] for c in ventures.changes(body.journal)]


def test_a_source_edited_under_a_standing_verdict_is_said_once_and_its_return_too(tmp_path, organs):
    source = Path(organs["source_root"]) / "01-signal.txt"

    def then(body, clock):
        home = Path(body.layout.home)
        original = source.read_text()
        source.write_text(original + "RETRACTED\n")
        _tick(body, clock, 12)                                  # several looks and retries, one line
        during, page = _said(body), _page(home)
        asks = len(body.journal.replay("decision.requested"))
        source.write_text(original)
        _tick(body, clock, 30)
        return {"during": during, "after": _said(body), "page": page, "asks": asks,
                "state": body.engine.book.missions}
    _, mid, out = _watch(tmp_path, organs, then)
    assert out["during"] == ["the last verdict, needs_more_evidence, no longer rests on its evidence: 01-signal.txt "
                             "changed. GREG tries again by itself once the signal file and its sources agree."]
    assert out["during"][0] in out["page"] and out["asks"] == 0
    assert out["after"][1:] == ["the evidence is as it was again; the verdict is still needs_more_evidence."]
    assert out["runs"] == 1 and not out["state"][mid].failed


@pytest.mark.parametrize("first", ["source", "signal"])
def test_whichever_file_is_saved_first_the_venture_is_assessed_again(tmp_path, organs, first):
    source = Path(organs["source_root"]) / "01-signal.txt"

    def then(body, clock):
        text = source.read_text() + "And they pay for it.\n"
        steps = [lambda: source.write_text(text), lambda: _record(organs, text)]
        for step in steps if first == "source" else reversed(steps):
            step()
            _tick(body, clock, 6)                               # the other file is still the old one
        _tick(body, clock, 30)
        return {"said": _said(body), "failed": [m.failed for m in body.engine.book.missions.values()]}
    _, _, out = _watch(tmp_path, organs, then)
    assert out["runs"] == 2 and out["failed"] == [{}]           # before: one refusal stopped the watch for good
    assert "01-signal.txt changed" in out["said"][0] and out["said"][-1].startswith("the verdict is still")


def test_a_typo_or_a_missing_source_waits_and_a_broken_organ_does_not(tmp_path, organs):
    paths = {k: Path(v) for k, v in organs.items()}
    ask = lambda: ventures._appraised(paths["manifest"].read_bytes(), paths, False)
    good = paths["manifest"].read_text()
    ask()
    for damage, reason in ((lambda: paths["manifest"].write_text(good[:-3]), "not JSON"),
                           (lambda: (paths["source_root"] / "01-signal.txt").unlink(), "01-signal.txt is gone")):
        damage()
        with pytest.raises(CapabilityError, match=reason) as refused:
            ask()
        assert refused.value.failure_class == "transient"
        paths["manifest"].write_text(good)
    _manifest(paths["source_root"])
    organ = paths["railscout_root"] / "railscout" / "appraise.py"
    organ.write_text("class AppraisalError(ValueError): pass\n"
                     "def appraise(m, r): raise AppraisalError('claim C1: excerpt missing')\n")
    with pytest.raises(CapabilityError, match="as it stands: claim C1: excerpt missing") as refused:
        ask()
    assert refused.value.failure_class == "transient"
    organ.write_text("def appraise(m, r): raise RuntimeError('broken')\n")
    with pytest.raises(CapabilityError, match="organ refused: RuntimeError: broken") as refused:
        ask()
    assert refused.value.failure_class is None


def test_a_first_look_that_cannot_be_appraised_says_there_is_no_verdict_yet(tmp_path, organs):
    _record(organs, "not these bytes")
    _, _, out = _watch(tmp_path, organs, lambda body, clock: {"said": _said(body)})
    assert len(out["said"]) == 1 and out["said"][0].startswith("there is no verdict yet: 01-signal.txt changed.")


def test_a_mission_signed_before_the_source_check_keeps_its_meaning(tmp_path, organs):
    from tests.unit.test_greg_ventures import _ctx
    ctx = _ctx(tmp_path, [Path(organs["source_root"]).parent])
    ventures.assess(organs, ctx)
    (Path(organs["source_root"]) / "01-signal.txt").write_text("other")
    assert ventures.status({"manifest": organs["manifest"]}, ctx)["assessed"] is True
    seen = ventures.status({"manifest": organs["manifest"], "source_root": organs["source_root"]}, ctx)
    assert seen["assessed"] is False and seen["sources_differ"] == ["01-signal.txt changed"]
