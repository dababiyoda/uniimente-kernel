"""Bounded, selective membranes genome (Layer 4): contract, withheld registration, canonical path, the declared world
(simulation), the safe-dose cap, solve and the design search, the isolated baseline, the circuit-breaker competitor,
refutation of corrupted designs and forged certificates, abstention, invalid input, scoring and determinism.

Development seeds 0-9 only; held-out admission seeds are never generated here.
"""
from __future__ import annotations

import copy
import json

import pytest

from greg.cognition import catalog, worlds
from greg.cognition.genomes import library
from greg.cognition.genomes import membranes as mb
from greg.cognition.genomes.contract import GenomeError, IntelligenceGenome

FAMILY = "develop_membranes"
ITEM = mb.INTELLIGENCES[0]
BUDGET = {"latency_s": 8.0, "compute": 100000}
_CACHE: dict = {}


def dev(seed):
    assert 0 <= seed < 10                                      # never a held-out seed
    if seed not in _CACHE:
        _CACHE[seed] = ITEM.instance(seed)
    data, truth = _CACHE[seed]
    return copy.deepcopy(data), copy.deepcopy(truth)


def _ok(data, out):
    return all(ITEM.verify(data, out["output"], out["certificate"]).values())


def _model(**kw):
    m = {"steps": 30, "failure_rate": 0.0, "failure_steps": [3, 6], "injection_rate": 0.0,
         "injection_size": [0.3, 0.9], "growth": 2.0, "allee": 0.25, "detection_lag": 2, "detection_threshold": 0.05}
    m.update(kw)
    return m


def _line(k=4, supply=12.0, demand=10.0, **kw):
    return {"compartments": [{"supply": supply, "demand": demand} for _ in range(k)],
            "membranes": [[c, c + 1] for c in range(k - 1)], "damage_model": _model(**kw)}


# ------------------------------------------------------------------ genome contract and registration
def test_genome_validates_with_declared_identity():
    g = ITEM.genome
    assert isinstance(g, IntelligenceGenome) and g.validate() is g
    assert (g.family, g.layer, g.operation, g.epistemic_class, g.evidence_type, g.dependency) == (
        FAMILY, 4, "design_bounded_membranes", "optimization", "developmental_trace", None)
    assert g.buildability == "BUILDABLE_NOW" and g.standalone_decision and g.version == "1.0.0"
    assert g.authority_ceiling == g.consequence_limit == "read_only"
    assert any("L4.bounded_membranes" in x and "MIND-COVERAGE-2026-10-21" in x for x in g.lineage)
    assert "seeds 0-9 dev" in g.benchmark_suite
    assert g.known_failure_modes and g.counterindications and g.abstention_conditions
    assert ITEM.baseline is mb.membranes_isolated and ITEM.competitor is mb.membranes_breaker
    assert ITEM.subregion is not None and ITEM.competitor_deployable
    assert "disclosure_grid" in ITEM.notes and "search_contains_competitor" in ITEM.notes


def test_registered_in_the_one_catalog_and_withheld():
    assert library.executables()[FAMILY] is ITEM
    assert catalog.FAMILIES[FAMILY][0] == 4 and catalog.FAMILIES[FAMILY][1] == ("design_bounded_membranes",)
    assert catalog.initial_state(f"cognition.{FAMILY}") == "VERIFIED"       # registered, never auto-attached
    assert worlds.world("genome", FAMILY) == "simulated_world"


def test_instances_are_deterministic_and_cover_every_regime():
    seen = set()
    for seed in range(10):
        a, ta = dev(seed)
        b, tb = ITEM.instance(seed)
        assert a == b and ta == tb
        assert json.loads(json.dumps(ta)) == ta                     # the truth is plain JSON
        seen.add(ta["regime"])
        assert len(ta["scenarios"]) == mb.MB_TRUTH_SCENARIOS
        assert ITEM.subregion(a).split("/")[0] in ("no_contagion", "contagion")
    assert seen == set(mb.REGIMES)


# ------------------------------------------------------------------ the declared world
def test_no_damage_serves_full_function_whatever_the_design():
    data = _line()
    supply, demand, pairs, model = mb._inputs(data)
    for out in (mb.membranes_isolated(data), mb.membranes_open(data), mb.membranes_breaker(data)):
        assert mb.simulate(supply, demand, pairs, model, mb._design_map(out),
                           {"failures": [], "injections": []}) == pytest.approx(1.0)


