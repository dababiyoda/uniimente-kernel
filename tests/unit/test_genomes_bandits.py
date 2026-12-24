"""Bandit genomes (exact DP, Gittins next pull, shared-cause active-inference probe): contract, withheld registration,
canonical path, independent verification, refutation of corrupted answers, causality of replay, live mode, brute-force
truth, the information term's measured contribution on dev, invalid input, abstention, determinism, and the compiler's
measured head-to-head ranking.

Development seeds 0-9 only; held-out admission seeds are never generated here.
"""
from __future__ import annotations

import copy
import itertools
import json
import math

import numpy as np
import pytest

from greg.cognition import catalog, compiler, reserved, worlds
from greg.cognition.genomes import active_inference_learning as ail
from greg.cognition.genomes import bandits as bd
from greg.cognition.genomes import library
from greg.cognition.genomes.admission import sign_test
from greg.cognition.genomes.contract import GenomeError

ITEMS = {x.genome.family: x for x in bd.INTELLIGENCES}
DP, INDEX, PROBE = "bandit_exact_dp", "bandit_gittins_next", "meta_active_inference_probe"
BUDGET = {"latency_s": 30.0, "compute": 100000}
_CACHE: dict = {}


def solved(family, seed):
    assert 0 <= seed < 10                                      # never a held-out seed
    if (family, seed) not in _CACHE:
        data, truth = ITEMS[family].instance(seed)
        _CACHE[family, seed] = data, truth, ITEMS[family].solve(copy.deepcopy(data), BUDGET)
    return copy.deepcopy(_CACHE[family, seed])


def ok(family, data, output, cert):
    return all(ITEMS[family].verify(data, output, cert).values())


# ------------------------------------------------------------------ contract and registration
def test_the_three_genomes_validate_and_are_registered_withheld():
    ex = library.executables()
    want = {DP: (3, "bandit_plan_exact", "cortex.sequential.bandit", "1.1.0"),
            INDEX: (3, "bandit_index_next", "cortex.sequential.bandit", "1.0.0"),
            PROBE: (5, "active_infer_probe_next", "cortex.meta.active_inference", "1.0.0")}
    assert set(ITEMS) == set(want)
    for family, (layer, operation, home, version) in want.items():
        g = ITEMS[family].genome
        assert g.validate() is g and ex[family] is ITEMS[family]
        assert (g.layer, g.operation, g.version, g.authority_ceiling) == (layer, operation, version, "read_only")
        assert catalog.FAMILIES[family] == (layer, (operation,), ("strategic",), "genome_certificate", None)
        assert catalog.initial_state(f"cognition.{family}") == "VERIFIED"      # registered, never auto-attached
        assert f"cognition.{family}" in reserved.EXECUTED_ON_GREG[home][0]
        assert worlds.world("genome", family) == worlds.MATHEMATICAL


@pytest.mark.parametrize("family", sorted(ITEMS))
def test_dev_answers_verify_are_deterministic_and_are_json(family):
    for seed in range(3):
        data, truth, res = solved(family, seed)
        assert res["status"] == "ANSWER" and ok(family, data, res["output"], res["certificate"])
        round_trip = json.loads(json.dumps(res))
        assert ok(family, json.loads(json.dumps(data)), round_trip["output"], round_trip["certificate"])
        assert ITEMS[family].solve(copy.deepcopy(data), BUDGET) == res
        assert ITEMS[family].score(data, truth, res["output"])["category"] == "correct"


