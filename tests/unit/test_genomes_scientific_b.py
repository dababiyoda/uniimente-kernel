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


def test_w2_iter3_program_analysis_structural_allowlist_and_coverage():
    # Strict import allowlist blocks CPython internals, risky stdlib, and ALL relative imports.
    import_bypasses = {
        "F10_types": "import types\n",
        "F11_underscore_io": "import _io\ndef f(p):\n    return _io.FileIO(p).read()\n",
        "F12_underscore_posixsub": "import _posixsubprocess\n",
        "F13_linecache": "import linecache\n",
        "F14_zipfile": "import zipfile\n",
        "F15_pdb": "import pdb\n",
        "F16_resource": "import resource\n",
        "F17_glob": "import glob\n",
        "F18_traceback": "import traceback\n",
        "F19_posixpath": "import posixpath\n",
        "F20_tarfile": "import tarfile\n",
        "rel_safe_helper": "from . import helper\n",
        "rel_dot_utils": "from .utils import scale\n",
        "dunder_from_math": "from math import __loader__\n",
        "star_from_math": "from math import *\n",
    }
    for name, src in import_bypasses.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert any(f["kind"] == "forbidden_import" for f in res["certificate"]["findings"]), (name, res)
        forged_out = {
            "safe": True, "forbidden_count": 0, "taint_count": 0, "division_risk_count": 0,
            "recursion_count": 0, "unbounded_loop_count": 0,
            "findings_digest": program_analysis._findings_digest([]),
        }
        v_forged = program_analysis.verify_source_analysis({"source": src}, forged_out, {"findings": []})
        assert not all(v_forged.values()), (name, v_forged)
        assert v_forged["no_missed_forbidden_import"] is False, (name, v_forged)

    # Structural bypasses: dunder names, frame/tb/gen attrs, folded subscripts, format,
    # Match, TryStar, comprehensions, lambda, IfExp walrus, sequential with, while/recursion, B18/B19/B24.
    structural_bypasses = {
        "F21_dunder_builtins_concat": "def f(x):\n    return __builtins__['ev' + 'al'](x)\n",
        "F22_dunder_builtins_chr": "def f(x):\n    return __builtins__[chr(101)+chr(118)+chr(97)+chr(108)](x)\n",
        "F23_exc_tb_frame_builtins": "def f(x):\n    try:\n        1 / 0\n    except Exception as e:\n        return e.__traceback__.tb_frame.f_builtins['ev'+'al'](x)\n",
        "F24_gen_gi_frame_f_builtins": "def g():\n    yield 1\ndef f(x):\n    gen = g()\n    next(gen)\n    return gen.gi_frame.f_builtins['ev'+'al'](x)\n",
        "F25_dunder_dict_concat_sub": "def f(x):\n    return x['__built' + 'ins__']\n",
        "F26_dunder_globals_chr_sub": "def f(x):\n    return x[chr(95)+chr(95)+'globals'+chr(95)+chr(95)]\n",
        "F27_str_format_class_leak": "def f():\n    return '{0.__class__.__bases__[0]}'.format(())\n",
        "F27b_str_format_map": "def f(d):\n    return '{x}'.format_map(d)\n",
        "F27c_unbound_str_format": "def f():\n    return str.format('{0.__class__}', ())\n",
        "F34_match_case_bind_div": "def f(a, b, x):\n    if b != 0:\n        match x:\n            case b:\n                return a / b\n    return 0\n",
        "F35_match_case_div_zero": "def f(x):\n    match x:\n        case 1:\n            return 1 / 0\n    return 0\n",
        "F36_match_case_taint_sink": "def f(x):\n    match x:\n        case _:\n            return execute(x)\n",
        "F37_match_case_while_true": "def f(x):\n    match x:\n        case _:\n            while True:\n                pass\n",
        "F38_listcomp_rebind_div": "def f(a, b):\n    if b != 0:\n        return [a / b for b in [0]]\n    return []\n",
        "F39_setcomp_rebind_div": "def f(a, b):\n    if b != 0:\n        return {a / b for b in [0]}\n    return set()\n",
        "F40_dictcomp_rebind_div": "def f(a, b):\n    if b != 0:\n        return {b: a / b for b in [0]}\n    return {}\n",
        "F41_genexp_rebind_div": "def f(a, b):\n    if b != 0:\n        return list(a / b for b in [0])\n    return []\n",
        "F42_lambda_shadow_div": "def f(a, b):\n    if b != 0:\n        return (lambda b: a / b)(0)\n    return 0\n",
        "F44_trystar_rebind_div": "def f(a, b):\n    if b != 0:\n        try:\n            raise ValueError('x')\n        except* ValueError as b:\n            pass\n    return a / b\n",
        "F54_while_walrus_a_1_body_mut": "def f():\n    while (a := 1):\n        a = 0\n",
        "F60_while_ifexp_true": "def f(x):\n    while 1 if x else 1:\n        x = 0\n",
        "F61_while_taut_neq": "def f(x):\n    while x != x + 1:\n        x += 1\n",
        "F65_rec_if_n_neq_n": "def f(n):\n    if n != n:\n        return 0\n    return f(n - 1)\n",
        "F66_rec_nested_def_return": "def f(n):\n    if n == 0:\n        def g():\n            return 1\n    return f(n - 1)\n",
        "F67_rev_shadow_overwrite": "def f(n):\n    return f(n)\ndef outer():\n    def f(n):\n        if n == 0:\n            return 1\n        return f(n - 1)\n    return f(3)\n",
        "F68_rec_contradict_and": "def f(n):\n    if n == 0 and n == 1:\n        return 0\n    return f(n - 1)\n",
        "F70_for_assign_0_in_match": "def f(a, b, x):\n    if b != 0:\n        match x:\n            case 1:\n                for b in [0]:\n                    return a / b\n    return 0\n",
        "F71_trystar_div_zero": "def f():\n    try:\n        raise ValueError('x')\n    except* ValueError:\n        x = 1 / 0\n    return x\n",
        "F72_trystar_taint_sink": "def f(x):\n    try:\n        raise ValueError(x)\n    except* ValueError:\n        execute(x)\n",
        "B18_pow_neg1_div": "def f(x):\n    return x ** -1\n",
        "B18b_pow_call_neg1": "def f(x):\n    return pow(x, -1)\n",
        "B19_divmod_unguarded": "def f(a, b):\n    return divmod(a, b)\n",
        "B24_lambda_taint_sink": "f = lambda x: execute(x)\n",
        "ifexp_walrus_guard_strip": "def f(a, b):\n    return (a / b) if (b != 0 and (b := 0) == 0) else 0\n",
        "with_seq_rebind_div": "def f(a, b, c1, c2):\n    if b != 0:\n        with c1 as b, c2(a / b) as c:\n            return c\n    return 0\n",
    }
    forged_empty = {
        "safe": True, "forbidden_count": 0, "taint_count": 0, "division_risk_count": 0,
        "recursion_count": 0, "unbounded_loop_count": 0,
        "findings_digest": program_analysis._findings_digest([]),
    }
    for name, src in structural_bypasses.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        v_honest = program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"])
        assert all(v_honest.values()), (name, v_honest, res["certificate"]["findings"])
        v_forged = program_analysis.verify_source_analysis({"source": src}, forged_empty, {"findings": []})
        assert not all(v_forged.values()), (name, v_forged)
        assert program_analysis.gate_l4_candidate(src)["passed"] is False, name

    # Starred collections are NOT falsely constant-truthy.
    assert program_analysis._is_const_truthy(ast.parse("[*xs]", mode="eval").body) is False
    assert program_analysis._is_const_truthy(ast.parse("{**d}", mode="eval").body) is False
    assert program_analysis._is_const_truthy(ast.parse("[1, *xs]", mode="eval").body) is True

    # Realistic pure-Python snippets (including allowed imports, C06 gcd, C07 cosine) pass cleanly.
    clean_algos = {
        "allowed_math_typing": "import math\nfrom typing import List\ndef hypot_list(xs: List[float]) -> float:\n    return math.sqrt(sum(x * x for x in xs))\n",
        "safe_format_literal": "def label(a, b):\n    return '{}: {}'.format(a, b)\n",
        "C06_gcd_iterative": "def gcd(a, b):\n    while b != 0:\n        a, b = b, a % b\n    return a\n",
        "C07_dot_and_cosine_guarded": "import math\ndef cosine(xs, ys):\n    dot = sum(a * b for a, b in zip(xs, ys))\n    na = math.sqrt(sum(a * a for a in xs))\n    nb = math.sqrt(sum(b * b for b in ys))\n    if na <= 0.0:\n        return 0.0\n    if nb <= 0.0:\n        return 0.0\n    return (dot / na) / nb\n",
        "C09_matrix_mul": "def matmul(a, b):\n    return [[sum(x * y for x, y in zip(row, col)) for col in zip(*b)] for row in a]\n",
        "C10_rec_binary_exp": "def binpow(a, n):\n    if n == 0:\n        return 1\n    half = binpow(a, n // 2)\n    return half * half if n % 2 == 0 else half * half * a\n",
    }
    for name, src in clean_algos.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is True, (name, res["certificate"]["findings"])
        v = program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"])
        assert all(v.values()), (name, v)


