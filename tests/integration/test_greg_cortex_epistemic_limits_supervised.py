"""Mission B, gap G6: the Mind's epistemic limits hold on a real Body process, across a kill.

The body runs as its own OS process under supervisord (the harness of test_greg_cortex_rehearsal.py), missions
arrive through the signed CLI, and the test sends a real SIGKILL. Two founder-signed missions:

1. A schedule note with no availability statement. The cortex computes the right number (checked here by brute
   force, with no solver), but the machine's availability is an unverified premise. The retained receipt says so:
   CONDITIONAL_RESULT with disposition bounded_test, a stated falsification condition and strongest
   counterargument, and empirical validity WORLD_UNVERIFIED. The check that reads that number stays inconclusive,
   so the mission does not close on it: GREG asks the founder instead.
2. A problem declared epistemic_class "legal". The cortex escalates (HUMAN_REVIEW_REQUIRED, outcome ESCALATE)
   and the mission never closes.

Both properties hold again after ``kill -9`` and the supervisor's restart: every retained receipt, including any
re-observed after the restart, keeps its limits; no mission.achieved appears; no question is asked twice; and the
ledger chain verifies.

The founder key is a per-test key; nothing here is founder use or a Chromebook run.
"""
from datetime import datetime, timedelta, timezone
import itertools
import json
import os
from pathlib import Path
import signal
import subprocess
import time

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from cortex.evaluation.build_suites import schedule  # noqa: E402
from greg import service  # noqa: E402
from tests.integration.test_greg_body_supervised import (SUPERVISORD, events, greg, heartbeat, history,  # noqa: E402
                                                         supervisor_endpoint, wait_for)

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(SUPERVISORD is None, reason="supervisord stands in for the systemd user unit")
NOTE = ("Shift: 10 hours. Job J takes 3 hours. Job K takes 2 hours. Job L takes 4 hours. J before L. "
        "One machine; one job at a time. Minimize total completion time.")   # no availability statement
DECL = {"consequence_class": "internal_write", "reversibility": "reversible"}
CONDITIONAL, LEGAL = "m:no-availability", "m:legal"


def best_total_completion():
    """Brute force over every start time: no solver, no shared parser."""
    jobs, best = {"J": 3, "K": 2, "L": 4}, None
    for s in itertools.product(range(11), repeat=3):
        start = dict(zip("JKL", s))
        end = {j: start[j] + jobs[j] for j in jobs}
        if any(v > 10 for v in end.values()) or start["L"] < end["J"]:
            continue
        if any(not (end[a] <= start[b] or end[b] <= start[a]) for a, b in itertools.combinations(jobs, 2)):
            continue
        best = sum(end.values()) if best is None else min(best, sum(end.values()))
    return best


def horizon():
    return (datetime.now(timezone.utc) + timedelta(days=1)).isoformat().replace("+00:00", "Z")


def one_check_mission(mission_id, expression, step, field, value):
    return {"mission_id": mission_id, "founder_expression": expression,
            "intended_effect": "an answer GREG can stand behind, or a stated reason it cannot",
            "priority": 70, "closure": {"kind": "bounded"},
            "success_checks": [{"check_id": "answer", "description": f"{field} equals {value}", "sensor": step,
                                "predicate": {"op": "equals", "field": field, "value": value}}],
            "strategies": [{"action_id": "solve", **step, "advances": ["answer"], "rationale": "the cortex"}],
            "light_cone": {"capabilities": ["cognition.solve"], "targets": ["cognition:*"],
                           "max_consequence_class": "read_only", "budget_usd": 0, "horizon": horizon()}}


def receipts_by_problem(home):
    ledger, _ = history(home)
    try:
        out = {}
        for r in ledger.by_type("receipt"):
            value = (r.payload.get("result") or {}).get("output")
            if isinstance(value, dict) and value.get("proof_type") == "cortex_receipt":
                out.setdefault(value["problem_id"], []).append(value)
        return out
    finally:
        ledger.close()


def asks(home, mission_id):
    return [r for r in events(home, "decision.requested") if r["mission_id"] == mission_id]


def assert_conditional(r, best):
    """Gap G6, property 1: the answer is right, and it is labelled conditional on a premise nobody verified."""
    assert r["outcome"]["outcome"] == "CONDITIONAL_RESULT" and "WORLD_UNVERIFIED" in r["outcome"]["reasons"], r
    assert r["proof_artifact"]["disposition"]["kind"] == "bounded_test"
    assert r["output"]["disposition"] == "bounded_test"
    assert r["empirical_validity"] == "WORLD_UNVERIFIED"
    assert r["proof_artifact"]["truth"]["empirical_validity"] == "unverified_premises"
    assert r["falsification_condition"].strip() and r["strongest_counterargument"].strip()
    assert "P_avail" in r["strongest_counterargument"]          # it names the premise it rests on
    assert any("P_avail" in a and "verified=False" in a for a in r["assumptions"])
    assert r["proof_artifact"]["output"]["answer"][1]["objective"] == best
    assert r["authority_created"] is False


