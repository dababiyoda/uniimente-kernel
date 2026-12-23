"""Decision-aware cognitive expenditure on the compile path (directive section 12).

Each test reproduced a defect on the branch before the controller existed. The compile request's
``latency_budget`` was handed to every inner run whole: the answer, the premises check and up to four sensitivity
re-runs could each take all of it, so one request could spend its budget six times. Nothing weighed whether an
optional re-run fitted, no stop reason was kept, and local compute was recorded as a ceiling, not a measurement.

The budget's clock is fake, but each inner run's latency limit is a real solver deadline (the solver gets 45% of
it). Just after a container restore, a first solve outlasted the 2.25s a default 5s limit gives the solver and
correctly came back UNKNOWN (TIMEOUT). The budgets below therefore give every inner run a real limit of 20s or
more, and the fake clock alone decides what is spent (tests/evidence/seed-genome-residuals-2026-10-13/cold-start.log).
"""
from types import SimpleNamespace

import pytest

pytest.importorskip("ortools")
pytest.importorskip("z3")

from cortex.evaluation.composition_lift import run_v2 as R  # noqa: E402
from greg.cognition import compiler, cortex  # noqa: E402
from greg.cognition.budget import MIN_STEP_SECONDS, Controller  # noqa: E402
from greg.cognition.contracts import CognitionError  # noqa: E402

MODEL = {"variables": {"x": [0, 10], "y": [0, 10]},
         "constraints": [{"coefficients": {"x": 1, "y": 1}, "op": ">=", "rhs": 5}],
         "objective": {"coefficients": {"x": 1, "y": 2}, "sense": "min"}, "formalization_complete": True}
# high consequence and stochastic: the sensitivity operator applies and re-runs each of three numeric inputs
SENSITIVE = {"geometry": "optimization", "consequence_class": "financial", "deterministic_or_stochastic": "stochastic"}


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def registry():
    r = cortex.registry_view()
    for cid in R.EVAL_ATTACH:
        r.set_state(cid, "ATTACHED")
    return r


@pytest.fixture(autouse=True)
def no_index(tmp_path, monkeypatch):
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", tmp_path / "index.json")


@pytest.fixture
def timed(monkeypatch):
    """Every inner cortex run takes ``cost`` seconds on the budget's clock; real computation still runs."""
    state = SimpleNamespace(cost=16.0, clock=Clock(), limits=[])
    monkeypatch.setattr(compiler, "CLOCK", state.clock)
    original = cortex.reason

    def reason(params, **kw):
        if "compile" in params:
            return original(params, **kw)
        state.limits.append(params.get("geometry", {}).get("latency_limit"))
        out = original(params, **kw)
        state.clock.now += state.cost
        return out
    monkeypatch.setattr(cortex, "reason", reason)
    return state


def compile_(registry, geometry, data):
    return cortex.reason({"problem_id": "budget", "compile": {"geometry": geometry, "data": data}}, registry=registry)


def test_required_steps_are_never_priced_away_and_optional_ones_must_fit_their_measured_tail():
    clock = Clock()
    b = Controller(10, clock=clock)
    assert b.allot("answer", required=True) == 10
    with pytest.raises(CognitionError):
        b.allot("again", required=True)                       # one step at a time, each closed with its cost
    clock.now = 4
    b.done("answer", cpu_seconds=0.5)
    assert b.cost_range() == [4.0, 4.0] and b.allot("sensitivity:a", required=False) == 6
    clock.now = 9
    b.done("sensitivity:a")
    assert b.allot("sensitivity:b", required=False) is None    # 1s left, the slowest measured step took 5s
    assert "slowest measured step" in b.stops()[-1]["reason"]
    assert b.allot("premises", required=True) == pytest.approx(1)   # a required step still runs in what is left
    clock.now = 9.95
    b.done("premises")
    assert b.allot("more", required=True) is None and b.stops()[-1]["reason"].startswith("BUDGET_EXHAUSTED")
    s = b.summary()
    assert s["measured_step_s"] == {"count": 3, "p50": 4.0, "max": 5.0, "note": s["measured_step_s"]["note"]}
    assert s["cpu_s"] == 0.5 and [x["step"] for x in s["stopped"]] == ["sensitivity:b", "more"]
    assert Controller(5, clock=clock).allot("x", required=False) == 5   # no measurement yet: nothing to price


