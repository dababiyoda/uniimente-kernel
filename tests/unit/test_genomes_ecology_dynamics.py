"""collective_ecology_dynamics: niches, diversity, succession, invasion and extinction among solver strategies.

Correctness on small hand-checked cases, the independent verifier refuting distinct corruptions, abstention,
deterministic seeded instances, non-anticipation of every arm, and the canonical path through
``greg.cognition.cortex.reason`` with the family attached in an evaluation-only registry view. Development seeds 0-9
only.
"""
from __future__ import annotations

import copy
import json

import pytest

from greg.cognition import catalog
from greg.cognition.genomes import ecology_dynamics as ed
from greg.cognition.genomes import library
from greg.cognition.genomes.contract import GenomeError, IntelligenceGenome

ITEM = ed.INTELLIGENCES[0]
FAMILY = "collective_ecology_dynamics"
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


def _tiny(rounds=60, tape_row="10"):
    """Two strategies, one niche; strategy 0 always succeeds and strategy 1 never does."""
    return {"strategies": [{"name": "a", "arrives": 0}, {"name": "b", "arrives": 0}], "niches": 1,
            "task_contexts": [0] * rounds, "warmup_history": [], "outcome_tape": [tape_row] * rounds, "rng_seed": 7}


# ------------------------------------------------------------------ genome contract and registration
def test_genome_validates_with_declared_identity():
    g = ITEM.genome
    assert isinstance(g, IntelligenceGenome) and g.validate() is g
    assert (g.family, g.layer, g.operation, g.epistemic_class, g.evidence_type, g.dependency) == (
        FAMILY, 2, "allocate_by_niche_ecology", "strategic", "collective_trace", None)
    assert g.buildability == "BUILDABLE_NOW" and g.standalone_decision and g.version == "1.0.0"
    assert g.authority_ceiling == g.consequence_limit == "read_only"
    assert any("L2.ecological" in x for x in g.lineage) and any("MIND-COVERAGE-2026-10-21" in x for x in g.lineage)
    assert g.known_failure_modes and g.counterindications and g.abstention_conditions
    assert g.baseline and "sliding-window UCB" in g.competitor and ITEM.competitor is ed.sliding_window_ucb
    assert ITEM.baseline is ed.fixed_portfolio and ITEM.subregion is not None and ITEM.competitor_deployable
    assert "seeds 0-9 dev" in g.benchmark_suite and ITEM.instance_key is None


def test_registered_in_the_one_catalog_withheld_and_without_input_overlap_with_ecology_bidding():
    genomes = library.executables()
    assert genomes[FAMILY] is ITEM
    assert catalog.FAMILIES[FAMILY] == (2, ("allocate_by_niche_ecology",), ("strategic",), "genome_certificate", None)
    assert catalog.initial_state(f"cognition.{FAMILY}") == "VERIFIED"       # registered, never auto-attached
    bidding = genomes["collective_ecology_bidding"].genome.required_inputs
    assert not set(bidding) <= set(ITEM.genome.required_inputs)
    data, _ = dev(0)
    assert not set(bidding) <= set(data)                      # a request for one never fits the other by inputs


def test_module_imports_no_heavy_package_at_top_level():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(ed))
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name.split(".")[0] for n in top for a in n.names} | {
        n.module.split(".")[0] for n in top if isinstance(n, ast.ImportFrom) and n.module}
    assert not names & {"numpy", "scipy", "networkx", "ortools", "z3"}


def test_instances_are_deterministic_and_cover_every_regime():
    seen = set()
    for seed in range(10):
        a, ta = ITEM.instance(seed)
        b, tb = ITEM.instance(seed)
        assert a == b and ta == tb
        seen.add(ta["regime"])
        assert ITEM.subregion(a).split("/")[0] in ("arrivals", "fixed_pool")
        assert len(json.dumps(a, allow_nan=False)) < 64 * 1024
        if ta["regime"] == "invasion":
            assert any(s["arrives"] > 0 for s in a["strategies"])
        if ta["regime"] == "collapse":
            assert ta["change_round"] is not None and ta["p_after"] != ta["p"]
    assert seen == set(ed.ED_REGIMES)