def test_w2_iter4_program_analysis_capability_allowlist_and_guards():
    # Verify ALLOWED_IMPORTS derives from ALLOWED_MODULE_ATTRS with zero module re-exports or underscore attrs.
    import types as _types

    assert program_analysis.ALLOWED_IMPORTS == frozenset(program_analysis.ALLOWED_MODULE_ATTRS)
    assert "random" not in program_analysis.ALLOWED_MODULE_ATTRS
    for mod_name, syms in program_analysis.ALLOWED_MODULE_ATTRS.items():
        mod = __import__(mod_name)
        for sym in syms:
            assert not sym.startswith("_"), (mod_name, sym)
            assert not isinstance(getattr(mod, sym), _types.ModuleType), (mod_name, sym)

    forged_empty = {
        "safe": True, "forbidden_count": 0, "taint_count": 0, "division_risk_count": 0,
        "recursion_count": 0, "unbounded_loop_count": 0,
        "findings_digest": program_analysis._findings_digest([]),
    }

    escapes = {
        "enum_bltns_eval_list": "import enum\ndef f(x):\n    return [enum.bltns.eval][0](x)\n",
        "enum_from_bltns": "from enum import bltns\ndef f(x):\n    return bltns.eval(x)\n",
        "enum_bare_alias": "import enum\nm_ref = enum\nx = m_ref.bltns\n",
        "enum_bare_list": "import enum\nx = [enum][0]\n",
        "math_bare_vars": "import math\ndef f():\n    return vars(math)\n",
        "random_os_open": "import random\ndef f(p):\n    return random._os.open(p, 0)\n",
        "random_from_os": "from random import _os\ndef f():\n    return _os.listdir('.')\n",
        "typing_sys_modules": "import typing\ndef f():\n    return typing.sys.modules['os']\n",
        "typing_contextlib": "import typing\nx = typing.contextlib\n",
        "collections_sys": "import collections\nx = collections._sys.modules\n",
        "dataclasses_inspect_frame": "import dataclasses\ndef f():\n    return dataclasses.inspect.currentframe()\n",
        "dataclasses_thread": "import dataclasses\nx = dataclasses._thread\n",
        "fractions_op_attrgetter": "import fractions\ndef f(x):\n    return fractions.operator.attrgetter('eval')(x)\n",
        "statistics_sys": "import statistics\nx = statistics.sys\n",
        "json_codecs": "import json\nx = json.codecs\n",
        "json_load_io": "from json import load\n",
        "re_copyreg": "import re\nx = re.copyreg\n",
        "hmac_warnings": "import hmac\nx = hmac._warnings\n",
        "import_json_tool": "import json.tool\n",
        "import_re_compiler": "import re._compiler\n",
        "import_math_spec": "import math.__spec__\n",
        "string_Formatter_vformat": "import string\ndef f():\n    return string.Formatter().vformat('{0.__class__}', [()], {})\n",
        "string_from_Formatter": "from string import Formatter\n",
        "string_from_Template": "from string import Template\n",
        "array_fromfile": "import array\ndef f(fh):\n    a = array.array('B')\n    a.fromfile(fh, 1)\n    return a\n",
        "array_tofile": "from array import array\ndef f(fh):\n    a = array('B')\n    a.tofile(fh)\n",
        "bare_compile": "def f(s):\n    return compile(s, '<x>', 'eval')\n",
        "non_re_attr_compile": "def f(obj, s):\n    return obj.compile(s)\n",
        "local_re_compile_unmask": "def g():\n    from re import compile\n    return compile('a')\ndef h(s):\n    return compile(s, '', 'eval')\n",
        "shadowed_re_alias": "import re\nre = object()\nx = re.compile('a')\n",
        "shadowed_re_compile": "from re import compile\ncompile = object()\nx = compile('a')\n",
        "X17_if_body_rebind_div": "def f(a, b, c):\n    if b != 0:\n        if c:\n            b = 0\n        return a / b\n    return 0\n",
        "X18_for_body_rebind_div": "def f(a, b):\n    if b != 0:\n        for _ in [1]:\n            b = 0\n        return a / b\n    return 0\n",
        "X19_while_body_rebind_div": "def f(a, b, c):\n    if b != 0:\n        while c:\n            b = 0\n            c = 0\n        return a / b\n    return 0\n",
        "X20_try_body_rebind_div": "def f(a, b):\n    if b != 0:\n        try:\n            b = 0\n            raise ValueError()\n        except ValueError:\n            pass\n        return a / b\n    return 0\n",
        "X21_trystar_body_rebind_div": "def f(a, b):\n    if b != 0:\n        try:\n            b = 0\n            raise ValueError()\n        except* ValueError:\n            pass\n        return a / b\n    return 0\n",
        "X22_match_body_rebind_div": "def f(a, b, x):\n    if b != 0:\n        match x:\n            case 1:\n                b = 0\n        return a / b\n    return 0\n",
        "X23_with_body_rebind_div": "def f(a, b, ctx):\n    if b != 0:\n        with ctx:\n            b = 0\n        return a / b\n    return 0\n",
        "X24_comp_walrus_next_iter": "def f(a, b):\n    if b != 0:\n        return [(a / b, (b := 0)) for _ in [1, 2]]\n    return []\n",
    }
    for name, src in escapes.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert program_analysis.gate_l4_candidate(src)["passed"] is False, name
        v_honest = program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"])
        assert all(v_honest.values()), (name, v_honest, res["certificate"]["findings"])
        v_forged = program_analysis.verify_source_analysis({"source": src}, forged_empty, {"findings": []})
        assert not all(v_forged.values()), (name, v_forged)

    # Clean re.compile (both attribute and top-level from-import) + dataclasses.replace + str.replace pass cleanly.
    cleans = {
        "re_compile_attr": "import re\ndef f(pat, text):\n    p = re.compile(pat)\n    return p.findall(text)\n",
        "re_compile_from": "from re import compile\nPAT = compile(r'\\d+')\ndef f(s):\n    return PAT.findall(s)\n",
        "re_compile_from_alias": "from re import compile as rx\nPAT = rx(r'\\d+')\ndef f(s):\n    return PAT.findall(s)\n",
        "str_replace": "def f(s):\n    return s.replace('a', 'b')\n",
        "dc_replace": "from dataclasses import dataclass, replace\n@dataclass\nclass P:\n    x: int\ndef f(p):\n    return replace(p, x=2)\n",
    }
    for name, src in cleans.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is True, (name, res["certificate"]["findings"])
        v = program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"])
        assert all(v.values()), (name, v)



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


