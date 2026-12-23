"""One signed, bounded, revocable grant over reviewed read-only methods (founder directive 2026-11-22, item 2).

Reproduced first, on #196 9b931994: a signed read-only mission whose two checks need two withheld cognition
families (minimax and crowd labelling, both VERIFIED, built and qualified) stops on an attach ask, and after the
founder attaches one family it stops again on the other. With one CAPABILITY_GRANT covering both, the same mission
closes with no attach ask. Revocation and expiry detach what the grant attached, across a restart; a grant cannot
cover anything that spends, sends, publishes, writes or reads credentials, and a device key cannot sign one.
"""
from datetime import timedelta

import pytest

from greg.body import Body
from greg.founder import FounderAuthError
from greg.journal import iso
from greg.missions import MissionError
from tests.greg_fixtures import Clock, drop, make_body, mission, signed

pytest.importorskip("z3")

GAME = {"problem_id": "grant:game", "operation": "minimax", "data": {"payoffs": [[1, -1], [-1, 1]]}}
LABELS = [{"item_id": f"i{i}", "observer_id": f"o{j}", "independence_group": f"g{j}", "label": "a"}
          for i in range(3) for j in range(3)]
CROWD = {"problem_id": "grant:crowd", "operation": "crowd_label", "data": {"classes": ["a", "b"], "labels": LABELS}}
FAMILIES = ("cognition.game", "cognition.crowd")


def two_family_mission(mid="m:two-families"):
    checks = [{"check_id": "value", "description": "minimax value of matching pennies",
               "sensor": {"capability": "cognition.solve", "target": "cognition:game", "params": GAME},
               "predicate": {"op": "equals", "field": "output.value", "value": 0}},
              {"check_id": "labelled", "description": "crowd labels aggregated",
               "sensor": {"capability": "cognition.solve", "target": "cognition:crowd", "params": CROWD},
               "predicate": {"op": "equals", "field": "output.labels.i0", "value": "a"}}]
    strategies = [{"action_id": "game", "capability": "cognition.solve", "target": "cognition:game", "params": GAME,
                   "advances": ["value"], "rationale": "bounded numeric minimax"},
                  {"action_id": "crowd", "capability": "cognition.solve", "target": "cognition:crowd",
                   "params": CROWD, "advances": ["labelled"], "rationale": "aggregate the observers' labels"}]
    return mission(mid, checks=checks, strategies=strategies, capabilities=["cognition.solve"],
                   targets=("cognition:*",), ceiling="read_only")


def attach_asks(body):
    return [e.payload for e in body.journal.replay("decision.requested") if e.payload["kind"] == "CAPABILITY_ATTACH"]


def run(body, clock, mid, ticks=8):
    for _ in range(ticks):
        body.tick()
        if body.engine.book.missions[mid].status == "ACHIEVED":
            break
        clock.advance(31)
    return body.engine.book.missions[mid].status


def grant_body(body, clock, caps=FAMILIES, *, gid="reviewed-read-only", days=7, uses=50, start=None):
    start = start or clock()
    return {"grant_id": gid, "capabilities": {c: body.registry.manifests[c].digest() for c in caps},
            "data_classes": [], "not_before": iso(start), "expires_at": iso(start + timedelta(days=days)),
            "max_uses": uses, "purpose": "read-only cognition for delegated analysis"}


def test_without_a_grant_each_withheld_method_is_its_own_founder_interruption(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", two_family_mission()))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        assert run(body, clock, "m:two-families", ticks=3) != "ACHIEVED"
        first = attach_asks(body)
        assert first and set(first[0]["authority_requested"]["capabilities"]) & set(FAMILIES)
        # the founder answers one ask with one attach; the mission reaches the other family and stops again
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": "cognition.game"}))
        assert run(body, clock, "m:two-families", ticks=4) != "ACHIEVED"
        waiting = {c for a in attach_asks(body) for c in a["authority_requested"]["capabilities"]}
        assert "cognition.crowd" in waiting and body.registry.state["cognition.crowd"] == "VERIFIED"


def test_inside_one_grant_the_mission_selects_and_combines_methods_without_asking_again(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        result = body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock)))["result"]
        assert sorted(result["attached"]) == sorted(FAMILIES) and result["detached"] == []
    drop(home, signed(key, body_id, "MISSION", two_family_mission()))
    with Body(home, clock=clock) as body:
        body.boot()
        assert run(body, clock, "m:two-families") == "ACHIEVED"
        assert attach_asks(body) == []                               # no founder interruption at all
        states = [e.payload for e in body.journal.replay("capability.state") if e.payload["capability_id"] in FAMILIES]
        assert {s["by"] for s in states} == {"grant"} and {s["grant_id"] for s in states} == {"reviewed-read-only"}
        # every act still went through the Gate: a receipt per observation, none created authority
        receipts = [r.payload["result"]["output"] for r in body.ledger.by_type("receipt")
                    if isinstance((r.payload.get("result") or {}).get("output"), dict)
                    and r.payload["result"]["output"].get("method") in FAMILIES]
        assert {r["method"] for r in receipts} == set(FAMILIES)
        assert all(r["authority_created"] is False for r in receipts)
        from greg import method_grant
        [row] = method_grant.report(body, clock())
        assert row["state"] == "ACTIVE" and row["uses"] == len(receipts) and row["max_uses"] == 50


