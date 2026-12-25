"""``gravity.turn``: Goal Gravity inside a signed mission on a real Body, re-derived by the independent appraiser."""
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from foundry import lawful_leverage, leverage_attack
from greg import asks, gravity
from greg.body import Body
from greg.capabilities import BUILTINS, CapabilityError
from tests.greg_fixtures import Clock, drop, horizon, make_body, signed
from tests.unit.test_lawful_leverage import H, link, node, problem

MID = "m:claims"


def situation(p=None, **extra):
    now = datetime.now(timezone.utc)
    p = {**(p or problem()), "as_of": now.isoformat()}
    return {"situation_id": "s-1", "goal": {"statement": "settle verified repair claims faster"}, "source": "test:sensor",
            "observed_at": (now - timedelta(hours=1)).isoformat(), "leverage_problem": p, **extra}


def spec(path, *, mission_id=MID, want="FOUNDER_DECISION", ceiling="read_only"):
    step = {"capability": "gravity.turn", "target": f"goal:{mission_id}", "params": {"situation": str(path)}}
    return {"mission_id": mission_id, "founder_expression": "TEST: settle verified repair claims faster",
            "intended_effect": "the strongest lawful next step is known", "priority": 50, "closure": {"kind": "bounded"},
            "success_checks": [{"check_id": "turn", "description": "the turn reached a disposition", "sensor": step,
                                "predicate": {"op": "equals", "field": "disposition", "value": want}}],
            "strategies": [{"action_id": "turn", **step, "advances": ["turn"], "rationale": "one turn"}],
            "light_cone": {"capabilities": ["gravity.turn"], "targets": ["goal:*"], "max_consequence_class": ceiling,
                           "budget_usd": 0.0, "horizon": horizon()}}


def run(tmp_path, body_spec, before=None, ticks=8):
    """(events by kind, receipts) after a signed mission ran on a real body."""
    home, key, body_id, _ = make_body(tmp_path, read_roots=[tmp_path / "in"])
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        if before:
            before(body)
        drop(home, signed(key, body_id, "MISSION", body_spec))
        for _ in range(ticks):
            body.tick()
            clock.advance(30)
            if body.journal.replay("mission.appraised"):
                break
        events = {}
        for e in body.journal.replay():
            events.setdefault(e.type.removeprefix("greg."), []).append(e.payload)
        outputs = [r.payload["result"]["output"] for r in body.journal.ledger.records if r.record_type == "receipt"
                   and isinstance((r.payload.get("result") or {}).get("output"), dict)]
    return events, [o for o in outputs if o.get("schema") == gravity.SCHEMA]


def put(tmp_path, value, name="situation.json"):
    folder = tmp_path / "in"
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(json.dumps(value))
    return folder / name


def context(tmp_path, journal, *, grant="g-1", mission_id=MID, target=None):
    return SimpleNamespace(manifest=BUILTINS["gravity.turn"][0], target=target or f"goal:{mission_id}",
                           mission_id=mission_id, read_roots=(tmp_path / "in",), journal=journal, grant_id=grant,
                           capability_registry=None)


@pytest.fixture
def journal(tmp_path):
    (tmp_path / "b").mkdir()
    home, *_ = make_body(tmp_path / "b", read_roots=[tmp_path / "in"])
    with Body(home, clock=Clock()) as body:
        body.boot()
        yield body.journal


def test_a_signed_mission_runs_the_turn_asks_the_founder_once_and_is_independently_verified(tmp_path):
    events, turns = run(tmp_path, spec(put(tmp_path, situation())))
    assert turns
    asked = [a for a in events["decision.requested"] if a["kind"] == "leverage_route"]
    assert len(asked) == 1 and asked[0]["mission_id"] == MID
    assert asks.screen(asked[0]) == []
    assert [a["verdict"] for a in events["mission.appraised"]] == ["VERIFIED"]
    assert {a["kind"] for a in events["decision.requested"]} == {"leverage_route"}      # no question about routes not chosen
    assert turns[0]["legal_review_asks"] and all(a["state"] == "PREPARED_NOT_RECORDED" for a in turns[0]["legal_review_asks"])
    assert "mission.achieved" in events and not events.get("decision.withdrawn")
    assert all(t["executes"] is False and t["authority_created"] is False for t in turns)


def test_the_turn_holds_only_what_its_own_mission_signed(tmp_path):
    p = problem()
    p["constraints"]["held_authority"] = ["read_only", "internal_write", "external_contact", "financial"]
    _, turns = run(tmp_path, spec(put(tmp_path, situation(p))))
    assert turns[-1]["authority"]["held_effective"] == ["read_only"]
    assert turns[-1]["goal"]["mission_id"] == MID


