"""Goal Gravity retention on a GREG body references GREG's one registry; it never registers, runs or widens (J.G5).

In-process Body with a test clock (SANDBOX); the founder key is a per-test key. The real-process scenario,
with the later mission, the restart and the ablations, is tests/integration/test_greg_retained_capability_process.py.
"""
from __future__ import annotations

import copy

import pytest

from capabilities.genome import AuthorityEnvelope, CapabilityGenome
from egregore.goals import GoalSpec, PlanNode, WakeCondition
from egregore.retained_procedures import ProceduralRetention, RetainedAsset, RetentionError
from greg import goal_gravity as gg
from greg.body import Body
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_genesis_builder import GOOD, WRONG
from tests.unit.test_greg_genesis_capability_dividend import FIRST_COUNT, FIRST_DOC, PricedBuilder, _spec


def goal_payload(missions, ceiling="read_only"):
    mid = missions[0]
    spec = GoalSpec.build(
        founder_intent="keep the runbook honest", desired_state="open items known", priority=2,
        authority={"authorized_by": "x", "authorization_ref": "x", "legal_principal": "alfonso_lopez",
                   "max_consequence_class": ceiling}, time_horizon="weeks",
        plan=[PlanNode.build(node_id="count", outcome="open items counted", gate="none",
                             sbm=f"{mid}.open-items-counted", sbm_direction="eq", sbm_target=True, interventions=())],
        wake_conditions=(WakeCondition.build(kind="subject", match=mid),), review_cadence_seconds=7 * 86400)
    return {"goal": {k: v for k, v in spec.to_dict().items() if k not in gg.DERIVED_GOAL_FIELDS},
            "missions": list(missions), "max_consequence_class": ceiling}


