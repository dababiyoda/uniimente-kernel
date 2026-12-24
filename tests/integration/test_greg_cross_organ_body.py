"""Mission E on a Body: one founder-signed mission over two real organs (acceptance E.G1, E.G2, E.G3).

The two organs are the real DALEOBANKS and WealthMachineIntelligence checkouts that CI job 8 pins
(GREG_TEST_DALEOBANKS, GREG_TEST_WMI; DALEOBANKS's own interpreter for its content checks in
UNIIMENTE_DALEOBANKS_PYTHON). Nothing here is a stand-in organ. The mission is the canonical
``organ-exchange`` template: DALEOBANKS senses a signal and signs a packet, WealthMachine verifies it, runs
its venture engine and signs the assessment back, DALEOBANKS verifies the answer and records it in its own
hash-chained ledger, and GREG delivers one memo whose verdict the evidence caps.

* E.G1 (SANDBOX): an in-process Body. The organs run only after the founder's signed DECISION, through one
  Gate grant on the Body ledger, and the appraiser re-runs both organs: VERIFIED, then REFUTED once the memo
  is altered.
* E.G2 (BODY): the same mission in a real Body process under supervisord, submitted and approved through
  the `greg` CLI with a per-test founder key, observed only by a separate read-only observer process. The
  Body is SIGKILLed while the WealthMachine organ process runs: the dispatch becomes UNCERTAIN and one
  RECONCILIATION ask is raised; nothing is redispatched until the founder answers, then exactly one memo.
* E.G3 (SANDBOX): DALEOBANKS takes part twice in one mission: in the two-organ exchange, and then through
  its own EthicsGuard, Critic and PromptFirewall (``daleobanks.verify``) on a draft GREG renders, through a
  typed edge, from the exchange's receipt. Consequence-inert: no publish capability is anywhere in the
  mission, and nothing is sent, posted or contacted.

Every founder key is a per-test Ed25519 key, not Alfonso's. Skipped when the organs are not configured,
failed instead under UNIIMENTE_REQUIRE_ORGANS=1, which CI job 8 sets.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest

from greg.body import Body
from greg.templates import organ_exchange
from tests.greg_fixtures import Clock, drop, make_body, signed, workspace
from tests.unit.test_greg_organ_exchange import SIGNAL

ROOT = Path(__file__).resolve().parents[2]
SUPERVISORD = shutil.which("supervisord")


def _organs(*, daleobanks_python: bool = False) -> tuple[Path, Path, Path | None]:
    names = ["GREG_TEST_DALEOBANKS", "GREG_TEST_WMI"] + (["UNIIMENTE_DALEOBANKS_PYTHON"] if daleobanks_python else [])
    if not all(os.environ.get(n) for n in names):
        why = "real organ checkouts not configured (" + ", ".join(names) + ")"
        if os.environ.get("UNIIMENTE_REQUIRE_ORGANS") == "1":      # CI job 8: a skip would be a silent pass
            pytest.fail(why)
        pytest.skip(why)
    python = Path(os.environ["UNIIMENTE_DALEOBANKS_PYTHON"]) if daleobanks_python else None
    return Path(os.environ["GREG_TEST_DALEOBANKS"]).resolve(), Path(os.environ["GREG_TEST_WMI"]).resolve(), python


def _signal(tmp_path: Path) -> Path:
    path = tmp_path / "signals" / "pod.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(SIGNAL))
    return path


def _organ_ledger(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def _gate_records(body: Body, mission_id: str) -> dict:
    """The mission's DONE actions and the Gate records each one is bound to, read from the Body ledger."""
    ledger = body.journal.ledger
    done = [e.payload for e in body.journal.replay("mission.action")
            if e.payload["mission_id"] == mission_id and e.payload["status"] == "DONE"]
    receipts = [ledger.find(a["receipt"]) for a in done]
    grants = [r.payload["grant_id"] for r in receipts]
    dispatches = [r for r in ledger.by_type("grant_dispatch") if r.payload["grant_id"] in grants]
    outcomes = [r for r in ledger.by_type("outcome") if r.payload.get("action_ref") in
                {r.payload["action_id"] for r in receipts}]
    return {"done": done, "receipts": receipts, "grants": grants, "dispatches": dispatches, "outcomes": outcomes}


