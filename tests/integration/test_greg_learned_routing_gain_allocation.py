"""Mission J, gap G8, second family: the learned cognitive-routing gain transfers to a different problem class.

``test_greg_learned_routing_gain.py`` measures the gain on a three-way partition family. This file repeats the measurement,
with the same three arms, on a materially different family (exact allocation, an optimization question with large
integer weights), trained and tested on its own settled history. Passing both is evidence that the mechanism, not
one tuned instance, produces the gain; each file still fails alone if its family stops diverging.

The family is exact allocation (feasible subset-sum: which lots fill an order exactly, with even weights from
100,000 to 2,000,000). Measured
2026-12-23, whole worker run: CP-SAT answers in under 1 s and Z3 in no budget tried (up to 20 s), so CP-SAT has about
five times the time it needs and a busy host does not change which engine answers (review of #449: 2 s was too tight).
The gap's suggested family, pigeonhole(10, 1.0), turned out unusable as an ablation here: neither engine decides
it beyond 7 holes, because the CP-SAT organ expands ``distinct`` into pairwise ``!=``.

1. History, all founder-signed:
   - five default (shadow) missions, where the fixed policy leads with Z3, which times out and settles as a failure;
   - five exploration missions pinned to ``cognition.cortex.optimization.cpsat``, the lawful way for an engine that
     never leads to earn evidence; CP-SAT answers and the separate-process appraisal makes it a verified success.
2. A later, unseen, larger instance, run twice under the same budget, with ``routing`` a field of the signed
   request: ``learned`` leads with CP-SAT and is achieved; the ``static`` control leads with Z3 and is not.
3. Memory withheld: the same ``learned`` mission on a fresh Body keeps the fixed order and is not achieved.

Real Z3/CP-SAT in the bounded worker; the founder key is a per-test key, not Alfonso's.
"""
import random
from collections import Counter

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from cortex.routing import CPSAT, FORMAL  # noqa: E402
from greg.body import Body  # noqa: E402
from greg.cognition import learned_routing  # noqa: E402
from tests.greg_fixtures import drop, make_body, mission, signed  # noqa: E402

DECL = {"consequence_class": "read_only", "reversibility": "reversible"}
BUDGET_S = 5.0                   # all of it goes to Z3 when Z3 leads: its own per-solve limit is 5 s too
PINNED_BUDGET_S = 10.0           # CP-SAT's training missions: a claim settles on its first attempt, so a slow start on a
#                                  busy host must not decide it; the memory puts both budgets in one class
PINNED_CPSAT = "cognition.cortex.optimization.cpsat"


