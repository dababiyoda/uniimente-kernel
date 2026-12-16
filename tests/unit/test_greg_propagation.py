"""A revised pilot decision reaches every organ that depends on it, exactly once, through GREG's mission path.

A founder-signed standing pilot mission with dependents and organ checkouts decides CONDITIONAL, then the buyer's
reconciliation changes one economic fact and the decision reverses to WALK_AWAY. Each decision is propagated as one
signed ``decision.supersede`` per affected organ, applied by that organ's own code (WealthMachine and DALEOBANKS in
their own interpreters, PumpStation in Node) to its own inbox, and acknowledged with a signature the Kernel verifies.

The end-to-end tests need the three organ checkouts and are skipped unless UNIIMENTE_WEALTHMACHINE_ROOT,
UNIIMENTE_WEALTHMACHINE_PYTHON, UNIIMENTE_DALEOBANKS_ROOT, UNIIMENTE_DALEOBANKS_PYTHON and
UNIIMENTE_PUMPSTATION_ROOT are set (UNIIMENTE_NODE defaults to ``node`` on PATH); with UNIIMENTE_REQUIRE_ORGANS=1
a skip fails. Synthetic fixture (test key, no network); nothing is sent, billed or contacted.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import shutil
from pathlib import Path

import pytest

from adapters import bridge_transport as bt
from adapters import supersession_inbox as si
from greg import propagation
from greg.body import Body, Layout
from greg.capabilities import CapabilityError
from greg.templates import pilot_decision
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_pilots import RECON, _dependents, record

ORGAN_ENV = ("UNIIMENTE_WEALTHMACHINE_ROOT", "UNIIMENTE_WEALTHMACHINE_PYTHON", "UNIIMENTE_DALEOBANKS_ROOT",
             "UNIIMENTE_DALEOBANKS_PYTHON", "UNIIMENTE_PUMPSTATION_ROOT")


def _organs():
    node = os.environ.get("UNIIMENTE_NODE") or shutil.which("node")
    if not all(os.environ.get(k) for k in ORGAN_ENV) or not node:
        why = "needs the three organ checkouts and their runtimes (" + ", ".join(ORGAN_ENV) + ")"
        if os.environ.get("UNIIMENTE_REQUIRE_ORGANS") == "1":
            pytest.fail(why)
        pytest.skip(why)
    return {"wealthmachine": {"root": os.environ["UNIIMENTE_WEALTHMACHINE_ROOT"],
                              "runtime": os.environ["UNIIMENTE_WEALTHMACHINE_PYTHON"]},
            "daleobanks": {"root": os.environ["UNIIMENTE_DALEOBANKS_ROOT"],
                           "runtime": os.environ["UNIIMENTE_DALEOBANKS_PYTHON"]},
            "pumpstation": {"root": os.environ["UNIIMENTE_PUMPSTATION_ROOT"], "runtime": node}}


def _roots(tmp_path, organs):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    extra = {Path(c["root"]).resolve() for c in organs.values()} | \
        {Path(c["runtime"]).parent for c in organs.values()}
    return [data, *sorted(extra)]


def _mission(tmp_path, organs, *, mandate=True):
    home, key, body_id, data = make_body(tmp_path, read_roots=_roots(tmp_path, organs))
    packets, deps = data / "pilot", data / "dependents"
    packets.mkdir()
    deps.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    spec = pilot_decision(packets_dir=str(packets), dependents_dir=str(deps), standing=True,
                          preauthorize_delivery=True, cadence_seconds=60, organs=organs)
    if not mandate:
        spec.pop("standing_reconciliation")
    drop(home, signed(key, body_id, "MISSION", spec))
    return home, key, body_id, packets, deps, spec


def _run(body, clock, n, seconds=90):
    for _ in range(n):
        clock.advance(seconds)
        body.tick()


def _acks(body):
    return [e.payload for e in body.journal.replay("propagation.ack")]


def _organ_state(home, organ):
    path = Layout(home).home / "organ-state" / organ / "inbox.jsonl"
    if organ == "pumpstation":
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        return [r["payload"] for r in rows if r.get("payload", {}).get("kind") == "decision.supersession.applied"]
    anchor = json.loads((Layout(home).home / "body.json").read_text())["constitution_hash"]
    inbox = si.SupersessionInbox(str(path), anchor, owner=organ, legal_principal="alfonso_lopez", read_only=True)
    try:
        return inbox.applied()
    finally:
        inbox.close()


def _reverse(home, body, clock, packets, deps):
    """CONDITIONAL is decided and propagated; dependents are prepared from it; then one fact changes."""
    _run(body, clock, 4, seconds=30)
    first = sorted((Layout(home).home / "deliveries" / "pilots").glob("pilot-*.json"))[0]
    _dependents(deps, first.name)
    _run(body, clock, 4)
    (packets / "02-reconciliation.json").write_text(json.dumps(RECON))
    _run(body, clock, 6)


# -- end to end on the three real organs -------------------------------------------------------------------------

def test_a_reversed_decision_is_applied_once_by_every_affected_organ_and_acknowledged(tmp_path):
    organs = _organs()
    home, *_rest, packets, deps, spec = _mission(tmp_path, organs)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        _reverse(home, body, clock, packets, deps)
        acks = _acks(body)
        lineage = propagation.lineage_for(str(packets))
        latest = propagation.acknowledged(body.journal, lineage)
    assert set(latest) == {"wealthmachine", "daleobanks", "pumpstation"}
    assert len({a["revision"] for a in latest.values()}) == 1, "every organ is on the same revision"
    assert all(a["status"] in ("applied", "duplicate") for a in acks)
    assert all(a["key_holders"] == propagation.KEY_HOLDERS for a in acks)

    wmi = {r["kind"]: r for r in _organ_state(home, "wealthmachine")[-1]["results"]}
    assert wmi["recommendation"]["verdict"] == "WALK_AWAY" and wmi["recommendation"]["revised_from"]
    assert wmi["outreach"]["disposition"] == "cancelled" and wmi["outreach"]["may_proceed"] is False
    assert wmi["assumptions"]["values"]["expected_fee_revenue_cents"] == 0
    dale = _organ_state(home, "daleobanks")[-1]["results"]
    assert {r["disposition"] for r in dale} == {"withdrawn", "held_for_founder"}
    assert any("now WALK_AWAY" in (r.get("text") or "") for r in dale)
    ps = _organ_state(home, "pumpstation")[-1]["results"]
    assert [(r["kind"], r["disposition"], r["amount_cents"]) for r in ps] == [("funding_proposal", "withdrawn", 50000)]
    for organ in ("wealthmachine", "daleobanks", "pumpstation"):
        sids = [p["supersession_id"] for p in _organ_state(home, organ)]
        assert len(sids) == len(set(sids)), f"{organ} applied a supersession twice"


def test_an_interrupted_propagation_redelivers_and_converges_without_a_question_or_a_second_apply(tmp_path,
                                                                                                     monkeypatch):
    organs = _organs()
    home, *_rest, packets, deps, spec = _mission(tmp_path, organs)
    clock = Clock()
    real, calls = propagation._deliver_one, []

    def deliver(organ, *a, **kw):
        got = real(organ, *a, **kw)
        calls.append((organ, got["ack"]["status"]))
        if len(calls) == 5:                    # second organ of the reversal applied, its ack not yet recorded
            raise RuntimeError("power lost mid-propagation")
        return got
    monkeypatch.setattr(propagation, "_deliver_one", deliver)
    with Body(home, clock=clock) as body:
        body.boot()
        _reverse(home, body, clock, packets, deps)
        acts = [e.payload for e in body.journal.replay("mission.action")
                if e.payload["action_id"] == "propagate-decision"]
        asks = [r for r in body.engine.book.open_requests() if r["kind"] == "RECONCILIATION"]
        latest = propagation.acknowledged(body.journal, propagation.lineage_for(str(packets)))
    statuses = [a["status"] for a in acts]
    assert "UNCERTAIN" in statuses and "RECONCILED_REDELIVERABLE" in statuses, statuses
    assert not asks, "an idempotent redelivery needs no founder question"
    crashed = calls[4][0]
    assert (crashed, "duplicate") in calls[5:], "the organ that applied before the crash was told it already had"
    assert len({a["revision"] for a in latest.values()}) == 1 and set(latest) == set(organs)
    for organ in organs:
        sids = [p["supersession_id"] for p in _organ_state(home, organ)]
        assert len(sids) == len(set(sids)), f"{organ} applied a supersession twice"


def test_a_missing_organ_stays_pending_while_the_others_converge_and_an_unrelated_mission_continues(tmp_path):
    organs = _organs()
    partial = {k: v for k, v in organs.items() if k != "pumpstation"}
    home, key, body_id, data = make_body(tmp_path, read_roots=_roots(tmp_path, organs))
    packets, deps, other = data / "pilot", data / "dependents", data / "other"
    packets.mkdir()
    deps.mkdir()
    other.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    (other / "01-record.json").write_text(json.dumps(record(event_id="ev-other", fee_cents=60000)))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(
        packets_dir=str(packets), dependents_dir=str(deps), standing=True, preauthorize_delivery=True,
        cadence_seconds=60, organs=partial)))
    drop(home, signed(key, body_id, "MISSION", pilot_decision(
        packets_dir=str(other), standing=True, preauthorize_delivery=True, cadence_seconds=60)))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        _reverse(home, body, clock, packets, deps)
        latest = propagation.acknowledged(body.journal, propagation.lineage_for(str(packets)))
        other_id = pilot_decision(packets_dir=str(other), standing=True)["mission_id"]
        other_done = [e.payload for e in body.journal.replay("mission.action")
                      if e.payload["mission_id"] == other_id and e.payload["status"] == "DONE"]
        waiting = propagation.status({"packets_dir": str(packets), "dependents_dir": str(deps),
                                      **{f"{o}_root": c["root"] for o, c in partial.items()}},
                                     type("Ctx", (), {"read_roots": tuple(_roots(tmp_path, organs)),
                                                      "deliver_root": Layout(home).home / "deliveries",
                                                      "journal": body.journal, "mission_id": ""})())
    assert set(latest) == {"wealthmachine", "daleobanks"}
    assert not (Layout(home).home / "organ-state" / "pumpstation").exists()
    # converged over the organs this mission can reach; the absent one is named, and its own gates withhold
    assert waiting["converged"] is True and waiting["not_configured"] == ["pumpstation"], waiting
    assert latest["wealthmachine"]["results"][0]["verdict"] == "WALK_AWAY", "the reversal still reached the others"
    assert other_done, "the unrelated mission kept running while this one waited on an organ"


# -- the parts that need no organ ----------------------------------------------------------------------------------

def test_status_before_any_decision_is_not_converged_and_names_why(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    packets = data / "pilot"
    packets.mkdir()
    (packets / "01-record.json").write_text(json.dumps(record()))
    with Body(home) as body:
        ctx = body.registry  # noqa: F841 - the body exists; the capability needs only its deliveries root
    from greg.capabilities import InvocationContext, SecretBroker, CapabilityManifest  # noqa: F401
    ctx = type("C", (), {"read_roots": (data,), "deliver_root": Layout(home).home / "deliveries",
                         "journal": None, "workspace": Layout(home).workspace, "mission_id": ""})()
    got = propagation.status({"packets_dir": str(packets)}, ctx)
    assert got["converged"] is False and "pilot.decide runs first" in got["reason"]


def test_redelivery_is_settled_only_under_the_founders_idempotent_mandate():
    holds = propagation.redelivery_proof(spec={"standing_reconciliation": {"idempotent_delivery": True}},
                                         strategy={}, capability_id="consequence.propagate",
                                         consequence_class="internal_write", prior=0, limit=2)
    assert holds["holds"] and holds["status"] == "RECONCILED_REDELIVERABLE"
    for kw, failing in (({"spec": {}}, "founder_mandate"),
                        ({"capability_id": "worker.commission"}, "idempotent_capability"),
                        ({"consequence_class": "external_contact"}, "internal_consequence_only"),
                        ({"strategy": {"cost_usd": 0.5}}, "no_spend"),
                        ({"prior": 2}, "within_limit")):
        args = dict(spec={"standing_reconciliation": {"idempotent_delivery": True}}, strategy={},
                    capability_id="consequence.propagate", consequence_class="internal_write", prior=0, limit=2)
        args.update(kw)
        got = propagation.redelivery_proof(**args)
        assert not got["holds"] and not got["predicates"][failing]


def test_an_acknowledgment_that_is_tampered_misaddressed_or_signed_by_another_key_is_refused():
    key, raw = "k" * 64, b'{"status": "applied"}'
    headers = propagation._sign_headers(raw, identity="pumpstation", recipient="kernel", operation=si.ACK_OPERATION,
                                        key=key, request_digest="abc", trace_id="pilot:x")
    propagation._verify_ack(headers, raw, organ="pumpstation", key=key, request_digest="abc")
    for mutate in (lambda h, b: (h, b.replace(b"applied", b"stale__")),
                   lambda h, b: ({**h, bt.H_RECIPIENT: "daleobanks"}, b),
                   lambda h, b: (h, b) if False else ({**h, bt.H_REQUEST: "other"}, b)):
        h, b = mutate(dict(headers), raw)
        with pytest.raises(bt.BridgeSecurityError):
            propagation._verify_ack(h, b, organ="pumpstation", key=key, request_digest="abc")
    with pytest.raises(bt.BridgeSecurityError):
        propagation._verify_ack(headers, raw, organ="pumpstation", key="z" * 64, request_digest="abc")
    with pytest.raises(bt.BridgeSecurityError):
        propagation._verify_ack(headers, raw, organ="daleobanks", key=key, request_digest="abc")
    assert hmac.compare_digest(hashlib.sha256(raw).hexdigest(), bt.body_digest(raw))
