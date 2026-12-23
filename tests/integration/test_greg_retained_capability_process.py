"""Acceptance J.G5 at the real-process tier: a capability one goal's work formed and Goal Gravity retained is
executed by a later goal's GREG mission in a later Body process.

Each phase runs ``Body(home, builder=...).run(...)``, the loop ``greg run`` runs, on the real clock. The builder
is deterministic (``StaticBuilder``, each call billed $0.05); no model is configured, so the builder calls stand in
for the model calls a coding agent would make, and the real model calls are 0 in every arm.

Formation (process 1). Founder-signed MISSION A and GOAL G1 binding it. A's check needs
``markdown.unchecked_count``, which GREG lacks: Genesis opens the deficit (1), the builder writes a wrong and then
a correct candidate (2), the founder-frozen held-out contract qualifies the correct one in a separate no-network
interpreter (3), it is attached under A's signed read-only auto_attach, A is achieved, and the separate-process
appraiser verifies A. Goal Gravity then retains it for G1 through egregore/retention.py (4): a ``registered``
implementation naming the capability, its manifest and source pins and the qualification it passed, accepted only
while GREG's registry still holds exactly that, usable. G1 is revoked by a signed GOAL_CONTROL, and the process is
SIGKILLed.

Later work (process 2). A founder-signed MISSION B (other data, same function, no build budget) and GOAL G2
binding it (5). B's step finds the retained capability and runs it through the Gate on B's own document (6); B is
achieved and appraised VERIFIED by the separate appraiser (7). G1 stays revoked, and its retention stays accepted.

Ablations, each the identical B and G2 in its own process (8):
* withheld: a fresh home, nothing formed or retained. B cannot be served, escalates to the founder, never closes.
* row-only: formation as above, then the built source changed before the restart. The registry row and the
  retention record are still there; the implementation is not the qualified one, so Genesis quarantines it,
  retention no longer accepts it, and B escalates like the withheld arm.
* construction: the withheld arm with a $1 build budget, to price the construction the retained arm avoided.

The founder key is a per-test key, not Alfonso's.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from egregore.goals import GoalRegistry, GoalSpec, PlanNode, WakeCondition
from egregore.retention import AsymmetryRetention
from greg import goal_gravity as gg
from greg.body import Body, observe
from tests.greg_fixtures import make_body, signed
from tests.unit.test_greg_genesis_builder import CONTRACT, FUNCTION

ROOT = Path(__file__).resolve().parents[2]
ENV = {**os.environ, "PYTHONPATH": str(ROOT), "GREG_FOUNDER_PASSPHRASE": ""}
ACTOR = "spiffe://uniimente.internal/greg/retained-capability-process-test"
PRICE = 0.05
FIRST_DOC, FIRST_COUNT = "- [ ] a\n- [x] b\n* [ ] c\n", 2
LATER_DOC, LATER_COUNT = "+ [ ] x\n  - [ ] y\n- [X] z\n\t* [ ] w\n", 3

DRIVER = '''
import sys
from greg import builders
from greg.body import Body
from tests.unit.test_greg_genesis_builder import GOOD, WRONG


class Priced(builders.StaticBuilder):
    def build(self, request, feedback=None):
        return {**super().build(request, feedback), "cost_usd": %r}


sys.exit(Body(sys.argv[1], builder=Priced(WRONG, GOOD, identity="static-test")).run(tick_seconds=0.1))
''' % PRICE


def start(tmp: Path, home: Path) -> subprocess.Popen:
    driver = tmp / "driver.py"
    driver.write_text(DRIVER)
    return subprocess.Popen([sys.executable, str(driver), str(home)], cwd=ROOT, env=ENV,
                            stdout=(tmp / "body.log").open("a"), stderr=subprocess.STDOUT)


def stop(proc: subprocess.Popen, sig=signal.SIGTERM) -> None:
    proc.send_signal(sig)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=10)


def events(home: Path, kind: str) -> list:
    with observe(home, actor=ACTOR) as journal:
        return list(journal.replay(kind))


def records(home: Path, kind: str) -> list:
    with observe(home, actor=ACTOR) as journal:
        return [r.payload for r in journal.ledger.by_type(kind)]


def wait_for(predicate, *, timeout=120, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for {what}")


def submit(home: Path, envelope: dict) -> None:
    inbox = Path(home) / "inbox"
    temporary = inbox / f".{envelope['nonce']}.tmp"
    temporary.write_text(json.dumps(envelope))
    temporary.rename(inbox / f"{envelope['nonce']}.json")


def mission_spec(data: Path, mission_id: str, text: str, expected: int, *, budget: float) -> dict:
    doc = data / f"{mission_id.replace(':', '_')}.md"
    doc.write_text(text)
    check = {"check_id": "open-items-counted", "description": "the number of open items is known",
             "sensor": {"function": FUNCTION, "params": {"path": str(doc)}, "target": f"fs:{doc.name}"},
             "predicate": {"op": "equals", "field": "unchecked", "value": expected}}
    from tests.greg_fixtures import mission
    spec = mission(mission_id, checks=[check], strategies=[], ceiling="read_only", budget=budget,
                   capabilities=["fs.read", f"built.{FUNCTION}.*"], auto_attach=True)
    spec["capability_specs"] = [dict(CONTRACT, build_budget_usd=budget)]
    return spec


def goal_payload(mid: str, intent: str) -> dict:
    spec = GoalSpec.build(
        founder_intent=intent, desired_state="the open items of the runbook are known", priority=2,
        authority={"authorized_by": "x", "authorization_ref": "x", "legal_principal": "alfonso_lopez",
                   "max_consequence_class": "read_only"}, time_horizon="weeks",
        plan=[PlanNode.build(node_id="count", outcome="open items counted", gate="none",
                             sbm=f"{mid}.open-items-counted", sbm_direction="eq", sbm_target=True, interventions=())],
        wake_conditions=(WakeCondition.build(kind="subject", match=mid),), review_cadence_seconds=7 * 86400)
    return {"goal": {k: v for k, v in spec.to_dict().items() if k not in gg.DERIVED_GOAL_FIELDS},
            "missions": [mid], "max_consequence_class": "read_only"}


def accepted(home: Path, envelope: dict) -> bool:
    rejected = [e.payload for e in events(home, "command.rejected")
                if e.payload.get("file", "").endswith(f"{envelope['nonce']}.json")]
    assert not rejected, rejected
    return any(e.payload.get("nonce") == envelope["nonce"] for e in events(home, "command.accepted"))


def goal_of(home: Path, mid: str) -> str:
    return wait_for(lambda: next((p["goal"]["goal_id"] for p in records(home, GoalRegistry.AUTHORIZED_RECORD)
                                  if mid in p["goal"]["authority"]["missions"]), None), what=f"the goal of {mid}")


def queue_mission_and_goal(home, key, body_id, spec, intent) -> list[dict]:
    """Both into the inbox before the process starts, the MISSION first by name: the GOAL is applied in the same
    first tick, so it binds the mission before the mission can run (a served mission closes in its first tick)."""
    mission_env = signed(key, body_id, "MISSION", spec)
    goal_env = signed(key, body_id, "GOAL", goal_payload(spec["mission_id"], intent))
    for n, envelope in enumerate((mission_env, goal_env)):
        (Path(home) / "inbox" / f"{n}-{envelope['nonce']}.json").write_text(json.dumps(envelope))
    return [mission_env, goal_env]


def wait_accepted(home, envelopes, mid) -> str:
    for envelope in envelopes:
        wait_for(lambda: accepted(home, envelope), what=f"{envelope['kind']} for {mid} accepted")
    return goal_of(home, mid)


def form_and_retain(tmp: Path) -> dict:
    """Process 1: mission A forms the capability, Goal Gravity retains it for G1, G1 is revoked, SIGKILL."""
    tmp.mkdir(parents=True)
    home, key, body_id, data = make_body(tmp)
    queued = queue_mission_and_goal(home, key, body_id, mission_spec(data, "m:first", FIRST_DOC, FIRST_COUNT,
                                                                     budget=1.0), "keep the first runbook honest")
    proc = start(tmp, home)
    try:
        g1 = wait_accepted(home, queued, "m:first")
        wait_for(lambda: [p for p in records(home, AsymmetryRetention.ASSET_RECORD)
                          if p["retention"]["goal_id"] == g1], what="Goal Gravity retention for G1")
        revoke = signed(key, body_id, "GOAL_CONTROL", {"goal_id": g1, "kind": "revoke", "reason": "done with it"})
        submit(home, revoke)
        wait_for(lambda: accepted(home, revoke), what="G1 revoked")
    finally:
        stop(proc, signal.SIGKILL)                  # nothing closed or flushed
    assert proc.returncode == -signal.SIGKILL, proc.returncode
    [retention] = [p["retention"] for p in records(home, AsymmetryRetention.ASSET_RECORD)]
    [asset] = retention["assets"]
    built = [e.payload for e in events(home, "genesis.built")]
    verified = [e.payload for e in events(home, "genesis.verified")]
    appraised = [e for e in events(home, "mission.appraised") if e.payload["mission_id"] == "m:first"]
    assert [b["attempt"] for b in built] == [1, 2] and [v["passed"] for v in verified] == [False, True]
    assert appraised[-1].payload["verdict"] == "VERIFIED" and retention["outcome_ref"] == appraised[-1].event_id
    impl = asset["implementation"]
    assert impl["kind"] == "registered" and impl["implementation_digest"] == "source_sha256:" + built[1]["source_sha256"]
    assert impl["qualification_ref"] == [e.event_id for e in events(home, "genesis.verified")][1]
    assert asset["capability"]["authority"]["max_consequence_class"] == "read_only"   # its envelope, not wider
    return {"home": home, "key": key, "body_id": body_id, "data": data, "g1": g1, "asset": asset,
            "key_name": retention["capabilities_registered"][0], "formation_builds": len(built)}


def later(tmp: Path, world: dict, *, budget: float, timeout: float = 90) -> dict:
    """Process 2: the later MISSION B and GOAL G2, measured until B's appraisal or the founder's escalation."""
    home, data = world["home"], world["data"]
    before = {kind: len(events(home, kind)) for kind in ("genesis.built", "genesis.unbuilt", "genesis.verified",
                                                         "capability.state", "model.route")}
    queued = queue_mission_and_goal(home, world["key"], world["body_id"],
                                    mission_spec(data, "m:later", LATER_DOC, LATER_COUNT, budget=budget),
                                    "keep the later runbook honest")
    started = time.time()                   # from the process start: the same boot cost in every arm
    proc = start(tmp, home)
    try:
        g2 = wait_accepted(home, queued, "m:later")

        def settled():
            verdicts = [e for e in events(home, "mission.appraised") if e.payload["mission_id"] == "m:later"]
            if verdicts:
                return verdicts
            later_deficits = {e.payload["deficit_id"] for e in events(home, "deficit.opened")
                              if e.payload["mission_id"] == "m:later"}
            return [] if not [e for e in events(home, "genesis.route") if e.payload["deficit_id"] in later_deficits
                              and e.payload["route"] == "founder"] else ["escalated"]
        outcome = wait_for(settled, timeout=timeout, what="the later mission's appraisal or escalation")
        seconds = round(time.time() - started, 2)
        if outcome == ["escalated"]:          # give it the same window to be served any other way: it is not
            time.sleep(3)
    finally:
        stop(proc)
    deficits = {e.payload["deficit_id"] for e in events(home, "deficit.opened") if e.payload["mission_id"] == "m:later"}
    routes = [e.payload for e in events(home, "genesis.route") if e.payload["deficit_id"] in deficits]
    verdict = next((e.payload for e in events(home, "mission.appraised") if e.payload["mission_id"] == "m:later"), None)
    with observe(home, actor=ACTOR) as journal:
        observed = [e.payload for e in journal.replay("mission.observed")
                    if e.payload["mission_id"] == "m:later" and e.payload["passed"]]
        served = value = None
        if observed:
            receipt = journal.ledger.find(observed[-1]["receipt"]).payload
            grant = receipt["grant_id"]
            served = next(r.payload["capability"] for r in journal.ledger.by_type("witness")
                          if r.payload.get("grant_id") == grant)
            value = receipt["result"]["output"].get("unchecked")
        new = {kind: journal.replay(kind)[n:] for kind, n in before.items()}
    builds = new["genesis.built"] + new["genesis.unbuilt"]
    return {
        "achieved_and_verified": verdict is not None and verdict["verdict"] == "VERIFIED",
        "served_by": served, "observed_value": value, "seconds_to_settled": seconds,
        "founder_interventions_needed": sum(1 for r in routes if r["route"] == "founder")
        + len([e for e in events(home, "deficit.awaiting_attach") if e.payload["deficit_id"] in deficits]),
        "deficits_opened": len(deficits),
        "builder_calls": len(builds), "build_spend_usd": round(sum(e.payload.get("cost_usd") or 0 for e in builds), 6),
        "qualification_cases_run": sum((e.payload.get("report") or {}).get("cases") or 0
                                       for e in new["genesis.verified"]),
        "model_calls": len(new["model.route"]),
        "quarantined_at_restart": [e.payload["capability_id"] for e in new["capability.state"]
                                   if e.payload.get("state") == "QUARANTINED"],
        "g2": g2,
    }


def retention_view(home: Path, key: str, g1: str) -> tuple[dict | None, str]:
    with Body(home) as body:
        loop = gg.binding_for(body).loop
        return loop.retention.accepted(key), loop.registry.state(g1).status


def test_a_retained_capability_is_executed_by_a_later_goals_mission_in_a_later_body_process(tmp_path):
    world = form_and_retain(tmp_path / "retained")
    cid = world["asset"]["implementation"]["capability_id"]
    retained = later(tmp_path / "retained", world, budget=0.0)

    # 5-7: the later mission was served by executing the retained implementation, on its own document, and the
    # separate appraiser verified it. Nothing was built, qualified, paid for or asked of the founder.
    assert retained["achieved_and_verified"], retained
    assert retained["served_by"] == cid and retained["observed_value"] == LATER_COUNT
    assert retained["deficits_opened"] == 0 and retained["builder_calls"] == 0 and retained["build_spend_usd"] == 0
    assert retained["qualification_cases_run"] == 0 and retained["founder_interventions_needed"] == 0
    assert retained["model_calls"] == 0 and retained["quarantined_at_restart"] == []
    # Restart: the competence survived the SIGKILL, and the revoked goal's authority did not come back.
    accepted_now, g1_status = retention_view(world["home"], world["key_name"], world["g1"])
    assert accepted_now is not None and accepted_now["procedure"]["capability_id"] == cid
    assert all(r["passed"] for r in accepted_now["acceptance"])
    assert g1_status == "revoked"

    # 8: withheld. The identical later mission and goal on a fresh home: nothing was formed or retained.
    (tmp_path / "withheld").mkdir()
    home, key, body_id, data = make_body(tmp_path / "withheld")
    withheld = later(tmp_path / "withheld", {"home": home, "key": key, "body_id": body_id, "data": data},
                     budget=0.0, timeout=60)
    assert not withheld["achieved_and_verified"] and withheld["served_by"] is None
    assert withheld["deficits_opened"] == 1 and withheld["founder_interventions_needed"] >= 1

    # 8: row-only. The registry row and the retention record remain, but the implementation is not the qualified one.
    row = form_and_retain(tmp_path / "row-only")
    with Body(row["home"]) as body:
        source = body.genesis.objects.path("sha256:" + row["asset"]["implementation"]["implementation_digest"]
                                           .split(":", 1)[1])
    source.chmod(0o644)
    source.write_text("def run(text):\n    return 0\n")
    row_only = later(tmp_path / "row-only", row, budget=0.0, timeout=60)
    assert not row_only["achieved_and_verified"] and row_only["served_by"] is None
    assert row_only["quarantined_at_restart"] == [row["asset"]["implementation"]["capability_id"]]
    assert row_only["founder_interventions_needed"] >= 1
    assert retention_view(row["home"], row["key_name"], row["g1"])[0] is None   # the record stands, unaccepted

    # Price of what the retained arm avoided: the same later mission with a build budget on a fresh home.
    (tmp_path / "construction").mkdir()
    home, key, body_id, data = make_body(tmp_path / "construction")
    construction = later(tmp_path / "construction", {"home": home, "key": key, "body_id": body_id, "data": data},
                         budget=1.0)
    assert construction["achieved_and_verified"] and construction["served_by"].startswith(f"built.{FUNCTION}.")
    assert construction["builder_calls"] == 2 and construction["build_spend_usd"] == 2 * PRICE
    assert construction["qualification_cases_run"] > 0

    table = {"retained": retained, "withheld": withheld, "row_only": row_only, "construction": construction}
    out = tmp_path / "jg5-measurements.json"
    out.write_text(json.dumps({k: {m: v for m, v in row.items() if m != "g2"} for k, row in table.items()},
                              indent=1, sort_keys=True))
    print(out.read_text())