def formed(tmp_path, *, goal_missions=("m:first",), revoke_first=False, ticks=6):
    """Mission A forms markdown.unchecked_count through Genesis; a goal binds ``goal_missions``."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    home, key, body_id, data = make_body(tmp_path)
    # Missions and goal land in the same first ingest (the MISSIONs first by name), so the goal binds its missions
    # before any of them can run: a mission the formed capability serves closes in its first tick.
    drop(home, signed(key, body_id, "MISSION", _spec(data, "m:first", FIRST_DOC, FIRST_COUNT)), name="0-first.json")
    if "m:other" in goal_missions:
        drop(home, signed(key, body_id, "MISSION", _spec(data, "m:other", FIRST_DOC, FIRST_COUNT, budget=0.0)),
             name="1-other.json")
    drop(home, signed(key, body_id, "GOAL", goal_payload(list(goal_missions))), name="2-goal.json")
    clock = Clock()
    body = Body(home, clock=clock, builder=PricedBuilder(WRONG, GOOD, identity="static-test")).open()
    body.boot()
    clock.advance(30)
    body.tick()
    [gid] = gg.binding_for(body).loop.registry.goals()
    if revoke_first:
        body.close()
        drop(home, signed(key, body_id, "GOAL_CONTROL", {"goal_id": gid, "kind": "revoke"}))
        body = Body(home, clock=clock, builder=PricedBuilder(WRONG, GOOD, identity="static-test")).open()
        body.boot()
    for _ in range(ticks):
        clock.advance(30)
        body.tick()
    return body, gid, (home, key, body_id, clock)


def retained(body):
    return [r.payload["retention"] for r in body.ledger.by_type(ProceduralRetention.ASSET_RECORD)]


def test_a_goal_retains_the_formed_capability_only_after_its_mission_is_appraised_verified(tmp_path):
    body, gid, _ = formed(tmp_path)
    try:
        [record] = retained(body)
        [verdict] = [e for e in body.journal.replay("mission.appraised") if e.payload["mission_id"] == "m:first"]
        assert verdict.payload["verdict"] == "VERIFIED" and record["outcome_ref"] == verdict.event_id
        assert record["goal_id"] == gid
        [asset] = record["assets"]
        cid = asset["implementation"]["capability_id"]
        assert body.registry.state[cid] == "ATTACHED" and asset["capability"]["name"] == cid
        assert asset["implementation"]["manifest_digest"] == body.registry.manifests[cid].digest()
        key = record["capabilities_registered"][0]
        retention = gg.binding_for(body).loop.retention
        assert retention.accepted(key)["kind"] == "registered"
        # Retention never runs it: only the body's own path (MissionEngine -> AuthorityOffice -> Gate) does.
        with pytest.raises(RetentionError, match="only the host's own execution path"):
            retention.executor(key)(object())
        # Idempotent: more ticks retain nothing more.
        clock = body.clock
        for _ in range(3):
            clock.advance(30)
            body.tick()
        assert len(retained(body)) == 1
    finally:
        body.close()


def test_a_revoked_goal_retains_nothing_and_a_goal_retains_only_its_own_missions_outcomes(tmp_path):
    body, _, _ = formed(tmp_path / "revoked", revoke_first=True)
    try:
        assert [e for e in body.journal.replay("mission.appraised") if e.payload["verdict"] == "VERIFIED"]
        assert retained(body) == []
    finally:
        body.close()
    body, _, _ = formed(tmp_path / "other", goal_missions=("m:other",))
    try:
        assert [e for e in body.journal.replay("deficit.resolved") if e.payload["mission_id"] == "m:first"]
        assert retained(body) == []                       # m:first was served, but the goal does not bind it
    finally:
        body.close()


def test_a_detached_or_changed_implementation_is_no_longer_accepted_and_the_record_stays(tmp_path):
    body, gid, (home, key, body_id, clock) = formed(tmp_path)
    [record] = retained(body)
    cap_key, cid = record["capabilities_registered"][0], record["assets"][0]["implementation"]["capability_id"]
    body.close()
    drop(home, signed(key, body_id, "CAPABILITY_DETACH", {"capability_id": cid}))
    with Body(home, clock=clock) as body:
        body.boot()
        clock.advance(30)
        body.tick()
        retention = gg.binding_for(body).loop.retention
        assert body.registry.state[cid] == "DETACHED"
        assert retention.accepted(cap_key) is None          # your detach is respected; nothing re-attaches it
        assert len(retained(body)) == 1                      # the history stands


def test_a_forged_or_unusable_registered_implementation_is_never_accepted_or_registered(tmp_path):
    body, gid, _ = formed(tmp_path)
    try:
        [record] = retained(body)
        retention = gg.binding_for(body).loop.retention
        loop_registry = gg.binding_for(body).loop.registry
        [asset] = record["assets"]
        # A record naming another qualification than the one that admitted the implementation: never accepted.
        forged = copy.deepcopy(asset)
        forged["implementation"]["qualification_ref"] = "not-the-qualification"
        cap = dict(forged["capability"])
        genome = CapabilityGenome(authority=AuthorityEnvelope(**cap.pop("authority")), **cap)
        assert retention._acceptance(genome, forged["implementation"])[-2]["passed"] is False
        # The host never registers a capability: an implementation GREG's registry does not hold usable is refused.
        ghost = copy.deepcopy(asset)
        ghost["capability"]["name"] = ghost["implementation"]["capability_id"] = "built.ghost.000000000000"
        with pytest.raises(ValueError, match="registers nothing|fails its acceptance"):
            retention.retain(goal_id=gid, outcome_ref=record["outcome_ref"], what_worked=["x"], now=body.clock(),
                             assets=[RetainedAsset.build(kind="capability", name="ghost", description="d",
                                                        capability=ghost["capability"],
                                                        implementation=ghost["implementation"])])
        with pytest.raises(ValueError, match="registers nothing"):
            gg._Genomes(body.registry).register(genome)
        # An outcome that is not this goal's verified achievement binds nothing: retention refuses it.
        with pytest.raises(ValueError, match="not a verified outcome"):
            retention.retain(goal_id=gid, outcome_ref=record["assets"][0]["evidence_refs"][1], what_worked=["x"],
                             now=body.clock(), assets=[])
        assert loop_registry.state(gid).status != "revoked"
    finally:
        body.close()
