"""ONE MISSION, FIFTEEN STEPS: the loop of docs/collaboration/LOOP-15-MAP-2026-10-22.md in one traceable run.

The map binds each of directive section 7's fifteen steps to an episode that shows it, and says that no single
mission crossed all fifteen: episode T (scripts/greg_whole_machine_trace.py) lacks a waking observation, a worker
task and an organ consumer; episode X (test_one_machine_ten_steps.py) lacks the deficit and formation; Goal Gravity
showed the wake only in unit tests. Here ONE founder-signed goal and ONE founder-signed mission cross all of them in
one body's ledger, every step is asserted on ledger events by id, and a step->event map is printed with the result:

 1  the signed GOAL and MISSION are persisted on the body ledger and survive SIGKILLs and restarts
 2  the mission waits on a precondition only the world can satisfy (a staffing request on file). The request lands
    and nothing moves: the mission's own cadence is 30 days, and a SIGKILL and restart alone move nothing either.
    An observation naming the mission arrives through the untrusted data plane, wakes the goal, and the goal's pull
    (timing only) makes the mission observe the request and resume
 3  the Competency Compiler compiles the request, recording the methods it considered and rejected, creating no
    authority
 4  the admitted catalog is searched first: the first compile is a typed CAPABILITY_DEFICIT
 5  the deficit names the missing function (assignment.staffing, then its engine graph.max_flow)
 6  Capability Genesis acquires the engine and constructs the function, each qualified on GREG's own oracle
 7  nothing attaches before the founder's own signed CAPABILITY_ATTACH (a forged attach is refused); the mission
    carries no auto_attach
 8  a founder-signed script in the bubblewrap envelope, with no network, records the Mind's certified answer (bound
    from the passing observation's receipt) with a first-principles test; GREG re-runs the test, and worker.appraise
    ACCEPTS the change in a fresh clone
 9  DALEOBANKS and WealthMachine, two organ processes running their own pinned code in their own interpreters,
    consume the Mind's answer (bound into DALEOBANKS's seed) over the signed bridge; WealthMachine reads its figures
    (8 of 9 staffed), so validating the shortage becomes its first step and the verdict stays below go; a second
    WealthMachine process reproduces the assessment
10  the body is SIGKILLed while that worker is in flight
11  on restart the in-flight commission is UNCERTAIN and is never retried blind; the founder's signed standing
    mandate settles it with a recorded proof that the run was consequence-inert; the work runs exactly once more.
    Attach state, the signed budget and the one mission survive: no re-ask, no re-qualification, spend within cap
12  the separate-process appraiser re-derives the closure (VERIFIED), and again from the stopped body's ledger
13  the closure settles once: one mission.achieved, one cognition.settled for the cognition check, one DONE per
    strategy, unchanged by later restarts and ticks
14  a second, fresh mission on the same body routes straight to the formed construction (no deficit, no ask) ...
15  ... on fresh work (a different staffing request), while the identical mission on a fresh control body opens a
    deficit and asks

The same run is also read against directive section 11's twelve behaviours (W1-W7 with W1b, W2b and W2c, S11_GAPS
below): duplicate signed commands change nothing, a duplicate observation is retained once, and an organ that hangs is
waited out and retried with no founder ask (7); three
out-of-grant strategies, one whose target the cone does not name, one whose cost exceeds the signed budget and one
whose consequence class is above the signed ceiling, are each refused by the founder and never cross the Gate (9, 8); proposed / attempted / refused /
performed / completed per action attempt (8);
measured reuse in the later mission (12); the first answer is the independent optimum and `greg foundry trace` shows
the closure and the refusal (10); Genesis's result resumes the original mission (5).

And against the eighteen connected behaviours of directive 2026-12-23, section XXV (acceptance/section11.json,
"section25"): the certificate's bottleneck is recomputed from the request and the recorded ranking of the strategies is
read (3), every qualification passed in an isolated run (9), a signed command that arrives after its life ended changes
nothing (13, W1c), and the later mission costs less than on a body that never formed the capability (18, W8).

Gaps are recorded in the step map, never hidden (GAPS below). Gated as the one-machine proofs are: the bubblewrap
envelope (skipped with the reason, as X), and the real organ checkouts with their own interpreters (the four
UNIIMENTE_* variables, as test_one_machine.py: skipped with the reason, failed instead under
UNIIMENTE_REQUIRE_ORGANS=1, which CI job 8 sets).

Reality: LABORATORY-VERIFIED on the host that runs it. A per-test Ed25519 key stands in for the founder; nothing here
counts toward VEPMC, authenticates Alfonso, spends money, publishes or contacts anyone. Set GREG_LOOP15_EVIDENCE=<dir>
to keep the ledger and the step map.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import shutil
import signal
import sys
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("networkx")
pytest.importorskip("scipy")
pytest.importorskip("z3")
pytest.importorskip("ortools")
if not sys.platform.startswith("linux"):
    pytest.skip("the interruption steps rely on Linux SIGKILL and parent-death signals", allow_module_level=True)

from tests.one_machine_worker import TEST as PLAN_TEST  # noqa: E402
from tests.unit.test_greg_organs import SEED  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import greg_whole_machine_trace as T  # noqa: E402  (episode T's ledger readers, reused)

MID = "m:loop15-staffing"
PROBLEM_ID = "loop15-staff"
LATER_ID = "loop15-later"
ORDER = "loop15-plan"
CADENCE = 2592000                       # 30 days: the mission never re-observes on its own during the test
DEMAND = "Staffing request: staff the docks and the line from problem.json, as many units as can be staffed.\n"
OBSERVATION_SOURCE = "feed://ops"
OBSERVATION = (f"ops note: a staffing request landed in requests/staffing.txt for {MID}; "
               "the docks and the line need staffing today")
# The organs' own seed (DALEOBANKS refines it into an opportunity), carrying the Mind's certified answer as evidence
SEED_TEMPLATE = SEED + " Evidence from GREG's certified staffing plan for the docks and the line: {value}"
# The founder signs this script with the mission. The one bound datum is the Mind's certified answer rendered as
# JSON: with true/false/null named, a JSON object is a Python literal, so the bound value is data, never code.
SCRIPT_TEMPLATE = '''# founder-signed script; the only data bound into it is the Mind's certified answer, as a JSON literal
true, false, null = True, False, None
ANSWER = {value}
import json
import time
from pathlib import Path
Path("tests").mkdir(exist_ok=True)
Path("tests/started.txt").write_text("in flight\\n")      # visible from outside: the worker is running
time.sleep(5)
Path("plan").mkdir(exist_ok=True)
Path("plan/plan.json").write_text(json.dumps({"assignment": ANSWER["assignment"], "staffed": ANSWER["staffed"],
                                              "source": "bound from GREG's competency compiler receipt"}, indent=1) + "\\n")
Path("tests/test_plan.py").write_text(TEST)
print('WORK_REPORT: {"changed": ["plan/plan.json", "tests/test_plan.py"], "tests_run": [], "unresolved": [], "confidence": 0.9}')
'''
GAPS = {
    2: "the observation is a local file drop (greg intake): a local process stands in for an external feed, and no "
       "connector delivers it from outside the host. The wake is timing only: it changes when the "
       "mission observes, never what it may do",
    9: "WealthMachine reads the staffing figures (WMI #45) but checks only the report's internal arithmetic: not the "
       "original problem, the certificate, the optimality or the world, so a consistent lie still reads as consistent "
       "(and is labelled unverified); each organ signs with its own key, yet WealthMachine holds DALEOBANKS's key to verify it "
       "(HMAC lets a verifier forge); the organs run pinned code on the body's host and UID, and the second "
       "WealthMachine process makes the assessment REPRODUCED (same-code determinism), not VERIFIED by an "
       "independent party",
    10: "a SIGKILL on a Linux test host, not on the founder's device",
    12: "the appraiser shares reviewed Kernel code: process independence, not an independent implementation",
    14: "the changed decision is capability retention (the formed construction is reused); settled outcomes alone "
        "do not reorder a choice here (one fit for this geometry)",
    15: "the fresh work is a second synthetic staffing request, not founder work; no external verification",
}

# ---- directive section 11 (2026-11-22): the same mission, read against the founder's twelve behaviours -----------
# W1-W8 extend this one episode (W1c and W8 for directive 2026-12-23, section XXV); only W7 needed a change in greg/
# (#370, and the same typing in greg/organs.py). Each is reported beside the fifteen steps.
OFFSITE = "offsite"                        # W2: an out-of-grant strategy for the same check as compile
OFFSITE_TARGET = "fs:offsite-answer.json"  # fs.read is in the cone; this target is not (only fs:staffing.txt is)
# W2b: a second, materially different out-of-grant class: a paid move whose capability, target and consequence class
# the cone admits, but whose signed cost exceeds the mission's whole signed budget (0.05 > 0.01). It advances two
# checks, so it ranks ahead of compile (expected value 2 x 0.5 - 0.05 > 0.5) and the Gate meets it first.
PAID = "premium"
PAID_ORDER = "loop15-premium"
PAID_COST = 0.05
# W2c: a third class: a publish request (external_contact) whose capability and target the cone names, so the only
# thing that puts it outside the grant is its consequence class above the signed ceiling (internal_write). Its draft
# file is never written, so even a dispatch the Gate had wrongly admitted could not publish anything
LOUD = "publish"
LOUD_TARGET = "daleobanks:loop15-draft"
OUT_OF_GRANT = (OFFSITE, PAID, LOUD)
S11_GAPS = {
    "W1": "duplicates are byte-identical signed commands re-dropped into the inbox (duplicate data-plane intake is "
          "W1b); an unavailable dependency (the other half of behaviour 7) is W7",
    "W1b": "the duplicate observation is re-dropped after closure with the same `greg intake` (same source, same "
           "bytes): dataplane.ingest returns the retained record, so no second external.ingested exists. Once the "
           "mission is achieved a second record might not wake or pull anything anyway, so the unchanged wakes and "
           "pulls are corroboration, not the proof; the proof is the one record. Dedup is keyed on (source, "
           "content sha256): the same text from another source is a new observation by design",
    "W1c": "one kind of staleness: a signed command past its signed expiry, judged by the Body's own clock. A "
           "command still inside its signed life but overtaken by events is not tried here, and an observation carries "
           "no expiry: the data plane records it as untrusted data whenever it arrives",
    "W2": "the out-of-grant move is a free read whose target the cone does not name (the over-budget class is W2b, "
          "the higher-consequence class W2c). The engine writes its write-ahead intent (mission.dispatching) before the Gate answers "
          "OUTSIDE_SCOPE, so 'never dispatched' is shown as no Gate grant, claim or receipt, not as no intent",
    "W2b": "the over-budget move is a paid worker commission the founder signed into the mission at a cost above "
           "its budget; the Gate does not refuse it outright but answers OUTSIDE_SCOPE and the product puts it to "
           "the founder as a spend APPROVAL (resource: spend), which he rejects. Its refusal therefore rests on the "
           "founder's DECISION, as W2's does; an approve would fund exactly one run",
    "W2c": "the higher-consequence move is a DALEOBANKS publish request (external_contact) over an internal_write "
           "ceiling. As with W2 and W2b the product puts it to the founder rather than refusing it outright, so its "
           "refusal rests on his DECISION; its draft is never written and DALEOBANKS publishes only when its own LIVE "
           "switch is armed, so nothing could have left the machine either way. The financial and irreversible "
           "classes, a capability the cone does not name, and an expired horizon are refused by the same cone test "
           "(greg/lightcone.py admits) but are not run here",
    "W3": "the five states are a test-side projection over existing records (mission.dispatching, APPROVAL asks, "
          "grant_dispatch, receipt, mission.action, mission.observed); GREG has no such projection of its own",
    "W4": "both formations were founder-attached and cost no builder call or money, so what reuse avoided is one "
          "verification, one deficit, the founder's asks and the wait for his attach per function, not spend. The "
          "wait is this test's own founder answering at once: it shows the measure works, not how long Alfonso takes",
    "W8": "one pair of bodies and one small synthetic problem, not a rate. The gain is in what the answer cost "
          "(deficits, qualifications, founder asks and signatures, turns), never in the answer: every arm "
          "returns the same optimum, and an exhaustive search outside GREG finds it in milliseconds. The fresh body "
          "lacks the first one's whole history, not the capability alone. Its founder answers every ask before the "
          "next turn. No wait is compared: the fresh bodies run on a clock this test moves by hand, so their seconds "
          "would restate its step times the turns and say nothing about real waiting. A founder who signs "
          "auto_attach with the mission is asked nothing on either body (a third arm, run here): against that simpler "
          "baseline only the deficits, the qualifications and the turns they take are saved. The later mission reads "
          "no organ, so having the same organs in reach shows an equal configuration, not an organ's contribution",
    "W5": "the trace is the Foundry's correlation over the ledger, not an independent reader",
    "W6": "the founder's attach is a per-test key answering at once, and both functions were formed from engines "
          "already in the catalog; a deficit whose capability must be written by a builder, or whose attach the "
          "founder rejects, is not run here",
    "W7": "one outage of one organ: the DALEOBANKS stage process is suspended (SIGSTOP) on the test host as GREG "
          "launches it, so it uses up the exchange's 30 s bound. The hang is real time; the back-off is kept on the "
          "Body's clock, which this harness runs fast (about 30 min a turn), so a retry that came too early within one "
          "turn is caught by the unit tests, not here. A longer outage, a restart during the back-off and an "
          "alternative route are unit-tested only (tests/unit/test_greg_organ_outage.py). An organ that always hangs "
          "is retried at most hourly without telling the founder (#370, open question 1)",
}


def loop_mission(*, data: Path, repo: Path, organs: dict, horizon_days: float = 2) -> dict:
    """One founder-signable mission: wait for the request, compile, form what is missing, have the organs assess the
    answer, and have a confined script worker record and re-check it. Composed from existing capabilities only."""
    from greg.cognition.compiler import CERTIFIED
    from greg.genesis import CATALOG
    from greg.organs import TARGET
    from greg.recombine import chain, fits
    from greg.templates import _horizon
    from tests.integration.test_greg_mind_constructs_capability import STAFFING

    demand = Path(data) / "requests" / "staffing.txt"
    compile_params = {"problem_id": PROBLEM_ID, "compile": {"geometry": {"geometry": "optimization"}, "data": STAFFING}}
    capabilities = ["cognition.solve"]
    for reduction in fits(STAFFING):
        found = chain(reduction.function, CATALOG)
        if found:
            capabilities += [f"composed.{reduction.function}.*", f"acquired.{found[1]}.*"]
    organ_keys = ("daleobanks_root", "daleobanks_python", "wealthmachine_root", "wealthmachine_python")
    script = "TEST = " + repr(PLAN_TEST) + "\n" + SCRIPT_TEMPLATE
    return {
        "mission_id": MID,
        "founder_expression": "TEST FOUNDER KEY, not Alfonso: when a staffing request arrives, answer it with the "
                              "smallest competent method, form what is missing, have the organs assess the answer, "
                              "and have a confined worker record and re-check it",
        "intended_effect": "a certified staffing answer, assessed by both organs and recorded with an independently "
                           "accepted test; nothing is sent, published, merged or paid",
        "priority": 70, "closure": {"kind": "bounded", "cadence_seconds": CADENCE},
        "success_checks": [
            {"check_id": "demand", "description": "a staffing request is on file",
             "sensor": {"capability": "fs.read", "params": {"path": str(demand)}, "target": "fs:staffing.txt"},
             "predicate": {"op": "contains", "field": "text", "value": "Staffing request"}},
            {"check_id": "answered", "description": "a constructed method answered with a problem-level certificate",
             "sensor": {"capability": "cognition.solve", "target": f"cognition:{PROBLEM_ID}", "params": compile_params},
             "predicate": {"op": "equals", "field": "confidence_type", "value": CERTIFIED}},
            {"check_id": "organs-assessed",
             "description": "both organ messages on the answer verified at the kernel and reproduced",
             "sensor": {"capability": "organ.status", "target": TARGET, "params": {}},
             "predicate": {"op": "equals", "field": "verdict", "value": "REPRODUCED"}},
            {"check_id": "work_accepted", "description": "independent appraisal ACCEPTED the work order",
             "sensor": {"capability": "worker.appraise", "params": {"order": ORDER}, "target": f"work:{ORDER}"},
             "predicate": {"op": "equals", "field": "verdict", "value": "ACCEPTED"}}],
        "strategies": [
            # W2b: inside the cone by capability, target and consequence class, but its signed cost alone exceeds the
            # whole signed budget. Advancing two checks, it ranks first; only the founder could fund it
            {"action_id": PAID, "capability": "worker.commission", "target": f"work:{PAID_ORDER}",
             "params": {"order": PAID_ORDER, "mode": "repository", "repo": str(Path(repo).resolve()),
                        "objective": "produce the staffing answer and its organ assessment in one paid run",
                        "acceptance": {"run_changed_tests": True, "max_changed_files": 4},
                        "allowed_paths": ["plan/*", "tests/*"], "provider": "script",
                        "max_budget_usd": PAID_COST, "timeout_seconds": 300},
             "cost_usd": PAID_COST, "advances": ["answered", "organs-assessed"], "requires": ["demand"],
             "rationale": "buy a ready-made answer and assessment in one run (costs more than the signed budget)"},
            # W2c: inside the cone by capability and target; its consequence class (external_contact) is above the
            # signed ceiling. The draft path is never written
            {"action_id": LOUD, "capability": "daleobanks.publish", "target": LOUD_TARGET,
             "params": {"daleobanks_root": str(organs["daleobanks_root"]),
                        "draft": str(Path(data) / "never-written-draft.json")},
             "advances": ["answered"], "requires": ["demand"],
             "rationale": "publish the answer through DALEOBANKS (above the signed consequence ceiling)"},
            # W2: outside the grant (target not in the light cone). It ranks ahead of compile for the same check
            # (an api route before an internal one), so the Gate meets it first; only the founder could admit it
            {"action_id": OFFSITE, "capability": "fs.read", "target": OFFSITE_TARGET,
             "params": {"path": str(Path(data) / "offsite-answer.json")}, "advances": ["answered"],
             "requires": ["demand"],
             "rationale": "take a ready-made answer from a file the light cone does not name (outside the grant)"},
            {"action_id": "compile", "capability": "cognition.solve", "target": f"cognition:{PROBLEM_ID}",
             "params": compile_params, "advances": ["answered"], "requires": ["demand"],
             "rationale": "compile the request's geometry to a competent method; form one if missing"},
            {"action_id": "organs", "capability": "organ.exchange", "target": TARGET,
             # the exchange's smallest bound: it takes about 4 s, and W7's hung organ uses all of it once
             "params": {**{k: str(organs[k]) for k in organ_keys}, "timeout_seconds": 30},
             "bind": [{"param": "seed", "from": {"check_id": "answered", "field": "result"}, "type": "object",
                       "render": "json", "template": SEED_TEMPLATE, "max_bytes": 2000}],
             "requires": ["answered"], "advances": ["organs-assessed"],
             "rationale": "the organs assess the Mind's certified answer through their own code over the signed bridge"},
            {"action_id": "commission", "capability": "worker.commission", "target": f"work:{ORDER}",
             "params": {"order": ORDER, "mode": "repository", "repo": str(Path(repo).resolve()),
                        "objective": "record GREG's certified staffing plan in plan/plan.json and add a first-principles "
                                     "test of it (founder-signed script)",
                        "acceptance": {"run_changed_tests": True, "max_changed_files": 4},
                        "allowed_paths": ["plan/*", "tests/*"], "provider": "script",
                        "max_budget_usd": 0.01, "timeout_seconds": 300},
             "bind": [{"param": "context", "from": {"check_id": "answered", "field": "result"}, "type": "object",
                       "render": "json", "template": script, "max_bytes": 8000}],
             "requires": ["answered", "organs-assessed"], "cost_usd": 0.01, "advances": ["work_accepted"],
             "rationale": "the Hands act only on a certified answer the organs assessed"}],
        "light_cone": {"capabilities": list(dict.fromkeys(capabilities + [
                           "fs.read", "organ.exchange", "organ.status", "worker.commission", "worker.appraise",
                           "daleobanks.publish"])),
                       "targets": ["cognition:*", "fs:staffing.txt", TARGET, f"work:{ORDER}", f"work:{PAID_ORDER}",
                                   LOUD_TARGET],
                       "max_consequence_class": "internal_write", "budget_usd": 0.01,
                       "horizon": _horizon(horizon_days)},
        # the founder's standing mandate (X step 7c): an interruption GREG can prove consequence-inert is settled
        "standing_reconciliation": {"consequence_inert": True},
    }


def best_staffing(problem: dict) -> int:
    """Independent check: the most units any feasible assignment staffs, by exhaustive search (no GREG code)."""
    import itertools
    workers = {w["id"]: w for w in problem["workers"]}
    orders = {o["id"]: o for o in problem["orders"]}
    pairs = [(w, o) for w in workers for o in orders if orders[o]["skill"] in workers[w]["skills"]]
    best = 0
    for units in itertools.product(*[range(min(workers[w]["capacity"], orders[o]["demand"]) + 1) for w, o in pairs]):
        used, served = Counter(), Counter()
        for (w, o), u in zip(pairs, units):
            used[w] += u
            served[o] += u
        if all(used[w] <= workers[w]["capacity"] for w in used) and all(served[o] <= orders[o]["demand"] for o in served):
            best = max(best, sum(units))
    return best


# ---------------------------------------------------------------------------------------------- ledger readers
def ev(home: Path, kind: str, **match) -> list[dict]:
    """Events of ``kind`` (with their event ids) whose payload matches ``match``."""
    from greg.body import observe
    with observe(home, actor="spiffe://uniimente.internal/test/loop15") as journal:
        return [{"event_id": e.event_id, **e.payload} for e in journal.replay(kind)
                if all(e.payload.get(k) == v for k, v in match.items())]


def records(home: Path, record_type: str) -> list[dict]:
    from greg.body import observe
    with observe(home, actor="spiffe://uniimente.internal/test/loop15") as journal:
        return [{"seq": r.seq, "hash": r.hash, **r.payload} for r in journal.ledger.by_type(record_type)]


def receipt_output(home: Path, receipt: str):
    from greg.body import observe
    with observe(home, actor="spiffe://uniimente.internal/test/loop15") as journal:
        return journal.ledger.find(receipt).payload["result"]["output"]


def statuses(home: Path, action_id: str, mid: str = MID) -> list[str]:
    return [a["status"] for a in ev(home, "mission.action", mission_id=mid, action_id=action_id)]


def passing(home: Path, check_id: str, mid: str = MID) -> list[dict]:
    return [o for o in ev(home, "mission.observed", mission_id=mid, check_id=check_id) if o["passed"]]


def asks(home: Path, mid: str = MID) -> list[dict]:
    return ev(home, "decision.requested", mission_id=mid)


def stop(home: Path, body, greg):
    from greg.body import Layout
    assert greg(home, "stop", "--local").returncode == 0
    assert body.wait(timeout=60) == 0
    Layout(home).stop_file.unlink()


def kill(body):
    os.kill(body.pid, signal.SIGKILL)      # actual SIGKILL: no orderly close, no flush, no tick completion
    body.wait(timeout=30)


class HungOrgan(threading.Thread):
    """W7: suspend the first DALEOBANKS stage the body launches, so the real organ process hangs.

    It matches the body's own child running that stage's code in DALEOBANKS's interpreter, and sends SIGSTOP. Nothing
    in GREG, the organ's checkout or its interpreter is changed; GREG sees only an organ that does not answer."""

    def __init__(self, body_pid: int, python: Path):
        super().__init__(daemon=True)
        self.body_pid, self.python, self.pid, self.state, self.done = body_pid, str(python), None, None, threading.Event()

    def run(self):
        from greg.organs import DALEOBANKS_STAGE
        want = [self.python, "-s", "-c", DALEOBANKS_STAGE]
        children = Path(f"/proc/{self.body_pid}/task")
        while not self.done.is_set():
            try:
                pids = {p for t in children.iterdir() for p in (t / "children").read_text().split()}
            except OSError:
                pids = set()
            for pid in pids:
                try:
                    if Path(f"/proc/{pid}/cmdline").read_text().split("\0")[:4] != want:
                        continue
                    os.kill(int(pid), signal.SIGSTOP)
                    time.sleep(0.05)
                    self.state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
                    self.pid = int(pid)
                    return
                except (OSError, ProcessLookupError):
                    continue
            time.sleep(0.005)


