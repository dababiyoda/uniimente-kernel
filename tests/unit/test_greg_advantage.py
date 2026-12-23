"""Section 13: an inspectable AdvantageCase on every venture memo and founder resource ask, with no score."""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from greg import advantage, asks, ventures
from greg.body import Body
from greg.cognition.legitimacy import GATES
from greg.console import _ask_details
from tests.greg_fixtures import make_body
from tests.unit.test_greg_founder_asks import ask
from tests.unit.test_greg_ventures import _ctx, organs  # noqa: F401  (fixture)

CLAIM = {"gate": "law", "state": "supported", "origin": "qualified_human", "scope": "FL", "provenance": "memo.pdf",
         "reviewer": "counsel"}


@pytest.fixture
def body(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    with Body(home) as b:
        yield b


def _assess(tmp_path, organs):
    ctx = _ctx(tmp_path, [tmp_path / "data"])
    return ventures.assess(organs, ctx), ctx


def _redeliver(out):
    """Make a receipt self-consistent again after an edit: digest, render, file. Only a recomputation can object."""
    text = ventures.render(out["inputs"])
    Path(out["path"]).write_text(text)
    out.update(sha256=hashlib.sha256(text.encode()).hexdigest(), inputs_digest=ventures.inputs_digest(out["inputs"]))
    return out


def test_a_memo_carries_its_case_and_the_appraiser_recomputes_it(tmp_path, organs):
    out, ctx = _assess(tmp_path, organs)
    case, memo = out["inputs"]["advantage"], Path(out["path"]).read_text()
    assert set(advantage.FIELDS) <= set(case)
    assert {case["legitimacy"][g]["state"] for g in GATES} == {"unresolved"}, "no organ can settle a gate"
    assert case["outcomes"]["victim_protection"]["state"] == "unresolved", "none reported is not none harmed"
    assert case["authority_created"] is False
    assert "## Advantage case (section 13; no score)" in memo and advantage.NOT_PERMISSION in memo
    ok, why = ventures.verify_delivery(out, ctx.deliver_root)
    assert ok, why


@pytest.mark.parametrize("tamper", ["law asserted", "outcome asserted", "dropped", "renderer downgraded"])
def test_a_consistent_receipt_with_a_false_or_missing_case_is_refuted(tmp_path, organs, tamper):
    out, ctx = _assess(tmp_path, organs)
    case = out["inputs"]["advantage"]
    if tamper == "law asserted":
        case["legitimacy"]["law"]["state"] = "supported"
    elif tamper == "outcome asserted":
        case["outcomes"]["minimal_collateral_harm"]["state"] = "addressed"
    elif tamper == "dropped":
        del out["inputs"]["advantage"]
    else:
        out["inputs"]["renderer"] = ventures.RENDERER_BEFORE_CASE
    ok, why = ventures.verify_delivery(_redeliver(out), ctx.deliver_root)
    assert not ok and "advantage case" in why, why


def test_a_memo_receipted_before_the_case_existed_still_verifies(tmp_path, organs):
    out, ctx = _assess(tmp_path, organs)
    del out["inputs"]["advantage"]
    out["inputs"]["renderer"] = ventures.RENDERER_BEFORE_CASE
    _redeliver(out)
    text = Path(out["path"]).read_text()
    assert "Advantage case" not in text and f"- Renderer {ventures.RENDERER_BEFORE_CASE}" in text
    ok, why = ventures.verify_delivery(out, ctx.deliver_root)
    assert ok, why


def test_a_legal_claim_inside_a_signal_settles_nothing_whatever_origin_it_gives_itself():
    law = advantage.legitimacy([CLAIM])["law"]
    assert law["state"] == "unresolved"
    assert law["claimed"][0]["origin"] == "self_asserted" and law["claimed"][0]["provenance"] == "memo.pdf"
    kernel = {**CLAIM, "gate": "authority", "origin": "founder_signed"}
    assert advantage.legitimacy([kernel])["authority"]["state"] == "unresolved"
    against = advantage.legitimacy([{**CLAIM, "state": "prohibited"}])["law"]
    assert against["state"] == "unresolved" and "reports a prohibition" in against["why"]


@pytest.mark.parametrize("claims", ["counsel said yes", [True], [{"gate": "law"}], [{**CLAIM, "gate": "vibes"}],
                                    [{**CLAIM, "expires_at": "soon"}]])
def test_a_malformed_legal_claim_is_an_error_not_a_silent_drop(claims):
    with pytest.raises(advantage.AdvantageCaseError):
        advantage.legitimacy(claims)


def test_the_case_keeps_the_strongest_adverse_evidence(tmp_path, organs):
    out, _ = _assess(tmp_path, organs)
    inputs = copy.deepcopy(out["inputs"])
    appraisal = inputs["railscout"]["appraisal"]
    appraisal.pop("strongest_counterexample", None)
    appraisal["claims"] = []
    inputs["assessment"]["cases"] = [
        {"case": "mild", "stance": "against", "severity": "low", "argument": "small"},
        {"case": "bear", "stance": "against", "severity": "high", "argument": "nobody pays"}]
    counter = lambda: advantage.from_venture(inputs)["strongest_counterexample"]
    assert counter()["assertion"] == "nobody pays"
    appraisal["claims"] = [{"id": "C9", "stance": "challenges", "assertion": "already solved"}]
    assert counter() == {"source": "railscout claim C9", "assertion": "already solved"}
    appraisal["claims"], inputs["assessment"]["cases"] = [], []
    assert "a gap, not a clean record" in counter()["assertion"]
    inputs["cognition"] = {"causal": {"receipt_id": "r", "abstention_state": "PROHIBITED"}}
    assert advantage.from_venture(inputs)["prohibitions"] == ["causal receipt: PROHIBITED"]


def test_validate_fails_closed():
    good = advantage.from_ask(ask())
    broken = [{k: v for k, v in good.items() if k != f} for f in (*advantage.FIELDS, "legitimacy", "outcomes",
                                                                  "prohibitions", "authority_created")]
    broken += [{**good, "leverage_score": 0.9}, {**good, "evidence": {"fields": [{"Score": 7}]}},
               {**good, "authority_created": True}, {**good, "outcomes": {**good["outcomes"], "evidence": {"state": "addressed"}}}]
    for case in broken:
        with pytest.raises(advantage.AdvantageCaseError):
            advantage.validate(case)


def test_a_resource_ask_shows_its_case_on_every_surface_and_records_nothing_new(body):
    recorded = asks.record(body.journal, ask())
    assert "advantage" not in recorded, "the ledger keeps the ask exactly as before"
    # an open ask retained by older code is recorded again on the next tick; other content would raise and stop the body
    assert asks.record(body.journal, ask()) == recorded
    shown = asks.surface(recorded)
    case = shown["advantage"]
    assert case["minimum_test"] == "tune the workload"
    assert case["strongest_counterexample"]["assertion"].startswith("tune the workload: ")
    assert case["expected_benefit"]["kind"] == "claimed" and case["legitimacy"]["law"]["state"] == "unresolved"
    html = _ask_details(shown)
    assert "Advantage case (no score)" in html and "law unresolved" in html


def test_withheld_wording_never_reaches_the_case(body):
    shown = asks.surface(asks.record(body.journal, ask(why_now="please, I will suffer if you refuse")))
    assert shown["wording_withheld"] and "suffer" not in repr(shown["advantage"])


def test_a_persons_agreement_is_theirs_and_other_asks_carry_no_case():
    assert "theirs to give" in advantage.from_ask(ask(resource="professional"))["affected_parties"]["why"]
    plain = {k: v for k, v in ask().items() if k != "resource"}
    assert "advantage" not in asks.surface(plain)


def test_a_malformed_old_ask_still_reaches_the_founder():
    shown = asks.surface({**ask(), "options": []})
    assert shown["advantage"] is None and "none could be composed" in shown["advantage_summary"]
    assert shown["recommendation"] == ask()["recommendation"]