def allocation(lots: int, seed: int, routing: str | None = None, budget: float = BUDGET_S) -> dict:
    """Which of ``lots`` lots fill the order exactly? Feasible by construction (the first half fills it)."""
    rng = random.Random(seed)
    weights = [rng.randrange(10**5, 10**6) * 2 for _ in range(lots)]
    params = {"problem_id": f"alloc-{lots}-{seed}", "problem": {
        "question": "Which lots fill the order exactly?", "payload": {"formal_model": {
            "requirement": "the chosen lots sum exactly to the order",
            "variables": [{"name": f"b{i}", "sort": "int", "lo": 0, "hi": 1} for i in range(lots)],
            "obligations": [{"id": "R", "text": "exact fill"}],
            "constraints": [{"id": "C", "covers": ["R"], "expr": [
                "=", ["+", *[["*", weights[i], f"b{i}"] for i in range(lots)]], sum(weights[: lots // 2])]}]},
            "resources": {"max_latency_s": budget}, "declared": DECL}}}
    if routing:
        params["routing"] = routing
    return params


def allocation_mission(mid: str, params: dict, capability: str = "cognition.solve") -> dict:
    step = {"capability": capability, "target": "cognition:allocation", "params": params}
    return mission(mid, checks=[{"check_id": "found", "description": "an exact allocation is found", "sensor": step,
                                 "predicate": {"op": "equals", "field": "output.answer.feasible", "value": True}}],
                   strategies=[{"action_id": "solve", **step, "advances": ["found"], "rationale": "solve"}],
                   capabilities=[capability], targets=("cognition:*",), ceiling="read_only")


def later_missions(body, home, key, body_id):
    """The same unseen instance, learned and static, under the same signed budget; returns their observations."""
    for mode in ("static", "learned"):
        drop(home, signed(key, body_id, "MISSION", allocation_mission(f"m:later-{mode}", allocation(40, 300, mode))))
    for _ in range(3):
        body.tick()
    achieved = {e.payload["mission_id"] for e in body.journal.replay("mission.achieved")}
    seen = {}
    for e in body.journal.replay("mission.observed"):
        mid = e.payload["mission_id"]
        if mid.startswith("m:later-"):
            out = body.ledger.find(e.payload["receipt"]).payload["result"]["output"]
            seen.setdefault(mid, []).append({"passed": e.payload["passed"], "routing": out["routing"],
                                             "latency": out["latency"], "proof": out["proof_artifact"]})
    return achieved, seen


def lead_state(proof: dict, lead: str) -> str | None:
    rows = list(proof["output"].get("per_route") or []) + list(proof["route"].get("attempts") or [])
    return next((r.get("state") for r in rows if r.get("organ_id") == lead), None)


def test_learned_routing_from_settled_outcomes_decides_where_the_fixed_order_times_out(tmp_path):
    (tmp_path / "history").mkdir()
    home, key, body_id, _ = make_body(tmp_path / "history")
    with Body(home) as body:
        body.boot()
        for i in range(5):
            drop(home, signed(key, body_id, "MISSION", allocation_mission(f"m:shadow-{i}", allocation(30, 100 + i))))
            drop(home, signed(key, body_id, "MISSION",
                              allocation_mission(f"m:explore-{i}", allocation(30, 200 + i, budget=PINNED_BUDGET_S), PINNED_CPSAT)))
        body.tick()
        for i in range(5):               # their claims are settled; stop the retries
            body.apply(signed(key, body_id, "LIFECYCLE", {"mission_id": f"m:shadow-{i}", "state": "ABANDONED",
                                                          "reason": "training claim settled"}))
        for _ in range(3):
            body.tick()

        # What the Body settled from its own signed claims: one record per claim, retries not multiplied.
        claims = learned_routing.settled_claims(body.journal)
        assert Counter((c["lead"], c["status"]) for c in claims) == {(FORMAL, "observed_failure"): 5,
                                                                     (CPSAT, "verified_success"): 5}
        assert all(c["provenance"]["appraisal_event"] for c in claims if c["status"] == "verified_success")

        achieved, seen = later_missions(body, home, key, body_id)

        learned = seen["m:later-learned"][-1]       # a mission retries: a slow start is not the outcome
        assert learned["passed"] and "m:later-learned" in achieved
        routing = learned["routing"]
        assert routing["mode"] == "learned" and routing["settled_records"] >= 10
        assert routing["static_order"] == [FORMAL, CPSAT] and routing["executed_order"] == [CPSAT, FORMAL]
        assert routing["changed_execution"] is True and routing["authority_created"] is False
        appraised = [e.payload for e in body.journal.replay("mission.appraised")
                     if e.payload["mission_id"] == "m:later-learned"]
        assert appraised and appraised[-1]["verdict"] == "VERIFIED"

        # The static control on the same instance and budget: Z3 leads, times out, nothing is achieved.
        assert "m:later-static" not in achieved
        for obs in seen["m:later-static"]:
            assert not obs["passed"] and obs["routing"]["executed_order"] == [FORMAL, CPSAT]
            assert obs["routing"]["mode"] == "static" and obs["routing"]["settled_records"] == 0   # memory unread
            assert lead_state(obs["proof"], FORMAL) == "TIMEOUT"


def test_the_gain_disappears_when_the_memory_is_withheld(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)     # a fresh Body: no settled claims
    with Body(home) as body:
        body.boot()
        achieved, seen = later_missions(body, home, key, body_id)
        assert "m:later-learned" not in achieved and "m:later-static" not in achieved
        first = seen["m:later-learned"][0]
        assert first["routing"]["mode"] == "learned" and first["routing"]["settled_records"] == 0
        assert first["routing"]["executed_order"] == [FORMAL, CPSAT] and not first["passed"]
        assert lead_state(first["proof"], FORMAL) == "TIMEOUT"