# -- E.G1: one founder-signed mission over two real organs, on a Body ----------------------------------------------


def test_signed_exchange_mission_over_real_organs(tmp_path):
    daleobanks, wmi, _ = _organs()
    signal_file = _signal(tmp_path)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[tmp_path / "signals", daleobanks, wmi])
    spec = organ_exchange(daleobanks_root=str(daleobanks), wmi_root=str(wmi), signal=str(signal_file))
    mid = spec["mission_id"]
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    folder = home / "deliveries" / "organs"
    organ_home = workspace(home, mid) / "organs"
    with Body(home, clock=clock) as body:
        body.boot()
        assert body.tick()["missions"][0]["state"] == "WAITING"
        body.engine.book.rebuild()
        [request] = body.engine.book.open_requests()
        assert request["kind"] == "APPROVAL" and request["authority_requested"]["capability"] == "organs.exchange"
    # the light cone holds no organ run: before the founder's decision no organ ran and nothing was delivered
    assert not folder.exists() and not organ_home.exists()

    drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve"}))
    with Body(home, clock=clock) as body:
        states = []
        for _ in range(6):
            clock.advance(30)
            states.append(body.tick()["missions"][0]["state"])
            if states[-1] == "ACHIEVED":
                break
        assert "ACTED" in states and states[-1] == "ACHIEVED", states
        appraised = [e.payload for e in body.journal.replay("mission.appraised") if e.payload["mission_id"] == mid]
        assert appraised and appraised[-1]["verdict"] == "VERIFIED", appraised
        verdict = body.appraise(mid)
        assert verdict["verdict"] == "VERIFIED", verdict["findings"]
        assert verdict["checks"]["deliveries_bound_to_evidence"] is True

        records = _gate_records(body, mid)
        assert [a["capability"] for a in records["done"]] == ["organs.exchange"]
        # one Gate grant, claimed once, receipted once, its outcome recorded once: all bound to this mission's act
        assert len(records["grants"]) == len(set(records["grants"])) == len(records["dispatches"]) \
            == len(records["outcomes"]) == 1
        output = records["receipts"][0].payload["result"]["output"]
        ok, why = body.journal.ledger.verify_chain()
        assert ok, why

    # both organs are the real checkouts, at their own heads, and each answered through its own code
    assert output["inputs"]["organs"]["daleobanks_head"] and output["inputs"]["organs"]["wmi_head"]
    assert output["legs_verified"] == {"wealthmachine_verified_request": True, "daleobanks_verified_response": True}
    assert output["verdict"] == "needs_more_evidence"
    assert output["authority_created"] is False and output["external_contact"] is False
    assert output["inputs"]["acceptance"]["ledger_chain_ok"] is True
    canonical = output["inputs"]["canonical"]
    # the organs' outputs inflate no authority: the canonical assessment carries none, a human must approve, and
    # what no organ evidenced stays unresolved instead of being invented
    assert canonical["assessment_execution_authority"] is False
    assert canonical["assessment_requires_human_approval"] is True
    assert canonical["packet_unresolved"], canonical
    # DALEOBANKS's own hash-chained ledger recorded the signed packet under this mission, and the answer to it
    events = [e["event"] for e in _organ_ledger(organ_home / "daleobanks" / "decision_ledger.jsonl")]
    assert events == ["venture_packet_signed", "venture_assessment"], events
    signed_packet = _organ_ledger(organ_home / "daleobanks" / "decision_ledger.jsonl")[0]
    assert signed_packet["payload"]["trace_id"] == mid
    [memo] = folder.glob("exchange-*.md")
    assert "Binding verdict: needs_more_evidence" in memo.read_text()

    # an independent re-run refutes a memo altered after delivery
    memo.write_text(memo.read_text().replace("needs_more_evidence", "go"))
    with Body(home, clock=clock) as body:
        refuted = body.appraise(mid)
    assert refuted["verdict"] == "REFUTED", refuted


