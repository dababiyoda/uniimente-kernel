"""S43-A (directive section 43, "escalation to licensed professionals"): a regulated deliverable is screened
before closure.

A founder-signed mission whose own words name a regulated domain (a lease agreement, a tax return, a
diagnosis, a securities offering, a stamped structural plan, an audit) does not close ACHIEVED on GREG's
checks alone. Unless one of its steps is a ``professional.<field>`` step for that domain, or the founder's
signed closure waives that domain, the mission is held before closure with one HUMAN_WORK ask for a licensed
professional: GREG contacts and pays no one, and the hold lasts until the founder revises or abandons the
mission. The screen reads the mission's declared words and deliverable names, not the deliverable's contents.
"""
from __future__ import annotations

import pytest

from greg import asks, regulated
from greg.body import Body, Layout, status
from greg.missions import MissionError, validate_mission
from greg.templates import human_work
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def run(home, clock, ticks):
    with Body(home, clock=clock) as body:
        for _ in range(ticks):
            body.tick()
            clock.advance(1)


def events(home, kind):
    with Body(home) as body:
        return [e.payload for e in body.journal.replay(kind)]


def lease_mission(home, mid="m:lease", *, words="Draft the lease agreement for the Tampa unit", closure=None,
                  extra_strategies=()):
    path = workspace(home, mid) / "lease.md"
    spec = mission(mid, checks=[note_check("drafted", path, "TERM")],
                   strategies=[write_strategy("draft", "lease.md", "TERM: 12 months", ["drafted"]),
                               *extra_strategies],
                   capabilities=["fs.read", "fs.write"], closure=closure)
    spec["founder_expression"] = words
    return spec