def test_sharing_restores_a_failed_compartment_and_isolation_does_not():
    data = _line(k=3, supply=16.0)
    supply, demand, pairs, model = mb._inputs(data)
    scenario = {"failures": [[1, 0, 30]], "injections": []}
    isolated = mb.simulate(supply, demand, pairs, model, mb._design_map(mb.membranes_isolated(data)), scenario)
    shared = mb.simulate(supply, demand, pairs, model, mb._design_map(mb.membranes_open(data)), scenario)
    assert isolated == pytest.approx(2 / 3) and shared == pytest.approx(1.0)


def test_the_safe_cap_stops_contamination_that_unbounded_sharing_spreads():
    # compartment 0 is contaminated at once and 1 is short of supply: an unbounded membrane imports the
    # contamination above the Allee threshold, a membrane at the safe cap keeps the dose below what clearance removes
    data = {"compartments": [{"supply": 20.0, "demand": 10.0}, {"supply": 2.0, "demand": 10.0}],
            "membranes": [[0, 1]], "damage_model": _model(growth=2.0, allee=0.3, detection_lag=40,
                                                          detection_threshold=1.0)}
    supply, demand, pairs, model = mb._inputs(data)
    h = mb._h_star_numeric(model["growth"], model["allee"])
    total, share = mb._caps(demand, pairs, h)
    capped = mb._design_map(mb._design_output(pairs, share, demand, "safe_cap", 1.0, "inflow", 1.0))
    unbounded = mb._design_map(mb._design_output(pairs, share, demand, "unbounded", None, "inflow", 1.0))
    scenario = {"failures": [], "injections": [[0, 0, 0.9]]}
    sim = mb.simulate
    assert sim(supply, demand, pairs, model, capped, scenario) > sim(supply, demand, pairs, model, unbounded,
                                                                      scenario)


def test_h_star_matches_its_closed_form():
    for g, a in ((1.5, 0.15), (2.534, 0.2), (3.0, 0.35), (10.0, 0.9)):
        assert mb._h_star_numeric(g, a) == pytest.approx(g * a * a / 4.0, rel=1e-9)


# ------------------------------------------------------------------ development seeds: solve, verify, score
@pytest.mark.parametrize("seed", range(10))
def test_solve_answers_verifies_and_is_deterministic(seed):
    data, truth = dev(seed)
    out = ITEM.solve(data, BUDGET)
    assert out["status"] == "ANSWER"
    assert _ok(data, out), ITEM.verify(data, out["output"], out["certificate"])
    assert ITEM.solve(copy.deepcopy(data), BUDGET) == out
    score = ITEM.score(data, truth, out["output"])
    assert score["category"] == "correct" and 0.0 <= score["quality"] <= 1.0
    assert ITEM.score(data, truth, mb.membranes_breaker(data))["quality"] <= score["quality"] + 0.05
    from greg.cognition.contracts import retained_data, strict_data
    retained_data(out)
    strict_data({"payload": {"certificate": out["certificate"]}})
    strict_data(data)


def test_the_search_contains_the_competitor_and_the_isolated_baseline_loses_on_a_failure_seed():
    data, truth = dev(1)                                       # supply failures: sharing matters
    out = ITEM.solve(data, BUDGET)
    keys = {(r["rule"], r["level"], r["closure"]) for r in out["certificate"]["search"]}
    assert ("unbounded", None, "both") in keys                 # the competitor's design is one of the candidates
    assert ITEM.score(data, truth, mb.membranes_isolated(data))["quality"] < ITEM.score(data, truth,
                                                                                       out["output"])["quality"]


# ------------------------------------------------------------------ corruptions are refuted
def _corrupt(out, fn):
    output, cert = copy.deepcopy(out["output"]), copy.deepcopy(out["certificate"])
    fn(output, cert)
    return output, cert


