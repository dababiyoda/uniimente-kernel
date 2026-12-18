"""forecast_robust_median: a level-shift-aware rolling-median predictive distribution for noisy positive series.

Correctness on small hand-checked cases, the independent verifier refuting distinct corruptions, abstention,
deterministic seeded instances, the shared forecast_distribution contract, F9's data left untouched, and the
canonical path through ``greg.cognition.cortex.reason`` with the family attached in an evaluation-only registry view.
Development seeds 0-9 only.
"""
from __future__ import annotations

import copy
import inspect
import json
import math
import random

import pytest

from greg.cognition import catalog
from greg.cognition.genomes import forecasting
from greg.cognition.genomes import forecasting_robust as fr
from greg.cognition.genomes import library
from greg.cognition.genomes.contract import GenomeError, IntelligenceGenome

ITEM = fr.INTELLIGENCES[0]
FAMILY = "forecast_robust_median"
_CACHE: dict = {}


def dev(seed):
    assert 0 <= seed < 10                                      # never a held-out seed
    if seed not in _CACHE:
        _CACHE[seed] = ITEM.instance(seed)
    data, truth = _CACHE[seed]
    return copy.deepcopy(data), truth


def solved(seed):
    key = ("solved", seed)
    if key not in _CACHE:
        data, _ = dev(seed)
        _CACHE[key] = ITEM.solve(data, {})
    data, truth = dev(seed)
    return data, truth, copy.deepcopy(_CACHE[key])


def _ok(data, output, cert):
    return all(ITEM.verify(data, output, cert).values())


def _request(history, horizon=4, levels=(0.1, 0.5, 0.9)):
    return {"history": list(history), "horizon": horizon, "levels": list(levels)}


# ------------------------------------------------------------------ genome contract and registration
def test_genome_validates_with_declared_identity():
    g = ITEM.genome
    assert isinstance(g, IntelligenceGenome) and g.validate() is g
    assert (g.family, g.layer, g.operation, g.epistemic_class, g.evidence_type, g.dependency) == (
        FAMILY, 3, "forecast_distribution_robust", "prediction", "forecast_distribution", None)
    assert g.buildability == "BUILDABLE_NOW" and g.standalone_decision and g.version == "1.0.0"
    assert g.authority_ceiling == g.consequence_limit == "read_only"
    assert any("L3.fc.time_series" in x for x in g.lineage) and any("MIND-COVERAGE-2026-10-21" in x for x in g.lineage)
    assert g.known_failure_modes and g.counterindications and g.abstention_conditions
    assert ITEM.competitor is fr.holt_competitor and ITEM.baseline is fr.naive_baseline
    assert "seeds 0-9 dev" in g.benchmark_suite and ITEM.instance_key is None and ITEM.competitor_deployable


def test_same_contract_as_forecast_distribution_but_its_own_family_and_operation():
    genomes = library.executables()
    holt = genomes["forecast_quantile"].genome
    g = ITEM.genome
    assert genomes[FAMILY] is ITEM and g.operation != holt.operation and g.family != holt.family
    assert g.required_inputs == holt.required_inputs and dict(g.output_contract) == dict(holt.output_contract)
    assert g.composition_outputs == holt.composition_outputs and g.evidence_type == holt.evidence_type
    assert catalog.FAMILIES[FAMILY] == (3, ("forecast_distribution_robust",), ("prediction",), "genome_certificate",
                                        None)
    assert catalog.initial_state(f"cognition.{FAMILY}") == "VERIFIED"


def test_the_competitor_is_forecast_quantile_unchanged_and_the_score_is_its_score():
    data, truth = dev(0)
    assert fr.holt_competitor(data) == forecasting.solve(data, None)["output"]
    assert fr.naive_baseline(data) == forecasting.naive_gaussian(data)
    out = fr.solve(data)["output"]
    assert fr.score(data, truth, out) == forecasting.score(data, truth, out)


def test_never_reads_f9_ci_data_or_any_file():
    """F9's frozen CI data stays out: the module imports no file, path or archive machinery and calls no open()."""
    import ast
    tree = ast.parse(inspect.getsource(fr))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
        (n.module or "").split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not imported & {"gzip", "pathlib", "json", "os", "io", "csv", "importlib"}
    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "open" not in called and "__import__" not in called
    assert "ci_jobs" in ITEM.notes["f9_data"]                  # named only to say it is never read


