"""J.G8: the learned cognitive-routing gain, measured on a Body from GREG's own settled missions.

Training is only founder-signed missions on one Body:

* ``shadow`` ``cognition.solve`` missions on a 7-hole pigeonhole question: the fixed policy leads with
  Z3, which returns TIMEOUT within the signed budget, so each mission settles one observed_failure for Z3;
* missions that pin ``cognition.cortex.optimization.cpsat`` on the same family (the lawful exploration
  route, ``learned_routing`` docstring): CP-SAT decides, the separate-process appraisal is VERIFIED, and
  each settles one verified_success for CP-SAT.

A later related mission (another constraint order and problem id, the same budget) then runs three ways:
``learned`` on the trained Body, ``static`` on the trained Body, and ``learned`` on a fresh Body with no
settled claims. The comparison reads only what the Body recorded: the lead engine of each Gate receipt's
formal plan and that engine's own verdict (OK with feasible False, or TIMEOUT), the mission state and the
appraisal. No assertion reads a latency.

Wall clock. Engine verdicts under a latency budget are time-based (board packets WC1/WC2/WC4). The budget
sits between the two engines: unloaded, CP-SAT decides this family in about 0.1-0.4 s of solving and Z3
needs about 2 s. Load only slows Z3 further, so the static and fresh arms cannot pass by accident; a
learned attempt that loses its CP-SAT decision to a load spike is retried by the Body on its next tick
(the latest observation of a claim wins), so the learned arm gets ``TICKS`` attempts.

Real Z3 and CP-SAT in the bounded worker; the founder key is a per-test key, not Alfonso's.
"""
import itertools
import random

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from cortex.routing import CPSAT, FORMAL  # noqa: E402
from greg.body import Body  # noqa: E402
from greg.cognition import learned_routing  # noqa: E402
from tests.greg_fixtures import drop, make_body, mission, signed  # noqa: E402

DECL = {"consequence_class": "read_only", "reversibility": "reversible"}
HOLES = 7
BUDGET_S = 1.5
TRAIN = 5                       # 5 x weight 0.6 = 3.0 weighted outcomes, conditional_competence.MIN_EVIDENCE
TICKS = 6
PINNED = "cognition.cortex.optimization.cpsat"


def pigeonhole(seed: int, routing: str | None = None) -> dict:
    """HOLES+1 crews into HOLES bays, pairwise distinct (infeasible); the seed fixes the constraint order."""
    pairs = list(itertools.combinations(range(HOLES + 1), 2))
    random.Random(seed).shuffle(pairs)
    params = {"problem_id": f"bays-{HOLES}-{seed}", "problem": {"question": "Distinct bays?", "payload": {
        "formal_model": {
            "requirement": f"{HOLES + 1} crews, {HOLES} bays, one crew per bay",
            "variables": [{"name": f"p{k}", "sort": "int", "lo": 1, "hi": HOLES} for k in range(HOLES + 1)],
            "obligations": [{"id": "R", "text": "distinct bays"}],
            "constraints": [{"id": f"C{a}_{b}", "covers": ["R"], "expr": ["!=", f"p{a}", f"p{b}"]}
                            for a, b in pairs]},
        "resources": {"max_latency_s": BUDGET_S}, "declared": DECL}}}
    if routing is not None:
        params["routing"] = routing
    return params


def decided(mid: str, params: dict, capability: str = "cognition.solve") -> dict:
    step = {"capability": capability, "target": "cognition:bays", "params": params}
    return mission(mid, checks=[{"check_id": "decided", "description": "the infeasibility is decided",
                                 "sensor": step, "predicate": {"op": "equals", "field": "output.answer.feasible",
                                                               "value": False}}],
                   strategies=[{"action_id": "solve", **step, "advances": ["decided"], "rationale": "decide"}],
                   capabilities=[capability], targets=("cognition:*",), ceiling="read_only")


def run(body, mids, ticks) -> dict:
    """Tick until every mission in ``mids`` is ACHIEVED or ``ticks`` run out; the last state of each."""
    last = {}
    for _ in range(ticks):
        for row in body.tick().get("missions", []):
            last[row["mission_id"]] = row["state"]
        if all(last.get(m) == "ACHIEVED" for m in mids):
            break
    return last


def attempts(body, mid) -> list[dict]:
    """Every cortex receipt the Gate retained for ``mid``: lead engine, its own verdict, routing summary."""
    observed = {e.payload.get("receipt") for e in body.journal.replay("mission.observed")
                if e.payload.get("mission_id") == mid}
    out = []
    for r in body.ledger.by_type("receipt"):
        if r.hash not in observed:
            continue
        value = r.payload["result"].get("output") or {}
        if value.get("proof_type") != "cortex_receipt":
            continue
        artifact = value["proof_artifact"]
        lead = artifact["route"]["formal_plan"]["order"][0]
        rows = list(artifact["output"].get("per_route") or []) + list(artifact["route"].get("attempts") or [])
        verdicts = [row["state"] for row in rows if row.get("organ_id") == lead]
        out.append({"lead": lead, "lead_states": verdicts, "answer": artifact["output"].get("answer"),
                    "routing": value["routing"]})
    return out