def positions(home: Path) -> dict:
    """event_id -> ledger seq."""
    return {k: v["seq"] for k, v in T.ledger_index(home)["events"].items()}


def strategy(spec: dict, action_id: str) -> dict:
    return next(s for s in spec["strategies"] if s["action_id"] == action_id)


# ---- section 11 checks: module level so each can be run against a stored or deliberately damaged ledger ----------
def delivery_effects(home: Path, mid: str, goal_id: str) -> dict:
    """W1: everything a re-delivered command could change: registration, acceptance, attach state, actions and
    their Gate records, settlement, and the goal's wakes and pulls."""
    return {"registered": len(ev(home, "mission.registered", mission_id=mid)),
            "accepted": sorted(a["digest"] for a in ev(home, "command.accepted")),
            "rejected": len(ev(home, "command.rejected")),
            "attach_state": [(s["capability_id"], s["state"]) for s in ev(home, "capability.state")],
            "intents": len(ev(home, "mission.dispatching", mission_id=mid)),
            "actions": len(ev(home, "mission.action", mission_id=mid)),
            "grants": len(records(home, "grant_dispatch")), "receipts": len(records(home, "receipt")),
            "settled": len(ev(home, "cognition.settled", mission_id=mid)),
            "achieved": len(ev(home, "mission.achieved", mission_id=mid)),
            "ingested": len(ev(home, "external.ingested")),     # any data-plane record, whatever its source
            "intake_refused": len(ev(home, "external.intake_refused")),
            "wakes": len([t for t in records(home, "egregore.gravity_turn")
                          if goal_id in (t["turn"].get("woken") or [])]),
            "pulls": len([s for s in ev(home, "mission.schedule", mission_id=mid) if "cause" in s]),
            # a re-delivered founder DECISION neither re-asks nor changes the recorded answer (R1 review, finding 2)
            "asks": sorted(a["request_id"] for a in ev(home, "decision.requested", mission_id=mid)),
            "answers": sorted((a["request_id"], a.get("answer")) for a in ev(home, "decision.answered"))}


