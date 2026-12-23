"""WU-09 (S59.A1): a founder-signed AUTONOMY_GRANT is enforced on a running body, bounded, and ends at once.

Before this change a body refused the AUTONOMY_GRANT kind, so BOUNDED_AUTONOMY was unreachable and a mission asked
the founder to approve the same workspace write every time. Each test runs a real body in a temporary home with a test
founder key (not Alfonso's): signed MISSION, AUTONOMY_GRANT, CAPABILITY_GRANT_REVOKE and BODY_PAUSE commands, the real
mission engine, AuthorityOffice and Gate. The missions name fs.write and the workspace in their light cone with a
read-only ceiling, so a write is outside the cone only by its consequence ceiling: the one thing a grant may admit.
"""
from __future__ import annotations

from dataclasses import asdict
from datetime import timedelta

from autonomy.levels import AutonomyTuple
from greg import autonomy, autonomy_grant
from greg.body import Body
from greg.founder import stamp
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def tuple_(**kw) -> dict:
    base = dict(capability="fs.write", domain="mission-workspace", action="write", resource="text-file",
                target="workspace:*", consequence_class="internal_write", environment="developmental-sandbox",
                budget_usd=0.0, duration="30 days")
    return asdict(AutonomyTuple(**{**base, **kw}))


def grant_body(clock, *, grant_id="g1", days=30, max_uses=50, start=0, **tuple_kw) -> dict:
    now = clock()
    return {"subject": autonomy_grant.BODY_SUBJECT, "tuple": tuple_(**tuple_kw), "level": 5,
            "bounds": {"grant_id": grant_id, "not_before": stamp(now + timedelta(seconds=start)),
                       "expires_at": stamp(now + timedelta(seconds=start, days=days)), "max_uses": max_uses}}


def write_mission(home, mid, *, capabilities=("fs.read", "fs.write"), targets=("fs:*", "workspace:*"),
                  cost_usd=0.0, budget=0.0):
    ws = workspace(home, mid)
    extra = {"cost_usd": cost_usd} if cost_usd else {}
    return mission(mid, checks=[note_check("c", ws / "c.txt", "ok")],
                   strategies=[write_strategy("w", "c.txt", "ok", ["c"], **extra)],
                   capabilities=list(capabilities), targets=targets, ceiling="read_only", budget=budget)