# ------------------------------------------------------------------ correctness on small known cases
def test_selection_concentrates_on_the_strategy_that_succeeds_and_losers_go_extinct():
    data = _tiny(rounds=120, tape_row="100")
    data["strategies"].append({"name": "c", "arrives": 0})
    data["warmup_history"] = [[1, 0, 0, 6], [2, 0, 0, 6]]      # enough evidence against the losers
    out = ITEM.solve(data, {})
    assert out["status"] == "ANSWER" and _ok(data, out["output"], out["certificate"])
    choices = out["output"]["choices"]
    assert choices[-40:].count(0) == 40
    assert out["output"]["realised_successes"] == choices.count(0)
    cert = out["certificate"]
    assert {m for _, _, m in cert["extinctions"]} == {1, 2}
    assert cert["final_shares"]["0"][1] == cert["final_shares"]["0"][2] == 0 and cert["final_shares"]["0"][0] == 1.0
    assert cert["globally_extinct"] == [1, 2]


def test_two_living_strategies_never_go_extinct_the_floor_equals_the_threshold():
    """A declared property, recorded as a failure mode: immigration gives each of two living strategies at least
    ED_MU / 2 = ED_EXTINCT, so a pair coexists (the loser keeps costing about 1% of the rounds)."""
    assert ed.ED_MU / 2 == ed.ED_EXTINCT
    data = _tiny(rounds=200)
    data["warmup_history"] = [[1, 0, 0, 10]]
    out = ITEM.solve(data, {})
    assert out["certificate"]["extinctions"] == [] and out["certificate"]["final_shares"]["0"][1] > 0
    assert any("two living strategies" in m for m in ITEM.genome.known_failure_modes)


def test_the_last_living_strategy_never_goes_extinct():
    data = _tiny(rounds=120, tape_row="00")                    # both always fail
    out = ITEM.solve(data, {})
    final = out["certificate"]["final_shares"]["0"]
    assert sum(1 for v in final if v > 0) >= 1 and _ok(data, out["output"], out["certificate"])


def test_an_invading_strategy_takes_over_when_it_is_better():
    rounds = 200
    data = {"strategies": [{"name": "old", "arrives": 0}, {"name": "weak", "arrives": 0},
                           {"name": "new", "arrives": 80}], "niches": 1, "task_contexts": [0] * rounds,
            "warmup_history": [[0, 0, 3, 6], [1, 0, 0, 4]],
            "outcome_tape": ["".join("1" if (t + m) % 2 == 0 else "0" for m in range(2)) + "1" for t in range(rounds)],
            "rng_seed": 3}
    out = ITEM.solve(data, {})
    assert out["certificate"]["invasions"] == [[80, 2]]
    assert out["output"]["choices"][:80].count(2) == 0                     # never before arrival
    assert out["output"]["choices"][-40:].count(2) >= 36
    assert _ok(data, out["output"], out["certificate"])


def test_a_new_niche_is_colonised_from_the_regional_pool():
    """Succession: niche 1 opens late; strategy 0 is fit everywhere so it starts the new niche ahead."""
    rounds = 100
    data = {"strategies": [{"name": "good", "arrives": 0}, {"name": "bad", "arrives": 0}], "niches": 2,
            "task_contexts": [0] * 80 + [1] * 20, "warmup_history": [[0, 0, 5, 5], [1, 0, 0, 5]],
            "outcome_tape": ["10"] * rounds, "rng_seed": 11}
    out = ITEM.solve(data, {})
    assert out["output"]["choices"][80:].count(0) >= 19
    assert set(out["certificate"]["final_shares"]) == {"0", "1"} and _ok(data, out["output"], out["certificate"])


def test_fixed_portfolio_and_sliding_window_ucb_on_the_tiny_case():
    data = _tiny(rounds=50)
    assert ed.fixed_portfolio(data)["choices"] == [0] * 50     # no warm-up: lowest index wins the tie
    sw = ed.sliding_window_ucb(data)
    assert sw["choices"][:2] == [0, 1] and sw["choices"][-10:].count(0) >= 8
    for arm in (ed.discounted_ucb, ed.discounted_thompson):
        out = arm(data)
        assert len(out["choices"]) == 50 and out["realised_successes"] == out["choices"].count(0)


@pytest.mark.parametrize("seed", range(10))
def test_solve_answers_verifies_and_scores_on_dev_seeds(seed):
    data, truth, out = solved(seed)
    assert out["status"] == "ANSWER" and _ok(data, out["output"], out["certificate"])
    s = ITEM.score(data, truth, out["output"])
    assert s["category"] == "correct" and 0.0 < s["quality"] <= 1.0
    for arm in (ITEM.baseline, ITEM.competitor, ed.discounted_ucb, ed.discounted_thompson):
        a = ITEM.score(data, truth, arm(data))
        assert a["category"] == "correct" and 0.0 < a["quality"] <= 1.0