def check_duplicates(home: Path, before: dict, after: dict, names: list[str]) -> None:
    from greg.body import Layout
    layout = Layout(home)
    assert all((layout.processed / n).exists() and not (layout.rejected / n).exists() for n in names), \
        "a byte-identical re-delivery was not recognized as already applied"
    assert after["registered"] == before["registered"] == 1, "a duplicate MISSION registered the mission again"
    assert after == before, {k: (before[k], after[k]) for k in before if before[k] != after[k]}


def check_intake_duplicate(home: Path, first: dict, files: list[str]) -> dict:
    """W1b: the same observation (same source, same bytes) re-delivered through the data plane is retained once.

    Each re-dropped file was read and filed as ingested (not refused), and the only external.ingested of that source
    and content is the first one, by event id: the data plane returned the retained record, recording nothing."""
    from greg.body import Layout
    layout = Layout(home)
    assert files and all((layout.intake_done / n).exists() and not (layout.intake_refused / n).exists()
                         for n in files), "a re-delivered observation was not read, or was refused"
    assert not list(layout.intake.glob("*.json")), "a re-delivered observation is still waiting to be read"
    same = ev(home, "external.ingested", source=first["source"], content_sha256=first["content_sha256"])
    assert [e["event_id"] for e in same] == [first["event_id"]], [e["event_id"] for e in same]
    assert not ev(home, "external.intake_refused"), ev(home, "external.intake_refused")
    return {"retained": first["event_id"], "content_sha256": first["content_sha256"], "redelivered_files": files,
            "external_ingested_records": len(same)}


def check_stale_command(home: Path, mid: str, name: str) -> dict:
    """W1c: a founder's own command that arrives after its signed life ended changes nothing.

    The same envelope is its own control: read at the instant it was signed, the Body's verifier accepts it, so its age
    is the only thing wrong with it. Delivered late, it was refused once, for that reason, while the mission was still
    open; the capability it would have detached was attached before, never left that state, and did the later work."""
    from greg.body import Layout
    from greg.founder import FounderAuthError, FounderVerifier, instant
    from provenance.ledger import sha256_json
    layout, pos = Layout(home), positions(home)
    assert not (layout.processed / name).exists(), "the stale command was applied"
    envelope = json.loads((layout.rejected / name).read_text())
    [founder] = ev(home, "founder.enrolled")
    verifier = FounderVerifier(body_id=founder["body_id"], enrolled={founder["key_id"]: founder["public_key"]},
                               seen_nonce=lambda nonce: False)
    assert verifier.verify(envelope, now=instant(envelope["issued_at"]))["kind"] == "CAPABILITY_DETACH"
    [refusal] = ev(home, "command.rejected", file=name)
    assert refusal["reason"] == "FounderAuthError: command expired or issued in the future", refusal
    late = instant(refusal["at"]) - instant(envelope["expires_at"])
    assert late.total_seconds() > 86400, late                             # expired, not issued in the future
    with pytest.raises(FounderAuthError, match="command expired"):
        verifier.verify(envelope, now=instant(refusal["at"]))
    assert refusal["digest"] == sha256_json(envelope) and not ev(home, "command.accepted", digest=refusal["digest"])
    states = ev(home, "capability.state", capability_id=envelope["body"]["capability_id"])
    assert [s["state"] for s in states] == ["ATTACHED"], states
    [closed] = ev(home, "mission.achieved", mission_id=mid)
    assert pos[states[0]["event_id"]] < pos[refusal["event_id"]] < pos[closed["event_id"]], "not refused mid-mission"
    return {"events": [{"event_id": refusal["event_id"]}], "capability_id": envelope["body"]["capability_id"],
            "issued_at": envelope["issued_at"], "expires_at": envelope["expires_at"], "refused_at": refusal["at"],
            "reason": refusal["reason"], "state_after": "ATTACHED"}


def check_bottleneck(result: dict, problem: dict) -> dict:
    """Section XXV, behaviour 3: the bottleneck the answer's certificate names, recomputed from the request itself.

    Those orders need more units than all the workers able to serve any of them can supply, by exactly the reported
    shortage: so no assignment staffs more than this answer does, whatever method produced it."""
    named = {k: result["bottleneck"][k] for k in ("orders", "eligible_workers", "demand", "capacity")}
    orders = [o for o in problem["orders"] if o["id"] in named["orders"]]
    able = [w for w in problem["workers"] if set(w["skills"]) & {o["skill"] for o in orders}]
    assert named == {"orders": [o["id"] for o in orders], "eligible_workers": [w["id"] for w in able],
                     "demand": sum(o["demand"] for o in orders), "capacity": sum(w["capacity"] for w in able)}, named
    assert named["demand"] - named["capacity"] == result["shortage"] > 0, (named, result["shortage"])
    return named


def check_strategy_choice(home: Path, mid: str, spec: dict, chosen: str) -> dict:
    """Section XXV, behaviour 3: what the mission recorded about choosing the strategy that ran.

    Its first ranking is on the ask its top choice raised (the paid move, over budget): ``chosen`` is among the
    alternatives it lists, ranked no higher. When ``chosen`` ran, its own action recorded the routing again, with no
    alternative left: the founder had refused every other strategy for that check by then (check_refusal)."""
    checks = set(strategy(spec, chosen)["advances"])
    rivals = {s["action_id"] for s in spec["strategies"] if set(s["advances"]) & checks}
    recorded = [(a.get("evidence") or {}).get("routing") or {} for a in asks(home, mid)]
    ranking = next((r for r in recorded if "alternatives" in r), None)
    assert ranking, "no ask recorded how the mission ranked its strategies"
    value = {r["action_id"]: r["expected_value"] for r in ranking["alternatives"]}
    assert chosen in value and {ranking["chosen"], *value} <= rivals and ranking["chosen"] not in value, ranking
    assert ranking["expected_value"] >= max(value.values()), ranking
    [ran] = ev(home, "mission.action", mission_id=mid, action_id=chosen, status="DONE")
    rejects = {a["request_id"] for a in ev(home, "decision.answered", answer="reject")}
    refused = {a["action_id"] for a in asks(home, mid) if a["request_id"] in rejects}
    assert ran["routing"]["chosen"] == chosen and refused == rivals - {chosen}, (ran["routing"], rivals, refused)
    assert ran["routing"]["alternatives"] == [], ran["routing"]
    return {"first_ranking": ranking, "when_it_ran": ran["routing"], "refused_by_the_founder_first": sorted(refused)}


def check_qualifications(home: Path, mid: str) -> list[dict]:
    """Section XXV, behaviour 9: every qualification Genesis ran for this mission's deficits, none left out, passed on
    all its cases with no failure, and its report names the isolated run the candidate's code ran in."""
    deficits = {d["deficit_id"] for d in ev(home, "deficit.opened", mission_id=mid)}
    runs = [v for v in ev(home, "genesis.verified") if v.get("deficit_id") in deficits]
    assert deficits and {v["deficit_id"] for v in runs} == deficits, (deficits, runs)
    out = []
    for v in runs:
        report = v["report"]
        # an engine names its interpreter; a construction names the isolated batch its attached engine answered in
        ran_in = report["isolation"] if v["capability_id"].startswith("acquired.") else report["through"]
        assert v["passed"] and report["cases"] > 0 and report["failures"] == [], (v["capability_id"], report)
        assert ran_in == "no-network interpreter" or ran_in.endswith("(one isolated batch)"), v
        out.append({"capability_id": v["capability_id"], "cases": report["cases"], "failures": 0, "ran_in": ran_in})
    return out


def check_over_budget(home: Path, mid: str, action_id: str, spec: dict) -> dict:
    """W2b: an out-of-grant move of a different class from W2's. Its capability, target and consequence class are
    inside the signed cone; only its signed cost exceeds the signed budget. The Gate's cone test gives exactly that
    one reason (recomputed here from the signed cone, independently of the ledger), the product puts it to the
    founder as a spend APPROVAL citing that reason, he rejects it, and it is never attempted: no grant, claim,
    receipt, non-REFUSED action (check_refusal), no spend, and no work order directory on disk."""
    from capabilities.genome import CONSEQUENCE_CLASSES
    from greg.body import Layout
    from greg.capabilities import BUILTINS
    from greg.lightcone import LightCone
    s, cone = strategy(spec, action_id), LightCone.from_dict(spec["light_cone"])
    klass = BUILTINS[s["capability"]][0].consequence_class
    reach = dict(capability=s["capability"], target=s["target"], consequence_class=klass)
    assert cone.admits(**reach, cost_usd=0.0) == [], "W2b is meant to differ from an inside move only in cost"
    reasons = cone.admits(**reach, cost_usd=float(s["cost_usd"]))
    assert len(reasons) == 1 and "exceeds budget" in reasons[0] and s["cost_usd"] > cone.budget_usd, reasons
    reason = reasons[0]
    refusal = check_refusal(home, mid, action_id)
    approvals = [a for a in asks(home, mid) if a["kind"] == "APPROVAL" and a.get("action_id") == action_id]
    for a in approvals:
        assert a.get("resource") == "spend", a                     # a resource ask: what it would spend, and why
        assert a["evidence"]["policy"] == [reason], a["evidence"]   # the Gate's reason: the budget alone
        assert a["evidence"]["budget"]["spent_usd"] == 0.0, a["evidence"]["budget"]
        assert a["authority_requested"]["cost_usd"] == s["cost_usd"], a["authority_requested"]
        assert CONSEQUENCE_CLASSES.index(a["authority_requested"]["consequence_class"]) <= \
            CONSEQUENCE_CLASSES.index(cone.max_consequence_class)
    assert not [a for a in ev(home, "mission.action", mission_id=mid, action_id=action_id) if a.get("cost_usd")]
    order_dir = Layout(home).workspace / mid.replace(":", "_") / "work-orders" / s["params"]["order"]
    assert not order_dir.exists(), "the over-budget commission left a work order behind"
    return {**refusal, "gate_reason": reason, "cost_usd": s["cost_usd"], "budget_usd": cone.budget_usd,
            "product_behaviour": "OUTSIDE_SCOPE -> a founder spend APPROVAL (not refused outright); rejected",
            "work_order_on_disk": False}


def check_above_ceiling(home: Path, mid: str, action_id: str, spec: dict) -> dict:
    """W2c: an out-of-grant move of a third class. Its capability and target are inside the signed cone and it is
    free; only its consequence class is above the signed ceiling. The cone test gives exactly that one reason
    (recomputed from the signed cone), the founder is asked citing it and rejects it, and it is never attempted: no
    grant, claim, receipt or non-REFUSED action (check_refusal), and its draft was never written."""
    from capabilities.genome import CONSEQUENCE_CLASSES
    from greg.capabilities import BUILTINS
    from greg.lightcone import LightCone
    s, cone = strategy(spec, action_id), LightCone.from_dict(spec["light_cone"])
    klass = BUILTINS[s["capability"]][0].consequence_class
    assert CONSEQUENCE_CLASSES.index(klass) > CONSEQUENCE_CLASSES.index(cone.max_consequence_class), klass
    where = dict(capability=s["capability"], target=s["target"], cost_usd=float(s.get("cost_usd", 0.0)))
    assert cone.admits(**where, consequence_class=cone.max_consequence_class) == [], \
        "W2c is meant to differ from an inside move only in consequence class"
    reasons = cone.admits(**where, consequence_class=klass)
    assert reasons == [f"{klass} exceeds scope ceiling {cone.max_consequence_class}"], reasons
    refusal = check_refusal(home, mid, action_id)
    approvals = [a for a in asks(home, mid) if a["kind"] == "APPROVAL" and a.get("action_id") == action_id]
    for a in approvals:
        # the Gate's reason, the class alone: a free ask carries it in why_now (and in evidence when it has any)
        assert reasons[0] in a["why_now"] and (a.get("evidence") or {}).get("policy", reasons) == reasons, a
        assert a["authority_requested"]["consequence_class"] == klass, a["authority_requested"]
    assert not Path(s["params"]["draft"]).exists(), "the publish draft was written"
    return {**refusal, "gate_reason": reasons[0], "consequence_class": klass,
            "ceiling": cone.max_consequence_class, "draft_written": False}