def test_revoked_access_stops_and_stays_stopped_after_restart(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock)))
        # the founder attached one method on its own as well: revoking the grant must leave that one attached
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": "cognition.game"}))
        out = body.apply(signed(key, body_id, "CAPABILITY_GRANT_REVOKE",
                                {"grant_id": "reviewed-read-only", "reason": "review finished"}))["result"]
        assert out["detached"] == ["cognition.crowd"]
        assert not body.registry.usable("cognition.crowd")[0] and body.registry.usable("cognition.game")[0]
    drop(home, signed(key, body_id, "MISSION", two_family_mission("m:after-revoke")))
    with Body(home, clock=clock) as body:
        body.boot()
        assert body.registry.state["cognition.crowd"] == "DETACHED"        # the projection survives the restart
        assert run(body, clock, "m:after-revoke", ticks=3) != "ACHIEVED"
        assert "cognition.crowd" in {c for a in attach_asks(body) for c in a["authority_requested"]["capabilities"]}
        before = len(body.journal.replay("capability.state"))
        body.tick()
        assert len(body.journal.replay("capability.state")) == before      # an ended grant never re-attaches
        with pytest.raises(MissionError, match="never re-issued"):          # nor is its id reused
            body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock)))


def test_a_founder_detach_inside_the_window_is_never_undone_by_the_grant(tmp_path):
    # found by a surviving mutant: the sweep re-attached a granted method the founder had detached on its own
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock)))
        body.apply(signed(key, body_id, "CAPABILITY_DETACH", {"capability_id": "cognition.crowd"}))
        body.tick()
        clock.advance(60)
        body.tick()
        assert body.registry.state["cognition.crowd"] == "DETACHED" and body.registry.usable("cognition.game")[0]
    with Body(home, clock=clock) as body:
        body.boot()
        body.tick()
        assert body.registry.state["cognition.crowd"] == "DETACHED"


def test_the_window_and_the_use_ceiling_end_the_grant_by_themselves(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        later = clock() + timedelta(hours=1)
        assert body.apply(signed(key, body_id, "CAPABILITY_GRANT",
                                 grant_body(body, clock, days=1, start=later)))["result"]["attached"] == []
        body.tick()
        assert body.registry.state["cognition.game"] == "VERIFIED"         # not before its window opens
        clock.advance(3601)
        body.tick()
        assert body.registry.usable("cognition.game")[0]
        clock.advance(86400)
        body.tick()                                                         # expired: detached on the next turn
        assert not body.registry.usable("cognition.game")[0] and not body.registry.usable("cognition.crowd")[0]
    (tmp_path / "uses").mkdir()
    home2, key2, body_id2, _ = make_body(tmp_path / "uses")
    drop(home2, signed(key2, body_id2, "MISSION", two_family_mission("m:one-use")))
    clock2 = Clock()
    with Body(home2, clock=clock2) as body:
        body.apply(signed(key2, body_id2, "CAPABILITY_GRANT", grant_body(body, clock2, gid="one-use", uses=1)))
        body.boot()
        run(body, clock2, "m:one-use", ticks=4)
        from greg import method_grant
        [row] = method_grant.report(body, clock2())
        assert row["state"] == "EXHAUSTED" and row["uses"] >= 1
        assert not any(body.registry.usable(c)[0] for c in FAMILIES)


def test_consequential_and_sensitive_capabilities_stay_outside_any_grant(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        for outside, why in (("daleobanks.publish", "external_contact"), ("artifact.store", "internal_write"),
                             ("browser.render", "network"), ("brief.freshness", "filesystem"),
                             ("github.pulls", "network")):
            spec = grant_body(body, clock, caps=("cognition.game", outside), gid=f"try-{outside}")
            with pytest.raises(MissionError, match="nothing attached") as refused:
                body.apply(signed(key, body_id, "CAPABILITY_GRANT", spec))
            assert why in str(refused.value)
        assert body.registry.state["cognition.game"] == "VERIFIED"         # one ineligible method refuses the whole
        stale = grant_body(body, clock, gid="stale")
        stale["capabilities"]["cognition.game"] = "sha256:" + "0" * 64
        with pytest.raises(MissionError, match="not the one reviewed"):
            body.apply(signed(key, body_id, "CAPABILITY_GRANT", stale))
        sensitive = grant_body(body, clock, gid="classes")
        with pytest.raises(MissionError, match="at most 30 days"):
            body.apply(signed(key, body_id, "CAPABILITY_GRANT", {**sensitive, "expires_at": iso(clock() + timedelta(days=31))}))
        body.registry.set_state("cognition.crowd", "QUARANTINED")
        with pytest.raises(MissionError, match="QUARANTINED"):
            body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock, gid="quarantined")))
        assert not body.journal.replay("capability.grant")


