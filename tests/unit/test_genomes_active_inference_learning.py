"""Layer 5 active inference where the model is learned (Beta-Bernoulli bandits): contract, withheld registration,
canonical path, independent verification, refutation of corrupted policies and forged certificates, the DP truth
against brute force, the epistemic term's measured contribution on dev, invalid input, abstention and determinism.

Development seeds 0-9 only; held-out admission seeds are never generated here.
"""
from __future__ import annotations

import copy
import itertools
import json
import math

import pytest

from greg.cognition import catalog
from greg.cognition.genomes import active_inference_learning as ail
from greg.cognition.genomes import library
from greg.cognition.genomes.contract import GenomeError, IntelligenceGenome

ITEM = ail.INTELLIGENCES[0]
FAMILY = "meta_active_inference_learning"
BUDGET = {"latency_s": 20.0, "compute": 100000}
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
        _CACHE[key] = ITEM.solve(dev(seed)[0], BUDGET)
    data, truth = dev(seed)
    return data, truth, copy.deepcopy(_CACHE[key])


def _ok(data, output, cert):
    return all(ITEM.verify(data, output, cert).values())


# ------------------------------------------------------------------ contract and registration
def test_genome_validates_with_declared_identity():
    g = ITEM.genome
    assert isinstance(g, IntelligenceGenome) and g.validate() is g
    assert (g.family, g.layer, g.operation, g.epistemic_class, g.evidence_type, g.dependency) == (
        FAMILY, 5, "active_infer_explore", "strategic", "decision_analysis", None)
    assert g.version == "1.1.0" and g.authority_ceiling == g.consequence_limit == "read_only"
    assert any("7743490772" in x for x in g.lineage) and "seeds 0-9 dev" in g.benchmark_suite
    assert ITEM.competitor is ail.bayes_lookahead2 and ITEM.competitor_deployable


def test_registered_in_the_one_catalog_withheld_and_beside_the_known_model_family():
    ex = library.executables()
    assert ex[FAMILY] is ITEM and "meta_active_inference" in ex          # complements, does not replace
    assert catalog.FAMILIES[FAMILY] == (5, ("active_infer_explore",), ("strategic",), "genome_certificate", None)
    assert catalog.initial_state(f"cognition.{FAMILY}") == "VERIFIED"   # registered, never auto-attached
    assert ITEM.genome.operation not in {x.genome.operation for f, x in ex.items() if f != FAMILY}
    from greg.cognition import reserved, worlds
    assert f"cognition.{FAMILY}" in reserved.EXECUTED_ON_GREG["cortex.meta.active_inference"][0]
    assert worlds.world("genome", FAMILY) == worlds.MATHEMATICAL


def test_module_imports_no_heavy_package():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(ail))
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
             for a in n.names} | {n.module.split(".")[0] for n in ast.walk(tree)
                                  if isinstance(n, ast.ImportFrom) and n.module}
    assert not names & {"numpy", "scipy", "networkx", "ortools", "z3"}


def test_instances_are_deterministic_and_cover_every_regime():
    seen = set()
    for seed in range(10):
        a, ta = ITEM.instance(seed)
        assert (a, ta) == ITEM.instance(seed)
        seen.add(ta["regime"])
        assert ITEM.subregion(a) == ("three_arms" if ta["regime"] == "three_arm" else "two_arms")
    assert seen == set(ail.REGIMES)


# ------------------------------------------------------------------ truth
def _brute_force(priors, horizon):
    """Max expected reward over every deterministic history-dependent policy (explicit enumeration of policies)."""
    def best(post, left):
        if left == 0:
            return 0.0
        out = 0.0
        for k, (a, b) in enumerate(post):
            m = a / (a + b)
            win = post[:k] + [(a + 1, b)] + post[k + 1:]
            lose = post[:k] + [(a, b + 1)] + post[k + 1:]
            out = max(out, m * (1 + best(win, left - 1)) + (1 - m) * best(lose, left - 1))
        return out
    return best([tuple(p) for p in priors], horizon)


@pytest.mark.parametrize("priors,horizon", [([[1, 1], [1, 1]], 4), ([[2, 1], [1, 3], [1, 1]], 3),
                                            ([[1, 2], [3, 1]], 5)])
def test_dp_optimum_equals_brute_force(priors, horizon):
    data = {"arm_priors": [[float(a), float(b)] for a, b in priors], "horizon": horizon}
    assert math.isclose(ail.optimal_reward(data), _brute_force(priors, horizon), rel_tol=1e-12)


