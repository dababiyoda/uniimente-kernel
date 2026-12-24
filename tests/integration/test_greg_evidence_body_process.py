"""Five evidence claims shown on a real GREG Body process, its ledger read from outside it.

Each claim was shown before only in-process, or on a real process with the decisive part missing:

- C.R8: a capability formed for a mission is recorded as resolving that mission's deficit with ``resume: original
  mission``, the same mission then observes with it and closes; a formed capability whose answer fails the check
  resolves the deficit and closes nothing;
- L.L1 and D.G9's buildable part: two work orders run by a provider that charges money. What the provider charged,
  what each receipt says, what the ledger booked, the mission's spend, the founder's trace and Mission Control are
  one total, and the trace runs from the founder's approval to the appraisal;
- L.L3: one stopped Body is continued three ways from the same bytes, so the same acts are appraised VERIFIED,
  REFUTED on the world, or REFUTED on an edited delivery. Only the verdict differs, and it changes what routing
  knows and which strategy the next mission runs first;
- B.B5: the Mind's confidence type, assumptions, abstention and the input that would change the answer are in the
  retained receipts, and supplying that input does change the answer;
- I.I2: an altered witness, dispatch or receipt record, stored artifact, delivered memo, backup or frozen continuity
  copy is refused by the process that would have used it, and a running Body commits nothing on altered history.

``greg run`` is the Body everywhere except where a test must act inside it: there a driver runs Body.run, the loop
``greg run`` runs, and either waits just before the real appraiser is called or alters one record in memory.

Limits. The provider is a labelled test double named ``claude`` on PATH: it is not Claude Code, no model runs and no
money moves. An altered record is refused because its hash no longer matches; a rewrite that re-hashes every later
record is internally consistent and only a witness kept outside the Body catches it (greg/anchor.py verify_witness,
tests/unit/test_greg_anchor_witness.py). Every founder key is a per-test Ed25519 key, not Alfonso's.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

import pytest

from foundry.systems import cas
from greg import backup, genesis, mission_control, routing
from greg.body import Layout, observe
from greg.missions import MissionBook
from tests.greg_fixtures import (drop, founder_test, host_worker_confinement, make_body, mission, note_check, signed, workspace,
                                 write_strategy)
from tests.unit.test_greg_ventures import organs  # noqa: F401  (pytest fixture: stand-in organs under data/)

ROOT = Path(__file__).resolve().parents[2]
OBSERVER = "spiffe://uniimente.internal/greg/evidence-body-test"
# Cert-bundle variables a host may point outside the system roots: the worker envelope refuses those by design.
CERT_ENV = ("SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "NODE_EXTRA_CA_CERTS")
ENV = {**{k: v for k, v in os.environ.items() if k not in CERT_ENV}, "PYTHONPATH": str(ROOT),
       "GREG_FOUNDER_PASSPHRASE": ""}


def greg(home: Path, *args: str, ok: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run([sys.executable, "-m", "greg", "--home", str(home), *args], cwd=ROOT, env=ENV,
                          capture_output=True, text=True, timeout=180)
    assert not ok or proc.returncode == 0, proc.stderr[-2000:]
    return proc


def run_ticks(home: Path, ticks: int = 6) -> subprocess.CompletedProcess:
    """A whole `greg run` process, from boot to its own exit."""
    return subprocess.run([sys.executable, "-m", "greg", "--home", str(home), "run", "--max-ticks", str(ticks),
                           "--tick-seconds", "0.05"], cwd=ROOT, env=ENV, capture_output=True, text=True, timeout=240)


def start(home: Path, log: Path, env: dict | None = None) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1"],
                            cwd=ROOT, env=env or ENV, stdout=log.open("a"), stderr=subprocess.STDOUT)


def stop(body: subprocess.Popen) -> None:
    if body.poll() is None:
        body.send_signal(signal.SIGTERM)
    try:
        body.wait(timeout=40)
    except subprocess.TimeoutExpired:
        body.kill()
        body.wait(timeout=10)


def rows(home: Path, kind: str, mid: str | None = None) -> list[dict]:
    """The Body's retained events of one kind, read by an observer that cannot write."""
    with observe(home, actor=OBSERVER) as journal:
        return [e.payload for e in journal.replay(kind) if mid is None or e.payload.get("mission_id") == mid]


def answers(home: Path, problem_id: str) -> list[dict]:
    """Every retained cognitive receipt about one problem, oldest first."""
    with observe(home, actor=OBSERVER) as journal:
        found = [(r.payload.get("result") or {}).get("output") for r in journal.ledger.by_type("receipt")]
    return [o for o in found if isinstance(o, dict) and o.get("problem_id") == problem_id]