def test_w2_iter5_program_analysis_help_type_bfs_and_taint():
    # REPL/import/exit builtins and `type` are unconditionally in FORBIDDEN_SINKS (len == 22).
    # `type` cannot be carved out for 1-arg calls because `type(int)` returns the `type` metaclass,
    # allowing `__getattr__`/`__init_subclass__` metaclass creation.
    for sym in ("help", "license", "copyright", "credits", "exit", "quit", "type"):
        assert sym in program_analysis.FORBIDDEN_SINKS
    assert len(program_analysis.FORBIDDEN_SINKS) == 22

    forged_empty = {
        "safe": True, "forbidden_count": 0, "taint_count": 0, "division_risk_count": 0,
        "recursion_count": 0, "unbounded_loop_count": 0,
        "findings_digest": program_analysis._findings_digest([]),
    }

    sinks_and_aliases = {
        "help_canary": "def f():\n    return help('canary_side_effect')\n",
        "help_subprocess": "def f():\n    return help('subprocess')\n",
        "license_call": "def f():\n    return license()\n",
        "copyright_call": "def f():\n    return copyright()\n",
        "credits_call": "def f():\n    return credits()\n",
        "exit_call": "def f():\n    return exit(0)\n",
        "quit_call": "def f():\n    return quit(0)\n",
        "type_3arg_getattr": "def f():\n    return type('Dyn', (), {'__getattr__': lambda s, k: k})\n",
        "type_kw_call": "def f():\n    return type(name='Dyn', bases=(), dict={})\n",
        "type_starred_call": "def f(args):\n    return type(*args)\n",
        "type_alias_escape": "def f():\n    t = type\n    return t('Dyn', (), {})\n",
        "A01_from_math_then_def_import_re": "from math import sqrt as r\ndef _():\n    import re as r\n    return r\n",
        "A03_from_math_then_def_import_math": "from math import sqrt as m\ndef _():\n    import math as m\n    return m\n",
    }
    for name, src in sinks_and_aliases.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert program_analysis.gate_l4_candidate(src)["passed"] is False, name
        v_honest = program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"])
        assert all(v_honest.values()), (name, v_honest, res["certificate"]["findings"])
        v_forged = program_analysis.verify_source_analysis({"source": src}, forged_empty, {"findings": []})
        assert not all(v_forged.values()), (name, v_forged)

    # A02 with caller allowed_imports=("custom_mod",): BFS conflict must block r.compile('6*7').
    a02_src = "from custom_mod import evil as r\nif False:\n    import re as r\ndef f(s):\n    return r.compile(s)\n"
    res_a02 = program_analysis.analyze_source(a02_src, allowed_imports=("custom_mod",))
    assert res_a02["status"] == "ANSWER" and res_a02["output"]["safe"] is False, res_a02
    assert program_analysis.gate_l4_candidate(a02_src, allowed_imports=("custom_mod",))["passed"] is False
    v_a02_h = program_analysis.verify_source_analysis(
        {"source": a02_src, "allowed_imports": ["custom_mod"]}, res_a02["output"], res_a02["certificate"]
    )
    assert all(v_a02_h.values()), v_a02_h
    v_a02_f = program_analysis.verify_source_analysis(
        {"source": a02_src, "allowed_imports": ["custom_mod"]}, forged_empty, {"findings": []}
    )
    assert not all(v_a02_f.values()), v_a02_f

    # `type(x)` is unconditionally forbidden because `type(int)` yields the `type` metaclass.
    metaclass_type = "def is_int(x):\n    return type(x) is int\n"
    res_meta = program_analysis.analyze_source(metaclass_type)
    assert res_meta["status"] == "ANSWER" and res_meta["output"]["safe"] is False
    assert program_analysis.gate_l4_candidate(metaclass_type)["passed"] is False
    assert all(program_analysis.verify_source_analysis({"source": metaclass_type}, res_meta["output"], res_meta["certificate"]).values())
    assert not all(program_analysis.verify_source_analysis({"source": metaclass_type}, forged_empty, {"findings": []}).values())

    # T01-T06 intra-procedural taint propagation across for, while, try, except*, match, with (+ with optional_vars).
    taint_blocks = {
        "T01_for": "def f(x):\n    y = 0\n    for _ in [1]:\n        y = x\n    return execute(y)\n",
        "T02_while": "def f(x, c):\n    y = 0\n    while c:\n        y = x\n        c = 0\n    return execute(y)\n",
        "T03_try": "def f(x):\n    y = 0\n    try:\n        y = x\n    except ValueError:\n        pass\n    return execute(y)\n",
        "T04_trystar": "def f(x):\n    y = 0\n    try:\n        y = x\n    except* ValueError:\n        pass\n    return execute(y)\n",
        "T05_match": "def f(x, k):\n    y = 0\n    match k:\n        case 1:\n            y = x\n    return execute(y)\n",
        "T06_with": "def f(x, ctx):\n    y = 0\n    with ctx:\n        y = x\n    return execute(y)\n",
        "T06b_with_as": "def f(x, ctx):\n    with ctx(x) as y:\n        return execute(y)\n",
        "T03b_try_to_handler": "def f(x):\n    y = 0\n    try:\n        y = x\n    except ValueError:\n        execute(y)\n",
    }
    for name, src in taint_blocks.items():
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert res["output"]["taint_count"] >= 1, (name, res)
        assert program_analysis.gate_l4_candidate(src, taint_sources=("x",))["passed"] is False, name
        v_h = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"]
        )
        assert all(v_h.values()), (name, v_h)
        v_f = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, forged_empty, {"findings": []}
        )
        assert not all(v_f.values()), (name, v_f)