# ------------------------------------------------------------------ solve, verify, score
@pytest.mark.parametrize("seed", range(10))
def test_solve_answers_verifies_and_never_beats_the_optimum(seed):
    data, truth, out = solved(seed)
    assert out["status"] == "ANSWER" and _ok(data, out["output"], out["certificate"])
    sc = ITEM.score(data, truth, out["output"])
    assert sc["category"] == "correct" and -1e-12 <= -sc["quality"] < 0.01
    assert len(json.dumps(out["output"])) < 256 * 1024


@pytest.mark.parametrize("arm", [ail.baseline, ail.knowledge_gradient, ail.bayes_lookahead2])
def test_arms_answer_in_the_scored_contract(arm):
    data, truth = dev(2)
    assert ITEM.score(data, truth, arm(data))["category"] == "correct"


def test_epistemic_term_beats_its_exact_ablation_on_dev():
    """The causal claim of this genome on dev: removing the epistemic term (bayes_lookahead2) costs reward on most
    dev instances. Held-out admission, not this test, decides the status."""
    wins = losses = 0
    total_c = total_a = 0.0
    for seed in range(10):
        data, truth, out = solved(seed)
        c = ITEM.score(data, truth, out["output"])["quality"]
        a = ITEM.score(data, truth, ail.bayes_lookahead2(data))["quality"]
        total_c, total_a = total_c + c, total_a + a
        wins += c > a + 1e-9
        losses += a > c + 1e-9
    assert (wins, losses) == (9, 1) and total_c > total_a


def test_epistemic_term_is_what_differs_from_the_competitor():
    """At horizon 2 from a symmetric Beta(1, 1) pair, -G of arm 0 with the epistemic term equals the ablation's value
    plus the information gain now and the expected best gain after either outcome."""
    priors, start = [(1.0, 1.0), (1.0, 1.0)], ((0, 0), (0, 0))
    lam, g = ail._lam(), ail._gain
    after_win = max(2 / 3 / lam + g(2.0, 1.0), 0.5 / lam + g(1.0, 1.0))
    after_loss = max(1 / 3 / lam + g(1.0, 2.0), 0.5 / lam + g(1.0, 1.0))
    expected = 0.5 / lam + g(1.0, 1.0) + 0.5 * after_win + 0.5 * after_loss
    assert ail._plan(priors, start, 5, 1.0)[1][0] == pytest.approx(expected, rel=1e-12)
    assert ail._plan(priors, start, 5, 0.0)[1][0] == pytest.approx(0.5 / lam + 0.5 * 2 / 3 / lam + 0.5 * 0.5 / lam)
    data, _ = dev(0)
    out = ITEM.solve(data, BUDGET)
    assert out["output"] != ail.bayes_lookahead2(data)


def test_two_digamma_implementations_agree():
    for a, b in [(1.0, 1.0), (2.0, 3.0), (7.0, 1.0), (0.5, 0.5)]:
        table, _ = ail._root_neg_efe({"arm_priors": [[a, b], [b, a]], "horizon": 1})
        lam = ail._lam()
        own = [m / lam + ail._gain(x, y) for x, y, m in ((a, b, a / (a + b)), (b, a, b / (a + b)))]
        assert table == pytest.approx(own, rel=1e-8)


# ------------------------------------------------------------------ refutation
def test_verifier_rejects_every_corruption():
    data, _, out = solved(1)
    policy, cert = ail.unpack(data, out["output"]["policy"]), out["certificate"]
    root = ((0, 0), (0, 0))
    some = next(k for k in policy if k != root)
    corrupt = []
    o = copy.deepcopy(out["output"]); o["expected_reward"] += 1e-3; corrupt.append((o, cert))
    for table in ({k: v for k, v in policy.items() if k != some}, {**policy, some: 7},
                  {**policy, ((9, 9), (9, 9)): 0}, {**policy, root: 1 - policy[root]}):
        corrupt.append(({**out["output"], "policy": ail.pack(table)}, cert))
    c = copy.deepcopy(cert); c["root_neg_efe"][0] += 1.0; corrupt.append((out["output"], c))
    c = copy.deepcopy(cert); c["lambda"] = 1.0; corrupt.append((out["output"], c))
    c = copy.deepcopy(cert); c["horizon"] = 3; corrupt.append((out["output"], c))
    c = copy.deepcopy(cert); c["expected_reward"] += 1.0; corrupt.append((out["output"], c))
    for output, certificate in corrupt:
        assert not _ok(data, output, certificate)