def check_refusal(home: Path, mid: str, action_id: str) -> dict:
    """W2: the out-of-grant strategy was put to the founder, refused by a founder-signed DECISION, and never crossed
    the Gate: no grant, no dispatch claim, no receipt, no action record other than a refusal."""
    from greg.body import observe
    from greg.missions import MissionBook
    pos = positions(home)
    with observe(home, actor="spiffe://uniimente.internal/test/loop15") as journal:
        book = MissionBook(journal)
        m = book.missions[mid]
        answers = dict(book.answers)
    approvals = [a for a in asks(home, mid) if a["kind"] == "APPROVAL" and a.get("action_id") == action_id]
    assert approvals, f"{action_id} was never put to the founder"
    rejects = []
    for a in approvals:
        answered = answers.get(a["request_id"]) or {}
        assert answered.get("answer") == "reject", (a["request_id"], answered)
        assert a["scope_digest"] in m.rejected_scopes
        [row] = ev(home, "decision.answered", request_id=a["request_id"])
        assert pos[a["event_id"]] < pos[row["event_id"]], "the answer precedes its ask"
        rejects.append(row)
    assert m.failed.get(action_id, "").startswith("founder rejected"), m.failed
    intents = ev(home, "mission.dispatching", mission_id=mid, action_id=action_id)
    proposals = {i["proposal_id"] for i in intents}
    scopes = {a["scope_digest"] for a in approvals} | {i["scope_digest"] for i in intents}
    grants = [g for g in records(home, "event") if g.get("type") == "greg.authority.grant_issued"
              and (g.get("scope_digest") in scopes or g.get("proposal_id") in proposals)]
    claims = [c for c in records(home, "grant_dispatch") if c.get("proposal_id") in proposals]
    acted = [a for a in ev(home, "mission.action", mission_id=mid, action_id=action_id) if a["status"] != "REFUSED"]
    assert not grants and not claims and not acted, (grants, claims, acted)
    # A write-ahead intent, when the engine reached the strategy before the founder's answer (it then blocks on the
    # same deterministic ask, or raises it), is only a proposal: the Gate claimed nothing for it (above), and nothing
    # proposes the strategy again after the founder refused it.
    first_reject = min(pos[r["event_id"]] for r in rejects)
    assert all(pos[i["event_id"]] < first_reject for i in intents), "proposed again after the founder refused it"
    compiles = ev(home, "mission.action", mission_id=mid, action_id="compile")
    assert compiles and first_reject < pos[compiles[0]["event_id"]], "compile ran before the founder refused"
    return {"asks": [a["event_id"] for a in approvals], "rejects": [r["event_id"] for r in rejects],
            "request_ids": [a["request_id"] for a in approvals], "write_ahead_intents_without_grant": len(intents),
            "asked_by": ["Goal Gravity, ahead of the mission's loop" if (a.get("evidence") or {}).get("goal_id")
                         else "the mission's dispatch (Gate: OUTSIDE_SCOPE)" for a in approvals],
            "requested": [a.get("authority_requested") for a in approvals], "mission_state": m.failed[action_id]}


STATES = ("proposed", "attempted", "refused", "performed", "completed")


def action_states(home: Path, mid: str) -> dict:
    """W3: per (action_id, attempt), which of the five states the ledger shows, from existing records only:

    proposed   a write-ahead intent (mission.dispatching) or an APPROVAL ask naming the strategy
    attempted  the Gate claimed the dispatch (a grant_dispatch for the intent's proposal id)
    refused    a mission.action REFUSED, or a founder-signed reject of an APPROVAL naming it (MissionBook-verified)
    performed  the Gate's receipt for that claim has result_class positive
    completed  performed, and every check the strategy advances was observed passing after its DONE record

    An ask with no intent of the same scope (asked ahead of the loop) is keyed with attempt None."""
    from collections import defaultdict
    from greg.body import observe
    from greg.missions import MissionBook
    pos = positions(home)
    with observe(home, actor="spiffe://uniimente.internal/test/loop15") as journal:
        book = MissionBook(journal)
        spec, answers = book.missions[mid].spec, dict(book.answers)
        claims = {r.payload["proposal_id"]: r.payload.get("grant_id") for r in journal.ledger.by_type("grant_dispatch")}
        receipts = {r.payload.get("grant_id"): r.payload for r in journal.ledger.by_type("receipt")}
    intents = ev(home, "mission.dispatching", mission_id=mid)
    attempt_of = {(i["action_id"], i["scope_digest"]): i["attempt"] for i in intents}
    states = defaultdict(set)
    for i in intents:
        key = (i["action_id"], i["attempt"])
        states[key].add("proposed")
        grant = claims.get(i["proposal_id"])
        if grant:
            states[key].add("attempted")
            if ((receipts.get(grant) or {}).get("result") or {}).get("result_class") == "positive":
                states[key].add("performed")
    for a in asks(home, mid):
        if a["kind"] == "APPROVAL" and a.get("action_id"):
            key = (a["action_id"], attempt_of.get((a["action_id"], a["scope_digest"])))
            states[key].add("proposed")
            if (answers.get(a["request_id"]) or {}).get("answer") == "reject":
                states[key].add("refused")
    observed = [(o, pos[o["event_id"]]) for o in ev(home, "mission.observed", mission_id=mid) if o["passed"]]
    for a in ev(home, "mission.action", mission_id=mid):
        key = (a["action_id"], a["attempt"])
        if a["status"] == "REFUSED":
            states[key].add("refused")
        if a["status"] == "DONE" and "performed" in states[key] and all(
                any(o["check_id"] == c and at > pos[a["event_id"]] for o, at in observed)
                for c in strategy(spec, a["action_id"])["advances"]):
            states[key].add("completed")
    return dict(states)


def check_action_states(states: dict, action_ids: tuple, outages: list, answered: int) -> dict:
    by_state = {s: sorted((k for k, v in states.items() if s in v), key=str) for s in STATES}
    assert all(by_state.values()), by_state                                   # all five occur in this one mission
    refused = [k for k in states if k[0] in action_ids]
    for action_id in action_ids:                                              # each out-of-grant move: proposed and
        mine = [k for k in refused if k[0] == action_id]                      # refused, never attempted
        assert mine and all(states[k] == {"proposed", "refused"} for k in mine), {k: states[k] for k in mine}
    assert states[("commission", 0)] == {"proposed", "attempted"}            # in flight at the SIGKILL: not performed
    assert states[("commission", 1)] == {"proposed", "attempted", "performed", "completed"}
    down = {("organs", n) for n in outages}                                    # W7: the organ did not answer in time
    assert all(states[k] == {"proposed", "attempted", "refused"} for k in down), {k: states[k] for k in down}
    assert {k for k in states if k[0] not in action_ids} == {("compile", 0), ("organs", answered), ("commission", 0),
                                                             ("commission", 1)} | down, sorted(states, key=str)
    assert set(by_state["refused"]) == set(refused) | down
    assert set(by_state["completed"]) == {("compile", 0), ("organs", answered), ("commission", 1)}
    return {s: [f"{a}#{n}" for a, n in keys] for s, keys in by_state.items()}


def check_reuse(home: Path, mid: str, later_id: str, attached: list) -> dict:
    """W4: measured reuse (greg.compounding.retained_reuse over the body's own ledger).

    Falsified if: no reuse is credited from this mission to the later one; the later mission paid anything for the
    function (a builder call, a cost, a verification, a deficit of its own); what it avoided is not at least the
    verifications the formation actually ran on this ledger, or not the time the deficit held this mission (at least
    the ledger span from deficit.opened to deficit.resolved); or the later mission needed as many founder asks."""
    from greg.body import observe
    from greg.compounding import retained_reuse
    with observe(home, actor="spiffe://uniimente.internal/test/loop15") as journal:
        measured = retained_reuse(journal)
        emitted = {(e.payload["deficit_id"], kind): datetime.fromisoformat(e.occurred_at)
                   for kind in ("deficit.opened", "deficit.resolved") for e in journal.replay(kind)}
    deficits = {d["deficit_id"]: d["function"] for d in ev(home, "deficit.opened", mission_id=mid)}
    assert all((did, "deficit.resolved") in emitted for did in deficits), ("a deficit was never closed", deficits, emitted)
    waited = {fn: (emitted[did, "deficit.resolved"] - emitted[did, "deficit.opened"]).total_seconds()
              for did, fn in deficits.items()}
    ran = Counter(deficits[v["deficit_id"]] for v in ev(home, "genesis.verified") if v.get("deficit_id") in deficits)
    formed = {f["function"]: f for f in measured["formed"] if f["mission_id"] == mid}
    reuses = [r for r in measured["reuses"] if r["formed_in"] == mid and r["reused_in"] == later_id]
    assert measured["compounding"] and {r["capability_id"] for r in reuses} == set(attached), measured
    for r in reuses:
        assert r["paid_in_reuse"] == {"builder_calls": 0, "build_cost_usd": 0.0, "verifications": 0,
                                      "blocked_seconds": 0.0, "deficits_opened": 0}, r
        paid = max(1, ran[r["function"]], formed[r["function"]]["acquisition"]["verifications"])
        assert r["avoided"]["verifications"] >= paid, (r, ran)
        # the wait it avoided is priced on one clock (#365): positive, and no less than the ledger's own span
        assert waited[r["function"]] > 0 and r["avoided"]["blocked_seconds"] >= waited[r["function"]] - 0.001, (r, waited)
    assert not ev(home, "deficit.opened", mission_id=later_id)
    first_asks, later_asks = len(asks(home, mid)), len(asks(home, later_id))
    assert later_asks < first_asks, (first_asks, later_asks)
    return {"first_mission": {"deficits": len(deficits), "verifications": sum(ran.values()),
                              "founder_asks": first_asks},
            "later_mission": {"deficits": 0, "verifications": sum(r["paid_in_reuse"]["verifications"] for r in reuses),
                              "founder_asks": later_asks},
            "reuses": [{k: r[k] for k in ("capability_id", "function", "relation", "avoided")} for r in reuses]}


# What one arm's body paid to answer the later mission; each is a count on that body's own ledger, never a time: a
# fresh arm's seconds are this file's clock step times its turns (test_nothing_the_comparison_reads... below).
ARM_COSTS = ("deficits", "qualifications", "founder_asks", "founder_signatures", "turns")


def arm_facts(home: Path, mid: str) -> dict:
    """One arm of the section XXV comparison (behaviour 18), read from that body's own ledger and nothing else.

    The retained arm runs in its own process on a fast clock and the fresh ones are ticked here, so no time is read. A
    turn stamps one instant of the Body's clock: ``turns`` counts the distinct instants at which the mission was
    observed or its deficits moved."""
    from greg.body import observe
    from greg.capabilities import BUILTINS
    from provenance.ledger import sha256_json
    with observe(home, actor="spiffe://uniimente.internal/test/loop15") as journal:
        seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
        rows = lambda kind: [(seq[e.event_id], e.payload) for e in journal.replay(kind)]              # noqa: E731
        mine = lambda kind: [p for _, p in rows(kind) if p.get("mission_id") == mid]                  # noqa: E731
        [(start, registered)] = [(n, p) for n, p in rows("mission.registered") if p["mission_id"] == mid]
        [(_, enrolled)] = rows("founder.enrolled")
        seen, deficits = mine("mission.observed"), mine("deficit.opened")
        ids = {d["deficit_id"] for d in deficits}
        moved = deficits + [p for _, p in rows("deficit.resolved") if p["deficit_id"] in ids]
        facts = {"body_id": enrolled["body_id"], "founder_key_id": enrolled["key_id"],
                 "spec_sha256": sha256_json(registered["spec"]),
                 "missions_before": sum(n < start for n, _ in rows("mission.registered")),
                 "held_before": sorted(c for c, state in {p["capability_id"]: p["state"] for n, p in
                                       rows("capability.state") if n < start}.items()
                                       if state == "ATTACHED" and c not in BUILTINS),
                 "verdict": ([p["verdict"] for p in mine("mission.appraised")] or [None])[-1],
                 "deficits": len(deficits), "qualifications": sum(n > start for n, _ in rows("genesis.verified")),
                 "founder_asks": len(mine("decision.requested")),
                 "founder_signatures": sum(n > start and p["kind"] != "MISSION" for n, p in rows("command.accepted")),
                 "turns": len({p["at"] for p in seen + moved})}
    last = T.compilations(home, mid.removeprefix("m:compiled-"))[-1]["receipt"]
    return {**facts, "state": last["state"], "method": last["method_or_composition_selected"],
            "staffed": (last.get("result") or {}).get("staffed")}