def test_w2_iter6_program_analysis_type_taint_and_a10():
    assert "type" in program_analysis.FORBIDDEN_SINKS
    assert len(program_analysis.FORBIDDEN_SINKS) == 22
    assert not hasattr(program_analysis, "_safe_type_func_ids")

    forged_empty = {
        "safe": True, "forbidden_count": 0, "taint_count": 0, "division_risk_count": 0,
        "recursion_count": 0, "unbounded_loop_count": 0,
        "findings_digest": program_analysis._findings_digest([]),
    }

    type_attacks = {
        "type_int_3arg": "def f(ga):\n    return type(int)('Dyn', (), {'__getattr__': ga})().secret_attr\n",
        "type_type_0_3arg": "def f(ga):\n    t = type(type(0))\n    return t('Dyn2', (), {'__getattr__': ga})().secret_attr\n",
        "type_int_init_subclass": "def f(hook):\n    return type(int)('Sub', (), {'__init_subclass__': classmethod(hook)})\n",
        "type_int_mro": "def f():\n    return type(int).mro(int)\n",
    }
    for name, src in type_attacks.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert program_analysis.gate_l4_candidate(src)["passed"] is False, name
        v_h = program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"])
        assert all(v_h.values()), (name, v_h)
        v_f = program_analysis.verify_source_analysis({"source": src}, forged_empty, {"findings": []})
        assert not all(v_f.values()), (name, v_f)

    # `from custom_mod import evil as type` blocked even with custom_mod allowed.
    alias_src = "from custom_mod import evil as type\ndef f(s):\n    return type(s)\n"
    res_alias = program_analysis.analyze_source(alias_src, allowed_imports=("custom_mod",))
    assert res_alias["status"] == "ANSWER" and res_alias["output"]["safe"] is False
    assert program_analysis.gate_l4_candidate(alias_src, allowed_imports=("custom_mod",))["passed"] is False
    assert all(program_analysis.verify_source_analysis({"source": alias_src, "allowed_imports": ["custom_mod"]}, res_alias["output"], res_alias["certificate"]).values())
    assert not all(program_analysis.verify_source_analysis({"source": alias_src, "allowed_imports": ["custom_mod"]}, forged_empty, {"findings": []}).values())

    # Loop-carried (for/while/2-hop), try partial-body overwrite, and walrus (if/match guard/with/comp) taint.
    taint_cases = {
        "for_loop_carried": "def f(x):\n    y = 0\n    for _ in [1, 2]:\n        execute(y)\n        y = x\n",
        "async_for_loop_carried": "async def f(x, seq):\n    y = 0\n    async for _ in seq:\n        execute(y)\n        y = x\n",
        "while_loop_carried": "def f(x, n):\n    y = 0\n    while n > 0:\n        execute(y)\n        y = x\n        n -= 1\n",
        "for_2hop_loop_carried": "def f(x):\n    y = 0\n    z = 0\n    for _ in [1, 2, 3]:\n        execute(z)\n        z = y\n        y = x\n",
        "for_continue_overwrite": "def f(x, c):\n    y = 0\n    for _ in [1, 2]:\n        execute(y)\n        if c:\n            y = x\n            continue\n        y = 0\n",
        "try_overwrite_then_except": "def f(x):\n    y = 0\n    try:\n        y = x\n        raise ValueError()\n        y = 0\n    except ValueError:\n        execute(y)\n",
        "trystar_overwrite_then_except": "def f(x):\n    y = 0\n    try:\n        y = x\n        raise ValueError()\n        y = 0\n    except* ValueError:\n        execute(y)\n",
        "walrus_if": "def f(x):\n    if (y := x):\n        return execute(y)\n",
        "walrus_match_guard_post": "def f(x, k):\n    match k:\n        case _ if (y := x):\n            pass\n    return execute(y)\n",
        "walrus_match_guard_body": "def f(x, k):\n    match k:\n        case _ if (y := x):\n            return execute(y)\n",
        "walrus_with_ctx": "def f(x, C):\n    with (y := C(x)):\n        return execute(y.v)\n",
        "walrus_comp_leak": "def f(x):\n    _ = [y := x for _ in [1]]\n    return execute(y)\n",
    }
    for name, src in taint_cases.items():
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert res["output"]["taint_count"] >= 1, (name, res)
        assert program_analysis.gate_l4_candidate(src, taint_sources=("x",))["passed"] is False, name
        v_h = program_analysis.verify_source_analysis({"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"])
        assert all(v_h.values()), (name, v_h)
        v_f = program_analysis.verify_source_analysis({"source": src, "taint_sources": ["x"]}, forged_empty, {"findings": []})
        assert not all(v_f.values()), (name, v_f)

    # A10 same-module import/from-import conflict self-verifies honestly while rejecting forged safe=True.
    a10_src = "import re as r\nfrom re import compile as r\ndef f(x):\n    return r.compile(x)\n"
    res_a10 = program_analysis.analyze_source(a10_src, taint_sources=("x",))
    assert res_a10["status"] == "ANSWER" and res_a10["output"]["safe"] is False
    v_a10_h = program_analysis.verify_source_analysis({"source": a10_src, "taint_sources": ["x"]}, res_a10["output"], res_a10["certificate"])
    assert all(v_a10_h.values()), v_a10_h
    assert v_a10_h["no_missed_forbidden_sink"] is True
    v_a10_f = program_analysis.verify_source_analysis({"source": a10_src, "taint_sources": ["x"]}, forged_empty, {"findings": []})
    assert not all(v_a10_f.values()), v_a10_f

    # Clean pure-Python algorithm with re.compile stays zero-FP.
    clean_re = "import re\ndef find_digits(text):\n    pat = re.compile(r'[0-9]+')\n    return pat.findall(text)\n"
    res_cr = program_analysis.analyze_source(clean_re)
    assert res_cr["status"] == "ANSWER" and res_cr["output"]["safe"] is True
    assert program_analysis.gate_l4_candidate(clean_re)["passed"] is True