def outputs_of(home: Path, capability: str) -> list[dict]:
    """What one capability returned, from the receipt of each witnessed dispatch of it."""
    with observe(home, actor=OBSERVER) as journal:
        ran = {w.payload["witness_id"] for w in journal.ledger.by_type("witness")
               if w.payload["capability"] == capability}
        return [r.payload["result"]["output"] for r in journal.ledger.by_type("receipt")
                if r.payload["witness_id"] in ran]


def wait_for(predicate, *, timeout=150, what="condition"):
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


def ledger_order(home: Path, mid: str, *kinds: str) -> list[tuple[str, dict]]:
    """(kind, payload) of one mission's events of these kinds, in the order the ledger holds them."""
    with observe(home, actor=OBSERVER) as journal:
        return [(e.type.removeprefix("greg."), e.payload) for e in journal.replay("")
                if e.type.removeprefix("greg.") in kinds and e.payload.get("mission_id") == mid]


# -- C.R8: Capability Genesis resumes the mission it was opened for -------------------------------------------------

@pytest.mark.skipif(genesis.installed_binary("sha256sum") is None and genesis.installed_binary("shasum") is None,
                    reason="no sha256 tool on this host; genesis would rightly escalate")
def test_a_formed_capability_resumes_the_mission_that_needed_it_and_closes_nothing_by_itself(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    (data / "evidence.bin").write_bytes(b"founder evidence bytes")
    scope = {"capabilities": ["fs.read", "acquired.hash.sha256.*"], "ceiling": "read_only", "auto_attach": True}

    def hashed(expected: str) -> dict:
        return {"check_id": "hashed", "description": "the digest of the evidence is the expected one",
                "sensor": {"function": "hash.sha256", "params": {"path": str(data / "evidence.bin")},
                           "target": "fs:evidence.bin"},
                "predicate": {"op": "equals", "field": "sha256", "value": expected}}

    needs, wrong = "m:needs-a-hash", "m:wrong-digest"
    truth = hashlib.sha256(b"founder evidence bytes").hexdigest()
    drop(home, signed(key, body_id, "MISSION", mission(needs, checks=[hashed(truth)], strategies=[], **scope)))
    ran = run_ticks(home)
    assert ran.returncode == 0, ran.stderr[-2000:]

    trail = ledger_order(home, needs, "deficit.opened", "deficit.resolved", "mission.observed", "mission.achieved")
    kinds = [k for k, _ in trail]
    assert (kinds.count("deficit.opened"), kinds.count("deficit.resolved")) == (1, 1), kinds
    opened, resolved = kinds.index("deficit.opened"), kinds.index("deficit.resolved")
    record = trail[resolved][1]
    assert record["resume"] == "original mission", record
    assert record["deficit_id"] == trail[opened][1]["deficit_id"]
    assert record["capability_id"].startswith("acquired.hash.sha256."), record
    [closed] = [i for i, k in enumerate(kinds) if k == "mission.achieved"]
    passed = [i for i, (k, p) in enumerate(trail) if k == "mission.observed" and p["passed"]]
    assert opened < resolved < passed[0] < closed, kinds      # only an observation made after the detour closes it
    assert [a["verdict"] for a in rows(home, "mission.appraised", needs)] == ["VERIFIED"]
    assert rows(home, "mission.appraised", needs)[0]["checks"]["checks_rederived_from_receipts"] is True

    # The same detour for a mission whose check the formed capability's true answer fails: resolved, never closed.
    (tmp_path / "second").mkdir()
    other, key2, other_id, data2 = make_body(tmp_path / "second")
    (data2 / "evidence.bin").write_bytes(b"founder evidence bytes")
    check = hashed("0" * 64)
    check["sensor"]["params"]["path"] = str(data2 / "evidence.bin")
    drop(other, signed(key2, other_id, "MISSION", mission(wrong, checks=[check], strategies=[], **scope)))
    ran = run_ticks(other)
    assert ran.returncode == 0, ran.stderr[-2000:]
    [record] = rows(other, "deficit.resolved", wrong)
    assert record["resume"] == "original mission"
    trail = ledger_order(other, wrong, "deficit.resolved", "mission.observed")
    after = [p["passed"] for _, p in trail[[k for k, _ in trail].index("deficit.resolved") + 1:]]
    assert after and not any(after), "it was asked again with the formed capability, and the answer still fails"
    assert not rows(other, "mission.achieved", wrong) and not rows(other, "mission.appraised", wrong)


# -- L.L1 and D.G9: money, from the founder's approval to every place it is reported --------------------------------

CHARGED = {"worker-a": 0.1375, "worker-b": 0.0625}        # what the provider charges per order; exact in binary
CLAUDE_DOUBLE = '''#!{python}
# TEST DOUBLE for the `claude` CLI. Not Claude Code, not a model: it does two fixed pieces of work and reports a
# fixed charge for each, in the shape `claude -p --output-format json` reports one.
import json, os, sys
assert sys.argv[1] == "-p" and "--max-budget-usd" in sys.argv, sys.argv
prompt, charged = sys.stdin.read(), {charged!r}
if "add sub()" in prompt:
    order = "worker-a"
    os.makedirs("tests", exist_ok=True)
    open("pkg/calc.py", "w").write("def add(a, b):\\n    return a + b\\n\\n\\ndef sub(a, b):\\n    return a - b\\n")
    open("tests/test_sub.py", "w").write("from pkg.calc import sub\\n\\n\\ndef test_sub():\\n"
                                         "    assert sub(3, 1) == 2\\n    assert sub(1, 3) == -2\\n")
elif "release note" in prompt:
    order = "worker-b"
    open("note.md", "w").write("Release note for " + prompt.split("CONTEXT:\\n", 1)[1].splitlines()[0] + "\\n")
else:
    sys.exit("test double: unknown order")
print(json.dumps({{"type": "result", "is_error": False, "num_turns": 1, "total_cost_usd": charged[order],
                  "result": 'WORK_REPORT: {{"changed": [], "confidence": 1.0}}'}}))
'''


def test_a_paid_mission_is_traced_from_authority_to_reconciliation_at_what_the_provider_charged(tmp_path):
    from tests.integration.test_greg_codex_stub_supervised import make_repo, two_workers
    home, key, body_id, data = make_body(tmp_path, worker_confinement=host_worker_confinement())
    repo, mid = make_repo(data, oracle=False), "m:paid-work"
    founder_test(repo)                                    # what worker-a is accepted on (I.G10)
    tools = tmp_path / "test-double-bin"
    tools.mkdir()
    (tools / "claude").write_text(CLAUDE_DOUBLE.format(python=sys.executable, charged=CHARGED))
    (tools / "claude").chmod(0o755)
    (tmp_path / "no-login").mkdir()                       # an empty HOME: no real login is near this test
    env = {**ENV, "PATH": f"{tools}:{ENV['PATH']}", "HOME": str(tmp_path / "no-login")}
    # Each order may cost 0.50; the cone holds 0.60. The first fits; what it really cost leaves too little for the
    # second at its cap, so the founder is asked for that spend.
    spec = two_workers(mid, repo, budget=0.6)
    for s in spec["strategies"]:
        s["params"]["provider"] = "claude-code"
    drop(home, signed(key, body_id, "MISSION", spec))
    body = start(home, tmp_path / "body.log", env)
    try:
        [ask] = wait_for(lambda: rows(home, "decision.requested", mid), what="the ask for worker-b's spend")
        assert (ask["kind"], ask["action_id"]) == ("APPROVAL", "worker-b")
        greg(home, "decide", ask["request_id"], "approve", "--reason", "pay for the note", "--key",
             str(tmp_path / "founder.pem"), "--no-passphrase")
        wait_for(lambda: rows(home, "mission.appraised", mid), what="the independent appraisal")
    finally:
        stop(body)

    with observe(home, actor=OBSERVER) as journal:
        assert journal.ledger.verify_chain()[0]
        state = MissionBook(journal).missions[mid]
        booked = {e.event_id: e.payload for e in journal.replay("mission.action") if e.payload["mission_id"] == mid}
        receipts = {a["action_id"]: journal.ledger.find(a["receipt"]) for a in booked.values()}
        grants = {r.payload["grant_id"]: r.seq for r in journal.ledger.by_type("grant_dispatch")}
    assert state.status == "ACHIEVED"
    total = sum(CHARGED.values())
    # provider -> receipt -> ledger, per order
    assert {a["action_id"]: a["cost_usd"] for a in booked.values()} == CHARGED
    for action, receipt in receipts.items():
        spend = receipt.payload["result"]["output"]["spend"]
        assert (spend["status"], spend["reported_usd"], spend["charge_usd"]) == ("reported", *[CHARGED[action]] * 2)
        assert grants[receipt.payload["grant_id"]] < receipt.seq                  # dispatched under its own grant
    assert state.spent_usd == total

    # the founder's trace: approval, then the paid act at its cost, then the verdict; its total is the books' total
    trace = json.loads(greg(home, "foundry", "trace", "--mission", mid).stdout)
    spans = trace["missions"][mid]["spans"]
    acted = [s for s in spans if s["kind"] == "mission.action"]
    assert {s["event_id"]: s["cost_usd"] for s in acted} == {e: a["cost_usd"] for e, a in booked.items()}
    assert sum(s["cost_usd"] for s in acted) == trace["metrics"]["cost_usd"] == total
    [paid] = [i for i, s in enumerate(spans) if s.get("receipt") == receipts["worker-b"].hash]
    [answered] = [i for i, s in enumerate(spans) if s["kind"] == "decision.answered"]
    [judged] = [i for i, s in enumerate(spans) if s["kind"] == "mission.appraised"]
    assert (spans[answered]["request_id"], spans[answered]["answer"]) == (ask["request_id"], "approve")
    assert answered < paid < judged and spans[judged]["verdict"] == "VERIFIED"
    why = {c["node"] for c in json.loads(greg(home, "foundry", "why", spans[judged]["event_id"]).stdout)["causes"]}
    assert {"authority:" + ask["request_id"], *("receipt:" + r.hash for r in receipts.values())} <= why, why

    # reconciliation: Mission Control counts it all as measured by the provider and none as reserved at a cap
    [row] = mission_control.cost_rows(list(booked.values()), [{"mission_id": mid, "cone": spec["light_cone"]}], [])
    assert (row["booked_usd"], row["measured_usd"], row["unknown_at_cap_usd"]) == (total, total, 0.0), row


# -- L.L3: the same acts, three verdicts ----------------------------------------------------------------------------

AT_THE_VERDICT = '''
import os, signal, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg.body import Body
home, control, mid, last = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], Path(sys.argv[5])
appraise = Body.appraise


def held(self, mission_id, **kw):
    if mission_id != mid or not last.exists():
        return appraise(self, mission_id, **kw)
    (control / "reached").write_text(str(os.getpid()))
    while not (control / "go").exists():                   # the test SIGKILLs the Body here, or changes something
        time.sleep(0.05)
    verdict = appraise(self, mission_id, **kw)             # the real separate-process appraiser
    os.kill(os.getpid(), signal.SIGTERM)                   # an orderly stop once this tick has recorded it
    return verdict


Body.appraise = held
sys.exit(Body(home).run(tick_seconds=0.1))
'''


def known(home: Path) -> dict[str, dict]:
    with observe(home, actor=OBSERVER) as journal:
        return {r["capability"]: r for r in routing.routing_knowledge(journal)}


def test_the_same_acts_appraised_differently_teach_routing_differently(tmp_path, organs):
    from tests.integration.test_whole_machine_trace import WholeWorld
    from tests.unit.test_greg_goal_gravity import GOAL, MID, expected_w2_request
    world = WholeWorld(tmp_path, organs)
    home = world.home
    rid, _ = expected_w2_request(world)
    # an artifact in the store gives the next mission a second way to write its file
    stock = world.data / "next.txt"
    stock.write_text("next")
    address = "sha256:" + hashlib.sha256(b"next").hexdigest()
    keep = {"capability": "artifact.inspect", "target": "artifact:reports",
            "params": {"namespace": "reports", "address": address}}
    world.submit("MISSION", mission("m:stock", checks=[{
        "check_id": "kept", "description": "the artifact is stored", "sensor": keep,
        "predicate": {"op": "equals", "field": "present", "value": True}}], strategies=[{
            "action_id": "store", "capability": "artifact.store", "target": "artifact:reports",
            "params": {"namespace": "reports", "path": str(stock)}, "advances": ["kept"], "rationale": "keep it"}],
        capabilities=["artifact.store", "artifact.inspect"], targets=("artifact:reports",)), "0-stock.json")
    world.submit("MISSION", world.mission_spec(), "a-mission.json")
    world.submit("GOAL", GOAL(), "b-goal.json")

    driver, shipped = tmp_path / "driver.py", world.ws / "d.txt"
    driver.write_text(AT_THE_VERDICT)

    def to_the_verdict(name: str) -> tuple[subprocess.Popen, Path]:
        control = tmp_path / name
        control.mkdir()
        return subprocess.Popen([sys.executable, str(driver), str(ROOT), str(home), str(control), MID, str(shipped)],
                                cwd=ROOT, env=ENV, stdout=(tmp_path / "body.log").open("a"),
                                stderr=subprocess.STDOUT), control

    body, control = to_the_verdict("first")
    try:
        wait_for(lambda: rid in {r["request_id"] for r in rows(home, "decision.requested")}, what="the founder ask")
        greg(home, "decide", rid, "approve", "--reason", "ship it", "--key", str(tmp_path / "founder.pem"),
             "--no-passphrase")
        wait_for((control / "reached").exists, what="the Body reaching the appraiser")
    finally:
        body.kill()
        body.wait(timeout=20)
    acts = rows(home, "mission.action", MID)
    assert {"think", "assess", "w", "w2"} <= {a["action_id"] for a in acts if a["status"] == "DONE"}
    prefix = (home / "ledger.jsonl").read_bytes()
    kept = tmp_path / "stopped-home"
    shutil.copytree(home, kept)

    nid, ws = "m:next", workspace(home, "m:next")
    following = mission(nid, checks=[note_check("written", ws / "next.txt", "next")], strategies=[
        write_strategy("by-hand", "next.txt", "next", ["written"]),
        {"action_id": "from-store", "capability": "artifact.materialize", "target": "workspace:next.txt",
         "params": {"namespace": "reports", "address": address, "relative_path": "next.txt"},
         "advances": ["written"], "rationale": "the stored copy"}],
        capabilities=["fs.read", "fs.write", "artifact.materialize"], targets=("fs:*", "workspace:next.txt"),
        priority=90)

    def continued(name: str, change) -> tuple[dict, dict, str]:
        """Restore the stopped Body byte for byte, let it come back to its closure, apply ``change`` there, and let
        the separate appraiser judge it. Then a plain `greg run` takes the next mission."""
        shutil.rmtree(home)
        shutil.copytree(kept, home)
        again, at = to_the_verdict(name)
        try:
            wait_for((at / "reached").exists, what="the restarted Body reaching the appraiser")
            change()
            (at / "go").touch()
            assert again.wait(timeout=120) == 0, (tmp_path / "body.log").read_text()[-2000:]
        finally:
            stop(again)
        assert (home / "ledger.jsonl").read_bytes().startswith(prefix), "the acts are the same retained bytes"
        assert [a["receipt"] for a in rows(home, "mission.action", MID)] == [a["receipt"] for a in acts]
        [verdict], knows = rows(home, "mission.appraised", MID), known(home)
        drop(home, signed(world.key, world.body_id, "MISSION", following))
        ran = run_ticks(home)
        assert ran.returncode == 0, ran.stderr[-2000:]
        assert rows(home, "mission.achieved", nid), "the next mission closes either way"
        return verdict, knows, rows(home, "mission.action", nid)[0]["action_id"]

    def edit_memo():
        [memo] = (Layout(home).home / "deliveries" / "ventures").glob("venture-*.md")
        memo.write_text(memo.read_text() + "\nAdded after delivery: approved for $1,000,000.\n")

    # Organs, before any verdict: RailScout's stand-in found gaps, so GREG capped the engine's "go"
    [assessed] = outputs_of(home, "venture.assess")
    assert (assessed["engine_verdict"], assessed["verdict"]) == ("go", "needs_more_evidence")

    good, credited, first = continued("untouched", lambda: None)
    assert good["verdict"] == "VERIFIED"
    bad, blamed, then = continued("world", lambda: shipped.write_text("something else"))
    assert (bad["verdict"], bad["checks"]["world_reobserved"]) == ("REFUTED", False), bad
    for capability in ("cognition.seed.solve", "venture.assess", "fs.write"):
        up, down = credited[capability], blamed[capability]
        assert up["done"] == down["done"] >= 1
        assert (up["verified"], up["refuted"]) == (up["done"], 0), up
        assert (down["verified"], down["refuted"]) == (0, down["done"]), down
        assert routing.reliability(down) < 0.5 < routing.reliability(up)
    # ... and the next mission acts on it: the signed first choice while fs.write is trusted, the other once it is not
    assert (first, then) == ("by-hand", "from-store")

    # I.I2: a delivered memo edited after its receipt is refuted by the separate appraiser; nothing is credited, and
    # no capability is blamed for an edit made after it acted.
    edited, untaught, _ = continued("memo", edit_memo)
    assert (edited["verdict"], edited["checks"]["deliveries_bound_to_evidence"]) == ("REFUTED", False), edited
    assert edited["checks"]["world_reobserved"] is True
    assert all(untaught[c]["verified"] == untaught[c]["refuted"] == 0
               for c in ("cognition.seed.solve", "venture.assess", "fs.write"))


# -- B.B5: the Mind's epistemic limits in the Body's own receipts ---------------------------------------------------

def test_the_minds_epistemic_limits_are_retained_and_name_what_would_change_the_answer(tmp_path):
    pytest.importorskip("networkx")
    pytest.importorskip("scipy")
    from tests.integration.test_greg_compiler_answers_on_body import METHOD, compile_mission
    home, key, body_id, _ = make_body(tmp_path)
    full, truth = compile_mission()
    # the same question with one input left out
    short = json.loads(json.dumps(full).replace("b:compile", "b:short").replace("b-compile", "b-short"))
    for step in [c["sensor"] for c in short["success_checks"]] + short["strategies"]:
        step["params"]["compile"]["data"].pop("sink")
    causal = {"capability": "cognition.solve", "target": "cognition:cause", "params": {
        "problem_id": "b:cause", "operation": "treatment_effect",
        "data": {"design": "observational", "treated": [4], "control": [2]}}}
    cause = mission("m:b-cause", checks=[{"check_id": "effect", "description": "the effect of the treatment",
                                          "sensor": causal, "predicate": {"op": "exists", "field": "output.effect"}}],
                    strategies=[{"action_id": "ask", **causal, "advances": ["effect"], "rationale": "ask the Mind"}],
                    capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")
    drop(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": METHOD}), "a-attach.json")
    for name, spec in (("b", short), ("c", cause)):
        drop(home, signed(key, body_id, "MISSION", spec), f"{name}.json")
    ran = run_ticks(home, 4)
    assert ran.returncode == 0, ran.stderr[-2000:]

    # abstention, and the input that would change it, are retained; the missions stay open and ask
    [lacking, *_] = answers(home, "b:short")
    assert (lacking["state"], lacking["result"], lacking["confidence_type"]) == ("ABSTAIN", None, None)
    assert {"method": METHOD, "missing_inputs": ["sink"]} in lacking["missing_information"], lacking
    assert any("sink" in a for a in lacking["abstentions"])
    unidentified = answers(home, "b:cause")
    assert unidentified and all(o["abstention_state"] == "UNIDENTIFIED" and o["output"]["effect"] is None
                                and o["missing_information"] and o["empirical_validity"] == "WORLD_UNVERIFIED"
                                for o in unidentified), unidentified
    assert not rows(home, "mission.achieved")
    assert {r["mission_id"] for r in rows(home, "decision.requested")} == {"m:b-short", "m:b-cause"}

    # supplying exactly what the receipt named changes the answer, and the answer carries its own limits
    drop(home, signed(key, body_id, "MISSION", full), "d.json")
    ran = run_ticks(home, 4)
    assert ran.returncode == 0, ran.stderr[-2000:]
    [answer, *_] = answers(home, "b:compile")
    assert (answer["state"], answer["result"]["value"]) == ("ANSWERED", truth["value"])
    assert answer["confidence_type"] == "optimality_certificate" and answer["verification_method"]
    assert answer["assumptions"] and answer["uncertainty"]["world_confidence"] is None
    inner = answer["selected_receipt"]
    assert inner["formal_validity"] == "VALID_CONDITIONAL_ON_MODEL"
    assert inner["empirical_validity"] == "WORLD_UNVERIFIED"
    assert inner["falsification_condition"] and inner["strongest_counterargument"]
    assert answer["authority_created"] is False and inner["authority_created"] is False
    assert [a["mission_id"] for a in rows(home, "mission.achieved")] == ["m:b-compile"]
    assert [a["verdict"] for a in rows(home, "mission.appraised", "m:b-compile")] == ["VERIFIED"]


# -- I.I2: altered evidence other than an old ledger event ----------------------------------------------------------

def alter(ledger: Path, record_type: str, change) -> tuple[int, bytes]:
    """Change the payload of the last retained record of one type, leaving every hash as it was."""
    lines = ledger.read_text().splitlines()
    index = max(i for i, line in enumerate(lines) if json.loads(line)["record_type"] == record_type)
    record = json.loads(lines[index])
    change(record["payload"])
    lines[index] = json.dumps(record)
    ledger.write_text("\n".join(lines) + "\n")
    return index, ledger.read_bytes()


def test_altered_witnesses_receipts_artifacts_and_backups_are_refused_by_the_body_that_meets_them(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    ledger = home / "ledger.jsonl"
    source, raw = data / "report.bin", b"the report as delivered"
    source.write_bytes(raw)
    address = "sha256:" + hashlib.sha256(raw).hexdigest()
    keep = {"capability": "artifact.inspect", "target": "artifact:reports",
            "params": {"namespace": "reports", "address": address}}

    def reuse(mid: str) -> dict:
        path = workspace(home, mid) / "copy.bin"
        return mission(mid, checks=[{
            "check_id": "same", "description": "the recovered bytes are the stored ones",
            "sensor": {"capability": "fs.read", "target": "fs:copy.bin", "params": {"path": str(path)}},
            "predicate": {"op": "equals", "field": "sha256", "value": address[7:]}}], strategies=[{
                "action_id": "restore", "capability": "artifact.materialize", "target": "workspace:copy.bin",
                "params": {"namespace": "reports", "address": address, "relative_path": "copy.bin"},
                "advances": ["same"], "rationale": "reuse the stored artifact"}],
            capabilities=["artifact.materialize", "fs.read"], targets=("workspace:copy.bin", "fs:copy.bin"))

    drop(home, signed(key, body_id, "MISSION", mission("m:keep", checks=[{
        "check_id": "kept", "description": "the artifact is stored", "sensor": keep,
        "predicate": {"op": "equals", "field": "present", "value": True}}], strategies=[{
            "action_id": "store", "capability": "artifact.store", "target": "artifact:reports",
            "params": {"namespace": "reports", "path": str(source)}, "advances": ["kept"], "rationale": "keep it"}],
        capabilities=["artifact.store", "artifact.inspect"], targets=("artifact:reports",))))
    ran = run_ticks(home)
    assert ran.returncode == 0, ran.stderr[-2000:]
    drop(home, signed(key, body_id, "MISSION", reuse("m:before")))
    ran = run_ticks(home)
    assert ran.returncode == 0, ran.stderr[-2000:]
    assert {a["mission_id"] for a in rows(home, "mission.achieved")} == {"m:keep", "m:before"}

    # a witness, a dispatch and a receipt, each altered in its own copy of the home
    for record_type, change in (
            ("witness", lambda p: p.update(target="workspace:elsewhere.bin")),
            ("grant_dispatch", lambda p: p.update(grant_id="grant-forged")),
            ("receipt", lambda p: p["result"].update(result_class="positive", output={"forged": True}))):
        copied = tmp_path / f"altered-{record_type}"
        shutil.copytree(home, copied, ignore=shutil.ignore_patterns("*.lock"))
        index, altered = alter(copied / "ledger.jsonl", record_type, change)
        refused = run_ticks(copied, 2)
        assert refused.returncode != 0 and "failed verification on load" in refused.stderr, (record_type, refused)
        assert str(index) in refused.stderr, f"the refusal names the altered record: {refused.stderr[-400:]}"
        assert (copied / "ledger.jsonl").read_bytes() == altered, "the altered bytes are kept as they are"

    # a stored artifact altered after its receipt: the next mission that needs it is refused, and does not close
    stored = Layout(home).artifacts / "sha256" / address[7:9] / address[7:]
    os.chmod(stored, 0o600)
    stored.write_bytes(b"the report as edited...")
    drop(home, signed(key, body_id, "MISSION", reuse("m:after")))
    ran = run_ticks(home)
    assert ran.returncode == 0, ran.stderr[-2000:]
    [refusal] = rows(home, "mission.action", "m:after")
    assert refusal["status"] != "DONE" and "disagree with their address" in json.dumps(refusal), refusal
    assert not (workspace(home, "m:after") / "copy.bin").exists()
    assert not rows(home, "mission.achieved", "m:after")

    # the Body's own continuity copy (a founder-signed backup), altered in its store: a Body asked again no longer
    # counts it and takes another; a restore from the altered copy is refused and leaves no body behind
    store = (tmp_path / "offsite").resolve()
    store.mkdir()

    def backed_up(mid: str) -> tuple[list[bool], int]:
        drop(home, signed(key, body_id, "MISSION", backup.mission(store=store, mission_id=mid,
                                                                  accept_same_filesystem=True)))
        ran = run_ticks(home)
        assert ran.returncode == 0, ran.stderr[-2000:]
        return [o["passed"] for o in rows(home, "mission.observed", mid)], len(backup.verified(home, store))

    assert backed_up("m:backup") == ([False, True], 1)
    assert backed_up("m:backup-counts") == ([True], 1), "an intact backup is not taken twice"
    seed = backup.verified(home, store)[0]["seed"]
    packed = json.loads(cas.get(store, seed))["files"]["ledger.jsonl"].removeprefix("sha256:")
    copied = store / "objects" / packed[:2] / packed[2:]
    altered = copied.read_bytes().replace(b"m:before", b"m:forged")
    assert altered != copied.read_bytes()
    copied.write_bytes(altered)
    assert backed_up("m:backup-altered") == ([False, True], 2)
    [why] = [o["why"] for o in outputs_of(home, "body.backup_status") if o["why"] and "damaged" in o["why"]]
    assert why == "the latest verified backup is missing or damaged in the store"
    lost = tmp_path / "new-machine"
    refused = greg(lost, "foundry", "restore", "--store", str(store), "--seed", seed, ok=False)
    assert refused.returncode != 0 and packed in refused.stderr, refused.stderr[-600:]
    assert not (lost / "ledger.jsonl").exists()
    later = backup.verified(home, store)[-1]["seed"]
    greg(tmp_path / "third-machine", "foundry", "restore", "--store", str(store), "--seed", later)
    assert (tmp_path / "third-machine" / "ledger.jsonl").exists(), "the intact copy still restores"
    with observe(home, actor=OBSERVER) as journal:
        assert journal.ledger.verify_chain()[0], "the live history is intact through all of it"


def test_a_body_asked_to_check_the_frozen_continuity_copies_closes_only_on_intact_ones(tmp_path):
    """evolution/repair/continuity holds byte copies of the constitutional artifacts, each named by its hash. No Body
    reads them on its own; a founder-signed mission can have one check them. Copies are used: nothing frozen is
    touched."""
    from evolution.repair import continuity
    from evolution.repair.subjects import SR002
    home, key, body_id, data = make_body(tmp_path)
    digests = sorted({digest for _, digest in SR002.artifacts})
    assert len(digests) >= 10
    for name in ("intact", "altered"):
        (data / name).mkdir()
        for digest in digests:
            (data / name / digest).write_bytes(continuity.read_frozen(digest))
    victim = dict(SR002.artifacts)["policy/consequence_gate.py"]
    with (data / "altered" / victim).open("ab") as copy:
        copy.write(b"\n# altered after freezing\n")
    for name in ("intact", "altered"):
        drop(home, signed(key, body_id, "MISSION", mission(f"m:{name}", checks=[{
            "check_id": digest[:16], "description": f"the frozen copy still hashes to {digest[:16]}",
            "sensor": {"capability": "fs.read", "target": f"fs:{digest}", "params": {"path": str(data / name / digest)}},
            "predicate": {"op": "equals", "field": "sha256", "value": digest}} for digest in digests],
            strategies=[], capabilities=["fs.read"], targets=("fs:*",), ceiling="read_only")))
    ran = run_ticks(home)
    assert ran.returncode == 0, ran.stderr[-2000:]
    assert [a["mission_id"] for a in rows(home, "mission.achieved")] == ["m:intact"]
    assert [a["verdict"] for a in rows(home, "mission.appraised", "m:intact")] == ["VERIFIED"]
    failed = {o["check_id"] for o in rows(home, "mission.observed", "m:altered") if not o["passed"]}
    assert failed == {victim[:16]}, "exactly the altered copy is named"
    assert {r["mission_id"] for r in rows(home, "decision.requested")} == {"m:altered"}, "and the founder is asked"


ALTERED_IN_MEMORY = '''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from greg.body import Body
home, control = Path(sys.argv[2]), Path(sys.argv[3])
tick = Body.tick


def altering(self, *args, **kw):
    if (control / "alter").exists() and not (control / "altered").exists():
        self.ledger._records[1].payload["tampered"] = True       # an old retained record, in the Body's own memory
        (control / "altered").touch()
    return tick(self, *args, **kw)


Body.tick = altering
sys.exit(Body(home).run(tick_seconds=0.1))
'''


def test_a_running_body_commits_nothing_on_top_of_altered_history(tmp_path):
    """A Body whose retained history is altered while it runs refuses at its next tick, so it witnesses and dispatches
    nothing more. The control is the same Body, one mission earlier. (The commit path's own whole-chain check comes
    later than this refusal; tests/unit/test_consequence_gate.py isolates it.)"""
    home, key, body_id, _ = make_body(tmp_path)
    driver, control, log = tmp_path / "driver.py", tmp_path / "control", tmp_path / "body.log"
    driver.write_text(ALTERED_IN_MEMORY)
    control.mkdir()

    def commits(journal) -> tuple[int, int]:
        return tuple(len(journal.ledger.by_type(t)) for t in ("witness", "grant_dispatch"))

    def write(mid: str) -> Path:
        path = workspace(home, mid) / "note.txt"
        drop(home, signed(key, body_id, "MISSION", mission(
            mid, checks=[note_check("noted", path, "ok")], strategies=[write_strategy("w", "note.txt", "ok", ["noted"])],
            capabilities=["fs.read", "fs.write"], targets=("fs:*", "workspace:note.txt"))))
        return path

    body = subprocess.Popen([sys.executable, str(driver), str(ROOT), str(home), str(control)], cwd=ROOT, env=ENV,
                            stdout=log.open("a"), stderr=subprocess.STDOUT)
    try:
        before = write("m:before")
        wait_for(lambda: rows(home, "mission.appraised", "m:before"), what="the mission before the alteration")
        with observe(home, actor=OBSERVER) as journal:
            committed = commits(journal)
        (control / "alter").touch()
        wait_for((control / "altered").exists, what="the alteration")
        after = write("m:after")
        wait_for(lambda: "payload hash mismatch at seq 1" in log.read_text(), timeout=60, what="the refusal")
    finally:
        stop(body)
    assert before.read_text() == "ok" and not after.exists()
    with observe(home, actor=OBSERVER) as journal:              # the file never held the alteration
        assert journal.ledger.verify_chain()[0]
        assert commits(journal) == committed, "no witness and no dispatch after the alteration"