def test_planning_time_before_the_first_step_never_reaches_its_limit():
    """The first step's limit travels inside the inner request, hence inside the settled claim's input digest; if
    planning time reached it, one answer re-observed after a restart would settle twice
    (tests/integration/test_greg_whole_machine_trace.py)."""
    limits = []
    for planning in (0.0, 0.0137, 2.5):
        clock = Clock()
        b = Controller(20, clock=clock)
        clock.now = planning
        limits.append(b.allot("answer", required=True))
        clock.now += 3
        b.done("answer")
        assert b.remaining() == pytest.approx(17) and b.summary()["spent_s"] == pytest.approx(3)
    assert limits == [20, 20, 20]
    ticking = iter(x / 1e6 for x in range(10**6))                # a real clock moves between any two reads
    assert Controller(20, clock=lambda: next(ticking)).allot("answer", required=True) == 20
    assert Controller(20, clock=Clock()).summary()["spent_s"] == 0.0


def test_one_budget_covers_the_whole_compiled_decision(registry, timed, monkeypatch):
    r = compile_(registry, {**SENSITIVE, "latency_budget": 40}, MODEL)
    assert r["state"] == "WORLD_UNVERIFIED" and isinstance(r["result"], dict)
    sens, budget = r["sensitivity"], r["resource_use"]["budget"]
    # answer 16s (24 left), first re-run 16s (8 left), then the 16s tail no longer fits. One number is challenged
    # at a time, numbers in the answer (x = 5, y = 0) first: the rhs 5, then the two lower bounds 0
    assert list(sens["inputs"]) == ["constraints[0].rhs"]
    stopped = {k for k, why in sens["not_run"].items() if not why.startswith("beyond")}
    assert stopped == {"variables.x[0]", "variables.y[0]", "constraints[0].coefficients.x"}
    assert len(sens["not_run"]) == sens["numeric_inputs"] - 1 == 8
    assert timed.limits == [30, 24]                      # the 30s step ceiling, then only what remained
    assert len(r["intermediate_receipts"]) == 1 + len(sens["inputs"])
    assert any("not tested within the thinking budget" in d for d in r["dissent"])
    assert budget["total_source"] == "declared latency_budget" and budget["spent_s"] == 32
    assert [s["decision"] for s in budget["steps"]] == ["RUN", "RUN", "STOP", "STOP", "STOP"]
    # with room for every re-run, all of them run: the budget narrows only when it binds
    timed.clock.now, timed.limits[:] = 0.0, []
    wide = compile_(registry, {**SENSITIVE, "latency_budget": 90}, MODEL)   # 16s answer + four 16s re-runs
    assert len(wide["sensitivity"]["inputs"]) == compiler.SENSITIVITY_RUNS
    assert all(why.startswith("beyond") for why in wide["sensitivity"]["not_run"].values())


def test_a_spent_budget_narrows_the_result_instead_of_skipping_required_evidence(registry, timed):
    claim = {"variables": {"x": [0, 10], "y": [0, 10]},
             "constraints": [{"coefficients": {"x": 1, "y": 1}, "op": "<=", "rhs": 10}],
             "property": {"coefficients": {"x": 1}, "op": "<=", "rhs": 10}}
    timed.cost = 29.95
    r = compile_(registry, {"geometry": "deductive", "latency_budget": 30}, {"claim": claim})
    # the claim holds within the model, but the vacuity check had no budget: the verdict says so
    assert r["result"]["claim"] == "HOLDS_WITHIN_MODEL"
    assert r["result"]["premises"].startswith("UNDECIDED (BUDGET_EXHAUSTED")
    timed.clock.now, timed.cost = 0.0, 0.0
    empty = compile_(registry, {**SENSITIVE, "latency_budget": MIN_STEP_SECONDS / 2}, MODEL)
    assert empty["state"] == "ABSTAIN" and empty["abstentions"][-1].startswith("BUDGET_EXHAUSTED")
    assert empty["intermediate_receipts"] == []          # nothing ran: no answer without its verification