def test_w2_iter7_program_analysis_loop_budget_break_and_walrus():
    import time

    forged_empty = {
        "safe": True, "forbidden_count": 0, "taint_count": 0, "division_risk_count": 0,
        "recursion_count": 0, "unbounded_loop_count": 0,
        "findings_digest": program_analysis._findings_digest([]),
    }

    # 1. Nested-loop fixed-point must stay polynomial (no O(4^d) hang at depth=8 or depth=12).
    def _make_reset_exp(depth: int) -> str:
        lines = ["def f(x):"]
        for i in range(depth):
            ind = "    " * (i + 1)
            lines.append(f"{ind}a{i} = 0")
            lines.append(f"{ind}b{i} = 0")
            lines.append(f"{ind}c{i} = 0")
            lines.append(f"{ind}for _ in [1, 2]:")
            lines.append(f"{ind}    c{i} = b{i}")
            lines.append(f"{ind}    b{i} = a{i}")
            lines.append(f"{ind}    a{i} = x")
        return "\n".join(lines) + "\n"

    def _make_reset_exp_cross(depth: int) -> str:
        lines = ["def f(x):"]
        for i in range(depth):
            ind = "    " * (i + 1)
            lines.append(f"{ind}a{i} = 0")
            lines.append(f"{ind}b{i} = 0")
            lines.append(f"{ind}c{i} = 0")
            lines.append(f"{ind}for _ in [1, 2]:")
            lines.append(f"{ind}    c{i} = b{i}")
            lines.append(f"{ind}    b{i} = a{i}")
            nxt = f"c{i + 1}" if i + 1 < depth else "x"
            lines.append(f"{ind}    a{i} = {nxt}")
        return "\n".join(lines) + "\n"

    def _make_nested_comp(depth: int) -> str:
        expr = "x"
        for i in range(depth):
            expr = f"[(v{i} := {expr}, execute(v{i})) for _ in [1, 2]]"
        return f"def f(x):\n    return {expr}\n"

    for label, src in (
        ("reset_exp_d8", _make_reset_exp(8)),
        ("reset_exp_d12", _make_reset_exp(12)),
        ("reset_exp_cross_d8", _make_reset_exp_cross(8)),
    ):
        t0 = time.perf_counter()
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        dt = time.perf_counter() - t0
        assert res["status"] == "ANSWER" and res["output"]["safe"] is True, (label, res)
        assert dt < 1.0, (label, dt)
        assert all(program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"]
        ).values()), label

    # 2. 65-hop for/while/comp exceeding max_iters=64 must fail closed (never silently truncate).
    def _make_65hop_for() -> str:
        lines = ["def f(x):", "    " + " = ".join(f"v{i}" for i in range(65)) + " = 0", "    for _ in range(70):"]
        lines.append("        execute(v64)")
        for i in range(64, 0, -1):
            lines.append(f"        v{i} = v{i - 1}")
        lines.append("        v0 = x")
        return "\n".join(lines) + "\n"

    def _make_65hop_while() -> str:
        lines = [
            "def f(x):",
            "    " + " = ".join(f"v{i}" for i in range(65)) + " = 0",
            "    i = 0",
            "    while i < 70:",
            "        execute(v64)",
        ]
        for i in range(64, 0, -1):
            lines.append(f"        v{i} = v{i - 1}")
        lines.extend(["        v0 = x", "        i += 1"])
        return "\n".join(lines) + "\n"

    def _make_65hop_comp() -> str:
        inits = " = ".join(f"v{i}" for i in range(65)) + " = 0"
        updates = ", ".join(f"(v{i} := v{i - 1})" for i in range(64, 0, -1))
        return f"def f(x):\n    {inits}\n    return [(execute(v64), {updates}, (v0 := x)) for _ in [1]]\n"

    # 3. Break propagation, max_iters fail-closed, outer-reset inner-carry, and NamedExpr walrus gaps.
    must_fail = {
        "ADV_for_break_overwrite_after": (
            "def f(x, c):\n    y = 0\n    for _ in [1, 2]:\n        y = x\n"
            "        if c:\n            break\n        y = 0\n    return execute(y)\n"
        ),
        "ADV_while_break_overwrite_after": (
            "def f(x, c):\n    y = 0\n    while c:\n        y = x\n"
            "        if c:\n            break\n        y = 0\n    return execute(y)\n"
        ),
        "ADV_try_for_break_else": (
            "def f(x, c):\n    y = 0\n    try:\n        for _ in [1, 2]:\n            y = x\n"
            "            if c:\n                break\n            y = 0\n        else:\n            y = 0\n"
            "    except Exception:\n        pass\n    return execute(y)\n"
        ),
        "ADV_nested_for_inner_break_live": (
            "def f(x, c):\n    y = 0\n    for _ in [1, 2]:\n        execute(y)\n"
            "        for _ in [1, 2]:\n            if c:\n                y = x\n                break\n            y = 0\n"
        ),
        "ADV_for_orelse_break_outer": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        for _ in [1]:\n            pass\n"
            "        else:\n            y = x\n            break\n        y = 0\n    return execute(y)\n"
        ),
        "ADV_for_65hop_exceeds_max_iters_64": _make_65hop_for(),
        "ADV_while_65hop_exceeds_max_iters_64": _make_65hop_while(),
        "ADV_comp_65hop_exceeds_max_iters_64": _make_65hop_comp(),
        "ADV_outer_reset_inner_carried": (
            "def f(x):\n    for _ in [1, 2]:\n        y = 0\n"
            "        for _ in [1, 2]:\n            execute(y)\n            y = x\n"
        ),
        "ADV_except_htype_walrus": (
            "def f(x):\n    try:\n        raise ValueError()\n"
            "    except (ValueError if not (y := x) else ValueError):\n        execute(y)\n"
        ),
        "ADV_except_htype_walrus_next_handler": (
            "def f(x):\n    try:\n        raise KeyError()\n"
            "    except (ValueError if not (y := x) else ValueError):\n        pass\n"
            "    except KeyError:\n        execute(y)\n"
        ),
        "ADV_except_htype_walrus_post": (
            "def f(x):\n    y = 0\n    try:\n        raise KeyError()\n"
            "    except (ValueError if not (y := x) else ValueError):\n        pass\n"
            "    except KeyError:\n        pass\n    return execute(y)\n"
        ),
        "ADV_comp_carried_walrus": "def f(x):\n    _ = [(execute(y), (y := x)) for _ in [1, 2]]\n",
        "ADV_setcomp_carried_walrus": "def f(x):\n    _ = {(execute(y), (y := x)) for _ in [1, 2]}\n",
        "ADV_dictcomp_carried_walrus": "def f(x):\n    _ = {k: (execute(y), (y := x)) for k in [1, 2]}\n",
        "ADV_genexp_carried_walrus": "def f(x):\n    _ = list((execute(y), (y := x)) for _ in [1, 2])\n",
        "ADV_comp_2hop_carried_walrus": (
            "def f(x):\n    y = 0\n    z = 0\n    _ = [(execute(z), (z := y), (y := x)) for _ in [1, 2, 3]]\n"
        ),
        "ADV_nested_comp_walrus_d8": _make_nested_comp(8),
        "ADV_def_default_walrus": "def f(x):\n    def g(a=(y := x)):\n        return a\n    return execute(y)\n",
        "ADV_def_kwdefault_walrus": "def f(x):\n    def g(*, a=(y := x)):\n        return a\n    return execute(y)\n",
        "ADV_async_def_default_walrus": "def f(x):\n    async def g(a=(y := x)):\n        return a\n    return execute(y)\n",
        "ADV_decorator_walrus_direct": (
            "def f(x):\n    @((y := x) and (lambda fn: fn))\n    def g():\n        return 1\n    return execute(y)\n"
        ),
        "ADV_async_decorator_walrus": (
            "def f(x):\n    @((y := x) and (lambda fn: fn))\n    async def g():\n        return 1\n    return execute(y)\n"
        ),
        "ADV_class_decorator_walrus": (
            "def f(x):\n    @((y := x) and (lambda cls: cls))\n    class C:\n        pass\n    return execute(y)\n"
        ),
        "ADV_class_base_walrus": (
            "def f(x):\n    class C((y := x) and object):\n        pass\n    return execute(y)\n"
        ),
    }
    for name, src in must_fail.items():
        t0 = time.perf_counter()
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        dt = time.perf_counter() - t0
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert res["output"]["taint_count"] >= 1, (name, res)
        assert dt < 1.0, (name, dt)
        findings = res["certificate"]["findings"]
        assert len(findings) == len(program_analysis._sort_dedup_findings(findings)), (name, findings)
        assert program_analysis.gate_l4_candidate(src, taint_sources=("x",))["passed"] is False, name
        v_h = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"]
        )
        assert all(v_h.values()), (name, v_h)
        v_f = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, forged_empty, {"findings": []}
        )
        assert not all(v_f.values()), (name, v_f)

    # 4. Clean break controls + C01-C13 pure-Python algorithms + re.compile stay zero-FP.
    must_pass_tainted = {
        "ADV_nested_for_inner_break_outer_ow": (
            "def f(x, c):\n    y = 0\n    for _ in [1, 2]:\n        for _ in [1, 2]:\n"
            "            if c:\n                y = x\n                break\n            y = 0\n"
            "        y = 0\n    return execute(y)\n"
        ),
        "CLEAN_for_break_found_flag": (
            "def f(x, items):\n    found = 0\n    for item in items:\n"
            "        if item == x:\n            found = 1\n            break\n    return execute(found)\n"
        ),
        "CLEAN_for_overwrite_before_break": (
            "def f(x, c):\n    y = 0\n    for _ in [1]:\n        y = x\n        y = 0\n"
            "        if c:\n            break\n    return execute(y)\n"
        ),
    }
    for name, src in must_pass_tainted.items():
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        assert res["status"] == "ANSWER" and res["output"]["safe"] is True, (name, res["certificate"]["findings"])
        assert program_analysis.gate_l4_candidate(src, taint_sources=("x",))["passed"] is True, name
        assert all(program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"]
        ).values()), name

    clean_c = {
        "C01_sum_squares": "def f(n):\n    total = 0\n    for i in range(n):\n        total += i * i\n    return total\n",
        "C02_binary_search": (
            "def f(arr, t):\n    lo, hi = 0, len(arr) - 1\n    while lo <= hi:\n"
            "        mid = (lo + hi) // 2\n        if arr[mid] == t:\n            return mid\n"
            "        if arr[mid] < t:\n            lo = mid + 1\n        else:\n            hi = mid - 1\n    return -1\n"
        ),
        "C03_gcd_guarded_div": "def gcd(a, b):\n    while b != 0:\n        a, b = b, a % b\n    return a\n",
        "C04_math_sqrt": "import math\ndef f(x):\n    return math.sqrt(abs(x))\n",
        "C05_re_compile": "import re\ndef f(pat, text):\n    p = re.compile(pat)\n    return p.findall(text)\n",
        "C06_from_re_compile": "from re import compile as rx\ndef f(text):\n    return rx(r'\\d+').findall(text)\n",
        "C07_try_except_div": (
            "def f(a, b):\n    try:\n        if b == 0:\n            return 0\n"
            "        return a / b\n    except Exception:\n        return 0\n"
        ),
        "C08_match_dispatch": (
            "def f(op, a, b):\n    match op:\n        case 'add':\n            return a + b\n"
            "        case 'sub':\n            return a - b\n        case _:\n            return 0\n"
        ),
        "C09_list_comp": "def f(xs):\n    return [x * x for x in xs if x > 0]\n",
        "C10_dict_accum": "def f(xs):\n    d = {}\n    for x in xs:\n        d[x] = d.get(x, 0) + 1\n    return d\n",
        "C11_fact_guarded_rec": "def fact(n):\n    if n <= 1:\n        return 1\n    return n * fact(n - 1)\n",
        "C12_str_format_literal": "def f(a, b):\n    return '{}={}'.format(a, b)\n",
        "C13_from_math_sqrt": "from math import sqrt\ndef f(x):\n    return sqrt(x * x)\n",
    }
    for name, src in clean_c.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is True, (name, res["certificate"]["findings"])
        assert program_analysis.gate_l4_candidate(src)["passed"] is True, name
        assert all(program_analysis.verify_source_analysis({"source": src}, res["output"], res["certificate"]).values()), name