# -- E.G3: DALEOBANKS in a two-organ composition on a Body, then through its own content checks -------------------

SOURCE_TEMPLATE = "WealthMachine assessed the DALEOBANKS signal about delivery proof. Binding verdict: {value}.\n"
DRAFT_TEMPLATE = "Our two organs looked at one freight signal about delivery proof. Their verdict: {value}."


def exchange_then_daleobanks_check(*, daleobanks: Path, python: Path, wmi: Path, signal_file: Path,
                                   home: Path) -> dict:
    """The organ-exchange mission, extended by two typed edges and one DALEOBANKS sensor.

    The exchange's receipted ``verdict`` becomes, through ``bind``, a source note and a short draft in the mission
    workspace (fs.write, inside the cone); DALEOBANKS's own checks then read the draft against that source. The
    exchange stays outside the cone, so it waits for the founder. No capability that can publish or contact anyone
    is in the mission at all."""
    spec = organ_exchange(daleobanks_root=str(daleobanks), wmi_root=str(wmi), signal=str(signal_file))
    spec["mission_id"] = spec["mission_id"].replace("m:organs-", "m:organs-draft-")
    source = workspace(home, spec["mission_id"]) / "verdict.txt"
    edge = {"from": {"action_id": "exchange", "field": "verdict"}, "type": "string", "max_bytes": 1024}
    spec["strategies"] += [
        {"action_id": "record-verdict", "capability": "fs.write", "target": "workspace:verdict.txt",
         "params": {"relative_path": "verdict.txt"}, "requires": ["exchanged"], "advances": ["draft_verified"],
         "bind": [{**edge, "param": "content", "template": SOURCE_TEMPLATE}],
         "rationale": "typed edge: the verdict GREG's receipt holds becomes the draft's source"},
        {"action_id": "write-draft", "capability": "fs.write", "target": "workspace:draft.txt",
         "params": {"relative_path": "draft.txt"}, "requires": ["exchanged"], "advances": ["draft_verified"],
         "bind": [{**edge, "param": "content", "template": DRAFT_TEMPLATE}],
         "rationale": "typed edge: a short draft that states only the receipted verdict"}]
    spec["success_checks"].append(
        {"check_id": "draft_verified", "description": "DALEOBANKS's own checks and source binding pass on the draft",
         "sensor": {"capability": "daleobanks.verify",
                    "params": {"daleobanks_root": str(daleobanks), "python": str(python), "draft": "draft.txt",
                               "source": str(source), "max_chars": 280},
                    "target": "daleobanks:verify"},
         "predicate": {"op": "equals", "field": "verdict", "value": "VERIFIED"}})
    cone = spec["light_cone"]
    cone["capabilities"] += ["fs.write", "daleobanks.verify"]
    cone["targets"] += ["workspace:*", "daleobanks:verify"]
    cone["max_consequence_class"] = "internal_write"
    return spec


