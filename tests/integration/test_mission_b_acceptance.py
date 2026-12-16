"""Mission B, gap G3: the Mind and a simpler competent baseline on the same task, through the Body's mission path.

Until now every Mind-versus-baseline comparison ran offline (cortex/evaluation/composition_lift). Here both run as
cognition.solve sensors of one founder-signed mission on a Body, on held-out F1 seed 4717: the joined-v1 freeze
recorded the point optimiser (optimize_at_point) wrong and the routed composition right on it. The routed Mind
(estimate -> optimise at the 95th percentile) must cover the demand at near-least cost; the baseline optimises at
the median and under-covers, yet is still a formally valid answer conditional on its point model. That conditional
validity is the epistemic limit the comparison exposes: computation cannot vouch for the model it was handed.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")
pytest.importorskip("scipy")

from cortex.evaluation.composition_lift import run as lift  # noqa: E402
from greg.body import Body  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, mission, signed  # noqa: E402

SEED = 4717
FROZEN = Path(__file__).resolve().parents[2] / "docs/evidence/greg-composition-lift/2026-10-22-joined/results-joined-v1.json"


def frozen_row(seed):
    rows = json.loads(FROZEN.read_text())["heldout"]
    return next(r for r in rows if r["family"] == "F1" and r["seed"] == seed)


def comparison_mission(item):
    mind = {"capability": "cognition.solve", "target": "cognition:mind",
            "params": {"problem_id": f"{item['item_id']}:mind",
                       "chain": {"question": "staff for the 95th percentile of weekly demand at least cost",
                                 "payload": item["payload"], "max_latency_s": lift.CHAIN_BUDGET_S}}}
    baseline = {"capability": "cognition.solve", "target": "cognition:baseline",
                "params": {"problem_id": f"{item['item_id']}:baseline",
                           "problem": {"question": "staff for the median weekly demand at least cost",
                                       "payload": {"formal_model": item["point_model"], "declared": lift.DECL}}}}
    return mission("m:mind-vs-baseline", checks=[
        {"check_id": "mind", "description": "the routed Mind answered", "sensor": mind,
         "predicate": {"op": "equals", "field": "state", "value": "ANSWERED"}},
        {"check_id": "baseline", "description": "the baseline optimiser answered", "sensor": baseline,
         "predicate": {"op": "equals", "field": "output.answer.optimal", "value": True}}],
        strategies=[{"action_id": "mind", **mind, "advances": ["mind"], "rationale": "the routed Mind"},
                    {"action_id": "baseline", **baseline, "advances": ["baseline"], "rationale": "the baseline"}],
        capabilities=["cognition.solve"], targets=("cognition:*",), ceiling="read_only")


def receipts_by_problem(body):
    out = {}
    for r in body.ledger.by_type("receipt"):
        output = (r.payload.get("result") or {}).get("output")
        if isinstance(output, dict) and output.get("problem_id"):
            out.setdefault(output["problem_id"], []).append(output)
    return out


def test_the_mind_beats_a_competent_baseline_on_the_same_task_through_a_signed_mission(tmp_path):
    row = frozen_row(SEED)
    assert (row["arms"]["optimize_at_point"]["result"], row["arms"]["routed_composition"]["result"]) \
        == ("wrong", "correct")                                       # the frozen record this test re-runs live
    item = lift.f1(SEED)
    spec = comparison_mission(item)
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        states = []
        for _ in range(6):
            states.append(body.tick()["missions"][0]["state"])
            clock.advance(31)
            if states[-1] == "ACHIEVED":
                break
        assert states[-1] == "ACHIEVED", states
        got = receipts_by_problem(body)
        mind, baseline = got[f"{item['item_id']}:mind"][-1], got[f"{item['item_id']}:baseline"][-1]
        # the same task, scored by the evaluation's own rule against the planted truth
        assert lift.score(item, mind["answer"]) == "correct", mind["answer"]
        assert lift.score(item, baseline["output"]["answer"]) == "wrong", baseline["output"]["answer"]
        # the epistemic limit: the baseline is a valid answer to the question it was given, and says so
        assert baseline["outcome"]["outcome"] == "ANSWERED_WITHIN_SCOPE"
        assert baseline["formal_validity"] == "VALID_CONDITIONAL_ON_MODEL", baseline["formal_validity"]
        assert any("model validity" in a.lower() for a in baseline["assumptions"]), baseline["assumptions"]
        assert mind["authority_created"] is False and baseline["authority_created"] is False
        appraised = [e.payload for e in body.journal.replay("mission.appraised")
                     if e.payload["mission_id"] == spec["mission_id"]]
        assert appraised and appraised[-1]["verdict"] == "VERIFIED", appraised
        ok, why = body.ledger.verify_chain()
        assert ok, why


# -- the same comparison on a supervised body process, across a kill -9 (BODY tier) ----------------------------

def test_the_same_comparison_closes_on_a_supervised_body_process_across_a_kill(tmp_path):
    """The body runs as its own OS process under supervisord (test_greg_cortex_rehearsal.py's harness); the mission
    arrives through the signed CLI; the body is killed with SIGKILL once a receipt exists and restarted by the
    supervisor; the mission still closes VERIFIED with the Mind correct and the baseline wrong on the same task."""
    import os
    import signal
    import subprocess

    from greg import service
    from tests.integration.test_greg_body_supervised import (SUPERVISORD, events, greg, heartbeat, history,
                                                             supervisor_endpoint, wait_for)
    if SUPERVISORD is None:
        pytest.skip("supervisord stands in for the systemd user unit")
    item = lift.f1(SEED)
    spec = comparison_mission(item)
    home, data, key = tmp_path / "body", tmp_path / "data", tmp_path / "founder.pem"
    data.mkdir()
    greg(home, "init", "--read-root", str(data))
    public = greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, "founder", "enroll", "--pubkey", public)
    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'supervisord.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + server +
        "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, tick_seconds=0.3))
    root = Path(__file__).resolve().parents[2]
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=root,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def answers():
        ledger, _ = history(home)
        try:
            out = {}
            for r in ledger.by_type("receipt"):
                output = (r.payload.get("result") or {}).get("output")
                if isinstance(output, dict) and output.get("problem_id"):
                    out[output["problem_id"]] = output
            return out
        finally:
            ledger.close()

    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")
        mission_file = tmp_path / "mission.json"
        mission_file.write_text(json.dumps(spec))
        greg(home, "mission", "submit", str(mission_file), "--key", str(key), "--no-passphrase")
        wait_for(lambda: answers(), what="a first receipt", timeout=120)
        assert not events(home, "mission.achieved")              # the kill lands while the mission is open
        os.kill(first["pid"], signal.SIGKILL)
        wait_for(lambda: heartbeat(home)["pid"] != first["pid"] and heartbeat(home)["state"] == "RUNNING",
                 what="supervisor restart", timeout=60)
        wait_for(lambda: events(home, "body.recovered"), what="recovery record")
        wait_for(lambda: [m for m in events(home, "mission.achieved") if m["mission_id"] == spec["mission_id"]],
                 what="mission closure", timeout=180)
        appraisal = wait_for(lambda: [a for a in events(home, "mission.appraised")
                                      if a["mission_id"] == spec["mission_id"]], what="appraisal", timeout=120)[-1]
        assert appraisal["verdict"] == "VERIFIED", appraisal
        got = answers()
        mind, baseline = got[f"{item['item_id']}:mind"], got[f"{item['item_id']}:baseline"]
        assert lift.score(item, mind["answer"]) == "correct"
        assert lift.score(item, baseline["output"]["answer"]) == "wrong"
        assert baseline["formal_validity"] == "VALID_CONDITIONAL_ON_MODEL"
        assert mind["authority_created"] is False and baseline["authority_created"] is False
        ledger, _ = history(home)
        try:
            ok, why = ledger.verify_chain()
            assert ok, why
        finally:
            ledger.close()
    finally:
        supervisor.send_signal(signal.SIGTERM)
        try:
            supervisor.wait(timeout=30)
        except subprocess.TimeoutExpired:
            supervisor.kill()