def test_a_device_key_cannot_sign_a_grant(tmp_path):
    from greg.founder import DEVICE_KINDS
    assert "CAPABILITY_GRANT" not in DEVICE_KINDS and "CAPABILITY_GRANT_REVOKE" not in DEVICE_KINDS
    home, key, body_id, _ = make_body(tmp_path)
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    stranger = Ed25519PrivateKey.generate()
    clock = Clock()
    with Body(home, clock=clock) as body:
        with pytest.raises(FounderAuthError):
            body.apply(signed(stranger, body_id, "CAPABILITY_GRANT", grant_body(body, clock)))
        assert body.registry.state["cognition.game"] == "VERIFIED"


VOI = {"problem_id": "grant:next-test", "chain": {"recipe": "bayes_then_voi", "payload": {
    "beta_evidence": {"alpha": 1, "beta": 1, "successes": 3, "failures": 22},
    "pilot_option": {"pilot_size": 30, "pilot_cost": 300},
    "decision_model": {"customers": 250, "value_per_success": 730, "fixed_cost": 18000}}}}
CHAIN = ("cognition.decision_preposterior", "cognition.information", "cognition.probabilistic")


def test_an_abstaining_chain_asks_once_for_every_method_it_needs_and_one_grant_closes_it(tmp_path):
    # Reproduced on #196 9b931994: the chain abstained at its first stage, no attach ask was raised, and the mission
    # asked NO_STRATEGY twice, which no founder answer could resolve (tests/evidence/delegated-rehearsal-2026-11-22).
    home, key, body_id, _ = make_body(tmp_path)
    check, strategy = ({"check_id": "test", "description": "cheapest decisive test",
                        "sensor": {"capability": "cognition.solve", "target": "cognition:voi", "params": VOI},
                        "predicate": {"op": "equals", "field": "state", "value": "ANSWERED"}},
                       {"action_id": "test", "capability": "cognition.solve", "target": "cognition:voi",
                        "params": VOI, "advances": ["test"], "rationale": "Bayes, then value of information"})
    spec = mission("m:next-test", checks=[check], strategies=[strategy], capabilities=["cognition.solve"],
                   targets=("cognition:*",), ceiling="read_only")
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        run(body, clock, "m:next-test", ticks=3)
        [ask] = attach_asks(body)
        assert sorted(ask["authority_requested"]["capabilities"]) == sorted(CHAIN)
        assert "greg grant" in ask["recommendation"] and all(c in ask["recommendation"] for c in CHAIN)
        assert "abstained at posterior" in ask["why_now"]
        # the mission waits on its withheld methods: it never runs out of strategies or asks NO_STRATEGY
        assert body.engine.book.missions["m:next-test"].blocker["type"] == "capability"
        assert not [e for e in body.journal.replay("decision.requested") if e.payload["kind"] == "NO_STRATEGY"]
        # one method attached on its own is not enough: the chain needs all three, so the mission keeps waiting
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": CHAIN[0]}))
        assert run(body, clock, "m:next-test", ticks=2) != "ACHIEVED"
        assert body.engine.book.missions["m:next-test"].blocker["type"] == "capability"
        # and it waits without running: the one retry this ask allows is still there when every method is attached
        assert not [e for e in body.journal.replay("mission.unblocked") if e.payload["mission_id"] == "m:next-test"]
        body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock, caps=CHAIN, gid="chain")))
        assert run(body, clock, "m:next-test") == "ACHIEVED"
        [answer] = [r.payload["result"]["output"]["answer"] for r in body.ledger.by_type("receipt")
                    if ((r.payload.get("result") or {}).get("output") or {}).get("state") == "ANSWERED"
                    and "answer" in r.payload["result"]["output"]]
        assert answer["action"] == "pilot" and round(answer["net_value_of_information"], 2) == 98.41