def setup(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    return home, key, body_id, Clock()


def send(home, key, body_id, clock, kind, body, name=None):
    drop(home, signed(key, body_id, kind, body, now=clock()), name)


def run(home, clock, ticks=4):
    with Body(home, clock=clock) as body:
        for _ in range(ticks):
            body.tick()
            clock.advance(1)


def facts(home, kind):
    with Body(home) as body:
        return [e.payload for e in body.journal.replay(kind)]


def rejected(home):
    with Body(home) as body:
        return [r.payload for r in body.ledger.by_type("event") if r.payload.get("type") == "greg.command.rejected"]


def ran(home, mid):
    return [a for a in facts(home, "mission.action") if a["mission_id"] == mid and a["status"] == "DONE"]


def asked(home, mid):
    with Body(home) as body:
        return [r for r in body.engine.book.open_requests() if r.get("mission_id") == mid and r["kind"] == "APPROVAL"]


def granted(home, key, body_id, clock, **kw):
    send(home, key, body_id, clock, "AUTONOMY_GRANT", grant_body(clock, **kw))
    run(home, clock, ticks=1)
    [record] = facts(home, "autonomy.granted")
    return record


def test_with_a_grant_a_matching_write_runs_unasked_and_without_one_it_asks(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:before"))
    run(home, clock)
    assert ran(home, "m:before") == [] and len(asked(home, "m:before")) == 1      # no grant: the founder is asked
    record = granted(home, key, body_id, clock)
    assert record["level"] == 5 and record["max_uses"] == 50
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:after"))
    run(home, clock)
    assert len(ran(home, "m:after")) == 1 and asked(home, "m:after") == []
    assert (workspace(home, "m:after") / "c.txt").read_text() == "ok"
    [used] = facts(home, "autonomy.grant_used")
    assert used["grant_id"] == "g1" and used["mission_id"] == "m:after"
    with Body(home) as body:
        issued = [r.payload for r in body.ledger.by_type("event")
                  if r.payload.get("type") == "greg.authority.grant_issued" and r.payload.get("admitted_by")]
        signed_issue = [r.payload for r in body.ledger.by_type("event") if r.payload.get("type") == "autonomy.issued"]
    assert [i["admitted_by"]["autonomy_grant"] for i in issued] == ["g1"]   # the use names the grant at the Gate
    assert signed_issue[0]["bounds"]["grant_id"] == "g1" and signed_issue[0]["authorization"]["nonce"]
    assert len(asked(home, "m:before")) == 1                                 # an ask already open is not answered
    verdicts = {a["mission_id"]: a for a in facts(home, "mission.appraised")}
    # the separate appraiser re-derives the grant from its signed envelope and accepts the write
    assert verdicts["m:after"]["verdict"] == "VERIFIED", verdicts["m:after"]["findings"]
    assert verdicts["m:after"]["checks"]["approval_boundaries_honored"] is True


def test_a_grant_never_adds_a_capability_target_or_money_the_signed_mission_lacks(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:nocap", capabilities=("fs.read",)))
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:notarget", targets=("fs:*",)))
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:paid", cost_usd=0.5, budget=1.0))
    run(home, clock, ticks=6)
    for mid in ("m:nocap", "m:notarget", "m:paid"):
        assert ran(home, mid) == [] and len(asked(home, mid)) == 1, mid
    assert facts(home, "autonomy.grant_used") == []


def test_a_target_outside_the_grants_pattern_is_asked(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock, target="workspace:notes/*")
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:elsewhere"))
    run(home, clock)
    assert ran(home, "m:elsewhere") == [] and len(asked(home, "m:elsewhere")) == 1


def refused(tmp_path, *, kind="AUTONOMY_GRANT", mutate=None, key_override=None, **kw):
    tmp_path.mkdir(parents=True, exist_ok=True)
    home, key, body_id, clock = setup(tmp_path)
    body = grant_body(clock, **kw)
    if mutate:
        mutate(body)
    drop(home, signed(key_override or key, body_id, kind, body, now=clock()))
    run(home, clock, ticks=1)
    assert facts(home, "autonomy.granted") == []
    with Body(home) as b:
        assert not [r for r in b.ledger.by_type("event") if r.payload.get("type") == "autonomy.issued"]
        assert b.ledger.verify_chain()[0]
    return str(rejected(home)[-1])


def test_an_unbounded_or_out_of_scope_grant_is_refused_whole(tmp_path):
    cases = {   # name -> (arguments, the reason the body gives)
        "no bounds": (dict(mutate=lambda b: b.pop("bounds")), "exactly subject, tuple, level and bounds"),
        "bounds without a use limit": (dict(mutate=lambda b: b["bounds"].pop("max_uses")), "an end date and a use"),
        "a window over 30 days": (dict(days=31), "at most 30 days"),
        "a use limit of 0": (dict(max_uses=0), "max_uses is a whole number"),
        "level A6": (dict(mutate=lambda b: b.update(level=6)), "A5 grants only"),
        "another subject": (dict(mutate=lambda b: b.update(subject="spiffe://uniimente.internal/other")),
                            "for itself"),
        "a production environment": (dict(environment="production"), "developmental-sandbox environment only"),
        "an external class": (dict(consequence_class="external_contact"), "not the lowest local write class"),
        "a read-only class": (dict(consequence_class="read_only", capability="fs.read"), "not the lowest local"),
        "money": (dict(budget_usd=1.0), "unpaid actions only"),
        "a pattern naming everything": (dict(target="*"), "must name a place"),
        "an unknown capability": (dict(capability="nope.write"), "not registered on this body"),
        "a capability that reaches the network": (dict(capability="http.get", consequence_class="read_only"),
                                                  "not the lowest local"),
    }
    for i, (name, (case, reason)) in enumerate(cases.items()):
        why = refused(tmp_path / str(i), **case)
        assert reason in why, (name, why)


def test_a_device_key_cannot_sign_it_and_a_replay_issues_nothing_twice(tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    refused(tmp_path / "other", key_override=Ed25519PrivateKey.generate())      # not an enrolled founder key
    (tmp_path / "replay").mkdir()
    home, key, body_id, clock = setup(tmp_path / "replay")
    envelope = signed(key, body_id, "AUTONOMY_GRANT", grant_body(clock), now=clock())
    drop(home, envelope, "a.json")
    run(home, clock, ticks=1)
    drop(home, envelope, "b.json")
    run(home, clock, ticks=1)
    assert len(facts(home, "autonomy.granted")) == 1
    send(home, key, body_id, clock, "AUTONOMY_GRANT", grant_body(clock))            # same grant id, new signature
    run(home, clock, ticks=1)
    assert len(facts(home, "autonomy.granted")) == 1 and "already exists" in str(rejected(home)[-1])


def test_the_last_use_exhausts_it_and_the_next_write_is_asked(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock, max_uses=1)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:one"))
    run(home, clock)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:two"))
    run(home, clock)
    assert len(ran(home, "m:one")) == 1 and ran(home, "m:two") == [] and len(asked(home, "m:two")) == 1
    with Body(home, clock=clock) as body:
        [row] = autonomy_grant.report(body.journal, clock())
    assert row["state"] == "EXHAUSTED" and row["uses"] == 1, row


def test_expiry_ends_it(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock, days=1)
    clock.advance(86400 + 1)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:late"))
    run(home, clock)
    assert ran(home, "m:late") == [] and len(asked(home, "m:late")) == 1


def test_a_grant_not_yet_begun_admits_nothing(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock, start=3600)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:early"))
    run(home, clock)
    assert ran(home, "m:early") == [] and len(asked(home, "m:early")) == 1


def test_a_revocation_ends_it_at_once_and_for_good(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock)
    send(home, key, body_id, clock, "CAPABILITY_GRANT_REVOKE", {"grant_id": "g1", "reason": "test revocation"})
    run(home, clock, ticks=1)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:revoked"))
    run(home, clock)
    assert ran(home, "m:revoked") == [] and len(asked(home, "m:revoked")) == 1
    with Body(home, clock=clock) as body:
        [row] = autonomy_grant.report(body.journal, clock())
    assert row["state"] == "REVOKED" and row["ended_by"] == "test revocation"


def test_a_pause_ends_it_and_a_resume_does_not_bring_it_back(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock)
    send(home, key, body_id, clock, "BODY_PAUSE", {})
    run(home, clock, ticks=1)
    send(home, key, body_id, clock, "BODY_RESUME", {})
    run(home, clock, ticks=1)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:resumed"))
    run(home, clock)
    assert ran(home, "m:resumed") == [] and len(asked(home, "m:resumed")) == 1
    with Body(home, clock=clock) as body:
        assert autonomy_grant.report(body.journal, clock())[0]["state"] == "ENDED"


def test_one_ineffective_run_in_its_tuple_ends_it_before_the_next_dispatch_and_a_restart_keeps_it_ended(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock)
    ws = workspace(home, "m:bad")
    send(home, key, body_id, clock, "MISSION", mission(
        "m:bad", checks=[note_check("c", ws / "c.txt", "ok")],
        strategies=[write_strategy("w-bad", "c.txt", "wrong", ["c"]), write_strategy("w-good", "c.txt", "ok", ["c"])],
        capabilities=["fs.read", "fs.write"], ceiling="read_only"))
    run(home, clock, ticks=6)
    actions = [a["action_id"] for a in ran(home, "m:bad")]
    assert actions == ["w-bad"]                                     # the first ran under the grant and changed nothing
    assert len(facts(home, "autonomy.grant_used")) == 1             # w-good was not admitted under the ended grant
    assert [r["action_id"] for r in asked(home, "m:bad")] == ["w-good"]
    for _ in range(2):                                              # a restart re-derives the same ended state
        with Body(home, clock=clock) as body:
            [row] = autonomy_grant.report(body.journal, clock())
            assert row["state"] == "ENDED" and "ineffective" in row["ended_by"]


def test_the_earned_report_lists_grants_and_a_grant_grants_nothing_until_signed(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    with Body(home, clock=clock) as body:
        assert autonomy.report(body.journal)["grants"] == []
    granted(home, key, body_id, clock)
    with Body(home, clock=clock) as body:
        head = body.ledger.head
        report = autonomy.report(body.journal, now=clock())
        assert body.ledger.head == head                              # read-only
    [row] = report["grants"]
    assert row["grant_id"] == "g1" and row["state"] == "ACTIVE" and row["level"] == "A5"
    assert "ACTIVE founder-signed AUTONOMY_GRANT" in report["thresholds"]["BOUNDED_AUTONOMY"]


def test_a_founder_stop_ends_it_and_the_next_boot_does_not_bring_it_back(tmp_path):
    home, key, body_id, clock = setup(tmp_path)
    granted(home, key, body_id, clock)
    send(home, key, body_id, clock, "BODY_STOP", {})
    run(home, clock, ticks=1)
    (home / "STOP").unlink()                     # the founder restarts it (`greg run --clear-stop`)
    send(home, key, body_id, clock, "MISSION", write_mission(home, "m:after-stop"))
    run(home, clock)
    assert ran(home, "m:after-stop") == [] and len(asked(home, "m:after-stop")) == 1
    with Body(home, clock=clock) as body:
        [row] = autonomy_grant.report(body.journal, clock())
    assert row["state"] == "ENDED" and row["ended_by"] == "stopped after the grant"