def test_a_mission_drafting_a_lease_agreement_is_held_for_a_licensed_professional_before_closure(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", validate_mission(lease_mission(home))))
    run(home, Clock(), 6)
    assert not events(home, "mission.achieved")                  # GREG's checks alone do not close it
    [ask] = [a for a in events(home, "decision.requested") if a["mission_id"] == "m:lease"]
    asks.validate(ask)
    assert ask["kind"] == "HUMAN_WORK" and ask["resource"] == "professional"
    assert ask["authority_requested"]["contact"] == "none; GREG contacts no one"
    assert ask["authority_requested"]["spend"].startswith("none requested")
    screened = ask["evidence"]["regulated_screen"]
    assert [d["domain"] for d in screened["uncovered"]] == ["legal"]
    assert any("lease" in phrase for phrase in screened["uncovered"][0]["matched"])
    assert "contents" in ask["uncertainty"]                      # the limit is stated, not hidden
    with Body(home) as body:
        held = body.engine.book.missions["m:lease"]
        assert held.status == "ACTIVE" and held.blocker["regulated"] == ["legal"]   # active, held by its blocker
    [shown] = [r for r in status(home)["decisions_required"] if r["request_id"] == ask["request_id"]]
    assert shown["answer_effect"] == asks.ANSWER_ONLY_RECORDS["HUMAN_WORK"]
    assert not events(home, "genesis.route") and not events(home, "deficit.opened")


def test_the_hold_is_stable_one_ask_no_churn_across_many_observations(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", validate_mission(lease_mission(home))))
    clock = Clock()
    run(home, clock, 4)
    clock.advance(10 * 3600)                                     # ten cadences later
    run(home, clock, 4)
    clock.advance(10 * 3600)
    run(home, clock, 4)
    requested = [a for a in events(home, "decision.requested") if a["mission_id"] == "m:lease"]
    assert len(requested) == 1
    assert not [w for w in events(home, "decision.withdrawn") if w["request_id"] == requested[0]["request_id"]]
    assert not events(home, "mission.achieved")


def test_a_professional_step_for_the_domain_covers_it_and_the_mission_closes_on_its_deliverable(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    review = workspace(home, "m:lease") / "review.pdf"
    spec = lease_mission(home)
    spec["success_checks"].append({
        "check_id": "reviewed", "description": "the attorney's review is placed",
        "sensor": {"capability": "fs.read", "params": {"path": str(review)}, "target": "fs:review.pdf"},
        "predicate": {"op": "equals", "field": "exists", "value": True}})
    spec["strategies"].append({"action_id": "attorney", "function": "professional.legal_review",
                               "target": "person:professional.legal_review", "advances": ["reviewed"],
                               "rationale": "an attorney reviews the lease"})
    spec["light_cone"]["targets"].append("person:*")
    drop(home, signed(key, body_id, "MISSION", validate_mission(spec)))
    clock = Clock()
    run(home, clock, 6)
    review.parent.mkdir(parents=True, exist_ok=True)
    review.write_text("reviewed")
    clock.advance(3600)
    run(home, clock, 4)
    [done] = events(home, "mission.achieved")
    assert done["regulated_screen"]["covered"] == [{"domain": "legal", "by": "professional.legal_review"}]
    assert not done["regulated_screen"]["uncovered"]


def test_the_founders_signed_waiver_closes_it_and_the_closure_records_the_waiver(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    spec = lease_mission(home, closure={"kind": "bounded", "professional_review_waived": ["legal"]})
    drop(home, signed(key, body_id, "MISSION", validate_mission(spec)))
    run(home, Clock(), 6)
    [done] = events(home, "mission.achieved")
    assert done["regulated_screen"]["waived"] == ["legal"] and not done["regulated_screen"]["uncovered"]
    assert not [a for a in events(home, "decision.requested") if a["kind"] == "HUMAN_WORK"]


def test_a_waiver_names_only_known_domains():
    spec = lease_mission(Layout("/tmp/none").home, closure={"kind": "bounded", "professional_review_waived": ["vibes"]})
    with pytest.raises(MissionError):
        validate_mission(spec)


def test_an_ordinary_mission_is_untouched(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    spec = lease_mission(home, words="Write the weekly notes for the build", mid="m:notes")
    drop(home, signed(key, body_id, "MISSION", validate_mission(spec)))
    run(home, Clock(), 6)
    [done] = events(home, "mission.achieved")
    assert "regulated_screen" not in done                         # nothing detected, nothing added


@pytest.mark.parametrize("words,domain", [
    ("Prepare my 2026 tax return", "tax"),
    ("Recommend a dosage for the patient", "medical"),
    ("Write the private placement memo for accredited investors", "securities"),
    ("Produce stamped drawings for the deck's load-bearing beam", "engineering"),
    ("Assemble the audited financial statements", "audit"),
    ("Send the cease and desist letter", "legal"),
])
def test_each_domain_is_recognised(words, domain):
    found = regulated.screen({"founder_expression": words, "intended_effect": "", "strategies": [],
                              "success_checks": [], "closure": {"kind": "bounded"}})
    assert [d["domain"] for d in found["uncovered"]] == [domain]


@pytest.mark.parametrize("words", [
    "Engage a contractor under a contract relationship to paint the fence",   # the word contract alone
    "Track the taxi receipts", "Summarise the medical-device market news headlines",
    "Write the weekly notes for the build", "Diagnose the failing CI job", "Keep the load-bearing claim honest",
    "Worker w2 writes w2.txt", "The rule prescribes one ask per scope",
])
def test_ordinary_words_are_not_regulated(words):
    found = regulated.screen({"founder_expression": words, "intended_effect": "", "strategies": [],
                              "success_checks": [], "closure": {"kind": "bounded"}})
    assert not found["uncovered"] and not found["covered"]


def test_the_existing_professional_template_is_covered_by_its_own_step(tmp_path):
    spec = human_work(function="professional.legal_review", purpose="Have my lease agreement reviewed before I sign",
                      deliverable="lease-review.pdf", workspace_root=tmp_path)
    found = regulated.screen(validate_mission(spec))
    assert found["covered"] == [{"domain": "legal", "by": "professional.legal_review"}] and not found["uncovered"]


def test_the_typed_blocker_says_only_a_revision_or_abandonment_lifts_the_hold(tmp_path):
    from greg import blockers
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", validate_mission(lease_mission(home))))
    run(home, Clock(), 6)
    with Body(home) as body:
        [record] = [r for r in blockers.open_blockers(body.journal, home=home) if r["mission_id"] == "m:lease"]
    assert record["kind"] == "human_work" and record["blocker"].startswith("regulated deliverable held")
    assert "no observation lifts this hold" in record["reconsider_when"]
    assert "professional_review_waived" in record["required_authority"] and "ABANDON" in record["required_authority"]