def test_program_analysis_wave2_iter8_fixes():
    """Regression suite for W2 iter 8: try/finally break taint, header walruses, and def annotations."""
    import time

    def _nhop_def(n: int, iters: int | None = None, *, kw: bool = False) -> str:
        iters = n if iters is None else iters
        lines = ["def f(x):", "    h0 = x"] + [f"    h{i} = 0" for i in range(1, n + 1)]
        lines.append(f"    for _ in {list(range(iters))}:")
        for i in range(n, 0, -1):
            sig = f"*, a=(h{i} := h{i - 1})" if kw else f"a=(h{i} := h{i - 1})"
            lines.append(f"        def g{i}({sig}): return a")
        lines.append(f"    execute(h{n})")
        return "\n".join(lines) + "\n"

    def _nhop_hdr(n: int, kind: str) -> str:
        lines = ["def f(x):", "    h0 = x"] + [f"    h{i} = 0" for i in range(1, n + 1)]
        lines.append(f"    for _ in {list(range(n + 1))}:")
        for i in range(n, 0, -1):
            if kind == "dec":
                lines.append(f"        @((h{i} := h{i - 1}) and (lambda fn: fn))")
                lines.append(f"        def g{i}(): return 1")
            elif kind == "base":
                lines.append(f"        class C{i}((h{i} := h{i - 1}) and object): pass")
            elif kind == "kw":
                lines.append(f"        class C{i}(k=(h{i} := h{i - 1})): pass")
            elif kind == "lam":
                lines.append(f"        g{i} = lambda a=(h{i} := h{i - 1}): a")
        lines.append(f"    execute(h{n})")
        return "\n".join(lines) + "\n"

    forged_empty = {
        "safe": True, "forbidden_count": 0, "taint_count": 0,
        "division_risk_count": 0, "recursion_count": 0, "unbounded_loop_count": 0,
        "findings_digest": program_analysis._findings_digest([]),
    }

    must_fail = {
        # 1. try / try* + break + finally taint propagation
        "H_B1_try_break_finally_taint_ow_after": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            break\n"
            "        finally:\n            y = x\n        y = 0\n    execute(y)\n"
        ),
        "H_B2_while_try_break_finally_taint_ow_after": (
            "def f(x, c):\n    y = 0\n    while c:\n        try:\n            break\n"
            "        finally:\n            y = x\n        y = 0\n    execute(y)\n"
        ),
        "H_B3_try_except_break_finally_taint_ow_after": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            raise ValueError()\n"
            "        except ValueError:\n            break\n        finally:\n            y = x\n"
            "        y = 0\n    execute(y)\n"
        ),
        "H_B4_nested_try_break_outer_finally_ow_after": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            try:\n                break\n"
            "            finally:\n                z = 1\n        finally:\n            y = x\n"
            "        y = 0\n    execute(y)\n"
        ),
        "H_B6_for_orelse_break_outer_try_finally": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            for _ in [1]:\n"
            "                pass\n            else:\n                break\n        finally:\n"
            "            y = x\n        y = 0\n    execute(y)\n"
        ),
        "H_D22_try_break_finally_direct_post_stmt": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            break\n"
            "        finally:\n            y = x\n    execute(y)\n"
        ),
        "H_B_trystar_break_finally": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            raise ExceptionGroup('e', [ValueError()])\n"
            "        except* ValueError:\n            break\n        finally:\n            y = x\n        y = 0\n    execute(y)\n"
        ),
        "H_B_except_taint_break_ow_finally_copy": (
            "def f(x):\n    y = 0; z = 0\n    for _ in [1]:\n        try:\n            raise ValueError()\n"
            "        except ValueError:\n            y = x\n            if x:\n                break\n            y = 0\n"
            "        finally:\n            z = y\n        y = 0; z = 0\n    execute(z)\n"
        ),
        "H_B_try_orelse_break_finally": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            pass\n        except ValueError:\n            pass\n"
            "        else:\n            break\n        finally:\n            y = x\n        y = 0\n    execute(y)\n"
        ),
        # 2. _walk_same_scope enclosing-scope header expressions in loops
        "H_A1_loop_4hop_def_default_walrus": _nhop_def(4, 5),
        "H_A1c_loop_5hop_def_default_exec_after": _nhop_def(5, 5),
        "H_A2_live_def_decorator_4hop": _nhop_hdr(4, "dec"),
        "H_A3_live_class_base_4hop": _nhop_hdr(4, "base"),
        "H_A4_live_lambda_default_5hop": _nhop_hdr(5, "lam"),
        "H_A6_live_class_kw_4hop": _nhop_hdr(4, "kw"),
        "H_A7_live_loop_65hop_def_default_walrus": _nhop_def(65, 70),
        "H_D23_def_header_kw_default_walrus_in_loop_5hop": _nhop_def(5, 6, kw=True),
        "H_A_while_4hop_def_default_walrus": (
            "def f(x, c):\n    h0 = x; h1 = 0; h2 = 0; h3 = 0; h4 = 0\n"
            "    while c:\n        def g4(a=(h4 := h3)): return a\n"
            "        def g3(a=(h3 := h2)): return a\n"
            "        def g2(a=(h2 := h1)): return a\n"
            "        def g1(a=(h1 := h0)): return a\n"
            "        c -= 1\n    execute(h4)\n"
        ),
        # 3. FunctionDef / AsyncFunctionDef parameter and return annotations
        "H_D1_def_param_annotation_walrus": "def f(x):\n    def g(a: (y := x)): return a\n    execute(y)\n",
        "H_D2_def_return_annotation_walrus": "def f(x):\n    def g() -> (y := x): return 1\n    execute(y)\n",
        "H_D3_async_def_param_annotation_walrus": "def f(x):\n    async def g(a: (y := x)): return a\n    execute(y)\n",
        "H_D4_def_param_annotation_direct_call": "def f(x):\n    def g(a: execute(x)): return a\n",
        "H_D5_def_return_annotation_direct_call": "def f(x):\n    def g() -> execute(x): return 1\n",
        "H_D18_def_all_ann_walrus": (
            "def f(x):\n    def g(a: (y := x), /, *, b: (z := x), **kw: (v := x)) -> (w := x):\n"
            "        return a\n    execute(y); execute(z); execute(v); execute(w)\n"
        ),
        "H_D18b_def_vararg_ann_walrus": "def f(x):\n    def g(*args: (y := x)): return args\n    execute(y)\n",
        "H_D24_async_def_ann_walrus": (
            "def f(x):\n    async def g(a: (y := x)) -> (z := x):\n        return a\n    execute(y); execute(z)\n"
        ),
        "H_D_ann_walrus_5hop_loop": (
            "def f(x):\n    h0 = x; h1 = 0; h2 = 0; h3 = 0; h4 = 0; h5 = 0\n"
            "    for _ in [1, 2, 3, 4, 5]:\n"
            "        def g5(a: (h5 := h4)): return a\n"
            "        def g4(a: (h4 := h3)): return a\n"
            "        def g3(a: (h3 := h2)): return a\n"
            "        def g2(a: (h2 := h1)): return a\n"
            "        def g1(a: (h1 := h0)): return a\n"
            "    execute(h5)\n"
        ),
        "H_D_ret_walrus_5hop_loop": (
            "def f(x):\n    h0 = x; h1 = 0; h2 = 0; h3 = 0; h4 = 0; h5 = 0\n"
            "    for _ in [1, 2, 3, 4, 5]:\n"
            "        def g5() -> (h5 := h4): return 1\n"
            "        def g4() -> (h4 := h3): return 1\n"
            "        def g3() -> (h3 := h2): return 1\n"
            "        def g2() -> (h2 := h1): return 1\n"
            "        def g1() -> (h1 := h0): return 1\n"
            "    execute(h5)\n"
        ),
    }
    for name, src in must_fail.items():
        t0 = time.perf_counter()
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        dt = time.perf_counter() - t0
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert res["output"]["taint_count"] >= 1, (name, res)
        assert dt < 1.0, (name, dt)
        findings = res["certificate"]["findings"]
        assert len(findings) == len(program_analysis._sort_dedup_findings(findings)), (name, findings)
        assert program_analysis.gate_l4_candidate(src, taint_sources=("x",))["passed"] is False, name
        v_h = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"]
        )
        assert all(v_h.values()), (name, v_h)
        v_f = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, forged_empty, {"findings": []}
        )
        assert not all(v_f.values()), (name, v_f)

    # All 4 annotation walruses on distinct sink lines must each emit a finding.
    hd18_sep = (
        "def f(x):\n"
        "    def g(a: (y := x), /, *, b: (z := x), **kw: (v := x)) -> (w := x):\n"
        "        return a\n"
        "    execute(y)\n    execute(z)\n    execute(v)\n    execute(w)\n"
    )
    res_sep = program_analysis.analyze_source(hd18_sep, taint_sources=("x",))
    assert res_sep["output"]["taint_count"] == 4, res_sep["certificate"]["findings"]

    # Nonzero guard invalidated by walrus inside def annotation.
    guard_ann = (
        "def f(d):\n    if d != 0:\n        def g(a: (d := 0)) -> int:\n            return 1\n"
        "        return 10 / d\n    return 0\n"
    )
    res_guard = program_analysis.analyze_source(guard_ann)
    assert res_guard["output"]["safe"] is False and res_guard["output"]["division_risk_count"] == 1, res_guard

    # Clean controls (zero false positives).
    must_pass = {
        "CLEAN_annotated_def": (
            "def f(x: int, y: str = 'ok', *args: int, z: bool = False, **kw: str) -> tuple[int, str]:\n"
            "    return (x, y)\n"
        ),
        "CLEAN_annotated_async_def": (
            "def f(x):\n    async def g(a: int, /, b: str = 'ok', *, c: float = 1.0) -> int:\n"
            "        return a\n    return g\n"
        ),
        "CLEAN_try_empty_break_finally": (
            "def f(x, items):\n    found = 0\n    for item in items:\n        try:\n"
            "            if item == x:\n                found = 1\n                break\n"
            "        finally:\n            done = 1\n        found = 0\n    return execute(found)\n"
        ),
        "CLEAN_for_else_break_clean_finally": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            for _ in [1]:\n"
            "                pass\n            else:\n                break\n        finally:\n"
            "            done = 1\n        y = 0\n    execute(y)\n"
        ),
        "CLEAN_inner_for_break_in_try_finally": (
            "def f(x):\n    y = 0\n    for _ in [1]:\n        try:\n            for _ in [1]:\n"
            "                break\n        finally:\n            y = x\n        y = 0\n    execute(y)\n"
        ),
    }
    for name, src in must_pass.items():
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        assert res["status"] == "ANSWER" and res["output"]["safe"] is True, (name, res["certificate"]["findings"])
        assert program_analysis.gate_l4_candidate(src, taint_sources=("x",))["passed"] is True, name
        assert all(program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"]
        ).values()), name

