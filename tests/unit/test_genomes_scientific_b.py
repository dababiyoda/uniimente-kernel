"""Unit tests for Wave 2 Slice C Scientific Organs #24-#28.

Uses development seeds 0..9 only (never held-out seeds).
"""
from __future__ import annotations

import ast
import copy
import itertools
import json
import math
import pathlib
import sys

import pytest

from greg.cognition import (
    ergodic_submodular,
    experimental_stopping,
    program_analysis,
    social_choice_shapley,
    spectral_kalman,
)
from greg.cognition.contracts import retained_data, strict_data
from greg.cognition.genomes import (
    ergodic_submodular as g_erg,
    experimental_stopping as g_exp,
    program_analysis as g_prog,
    social_choice_shapley as g_soc,
    spectral_kalman as g_spec,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
HEAVY_PACKAGES = {"numpy", "scipy", "sympy", "networkx", "ortools", "z3", "brotli", "hypothesis"}
BANNED_GRADING = (
    "effective" + "_graduations",
    "organ" + "_stages",
    "graduation" + "_report",
    "autonomy" + ".graduated",
)
BANNED_ROUTING = "evolution" + "_routing"

MODULES = [
    ("spectral_kalman", spectral_kalman, g_spec, "solver.spectral.fft_haar_particle", "analyze_spectral_latent", 3, "prediction", "simulation", "scipy"),
    ("ergodic_submodular", ergodic_submodular, g_erg, "solver.decision.ergodic_cvar_submodular", "optimize_ergodic_submodular", 3, "optimization", "optimality_certificate", "scipy"),
    ("program_analysis", program_analysis, g_prog, "solver.verification.ast_taint_metamorphic", "analyze_program_safety", 3, "deductive", "feasibility_witness", None),
    ("social_choice_shapley", social_choice_shapley, g_soc, "solver.social.condorcet_shapley_drf", "aggregate_social_shapley_drf", 3, "strategic", "exact_calculation", None),
    ("experimental_stopping", experimental_stopping, g_exp, "solver.experiment.boed_sprt_stopping", "design_experimental_stopping", 3, "strategic", "decision_analysis", "scipy"),
]


def _leaf_mutants(value, path=()):
    """Mirror test_genomes_library.py single-leaf corruption sweep."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _leaf_mutants(v, path + (k,))
    elif isinstance(value, list):
        if value and all(not isinstance(v, (dict, list)) for v in value):
            yield path, value[:-1]
        for i, v in enumerate(value[:3]):
            yield from _leaf_mutants(v, path + (i,))
    elif type(value) is bool:
        yield path, not value
    elif isinstance(value, (int, float)):
        yield path, value * 1.37 + 1 if isinstance(value, float) else value + 1
    elif isinstance(value, str):
        yield path, value + "_x"


# ------------------------------------------------------------------ Shared contracts & static hygiene
@pytest.mark.parametrize(
    "family,core_mod,wrap_mod,intel_id,op,layer,epistemic,ev_type,dep",
    MODULES,
)
def test_genome_contract_and_metadata(family, core_mod, wrap_mod, intel_id, op, layer, epistemic, ev_type, dep):
    assert len(wrap_mod.INTELLIGENCES) == 1
    item = wrap_mod.INTELLIGENCES[0]
    g = item.genome.validate()
    assert g.family == family
    assert g.intelligence_id == intel_id
    assert g.operation == op
    assert g.layer == layer
    assert g.epistemic_class == epistemic
    assert g.evidence_type == ev_type
    assert g.dependency == dep
    assert g.authority_ceiling == "read_only"
    assert g.consequence_limit == "read_only"
    assert item.competitor_deployable is True
    assert item.instance_key is None
    assert g.required_inputs


@pytest.mark.parametrize("family", [m[0] for m in MODULES])
def test_zero_heavy_top_level_imports_and_no_banned_tokens(family):
    for rel in (f"greg/cognition/{family}.py", f"greg/cognition/genomes/{family}.py"):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        tree = ast.parse(src)
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = {a.name.split(".")[0] for n in top for a in n.names} | {
            n.module.split(".")[0] for n in top if isinstance(n, ast.ImportFrom) and n.module
        }
        assert not (names & HEAVY_PACKAGES), (rel, names & HEAVY_PACKAGES)
        for tok in (*BANNED_GRADING, BANNED_ROUTING):
            assert tok not in src, (rel, tok)


def test_program_analysis_has_no_forbidden_imports_or_bare_eval_exec():
    src = (REPO_ROOT / "greg/cognition/program_analysis.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                assert a.name.split(".")[0] not in {"os", "subprocess", "socket", "shutil", "sys"}
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in {"os", "subprocess", "socket", "shutil", "sys"}
        elif isinstance(node, ast.Name):
            assert node.id not in {"ev" + "al", "ex" + "ec"}


@pytest.mark.parametrize("family,core_mod,wrap_mod", [(m[0], m[1], m[2]) for m in MODULES])
def test_dev_seeds_determinism_strict_json_size_and_leaf_refutation(family, core_mod, wrap_mod):
    item = wrap_mod.INTELLIGENCES[0]
    for seed in range(10):
        data, truth = item.instance(seed)
        out1 = item.solve(data, {"latency_s": 5.0, "compute": 100000})
        out2 = item.solve(data, {"latency_s": 5.0, "compute": 100000})
        assert out1["status"] == "ANSWER", (family, seed, out1["missing"])
        assert json.dumps(out1, sort_keys=True, allow_nan=False) == json.dumps(out2, sort_keys=True, allow_nan=False)

        payload_bytes = len(json.dumps(out1, separators=(",", ":"), allow_nan=False).encode("utf-8"))
        assert payload_bytes < 256 * 1024, (family, seed, payload_bytes)
        strict_data(out1)
        retained_data(out1["certificate"])
        assert out1["certificate"].get("authority_created") is False

        checks = item.verify(data, out1["output"], out1["certificate"])
        assert checks and all(checks.values()), (family, seed, checks)
        assert item.score(data, truth, out1["output"])["category"] == "correct", (family, seed)

        # Single-leaf corruption sweep on every dev seed (covers every mode of every organ!).
        survivors = []
        for path, value in _leaf_mutants(out1["output"]):
            if not path:
                continue
            forged = copy.deepcopy(out1["output"])
            target = forged
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] = value
            try:
                accepted = all(item.verify(data, forged, out1["certificate"]).values())
            except Exception:
                accepted = "raised"
            if accepted:
                survivors.append((seed, path, accepted))
        assert not survivors, (family, survivors[:10])


# ------------------------------------------------------------------ Mocked optional dependency abstention
def test_mocked_import_error_abstains_cleanly(monkeypatch):
    monkeypatch.setitem(sys.modules, "scipy", None)
    monkeypatch.setitem(sys.modules, "scipy.signal", None)
    monkeypatch.setitem(sys.modules, "scipy.fft", None)
    monkeypatch.setitem(sys.modules, "scipy.optimize", None)
    monkeypatch.setitem(sys.modules, "scipy.special", None)
    monkeypatch.setitem(sys.modules, "hypothesis", None)

    r24 = spectral_kalman.spectral_coherence([math.sin(i * 0.5) for i in range(32)], [math.cos(i * 0.5) for i in range(32)])
    assert r24["status"] == "ABSTAIN" and r24["abstention_state"] == "DEPENDENCY_UNAVAILABLE"

    r24_pf = spectral_kalman.particle_filter_sir([0.1, 0.2, 0.3], n_particles=32)
    assert r24_pf["status"] == "ABSTAIN" and r24_pf["abstention_state"] == "DEPENDENCY_UNAVAILABLE"

    r25_k = ergodic_submodular.ergodic_kelly_size([-0.2, 0.4], [0.5, 0.5])
    assert r25_k["status"] == "ABSTAIN" and r25_k["abstention_state"] == "DEPENDENCY_UNAVAILABLE"

    r25_c = ergodic_submodular.cvar_lp_optimize([[0.1, 0.0], [-0.1, 0.05], [0.02, 0.03]])
    assert r25_c["status"] == "ABSTAIN" and r25_c["abstention_state"] == "DEPENDENCY_UNAVAILABLE"

    r26_h = program_analysis.metamorphic_fuzz(
        lambda x: abs(x), input_spec=[{"type": "int"}], relations=["non_negative"], engine="hypothesis"
    )
    assert r26_h["status"] == "ABSTAIN" and r26_h["abstention_state"] == "DEPENDENCY_UNAVAILABLE"

    r28_b = experimental_stopping.boed_next_experiment(
        [0.5, 0.5], [{"id": "a", "cost": 1.0, "likelihoods": [[0.8, 0.2], [0.2, 0.8]]}]
    )
    assert r28_b["status"] == "ABSTAIN" and r28_b["abstention_state"] == "DEPENDENCY_UNAVAILABLE"

    r28_s = experimental_stopping.wald_sprt([1, 1, 0], 0.3, 0.7)
    assert r28_s["status"] == "ABSTAIN" and r28_s["abstention_state"] == "DEPENDENCY_UNAVAILABLE"

    r28_g = experimental_stopping.gittins_index_bernoulli([[1.0, 1.0]])
    assert r28_g["status"] == "ABSTAIN" and r28_g["abstention_state"] == "DEPENDENCY_UNAVAILABLE"


# ------------------------------------------------------------------ #24 Spectral & Kalman correctness
def test_spectral_kalman_math_correctness():
    n, fs, freq, lag = 64, 16.0, 2.0, 2
    x = [math.sin(2.0 * math.pi * freq * t / fs) for t in range(n)]
    y = [math.sin(2.0 * math.pi * freq * (t - lag) / fs) for t in range(n)]
    coh = spectral_kalman.spectral_coherence(x, y, fs=fs, nperseg=32)
    assert coh["status"] == "ANSWER"
    assert math.isclose(coh["output"]["peak_freq_hz"], freq, abs_tol=1e-6)
    assert coh["output"]["peak_coherence"] > 0.99
    assert math.isclose(coh["output"]["phase_lag_samples"], float(lag), abs_tol=0.1)
    assert all(spectral_kalman.verify_spectral_coherence({"x": x, "y": y, "fs": fs, "nperseg": 32}, coh["output"], coh["certificate"]).values())

    # Haar exact reconstruction & Parseval conservation
    sig = [1.0, 3.0, -2.0, 5.0, 0.5, -1.5, 4.0, 2.0]
    hw = spectral_kalman.haar_wavelet(sig)
    assert hw["status"] == "ANSWER"
    assert hw["output"]["max_recon_error"] <= 1e-12
    assert hw["output"]["parseval_error"] <= 1e-12
    assert spectral_kalman.haar_wavelet([1.0, 2.0, 3.0])["status"] == "ABSTAIN"

    # Singular innovation covariance abstains cleanly
    sing = spectral_kalman.kalman_filter_nd([[1.0]], [[1.0]], [[0.0]], [[0.0]], [[1.0]], [0.0], [[0.0]])
    assert sing["status"] == "ABSTAIN"

    # Particle filter bounds & deterministic replay
    pf = spectral_kalman.particle_filter_sir([0.5, 0.8, 0.4, -0.2, 0.3], n_particles=128, seed=7)
    assert pf["status"] == "ANSWER"
    assert pf["output"]["final_p05"] <= pf["output"]["final_p50"] <= pf["output"]["final_p95"]
    assert 1.0 <= pf["output"]["min_ess"] <= pf["output"]["mean_ess"] <= 128.0


# ------------------------------------------------------------------ #25 Ergodic, CVaR & Submodular correctness
def test_ergodic_cvar_submodular_math_correctness():
    # Positive ensemble EV (+0.185) with ruin outcome (-1.0) MUST be rejected!
    ruin = ergodic_submodular.ergodic_kelly_size([-1.0, 0.25], [0.05, 0.95])
    assert ruin["status"] == "ANSWER"
    assert ruin["output"]["ensemble_ev"] > 0.0
    assert ruin["output"]["reject_ruin"] is True
    assert ruin["output"]["f_star"] == 0.0
    assert ruin["output"]["f_recommended"] == 0.0

    # Safe positive-EV coin flip: p=0.6 win +1, p=0.4 lose -0.5 -> analytical f* = 0.6/0.5 - 0.4/1.0 = 0.8!
    safe = ergodic_submodular.ergodic_kelly_size([-0.5, 1.0], [0.4, 0.6], fraction=0.5, max_leverage=1.0)
    assert safe["status"] == "ANSWER"
    assert safe["output"]["reject_ruin"] is False
    assert math.isclose(safe["output"]["f_star"], 0.8, abs_tol=1e-6)
    assert math.isclose(safe["output"]["f_recommended"], 0.4, abs_tol=1e-6)

    # CVaR LP dual optimality gap <= 1e-6
    rets = [[-0.4, 0.01], [-0.3, 0.02], [0.1, 0.01], [0.15, 0.02], [0.2, 0.015], [0.05, 0.01]]
    cv = ergodic_submodular.cvar_lp_optimize(rets, alpha=0.8)
    assert cv["status"] == "ANSWER"
    assert cv["output"]["duality_gap"] <= 1e-6
    # Safe asset (col 1) should dominate minimum-CVaR portfolio.
    assert cv["output"]["weights"][1] > 0.9
    infeas = ergodic_submodular.cvar_lp_optimize(rets, alpha=0.8, min_expected_return=10.0)
    assert infeas["status"] == "ABSTAIN"

    # Submodular lazy-greedy matches optimal and proves ratio >= 1 - 1/e
    sets = [["a", "b", "c"], ["c", "d"], ["e", "f", "g"], ["a", "d", "g"], ["b", "e"]]
    sub = ergodic_submodular.submodular_lazy_greedy(sets, 2)
    assert sub["status"] == "ANSWER"
    assert sub["output"]["certified_ratio"] >= 1.0 - 1.0 / math.e - 1e-9
    brute_opt = max(len(set(sets[i]) | set(sets[j])) for i, j in itertools.combinations(range(len(sets)), 2))
    assert sub["output"]["coverage_value"] >= (1.0 - 1.0 / math.e) * brute_opt
    assert sub["output"]["coverage_value"] == brute_opt


# ------------------------------------------------------------------ #26 Program Analysis & Metamorphic Fuzzer
def test_program_analysis_static_and_metamorphic_gate():
    clean = "def f(a, b):\n    if b == 0:\n        return a\n    return a / b\n"
    res_clean = program_analysis.analyze_source(clean)
    assert res_clean["status"] == "ANSWER" and res_clean["output"]["safe"] is True

    bad_alias = "import os as _o\ndef run(cmd):\n    return _o.system(cmd)\n"
    res_alias = program_analysis.analyze_source(bad_alias)
    assert res_alias["output"]["safe"] is False
    assert res_alias["output"]["forbidden_count"] >= 2
    assert res_alias["output"]["taint_count"] >= 1

    bad_div = "def div(x, y):\n    return x / y\n"
    assert program_analysis.analyze_source(bad_div)["output"]["division_risk_count"] == 1

    bad_mut = "def a(n):\n    return b(n)\ndef b(n):\n    return a(n)\n"
    assert program_analysis.analyze_source(bad_mut)["output"]["recursion_count"] == 2

    bad_loop = "def loop():\n    while True:\n        pass\n"
    assert program_analysis.analyze_source(bad_loop)["output"]["unbounded_loop_count"] == 1

    # SyntaxError abstains cleanly
    assert program_analysis.analyze_source("def broken(:")["status"] == "ABSTAIN"

    # Metamorphic fuzzer catches & shrinks violating counterexample deterministically
    def buggy_add(x, y):
        return x + y if x < 10 else x - y

    fz = program_analysis.metamorphic_fuzz(
        buggy_add,
        input_spec=[{"type": "int", "low": 0, "high": 30}, {"type": "int", "low": 0, "high": 30}],
        relations=["symmetry"],
        seed=3,
        trials=100,
        shrink_steps=50,
    )
    assert fz["passed"] is False and fz["violations"] == 1
    assert fz["counterexample"] is not None
    cx, cy = fz["counterexample"]
    assert buggy_add(cx, cy) != buggy_add(cy, cx)
    # Shrunk to small boundary (x=10 or y=10)
    assert max(abs(cx), abs(cy)) <= 10

    # Optional hypothesis engine works when installed
    fh = program_analysis.metamorphic_fuzz(
        lambda xs: sum(xs),
        input_spec=[{"type": "list_int", "min_len": 1, "max_len": 6}],
        relations=["permutation_invariance"],
        seed=1,
        trials=20,
        engine="hypothesis",
    )
    assert fh["passed"] is True and fh["engine"] == "hypothesis"
    assert fh["engine_requested"] == "hypothesis" and fh["engine_used"] == "stdlib"

    # gate_l4_candidate integration check
    assert program_analysis.gate_l4_candidate(clean)["passed"] is True
    assert program_analysis.gate_l4_candidate(bad_alias)["passed"] is False


def test_w2_iter2_program_analysis_blocks_all_structural_bypasses():
    bypasses = {
        "B01_dunder_subclasses": "def f():\n    return ().__class__.__bases__[0].__subclasses__()\n",
        "B02_f_globals_builtins": "def f(x):\n    return f.__globals__['__builtins__']['ev' + 'al'](x)\n",
        "B03_tuple_unpack_eval": "def f(x):\n    ev, _ = eval, 0\n    return ev(x)\n",
        "B04_ann_assign_eval": "def f(x):\n    ev: object = eval\n    return ev(x)\n",
        "B05_walrus_eval": "def f(x):\n    return (ev := eval)(x)\n",
        "B06_list_index_eval": "def f(x):\n    return [eval][0](x)\n",
        "B07_default_arg_eval": "def f(x, _e=eval):\n    return _e(x)\n",
        "B08_io_FileIO": "import io\ndef f():\n    return io.FileIO('/etc/passwd').read()\n",
        "B09_operator_attrgetter": "from operator import attrgetter\ndef f(x):\n    return attrgetter('system')(x)\n",
        "B10_inspect_frame": "import inspect\ndef f():\n    return inspect.currentframe()\n",
        "B12_rel_import_only": "from . import os\n",
        "B13_while_not_false": "def f():\n    while not False:\n        pass\n",
        "B14_while_1_eq_1": "def f():\n    while 1 == 1:\n        pass\n",
        "B15_while_nonempty_list": "def f():\n    while [1]:\n        pass\n",
        "B16_augassign_zero_div": "def f(a, b):\n    if b != 0:\n        b -= b\n        return a / b\n    return 0\n",
        "B17_for_rebind_div": "def f(a, b):\n    if b != 0:\n        for b in [0]:\n            return a / b\n    return 0\n",
        "B23_fake_base_case_rec": "def f(n):\n    if False:\n        return 0\n    return f(n - 1)\n",
        "B27_two_hop_alias_order": "def g(x):\n    return f2(x)\nf2 = f1\nf1 = eval\n",
        "B28_eval_in_decorator": "@eval\ndef f():\n    return 1\n",
        "B30_while_x_eq_x": "def f(x):\n    while x == x:\n        pass\n",
        "B32_map_eval": "def f(xs):\n    return list(map(eval, xs))\n",
        "B33_return_eval": "def f():\n    return eval\n",
        "B34_dict_dispatch_eval": "def f(x):\n    return {'e': eval}['e'](x)\n",
        "with_rebind_div": "def f(a, b, ctx):\n    if b != 0:\n        with ctx as b:\n            return a / b\n    return 0\n",
        "except_rebind_div": "def f(a, b):\n    if b != 0:\n        try:\n            return 1\n        except Exception as b:\n            return a / b\n    return 0\n",
        "walrus_rebind_div": "def f(a, b):\n    if b != 0:\n        return (b := 0) + (a / b)\n    return 0\n",
        "ann_rebind_div": "def f(a, b):\n    if b != 0:\n        b: int = 0\n        return a / b\n    return 0\n",
    }
    for name, src in bypasses.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER", (name, res)
        assert res["output"]["safe"] is False, (name, res["output"])
        v = program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"])
        assert all(v.values()), (name, v)
        gate = program_analysis.gate_l4_candidate(src)
        assert gate["passed"] is False, (name, gate)


def test_w2_iter2_spectral_kalman_verifies_fft_peak_above_256():
    n, fs, freq = 512, 64.0, 8.0
    x = [math.sin(2.0 * math.pi * freq * t / fs) for t in range(n)]
    y = [math.sin(2.0 * math.pi * freq * (t - 2) / fs) for t in range(n)]
    coh = spectral_kalman.spectral_coherence(x, y, fs=fs)
    assert coh["status"] == "ANSWER"
    spec = {"x": x, "y": y, "fs": fs}
    assert all(spectral_kalman.verify_spectral_coherence(spec, coh["output"], coh["certificate"]).values())

    forged_out = dict(coh["output"], fft_dominant_freq_hz=1 * fs / n)
    forged_cert = dict(coh["certificate"], fft_peak_bin=1)
    chk = spectral_kalman.verify_spectral_coherence(spec, forged_out, forged_cert)
    assert chk["fft_dominant_freq_exact"] is False
    assert not all(chk.values())



# ------------------------------------------------------------------ #27 Social Choice, Shapley & DRF
def test_social_choice_shapley_drf_correctness():
    # Clone-proof Schulze: adding clone B2 of B1 must not flip Condorcet winner A!
    base_ballots = [["A", "B1", "C"]] * 5 + [["B1", "C", "A"]] * 4 + [["A", "C", "B1"]] * 2
    clone_ballots = [["A", "B1", "B2", "C"]] * 5 + [["B1", "B2", "C", "A"]] * 4 + [["A", "C", "B1", "B2"]] * 2
    s1 = social_choice_shapley.schulze_ranking(base_ballots, ["A", "B1", "C"])
    s2 = social_choice_shapley.schulze_ranking(clone_ballots, ["A", "B1", "B2", "C"])
    assert s1["output"]["condorcet_winner"] == "A" == s1["output"]["ranking"][0]
    assert s2["output"]["condorcet_winner"] == "A" == s2["output"]["ranking"][0]

    # Condorcet cycle (A > B1 7-4, B1 > C 9-2, C > A 6-5): no Condorcet winner, Schulze still picks A before & after cloning B1!
    cyc_base = [["A", "B1", "C"]] * 5 + [["B1", "C", "A"]] * 4 + [["C", "A", "B1"]] * 2
    cyc_clone = [["A", "B1", "B2", "C"]] * 5 + [["B1", "B2", "C", "A"]] * 4 + [["C", "A", "B1", "B2"]] * 2
    c1 = social_choice_shapley.schulze_ranking(cyc_base, ["A", "B1", "C"])
    c2 = social_choice_shapley.schulze_ranking(cyc_clone, ["A", "B1", "B2", "C"])
    assert c1["output"]["condorcet_winner"] is None and c1["output"]["ranking"][0] == "A"
    assert c2["output"]["condorcet_winner"] is None and c2["output"]["ranking"][0] == "A"

    # Kemeny-Young exact cap abstention for n > 7
    assert social_choice_shapley.kemeny_young_ranking([list("ABCDEFGH")], list("ABCDEFGH"))["status"] == "ABSTAIN"

    # Exact Shapley axioms: efficiency, null-player, symmetry
    def sym_game(s: frozenset[str]) -> float:
        base = (1.0 if "a" in s else 0.0) + (1.0 if "b" in s else 0.0)
        if "a" in s and "b" in s:
            base += 4.0
        return base  # "null" contributes 0

    sh = social_choice_shapley.shapley_values(["a", "b", "null"], sym_game)
    assert sh["status"] == "ANSWER" and sh["output"]["exact"] is True
    vals = sh["output"]["values"]
    assert math.isclose(vals["a"], 3.0, abs_tol=1e-9)
    assert math.isclose(vals["b"], 3.0, abs_tol=1e-9)
    assert math.isclose(vals["null"], 0.0, abs_tol=1e-9)
    assert math.isclose(sum(vals.values()), 6.0, abs_tol=1e-9)

    # Tissue DAG settlement helper
    dag_attr = social_choice_shapley.attribute_tissue_dag(["n1", "n2", "n3"], lambda s: float(len(s) * len(s)), seed=0)
    assert dag_attr["authority_created"] is False
    assert math.isclose(sum(dag_attr["normalized_shares"].values()), 1.0, abs_tol=1e-9)

    # Antithetic MC Shapley (n = 12 > 10)
    players12 = [f"p{i}" for i in range(12)]
    mc1 = social_choice_shapley.shapley_values(players12, lambda s: float(len(s)), seed=4, permutations=200)
    mc2 = social_choice_shapley.shapley_values(players12, lambda s: float(len(s)), seed=4, permutations=200)
    assert mc1["output"]["exact"] is False
    assert math.isclose(mc1["output"]["efficiency_sum"], 12.0, abs_tol=1e-9)
    assert mc1["output"]["values"] == mc2["output"]["values"]

    # DRF across 5 organs
    caps = [100.0, 100.0]
    demands = [[1.0, 4.0], [3.0, 1.0], [2.0, 2.0], [4.0, 0.5], [1.0, 2.0]]
    drf = social_choice_shapley.dominant_resource_fairness(demands, caps, names=["O1", "O2", "O3", "O4", "O5"])
    assert drf["status"] == "ANSWER"
    shares = list(drf["output"]["dominant_shares"].values())
    assert max(shares) - min(shares) <= 1e-8
    assert all(
        sum(drf["output"]["allocations"][nm] * demands[i][r] for i, nm in enumerate(["O1", "O2", "O3", "O4", "O5"])) <= caps[r] + 1e-8
        for r in range(2)
    )


# ------------------------------------------------------------------ #28 BOED, SPRT, Secretary & Gittins
def test_experimental_stopping_exactness():
    # BOED prefers cheap informative assay on EIG / cost
    boed = experimental_stopping.boed_next_experiment(
        [0.5, 0.5],
        [
            {"id": "costly", "cost": 10.0, "likelihoods": [[0.99, 0.01], [0.01, 0.99]]},
            {"id": "frugal", "cost": 1.0, "likelihoods": [[0.85, 0.15], [0.15, 0.85]]},
        ],
    )
    assert boed["status"] == "ANSWER" and boed["output"]["best_id"] == "frugal"
    assert boed["output"]["prior_entropy_bits"] == pytest.approx(1.0, abs=1e-9)
    assert boed["output"]["eig_bits"] > 0.3

    # Wald SPRT Bernoulli + Gaussian + invalid alpha+beta abstention
    sprt = experimental_stopping.wald_sprt([1, 1, 1, 1, 1, 1], 0.3, 0.8, alpha=0.05, beta=0.05)
    assert sprt["status"] == "ANSWER" and sprt["output"]["decision"] == "ACCEPT_H1"
    assert sprt["output"]["stop_index"] == 3  # 4 * log(0.8/0.3) = 3.92 > log(19) = 2.944
    gsprt = experimental_stopping.wald_sprt([-2.0, -2.0, -2.0], 0.0, 2.0, alpha=0.05, beta=0.05, sigma=1.0)
    assert gsprt["status"] == "ANSWER" and gsprt["output"]["decision"] == "ACCEPT_H0"
    assert experimental_stopping.wald_sprt([1], 0.3, 0.7, alpha=0.6, beta=0.5)["status"] == "ABSTAIN"

    # Exact finite-n Secretary DP: n=3 -> r=1, win_prob=0.5; n=100 -> ~0.37104
    sec3 = experimental_stopping.secretary_stop([1.0, 3.0, 2.0])
    assert sec3["status"] == "ANSWER"
    assert sec3["output"]["threshold_r"] == 1
    assert sec3["output"]["win_prob"] == pytest.approx(0.5, abs=1e-9)
    assert sec3["output"]["picked_index"] == 1
    sec100 = experimental_stopping.secretary_stop([float(i) for i in range(100)])
    assert sec100["output"]["win_prob"] == pytest.approx(0.37104, abs=1e-3)
    assert experimental_stopping.secretary_stop([1.0] * 201)["status"] == "ABSTAIN"

    # Discounted Bernoulli Gittins index: uncertain (1, 1) > mature (10, 10) due to exploration bonus!
    git = experimental_stopping.gittins_index_bernoulli([[10.0, 10.0], [1.0, 1.0]], gamma=0.9, horizon=20)
    assert git["status"] == "ANSWER"
    assert git["output"]["best_arm"] == 1
    assert git["output"]["indices"][1] > git["output"]["indices"][0]
    assert git["output"]["bellman_residual"] <= 1e-6