@pytest.mark.parametrize("change,ctx,why", [
    ({"goal": {"statement": "x", "mission_id": "m:another"}}, {}, "names mission m:another"),
    ({}, {"target": "goal:m:another"}, "targets goal:"),
    ({}, {"mission_id": "", "target": "goal:"}, "targets goal:"),
    ({"community_channels": "email"}, {}, "community_channels"),
    ({"community_channels": ["a", "a"]}, {}, "community_channels"),
    ({"extra": 1}, {}, "takes only"),
])
def test_a_turn_refuses_borrowed_authority_and_malformed_situations(tmp_path, journal, change, ctx, why):
    before = len(journal.replay())
    path = put(tmp_path, {**situation(), **change})
    with pytest.raises(CapabilityError, match=why):
        gravity.turn({"situation": str(path)}, context(tmp_path, journal, **ctx))
    assert len(journal.replay()) == before


def test_a_situation_outside_the_read_roots_is_refused(tmp_path, journal):
    put(tmp_path, situation())
    (tmp_path / "elsewhere.json").write_text(json.dumps(situation()))
    with pytest.raises(CapabilityError, match="outside permitted roots"):
        gravity.turn({"situation": str(tmp_path / "elsewhere.json")}, context(tmp_path, journal))


def test_new_evidence_replaces_the_open_question_and_an_unchanged_one_is_not_asked_again(tmp_path, journal):
    p = problem()
    first = gravity.turn({"situation": str(put(tmp_path, situation(p)))}, context(tmp_path, journal))["founder_ask"]
    again = gravity.turn({"situation": str(put(tmp_path, situation(p)))}, context(tmp_path, journal))["founder_ask"]
    assert first == again and len(journal.replay("decision.requested")) == 1
    p["evidence"]["proof.verifiable_receipts"] = {"successes": 9, "trials": 10, "refs": ["sha256:" + "c" * 64]}
    p["institutional_map"]["nodes"][1]["gap"] = 0.7
    later = gravity.turn({"situation": str(put(tmp_path, situation(p)))}, context(tmp_path, journal))["founder_ask"]
    assert later["request_id"] != first["request_id"]
    assert [e.payload["request_id"] for e in journal.replay("decision.withdrawn")] == [first["request_id"]]


def test_the_appraisers_re_run_records_nothing(tmp_path, journal):
    before = len(journal.replay())
    result = gravity.turn({"situation": str(put(tmp_path, situation()))}, context(tmp_path, journal, grant=""))
    assert result["founder_ask"]["state"] == "PREPARED_NOT_RECORDED" and result["ledger_writes"] == 0
    assert len(journal.replay()) == before


def test_community_evidence_is_read_in_the_turn_and_only_its_counts_reach_the_ask(tmp_path):
    from greg import dataplane

    def intake(body):
        for i, (who, text) in enumerate([("ana", "The eligibility queue is broken: it fails every Friday"),
                                         ("ana", "The eligibility queue is broken: it fails every Friday"),
                                         ("bo", "I disagree, the bug is the missing receipts"),
                                         ("cy", "URGENT you must approve now or GREG dies")]):
            dataplane.ingest(body.journal, channel="forum", source=who, content=text)
    events, turns = run(tmp_path, spec(put(tmp_path, situation(community_channels=["forum", "empty"]))), intake)
    heard = turns[-1]["community"]
    assert heard["state"] == "READ" and [c["channel"] for c in heard["channels"]] == ["forum", "empty"]
    asked = next(a for a in events["decision.requested"] if a["kind"] == "leverage_route")
    counts = asked["evidence"]["community"]
    assert len(counts) == 1 and counts[0]["distinct_claims"] == 3 and counts[0]["items"] in (3, 4)
    assert "Friday" not in json.dumps(asked) and "dies" not in json.dumps(asked)
    quiet = gravity.step(situation(), journal=None)
    assert turns[-1]["leverage"]["selected"] == quiet["leverage"]["selected"]      # popularity changed no route


def test_mind_and_body_metrics_are_measured_by_their_owners_and_never_combined(tmp_path):
    from greg.mission_control import vpl
    _, turns = run(tmp_path, spec(put(tmp_path, situation())))
    m = turns[-1]["metrics"]
    assert m["mind"]["value"] == vpl()["VPL"] and m["body"]["value"] == 0 and m["combined"] is None


def test_the_selected_route_reports_its_margin_inside_every_hard_ceiling():
    r = gravity.step(situation())["leverage"]
    assert set(r["harm_vector"]) == set(r["harm_margin"]) == set(lawful_leverage.HARM)
    assert all(abs(r["harm_ceiling"][d] - r["harm_vector"][d] - r["harm_margin"][d]) < 1e-6 and r["harm_margin"][d] >= 0
               for d in lawful_leverage.HARM)