def test_local_compute_is_measured_not_assumed_free(registry, monkeypatch):
    # Both are measured. reason prices its own call on its receipt (#192), so a direct capability call is never free;
    # the compiler measures each inner run around its call to reason (Track B). On the joined tree reason's code
    # closure differs from the one Track B's recipe lifts measured (the grant window as well as this counter), so
    # those lifts re-measure on the joined code (test_greg_mind_convergence: test_recipe_lifts_bind_...).
    roomy = {"latency_limit": 30}
    r = cortex.reason({"problem_id": "cpu", "operation": "optimize", "data": dict(MODEL), "geometry": roomy},
                      registry=registry)
    assert r["output"] is not None
    cost = r["compute_cost"]
    assert cost["cpu_seconds"] > 0 and cost["peak_memory"] == "unmeasured" and cost["energy"] == "unmeasured"
    with monkeypatch.context() as m:
        m.setattr(cortex, "_cpu_seconds", lambda: None)
        direct_blind = cortex.reason({"problem_id": "cpu2", "operation": "optimize", "data": dict(MODEL),
                                      "geometry": roomy}, registry=registry)
    assert direct_blind["compute_cost"]["cpu_seconds"] == "unmeasured" and direct_blind["output"] == r["output"]
    compiled = compile_(registry, {"geometry": "optimization", "consequence_class": "internal_write"}, MODEL)
    assert compiled["state"] == "ANSWERED"
    budget = compiled["resource_use"]["budget"]
    assert budget["total_source"].startswith("default") and budget["total_s"] == compiler.DEFAULT_BUDGET_S
    assert budget["cpu_s"] > 0 and budget["measured_step_s"]["count"] == compiled["resource_use"]["stages"] == 1
    [step] = [s for s in budget["steps"] if s["step"] == "answer"]
    assert step["cpu_s"] > 0 and "peak memory per run" in budget["unmeasured"] and "energy" in budget["unmeasured"]
    # where a platform offers no resource accounting, the budget says unmeasured instead of crashing or saying 0
    with monkeypatch.context() as m:
        m.setattr(cortex, "_cpu_seconds", lambda: None)
        blind = compile_(registry, {"geometry": "optimization", "consequence_class": "internal_write"}, MODEL)
    assert blind["resource_use"]["budget"]["cpu_s"] is None and blind["result"] == compiled["result"]
    assert all("cpu_s" not in s for s in blind["resource_use"]["budget"]["steps"])


def test_a_formed_mechanism_is_a_required_step_on_the_same_budget(tmp_path, monkeypatch):
    # The Capability Genesis route (a founder-attached formed mechanism) runs an installed engine. It used to run
    # outside the thinking budget: never refused when the budget was spent, never measured, never reported.
    pytest.importorskip("scipy")
    from greg import genesis as G
    from greg import mechanisms
    from greg.cognition import assignment as A
    (tmp_path / "index.json").write_text('{"genomes": {}, "recipes": {}, "routing": {}}')
    registry = cortex.registry_view()
    c = next(c for c in G.CATALOG[A.FUNCTION]["candidates"] if c.distribution == "scipy")
    card = mechanisms.card(c, A.FUNCTION, mechanisms.installed("scipy"))
    manifest = G.Genesis(journal=None, registry=registry, workspace_root=tmp_path / "ws")._package_manifest(
        A.FUNCTION, c, card, "budget-test")
    registry.register(manifest, G.package_adapter(A.FUNCTION, c), state="ATTACHED")
    step = f"formed:{manifest.capability_id}"
    costs = [[7, 3, 9, 4], [2, 8, 6, 5], [6, 4, 3, 8]]

    def assign(budget):
        return compile_(registry, {"geometry": "optimization", "latency_budget": budget}, {"costs": costs})

    r = assign(40)
    assert r["state"] == "ANSWERED" and r["selection_level"] == "formed_by_capability_genesis"
    [run] = r["resource_use"]["budget"]["steps"]
    assert run["step"] == step and run["decision"] == "RUN" and run["spent_s"] > 0 and run["limit_s"] == 30
    real, started = G.run_formed, []
    monkeypatch.setattr(G, "run_formed", lambda *a, **k: started.append(a) or real(*a, **k))
    spent = assign(MIN_STEP_SECONDS / 2)
    assert spent["state"] == "ABSTAIN" and spent["result"] is None and started == []   # refused before the engine
    assert spent["abstentions"][-1].startswith("BUDGET_EXHAUSTED")
    clock = Clock()
    monkeypatch.setattr(compiler, "CLOCK", clock)

    def slow(*a, **k):
        out = real(*a, **k)
        clock.now += 50
        return out
    monkeypatch.setattr(G, "run_formed", slow)
    late = assign(40)
    assert late["state"] == "ANSWERED" and late["resource_use"]["budget"]["spent_s"] == 50
    assert any("overran the thinking budget" in d for d in late["dissent"])            # disclosed, not hidden


# The decision an answer feeds, declared by the requester (directive section 12: "estimate whether another
# calculation ... could change the decision enough to justify its total cost"; "cheap irrelevant information has
# little decision value"). Before this rule every affordable re-run ran, whether or not it could change anything.
FLIPS = {"output": "objective_value", "act_if": "at_most", "threshold": 5.5}   # optimum 5; +10% rhs makes it 6