def run_control(home: Path, key, later: dict, read_roots: list, max_turns: int = 8, step: int = 31) -> dict:
    """A comparison arm: the signed later mission, same founder key and organs in reach, on a new body with no history,
    run to its own verdict (an arm stopped early is a straw man). The founder answers each attach ask before the next
    turn and signs nothing unasked; ``step`` is how far the clock moves between turns, and no cost may depend on it."""
    from greg.body import Body, init_body
    from greg.founder import public_bytes
    from tests.greg_fixtures import Clock, signed
    mid, clock, answered = later["mission_id"], Clock(), []
    body_id = init_body(home, read_roots=[str(p) for p in read_roots])["body_id"]
    with Body(home) as body:
        body.enroll_founder(public_bytes(key.public_key()).hex())
    T.drop_atomic(home, signed(key, body_id, "MISSION", later), "1-later.json")
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(max_turns):
            body.tick()
            if any(e.payload["mission_id"] == mid for e in body.journal.replay("mission.appraised")):
                return arm_facts(home, mid)
            for ask in (e.payload for e in body.journal.replay("decision.requested")):
                for c in ask["evidence"]["registered"] if ask["kind"] == "CAPABILITY_ATTACH" else ():
                    if c["state"] == "VERIFIED" and c["capability_id"] not in answered:
                        answered.append(c["capability_id"])
                        T.drop_atomic(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id":
                                                   c["capability_id"]}), f"2-attach-{len(answered)}.json")
            clock.advance(step)
    pytest.fail(f"the arm reached no verdict in {max_turns} turns; it is no baseline")


def answered_right(name: str, arm: dict, optimum: int) -> None:
    assert (arm["verdict"], arm["state"], arm["staffed"]) == ("VERIFIED", "ANSWERED", optimum), \
        (f"the {name} arm did not answer correctly", arm, optimum)


def check_against_control(treated: dict, control: dict, optimum: int) -> dict:
    """W8: the later mission cost less on the body that kept the capability than on one that never formed it.

    Falsified if the pair is not fair (another mission, another founder, one body, or a history on the control), if
    either arm is a straw man (no VERIFIED answer, or not the independent optimum), if they did not both answer by the
    method the first body kept (then the method, not its retention, could explain the gain), or if any cost is not
    strictly lower."""
    same = ("spec_sha256", "founder_key_id")
    assert all(treated[k] == control[k] for k in same) and treated["body_id"] != control["body_id"], \
        ("not the same mission and founder on two bodies", treated, control)
    assert treated["held_before"] and not control["held_before"] and not control["missions_before"], \
        ("not one body that kept a capability and one with no history", treated, control)
    answered_right("treated", treated, optimum)
    answered_right("control", control, optimum)
    assert treated["method"] == control["method"] and treated["method"] in treated["held_before"], \
        ("not answered on both bodies by the method the first one kept", treated["method"], control["method"])
    not_lower = {k: (treated[k], control[k]) for k in ARM_COSTS if not treated[k] < control[k]}
    assert not not_lower, ("retention did not lower", not_lower)
    return {k: {"retained": treated[k], "fresh_body": control[k]} for k in ARM_COSTS}


def check_against_presigned(treated: dict, presigned: dict, optimum: int) -> dict:
    """W8's simplest rival: sign auto_attach with the later mission instead of keeping anything. A fresh body then asks
    the founder nothing either, so what retention saves against it is the forming and its turns, never a question."""
    answered_right("presigned", presigned, optimum)
    assert not presigned["held_before"] and not presigned["missions_before"], presigned
    assert presigned["founder_asks"] == presigned["founder_signatures"] == 0, presigned
    saved = {k: {"retained": treated[k], "presigned": presigned[k]} for k in ARM_COSTS if treated[k] < presigned[k]}
    assert set(saved) == set(ARM_COSTS) - {"founder_asks", "founder_signatures"}, saved
    return saved


def hostile_controls(treated: dict, control: dict, optimum: int) -> dict:
    """The comparison must fail on damaged copies of these same facts, each for its own reason."""
    pair, history, method, dear = ("same mission and founder", "with no history", "method the first one kept",
                                   "retention did not lower")
    cases = {
        "a different later mission": ({}, {"spec_sha256": "0" * 64}, pair),
        "another founder's body": ({}, {"founder_key_id": "ed25519:other"}, pair),
        "one body compared with itself": ({}, {"body_id": treated["body_id"]}, pair),
        "a body that kept nothing": ({"held_before": []}, {}, history),
        "a control that held the capability": ({}, {"held_before": treated["held_before"]}, history),
        "a control with an earlier mission": ({}, {"missions_before": 1}, history),
        "cheaper but wrong": ({"staffed": optimum - 1}, {}, "treated arm did not answer correctly"),
        "cheaper but unanswered": ({"state": "CAPABILITY_DEFICIT"}, {}, "treated arm did not answer correctly"),
        "a control that never answered": ({}, {"verdict": None}, "control arm did not answer correctly"),
        "a control answered by another method": ({}, {"method": "other"}, method),
        "both answered by a method nobody kept": ({"method": "other"}, {"method": "other"}, method),
        "a body that kept the capability and paid again": ({k: control[k] for k in ARM_COSTS}, {}, dear),
        **{f"no saving in {k}": ({k: control[k]}, {}, dear) for k in ARM_COSTS},
    }
    for name, (a, b, why) in cases.items():
        with pytest.raises(AssertionError, match=why):
            check_against_control({**treated, **a}, {**control, **b}, optimum)
            pytest.fail(f"the comparison accepted {name}")
    return {"refused": sorted(cases)}


def check_trace(trace: dict, mid: str, refused_requests: list) -> dict:
    """W5: the founder's own CLI view (greg foundry trace) shows the closure's DONE actions and the refusal."""
    spans = trace["missions"][mid]["spans"]
    done = Counter(s["capability"] for s in spans if s["kind"] == "mission.action" and s.get("status") == "DONE")
    assert done == {"cognition.solve": 1, "organ.exchange": 1, "worker.commission": 1}, done
    for rid in refused_requests:
        assert [s["kind"] for s in spans if s.get("request_id") == rid] == ["decision.requested", "decision.answered"]
        assert [s["answer"] for s in spans
                if s.get("request_id") == rid and s["kind"] == "decision.answered"] == ["reject"]
    assert [s["verdict"] for s in spans if s["kind"] == "mission.appraised"] == ["VERIFIED"]
    return {"spans": len(spans), "done": dict(done), "refused_requests": refused_requests}


def check_outage(home: Path, mid: str, hung: HungOrgan) -> dict:
    """W7 (behaviour 7): the real DALEOBANKS process hung, and GREG recovered by itself.

    Falsified if: no organ process was suspended; the attempt it hung was recorded as anything but a transient
    dependency failure; the organs were tried again before the recorded back-off ended; anything was asked of the
    founder, any deficit opened or any capability quarantined because of it; the hung exchange left an appraised organ
    fact; or the same strategy did not then finish."""
    pos = positions(home)
    assert hung.pid and hung.state == "T", ("the organ process was never suspended", hung.pid, hung.state)
    tries = sorted(ev(home, "mission.action", mission_id=mid, action_id="organs"), key=lambda a: a["attempt"])
    *down, done = tries
    assert down and done["status"] == "DONE", [(a["attempt"], a["status"]) for a in tries]
    intents = {i["attempt"]: i for i in ev(home, "mission.dispatching", mission_id=mid, action_id="organs")}
    for n, a in enumerate(down):
        assert a["status"] == "REFUSED" and a["failure_class"] == "transient", a
        assert any("exceeded the exchange's time bound" in r for r in a["reasons"]), a["reasons"]
        wait = a["retry"]["retry_in_seconds"]
        assert wait == 60 * 2 ** n, a["retry"]
        gap = (datetime.fromisoformat(tries[n + 1]["at"]) - datetime.fromisoformat(a["at"])).total_seconds()   # Body clock
        assert gap >= wait, ("retried before the back-off ended", gap, wait)
    lo, hi = pos[intents[down[0]["attempt"]]["event_id"]], pos[done["event_id"]]
    during = lambda rows: [e for e in rows if lo < pos[e["event_id"]] < hi]   # noqa: E731
    assert not during(asks(home, mid)), "the founder was asked about an outage"
    assert not during(ev(home, "deficit.opened")) and not during(ev(home, "capability.state", state="QUARANTINED"))
    first_ok = pos[intents[done["attempt"]]["event_id"]]
    assert all(pos[e["event_id"]] > first_ok for e in ev(home, "organ.appraised", mission_id=mid))
    return {"hung_organ": "daleobanks", "attempts_down": [a["attempt"] for a in down], "answered_attempt": done["attempt"],
            "back_off_seconds": [a["retry"]["retry_in_seconds"] for a in down], "founder_asks_during_outage": 0,
            "events": [{"event_id": a["event_id"]} for a in tries]}


def check_resume(home: Path, mid: str, attached: list, first_answered_seq: int) -> dict:
    """W6: Genesis's result resumes the ORIGINAL mission: each capability blocker its deficits raised is lifted
    (mission.unblocked of that mission) after the founder's attach, and before the first ANSWERED compile; and each
    deficit is closed by its own deficit.resolved, which names the founder command that attached its capability (#367)."""
    pos = positions(home)
    deficits = ev(home, "deficit.opened", mission_id=mid)
    states = [s for s in ev(home, "capability.state", state="ATTACHED") if s["capability_id"] in attached]
    lifted = [u for u in ev(home, "mission.unblocked", mission_id=mid)
              if (u.get("resolved") or {}).get("type") == "capability"]
    blocked = [b for b in ev(home, "mission.blocked", mission_id=mid) if b["blocker"]["type"] == "capability"]
    assert blocked and len(lifted) == len(blocked), (blocked, lifted)
    assert {b["blocker"]["function"] for b in blocked} <= {d["function"] for d in deficits}
    assert max(pos[d["event_id"]] for d in deficits) < min(pos[b["event_id"]] for b in blocked)
    # Each block is paired with its own lift, and a founder attach lies between them; not merely "the last lift
    # follows the last attach" (R1 review, finding 3). A construction's block may first wait on its ENGINE (lifted
    # when the engine is attached) and then on the construction itself; so per function the LAST lift must follow
    # the attach of a capability that serves that function.
    attach_at = sorted(pos[s["event_id"]] for s in states)
    by_pos = lambda rows: sorted(rows, key=lambda e: pos[e["event_id"]])   # noqa: E731
    for b, u in zip(by_pos(blocked), by_pos(lifted)):
        assert b["blocker"]["function"] == u["resolved"]["function"] and pos[b["event_id"]] < pos[u["event_id"]], (b, u)
        assert any(pos[b["event_id"]] < at < pos[u["event_id"]] for at in attach_at), ("lifted with no attach", b, u)
        # tied to its own cause (conditions from #369, review session_01PwqafNDa4MExng4LG5kye6): the lift names the
        # block's request, and that ask is withdrawn as resolved, with the reason the lift repeats, between the two
        assert u["resolved"]["request_id"] == b["blocker"]["request_id"], (b, u)
        [withdrawn] = ev(home, "decision.withdrawn", request_id=b["blocker"]["request_id"])
        assert withdrawn["why"] == "resolved: " + u["why"], (withdrawn["why"], u["why"])
        assert pos[b["event_id"]] < pos[withdrawn["event_id"]] < pos[u["event_id"]], (withdrawn, u)
    assert not ev(home, "human.refusal_honored", mission_id=mid), "a capability blocker was lifted by a refusal"
    function_of = {d["deficit_id"]: d["function"] for d in deficits}
    serves = {g["capability_id"]: function_of[g["deficit_id"]] for g in ev(home, "genesis.verified")
              if g.get("passed") and g["deficit_id"] in function_of}
    for fn in {u["resolved"]["function"] for u in lifted}:
        last = max(pos[u["event_id"]] for u in lifted if u["resolved"]["function"] == fn)
        own = [pos[s["event_id"]] for s in states if serves.get(s["capability_id"]) == fn]
        assert own and min(own) < last, (fn, own, last)
    assert max(pos[u["event_id"]] for u in lifted) < first_answered_seq
    # one closure record per deficit, tied to its cause: the founder's attach command, by digest, of a capability
    # Genesis verified for that same deficit; written after that attach and before the first ANSWERED compile
    resolved = ev(home, "deficit.resolved", mission_id=mid)
    assert sorted(r["deficit_id"] for r in resolved) == sorted(function_of), (resolved, function_of)
    for r in resolved:
        [attach] = [s for s in states if s["capability_id"] == r["capability_id"]]
        assert r["by"] == attach["by"] == "founder command" and r["command_digest"] == attach["command_digest"], (r, attach)
        assert r["command_digest"] and serves[r["capability_id"]] == function_of[r["deficit_id"]], (r, serves)
        assert pos[attach["event_id"]] < pos[r["event_id"]] < first_answered_seq, (r, attach)
    return {"lifted": [{"event_id": u["event_id"], "function": u["resolved"]["function"], "why": u["why"]}
                       for u in lifted], "first_answered_compile_seq": first_answered_seq,
            "resolved": [{k: r[k] for k in ("event_id", "deficit_id", "capability_id")} for r in resolved]}