def test_daleobanks_takes_part_in_a_two_organ_mission_and_checks_the_draft_its_result_became(tmp_path):
    daleobanks, wmi, python = _organs(daleobanks_python=True)
    signal_file = _signal(tmp_path)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[tmp_path / "signals", daleobanks, wmi])
    spec = exchange_then_daleobanks_check(daleobanks=daleobanks, python=python, wmi=wmi, signal_file=signal_file,
                                          home=home)
    mid = spec["mission_id"]
    assert not {c for c in spec["light_cone"]["capabilities"] if "publish" in c or "post" in c}
    assert not {s["capability"] for s in spec["strategies"]} & {"daleobanks.publish", "worker.commission"}
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        body.tick()
        body.engine.book.rebuild()
        requests = body.engine.book.open_requests()
        # one founder question, for the organ run; the typed writes inside the cone wait on its result instead
        assert [r["authority_requested"]["capability"] for r in requests] == ["organs.exchange"]
    drop(home, signed(key, body_id, "DECISION", {"request_id": requests[0]["request_id"], "answer": "approve"}))
    with Body(home, clock=clock) as body:
        for _ in range(10):
            clock.advance(30)
            state = body.tick()["missions"][0]["state"]
            if state == "ACHIEVED":
                break
        assert state == "ACHIEVED", state
        verdict = body.appraise(mid)
        assert verdict["verdict"] == "VERIFIED", verdict["findings"]
        records = _gate_records(body, mid)
        observed = [e.payload for e in body.journal.replay("mission.observed")
                    if e.payload["mission_id"] == mid and e.payload["check_id"] == "draft_verified"
                    and e.payload["passed"]]
        reading = body.journal.ledger.find(observed[-1]["receipt"]).payload["result"]["output"]
        bindings = [e.payload.get("bindings") for e in body.journal.replay("mission.action")
                    if e.payload["mission_id"] == mid and e.payload["status"] == "DONE"
                    and e.payload["capability"] == "fs.write"]
        ok, why = body.journal.ledger.verify_chain()
        assert ok, why
    # one Gate grant per consequential act, each claimed, receipted and its outcome recorded once
    assert sorted(a["action_id"] for a in records["done"]) == ["exchange", "record-verdict", "write-draft"]
    assert len(set(records["grants"])) == len(records["dispatches"]) == len(records["outcomes"]) == 3
    exchange_receipt = next(r for r, a in zip(records["receipts"], records["done"]) if a["action_id"] == "exchange")
    # both typed edges came from that one receipt, never from a cache or a hand-off
    assert bindings and all(b and b[0]["from_receipt"] == exchange_receipt.hash for b in bindings), bindings
    result = exchange_receipt.payload["result"]["output"]
    assert result["verdict"] == "needs_more_evidence"
    ws = workspace(home, mid)
    assert (ws / "draft.txt").read_text() == DRAFT_TEMPLATE.replace("{value}", result["verdict"])
    # DALEOBANKS's own EthicsGuard, Critic and PromptFirewall passed the draft, and created no authority
    assert reading["verdict"] == "VERIFIED" and reading["authority_created"] is False
    assert reading["daleobanks"]["ethics"]["approved"] is True and not reading["daleobanks"]["critic"]["blocking_issues"]
    assert "kill_switch_armed" not in reading["daleobanks"]        # the verify path never reaches the publish gate
    # DALEOBANKS ran inside this mission: its ledger holds the packet it signed under this mission id
    organ_ledger = _organ_ledger(ws / "organs" / "daleobanks" / "decision_ledger.jsonl")
    assert [e["event"] for e in organ_ledger] == ["venture_packet_signed", "venture_assessment"]
    assert organ_ledger[0]["payload"]["trace_id"] == mid
    # its content checks recorded no decision at all: nothing was requested of its publishing gate
    assert _organ_ledger(ws / "daleobanks" / "decision_ledger.jsonl") == []


# -- E.G2: the same mission in a real, supervised Body process, killed while an organ runs -----------------------