def appraisal(body, mid):
    rows = [e.payload for e in body.journal.replay("mission.appraised") if e.payload.get("mission_id") == mid]
    return rows[-1]["verdict"] if rows else None


def trained_body(tmp_path):
    tmp_path.mkdir()
    home, key, body_id, _ = make_body(tmp_path)
    shadow = [f"m:shadow-{s}" for s in range(TRAIN)]
    pinned = [f"m:pinned-{s}" for s in range(TRAIN)]
    for s, mid in enumerate(shadow):
        drop(home, signed(key, body_id, "MISSION", decided(mid, pigeonhole(100 + s, "shadow"))))
    for s, mid in enumerate(pinned):
        drop(home, signed(key, body_id, "MISSION", decided(mid, pigeonhole(200 + s), PINNED)))
    with Body(home) as body:
        body.boot()
        body.tick()                         # every training mission observes once
        for mid in shadow:                  # their claims are settled; stop the retries
            body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": mid, "state": "ABANDONED",
                                                          "reason": "training claim settled"}))
        run(body, pinned, TICKS)
        claims = learned_routing.settled_claims(body.journal)
    return home, key, body_id, claims


def test_learned_routing_decides_what_the_fixed_policy_times_out_on_and_the_gain_needs_the_memory(tmp_path):
    home, key, body_id, claims = trained_body(tmp_path / "trained")
    by_lead = {}
    for c in claims:
        by_lead.setdefault(c["lead"], []).append(c["status"])
    # The memory is GREG's own: one settled claim per training mission, nothing hand-trained.
    assert by_lead[FORMAL] == ["observed_failure"] * TRAIN, by_lead
    assert by_lead[CPSAT] == ["verified_success"] * TRAIN, by_lead

    later = 300                             # a related problem no training mission asked
    drop(home, signed(key, body_id, "MISSION", decided("m:learned", pigeonhole(later, "learned"))))
    drop(home, signed(key, body_id, "MISSION", decided("m:static", pigeonhole(later, "static"))))
    with Body(home) as body:
        body.boot()
        final = run(body, ["m:learned"], TICKS)
        learned, static = attempts(body, "m:learned"), attempts(body, "m:static")
        learned_verdict, static_verdict = appraisal(body, "m:learned"), appraisal(body, "m:static")

    # Learned arm: memory put CP-SAT first, CP-SAT decided within the signed budget, the appraisal agrees.
    assert final["m:learned"] == "ACHIEVED", (final, learned)
    assert learned_verdict == "VERIFIED"
    assert all(a["lead"] == CPSAT and a["routing"]["changed_execution"] for a in learned), learned
    assert learned[-1]["lead_states"][0] == "OK" and learned[-1]["answer"]["feasible"] is False
    routing = learned[-1]["routing"]
    assert routing["mode"] == "learned" and routing["static_order"] == [FORMAL, CPSAT]
    assert routing["executed_order"] == [CPSAT, FORMAL] and routing["authority_created"] is False
    estimates = routing["competence"]["estimates"]
    assert estimates[CPSAT] > estimates[FORMAL]

    # Static control, same Body, same budget, same question: the fixed lead returns no decision.
    assert final["m:static"] != "ACHIEVED" and static_verdict != "VERIFIED"
    assert static and all(a["lead"] == FORMAL for a in static)
    assert all(set(a["lead_states"]) & set(learned_routing.FAILING_STATES) for a in static), static
    assert all(a["answer"] is None for a in static)

    # Ablation: the same learned mission on a Body with no settled claims keeps the fixed policy and loses the gain.
    (tmp_path / "fresh").mkdir()
    fresh, fkey, fbody, _ = make_body(tmp_path / "fresh")
    drop(fresh, signed(fkey, fbody, "MISSION", decided("m:learned", pigeonhole(later, "learned"))))
    with Body(fresh) as body:
        body.boot()
        assert learned_routing.settled_claims(body.journal) == []
        withheld = run(body, ["m:learned"], TICKS)
        bare = attempts(body, "m:learned")
        assert withheld["m:learned"] != "ACHIEVED" and appraisal(body, "m:learned") != "VERIFIED"
    assert bare and all(a["lead"] == FORMAL and not a["routing"]["changed_execution"] for a in bare)
    # Its first attempt had no memory at all; later retries see only its own Z3 failure, never CP-SAT evidence.
    assert bare[0]["routing"]["settled_records"] == 0
    assert all(a["routing"]["settled_records"] <= 1 for a in bare)
    assert all(set(a["lead_states"]) & set(learned_routing.FAILING_STATES) for a in bare), bare