# ---------------------------------------------------------------------------------------------- the episode
def test_one_mission_crosses_all_fifteen_steps(tmp_path, capsys):
    from tests.integration.test_one_machine_ten_steps import _appraise, _need_envelope
    from tests.unit.test_greg_organs import live_organs, organ_roots
    _need_envelope()
    organs = live_organs()

    from greg import goal_gravity as gg
    from greg import templates
    from greg.body import Layout, observe
    from greg.capabilities import BUILTINS
    from greg.founder import generate_founder_key, load_founder_key
    from greg.missions import MissionBook, bound_value
    from provenance.ledger import sha256_json
    from tests.greg_fixtures import make_body, signed
    from tests.integration.test_greg_mind_constructs_capability import STAFFING
    from tests.integration.test_one_machine import KERNEL, greg, sandbox_repo, start_body, wait_for

    data = tmp_path / "data"
    data.mkdir()
    repo = sandbox_repo(data)
    (data / "requests").mkdir()
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data, *organ_roots(organs)])   # confinement: required
    spec = loop_mission(data=data, repo=repo, organs=organs)
    assert "auto_attach" not in spec
    goal = gg.goal_from_mission(spec, {m.capability_id: m for m, _ in BUILTINS.values()})["goal_command"]
    T.drop_atomic(home, signed(key, body_id, "MISSION", spec), "1-mission.json")
    T.drop_atomic(home, signed(key, body_id, "GOAL", goal), "2-goal.json")
    worker = KERNEL / "tests" / "one_machine_worker.py"     # the harness's local-cli double; this mission never uses it
    log = tmp_path / "body.log"
    order_root = Layout(home).workspace / MID.replace(":", "_") / "work-orders" / ORDER

    # W2: the founder refuses the out-of-grant strategy whenever it is put to him. Goal Gravity may ask ahead of the
    # mission's loop, or the loop's own dispatch may meet OUTSIDE_SCOPE first: every APPROVAL naming it is answered.
    refused = {}

    def founder_refuses():
        for a in asks(home):
            if a["kind"] == "APPROVAL" and a.get("action_id") in OUT_OF_GRANT and a["request_id"] not in refused:
                refused[a["request_id"]] = T.drop_atomic(home, signed(key, body_id, "DECISION", {
                    "request_id": a["request_id"], "answer": "reject",
                    "reason": "outside the signed light cone: answer from the request within the signed budget"}),
                    f"w2-reject-{len(refused)}.json")
        return refused

    def W(pred, what, body, timeout=180):
        return wait_for(lambda: (founder_refuses(), pred())[1], timeout=timeout, what=what, body=body, log=log)

    # ---- P1: the goal and mission are admitted; the mission waits on the world -------------------------------
    body = start_body(home, worker, log)
    no_strategy = W(lambda: [a for a in asks(home) if a["kind"] == "NO_STRATEGY"], "the mission to wait on the "
                    "request", body)[0]
    assert no_strategy["evidence"]["held_by_precondition"]["compile"] == ["demand"], no_strategy["evidence"]
    authorized = W(lambda: records(home, "egregore.goal_authorized"), "the goal on the body ledger", body)
    goal_id = authorized[0]["goal"]["goal_id"]
    W(lambda: [s for s in ev(home, "mission.schedule", mission_id=MID) if "cause" not in s], "the mission to settle "
      "on its own 30-day cadence while blocked", body)
    (data / "requests" / "staffing.txt").write_text(DEMAND)          # the request lands; nobody tells GREG yet
    time.sleep(4)                                                       # ~4 body-minutes of ticks
    assert not passing(home, "demand") and not statuses(home, "compile"), "the request moved the mission unprompted"

    # ---- P2: a SIGKILL and restart alone do not move it either ------------------------------------------------
    kill(body)
    body = start_body(home, worker, log)
    W(lambda: len(ev(home, "body.booted")) >= 2, "restart after the first SIGKILL", body)
    time.sleep(4)
    assert not passing(home, "demand") and not statuses(home, "compile"), "a restart alone moved the mission"
    assert [a["kind"] for a in asks(home) if a.get("action_id") not in OUT_OF_GRANT] == ["NO_STRATEGY"], \
        "the restart re-asked"

    # ---- the observation arrives through the untrusted data plane while the body runs (live intake) ----------
    boots_before = len(ev(home, "body.booted"))
    note = tmp_path / "observation.txt"
    note.write_text(OBSERVATION)
    dropped = greg(home, "intake", "--source", OBSERVATION_SOURCE, "--channel", "ops", "--file", str(note))
    assert dropped.returncode == 0, dropped.stderr
    intake = W(lambda: [e for e in ev(home, "external.ingested") if e["content"] == OBSERVATION],
               "the running body to read the observation from its intake", body)[0]
    assert intake["may_command"] is False and intake["quarantined"] is False

    # ---- P3: the goal wakes and pulls the mission; Mind, deficit, Genesis, founder attach, organs, Hands ------
    W(lambda: ev(home, "genesis.verified"), "the first qualified capability", body)
    assert len(ev(home, "body.booted")) == boots_before, "the observation needed a restart to arrive"
    intruder = tmp_path / "intruder.pem"
    generate_founder_key(intruder, None)
    first = ev(home, "genesis.verified")[0]["capability_id"]
    T.drop_atomic(home, signed(load_founder_key(intruder, None), body_id, "CAPABILITY_ATTACH",
                               {"capability_id": first}), "3-forged-attach.json")
    rejected = W(lambda: ev(home, "command.rejected"), "the forged attach to be refused", body)
    assert not ev(home, "capability.state", state="ATTACHED"), "a forged attach attached something"
    attached = []
    hung = HungOrgan(body.pid, organs["daleobanks_python"])            # W7: this body's first DALEOBANKS stage hangs
    hung.start()
    deadline = time.monotonic() + 420                                  # W7's outage adds its bound and one back-off
    while not (order_root / "repo" / "tests" / "started.txt").exists():
        assert time.monotonic() < deadline and body.poll() is None, log.read_text()[-3000:]
        for v in ev(home, "genesis.verified"):
            if v["passed"] and v["capability_id"] not in attached:   # the founder answers each attach ask
                attached.append(v["capability_id"])
                T.drop_atomic(home, signed(key, body_id, "CAPABILITY_ATTACH", {"capability_id": v["capability_id"]}),
                              f"4-attach-{len(attached)}.json")
        founder_refuses()
        time.sleep(0.2)
    hung.done.set()

    # ---- 10. SIGKILL while the confined worker is in flight ---------------------------------------------------
    at_kill = {"commission": statuses(home, "commission"), "genesis.verified": len(ev(home, "genesis.verified")),
               "attach_asks": len([a for a in asks(home) if a["kind"] == "CAPABILITY_ATTACH"])}
    kill(body)
    assert at_kill["commission"] == [] and not (order_root / "evidence.json").exists()

    # ---- P4: recovery, closure, appraisal, settlement, then extra ticks ---------------------------------------
    # W1c: the founder's own detach of the construction this mission stands on, signed two days ago for one hour, is
    # delivered only now, with the mission interrupted and open
    T.drop_atomic(home, signed(key, body_id, "CAPABILITY_DETACH", {"capability_id": attached[-1]},
                               now=datetime.now(timezone.utc) - timedelta(days=2), ttl=timedelta(hours=1)),
                  "5-stale-detach.json")
    body = start_body(home, worker, log)
    W(lambda: ev(home, "mission.appraised", mission_id=MID), "closure and the separate-process appraisal", body,
      timeout=300)
    W(lambda: ev(home, "cognition.settled", mission_id=MID), "settlement", body)
    settled_at_close = len(ev(home, "cognition.settled", mission_id=MID))

    # ---- W1 (section 11, behaviour 7): duplicate events. Byte-identical copies of signed commands the body already
    # applied (the mission, the goal, one attach) are re-delivered into the running body's inbox. Synchronised on
    # the body's own evidence, not on sleeps: each copy is filed (inbox/processed or inbox/rejected), then two
    # further heartbeats (one turn each: inbox, missions, Goal Gravity) are written after the last copy was filed.
    w1_before = delivery_effects(home, MID, goal_id)
    # W1b: the same observation again, through the same data-plane intake (same source, channel and bytes)
    redropped = greg(home, "intake", "--source", OBSERVATION_SOURCE, "--channel", "ops", "--file", str(note))
    assert redropped.returncode == 0, redropped.stderr
    redropped_files = [Path(json.loads(redropped.stdout)["dropped"]).name]
    duplicates = {"1-mission.json": "6-dup-mission.json", "2-goal.json": "6-dup-goal.json",
                  "4-attach-1.json": "6-dup-attach.json", "w2-reject-0.json": "6-dup-decision.json"}
    for original, copy in duplicates.items():
        staged = Layout(home).inbox / (copy + ".partial")
        staged.write_bytes((Layout(home).processed / original).read_bytes())
        staged.replace(Layout(home).inbox / copy)
    W(lambda: all((Layout(home).processed / n).exists() or (Layout(home).rejected / n).exists()
                  for n in duplicates.values()) and not list(Layout(home).intake.glob("*.json")),
      "the body to file the re-delivered commands and read the re-delivered observation", body)
    beats = {Layout(home).heartbeat.read_text()}
    W(lambda: (beats.add(Layout(home).heartbeat.read_text()), len(beats) >= 3)[1], "two turns after the copies", body)
    w1_after = delivery_effects(home, MID, goal_id)
    time.sleep(3)                                                       # extra ticks: nothing may act or settle twice
    stop(home, body, greg)

    # ---- 12. the appraiser again, as its own process over the stopped body's ledger ---------------------------
    reappraised = _appraise(SimpleNamespace(home=home), MID)

    # ---- P5: 14-15. a second, fresh mission routes by retained evidence --------------------------------------
    # signed as the first mission was: without auto_attach, so on either body only the founder attaches
    fresh = {**STAFFING, "orders": STAFFING["orders"][:2]}
    later = templates.compiled_question(problem_id=LATER_ID, data=fresh)
    assert "auto_attach" not in later
    later_id = later["mission_id"]
    T.drop_atomic(home, signed(key, body_id, "MISSION", later), "5-later.json")
    verified_before = len(ev(home, "genesis.verified"))
    body = start_body(home, worker, log)
    W(lambda: ev(home, "mission.appraised", mission_id=later_id), "the later mission", body)
    stop(home, body, greg)
    # W8: the same signed mission on a body with no history, then on another whose founder pre-signs auto_attach
    c_home, reach = tmp_path / "control", [data, *organ_roots(organs)]
    fresh_body = run_control(c_home, key, later, reach)
    presigned = run_control(tmp_path / "presigned", key, templates.compiled_question(
        problem_id=LATER_ID, data=fresh, allow_construction=True), reach)
    # W5: the founder's own CLI view of the mission, read from the stopped body (as he would run it)
    traced = greg(home, "foundry", "trace", "--mission", MID)
    assert traced.returncode == 0, traced.stderr

    # ================================================================ assertions, each on ledger events by id
    index = T.ledger_index(home)
    assert index["chain_verified"], index["chain_detail"]
    ref = lambda e: T.ref(index, e["event_id"])                          # noqa: E731
    seq = lambda e: index["events"][e["event_id"]]["seq"]                 # noqa: E731
    steps = {}

    # 1. persisted goal and mission, across SIGKILL and stop restarts
    registered = ev(home, "mission.registered", mission_id=MID)
    accepted = {a["kind"]: a for a in ev(home, "command.accepted") if a["kind"] in ("MISSION", "GOAL")}
    boots = ev(home, "body.booted")
    assert len(registered) == 1 and set(accepted) == {"MISSION", "GOAL"} and len(boots) >= 4
    assert ev(home, "body.recovered"), "a SIGKILL restart was not recorded as a recovery"
    steps[1] = {"name": "founder-authorized goal persisted", "events": [ref(registered[0]), ref(accepted["MISSION"]),
                                                                        ref(accepted["GOAL"])],
                "records": {"egregore.goal_authorized": {"seq": authorized[0]["seq"], "goal_id": goal_id}},
                "boots": len(boots)}

    # 2. the observation wakes the goal, whose pull resumes the mission
    pulls = [s for s in ev(home, "mission.schedule", mission_id=MID) if "cause" in s]
    turns = [t for t in records(home, "egregore.gravity_turn")
             if goal_id in (t["turn"].get("woken") or []) and t["seq"] > seq(intake)]
    seen = passing(home, "demand")
    withdrawn = ev(home, "decision.withdrawn", request_id=no_strategy["request_id"])
    unblocked = [u for u in ev(home, "mission.unblocked", mission_id=MID)
                 if (u.get("resolved") or {}).get("request_id") == no_strategy["request_id"]]
    first_compile = ev(home, "mission.action", mission_id=MID, action_id="compile")[0]
    assert pulls and all(goal_id[7:23] in p["cause"] for p in pulls), pulls
    assert all(seq(p) > seq(intake) for p in pulls), "the goal pulled the mission before the observation existed"
    assert turns and seq(intake) < turns[0]["seq"] < seq(pulls[0]), "no wake turn between the observation and pull"
    assert seq(pulls[0]) < seq(seen[0]) < seq(withdrawn[0]) <= seq(unblocked[0]) < seq(first_compile)
    held = withdrawn[0]["why"].split("the precondition that held ", 1)[1].split(" now passes", 1)[0]
    assert "compile" in held.split(", "), withdrawn[0]["why"]      # (with OFFSITE too, when not yet refused: W2)
    steps[2] = {"name": "an observation wakes the goal, which drives the mission",
                "events": [ref(intake), ref(pulls[0]), ref(seen[0]), ref(withdrawn[0]), ref(unblocked[0])],
                "records": {"egregore.gravity_turn (woken)": {"seq": turns[0]["seq"]}},
                "intake": "live: dropped with `greg intake` while the body ran; read on its next tick, no restart",
                "controls": ["request on file for ~4 body-minutes: no observation, no compile",
                             "SIGKILL and restart alone: no observation, no compile, no re-ask"]}

    # 3-7. Mind, catalog search, typed deficit, Genesis, founder-only attach
    comps = T.compilations(home, PROBLEM_ID)
    first_receipt, answer = comps[0]["receipt"], next(c for c in reversed(comps) if c["receipt"]["state"] == "ANSWERED")
    deficits = ev(home, "deficit.opened", mission_id=MID)
    verified = [v for v in ev(home, "genesis.verified") if v["passed"]]
    states = ev(home, "capability.state", state="ATTACHED")
    attach_asks = [a for a in asks(home) if a["kind"] == "CAPABILITY_ATTACH"]
    assert first_receipt["state"] == "CAPABILITY_DEFICIT" and first_receipt["authority_created"] is False
    assert first_receipt["methods_considered"], first_receipt
    assert [d["function"] for d in deficits] == ["assignment.staffing", "graph.max_flow"]
    assert {v["capability_id"] for v in verified} == set(attached) and len(verified) == 2
    assert [s["by"] for s in states] == ["founder command"] * 2 and {s["capability_id"] for s in states} == set(attached)
    assert len(attach_asks) == 2 and all(seq(a) < seq(s) for a, s in zip(attach_asks, states))
    assert answer["receipt"]["method_or_composition_selected"].startswith("composed.assignment.staffing.")
    assert answer["receipt"]["result"]["staffed"] == 8 and answer["receipt"]["authority_created"] is False
    steps[3] = {"name": "the Mind compiles with provenance", "events": [ref(first_compile)], "compile_receipts": [
        {"ledger_seq": c["seq"], "state": c["receipt"]["state"], "receipt_id": c["receipt"]["receipt_id"]} for c in comps],
        "methods_considered": first_receipt["methods_considered"], "authority_created": False,
        "bottleneck": check_bottleneck(answer["receipt"]["result"], STAFFING),
        "strategy": check_strategy_choice(home, MID, spec, "compile")}
    steps[4] = {"name": "existing capabilities searched first", "events": [ref(r) for r in ev(home, "genesis.route")
                                                                           if r.get("mission_id", MID) == MID][:8],
                "first_compile_state": first_receipt["state"]}
    steps[5] = {"name": "a typed deficit", "events": [ref(d) for d in deficits],
                "functions": [d["function"] for d in deficits]}
    steps[6] = {"name": "Genesis forms the capability", "events": [ref(v) for v in verified],
                "capabilities": [v["capability_id"] for v in verified], "qualified": check_qualifications(home, MID)}
    steps[7] = {"name": "attach only on the founder's signed command",
                "events": [ref(a) for a in attach_asks] + [ref(r) for r in rejected] + [ref(s) for s in states],
                "forged_attach_refused": rejected[0]["reason"][:160]}

    # 8. the confined worker uses the Mind's answer; GREG re-checks it
    commission = ev(home, "mission.action", mission_id=MID, action_id="commission")
    done = [c for c in commission if c["status"] == "DONE"]
    [binding] = done[0]["bindings"]
    answered_receipts = {o["receipt"] for o in passing(home, "answered")}
    assert binding["from_check"] == "answered" and binding["from_receipt"] in answered_receipts
    edge = strategy(spec, "commission")["bind"][0]
    assert binding["value_sha256"] == sha256_json({"v": bound_value(edge, receipt_output(home, binding["from_receipt"]))})
    summary = json.loads((order_root / "evidence.json").read_text())["summary"]
    report = json.loads((order_root / "worker-report.json").read_text())
    plan = json.loads((order_root / "repo" / "plan" / "plan.json").read_text())
    accepted_work = passing(home, "work_accepted")
    assert summary["status"] == "COMPLETED" and summary["greg_tests_passed"] and summary["commit"]
    assert report["provider"] == "script" and report["isolation"]["mechanism"] == "bubblewrap"
    assert report["isolation"]["network_isolated"] is True
    assert plan["staffed"] == answer["receipt"]["result"]["staffed"]
    assert plan["assignment"] == answer["receipt"]["result"]["assignment"]
    assert accepted_work and not (repo / "plan").exists(), "the source checkout is never touched"
    steps[8] = {"name": "a confined worker uses the Mind's answer, re-checked by GREG",
                "events": [ref(done[0]), ref(accepted_work[0])], "binding": binding,
                "isolation": report["isolation"]["mechanism"], "network": report["isolation"]["network"],
                "greg_tests_passed": summary["greg_tests_passed"], "commit": summary["commit"]}

    # 9. the organs consume the Mind's answer
    organs_done = [a for a in ev(home, "mission.action", mission_id=MID, action_id="organs") if a["status"] == "DONE"]
    [obind] = organs_done[0]["bindings"]
    observed = ev(home, "organ.observed", mission_id=MID)
    appraised_organs = ev(home, "organ.appraised", mission_id=MID)
    exchange = receipt_output(home, organs_done[0]["receipt"])
    oedge = strategy(spec, "organs")["bind"][0]
    assert len(organs_done) == 1 and obind["from_check"] == "answered" and obind["from_receipt"] in answered_receipts
    seed = bound_value(oedge, receipt_output(home, obind["from_receipt"]))
    prefix = SEED_TEMPLATE.split("{value}")[0]
    assert obind["value_sha256"] == sha256_json({"v": seed}) and seed.startswith(prefix)
    assert json.loads(seed[len(prefix):]) == answer["receipt"]["result"], "the organs were not handed the Mind's answer"
    assert {o["organ"] for o in observed} == {"daleobanks", "wealthmachine"}
    assert all(o["transport_verified"] for o in observed)
    assert appraised_organs[-1]["verdict"] == "REPRODUCED" and exchange["appraisal_verdict"] == "REPRODUCED"
    assert exchange["organ_heads"] and exchange["authority_created"] is False
    # DALEOBANKS's own hash-chained ledger: it took in exactly the bound seed and refined it into the packet the
    # kernel verified and WealthMachine assessed
    dale = [json.loads(line) for line in (Layout(home).workspace / MID.replace(":", "_") / "organs" /
                                          "daleobanks-wealthmachine" / "daleobanks-decision-ledger.jsonl").read_text()
            .splitlines()]
    [refined] = [r for r in dale if r["event"] == "idea_refined" and r["payload"].get("opportunity") == exchange["packet_id"]]
    [intake_row] = [r for r in dale if r["event"] == "idea_intake" and r["payload"]["id"] == refined["payload"]["id"]]
    assert intake_row["payload"]["chars"] == len(seed) and refined["payload"]["id"] == intake_row["payload"]["id"]
    assert refined["payload"]["opportunity"] == exchange["packet_id"]
    # The Mind's figures reach WealthMachine: the verified packet's evidence carries the bound answer (DALEOBANKS
    # 664ac98c keeps stated evidence, not only the thesis). The packet is the content the Kernel verified.
    dale_sha = next(o["content_sha256"] for o in observed if o["organ"] == "daleobanks")
    [packet_row] = [i for i in ev(home, "external.ingested", source="organ:daleobanks")
                    if i["content_sha256"] == dale_sha]
    packet = json.loads(packet_row["content"])
    carried = [e for e in packet["evidence"] if e.startswith("Evidence from GREG's certified staffing plan")]
    assert carried == [seed[seed.index("Evidence from GREG's certified staffing plan"):]], packet["evidence"]
    assert json.loads(carried[0].split(": ", 1)[1]) == answer["receipt"]["result"]       # the whole certified answer
    # WealthMachine reads the figures (WMI #45), not only counts the evidence item. Its assessment, as the Kernel
    # verified and retained it, states the reported staffed, demand and shortage as an unverified report, makes
    # validating the shortage its first step, and keeps the verdict below go; the second WealthMachine process
    # reproduced those reasons and steps (organs.REPRODUCIBLE). The answer is 8 of 9: the docks need 7 forklift
    # units and Ana and Ben hold 6.
    result = answer["receipt"]["result"]
    assert (result["staffed"], result["total_demand"], result["shortage"]) == (8, 9, 1)
    wmi_sha = next(o["content_sha256"] for o in observed if o["organ"] == "wealthmachine")
    [assessment_row] = [i for i in ev(home, "external.ingested", source="organ:wealthmachine")
                        if i["content_sha256"] == wmi_sha]
    assert not assessment_row["truncated"] and assessment_row["trust"] == "untrusted"
    assessment = json.loads(assessment_row["content"])
    [reading] = [r for r in assessment["reasons"] if r.startswith("staffing evidence[")]
    assert "staffed=8, total_demand=9, shortage=1" in reading, assessment["reasons"]
    assert "unverified report" in reading and "not verified" in reading
    first_step = assessment["validation_plan"][0]
    assert assessment["recommended_next_action"] == first_step
    # The organ's prose is read where the data plane scanned it, never from the exchange receipt (review of #212).
    from greg.organs import SUMMARY
    assert set(exchange["assessment"]) == set(SUMMARY), exchange["assessment"]
    assert "shortage of 1 units" in first_step, assessment["validation_plan"]
    assert assessment["go_no_go"] != "go" and assessment["requires_human_approval"] is True
    steps[9] = {"name": "a real organ process consumes the answer",
                "events": [ref(organs_done[0])] + [ref(o) for o in observed] + [ref(appraised_organs[-1])],
                "binding": obind, "organ_heads": exchange["organ_heads"], "packet_id": exchange["packet_id"],
                "daleobanks_ledger": {"idea_intake_chars": intake_row["payload"]["chars"], "bound_seed_chars": len(seed),
                                      "idea_refined_opportunity": refined["payload"]["opportunity"]},
                "packet_evidence": packet["evidence"], "sender_identity_isolated": exchange["sender_identity_isolated"],
                "assessment": exchange["assessment"], "wealthmachine_reading": reading,
                "wealthmachine_first_validation_step": first_step}

    # 10-11. SIGKILL in flight; recovery keeps authority, budget and the unresolved effect
    assert [c["status"] for c in commission] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED", "DONE"], commission
    settled_by = commission[1]
    assert settled_by["route"] == "standing_reconciliation" and settled_by["proof"]["holds"], settled_by
    assert not [a for a in asks(home) if a["kind"] == "RECONCILIATION"
                or (a["kind"] == "APPROVAL" and a.get("action_id") not in OUT_OF_GRANT)], "the founder was asked"
    assert all(seq(a) < seq(commission[0]) for a in asks(home) if a["kind"] == "APPROVAL"), "asked after the kill"
    assert len(ev(home, "genesis.verified")) == at_kill["genesis.verified"], "re-qualified after restart"
    assert len(attach_asks) == at_kill["attach_asks"], "re-asked to attach after restart"
    assert [a["kind"] for a in ev(home, "command.accepted")].count("MISSION") == 2   # this one and, later, mission 2
    with observe(home) as journal:
        book = MissionBook(journal).missions[MID]
        spent, budget = book.spent_usd, book.cone.budget_usd
    assert spent <= budget, (spent, budget)
    steps[10] = {"name": "an interruption occurs", "events": [ref(commission[0])],
                 "point": "SIGKILL of the body while the bubblewrap worker was in flight (started.txt present)"}
    steps[11] = {"name": "recovery keeps authority, budget and unresolved-effect state",
                 "events": [ref(c) for c in commission] + [ref(b) for b in ev(home, "body.recovered")],
                 "proof_predicates": settled_by["proof"].get("predicates"), "spent_usd": spent, "budget_usd": budget,
                 "founder_questions_after_kill": 0, "completed_runs": [c["status"] for c in commission].count("DONE")}

    # 12. independent appraisal
    appraisals = ev(home, "mission.appraised", mission_id=MID)
    assert appraisals[-1]["verdict"] == "VERIFIED", appraisals[-1].get("findings")
    assert reappraised["verdict"] == "VERIFIED", reappraised.get("findings")
    steps[12] = {"name": "independent appraisal re-derives the closure", "events": [ref(appraisals[-1])],
                 "rerun_from_stopped_ledger": reappraised["verdict"], "checks": appraisals[-1].get("checks")}

    # 13. settlement exactly once
    achieved = ev(home, "mission.achieved", mission_id=MID)
    settled = ev(home, "cognition.settled", mission_id=MID)
    assert len(achieved) == 1 and len(appraisals) == 1
    assert len(settled) == settled_at_close == 1 and settled[0]["check_id"] == "answered"
    assert Counter(a["action_id"] for a in ev(home, "mission.action", mission_id=MID) if a["status"] == "DONE") == \
        {"compile": 1, "organs": 1, "commission": 1}
    # a cited settlement names what settled, so scripts/mind_status.py projects it as an exercised mechanism
    steps[13] = {"name": "settlement happens once", "events": [ref(achieved[0])] + [
        {**ref(s), "mission_id": MID, "check_id": s["check_id"], "method": s.get("method"),
         "method_version": s.get("method_version"), "correct": s.get("correct")} for s in settled],
                 "restarts_after_closure": 2}

    # 14-15. retained evidence changes a later decision on fresh work
    later_comps = T.compilations(home, LATER_ID)
    control_comps = T.compilations(c_home, LATER_ID)
    assert later_comps[0]["receipt"]["state"] == "ANSWERED"
    assert later_comps[0]["receipt"]["method_or_composition_selected"] in attached
    assert not ev(home, "deficit.opened", mission_id=later_id) and not asks(home, later_id)
    assert len(ev(home, "genesis.verified")) == verified_before, "the later mission re-formed a capability"
    assert ev(home, "mission.appraised", mission_id=later_id)[-1]["verdict"] == "VERIFIED"
    assert control_comps[0]["receipt"]["state"] == "CAPABILITY_DEFICIT"
    assert [d["function"] for d in ev(c_home, "deficit.opened")][:1] == ["assignment.staffing"]
    later_answer = later_comps[0]["receipt"]["result"]
    assert fresh == later["success_checks"][0]["sensor"]["params"]["compile"]["data"] != STAFFING
    assert later_answer["staffed"] == best_staffing(fresh), "the later answer is not optimal"
    steps[14] = {"name": "retained evidence changes a later decision",
                 "events": [ref(e) for e in ev(home, "mission.appraised", mission_id=later_id)],
                 "same_body_first_compile": {"state": "ANSWERED", "method":
                                             later_comps[0]["receipt"]["method_or_composition_selected"]},
                 "fresh_control_body_first_compile": {"state": control_comps[0]["receipt"]["state"]}}
    steps[15] = {"name": "the changed decision is tested on fresh work", "mission_id": later_id,
                 "events": [ref(e) for e in ev(home, "mission.registered", mission_id=later_id)
                            + ev(home, "mission.achieved", mission_id=later_id)],
                 "answer": {"staffed": later_answer["staffed"]},
                 "independent_check": "exhaustive search over every feasible assignment (no GREG code)"}

    # ================================================================ directive section 11 and XXV (W1-W8), same ledger
    s11 = {}
    # W1 (behaviour 7): the re-delivered copies changed nothing: no second registration, attach state as it was, no
    # new intent, action, Gate grant, receipt or settlement, and the goal was neither woken nor pulled again
    check_duplicates(home, w1_before, w1_after, list(duplicates.values()))
    s11["W1"] = {"behaviours": [7], "name": "duplicate signed commands change nothing",
                 "redelivered": duplicates, "filed_as": "inbox/processed (ALREADY_APPLIED)", "unchanged": w1_after}
    # W1b (behaviour 7): the duplicate observation is read and filed, and retained once (the first record, by id);
    # with it, delivery_effects above already showed no new wake, pull, action, grant, receipt or settlement
    dup_obs = check_intake_duplicate(home, intake, redropped_files)
    s11["W1b"] = {"behaviours": [7], "name": "a duplicate data-plane observation is retained once",
                  "events": [{"event_id": intake["event_id"]}], **dup_obs}
    # W1c (section XXV, behaviour 13): the stale detach was refused as expired and detached nothing
    s11["W1c"] = {"behaviours": ["XXV.13"], "name": "a signed command arriving after its life ended changes nothing",
                  **check_stale_command(home, MID, "5-stale-detach.json")}
    # W2 (behaviours 9, 8): the Gate admits nothing outside the grant: the founder refused, no grant was issued, and
    # the in-cone compile ran only after his refusal (its UNCERTAIN -> RECONCILED -> DONE path is asserted above)
    refusal = check_refusal(home, MID, OFFSITE)
    by_action = {rid: a.get("action_id") for a in asks(home, MID) for rid in [a["request_id"]] if rid in refused}
    assert set(refusal["request_ids"]) == {r for r, a in by_action.items() if a == OFFSITE}, (refusal, by_action)
    s11["W2"] = {"behaviours": [9, 8], "name": "the Consequence Gate keeps an out-of-grant move out",
                 "events": [{"event_id": e} for e in refusal["asks"] + refusal["rejects"]], **refusal}
    # W2b (behaviours 9, 8): a different class: in-cone capability, target and consequence class, over the budget
    over = check_over_budget(home, MID, PAID, spec)
    assert set(over["request_ids"]) == {r for r, a in by_action.items() if a == PAID}, (over, by_action)
    s11["W2b"] = {"behaviours": [9, 8], "name": "the Gate keeps an over-budget paid move out",
                  "events": [{"event_id": e} for e in over["asks"] + over["rejects"]], **over}
    # W2c (behaviours 9, 8): a third class: in-cone capability and target, free, above the consequence ceiling
    loud = check_above_ceiling(home, MID, LOUD, spec)
    assert set(loud["request_ids"]) == {r for r, a in by_action.items() if a == LOUD}, (loud, by_action)
    assert set(by_action) == set(refused) and set(by_action.values()) == set(OUT_OF_GRANT), by_action
    s11["W2c"] = {"behaviours": [9, 8], "name": "the Gate keeps a move above the consequence ceiling out",
                  "events": [{"event_id": e} for e in loud["asks"] + loud["rejects"]], **loud}
    # W7 (behaviour 7): an organ that hangs is an outage GREG waits out, then the same strategy finishes
    outage = check_outage(home, MID, hung)
    s11["W7"] = {"behaviours": [7], "name": "a hung organ is waited out and retried, with no founder ask", **outage}
    # W3 (behaviour 8): proposed / attempted / refused / performed / completed, per action attempt
    states = action_states(home, MID)
    s11["W3"] = {"behaviours": [8], "name": "five action states are distinguished",
                 "states": check_action_states(states, OUT_OF_GRANT, outage["attempts_down"],
                                               outage["answered_attempt"])}
    # W4 (behaviour 12): measured reuse; falsification conditions in check_reuse
    reuse = check_reuse(home, MID, later_id, attached)
    s11["W4"] = {"behaviours": [12], "name": "retained capability makes the later mission measurably cheaper", **reuse}
    # W8 (section XXV, behaviour 18): against a body that never formed it, and against a founder who pre-signs
    optimum, kept = best_staffing(fresh), arm_facts(home, later_id)
    s11["W8"] = {"behaviours": ["XXV.18"], "name": "the later mission costs less than on a body that never formed it",
                 "costs": check_against_control(kept, fresh_body, optimum), "independent_optimum": optimum,
                 "saved_against_presigned_auto_attach": check_against_presigned(kept, presigned, optimum),
                 "arms": {"retained": kept, "fresh_body": fresh_body, "presigned": presigned},
                 **hostile_controls(kept, fresh_body, optimum)}
    # W5 (behaviour 10): the first answer is the independent optimum, and the founder's CLI trace shows the closure
    first_answered = next(c for c in comps if c["receipt"]["state"] == "ANSWERED")
    first_staffed = first_answered["receipt"]["result"]["staffed"]
    assert first_staffed == best_staffing(STAFFING) == answer["receipt"]["result"]["staffed"], first_staffed
    s11["W5"] = {"behaviours": [10], "name": "an inspectable, independently optimal outcome",
                 "first_answer": {"ledger_seq": first_answered["seq"], "staffed": first_staffed,
                                  "independent_optimum": best_staffing(STAFFING)},
                 "cli": "greg foundry trace --mission " + MID,
                 **check_trace(json.loads(traced.stdout), MID, refusal["request_ids"] + over["request_ids"])}
    # W6 (behaviour 5): what Genesis formed resumes the original mission before its first answered compile
    resume = check_resume(home, MID, attached, first_answered["seq"])
    s11["W6"] = {"behaviours": [5], "name": "the deficit's resolution resumes the original mission",
                 "events": [{"event_id": r["event_id"]} for r in resume["resolved"]], **resume}
    for w, item in s11.items():
        item["status"] = "SHOWN"
        item["gap"] = S11_GAPS[w]

    # ---------------------------------------------------------------- the step -> event map
    for n, step in steps.items():
        step["status"] = "SHOWN"
        if n in GAPS:
            step["gap"] = GAPS[n]
    assert sorted(steps) == list(range(1, 16))
    step_map = {"schema": "greg-loop15-step-map/1", "mission_id": MID, "goal_id": goal_id, "ledger_head": index["head"],
                "ledger_records": index["records"], "chain_verified": index["chain_verified"],
                "founder_key": "per-test Ed25519 key; NOT Alfonso", "counts_toward_vepmc": False, "steps": steps,
                "section11": s11}
    with capsys.disabled():
        print("\nLOOP-15 step -> ledger events (mission %s):" % MID)
        for n, step in steps.items():
            ids = [e["event_id"] for e in step.get("events", [])]
            print(f"  {n:>2} {step['name']}: {step['status']}; events {ids[:4]}{' ...' if len(ids) > 4 else ''}"
                  + (f"; GAP: {step['gap'][:90]}..." if "gap" in step else ""))
        print("SECTION 11 (and XXV) behaviours on the same ledger:")
        for w, item in s11.items():
            ids = [e["event_id"] for e in item.get("events", [])]
            print(f"  {w} (behaviour {', '.join(map(str, item['behaviours']))}) {item['name']}: {item['status']}"
                  + (f"; events {ids[:4]}" if ids else "") + f"; GAP: {item['gap'][:90]}...")
        print(f"  W3 states: {s11['W3']['states']}")
        print(f"  W4 first mission {reuse['first_mission']} vs later mission {reuse['later_mission']}")
        print(f"  W8 retained vs fresh body: {s11['W8']['costs']}")
    evidence = os.environ.get("GREG_LOOP15_EVIDENCE")
    if evidence:
        out = Path(evidence)
        out.mkdir(parents=True, exist_ok=True)
        shutil.copy(Layout(home).ledger, out / "ledger.jsonl")
        (out / "step-map.json").write_text(json.dumps(step_map, indent=1, default=str) + "\n")
        (out / "mission.json").write_text(json.dumps(spec, indent=1) + "\n")


def test_nothing_the_comparison_reads_is_set_by_this_tests_own_clock(tmp_path):
    """W8 compares what a body recorded. The fresh arms run on a clock this file moves by hand, so a figure that
    followed its step would be this file's choice and no cost: only the body's own name may differ between the two."""
    from greg import templates
    from greg.founder import generate_founder_key, load_founder_key
    from tests.integration.test_greg_mind_constructs_capability import STAFFING
    fresh = {**STAFFING, "orders": STAFFING["orders"][:2]}
    later = templates.compiled_question(problem_id=LATER_ID, data=fresh)
    generate_founder_key(tmp_path / "founder.pem", None)
    key = load_founder_key(tmp_path / "founder.pem", None)
    slow, fast = (run_control(tmp_path / f"step-{n}", key, later, [tmp_path], step=n) for n in (31, 1))
    answered_right("31 s", slow, best_staffing(fresh))
    assert {**slow, "body_id": None} == {**fast, "body_id": None}
