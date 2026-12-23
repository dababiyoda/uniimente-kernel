"""Five reserved cortex families and the short-cycle forecaster, as executable genomes (admission run 2026-12-23-v14).

Founder, 2026-12-15: "Build the remaining coverage gaps, all of them". greg/cognition/reserved.py listed six reserved
families with no executor anywhere (probabilistic programming, a causal twin, particle swarm, an immune response
that learns tolerance, an associative microcircuit with Hebbian association and decay, a global workspace
arbitrating among GREG's intelligences), and #391's routing refused strongly seasonal histories with a short cycle
for want of a measured forecaster. (A seventh reserved family, particle swarm, already had an admitted executor -
cognition.swarm, greg/cognition/repertoire.py - that the reserved record missed; it is reconciled, not rebuilt.)
Each genome here is checked for its mechanism, its no-lookahead or exactness
property, and an independent verifier that refutes a tampered answer. Admission evidence (held-out, frozen) lives in
docs/evidence/greg-genome-admission/; these tests run development seeds only.
"""
from __future__ import annotations

import copy
import math

import pytest

from greg.cognition.genomes import (causal_twin, forecasting_short_cycle, immune_tolerance, micro_associative,
                                    probabilistic_program, workspace_arbitration)

MODULES = (probabilistic_program, causal_twin, immune_tolerance, micro_associative,
           workspace_arbitration, forecasting_short_cycle)


@pytest.mark.parametrize("module", MODULES, ids=lambda m: m.__name__.rsplit(".", 1)[1])
def test_each_genome_is_valid_read_only_and_verified_on_a_dev_instance(module):
    (item,) = module.INTELLIGENCES
    g = item.genome.validate()
    assert g.authority_ceiling == g.consequence_limit == "read_only"
    data, truth = item.instance(1)
    out = item.solve(data, {"latency_s": 5.0, "compute": 100000})
    assert out["status"] == "ANSWER"
    checks = item.verify(data, out["output"], out["certificate"])
    assert checks and all(bool(v) for k, v in checks.items() if k != "detail"), checks
    assert item.score(data, truth, out["output"])["category"] in ("correct", "wrong")


def test_probabilistic_program_is_exact_on_bayes_rule():
    # disease prior 0.01; test sensitivity 0.9, false-positive rate 0.05; observe a positive test
    data = {"program": [{"name": "d", "values": 2, "parents": [], "cpt": [[0.99, 0.01]]},
                        {"name": "t", "values": 2, "parents": ["d"], "cpt": [[0.95, 0.05], [0.1, 0.9]]}],
            "observe": {"t": 1}, "query": "d"}
    out = probabilistic_program.solve(data, {})
    expect = 0.01 * 0.9 / (0.01 * 0.9 + 0.99 * 0.05)
    assert out["output"]["posterior"][1] == pytest.approx(expect, abs=1e-12)
    assert out["certificate"]["evidence_probability"] == pytest.approx(0.01 * 0.9 + 0.99 * 0.05, abs=1e-12)
    bad = {"query": "d", "posterior": [0.5, 0.5]}
    assert not probabilistic_program.verify(data, bad, out["certificate"])[
        "posterior_matches_independent_elimination"]


def test_probabilistic_program_deterministic_statements_and_zero_evidence():
    data = {"program": [{"name": "a", "values": 2, "parents": [], "cpt": [[0.5, 0.5]]},
                        {"name": "b", "values": 2, "parents": [], "cpt": [[0.5, 0.5]]},
                        {"name": "c", "values": 2, "parents": ["a", "b"], "op": "and"}],
            "observe": {"c": 1}, "query": "a"}
    assert probabilistic_program.solve(data, {})["output"]["posterior"] == pytest.approx([0.0, 1.0])
    impossible = {**data, "program": data["program"][:2] + [
        {"name": "c", "values": 2, "parents": ["a"], "cpt": [[1.0, 0.0], [1.0, 0.0]]}]}
    with pytest.raises(Exception, match="probability zero"):
        probabilistic_program.solve(impossible, {})