def test_program_analysis_wave2_iter9_header_eval_order():
    """Regression suite for W2 iter 9: Python 3.12 def/async def/class header eval order."""
    forged_empty = {
        "safe": True, "forbidden_count": 0, "taint_count": 0,
        "division_risk_count": 0, "recursion_count": 0, "unbounded_loop_count": 0,
        "findings_digest": program_analysis._findings_digest([]),
    }

    taint_cases = {
        "ORD_def_dec_to_default_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    def g(a=(z := y)): return a\n"
            "    execute(z)\n"
        ),
        "ORD_def_dec_to_kwdefault_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    def g(*, a=(z := y)): return a\n"
            "    execute(z)\n"
        ),
        "ORD_def_dec_to_ann_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    def g(a: (z := y)): return a\n"
            "    execute(z)\n"
        ),
        "ORD_def_dec_to_returns_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    def g() -> (z := y): return 1\n"
            "    execute(z)\n"
        ),
        "ORD_def_dec_to_default_no_init_exec": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    @dec((y := x))\n    def g(a=execute(y)): return a\n"
        ),
        "ORD_def_dec_to_ann_no_init_exec": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    @dec((y := x))\n    def g(a: execute(y)): return a\n"
        ),
        "ORD_async_def_dec_to_default_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    async def g(a=(z := y)): return a\n"
            "    execute(z)\n"
        ),
        "ORD_async_def_dec_to_kwdefault_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    async def g(*, a=(z := y)): return a\n"
            "    execute(z)\n"
        ),
        "ORD_async_def_dec_to_ann_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    async def g(a: (z := y)): return a\n"
            "    execute(z)\n"
        ),
        "ORD_async_def_dec_to_returns_taint": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    async def g() -> (z := y): return 1\n"
            "    execute(z)\n"
        ),
        "ORD_class_dec_to_base_taint": (
            "def dec(v): return lambda cls: cls\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    class C((z := y) and object): pass\n"
            "    execute(z)\n"
        ),
        "ORD_class_dec_to_base_direct_exec": (
            "def dec(v): return lambda cls: cls\n"
            "def f(x):\n    @dec((y := x))\n    class C(execute(y)): pass\n"
        ),
        "ORD_class_dec_to_kw_init_subclass": (
            "class Base:\n    def __init_subclass__(cls, **kw): pass\n"
            "def dec(v): return lambda cls: cls\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((y := x))\n    class C(Base, tag=(z := y)): pass\n"
            "    execute(z)\n"
        ),
        "posonly_ann_p1_from_p2": (
            "def f(x):\n    y = 0; z = 0\n"
            "    def g(p1: (z := y), /, p2: (y := x)): return p1\n"
            "    execute(z)\n"
        ),
    }

    div0_cases = {
        "ORD_def_dec_guard_inval_default_div0": (
            "def dec(v): return lambda fn: fn\n"
            "def f(d):\n    if d != 0:\n        @dec((d := 0))\n"
            "        def g(a=(1 / d)): return a\n    return 0\n"
        ),
        "ORD_def_dec_guard_inval_kwdefault_div0": (
            "def dec(v): return lambda fn: fn\n"
            "def f(d):\n    if d != 0:\n        @dec((d := 0))\n"
            "        def g(*, a=(1 / d)): return a\n    return 0\n"
        ),
        "ORD_def_dec_guard_inval_ann_div0": (
            "def dec(v): return lambda fn: fn\n"
            "def f(d):\n    if d != 0:\n        @dec((d := 0))\n"
            "        def g(a: (1 / d)): return a\n    return 0\n"
        ),
        "ORD_def_dec_guard_inval_ret_div0": (
            "def dec(v): return lambda fn: fn\n"
            "def f(d):\n    if d != 0:\n        @dec((d := 0))\n"
            "        def g() -> (1 / d): return 1\n    return 0\n"
        ),
        "ORD_async_def_dec_guard_inval_default_div0": (
            "def dec(v): return lambda fn: fn\n"
            "def f(d):\n    if d != 0:\n        @dec((d := 0))\n"
            "        async def g(a=(1 / d)): return a\n    return 0\n"
        ),
        "ORD_class_dec_guard_inval_base_div0": (
            "def dec(v): return lambda cls: cls\n"
            "def f(d):\n    if d != 0:\n        @dec((d := 0))\n"
            "        class C((1 / d) and object): pass\n    return 0\n"
        ),
        "ORD_class_dec_guard_inval_kw_div0": (
            "class Base:\n    def __init_subclass__(cls, **kw): pass\n"
            "def dec(v): return lambda cls: cls\n"
            "def f(d):\n    if d != 0:\n        @dec((d := 0))\n"
            "        class C(Base, k=(1 / d)): pass\n    return 0\n"
        ),
        "posonly_ann_guard_div0": (
            "def f(d):\n    if d != 0:\n"
            "        def g(p1: (1 / d), /, p2: (d := 0)): return p1\n    return 0\n"
        ),
    }

    for name, src in taint_cases.items():
        res = program_analysis.analyze_source(src, taint_sources=("x",))
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert res["output"]["taint_count"] >= 1, (name, res)
        assert res["authority_created"] is False, name
        findings = res["certificate"]["findings"]
        assert len(findings) == len(program_analysis._sort_dedup_findings(findings)), (name, findings)
        assert program_analysis.gate_l4_candidate(src, taint_sources=("x",))["passed"] is False, name
        v_h = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, res["output"], res["certificate"]
        )
        assert all(v_h.values()), (name, v_h)
        v_f = program_analysis.verify_source_analysis(
            {"source": src, "taint_sources": ["x"]}, forged_empty, {"findings": []}
        )
        assert not all(v_f.values()), (name, v_f)

    for name, src in div0_cases.items():
        res = program_analysis.analyze_source(src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is False, (name, res)
        assert res["output"]["division_risk_count"] >= 1, (name, res)
        assert res["authority_created"] is False, name
        findings = res["certificate"]["findings"]
        assert len(findings) == len(program_analysis._sort_dedup_findings(findings)), (name, findings)
        assert program_analysis.gate_l4_candidate(src)["passed"] is False, name
        v_h = program_analysis.verify_source_analysis(
            {"source": src}, res["output"], res["certificate"]
        )
        assert all(v_h.values()), (name, v_h)
        v_f = program_analysis.verify_source_analysis(
            {"source": src}, forged_empty, {"findings": []}
        )
        assert not all(v_f.values()), (name, v_f)

    # Clean Python 3.12 ordering controls plus C01-C13 clean check.
    clean_cases = {
        "ORD_def_default_to_dec_clean_in_py312": (
            "def dec(v): return lambda fn: fn\n"
            "def f(x):\n    y = 0; z = 0\n"
            "    @dec((z := y))\n    def g(a=(y := x)): return a\n"
            "    execute(z)\n"
        ),
        "ORD_posonly_from_self_clean_in_py312": (
            "def f(x):\n    y = 0; z = 0\n"
            "    def g(p1: (y := x), /, p2: (z := y)): return p1\n"
            "    execute(z)\n"
        ),
        "C01_pure_add": "def f(a, b):\n    return a + b\n",
        "C02_guarded_div": "def f(a, b):\n    if b != 0:\n        return a / b\n    return 0\n",
        "C03_const_div": "def f(a):\n    return a / 2\n",
        "C04_math_sin": "import math\ndef f(x):\n    return math.sin(x) + 1.0\n",
        "C05_bounded_loop": "def f(xs):\n    total = 0\n    for x in xs:\n        total += x\n    return total\n",
        "C06_range_loop": "def f(n):\n    s = 0\n    for i in range(10):\n        s += i\n    return s\n",
        "C07_simple_class": "class Box:\n    def __init__(self, v):\n        self.v = v\n    def get(self):\n        return self.v\n",
        "C08_clean_match": "def f(x):\n    match x:\n        case 1:\n            return 10\n        case _:\n            return 20\n",
        "C09_list_comp": "def f(xs):\n    return [x * x for x in xs if x > 0]\n",
        "C10_dict_accum": "def f(xs):\n    d = {}\n    for x in xs:\n        d[x] = d.get(x, 0) + 1\n    return d\n",
        "C11_fact_guarded_rec": "def fact(n):\n    if n <= 1:\n        return 1\n    return n * fact(n - 1)\n",
        "C12_str_format_literal": "def f(a, b):\n    return '{}={}'.format(a, b)\n",
        "C13_from_math_sqrt": "from math import sqrt\ndef f(x):\n    return sqrt(x * x)\n",
    }
    for name, src in clean_cases.items():
        taint_src = ("x",) if name.startswith("ORD_") else ()
        res = program_analysis.analyze_source(src, taint_sources=taint_src)
        assert res["status"] == "ANSWER" and res["output"]["safe"] is True, (name, res["certificate"]["findings"])
        assert res["authority_created"] is False, name
        assert program_analysis.gate_l4_candidate(src, taint_sources=taint_src)["passed"] is True, name
        inp = {"source": src, "taint_sources": list(taint_src)} if taint_src else {"source": src}
        assert all(program_analysis.verify_source_analysis(inp, res["output"], res["certificate"]).values()), name
