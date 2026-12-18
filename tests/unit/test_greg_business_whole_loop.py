"""The business whole loop of directive section 58, run twice on the body with the second iteration improved.

research -> grounded output -> QA -> authorized external effect -> analytics -> interpretation -> improvement ->
business/customer result -> preserved causal episode. Each iteration is a founder-signed business case
(greg/templates.py ``business_iteration``): a person saves the research before GREG drafts anything, the
offer is checked against the signed price before anyone sends it, people do every outward act, payment is reconciled
to the cent, outcome records are counted against a target signed before any was counted, and only then does GREG write
its interpretation. ``greg.path.business_whole_loop`` closes on a second iteration that names the first, states its
change, was signed after the first's interpretation and met a strictly higher target.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from greg import path as devpath
from greg.body import Body
from greg.missions import validate_mission
from greg.templates import business_case, business_iteration
from tests.greg_fixtures import (
    TEST_PASSPHRASE,
    Clock,
    attest_founder_tier,
    drop,
    make_body,
    signed,
    workspace,
)

HEADER = "date,description,amount,currency\n"
FIRST = "m:case-lease-review-01"
CHANGE = "add a one-page risk table the first buyers asked for"
STAGES = ("researched", "offer_qa", "paid", "outcome_confirmed", "measured", "interpreted")


def spec(home: Path, case: str, **loop) -> dict:
    return validate_mission(business_iteration(
        case=case, buyer="Acme Property LLC", offer="a reviewed lease summary", price="250", currency="USD",
        acceptance="summary delivered within 5 business days", workspace_root=Path(home).resolve() / "workspace",
        **loop))


def human_asks(body, mid):
    return [e.payload["evidence"]["function"] for e in body.journal.replay("decision.requested")
            if e.payload["mission_id"] == mid and e.payload["kind"] == "HUMAN_WORK"]


def run(body, clock, ticks=3, advance=4000):
    clock.advance(advance)
    for _ in range(ticks):
        body.tick()
        clock.advance(1)


def iterate(body, clock, home, key, body_id, loop_spec, outcomes):
    """One whole-loop iteration on the body: each person's step is done only when GREG asked for it."""
    mid, ref = loop_spec["mission_id"], loop_spec["provenance"]["inputs"]["reference"]
    folder = workspace(home, mid)
    drop(home, signed(key, body_id, "MISSION", loop_spec, now=clock.now))
    run(body, clock, 3, 0)
    assert human_asks(body, mid) == ["human.research"] and not (folder / "offer.md").exists()   # no offer before research
    folder.mkdir(parents=True, exist_ok=True)             # the person's research may be the case's first file
    (folder / "research.md").write_text(f"{ref}: landlords re-read leases by hand; source: three interviews\n")
    run(body, clock)
    offer = (folder / "offer.md").read_text()
    assert "Grounded in: research.md" in offer and "Price: 250.00 USD" in offer
    assert human_asks(body, mid)[-1] == "human.send_offer"
    (folder / "acceptance.txt").write_text(f"Acme accepts {ref}\n")
    run(body, clock)
    (folder / "statement.csv").write_text(HEADER + f"2026-10-02,Payment {ref},250.00,USD\n")
    run(body, clock)
    (folder / "delivery.txt").write_text(f"Summary for {ref} sent\n")
    run(body, clock)
    (folder / "outcome.txt").write_text(f"Acme confirms {ref} met the terms\n")
    run(body, clock, 5)
    assert human_asks(body, mid)[-1] == "human.record_outcomes" and not (folder / "interpretation.md").exists()
    (folder / "analytics").mkdir()
    for n in range(outcomes - 1):                    # one short of the target: nothing is interpreted yet
        (folder / "analytics" / f"result-{n}.txt").write_text(f"{ref} result {n}\n")
    run(body, clock)
    assert not (folder / "interpretation.md").exists()
    (folder / "analytics" / f"result-{outcomes - 1}.txt").write_text(f"{ref} result {outcomes - 1}\n")
    run(body, clock, 5)
    assert ref in (folder / "interpretation.md").read_text()
    [achieved] = [e for e in body.journal.replay("mission.achieved") if e.payload["mission_id"] == mid]
    [appraisal] = [e.payload for e in body.journal.replay("mission.appraised") if e.payload["mission_id"] == mid]
    assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
    done = {e.payload["action_id"] for e in body.journal.replay("mission.action")
            if e.payload["mission_id"] == mid and e.payload["status"] == "DONE"}
    assert done == {"draft-offer", "record-settlement", "interpret"}      # GREG only wrote inside its workspace
    drop(home, signed(key, body_id, "CRITIQUE", {"target_event_id": achieved.event_id, "verdict": "accept",
                                                 "evidence_type": "founder_judgment", "text": "accepted"}, now=clock.now))
    run(body, clock, 1, 0)
    return mid