@pytest.mark.parametrize("bad", [None, [], {"policy": []}, {"policy": {}, "expected_reward": float("nan")},
                                 {"policy": {"a.b.c.d": 0}, "expected_reward": 1.0},
                                 {"policy": {}, "expected_reward": 10 ** 400},
                                 {"policy": {}, "expected_reward": 1.0, "extra": 1}])
def test_malformed_outputs_are_refuted_not_raised(bad):
    data, truth = dev(0)
    assert not all(ITEM.verify(data, bad, {}).values())
    assert ITEM.score(data, truth, bad)["category"] in ("wrong", "abstain")


@pytest.mark.parametrize("bad", [
    {}, {"arm_priors": [[1.0, 1.0]], "horizon": 5}, {"arm_priors": [[1.0, 1.0]] * 4, "horizon": 5},
    {"arm_priors": [[0.0, 1.0], [1.0, 1.0]], "horizon": 5}, {"arm_priors": [[1.0, 1.0], [1.0, 1.0]], "horizon": 0},
    {"arm_priors": [[1.0, 1.0], [1.0, 1.0]], "horizon": 5.0},
    {"arm_priors": [[1.0, 1.0]] * 3, "horizon": 40},                 # above the declared state budget
    {"arm_priors": [[1.0, 1.0], [1.0, 1.0]], "horizon": 5, "extra": 1}])
def test_invalid_input_raises_a_genome_error(bad):
    with pytest.raises(GenomeError):
        ITEM.solve(bad, BUDGET)


def test_abstains_with_no_partial_policy_when_the_budget_runs_out(monkeypatch):
    monkeypatch.setattr(ail._Clock, "check", lambda self: (_ for _ in ()).throw(TimeoutError()))
    out = ITEM.solve(dev(0)[0], BUDGET)
    assert out["status"] == "UNKNOWN" and out["output"] is None and out["missing"]


