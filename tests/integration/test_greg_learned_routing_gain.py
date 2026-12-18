"""J.G8: the learned cognitive-routing gain, measured on a Body from GREG's own settled missions.

Training is only founder-signed missions on one Body:

* ``shadow`` ``cognition.solve`` missions on a crews-into-7-bays pigeonhole question: the fixed policy leads with
  Z3, which returns TIMEOUT within the signed budget, so each mission settles one observed_failure for Z3;
* missions that pin ``cognition.cortex.optimization.cpsat`` on the same family (the lawful exploration
  route, ``learned_routing`` docstring): CP-SAT decides, the separate-process appraisal is VERIFIED, and
  each settles one verified_success for CP-SAT.

A later related mission (another constraint order and problem id, the same budget) then runs three ways:
``learned`` on the trained Body, ``static`` on the trained Body, and ``learned`` on a fresh Body with no
settled claims. The comparison reads only what the Body recorded: the lead engine of each Gate receipt's
formal plan and that engine's own verdict (OK with feasible False, or TIMEOUT), the mission state and the
appraisal. No assertion reads a latency.

Host speed. Engine verdicts under a latency budget are time-based (board packets WC1/WC2/WC4), so nothing
about this host is assumed: before any mission, ``calibrate`` picks the instance and the signed budget from
the engines' own verdicts, each engine pinned in GREG's bounded worker (the path a pinned signed mission
takes). Starting at 8 crews in 7 bays (cap: 10 crews) and, for each size, from the largest budget in
``BUDGETS`` down, it takes the first point where Z3 returns no decision on the later question and on every
shadow training question with ``Z3_MARGIN`` times the budget, and CP-SAT decides the later question on every
probe with the budget divided by ``CPSAT_MARGIN``. A faster host lands on a smaller budget, a slower one on a
larger budget or instance. The separation in this family is only about 2x (measured: Z3 needs about 2 s on
8 crews where CP-SAT needs under 1 s), so the margins are modest; a host where no point separates the
engines fails the test with every verdict tried, never a skip or a silent pass. Load only slows Z3, so the
static and fresh arms cannot pass by accident.

Real Z3 and CP-SAT in the bounded worker; the founder key is a per-test key, not Alfonso's.
"""
import itertools
import random

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from cortex.routing import CPSAT, FORMAL  # noqa: E402
from greg.body import Body  # noqa: E402
from greg.cognition import bridge, learned_routing  # noqa: E402
from greg.cognition.cortex import registry_view  # noqa: E402
from tests.greg_fixtures import drop, make_body, mission, signed  # noqa: E402

DECL = {"consequence_class": "read_only", "reversibility": "reversible"}
HOLES = 7
BUDGETS = tuple(round(6.0 * 0.87 ** k, 2) for k in range(20))   # signed latency budgets tried: 6.0 s down to 0.43 s
MIN_CREWS, MAX_CREWS = HOLES + 1, HOLES + 3   # calibration cap: 8 to 10 crews
Z3_MARGIN = 1.15                # Z3 must fail even with 15% more time than the missions get
CPSAT_MARGIN = 1.25             # and CP-SAT must decide with four fifths of it, on every probe
CPSAT_PROBES = 2
TRAIN = 5                       # 5 x weight 0.6 = 3.0 weighted outcomes, conditional_competence.MIN_EVIDENCE
SHADOW_SEEDS = tuple(100 + s for s in range(TRAIN))
PINNED_SEEDS = tuple(200 + s for s in range(TRAIN))
LATER_SEED = 300                # a related problem no training mission asked
TICKS = 6
PINNED = "cognition.cortex.optimization.cpsat"


def pigeonhole(seed: int, routing: str | None = None, *, crews: int = MIN_CREWS,
               budget: float) -> dict:
    """``crews`` crews into HOLES bays, pairwise distinct (infeasible); the seed fixes the constraint order."""
    pairs = list(itertools.combinations(range(crews), 2))
    random.Random(seed).shuffle(pairs)
    params = {"problem_id": f"bays-{crews}x{HOLES}-{seed}", "problem": {"question": "Distinct bays?", "payload": {
        "formal_model": {
            "requirement": f"{crews} crews, {HOLES} bays, one crew per bay",
            "variables": [{"name": f"p{k}", "sort": "int", "lo": 1, "hi": HOLES} for k in range(crews)],
            "obligations": [{"id": "R", "text": "distinct bays"}],
            "constraints": [{"id": f"C{a}_{b}", "covers": ["R"], "expr": ["!=", f"p{a}", f"p{b}"]}
                            for a, b in pairs]},
        "resources": {"max_latency_s": budget}, "declared": DECL}}}
    if routing is not None:
        params["routing"] = routing
    return params


