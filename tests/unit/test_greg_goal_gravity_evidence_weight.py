"""Mission F, gap G3: on-topic evidence is weighed before it wakes a goal (board #96, 2026-12-15).

Evidence that names a goal's subject wakes it only when it is worth waking for: attributed or verified (not
untrusted), at least ``MIN_WAKE_CONFIDENCE`` confident, and inside the goal's own evidence window
(``intersection_window_seconds``). Evidence that falls short is still integrated (the world model keeps it,
relevance memory scores it) but its verdict is "not woken", with the reason. Each case runs on a
real Body: the crafted signal rides the body's own sensed signals through ``_tick``, the body-hosted loop and
its ``BodyRelevanceRouter``. The turn's result lists held evidence under ``evidence_held``.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from egregore.contracts import SignalEnvelope
from greg import goal_gravity as gg
from greg.journal import iso
from tests.unit.test_greg_goal_gravity import MID, World, fast  # noqa: F401  (fixture)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def _signal(world, *, trust="attributed", confidence=1.0, age=timedelta(0), tag="x"):
    at = world.clock.now - age
    return SignalEnvelope.build(
        source="test.sensor", source_event_id=f"reading:{tag}", observed_at=iso(at),
        payload={"observations": [{"subject": MID, "attribute": "d", "value": False, "confidence": confidence}]},
        evidence_refs=("sha256:" + "0" * 64,), trust_level=trust)


def _tick_with(world, monkeypatch, *signals):
    """One real Body tick whose sensed signals also carry ``signals`` (as a sensor on the body would)."""
    real = gg._sense

    def sensed(body, loop, cursor):
        out, end = real(body, loop, cursor)
        return out + list(signals), end

    monkeypatch.setattr(gg, "_sense", sensed)
    try:
        return world.tick()[0]["gravity"]
    finally:
        monkeypatch.setattr(gg, "_sense", real)


def _dormant_goal(world):
    gid, _ = world.start()
    world.tick(3)
    assert world.registry().state(gid).status != "awake"
    return gid


WINDOW = 30 * 86400          # GoalSpec.build's default intersection_window_seconds (the test goal keeps it)


@pytest.mark.parametrize("weak, why", [
    (dict(trust="untrusted"), "untrusted"),
    (dict(confidence=0.2), "confidence"),
    (dict(age=timedelta(seconds=WINDOW + 3600)), "stale"),
], ids=["untrusted", "low-confidence", "stale"])
def test_weak_on_topic_evidence_is_kept_but_wakes_nothing(world, fast, monkeypatch, weak, why):
    gid = _dormant_goal(world)
    gravity = _tick_with(world, monkeypatch, _signal(world, **weak))
    assert gid not in gravity.get("woken", []), gravity
    assert world.registry().state(gid).status != "awake"
    with world.body() as b:
        loop = gg.binding_for(b).loop
        experience = next(e for e in loop.world.experiences() if e.signal_id == _signal(world, **weak).signal_id)
        assert gid in experience.goal_relevance          # integrated and scored for the goal: kept, not woken
        assert gid not in experience.effects["attention"]
    held = [h for h in gravity.get("evidence_held", []) if h["goal_id"] == gid]
    assert held and why in held[0]["why"], gravity


def test_fresh_attributed_on_topic_evidence_wakes_the_goal_exactly_once(world, fast, monkeypatch):
    gid = _dormant_goal(world)
    strong = _signal(world, tag="strong")
    first = _tick_with(world, monkeypatch, strong)
    assert gid in first["woken"], first
    world.tick(3)                                              # later turns: the body never re-senses a reading
    with world.body() as b:
        wakes = [r for r in b.ledger.by_type("egregore.goal_transition")
                 if r.payload.get("goal_id") == gid and r.payload["reason"].startswith("wake:")
                 and strong.signal_id in (r.payload.get("signal_ids") or [])]
    assert len(wakes) == 1, wakes


def test_an_untrusted_reading_does_not_outvote_a_weak_trusted_one(world, fast, monkeypatch):
    """Weighing is per observation: one signal carrying an untrusted on-topic reading and an attributed off-topic
    one wakes nothing, because the only reading that names the goal is the untrusted one."""
    gid = _dormant_goal(world)
    mixed = SignalEnvelope.build(
        source="test.sensor", source_event_id="reading:mixed", observed_at=iso(world.clock.now),
        payload={"observations": [
            {"subject": MID, "attribute": "d", "value": False, "confidence": 1.0, "trust_level": "untrusted"},
            {"subject": "elsewhere", "attribute": "x", "value": 1, "confidence": 1.0}]},
        evidence_refs=("sha256:" + "1" * 64,), trust_level="attributed")
    gravity = _tick_with(world, monkeypatch, mixed)
    assert gid not in gravity.get("woken", []), gravity


def test_stale_intake_that_names_the_goal_is_held(world, fast, monkeypatch):
    """Intake keeps its content-judged route (test_untrusted_intake_can_wake_a_goal_but_never_clear_its_gate), but
    an item observed before the goal's evidence window is held. Old by both clocks: the turn's and the host's."""
    gid = _dormant_goal(world)
    old = world.clock.now - timedelta(seconds=WINDOW + 3600)
    intake = SignalEnvelope.build(
        source="greg.body", source_event_id="intake:old", observed_at=iso(old),
        payload={"observations": [], "tags": ["ops"], "domain": "ops", "intake": True, "about": [MID],
                 "matched_terms": ["watch"]},
        evidence_refs=("sha256:" + "2" * 64,), trust_level="untrusted")
    gravity = _tick_with(world, monkeypatch, intake)
    assert gid not in gravity.get("woken", []), gravity
    held = [h for h in gravity.get("evidence_held", []) if h["goal_id"] == gid]
    assert held and "stale intake" in held[0]["why"], gravity


def test_a_body_clock_ahead_of_the_host_does_not_hold_fresh_intake(world, fast):
    """The two-clock case: intake is stamped on the host's clock. A Body clock a year ahead must not read it as
    a year old; the goal still wakes on it."""
    gid = _dormant_goal(world)
    world.clock.advance(365 * 86400)
    world.tick()                                              # the review cadence fires here; let it settle
    world.tick(2)
    world.ingest("ops", f"{MID} needs a look")
    gravity = world.tick()[0]["gravity"]
    assert gid in gravity["woken"], gravity
    assert not [h for h in gravity.get("evidence_held", []) if h["goal_id"] == gid]


def test_a_signal_whose_readings_all_fall_short_does_not_wake_on_its_domain(world, fast, monkeypatch):
    """The goal also wakes on domain "ops". A signal on that domain whose only reading is untrusted wakes nothing:
    its weakness is the signal's, not just the reading's."""
    gid = _dormant_goal(world)
    weak = SignalEnvelope.build(
        source="test.sensor", source_event_id="reading:ops", observed_at=iso(world.clock.now),
        payload={"observations": [{"subject": MID, "attribute": "d", "value": False, "confidence": 1.0}],
                 "domain": "ops"},
        evidence_refs=("sha256:" + "3" * 64,), trust_level="untrusted")
    gravity = _tick_with(world, monkeypatch, weak)
    assert gid not in gravity.get("woken", []), gravity