def test_exact_inference_beats_likelihood_weighting_under_improbable_evidence():
    rows = [probabilistic_program.instance(s) for s in range(10)]
    exact = [probabilistic_program.score(d, t, probabilistic_program.solve(d, {})["output"])["quality"] for d, t in rows]
    lw = [probabilistic_program.score(d, t, probabilistic_program.likelihood_weighting(d))["quality"] for d, t in rows]
    assert all(q > -1e-9 for q in exact)
    assert sum(lw) < sum(exact)


def test_twin_answers_interventions_not_associations():
    data, truth = causal_twin.instance(5)
    twin = causal_twin.score(data, truth, causal_twin.solve(data, {})["output"])
    association = causal_twin.score(data, truth, causal_twin.nearest_association(data))
    assert twin["quality"] > association["quality"] and twin["category"] == "correct"
    # an intervention on a node that does not cause the target leaves its recorded mean
    off_path = {**data, "do": {"Z": 0.0}, "target": "W"}
    out = causal_twin.solve(off_path, {})
    assert out["certificate"]["simulations"] == 0
    assert all(causal_twin.verify(off_path, out["output"], out["certificate"]).values())


def test_twin_verifier_refutes_tampered_equations():
    data, _ = causal_twin.instance(2)
    out = causal_twin.solve(data, {})
    cert = copy.deepcopy(out["certificate"])
    cert["equations"]["Y"][1] += 0.5
    assert not causal_twin.verify(data, out["output"], cert)["equations_reproduced"]


def test_immune_tolerance_learns_only_from_records_already_available():
    data, truth = immune_tolerance.instance(3)
    out = immune_tolerance.solve(data, {})
    learned = immune_tolerance.score(data, truth, out["output"])["quality"]
    fixed = immune_tolerance.score(data, truth, immune_tolerance.fixed_cusum(data))["quality"]
    assert learned > fixed                                    # tolerance after verified benign changes pays
    # a record moved later cannot be acted on earlier: the replay refutes a trace that uses it early
    early = [e for e in out["certificate"]["trace"] if e["action"] == "tolerance"][0]
    late = copy.deepcopy(data)
    for r in late["verified"]:
        if r["capability"] == early["capability"] and r["kind"] == early["record"]:
            r["at"] = len(late["failures"]) - 1
    assert not immune_tolerance.verify(late, out["output"], out["certificate"])[
        "tolerance_changes_follow_available_records"]


def test_twin_verifier_refutes_a_wrong_mean():
    data, _ = causal_twin.instance(2)
    out = causal_twin.solve(data, {})
    assert causal_twin.verify(data, out["output"], out["certificate"])["mean_reproduced_by_independent_simulation"]
    for shift in (5.0, -0.5):
        wrong = {**out["output"], "mean": out["output"]["mean"] + shift}
        assert not causal_twin.verify(data, wrong, out["certificate"])["mean_reproduced_by_independent_simulation"]


def test_immune_verifier_refutes_an_omitted_quarantine_and_a_false_rate():
    data, _ = immune_tolerance.instance(1)
    out = immune_tolerance.solve(data, {})
    first = next(e for e in out["certificate"]["trace"] if e["action"] == "quarantine")
    cap = first["capability"]
    cert = {**out["certificate"], "trace": [e for e in out["certificate"]["trace"]
                                            if e["action"] == "tolerance" or e["capability"] != cap]}
    silent = {"quarantined": [[c for c in step if c != cap] for step in out["output"]["quarantined"]]}
    assert not immune_tolerance.verify(data, silent, cert)["timeline_matches_independent_replay"]
    cert = copy.deepcopy(out["certificate"])
    next(e for e in cert["trace"] if e["action"] == "quarantine")["p0"] = first["p0"] / 2
    assert not immune_tolerance.verify(data, out["output"], cert)["recorded_rates_and_thresholds_recomputed"]


def test_immune_verifier_accepts_a_quarantine_after_a_benign_rebaseline():
    # seed 2322 of the lost run: the old verifier restarted its CUSUM one step late and refuted a correct answer
    data, _ = immune_tolerance.instance(2322)
    out = immune_tolerance.solve(data, {})
    checks = immune_tolerance.verify(data, out["output"], out["certificate"])
    assert all(checks.values()), checks


def test_immune_verifier_refutes_an_unjustified_quarantine():
    data, _ = immune_tolerance.instance(1)
    out = immune_tolerance.solve(data, {})
    cert = copy.deepcopy(out["certificate"])
    first = next(e for e in cert["trace"] if e["action"] == "quarantine")
    first["threshold"] = first["statistic"] + 50.0
    assert not immune_tolerance.verify(data, out["output"], cert)["quarantines_justified_by_recomputed_cusum"]