def test_a_rerun_that_cannot_change_the_decision_is_not_started_however_cheap(registry, timed):
    # 90s holds the answer and all four re-runs (5 x 16s), so the budget never binds: value alone decides. One
    # number is challenged at a time (composed with Mind item 3), so what flips the decision is named exactly
    r = cortex.reason({"problem_id": "voi", "compile": {"geometry": {**SENSITIVE, "latency_budget": 90},
                                                        "data": MODEL, "decision": FLIPS}}, registry=registry)
    sens, steps = r["sensitivity"], r["resource_use"]["budget"]["steps"]
    assert r["decision"] == {"rule": {**FLIPS, "threshold": 5.5}, "baseline": "ACT", "authority_created": False}
    # the first re-run flips the decision; the finding "fragile" is then settled and nothing more is spent
    assert sens["decision"]["state"] == "FRAGILE" and sens["decision"]["flips_under"] == ["constraints[0].rhs"]
    assert list(sens["inputs"]) == ["constraints[0].rhs"] and len(r["intermediate_receipts"]) == 2
    assert [s["decision"] for s in steps] == ["RUN", "RUN", "STOP", "STOP", "STOP"]
    assert all(s["reason"].startswith("VOI: the decision already flips") for s in steps[2:])
    assert len(sens["not_run"]) == sens["numeric_inputs"] - 1 == 8
    assert set(sens["decision"]["untested"]) == set(sens["not_run"])
    assert any(d.startswith("decision: ACT flips when constraints[0].rhs") for d in r["dissent"])
    assert r["authority_created"] is False and r["result"]["objective_value"] == 5.0
    # a decision far from the threshold keeps its value at every re-run: all run, and it held where tested
    timed.clock.now = 0.0
    held = cortex.reason({"problem_id": "voi", "compile": {"geometry": {**SENSITIVE, "latency_budget": 90},
                                                           "data": MODEL, "decision": {**FLIPS, "threshold": 7}}},
                         registry=registry)
    assert held["sensitivity"]["decision"]["state"] == "ROBUST_TO_TESTED_INPUTS"
    assert held["sensitivity"]["decision"]["held_under"] == list(held["sensitivity"]["inputs"])
    assert [s["decision"] for s in held["resource_use"]["budget"]["steps"]] == ["RUN"] * 5
    # an answer with no value for the declared decision: no re-run can inform it, so none starts
    timed.clock.now = 0.0
    none = cortex.reason({"problem_id": "voi", "compile": {"geometry": {**SENSITIVE, "latency_budget": 90},
                                                           "data": MODEL, "decision": {**FLIPS, "output": "cost"}}},
                         registry=registry)
    assert none["decision"]["baseline"] is None and none["sensitivity"]["decision"]["state"] == "NO_DECISION"
    assert none["sensitivity"]["inputs"] == {} and len(none["intermediate_receipts"]) == 1
    assert any("carries no numeric 'cost'" in d for d in none["dissent"])
    # undeclared: unchanged behaviour, and the receipt says the re-runs were gated by budget, not by value
    timed.clock.now = 0.0
    plain = compile_(registry, {**SENSITIVE, "latency_budget": 70}, MODEL)
    assert plain["sensitivity"]["decision"]["state"] == "UNDECLARED" and len(plain["sensitivity"]["inputs"]) == 3
    assert "decision" not in plain


def test_required_steps_ignore_decision_value_and_a_malformed_decision_is_refused():
    clock = Clock()
    b = Controller(10, clock=clock)
    assert b.allot("answer", required=True, no_value="VOI: nothing to inform") == 10
    b.done("answer")
    assert b.allot("sensitivity:a", required=False, no_value="VOI: nothing to inform") is None
    assert b.stops()[-1]["reason"] == "VOI: nothing to inform"
    good = {"problem_id": "p", "compile": {"data": {}, "decision": FLIPS}}
    compiler.validate(good)
    for bad in ({**FLIPS, "extra": 1}, {k: v for k, v in FLIPS.items() if k != "act_if"},
                {**FLIPS, "act_if": "above"}, {**FLIPS, "threshold": True}, {**FLIPS, "threshold": float("nan")},
                {**FLIPS, "output": ""}, {**FLIPS, "output": 3}, [FLIPS]):
        with pytest.raises(CognitionError):
            compiler.validate({"problem_id": "p", "compile": {"data": {}, "decision": bad}})


def test_peak_memory_is_measured_as_a_high_water_mark_not_claimed_per_run(registry, monkeypatch):
    from greg.cognition import budget as B
    compiled = compile_(registry, {"geometry": "optimization", "consequence_class": "internal_write"}, MODEL)
    peak = compiled["resource_use"]["budget"]["peak_memory"]
    # the solver and verifier ran in waited-for child processes, so the child high-water mark is real and nonzero
    assert peak["self_kib"] > 0 and peak["largest_child_kib"] > 0 and "not per run" in peak["kind"]
    assert "peak memory per run" in compiled["resource_use"]["budget"]["unmeasured"]
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__",
                        lambda name, *a, **k: (_ for _ in ()).throw(ImportError(name)) if name == "resource"
                        else real(name, *a, **k))
    assert B.peak_memory() is None