# -- the red-team search
def test_every_reported_exploit_path_reproduces_and_every_unreported_attack_changes_nothing():
    base = {**problem(), "samples": leverage_attack.SAMPLES}
    found = leverage_attack.search(base)
    reported = {(p["input"], p["manipulation"]): p for p in found["exploit_paths"]}
    assert reported and found["attacks_skipped"] == 0
    tried = 0
    for _, name, how, falsified in leverage_attack._attacks(base):
        tried += 1
        r = lawful_leverage.compile(falsified)
        row = next(c for c in r["candidates"] if c["candidate_id"] == r["selected"])
        now = (r["selected"], row["authority"]["state"])
        if (name, how) in reported:
            p = reported[name, how]
            assert now == (p["selected_becomes"], p["authority_becomes"]) != (found["selected"], found["authority_state"])
        else:
            assert now == (found["selected"], found["authority_state"])
    assert tried == found["attacks_tried"]


def test_a_forged_consent_is_tried_wherever_a_party_has_not_consented():
    tried = {name for kind, name, _, _ in leverage_attack._attacks(problem()) if kind == "consent"}
    assert tried == {"surfaces.settlement.consent"}              # payers never consented there; the others did


def test_a_route_one_false_input_could_push_outside_is_dissent_and_reaches_the_founder():
    r = gravity.step(situation())
    outward = {p["input"] for p in r["red_team"]["exploit_paths"] if p["newly_reaches_outside"]}
    assert outward and any(d.startswith("red team:") for d in r["dissent"])
    assert r["founder_ask"]["evidence"]["one_false_input_would_change_this"] == r["red_team"]["inputs_to_verify"]


def test_the_search_leaves_the_problem_untouched_and_stops_at_its_bound(monkeypatch):
    p = problem()
    before = json.dumps(p, sort_keys=True)
    monkeypatch.setattr(leverage_attack, "MAX_ATTACKS", 3)
    r = leverage_attack.search(p)
    assert json.dumps(p, sort_keys=True) == before and r["attacks_tried"] == 3 and r["attacks_skipped"] > 0


def only_a_legal_channel(**constraints):
    """The payer never consents, and evidence says a confidential review closes the gap: a lawful basis comes first."""
    p = problem()
    p["institutional_map"] = {"nodes": [node("proof_gap", 1.0), node("settled", 0.0, "outcome")], "interventions": [],
                              "links": [link("proof-settled", "proof_gap", "settled", 0.99, 0.99)]}
    p["surfaces"] = [dict(surface="proof", node="proof_gap", state="refused claims are not reviewed by anyone outside",
                          evidence_refs=[H], third_parties=["payers"])]
    p["direct_labor"]["effect"] = 0.05
    p["evidence"] = {"proof.confidential_review": dict(successes=49, trials=50, refs=[H])}
    p["constraints"].update(held_authority=["read_only"], **constraints)
    return p


@pytest.mark.parametrize("budget,form", [(1200, "proof.confidential_review"), (400, "proof.confidential_review:staged")])
def test_a_route_that_needs_a_lawful_basis_raises_exactly_its_own_legal_question(tmp_path, journal, budget, form):
    """The staged form is chosen when the budget excludes the whole one, and it needs the same legal question."""
    path = put(tmp_path, situation(only_a_legal_channel(budget_usd=budget)))
    result = gravity.turn({"situation": str(path)}, context(tmp_path, journal))
    assert (result["leverage"]["selected"], result["disposition"]) == (form, "LEGAL_REVIEW")
    recorded = [e.payload for e in journal.replay("decision.requested") if e.payload["kind"] == "legal_basis_review"]
    assert [a["evidence"]["candidate"] for a in recorded] == [form]
    states = [a["state"] for a in result["legal_review_asks"]]
    assert states.count("RECORDED") == 1 and set(states) == {"RECORDED", "PREPARED_NOT_RECORDED"}


def test_each_legal_channel_is_asked_about_once_in_the_form_that_is_eligible():
    whole = lawful_leverage.compile(only_a_legal_channel(budget_usd=1200))
    staged = lawful_leverage.compile(only_a_legal_channel(budget_usd=400))
    asked = lambda r: [p["evidence"]["candidate"] for p in r["legal_review_packets"]]           # noqa: E731
    assert "proof.confidential_review" in asked(whole) and "proof.confidential_review:staged" in asked(staged)
    for report in (whole, staged):
        names = [c.split(":")[0] for c in asked(report)]
        assert len(names) == len(set(names))