def test_instances_are_deterministic_positive_and_cover_every_regime():
    seen = set()
    for seed in range(10):
        a, ta = ITEM.instance(seed)
        b, tb = ITEM.instance(seed)
        assert a == b and ta == tb
        seen.add(ta["regime"])
        assert all(v > 0 for v in a["history"] + ta["actual"]) and len(ta["actual"]) == a["horizon"] == 13
        assert 80 <= len(a["history"]) <= 260 and len(json.dumps(a, allow_nan=False)) < 64 * 1024
        assert ITEM.subregion(a).split("/")[0] in ("heavy_tails", "light_tails")
    assert seen == set(fr.RF_REGIMES)


# ------------------------------------------------------------------ correctness on small known cases
def test_a_constant_series_forecasts_its_value_with_no_spread():
    out = fr.solve(_request([50.0] * 30))
    assert out["status"] == "ANSWER" and _ok(_request([50.0] * 30), out["output"], out["certificate"])
    for path in [out["output"]["point"]] + list(out["output"]["quantiles"].values()):
        assert all(math.isclose(v, 50.0, rel_tol=1e-9) for v in path)
    assert out["certificate"]["segment_starts"] == [0] and out["certificate"]["slope"] == 0


def test_a_lone_spike_moves_neither_the_level_nor_the_detector():
    h = [100.0] * 40
    h[-3] = 900.0
    out = fr.solve(_request(h))
    assert out["certificate"]["segment_starts"] == [0]
    assert all(math.isclose(v, 100.0, rel_tol=1e-9) for v in out["output"]["point"])


def test_a_level_shift_is_detected_and_the_level_uses_post_shift_values_only():
    r = random.Random(5)
    h = [100.0 * math.exp(r.gauss(0, 0.02)) for _ in range(40)] + [300.0 * math.exp(r.gauss(0, 0.02))
                                                                   for _ in range(15)]
    out = fr.solve(_request(h))
    cert = out["certificate"]
    assert cert["segment_starts"] == [0, 40] and cert["jumps_seen"] == 1
    assert math.isclose(out["output"]["point"][0], fr._median(h[40:]), rel_tol=1e-9)
    # the rolling median of a fixed 20-value window would still be pulled towards the old level here
    assert abs(math.log(out["output"]["point"][0] / 300.0)) < 0.05
    assert _ok(_request(h), out["output"], out["certificate"])


def test_a_strong_trend_is_fitted_by_theil_sen_and_damped():
    h = [math.exp(3.0 + 0.02 * t) for t in range(40)]
    out = fr.solve(_request(h, horizon=3, levels=(0.5,)))
    cert = out["certificate"]
    assert math.isclose(cert["slope"], 0.02, rel_tol=1e-6) and abs(cert["trend_z"]) > fr.RF_TREND_Z
    expected = [math.exp(3.0 + 0.02 * 39 + 0.02 * sum(fr.RF_PHI ** j for j in range(1, h_ + 1))) for h_ in (1, 2, 3)]
    assert all(math.isclose(a, b, rel_tol=1e-9) for a, b in zip(out["output"]["point"], expected))


def test_weighted_quantile_hand_cases():
    pairs = [(1.0, 0.25), (2.0, 0.25), (3.0, 0.25), (4.0, 0.25)]   # midpoints 0.125, 0.375, 0.625, 0.875
    assert fr._weighted_quantile(pairs, 0.05) == 1.0 and fr._weighted_quantile(pairs, 0.95) == 4.0
    assert math.isclose(fr._weighted_quantile(pairs, 0.5), 2.5)
    assert math.isclose(fr._weighted_quantile(pairs, 0.25), 1.5)
    assert fr._v_quantile([1.0, 2.0, 3.0, 4.0], [0.25] * 4, 0.25) == fr._weighted_quantile(pairs, 0.25)


@pytest.mark.parametrize("seed", range(10))
def test_solve_answers_verifies_and_scores_on_dev_seeds(seed):
    data, truth, out = solved(seed)
    assert out["status"] == "ANSWER" and _ok(data, out["output"], out["certificate"])
    keys = [f"{q:g}" for q in data["levels"]]
    q = out["output"]["quantiles"]
    assert all(q[a][h] <= q[b][h] for a, b in zip(keys, keys[1:]) for h in range(data["horizon"]))
    for arm in (lambda d: out["output"], ITEM.baseline, ITEM.competitor):
        assert ITEM.score(data, truth, arm(data))["category"] == "correct"