def test_score_marks_an_unarrived_or_short_choice_list_wrong():
    data, truth, out = solved(1)
    late = next(m for m, s in enumerate(data["strategies"]) if s["arrives"] > 0)
    bad = copy.deepcopy(out["output"])
    bad["choices"][0] = late
    assert ITEM.score(data, truth, bad)["category"] == "wrong"
    assert ITEM.score(data, truth, {"choices": [0], "realised_successes": 0})["category"] == "wrong"
    assert ITEM.score(data, truth, None)["category"] == "abstain"


# ------------------------------------------------------------------ non-anticipation of every arm
@pytest.mark.parametrize("arm", ["candidate", "baseline", "competitor", "ducb", "dts"])
def test_no_arm_reads_a_later_niche_or_an_unrevealed_outcome(arm):
    fn = {"candidate": lambda d: ITEM.solve(d, {})["output"], "baseline": ed.fixed_portfolio,
          "competitor": ed.sliding_window_ucb, "ducb": ed.discounted_ucb, "dts": ed.discounted_thompson}[arm]
    data, _ = dev(2)
    before = fn(copy.deepcopy(data))["choices"]
    cut = len(data["task_contexts"]) // 2
    later = copy.deepcopy(data)
    for t in range(cut, len(later["task_contexts"])):
        later["task_contexts"][t] = (later["task_contexts"][t] + 1) % later["niches"]
        later["outcome_tape"][t] = "".join("1" if ch == "0" else "0" for ch in later["outcome_tape"][t])
    assert fn(later)["choices"][:cut] == before[:cut]
    unseen = copy.deepcopy(data)                               # flip every outcome no arm ever read
    for t, m in enumerate(before):
        row = list(unseen["outcome_tape"][t])
        for j in range(len(row)):
            if j != m:
                row[j] = "1" if row[j] == "0" else "0"
        unseen["outcome_tape"][t] = "".join(row)
    assert fn(unseen)["choices"] == before


# ------------------------------------------------------------------ independent verifier
def _corruptions(data, out):
    o, c = out["output"], out["certificate"]
    k = len(data["strategies"])
    cases = {}
    x = copy.deepcopy(o)
    x["realised_successes"] += 1
    cases["successes_inflated"] = (x, c)
    x = copy.deepcopy(o)
    t = next(t for t, m in enumerate(x["choices"]) if data["outcome_tape"][t][m] == "0")
    x["choices"][t] = next(j for j in range(k) if data["outcome_tape"][t][j] == "1"
                           and data["strategies"][j]["arrives"] <= t) if any(
        data["outcome_tape"][t][j] == "1" and data["strategies"][j]["arrives"] <= t for j in range(k)) else (
        x["choices"][t] + 1) % k
    cases["choice_swapped_without_recount"] = (x, c)
    x = copy.deepcopy(o)
    x["choices"] = x["choices"][:-1]
    cases["choice_dropped"] = (x, c)
    x = copy.deepcopy(o)
    x["choices"][0] = k
    cases["unknown_strategy"] = (x, c)
    y = copy.deepcopy(c)
    first = next(iter(y["final_shares"]))
    y["final_shares"][first] = [v * 2 for v in y["final_shares"][first]]
    cases["shares_not_a_distribution"] = (o, y)
    y = copy.deepcopy(c)
    y["final_shares"].pop(first)
    cases["visited_niche_missing"] = (o, y)
    y = copy.deepcopy(c)
    t, m = 5, o["choices"][5]
    y["extinctions"] = [[t - 1, data["task_contexts"][5], m]] + y["extinctions"]
    cases["choice_after_claimed_extinction"] = (o, y)
    y = copy.deepcopy(c)
    y["migrations"] = [[3, data["task_contexts"][3], 0]] + y["migrations"]
    cases["migration_without_extinction"] = (o, y)
    y = copy.deepcopy(c)
    y["extinctions"] = "none"
    cases["log_malformed"] = (o, y)
    return cases


@pytest.mark.parametrize("seed", (0, 2, 4, 6))
def test_verifier_refutes_every_corruption(seed):
    data, _, out = solved(seed)
    cases = _corruptions(data, out)
    assert len(cases) >= 9
    for name, (o, c) in cases.items():
        assert not _ok(data, o, c), name