# ------------------------------------------------------------------ canonical path
def test_canonical_path_withholds_until_attached_and_creates_no_authority():
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view()
    data, truth = dev(2)
    request = {"problem_id": "active-inference-learning-dev", "operation": "active_infer_explore", "data": data,
               "geometry": {"latency_limit": 30}}
    assert reason(request, registry=registry)["abstention_state"] == "CAPABILITY_DEFICIT"
    registry.set_state(f"cognition.{FAMILY}", "ATTACHED")
    r = reason(request, registry=registry)
    assert r["abstention_state"] == "NONE" and r["proof_type"] == "genome_certificate"
    assert r["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED" and r["authority_created"] is False
    assert ITEM.score(data, truth, r["output"])["category"] == "correct"


# ------------------------------------------------------------------ the two claims are verified separately
@pytest.mark.parametrize("seed", [0, 2, 5])
def test_a_changed_downstream_action_with_an_honest_reward_is_refused_by_the_rule_check_only(seed):
    """Founder review of #437 (2026-12-15): verifying the root action is not verifying the rule. A policy that keeps
    the root action, changes one reachable later action and carries the honestly recomputed reward is a legal policy
    with a correct reward (claim 1 holds) but does not implement active inference (claim 2 fails)."""
    data, _, out = solved(seed)
    priors, horizon = ail._model(data)
    root, policy = tuple((0, 0) for _ in priors), ail.unpack(data, out["output"]["policy"])
    fixed = next(k for k in policy if k != root)
    alt = (policy[fixed] + 1) % len(priors)
    table, value = ail._expand(priors, horizon, lambda c, left: alt if c == fixed else ail._plan(priors, c, left, 1.0)[0],
                               ail._Clock(30))
    cert = {**out["certificate"], "expected_reward": value}
    checks = ITEM.verify(data, {"policy": ail.pack(table), "expected_reward": value}, cert)
    assert table[root] == policy[root]
    assert checks["policy_legal_and_complete"] and checks["expected_reward_recomputed"]
    assert checks["root_action_is_efe_argmin"]
    assert checks["policy_follows_declared_rule_everywhere"] is False


def test_competitor_policies_are_legal_but_do_not_follow_the_rule():
    data, _ = dev(0)
    checks = ITEM.verify(data, ail.bayes_lookahead2(data), {})
    assert checks["policy_legal_and_complete"] and not checks["policy_follows_declared_rule_everywhere"]


def test_a_swapped_action_at_an_exact_tie_is_refused_although_its_reward_is_unchanged():
    """1.0.1: CI's single-leaf corruption audit found 1.0.0 accepting a policy that picks the higher arm at a state
    where both arms tie exactly. The reward is unchanged, but the declared tie rule (lowest index) is broken."""
    data = {"arm_priors": [[1.0, 1.0], [1.0, 1.0]], "horizon": 6}
    res = ail.solve(data, {"latency_s": 30})
    assert all(ail.verify(data, res["output"], res["certificate"]).values())
    assert res["output"]["policy"]["0.0"][0] == "0"         # symmetric priors: an exact tie, resolved to arm 0
    tree, value = ail._expand(ail._model(data)[0], 6,
                            lambda counts, left: 1 if counts == ((0, 0), (0, 0)) else ail._plan(
                                ail._model(data)[0], counts, left, 1.0)[0], ail._Clock(30))
    forged = {"policy": ail.pack(tree), "expected_reward": value}
    assert abs(value - res["output"]["expected_reward"]) <= 1e-9     # same reward: only the tie rule refutes it
    checks = ail.verify(data, forged, dict(res["certificate"], root_action=1))
    assert checks["policy_legal_and_complete"] and checks["expected_reward_recomputed"]
    assert not checks["policy_follows_declared_rule_everywhere"]


# ------------------------------------------------------------------ the packed policy (1.1.0)
@pytest.mark.parametrize("arms,horizon", [(2, 7), (3, 5)])
def test_a_packed_policy_says_the_same_as_the_table_it_came_from(arms, horizon):
    priors = [(1.0, 1.0), (2.0, 1.0), (1.0, 2.0)][:arms]
    data = {"arm_priors": [list(p) for p in priors], "horizon": horizon}
    table, value = ail._expand(priors, horizon, lambda c, left: ail._plan(priors, c, left, 1.0)[0], ail._Clock(30))
    packed = ail.pack(table)
    assert ail.unpack(data, packed) == table and ail._enumerate(data, packed)[:2] == (pytest.approx(value), [])
    for counts, arm in table.items():                                # what the declared order says, read by hand
        (s, f), row = counts[-1], packed[".".join(str(c) for pair in counts[:-1] for c in pair)]
        order = [(a, n - a) for n in range(horizon) for a in range(n + 1)]
        assert row[order.index((s, f))] == str(arm)


def test_only_one_spelling_of_a_policy_is_accepted():
    data, _, out = solved(1)
    policy = out["output"]["policy"]
    key, row = next((k, r) for k, r in policy.items() if k == "1.0")
    others = [{**policy, "1.0": row + "-"}, {**policy, "1.0": row + "2"}, {**policy, "1.0": ""},
              {**policy, "1.0": list(row)}, {**policy, "9.9": "-"}, {**policy, "9.9": "---0"}]
    for spelling in ("\uff11.0", "\u00b9.0", "01.0", "1.0 ", "+1.0", "1.0.0", "1", "100.0"):     # the first two are digits
        others.append({**{k: r for k, r in policy.items() if k != key}, spelling: row})
    for other in others:
        checks = ITEM.verify(data, {**out["output"], "policy": other}, out["certificate"])
        assert checks["policy_legal_and_complete"] is False


@pytest.mark.parametrize("family,arms,horizon", [
    (family, *size) for family in ("bandit_exact_dp", FAMILY) for size in ((2, 38), (3, 17))])
def test_the_largest_accepted_sizes_reach_the_caller_checked(family, arms, horizon):
    """1.0.x wrote one key per state: from about 32 pulls of two arms the answer was larger than a solver may return,
    so a request inside the declared bounds ended without an answer."""
    from greg.cognition.cortex import reason, registry_view
    from greg.cognition.genomes import library
    item = library.executables()[family]
    data = {"arm_priors": [[0.5, 0.5]] * arms, "horizon": horizon}
    with pytest.raises(GenomeError):
        item.solve({**data, "horizon": horizon + 1}, BUDGET)          # nothing larger is accepted
    registry = registry_view()
    registry.set_state(f"cognition.{family}", "ATTACHED")
    r = reason({"problem_id": "largest", "operation": item.genome.operation, "data": data,
                "geometry": {"latency_limit": 30}}, registry=registry)
    assert r["abstention_state"] == "NONE", r["missing_information"]
    assert r["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED"
    total, problems, _ = ail._enumerate(data, r["output"]["policy"])
    assert not problems and total == pytest.approx(r["output"]["expected_reward"])