def pinned_verdict(params: dict, capability: str) -> tuple[str, object]:
    """The pinned engine's own verdict in GREG's bounded worker (the path a pinned signed mission takes)."""
    _, problem, records = bridge._validate(params)
    budget = problem["payload"]["resources"]["max_latency_s"]
    receipt = bridge.run_worker(problem, records, withheld_organs=bridge.withheld(registry_view(), forced=capability),
                                semantic_model=None, cpu_seconds=budget + 5, created_at="2026-10-07T00:00:00Z")
    row = receipt["output"]["per_route"][0] if receipt["output"].get("per_route") else {}
    return row.get("state", receipt["output"]["state"]), (row.get("answer") or {}).get("feasible")


def calibrate(budgets=BUDGETS) -> tuple[tuple[int, float] | None, list]:
    """(crews, budget) on this host at which the Z3 lead fails with ``Z3_MARGIN`` times the budget, on the later
    question and every shadow question, and CP-SAT decides the later question with the budget over
    ``CPSAT_MARGIN``. Crews grow from 8; for each size the budget shrinks from the largest, so CP-SAT keeps
    the most room."""
    log = []
    for crews in range(MIN_CREWS, MAX_CREWS + 1):
        for budget in budgets:
            z3 = []
            for seed in (LATER_SEED, *SHADOW_SEEDS):
                z3.append(pinned_verdict(pigeonhole(seed, crews=crews, budget=budget * Z3_MARGIN),
                                         "cognition.cortex.formal.z3"))
                if z3[-1][1] is not None:
                    break                               # Z3 decides with this much time: try less
            row = {"crews": crews, "budget": budget, "z3_at_margin": z3, "cpsat": []}
            log.append(row)
            if any(v is not None for _, v in z3):
                continue
            for _ in range(CPSAT_PROBES):
                row["cpsat"].append(pinned_verdict(pigeonhole(LATER_SEED, crews=crews, budget=budget / CPSAT_MARGIN),
                                                   PINNED))
                if row["cpsat"][-1] != ("OK", False):
                    break
            if all(v == ("OK", False) for v in row["cpsat"]):
                return (crews, budget), log
            break                                       # CP-SAT fails here; less time only costs it more
    return None, log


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


def trained_body(tmp_path, crews, budget):
    tmp_path.mkdir()
    home, key, body_id, _ = make_body(tmp_path)
    shadow = [f"m:shadow-{s}" for s in SHADOW_SEEDS]
    pinned = [f"m:pinned-{s}" for s in PINNED_SEEDS]
    for seed, mid in zip(SHADOW_SEEDS, shadow):
        drop(home, signed(key, body_id, "MISSION", decided(mid, pigeonhole(seed, "shadow", crews=crews, budget=budget))))
    for seed, mid in zip(PINNED_SEEDS, pinned):
        drop(home, signed(key, body_id, "MISSION", decided(mid, pigeonhole(seed, crews=crews, budget=budget), PINNED)))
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
    chosen, log = calibrate()
    if chosen is None:
        pytest.fail(f"host condition: no instance from {MIN_CREWS} to {MAX_CREWS} crews in {HOLES} bays under any "
                    f"budget in {BUDGETS} s separates the engines on this host (Z3 must return no decision at "
                    f"{Z3_MARGIN}x the budget and CP-SAT must decide at 1/{CPSAT_MARGIN} of it); verdicts: {log}")
    crews, budget = chosen
    home, key, body_id, claims = trained_body(tmp_path / "trained", crews, budget)
    by_lead = {}
    for c in claims:
        by_lead.setdefault(c["lead"], []).append(c["status"])
    # The memory is GREG's own: one settled claim per training mission, nothing hand-trained.
    assert by_lead[FORMAL] == ["observed_failure"] * TRAIN, (by_lead, log)
    assert by_lead[CPSAT] == ["verified_success"] * TRAIN, by_lead

    later = LATER_SEED
    drop(home, signed(key, body_id, "MISSION", decided("m:learned", pigeonhole(later, "learned", crews=crews, budget=budget))))
    drop(home, signed(key, body_id, "MISSION", decided("m:static", pigeonhole(later, "static", crews=crews, budget=budget))))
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
    drop(fresh, signed(fkey, fbody, "MISSION", decided("m:learned", pigeonhole(later, "learned", crews=crews, budget=budget))))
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


def test_calibration_reports_no_point_when_no_budget_separates_the_engines():
    """With budgets too small for CP-SAT the calibration finds nothing and keeps every verdict it tried, which
    the gain test turns into a failure naming the host condition (never a skip or a silent pass)."""
    chosen, log = calibrate(budgets=(0.05,))
    assert chosen is None
    assert [row["crews"] for row in log] == list(range(MIN_CREWS, MAX_CREWS + 1))
    assert all(row["cpsat"] and row["cpsat"][-1][1] is None for row in log), log