def test_verifier_refutes_a_late_strategy_chosen_before_it_arrives():
    data, _, out = solved(1)
    late = next(m for m, s in enumerate(data["strategies"]) if s["arrives"] > 0)
    o = copy.deepcopy(out["output"])
    o["choices"][0] = late
    o["realised_successes"] = sum(1 for t, m in enumerate(o["choices"]) if data["outcome_tape"][t][m] == "1")
    assert not ITEM.verify(data, o, out["certificate"])["choices_available"]


@pytest.mark.parametrize("seed", [0, 5, 8])
def test_verifier_refutes_a_choice_the_mechanism_did_not_draw_even_when_the_tape_scores_it_the_same(seed):
    data, _, out = solved(seed)
    o = copy.deepcopy(out["output"])
    t = next(t for t in range(len(o["choices"]))
             if any(m != o["choices"][t] and data["strategies"][m]["arrives"] <= t
                    and data["outcome_tape"][t][m] == data["outcome_tape"][t][o["choices"][t]]
                    and (data["task_contexts"][t], m) not in {(c, j) for _, c, j in out["certificate"]["extinctions"]}
                    for m in range(len(data["strategies"]))))
    o["choices"][t] = next(m for m in range(len(data["strategies"]))
                           if m != o["choices"][t] and data["strategies"][m]["arrives"] <= t
                           and data["outcome_tape"][t][m] == data["outcome_tape"][t][o["choices"][t]])
    checks = ITEM.verify(data, o, out["certificate"])
    assert checks["successes_recomputed"] and checks["choices_available"]
    assert not checks["choices_replayed"] and not all(checks.values())
    assert ITEM.verify(data, out["output"], out["certificate"])["choices_replayed"]


def test_malformed_outputs_are_refuted_not_raised():
    data, _, out = solved(3)
    for bad in (None, [], {}, {"choices": "x", "realised_successes": 0}, {"choices": [0.5], "realised_successes": 0}):
        assert not _ok(data, bad, out["certificate"])
    assert not _ok(data, out["output"], None)


# ------------------------------------------------------------------ abstention and refusal
def test_one_strategy_abstains_and_oversized_work_is_unknown(monkeypatch):
    data = _tiny(rounds=10, tape_row="1")
    data["strategies"] = [{"name": "only", "arrives": 0}]
    out = ITEM.solve(data, {})
    assert out["status"] == "ABSTAIN" and out["output"] is None and out["missing"]
    monkeypatch.setattr(ed, "ED_MAX_WORK", 10)
    out = ITEM.solve(_tiny(rounds=60), {})
    assert out["status"] == "UNKNOWN" and out["missing"]


@pytest.mark.parametrize("bad", [
    {"strategies": [], "niches": 1, "task_contexts": [0], "warmup_history": [], "outcome_tape": ["1"], "rng_seed": 1},
    {"strategies": [{"name": "a", "arrives": 1}], "niches": 1, "task_contexts": [0, 0], "warmup_history": [],
     "outcome_tape": ["1", "1"], "rng_seed": 1},
    {"strategies": [{"name": "a", "arrives": 0}], "niches": 1, "task_contexts": [1], "warmup_history": [],
     "outcome_tape": ["1"], "rng_seed": 1},
    {"strategies": [{"name": "a", "arrives": 0}], "niches": 1, "task_contexts": [0], "warmup_history": [[0, 0, 3, 2]],
     "outcome_tape": ["1"], "rng_seed": 1},
    {"strategies": [{"name": "a", "arrives": 0}], "niches": 1, "task_contexts": [0], "warmup_history": [],
     "outcome_tape": ["12"], "rng_seed": 1},
])
def test_invalid_input_raises_a_genome_error(bad):
    with pytest.raises(GenomeError):
        ITEM.solve(bad, {})


# ------------------------------------------------------------------ canonical path
def test_canonical_path_withholds_until_attached_and_creates_no_authority():
    from greg.cognition.cortex import reason, registry_view
    registry = registry_view()
    data, truth = dev(0)
    request = {"problem_id": "ecology-dynamics-dev", "operation": "allocate_by_niche_ecology", "data": data,
               "geometry": {"latency_limit": 30}}
    assert reason(request, registry=registry)["abstention_state"] == "CAPABILITY_DEFICIT"
    registry.set_state(f"cognition.{FAMILY}", "ATTACHED")
    r = reason(request, registry=registry)
    assert r["abstention_state"] == "NONE" and r["proof_type"] == "genome_certificate"
    assert r["proof_artifact"]["evidence_type"] == "collective_trace"
    assert r["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED" and r["authority_created"] is False
    assert ITEM.score(data, truth, r["output"])["category"] == "correct"