OBSERVER = r'''
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from events.spine import EventSpine
from greg.journal import Journal
from provenance.ledger import EvidenceLedger
home, mid = Path(sys.argv[2]), sys.argv[3]
config = json.loads((home / "body.json").read_text())
# read-only, and a line the Body is still writing is left out (never acknowledged), as greg.body.observe does
ledger = EvidenceLedger(config["constitution_hash"], str(home / "ledger.jsonl"), read_only=True, tail="ignore")
journal = Journal(EventSpine(ledger), actor="spiffe://uniimente.internal/greg/test-observer")
mine = lambda kind: [e.payload for e in journal.replay(kind) if e.payload.get("mission_id") == mid]
actions = mine("mission.action")
receipts = {a["receipt"]: ledger.find(a["receipt"]) for a in actions if a.get("receipt")}
grants = {r.payload["grant_id"] for r in receipts.values()}
approved = {r.payload["grant_id"] for r in ledger.by_type("event")
            if r.payload.get("type") == "greg.authority.grant_issued" and r.payload.get("founder_approved_scope")}
out = {"actions": [{k: a.get(k) for k in ("action_id", "capability", "status", "attempt", "grant_id", "receipt")}
                   for a in actions],
       "requests": [{"request_id": r["request_id"], "kind": r["kind"],
                     "capability": (r.get("authority_requested") or {}).get("capability"),
                     "grant_id": (r.get("authority_requested") or {}).get("grant_id")}
                    for r in mine("decision.requested")],
       "achieved": bool(mine("mission.achieved")), "appraised": [a["verdict"] for a in mine("mission.appraised")],
       "recovered": len(journal.replay("body.recovered")),
       # the organ run is this mission's one act outside its cone: only the founder's approval scopes its grants
       "dispatched_grants": [r.payload["grant_id"] for r in ledger.by_type("grant_dispatch")
                             if r.payload["grant_id"] in approved],
       "receipted_grants": sorted(grants),
       "outputs": [r.payload["result"].get("output") for r in receipts.values()],
       "outcomes": len([r for r in ledger.by_type("outcome")
                        if r.payload.get("action_ref") in {x.payload["action_id"] for x in receipts.values()}]),
       "chain_ok": list(ledger.verify_chain())}
ledger.close()
print(json.dumps(out, default=str))
'''


def observe(home: Path, mid: str) -> dict:
    """What a separate observer process reads from the Body's retained history, opened read-only."""
    proc = subprocess.run([sys.executable, "-c", OBSERVER, str(ROOT), str(home), mid], capture_output=True,
                          text=True, timeout=60, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout)


def _children(pid: int) -> list[tuple[int, str]]:
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if int(stat.rsplit(")", 1)[1].split()[1]) == pid:
            found.append((int(entry.name), cmdline))
    return found