@pytest.fixture
def started(tmp_path, monkeypatch, request):
    founder_tier = getattr(request, "param", False)
    passphrase = TEST_PASSPHRASE if founder_tier else None
    home, key, body_id, _ = make_body(tmp_path, passphrase=passphrase)
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, now=clock.now))
    if founder_tier:
        attest_founder_tier(home, tmp_path / "founder.pem", passphrase, monkeypatch)
    run(body, clock, 1, 0)
    try:
        yield body, clock, home, key, body_id
    finally:
        body.close()


@pytest.mark.parametrize("started", [False, True], ids=["test-key", "founder-tier-attested"], indirect=True)
def test_the_whole_loop_closes_on_a_second_iteration_that_met_a_higher_bar(started, request):
    body, clock, home, key, body_id = started
    first = iterate(body, clock, home, key, body_id, spec(home, "lease review 01", target=2), outcomes=2)
    once = devpath.business_whole_loop(body.journal)
    assert once["structurally_met"] is False and once["iterations"] == [first] and once["evidence_level"] == "NONE"
    assert devpath.business_loop_closed(body.journal)["structural_value"] == 1     # N3 already counts the case
    second = iterate(body, clock, home, key, body_id,
                     spec(home, "lease review 02", target=3, prior=first, change=CHANGE), outcomes=3)
    assert f"Changed from {first}: {CHANGE}" in (workspace(home, second) / "offer.md").read_text()
    result = devpath.business_whole_loop(body.journal)
    assert result["structurally_met"] is True and result["incomplete"] == []
    assert result["episodes"] == [{"prior": first, "next": second, "change": CHANGE, "targets": [2, 3],
                                   "stages": [s for g in devpath.WHOLE_LOOP_STAGES for s in g]}]
    if "founder-tier" in request.node.callspec.id:
        assert result["met"] is True and result["evidence_level"] == "FOUNDER_TIER" and result["value"] == 1
    else:
        assert result["met"] is False and result["evidence_level"] == "STRUCTURAL_CANDIDATE"
        assert set(result["not_founder_tier"]) == {first, second}


def test_a_second_iteration_without_a_higher_target_is_no_improvement(started):
    body, clock, home, key, body_id = started
    first = iterate(body, clock, home, key, body_id, spec(home, "lease review 01", target=2), outcomes=2)
    second = iterate(body, clock, home, key, body_id,
                     spec(home, "lease review 02", target=2, prior=first, change=CHANGE), outcomes=2)
    result = devpath.business_whole_loop(body.journal)
    assert result["structurally_met"] is False
    assert {"mission_id": second, "missing": ["target_not_higher_than_prior"]} in result["incomplete"]


def observe(j, mid, stages):
    for stage in stages:
        j.record("mission.observed", {"mission_id": mid, "check_id": stage, "passed": True, "detail": "x",
                                      "receipt": "r", "rung": 0, "at": "t"}, key=[mid, stage])