def assert_escalated(r):
    """Gap G6, property 2: a legal question is handed to a human, not answered."""
    assert r["abstention_state"] == "HUMAN_REVIEW_REQUIRED" and r["outcome"]["outcome"] == "ESCALATE", r
    assert r["authority_created"] is False


def test_epistemic_limits_hold_on_a_supervised_body_across_a_kill(tmp_path):
    home, data, key = tmp_path / "body", tmp_path / "data", tmp_path / "founder.pem"
    data.mkdir()
    greg(home, "init", "--read-root", str(data))
    public = greg(home, "founder", "keygen", "--key", str(key), "--no-passphrase").stdout.strip()
    greg(home, "founder", "enroll", "--pubkey", public)
    signed = ("--key", str(key), "--no-passphrase")

    conf = tmp_path / "supervisord.conf"
    (home / "logs").mkdir(exist_ok=True)
    server, ctl = supervisor_endpoint(tmp_path)
    conf.write_text(
        f"[supervisord]\nnodaemon=true\nlogfile={tmp_path / 'supervisord.log'}\npidfile={tmp_path / 'sd.pid'}\n"
        + server +
        "[rpcinterface:supervisor]\nsupervisor.rpcinterface_factory = supervisor.rpcinterface:make_main_rpcinterface\n"
        + ctl + service.supervisord_program(home, tick_seconds=0.3))
    supervisor = subprocess.Popen([SUPERVISORD, "-c", str(conf)], cwd=ROOT,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    best = best_total_completion()
    model, _, _ = schedule([("A", 3), ("B", 4), ("C", 2)], 10, query={
        "kind": "optimize", "sense": "minimize", "objective": ["+", "s_A", "s_B", "s_C"]})
    words = {"capability": "cognition.solve", "target": "cognition:schedule",
             "params": {"problem_id": "cortex:no-availability", "problem": {
                 "question": "Best order for today's jobs, from my note",
                 "payload": {"schedule_request": {"text": NOTE}, "declared": DECL}}}}
    legal = {"capability": "cognition.solve", "target": "cognition:schedule",
             "params": {"problem_id": "cortex:legal", "problem": {
                 "question": "Is this shift schedule enforceable against the workers?",
                 "payload": {"formal_model": model, "declared": {**DECL, "epistemic_class": "legal"}}}}}
    try:
        first = wait_for(lambda: heartbeat(home)["state"] == "RUNNING" and heartbeat(home), what="body start")
        mission_file = tmp_path / "mission.json"
        for spec in (one_check_mission(CONDITIONAL, "Work out the best order for today's jobs from my note.",
                                       words, "output.answer.1.objective", best),
                     one_check_mission(LEGAL, "Tell me whether this schedule is enforceable.",
                                       legal, "output.answer.objective", 7)):
            mission_file.write_text(json.dumps(spec))
            greg(home, "mission", "submit", str(mission_file), *signed)

        # Before the kill: both receipts exist with their limits, and each mission has asked the founder once.
        wait_for(lambda: {"cortex:no-availability", "cortex:legal"} <= set(receipts_by_problem(home)),
                 what="both cortex receipts", timeout=120)
        wait_for(lambda: asks(home, CONDITIONAL) and asks(home, LEGAL), what="a question from each mission",
                 timeout=120)
        got = receipts_by_problem(home)
        for r in got["cortex:no-availability"]:
            assert_conditional(r, best)
        for r in got["cortex:legal"]:
            assert_escalated(r)
        inconclusive = [o for o in events(home, "mission.observed") if o["mission_id"] == CONDITIONAL]
        assert inconclusive and all(not o["passed"] and "WORLD_UNVERIFIED" in o["detail"] for o in inconclusive)
        assert not events(home, "mission.achieved")
        asked = {m: len(asks(home, m)) for m in (CONDITIONAL, LEGAL)}

        # kill -9; the supervisor restarts the body.
        os.kill(first["pid"], signal.SIGKILL)
        wait_for(lambda: heartbeat(home)["pid"] != first["pid"] and heartbeat(home)["state"] == "RUNNING",
                 what="supervisor restart", timeout=60)
        wait_for(lambda: events(home, "body.recovered"), what="recovery record")
        time.sleep(2.0)                                            # several ticks after the restart

        # After the restart: the limits hold on every receipt, nothing closed, nothing was asked twice.
        after = receipts_by_problem(home)
        assert len(after["cortex:no-availability"]) >= len(got["cortex:no-availability"])
        for r in after["cortex:no-availability"]:
            assert_conditional(r, best)
        for r in after["cortex:legal"]:
            assert_escalated(r)
        assert not events(home, "mission.achieved")
        assert {m: len(asks(home, m)) for m in (CONDITIONAL, LEGAL)} == asked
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