@pytest.mark.skipif(SUPERVISORD is None, reason="supervisord (requirements-dev) not installed")
def test_supervised_body_runs_the_signed_exchange_and_reconciles_a_kill_during_the_organ_run(tmp_path):
    from tests.integration.test_greg_body_supervised import greg, heartbeat, supervisor_endpoint, wait_for
    from greg import service
    daleobanks, wmi, _ = _organs()
    signal_file = _signal(tmp_path)
    home, key = tmp_path / "body", tmp_path / "founder.pem"
    init = ["init"]
    for root in (signal_file.parent, daleobanks, wmi):
        init += ["--read-root", str(root)]
    greg(home, *init)
    public = greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, "founder", "enroll", "--pubkey", public)

    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'sd.log'}\npidfile={tmp_path / 'sd.pid'}\n"
                    + server + "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = "
                    "supervisor.rpcinterface:make_main_rpcinterface\n" + ctl
                    + service.supervisord_program(home, tick_seconds=0.3))
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL)
    folder = home / "deliveries" / "organs"
    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")
        # the founder's request, through the CLI (an interface process that exits at once)
        printed = greg(home, "mission", "new", "organ-exchange", "--daleobanks", str(daleobanks), "--wmi", str(wmi),
                       "--signal", str(signal_file), "--key", str(key), "--no-passphrase").stdout
        mid = organ_exchange(daleobanks_root=str(daleobanks), wmi_root=str(wmi), signal=str(signal_file))["mission_id"]
        assert printed.strip()
        approval = wait_for(lambda: [r for r in observe(home, mid)["requests"] if r["kind"] == "APPROVAL"],
                            what="the approval boundary")[0]
        assert approval["capability"] == "organs.exchange" and not folder.exists()

        greg(home, "decide", approval["request_id"], "approve", "--reason", "run the organs",
             "--key", str(key), "--no-passphrase")
        # SIGKILL the Body while WealthMachine's organ process (its child) is assessing the packet
        deadline = time.time() + 60
        while not [p for p, cmd in _children(first["pid"]) if str(wmi) in cmd]:
            assert time.time() < deadline, "the WealthMachine organ process never started"
            time.sleep(0.005)
        os.kill(first["pid"], signal.SIGKILL)
        killed = observe(home, mid)
        assert killed["dispatched_grants"] and not killed["receipted_grants"]   # claimed, never receipted
        second = wait_for(lambda: heartbeat(home)["pid"] != first["pid"] and heartbeat(home)["state"] == "RUNNING"
                          and heartbeat(home), what="supervisor restart")

        reconcile = wait_for(lambda: [r for r in observe(home, mid)["requests"] if r["kind"] == "RECONCILIATION"],
                             what="the reconciliation request")
        time.sleep(2.0)                                           # several ticks while the founder has not answered
        waiting = observe(home, mid)
        assert waiting["recovered"] >= 1
        assert [(a["status"], a["attempt"]) for a in waiting["actions"]] == [("UNCERTAIN", 0)], waiting["actions"]
        assert len([r for r in waiting["requests"] if r["kind"] == "RECONCILIATION"]) == 1
        assert reconcile[0]["grant_id"] == waiting["actions"][0]["grant_id"] == killed["dispatched_grants"][-1]
        assert waiting["dispatched_grants"] == killed["dispatched_grants"], "nothing redispatched while it waits"
        assert not folder.exists() or not list(folder.glob("exchange-*.md"))  # the killed attempt delivered nothing

        # the founder inspected the delivery root: no memo, so the killed attempt's effect did not happen
        greg(home, "decide", reconcile[0]["request_id"], "reconcile_not_executed",
             "--reason", "no memo in the delivery root", "--key", str(key), "--no-passphrase")
        final = wait_for(lambda: (lambda o: o["achieved"] and o["appraised"] and o)(observe(home, mid)),
                         timeout=120, what="closure and appraisal")
    finally:
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=30)
        except subprocess.TimeoutExpired:
            supervisor.kill()

    assert second["pid"] != first["pid"]
    assert final["appraised"][-1] == "VERIFIED", final["appraised"]
    assert [(a["status"], a["attempt"]) for a in final["actions"]] == \
        [("UNCERTAIN", 0), ("RECONCILED_NOT_EXECUTED", 0), ("DONE", 1)], final["actions"]
    # two founder-approved organ dispatches, each under its own grant: the killed one never receipted, the second
    # receipted once with one outcome
    assert len(final["dispatched_grants"]) == len(set(final["dispatched_grants"])) == 2
    assert final["dispatched_grants"][0] == killed["dispatched_grants"][-1]
    assert final["receipted_grants"] == [final["dispatched_grants"][1]] and final["outcomes"] == 1
    assert final["chain_ok"][0] is True, final["chain_ok"]
    [output] = final["outputs"]
    assert output["verdict"] == "needs_more_evidence" and output["legs_verified"]["daleobanks_verified_response"]
    assert output["inputs"]["organs"]["daleobanks_head"] and output["inputs"]["organs"]["wmi_head"]
    [memo] = folder.glob("exchange-*.md")                        # exactly one memo: no duplicate consequence
    assert Path(output["path"]) == memo.resolve() or Path(output["path"]).name == memo.name
    # DALEOBANKS's own ledger keeps both attempts truthfully: the killed one signed a packet and got no answer back
    events = [e["event"] for e in _organ_ledger(workspace(home, mid) / "organs" / "daleobanks" / "decision_ledger.jsonl")]
    assert events.count("venture_packet_signed") == 2 and events.count("venture_assessment") == 1, events