def test_microcircuit_predicts_only_from_the_past_and_forgets():
    data, _ = micro_associative.instance(0)
    out = micro_associative.solve(data, {})["output"]["predictions"]
    flipped = copy.deepcopy(data)
    flipped["outcomes"][300:] = [1 - y for y in flipped["outcomes"][300:]]
    again = micro_associative.hebbian_run(flipped["cues"], flipped["outcomes"],
                                          micro_associative.solve(data, {})["certificate"]["lambda"])[0]
    assert again[:301] == out[:301]                            # no lookahead
    # one cue paired with the outcome, then extinguished: the association decays toward the base rate
    cues = [[1, 0]] * 200 + [[1, 0]] * 200
    outcomes = [1] * 200 + [0] * 200
    preds, syn, _ = micro_associative.hebbian_run(cues, outcomes, 0.9)
    assert preds[199] > 0.9 and preds[-1] < 0.1


def test_microcircuit_verifier_refutes_a_changed_prediction():
    data, _ = micro_associative.instance(4)
    out = micro_associative.solve(data, {})
    bad = copy.deepcopy(out["output"])
    bad["predictions"][0] = 0.99
    assert not micro_associative.verify(data, bad, out["certificate"])["predictions_recomputed"]


def test_short_cycle_folds_a_doubled_weekly_cycle():
    week = [10.0, 12.0, 15.0, 14.0, 13.0, 30.0, 25.0]
    history = [week[t % 7] * (1 + 0.01 * ((t * 37) % 5 - 2)) for t in range(140)]
    found = forecasting_short_cycle.short_seasonality(history)
    assert found is not None and found[2] == 7
    out = forecasting_short_cycle.solve({"history": history, "horizon": 14, "levels": [0.1, 0.5, 0.9]}, {})
    assert out["certificate"]["period"] == 7
    with pytest.raises(Exception, match="seasonal genome"):
        forecasting_short_cycle.solve({"history": history, "horizon": 14, "levels": [0.5], "period": 26}, {})


def test_short_cycle_pool_is_real_data_with_fresh_identities():
    pool = forecasting_short_cycle.pool()
    assert len(pool) > 1000 and len({s for s, _ in pool}) > 30
    keys = {forecasting_short_cycle.instance_key(s) for s in range(10)}
    assert len(keys) == 10


def test_workspace_broadcasts_the_most_salient_verified_specialist():
    data, truth = workspace_arbitration.instance(3)
    out = workspace_arbitration.solve(data, {})
    cert = out["certificate"]
    best = max((f for f, v in cert["saliences"].items() if v is not None), key=lambda f: cert["saliences"][f])
    assert cert["winner"] == best
    assert all(workspace_arbitration.verify(data, out["output"], cert).values())
    lied = copy.deepcopy(cert)
    other = next(f for f in workspace_arbitration.ROSTER if f != cert["winner"])
    lied["winner"] = other
    assert not all(workspace_arbitration.verify(data, out["output"], lied).values())


def test_workspace_without_salience_falls_back_to_the_roster_order():
    data, _ = workspace_arbitration.instance(7)
    out = workspace_arbitration.solve(data, {})
    assert all(v is None for v in out["certificate"]["saliences"].values())
    assert out["certificate"]["winner"] == workspace_arbitration.ROSTER[0]


def test_v14_heldout_seeds_are_fresh_by_seed_and_by_data_identity():
    from greg.cognition.genomes import admission as A
    heldout, v14 = set(range(3030, 3060)), A.EVIDENCE / "2026-12-23-v14"
    # ranges no freeze on this branch records: the lost v12 run, v13 (#437) and its claimed neighbours
    elsewhere = {*range(2300, 2330), *range(2500, 2690), *range(2700, 2860)}
    others = A.spent_seeds(exclude=v14) | elsewhere
    assert not heldout & (others | set(A.DEV_SEEDS) | set(A.P8_RESERVED))
    assert A.reused_instances(["forecast_short_cycle_quantile", "meta_workspace_arbitration"], sorted(heldout),
                              others) == {}