def test_a_founder_detach_of_a_method_the_founder_attached_first_is_never_undone_by_the_grant(tmp_path):
    # review of #358 at 50cb9950, finding 1: the sweep skipped a capability that was already ATTACHED when the grant
    # began, so (capability, grant) never counted as touched, and a later founder detach was undone on the next turn
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.apply(signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": "cognition.game"}))
        body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock)))
        body.apply(signed(key, body_id, "CAPABILITY_DETACH", {"capability_id": "cognition.game"}))
        assert body.registry.state["cognition.game"] == "DETACHED"
        clock.advance(31)
        body.tick()
        assert body.registry.state["cognition.game"] == "DETACHED"
        assert body.registry.usable("cognition.crowd")[0]                   # the grant still covers the rest
    with Body(home, clock=clock) as body:
        body.boot()
        body.tick()
        assert body.registry.state["cognition.game"] == "DETACHED"


def test_a_method_whose_manifest_changed_after_the_grant_is_detached_with_the_reason(tmp_path):
    # review of #358 at 50cb9950, finding 2: "A manifest that later differs is no longer covered", but the sweep checked
    # the reviewed digest only before attaching, so a method kept running under a manifest the founder never reviewed
    import dataclasses
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.apply(signed(key, body_id, "CAPABILITY_GRANT", grant_body(body, clock)))
        assert body.registry.usable("cognition.game")[0]
    with Body(home, clock=clock) as body:
        old = body.registry.manifests["cognition.game"]
        body.registry.manifests["cognition.game"] = dataclasses.replace(old, version=old.version + "+changed")
        assert body.registry.manifests["cognition.game"].digest() != old.digest()
        body.boot()
        body.tick()
        assert not body.registry.usable("cognition.game")[0] and body.registry.usable("cognition.crowd")[0]
        [why] = [e.payload["why"] for e in body.journal.replay("capability.state")
                 if e.payload["capability_id"] == "cognition.game" and e.payload["state"] == "DETACHED"]
        assert "manifest" in why


def test_suggest_names_only_the_methods_the_compiler_would_use_and_records_nothing(tmp_path, capsys):
    # ported from #357's `greg grant suggest`: the directive asks the grant to be "specific about which tools". The
    # broad option, --withheld-read-only, names every method the rules admit; the preview names what these requests use
    import json

    from greg import method_grant
    from greg.cli import main
    from greg.cognition.cortex import registry_view
    out = method_grant.suggest(registry_view(), [GAME, CROWD, {"problem_id": "bad"}])
    assert set(FAMILIES) <= set(out["methods_to_review"]) and out["authority_created"] is False
    eligible = [c for c, m in registry_view().manifests.items() if method_grant.eligibility(
        m, registry_view().state[c], []) is None and registry_view().state[c] != "ATTACHED"]
    assert len(out["methods_to_review"]) < len(eligible)              # narrower than every grantable method
    assert [r["state"] for r in out["requests"][:2]] == ["ANSWERED", "ANSWERED"] and out["requests"][2]["would_use"] == []
    home, _key, _body_id, _ = make_body(tmp_path)
    samples = tmp_path / "samples.json"
    samples.write_text(json.dumps([GAME, CROWD]))
    with Body(home) as body:
        records = len(body.ledger.records)
    assert main(["--home", str(home), "grant-suggest", str(samples)]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert set(FAMILIES) <= set(shown["methods_to_review"])
    assert main(["--home", str(home), "grant", "--id", "g:specific", "--for-requests", str(samples),
                 "--purpose", "the two analyses", "--print-only"]) == 0
    signed_body = json.loads(capsys.readouterr().out)
    assert sorted(signed_body["capabilities"]) == shown["methods_to_review"]
    with Body(home) as body:
        assert len(body.ledger.records) == records and not body.journal.replay("capability.grant")