@pytest.mark.parametrize("seed", [0, 2])
def test_corrupted_designs_and_certificates_are_refuted(seed):
    data, _ = dev(seed)
    out = ITEM.solve(data, BUDGET)
    assert _ok(data, out)

    def bound(o, c):
        m = o["membranes"][0]
        m["bound"] = 1.0 if m["bound"] is None else m["bound"] * 2 + 1.0

    def rule(o, c):
        o["design"]["rule"] = "safe_cap" if o["design"]["rule"] != "safe_cap" else "demand_share"

    def closure(o, c):
        o["design"]["closure"] = "both" if o["design"]["closure"] == "inflow" else "inflow"

    def threshold(o, c):
        o["membranes"][-1]["close_on_source"] = 0.5

    def target(o, c):
        o["membranes"][0]["close_on_target"] = 0.05 if o["membranes"][0]["close_on_target"] is None else None

    def missing(o, c):
        o["membranes"].pop()

    def duplicate(o, c):
        o["membranes"][-1] = dict(o["membranes"][0])

    def h_star(o, c):
        c["h_star"] *= 1.01

    def estimate(o, c):                                    # another design made to look best
        loser = min(c["search"], key=lambda r: r["estimate"])
        loser["estimate"] = 2.0

    def row_dropped(o, c):
        c["search"].pop()

    def guarantee(o, c):
        c["guarantee"] = not c["guarantee"]

    def negative(o, c):
        o["membranes"][0]["bound"] = -1.0

    fns = (bound, rule, closure, threshold, target, missing, duplicate, h_star, estimate, row_dropped, guarantee,
           negative)
    for fn in fns:
        output, cert = _corrupt(out, fn)
        assert not all(ITEM.verify(data, output, cert).values()), fn.__name__
    assert not all(ITEM.verify(data, out["output"], {}).values())
    assert ITEM.verify(data, {"membranes": "x"}, out["certificate"]) == {"well_formed": False}


def test_a_safe_cap_design_states_its_guarantee_and_others_do_not():
    data = {"compartments": [{"supply": 20.0, "demand": 10.0}, {"supply": 2.0, "demand": 10.0}],
            "membranes": [[0, 1]], "damage_model": _model()}
    out = ITEM.solve(data, BUDGET)
    assert _ok(data, out)
    d = out["output"]["design"]
    assert out["certificate"]["guarantee"] is (d["rule"] == "safe_cap" and d["level"] <= 1.0)


# ------------------------------------------------------------------ abstention, invalid input, score
def test_abstains_when_the_latency_budget_is_exhausted():
    data, _ = dev(0)
    out = ITEM.solve(data, {"latency_s": 0.0})
    assert out["status"] == "UNKNOWN" and out["output"] is None and "latency budget" in out["missing"]


@pytest.mark.parametrize("mutate", [
    lambda d: d.pop("membranes"),
    lambda d: d.update(extra=1),
    lambda d: d.update(compartments=d["compartments"][:1]),
    lambda d: d["compartments"][0].update(demand=0.0),
    lambda d: d["compartments"][0].update(supply=float("nan")),
    lambda d: d.update(membranes=[[0, 0]]),
    lambda d: d.update(membranes=[[0, 1], [1, 0]]),
    lambda d: d.update(membranes=[[0, 99]]),
    lambda d: d["damage_model"].pop("allee"),
    lambda d: d["damage_model"].update(failure_steps=[6, 3]),
    lambda d: d["damage_model"].update(steps=10 ** 6),
])
def test_invalid_input_raises_a_genome_error(mutate):
    data = _line()
    mutate(data)
    with pytest.raises(GenomeError):
        ITEM.solve(data, BUDGET)


def test_score_categories():
    data, truth = dev(0)
    assert ITEM.score(data, truth, None) == {"quality": 0.0, "category": "abstain"}
    assert ITEM.score(data, truth, {"membranes": []}) == {"quality": -1.0, "category": "wrong"}
    assert ITEM.score(data, truth, mb.membranes_isolated(data))["category"] == "correct"


# ------------------------------------------------------------------ canonical path
def test_canonical_path_withholds_until_attached_and_creates_no_authority():
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view()
    data, truth = dev(0)
    request = {"problem_id": "membranes-dev", "operation": "design_bounded_membranes", "data": data,
               "geometry": {"latency_limit": 30}}
    assert reason(request, registry=registry)["abstention_state"] == "CAPABILITY_DEFICIT"
    registry.set_state(f"cognition.{FAMILY}", "ATTACHED")
    r = reason(request, registry=registry)
    assert r["abstention_state"] == "NONE" and r["proof_type"] == "genome_certificate"
    assert r["proof_artifact"]["evidence_type"] == "developmental_trace"
    assert r["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED" and r["authority_created"] is False
    assert ITEM.score(data, truth, r["output"])["category"] == "correct"