@pytest.mark.parametrize("family", sorted(ITEMS))
def test_canonical_cognition_path_answers_and_verifies(family):
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view()
    registry.set_state(f"cognition.{family}", "ATTACHED")
    data = ITEMS[family].instance(1)[0]
    receipt = reason({"problem_id": f"t:{family}", "operation": ITEMS[family].genome.operation, "data": data,
                      "geometry": {"latency_limit": 30}}, registry=registry)
    assert receipt["abstention_state"] in (None, "ANSWERED", "ANSWER") or receipt["method"] == f"cognition.{family}"
    assert receipt["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED"
    assert receipt["authority_created"] is False


@pytest.mark.parametrize("family", sorted(ITEMS))
def test_a_spent_latency_budget_is_unknown_not_a_partial_answer(family, monkeypatch):
    data, _, _ = solved(family, 1)
    clock = itertools.count(0.0, 10.0)
    monkeypatch.setattr(bd.time, "perf_counter", lambda: next(clock))
    res = ITEMS[family].solve(data, {"latency_s": 1.0})
    assert res["status"] == "UNKNOWN" and res["output"] is None and res["missing"]


# ------------------------------------------------------------------ exact DP
def test_dp_attains_the_optimum_and_beats_every_other_rule_or_ties_it():
    for seed in range(10):
        data, truth, res = solved(DP, seed)
        value = res["output"]["expected_reward"]
        assert value == pytest.approx(truth["optimal_reward"], rel=1e-12)
        for rule in (ail.baseline, ail.knowledge_gradient, ail.bayes_lookahead2, bd.dp_competitor):
            assert rule(data)["expected_reward"] <= value + 1e-12


def test_dp_matches_brute_force_over_every_policy():
    data = {"arm_priors": [[1.0, 2.0], [2.0, 2.5]], "horizon": 3}
    states = [k for k in _all_keys(2, 3)]
    best = -1.0
    for choice in itertools.product(range(2), repeat=len(states)):
        table = dict(zip(states, choice))
        best = max(best, _value(data, table, ((0, 0), (0, 0)), 3))
    assert bd.dp_solve(data, BUDGET)["output"]["expected_reward"] == pytest.approx(best, abs=1e-12)


def _all_keys(arms, horizon):
    return [c for c in itertools.product(range(horizon), repeat=2 * arms) if sum(c) < horizon]


def _value(data, table, state, left):
    if left == 0:
        return 0.0
    k = table[tuple(itertools.chain(*state))]
    a, b = data["arm_priors"][k][0] + state[k][0], data["arm_priors"][k][1] + state[k][1]
    win = tuple((s + 1, f) if i == k else (s, f) for i, (s, f) in enumerate(state))
    lose = tuple((s, f + 1) if i == k else (s, f) for i, (s, f) in enumerate(state))
    return (a * (1 + _value(data, table, win, left - 1)) + b * _value(data, table, lose, left - 1)) / (a + b)


def test_dp_refutes_a_legal_policy_that_is_not_optimal_even_with_an_honest_reward():
    data, _, res = solved(DP, 1)
    for other in (ail.baseline, bd.dp_competitor):
        out = other(data)
        checks = bd.dp_verify(data, out, {"expected_reward": out["expected_reward"]})
        assert checks["policy_legal_and_complete"] and checks["expected_reward_recomputed"]
        assert not checks["reward_is_the_bellman_optimum"]


def test_dp_refutes_one_wrong_late_action_too_rare_to_move_the_total():
    """The rarest reachable state barely changes the expected reward, so only the per-state check can catch it."""
    data = {"arm_priors": [[0.5, 50.0], [1.0, 1.0]], "horizon": 8}
    res = bd.dp_solve(data, BUDGET)
    caught = 0
    policy = ail.unpack(data, res["output"]["policy"])
    for key in policy:
        bad = copy.deepcopy(res)
        bad["output"]["policy"] = ail.pack({**policy, key: 1 - policy[key]})
        total, problems, _ = ail._enumerate(data, bad["output"]["policy"])
        if problems:
            continue
        bad["output"]["expected_reward"] = bad["certificate"]["expected_reward"] = total
        assert not ok(DP, data, bad["output"], bad["certificate"]), key
        caught += 1
    assert caught


def test_dp_refuses_inputs_outside_its_bounds():
    for data in ({"arm_priors": [[1.0, 1.0]], "horizon": 5}, {"arm_priors": [[1.0, 1.0]] * 3, "horizon": 40},
                 {"arm_priors": [[1.0, 1.0]] * 2, "horizon": 5, "extra": 1}):
        with pytest.raises(GenomeError):
            bd.dp_solve(data, BUDGET)


# ------------------------------------------------------------------ Gittins next pull
def test_index_equals_the_best_reward_rate_over_every_stopping_rule():
    """Brute force: every stopping rule on the count tree of a 3-pull horizon."""
    for a, b in ((1.0, 1.0), (0.5, 3.0), (2.0, 1.5)):
        inner = [(1, 0), (0, 1), (2, 0), (1, 1), (0, 2)]
        best = 0.0
        for go in itertools.product((False, True), repeat=len(inner)):
            rule = dict(zip(inner, go))

            def walk(s, f):
                n = s + f
                if n == 3 or (n and not rule[s, f]):
                    return 0.0, 0.0
                m = (a + s) / (a + b + n)
                rw, tw = walk(s + 1, f)
                rl, tl = walk(s, f + 1)
                return m * (1 + rw) + (1 - m) * rl, 1 + m * tw + (1 - m) * tl
            reward, pulls = walk(0, 0)
            best = max(best, reward / pulls)
        got = bd._gittins(np.array([a]), np.array([b]), 3)[0]
        assert got == pytest.approx(best, abs=1e-12)
        assert bd._index_by_root(np.array([a]), np.array([b]), 3)[0] == pytest.approx(best, abs=1e-10)


def test_index_is_at_least_the_mean_and_grows_with_the_horizon():
    a, b = np.array([1.0, 3.0, 0.5]), np.array([1.0, 2.0, 5.0])
    rows = [bd._gittins(a, b, h) for h in (1, 2, 5, 20, 80)]
    assert np.allclose(rows[0], a / (a + b))
    assert all(np.all(y >= x - 1e-12) for x, y in zip(rows, rows[1:]))


def test_an_untried_option_beats_a_known_one_with_the_same_mean():
    data = {"arm_priors": [[1.0, 1.0], [1.0, 1.0]], "campaigns": [{"counts": [[20, 20], [0, 0]], "remaining": 30},
                                                                  {"counts": [[20, 20], [0, 0]], "remaining": 1}]}
    res = bd.index_solve(data, BUDGET)
    assert res["output"]["pulls"] == [[1], [0]]                 # explores with time left; a tie at the last pull
    assert ok(INDEX, data, res["output"], res["certificate"])


# ------------------------------------------------------------------ shared-cause probe
def _probe_problem(remaining):
    """Two worlds; options 0 and 1 each pay in one of them; option 2 never pays well but reveals the world."""
    return {"hypothesis_prior": [0.5, 0.5], "success_rates": [[0.60, 0.40], [0.40, 0.60], [0.02, 0.45]],
            "campaigns": [{"counts": [[0, 0]] * 3, "remaining": remaining}]}


def test_the_probe_buys_information_only_when_there_is_time_to_use_it():
    long, last = _probe_problem(60), _probe_problem(1)
    assert bd.probe_solve(long, BUDGET)["output"]["pulls"] == [[2]]
    assert bd.probe_solve(last, BUDGET)["output"]["pulls"] == [[0]]
    assert bd.probe_greedy(long)["pulls"] == [[0]]                             # the ablation never probes


def test_information_is_zero_when_no_option_can_change_the_choice():
    belief = np.array([[0.3, 0.7]])
    rates = np.array([[0.9, 0.8], [0.1, 0.5]])                   # option 0 is best in both worlds
    m, info = bd._best_option_information(belief, rates)
    assert np.allclose(info, 0.0, atol=1e-12) and np.allclose(m, [[0.83, 0.38]])


def test_information_matches_a_direct_mutual_information():
    rng = np.random.default_rng(7)
    for _ in range(20):
        belief, rates = rng.dirichlet(np.ones(6))[None], rng.uniform(0.01, 0.99, (4, 6))
        best = rates.argmax(axis=0)
        _, info = bd._best_option_information(belief, rates)
        for k in range(4):
            joint = np.array([[(belief[0] * (best == j) * p).sum() for p in (rates[k], 1 - rates[k])] for j in range(4)])
            outer = joint.sum(1, keepdims=True) * joint.sum(0, keepdims=True)
            on = joint > 0
            assert info[0, k] == pytest.approx((joint[on] * np.log(joint[on] / outer[on])).sum(), abs=1e-10)


def test_the_information_term_earns_its_place_on_dev():
    wins = losses = 0
    for seed in range(10):
        data, truth, res = solved(PROBE, seed)
        with_term = bd.replay_score(data, truth, res["output"])["quality"]
        without = bd.replay_score(data, truth, bd.probe_greedy(data))["quality"]
        wins, losses = wins + (with_term > without), losses + (with_term < without)
    assert (wins, losses) == (8, 2)                             # the recorded development result, not a held-out claim


# ------------------------------------------------------------------ replay: causality and refutation (both rules)
@pytest.mark.parametrize("family", (INDEX, PROBE))
def test_replay_never_uses_an_outcome_before_the_pull_that_reveals_it(family):
    data, _, res = solved(family, 0)
    pulls = res["output"]["pulls"][0]
    for cut in (0, 1, len(pulls) // 2):
        changed = copy.deepcopy(data)
        seen = [pulls[:cut].count(k) for k in range(len(changed["campaigns"][0]["counts"]))]
        flip = str.maketrans("01", "10")
        changed["campaigns"][0]["outcomes"] = [r[:n] + r[n:].translate(flip) for r, n in
                                               zip(changed["campaigns"][0]["outcomes"], seen)]
        again = ITEMS[family].solve(changed, BUDGET)["output"]["pulls"]
        assert again[0][:cut + 1] == pulls[:cut + 1] and again[1:] == res["output"]["pulls"][1:]


@pytest.mark.parametrize("family", (INDEX, PROBE))
def test_replay_equals_live_decisions_made_one_at_a_time(family):
    data, _, res = solved(family, 2)
    model = {k: v for k, v in data.items() if k != "campaigns"}
    for i in range(3):
        row, pulls = data["campaigns"][i], res["output"]["pulls"][i]
        counts, seen = copy.deepcopy(row["counts"]), [0] * len(row["counts"])
        for t, k in enumerate(pulls):
            live = {**model, "campaigns": [{"counts": counts, "remaining": row["remaining"] - t}]}
            assert ITEMS[family].solve(live, BUDGET)["output"]["pulls"] == [[k]]
            counts[k][0 if row["outcomes"][k][seen[k]] == "1" else 1] += 1
            seen[k] += 1


@pytest.mark.parametrize("family", (INDEX, PROBE))
def test_every_single_changed_pull_is_refuted(family):
    data, _, res = solved(family, 1)
    arms = len(data["campaigns"][0]["counts"])
    data["campaigns"], pulls = data["campaigns"][:2], res["output"]["pulls"][:2]
    name = "first_index" if family == INDEX else "first_neg_efe"
    cert = {**res["certificate"], name: res["certificate"][name][:2]}
    assert ok(family, data, {"pulls": pulls}, cert)
    for t in range(len(pulls[0])):
        bad = copy.deepcopy(pulls)
        bad[0][t] = (bad[0][t] + 1) % arms
        assert not ok(family, data, {"pulls": bad}, cert), t


@pytest.mark.parametrize("family", (INDEX, PROBE))
def test_forged_certificates_and_malformed_outputs_are_refuted(family):
    data, truth, res = solved(family, 1)
    name = "first_index" if family == INDEX else "first_neg_efe"
    forged = copy.deepcopy(res)
    forged["certificate"][name][0][0] += 1e-4
    assert not ok(family, data, res["output"], forged["certificate"])
    assert not ok(family, data, res["output"], None)
    if family == PROBE:
        assert not ok(family, data, res["output"], {**res["certificate"], "information_weight": 1.0})
    pulls = res["output"]["pulls"]
    for output in (None, {}, {"pulls": pulls[:-1]}, {"pulls": [p[:-1] for p in pulls]},
                   {"pulls": [[99] + p[1:] for p in pulls]}, {"pulls": [[True] + p[1:] for p in pulls]},
                   {"pulls": pulls, "extra": 1}):
        assert not ok(family, data, output, res["certificate"])
        assert bd.replay_score(data, truth, output)["category"] in ("wrong", "abstain")


@pytest.mark.parametrize("family", (INDEX, PROBE))
def test_competing_rules_are_refuted_as_this_genomes_answer(family):
    data, _, res = solved(family, 1)
    for rule in ((bd.index_greedy, bd.index_knowledge_gradient) if family == INDEX
                 else (bd.probe_greedy, bd.probe_information_directed)):
        assert not ok(family, data, rule(data), res["certificate"])


@pytest.mark.parametrize("change", (
    {"campaigns": []}, {"campaigns": [{"counts": [[0, 0]], "remaining": 3}]},
    {"campaigns": [{"counts": [[0, 0]] * 3, "remaining": 0}]}, {"campaigns": [{"counts": [[0, -1]] * 3, "remaining": 3}]},
    {"campaigns": [{"counts": [[0, 0]] * 3, "remaining": 3, "outcomes": ["010", "01", "111"]}]},
    {"campaigns": [{"counts": [[0, 0]] * 3, "remaining": 3, "outcomes": None}]},
    {"campaigns": [{"counts": [[0, 0]] * 3, "remaining": 3, "outcomes": ["01x", "010", "111"]}]}, {"extra": 1}))
def test_malformed_campaigns_are_refused(change):
    index = {"arm_priors": [[1.0, 1.0]] * 3, "campaigns": [{"counts": [[0, 0]] * 3, "remaining": 3}]}
    for solve, data in ((bd.index_solve, index), (bd.probe_solve, _probe_problem(3))):
        assert solve(data, BUDGET)["status"] == "ANSWER"
        with pytest.raises(GenomeError):
            solve({**data, **change}, BUDGET)


def test_probe_refuses_impossible_models():
    for change in ({"hypothesis_prior": [0.5, 0.4]}, {"success_rates": [[0.5, 1.0], [0.4, 0.6], [0.1, 0.2]]},
                   {"success_rates": [[0.5], [0.4], [0.1]]}):
        with pytest.raises(GenomeError):
            bd.probe_solve({**_probe_problem(3), **change}, BUDGET)


# ------------------------------------------------------------------ the compiler's measured head-to-head
BANDIT = {"arm_priors": [[1.0, 1.0], [1.0, 2.0]], "horizon": 10}


def _evidence(wins, losses, *, version=ITEMS[DP].genome.version, status="DEFAULT_FOR_GEOMETRY"):
    evidence = copy.deepcopy(compiler.evidence_index())
    base = {"status": "DEFAULT_FOR_GEOMETRY", "evidence": "test", "history": [], "code": None,
            "competitor": ITEMS[DP].genome.competitor}
    evidence["genomes"][DP] = {**base, "status": status, "version": version, "median_seconds": 0.5,
                               "subregions_vs_competitor": {"two_arms": {"n": 30, "wins": wins, "losses": losses,
                                                                         "ties": 30 - wins - losses,
                                                                         "p_better": sign_test(wins, losses),
                                                                         "p_worse": sign_test(losses, wins)}}}
    evidence["genomes"][ail.FAMILY] = {**base, "version": ail.INTELLIGENCES[0].genome.version, "median_seconds": 0.01}
    return evidence


def _order(evidence):
    from greg.cognition.compiler import CompetencyGeometry
    rows = [r for r in compiler.family_rows(set(BANDIT), CompetencyGeometry(), evidence, BANDIT)
            if r["method"] in (f"cognition.{DP}", f"cognition.{ail.FAMILY}") and not r["rejected"]]
    return [r["method"].split(".")[1] for r in sorted(rows, key=lambda r: compiler._rank(r, [], {}))], rows


def test_a_measured_win_outranks_the_faster_genome_it_beat():
    order, rows = _order(_evidence(30, 0))
    assert order == [DP, ail.FAMILY]
    beaten = next(r for r in rows if r["method"].endswith(ail.FAMILY))["outranked_by"]
    assert (beaten["method"], beaten["wins"], beaten["losses"]) == (f"cognition.{DP}", 30, 0)


@pytest.mark.parametrize("evidence", (dict(wins=16, losses=14), dict(wins=30, losses=0, version="0.9.0")))
def test_without_a_significant_current_win_latency_still_decides(evidence):
    order, rows = _order(_evidence(**evidence))
    assert not any(r.get("outranked_by") for r in rows)
    assert order[0] == ail.FAMILY


def test_a_run_against_another_competitor_or_a_loss_in_this_subregion_ranks_nothing():
    other = _evidence(30, 0)
    other["genomes"][DP]["competitor"] = "something else"
    lost_here = _evidence(0, 15)                                   # two arms, as this request; it wins elsewhere
    lost_here["genomes"][DP]["subregions_vs_competitor"]["three_arms"] = {
        "n": 40, "wins": 40, "losses": 0, "ties": 0, "p_better": 0.0, "p_worse": 1.0}
    for evidence in (other, lost_here):
        assert not any(r.get("outranked_by") for r in _order(evidence)[1])


def test_the_beaten_genome_at_another_version_was_not_measured(monkeypatch):
    import dataclasses
    changed = dict(library.executables())
    changed[DP] = dataclasses.replace(changed[DP], competitor_family=f"{ail.FAMILY}@0.0.1")
    monkeypatch.setattr(library, "executables", lambda: changed)
    assert not any(r.get("outranked_by") for r in _order(_evidence(30, 0))[1])


def test_ties_and_weights_are_the_declared_ones():
    assert bd.LN_PREFERENCE == math.log(100.0) and bd.INFORMATION_WEIGHT == 2.0
    assert ITEMS[DP].competitor_family == f"{ail.FAMILY}@{ail.INTELLIGENCES[0].genome.version}"