# ------------------------------------------------------------------ independent verifier
def _corruptions(out):
    o, c = out["output"], out["certificate"]
    keys = sorted(o["quantiles"], key=float)
    cases = {}
    x = copy.deepcopy(o)
    x["point"][0] *= 1.01
    cases["point_moved"] = (x, c)
    x = copy.deepcopy(o)
    x["quantiles"][keys[-1]][2] *= 1.05
    cases["upper_quantile_widened"] = (x, c)
    x = copy.deepcopy(o)
    x["quantiles"][keys[0]], x["quantiles"][keys[-1]] = x["quantiles"][keys[-1]], x["quantiles"][keys[0]]
    cases["levels_crossed"] = (x, c)
    x = copy.deepcopy(o)
    x["quantiles"].pop(keys[0])
    cases["level_missing"] = (x, c)
    x = copy.deepcopy(o)
    x["point"] = x["point"][:-1]
    cases["horizon_short"] = (x, c)
    x = copy.deepcopy(o)
    x["quantiles"][keys[0]][0] = -1.0
    cases["negative_quantile"] = (x, c)
    y = copy.deepcopy(c)
    y["segment_starts"] = y["segment_starts"] + [len(y["segment_starts"]) * 7 + 30]
    cases["segments_invented"] = (o, y)
    y = copy.deepcopy(c)
    y["level"] = y["level"] + 0.1
    cases["level_misdeclared"] = (o, y)
    x = copy.deepcopy(o)
    x["quantiles"] = {k: [v * 1.2 for v in x["quantiles"][k]] for k in keys}
    x["point"] = [v * 1.2 for v in x["point"]]
    cases["everything_rescaled_consistently"] = (x, c)
    return cases


@pytest.mark.parametrize("seed", (0, 3, 4, 7))
def test_verifier_refutes_every_corruption(seed):
    data, _, out = solved(seed)
    cases = _corruptions(out)
    assert len(cases) >= 9
    for name, (o, c) in cases.items():
        assert not _ok(data, o, c), name


def test_verifier_refutes_holts_answer_presented_as_this_family():
    data, _, out = solved(0)
    assert not _ok(data, fr.holt_competitor(data), out["certificate"])


def test_malformed_outputs_are_refuted_not_raised():
    data, _, out = solved(1)
    for bad in (None, [], {}, {"point": "x", "quantiles": {}}, {"point": [1.0] * 13, "quantiles": {"0.5": [1.0]}}):
        assert not _ok(data, bad, out["certificate"])
    assert not _ok(data, out["output"], None)


# ------------------------------------------------------------------ abstention and refusal
def test_an_extreme_level_the_residuals_cannot_support_abstains():
    req = _request([10.0 + (t % 5) for t in range(30)], levels=(0.001, 0.5))
    out = fr.solve(req)
    assert out["status"] == "ABSTAIN" and out["output"] is None and out["missing"]
    ok = fr.solve(_request([10.0 + (t % 5) for t in range(30)], levels=(0.05, 0.5)))
    assert ok["status"] == "ANSWER"


@pytest.mark.parametrize("bad", [
    {"history": [1.0] * 23, "horizon": 3, "levels": [0.5]},
    {"history": [1.0] * 30 + [0.0], "horizon": 3, "levels": [0.5]},
    {"history": [1.0] * 30, "horizon": 0, "levels": [0.5]},
    {"history": [1.0] * 30, "horizon": 3, "levels": [1.5]},
    {"history": "x", "horizon": 3, "levels": [0.5]},
])
def test_invalid_input_raises_a_genome_error(bad):
    with pytest.raises(GenomeError):
        ITEM.solve(bad, {})


# ------------------------------------------------------------------ canonical path
def test_canonical_path_withholds_until_attached_and_creates_no_authority():
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view()
    data, truth = dev(0)
    request = {"problem_id": "robust-forecast-dev", "operation": "forecast_distribution_robust", "data": data,
               "geometry": {"latency_limit": 30}}
    assert reason(request, registry=registry)["abstention_state"] == "CAPABILITY_DEFICIT"
    registry.set_state(f"cognition.{FAMILY}", "ATTACHED")
    r = reason(request, registry=registry)
    assert r["abstention_state"] == "NONE" and r["proof_type"] == "genome_certificate"
    assert r["proof_artifact"]["evidence_type"] == "forecast_distribution"
    assert r["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED" and r["authority_created"] is False
    assert ITEM.score(data, truth, r["output"])["category"] == "correct"