@pytest.mark.parametrize("second_signed", ["after", "before"])
def test_a_second_iteration_signed_before_the_first_was_interpreted_is_no_improvement(tmp_path, monkeypatch,
                                                                                      second_signed):
    """The order rule alone, on a crafted history in which N3 counts both cases closed: an iteration signed before
    the first's interpretation could not have learned from that measurement."""
    home, *_ = make_body(tmp_path)
    first, second = spec(home, "lease review 01", target=2), spec(home, "lease review 02", target=3, prior=FIRST,
                                                                    change=CHANGE)
    monkeypatch.setattr(devpath, "business_loop_closed", lambda journal: {"cases": [
        {"mission_id": first["mission_id"]}, {"mission_id": second["mission_id"]}]})
    with Body(home) as body:
        j = body.journal

        def register(s):
            j.record("mission.registered", {"mission_id": s["mission_id"], "spec": s, "command_digest": "x"},
                     key=s["mission_id"])
        register(first)
        if second_signed == "before":
            register(second)
        observe(j, first["mission_id"], STAGES)
        if second_signed == "after":
            register(second)
        observe(j, second["mission_id"], STAGES)
        result = devpath.business_whole_loop(j)
    if second_signed == "after":
        assert result["structurally_met"] is True and result["episodes"][0]["targets"] == [2, 3]
    else:
        assert result["structurally_met"] is False
        assert result["incomplete"] == [{"mission_id": second["mission_id"],
                                         "missing": ["registered_before_prior_interpretation"]}]


@pytest.mark.parametrize("order, out_of_order", [
    (("researched", "offer_qa", "paid", "outcome_confirmed", "interpreted", "measured"), True),
    (("offer_qa", "researched", "paid", "outcome_confirmed", "measured", "interpreted"), True),
    (("researched", "offer_qa", "outcome_confirmed", "paid", "measured", "interpreted"), False),   # paid on invoice
])
def test_stages_observed_out_of_order_do_not_close_an_iteration(tmp_path, order, out_of_order):
    home, *_ = make_body(tmp_path)
    loop_spec = spec(home, "lease review 01", target=2)
    mid = loop_spec["mission_id"]
    with Body(home) as body:                     # a crafted history: the interpretation landed before the measurement
        j = body.journal
        j.record("mission.registered", {"mission_id": mid, "spec": loop_spec, "command_digest": "x"}, key=mid)
        observe(j, mid, order)
        result = devpath.business_whole_loop(j)
    [entry] = result["incomplete"]
    assert entry["mission_id"] == mid and ("stages_out_of_order" in entry["missing"]) is out_of_order
    assert "case_not_closed" in entry["missing"] and result["met"] is result["structurally_met"] is False


def test_an_empty_ledger_reports_no_evidence(tmp_path):
    home, *_ = make_body(tmp_path)
    with Body(home) as body:
        result = devpath.business_whole_loop(body.journal)
    assert result["met"] is False and result["structurally_met"] is False and result["evidence_level"] == "NONE"
    assert result["missing"] and result["episodes"] == []


@pytest.mark.parametrize("loop, message", [
    ({"target": 0}, "signs a target"), ({"target": True}, "signs a target"),
    ({"target": 2, "prior": "m:case-x"}, "names its prior case"),
    ({"target": 2, "prior": FIRST}, "the change it makes"),
    ({"target": 2, "change": CHANGE}, "stated against a prior"),
])
def test_an_iteration_cannot_be_signed_without_its_target_prior_and_change(tmp_path, loop, message):
    with pytest.raises(ValueError, match=message):
        spec(tmp_path, "lease review 02", **loop)


def test_an_iteration_only_adds_to_the_business_case_it_wraps(tmp_path):
    fields = {"case": "lease review 01", "buyer": "Acme", "offer": "o", "price": "250", "currency": "USD",
              "acceptance": "a", "workspace_root": tmp_path}
    plain, loop = business_case(**fields), business_iteration(target=2, **fields)
    assert [c["check_id"] for c in loop["success_checks"]] == [
        "researched", "offer_qa", *[c["check_id"] for c in plain["success_checks"]], "measured", "interpreted"]
    kept = {s["action_id"]: s for s in loop["strategies"]}
    for s in plain["strategies"]:
        if s["action_id"] not in ("draft-offer", "send-offer"):
            assert kept[s["action_id"]] == s                     # every outward step and the settlement unchanged
    assert kept["draft-offer"]["params"]["content"].startswith(
        next(s for s in plain["strategies"] if s["action_id"] == "draft-offer")["params"]["content"])
    assert loop["light_cone"]["max_consequence_class"] == plain["light_cone"]["max_consequence_class"]
    assert loop["light_cone"]["budget_usd"] == 0 and "whole_loop" not in plain["provenance"]["inputs"]
    with pytest.raises(ValueError, match="acceptance must be stated"):
        business_iteration(target=2, **{**fields, "acceptance": " "})
