"""Unit tests for Wave 2 Slice B scientific organs #19-#23.

Covers schema/metadata contracts, lazy imports, mocked ImportError abstentions
(scipy, sympy, brotli), determinism, strict JSON / retention bounds, single-leaf
corruption refutation across all modes (mirroring test_genomes_library.py),
static hygiene, and real mathematical correctness using dev seeds 0..9 only.
"""
from __future__ import annotations

import builtins
import copy
import json
import math
from pathlib import Path
import random
import re
import subprocess
import sys

import pytest

from greg.cognition import contracts
from greg.cognition.genomes import (
    dynamical_queueing as g_dq,
    info_theory as g_it,
    symbolic_law as g_sl,
    temporal_check as g_tc,
    topology_transport as g_tt,
)
from greg.cognition.genomes.contract import GenomeError

REPO_ROOT = Path(__file__).resolve().parents[2]
SLICE_B_MODULES = (
    ("symbolic_law", g_sl, "solver.discovery.symbolic_law_sindy", "induce_symbolic_law", 3, "estimate", "statistical_estimate", "scipy", ("X", "y", "feature_names")),
    ("temporal_check", g_tc, "solver.verification.ltl_ctl_checker", "model_check_temporal", 3, "deductive", "exhaustive_check", None, ("states", "initial", "transitions", "labels", "formula")),
    ("info_theory", g_it, "solver.info.ncd_mdl_transfer_entropy", "analyze_info_theory", 3, "estimate", "statistical_estimate", None, ("mode", "x", "y")),
    ("topology_transport", g_tt, "solver.topology.homology_ot_gate", "analyze_topology_transport", 3, "estimate", "exact_calculation", "scipy", ("mode", "spec")),
    ("dynamical_queueing", g_dq, "solver.dynamical.sde_kingman_stability", "analyze_dynamical_queueing", 3, "prediction", "simulation", "scipy", ("mode", "spec")),
)
SLICE_B_FILES = [
    REPO_ROOT / "greg/cognition/symbolic_law.py",
    REPO_ROOT / "greg/cognition/genomes/symbolic_law.py",
    REPO_ROOT / "greg/cognition/temporal_check.py",
    REPO_ROOT / "greg/cognition/genomes/temporal_check.py",
    REPO_ROOT / "greg/cognition/info_theory.py",
    REPO_ROOT / "greg/cognition/genomes/info_theory.py",
    REPO_ROOT / "greg/cognition/topology_transport.py",
    REPO_ROOT / "greg/cognition/genomes/topology_transport.py",
    REPO_ROOT / "greg/cognition/dynamical_queueing.py",
    REPO_ROOT / "greg/cognition/genomes/dynamical_queueing.py",
]


def _leaf_mutants(value, path=()):
    """Mirror test_genomes_library.py::_leaf_mutants."""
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


def _assert_all_leaf_mutants_refuted(item, data, out):
    assert out["status"] == "ANSWER"
    assert set(out) == {"output", "certificate", "status", "missing"}
    assert all(item.verify(data, out["output"], out["certificate"]).values())
    survivors = []
    for path, value in _leaf_mutants(out["output"]):
        if not path:
            continue
        forged = copy.deepcopy(out["output"])
        target = forged
        for k in path[:-1]:
            target = target[k]
        target[path[-1]] = value
        try:
            checks = item.verify(data, forged, out["certificate"])
            accepted = all(checks.values()) and bool(checks)
        except Exception:
            accepted = "raised"
        if accepted:
            survivors.append((path, value, accepted))
    assert not survivors, (item.genome.family, survivors)


def _block_import(monkeypatch, blocked: set[str]):
    real_import = builtins.__import__

    def _guarded(name, globals=None, locals=None, fromlist=(), level=0):
        root = name.split(".")[0]
        if root in blocked:
            raise ImportError(f"mocked missing {root}", name=root)
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _guarded)


# ------------------------------------------------------------------ contracts & hygiene
@pytest.mark.parametrize("family,mod,iid,op,layer,ep,ev,dep,req", SLICE_B_MODULES)
def test_genome_metadata_and_validation(family, mod, iid, op, layer, ep, ev, dep, req):
    assert len(mod.INTELLIGENCES) == 1
    item = mod.INTELLIGENCES[0]
    g = item.genome.validate()
    assert g.family == family
    assert g.intelligence_id == iid
    assert g.operation == op
    assert g.layer == layer
    assert g.epistemic_class == ep
    assert g.evidence_type == ev
    assert g.dependency == dep
    assert g.required_inputs == req
    assert g.authority_ceiling == "read_only"
    assert g.consequence_limit == "read_only"
    assert item.competitor_deployable is True
    assert item.instance_key is None
    # Passing zeroed placeholder required_inputs (as compiler.candidates / test_mind_status does) must abstain cleanly.
    zero_in = {k: 0 for k in req}
    res = item.solve(zero_in, {"latency_s": 5.0, "compute": 1000})
    assert res["status"] in ("ABSTAIN", "UNKNOWN")
    assert res["certificate"].get("authority_created") is False
    # Also forbid effect authority mutation.
    with pytest.raises(GenomeError):
        type(g)(**{**g.to_dict(), "authority_ceiling": "financial"}).validate()


def test_zero_heavy_top_level_imports():
    script = (
        "import sys; "
        "mods = ["
        "'greg.cognition.symbolic_law','greg.cognition.genomes.symbolic_law',"
        "'greg.cognition.temporal_check','greg.cognition.genomes.temporal_check',"
        "'greg.cognition.info_theory','greg.cognition.genomes.info_theory',"
        "'greg.cognition.topology_transport','greg.cognition.genomes.topology_transport',"
        "'greg.cognition.dynamical_queueing','greg.cognition.genomes.dynamical_queueing']; "
        "[__import__(m) for m in mods]; "
        "heavy = {'numpy','scipy','sympy','networkx','z3','ortools','brotli','hypothesis'}; "
        "loaded = sorted(heavy & set(sys.modules)); "
        "assert not loaded, f'heavy top-level imports: {loaded}'"
    )
    proc = subprocess.run([sys.executable, "-c", script], cwd=str(REPO_ROOT), capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr + proc.stdout


def test_static_hygiene_no_banned_ids_or_effect_calls():
    banned_grading = ("effective_graduations", "organ_stages", "graduation_report", "autonomy.graduated")
    banned_imports = re.compile(r"^\s*(?:import|from)\s+(subprocess|socket|urllib|http|requests|httpx|aiohttp)\b", re.M)
    for path in SLICE_B_FILES:
        text = path.read_text(encoding="utf-8")
        for token in banned_grading:
            assert not re.search(rf"\b{re.escape(token)}\b", text), (path, token)
        assert "evolution_routing" not in text, path
        assert not banned_imports.search(text), path
        assert not re.search(r"\b(?:eval|exec|sympify)\s*\(", text), path


@pytest.mark.parametrize("family,mod,_iid,_op,_l,_ep,_ev,_dep,_req", SLICE_B_MODULES)
def test_dev_seeds_determinism_json_retention_and_leaf_refutation(family, mod, _iid, _op, _l, _ep, _ev, _dep, _req):
    item = mod.INTELLIGENCES[0]
    answered = 0
    correct = 0
    for seed in range(10):
        data, truth = item.instance(seed)
        r1 = item.solve(data, {"latency_s": 5.0, "compute": 100000})
        r2 = item.solve(data, {"latency_s": 5.0, "compute": 100000})
        assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)
        assert r1["certificate"]["authority_created"] is False
        encoded = json.dumps(r1, allow_nan=False)
        assert len(encoded.encode("utf-8")) < 256 * 1024
        contracts.strict_data(r1["output"])
        contracts.strict_data(r1["certificate"])
        contracts.retained_data(r1["output"])
        contracts.retained_data(r1["certificate"])
        if r1["status"] == "ANSWER":
            answered += 1
            sc = item.score(data, truth, r1["output"])
            if sc["category"] == "correct":
                correct += 1
            if answered == 1:
                _assert_all_leaf_mutants_refuted(item, data, r1)
    assert answered >= 8
    min_correct = 9 if family == "symbolic_law" else answered
    assert correct >= min_correct, (family, correct, answered)


def test_mocked_dependency_unavailable_abstentions(monkeypatch):
    from greg.cognition import dynamical_queueing, info_theory, symbolic_law, topology_transport

    sl_data, _ = g_sl.instance(0)
    tt_data, _ = g_tt.instance(0)
    dq_data, _ = g_dq.instance(0)

    # Mock missing brotli: explicit brotli -> DEPENDENCY_UNAVAILABLE; auto -> zlib fallback with tag.
    _block_import(monkeypatch, {"brotli"})
    r_br = info_theory.normalized_compression_distance("abc" * 20, "abd" * 20, compressor="brotli")
    assert r_br["status"] == "ABSTAIN" and r_br["abstention_state"] == "DEPENDENCY_UNAVAILABLE"
    assert "brotli" in r_br["certificate"]["missing_dependency"]
    r_auto = info_theory.normalized_compression_distance("abc" * 20, "abd" * 20, compressor="auto")
    assert r_auto["status"] == "ANSWER" and r_auto["output"]["compressor"] == "zlib"
    assert r_auto["certificate"]["brotli_status"] == "DEPENDENCY_UNAVAILABLE"

    # Mock missing sympy: require_sympy=True -> DEPENDENCY_UNAVAILABLE; use_sympy=True -> tagged in certificate.
    _block_import(monkeypatch, {"sympy"})
    r_sp_req = symbolic_law.fit_symbolic_law(
        sl_data["X"], sl_data["y"], feature_names=sl_data["feature_names"],
        units=sl_data["units"], target_unit=sl_data["target_unit"], require_sympy=True,
    )
    assert r_sp_req["status"] == "ABSTAIN" and r_sp_req["abstention_state"] == "DEPENDENCY_UNAVAILABLE"
    assert "sympy" in r_sp_req["certificate"]["missing_dependency"]
    r_sp_opt = symbolic_law.fit_symbolic_law(
        sl_data["X"], sl_data["y"], feature_names=sl_data["feature_names"],
        units=sl_data["units"], target_unit=sl_data["target_unit"], use_sympy=True,
    )
    assert r_sp_opt["status"] == "ANSWER" and r_sp_opt["certificate"]["sympy_status"] == "DEPENDENCY_UNAVAILABLE"

    # Mock missing scipy: all scipy-dependent organs abstain cleanly with DEPENDENCY_UNAVAILABLE.
    _block_import(monkeypatch, {"scipy"})
    r_sl = g_sl.solve(sl_data, {})
    assert r_sl["status"] == "ABSTAIN" and r_sl["certificate"]["reason"] == "DEPENDENCY_UNAVAILABLE"
    r_tt = g_tt.solve(tt_data, {})
    assert r_tt["status"] == "ABSTAIN" and r_tt["certificate"]["reason"] == "DEPENDENCY_UNAVAILABLE"
    r_dq = g_dq.solve(dq_data, {})
    assert r_dq["status"] == "ABSTAIN" and r_dq["certificate"]["reason"] == "DEPENDENCY_UNAVAILABLE"
    assert dynamical_queueing.queueing_cliff(2.0, 3.0, 1)["abstention_state"] == "DEPENDENCY_UNAVAILABLE"
    assert topology_transport.persistent_homology_01([[0, 0], [1, 0], [0, 1]])["abstention_state"] == "DEPENDENCY_UNAVAILABLE"


# ------------------------------------------------------------------ #19 symbolic_law
def test_symbolic_law_dimensional_filtering_ratios_sympy_and_abstentions():
    from greg.cognition import symbolic_law

    # Kinetic energy with dimensional filtering.
    data, _ = g_sl.instance(0)
    res = symbolic_law.fit_symbolic_law(
        data["X"], data["y"],
        feature_names=data["feature_names"],
        units=data["units"],
        target_unit=data["target_unit"],
        use_sympy=True,
    )
    assert res["status"] == "ANSWER"
    assert res["output"]["terms"] == ["m*v^2"]
    assert abs(res["output"]["coefficients"][0] - 0.5) < 0.02
    assert res["output"]["intercept"] == 0.0
    assert res["certificate"]["units_checked"] is True
    assert res["certificate"]["sympy_status"] == "OK"
    assert "m*v**2" in res["certificate"]["sympy_canonical"]
    assert all(symbolic_law.verify_symbolic_law(data, res["output"], res["certificate"]).values())

    # Inject dimensionally invalid term -> verifier must refute.
    forged = copy.deepcopy(res["output"])
    forged["terms"] = ["m*t"]
    assert not symbolic_law.verify_symbolic_law(data, forged, res["certificate"])["dimensional_units_valid"]

    # Negative exponent ratio discovery: v = d / t.
    rng = random.Random(191)
    Xr, yr = [], []
    for _ in range(30):
        d = rng.uniform(1.0, 10.0)
        t = rng.uniform(0.5, 5.0)
        Xr.append([d, t])
        yr.append(2.5 * d / t)
    r_ratio = symbolic_law.fit_symbolic_law(
        Xr, yr,
        feature_names=["d", "t"],
        units={"d": {"m": 1}, "t": {"s": 1}},
        target_unit={"m": 1, "s": -1},
        max_degree=2,
    )
    assert r_ratio["status"] == "ANSWER"
    assert r_ratio["output"]["terms"] == ["d*t^-1"]
    assert abs(r_ratio["output"]["coefficients"][0] - 2.5) < 1e-6

    # Abstentions: too few samples, rank-deficient raw X, zero unit-valid terms, non-finite.
    assert symbolic_law.fit_symbolic_law([[1.0], [2.0]], [1.0, 2.0], feature_names=["x"])["status"] == "ABSTAIN"
    assert symbolic_law.fit_symbolic_law(
        [[i, 2 * i] for i in range(1, 12)], [float(i) for i in range(1, 12)], feature_names=["a", "b"]
    )["status"] == "ABSTAIN"
    assert symbolic_law.fit_symbolic_law(
        data["X"], data["y"], feature_names=data["feature_names"],
        units=data["units"], target_unit={"A": 3},
    )["status"] == "ABSTAIN"
    bad_y = list(data["y"])
    bad_y[0] = float("nan")
    assert symbolic_law.fit_symbolic_law(data["X"], bad_y, feature_names=data["feature_names"])["status"] == "ABSTAIN"
    # Safe parser rejects injection strings.
    assert symbolic_law.parse_term("__import__('os').system('id')", ("x",)) is None


# ------------------------------------------------------------------ #20 temporal_check
def test_temporal_check_ltl_ctl_lassos_and_abstentions():
    from greg.cognition import temporal_check

    # Response property G(req -> F ack): violated by req looping forever without ack.
    states = ["idle", "req", "wait", "ack"]
    trans = {"idle": ["req"], "req": ["wait"], "wait": ["wait", "ack"], "ack": ["idle"]}
    labels = {"idle": [], "req": ["req"], "wait": [], "ack": ["ack"]}
    formula_resp = {"op": "G", "arg": {"op": "implies", "left": "req", "right": {"op": "F", "arg": "ack"}}}
    r_bad = temporal_check.check_temporal_model(states, ["idle"], trans, labels, formula=formula_resp)
    assert r_bad["status"] == "ANSWER" and r_bad["output"]["verdict"] == "VIOLATED"
    assert r_bad["output"]["trace_stem"] == ["idle", "req", "wait"]
    assert r_bad["output"]["trace_cycle"] == ["wait"]
    assert all(temporal_check.verify_temporal_result(
        {"states": states, "initial": ["idle"], "transitions": trans, "labels": labels, "formula": formula_resp},
        r_bad["output"], r_bad["certificate"]
    ).values())

    # Fix wait -> ack directly: response holds!
    trans_ok = {"idle": ["req"], "req": ["wait"], "wait": ["ack"], "ack": ["idle"]}
    r_ok = temporal_check.check_temporal_model(states, ["idle"], trans_ok, labels, formula=formula_resp)
    assert r_ok["status"] == "ANSWER" and r_ok["output"]["verdict"] == "SATISFIED"
    assert all(temporal_check.verify_temporal_result(
        {"states": states, "initial": ["idle"], "transitions": trans_ok, "labels": labels, "formula": formula_resp},
        r_ok["output"], r_ok["certificate"]
    ).values())

    # LTL Until: ready U settled.
    u_data = {
        "states": ["s0", "s1", "s2"],
        "initial": ["s0"],
        "transitions": {"s0": ["s1"], "s1": ["s2"], "s2": ["s2"]},
        "labels": {"s0": ["ready"], "s1": ["ready"], "s2": ["settled"]},
        "formula": {"op": "U", "left": "ready", "right": "settled"},
    }
    r_u = g_tc.solve(u_data, {})
    assert r_u["output"]["verdict"] == "SATISFIED"
    _assert_all_leaf_mutants_refuted(g_tc.INTELLIGENCES[0], u_data, r_u)

    # CTL operators: AF, EF, EG, EX, AX, EU, AU.
    for ctl_f, expected in [
        ({"op": "AF", "arg": "settled"}, "SATISFIED"),
        ({"op": "EF", "arg": "settled"}, "SATISFIED"),
        ({"op": "EX", "arg": "ready"}, "SATISFIED"),
        ({"op": "AX", "arg": "ready"}, "SATISFIED"),
        ({"op": "EG", "arg": "ready"}, "VIOLATED"),
        ({"op": "EU", "left": "ready", "right": "settled"}, "SATISFIED"),
        ({"op": "AU", "left": "ready", "right": "settled"}, "SATISFIED"),
    ]:
        cd = dict(u_data, formula=ctl_f)
        rc = g_tc.solve(cd, {})
        assert rc["output"]["verdict"] == expected, (ctl_f, rc)
        assert all(g_tc.verify(cd, rc["output"], rc["certificate"]).values())

    # Forged invalid edge in lasso refuted.
    bad_trace = dict(r_bad["output"], trace_stem=["idle", "ack", "wait"])
    assert not temporal_check.verify_temporal_result(
        {"states": states, "initial": ["idle"], "transitions": trans, "labels": labels, "formula": formula_resp},
        bad_trace, r_bad["certificate"]
    )["trace_valid"]

    # Abstentions: max_states exceeded, mixed CTL/LTL, malformed AST.
    assert temporal_check.check_temporal_model(
        states, ["idle"], trans, labels, formula="deadlock_free", max_states=2
    )["status"] == "ABSTAIN"
    assert temporal_check.check_temporal_model(
        states, ["idle"], trans, labels, formula={"op": "AG", "arg": {"op": "F", "arg": "ack"}}
    )["status"] == "ABSTAIN"
    assert temporal_check.check_temporal_model(
        states, ["idle"], trans, labels, formula={"op": "BOGUS", "arg": "ack"}
    )["status"] == "ABSTAIN"


# ------------------------------------------------------------------ #21 info_theory
def test_info_theory_ncd_mdl_and_nonlinear_te():
    from greg.cognition import info_theory

    # NCD: similar structured strings closer than unrelated pseudo-random string.
    a = ("token-alpha-beta-gamma-0123-" * 30).encode()
    b = ("token-alpha-beta-gamma-0123-" * 27 + "delta-9999-" * 3).encode()
    rng = random.Random(211)
    c = bytes(rng.randrange(256) for _ in range(len(a)))
    r_sim = info_theory.normalized_compression_distance(a, b, compressor="auto")
    r_dif = info_theory.normalized_compression_distance(a, c, compressor="auto")
    assert r_sim["status"] == "ANSWER" and r_dif["status"] == "ANSWER"
    assert r_sim["output"]["ncd"] < r_dif["output"]["ncd"]
    assert r_sim["output"]["compressor"] == "brotli"
    r_zlib = info_theory.normalized_compression_distance(a, b, compressor="zlib")
    assert r_zlib["output"]["compressor"] == "zlib"
    _assert_all_leaf_mutants_refuted(g_it.INTELLIGENCES[0], {"mode": "ncd", "x": a.decode(), "y": b.decode(), "compressor": "zlib"}, g_it.solve({"mode": "ncd", "x": a.decode(), "y": b.decode(), "compressor": "zlib"}, {}))

    # Two-part MDL exact sum & bytes mode.
    mdl_in = {"mode": "mdl", "x": 120.0, "y": 480.0, "raw_bits": 1200.0}
    r_mdl = g_it.solve(mdl_in, {})
    assert r_mdl["output"] == {"model_bits": 120.0, "residual_bits": 480.0, "total_mdl_bits": 600.0, "compression_ratio": 2.0}
    _assert_all_leaf_mutants_refuted(g_it.INTELLIGENCES[0], mdl_in, r_mdl)

    # Nonlinear lead-lag TE: symmetric quadratic coupling (zero linear correlation, strong X->Y TE).
    te_data, _ = g_it.instance(0)
    r_te = g_it.solve(te_data, {})
    assert r_te["output"]["direction"] == "X->Y"
    assert r_te["output"]["te_xy"] > r_te["output"]["te_yx"] + 0.1
    assert r_te["output"]["p_value_xy"] <= 0.05
    # Verify baseline Pearson misses the nonlinear quadratic coupling.
    xs, ys = te_data["x"][:-1], te_data["y"][1:]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    corr = sum((u - mx) * (v - my) for u, v in zip(xs, ys)) / math.sqrt(sum((u - mx) ** 2 for u in xs) * sum((v - my) ** 2 for v in ys))
    assert abs(corr) < 0.25

    # Independent series -> UNRESOLVED.
    rng2 = random.Random(212)
    ix = [rng2.gauss(0, 1) for _ in range(120)]
    iy = [rng2.gauss(0, 1) for _ in range(120)]
    r_ind = info_theory.transfer_entropy(ix, iy, permutations=80, seed=3)
    assert r_ind["output"]["direction"] == "UNRESOLVED"

    # Abstentions.
    assert info_theory.normalized_compression_distance("", "abc")["status"] == "ABSTAIN"
    assert info_theory.transfer_entropy([1.0] * 10, [2.0] * 10)["status"] == "ABSTAIN"
    assert info_theory.transfer_entropy([1.0] * 20, [2.0] * 21)["status"] == "ABSTAIN"


# ------------------------------------------------------------------ #22 topology_transport
def test_topology_transport_circle_vs_blob_and_ot_highs():
    from greg.cognition import topology_transport

    # Circle (seed 0): Betti_1 == 1 and 1 significant loop.
    d_circ, _ = g_tt.instance(0)
    r_circ = g_tt.solve(d_circ, {})
    assert r_circ["output"]["betti_0"] == 1
    assert r_circ["output"]["betti_1"] == 1
    assert r_circ["output"]["significant_loops"] == 1
    assert r_circ["output"]["max_h1_lifetime"] > 0.8
    assert r_circ["output"]["shift_detected"] is True
    assert r_circ["output"]["marginal_error"] <= 1e-4
    # Compare Sinkhorn cost against exact HiGHS LP cost embedded in certificate.
    exact_lp = r_circ["certificate"]["ot"]["exact_lp_cost"]
    assert exact_lp is not None
    assert abs(r_circ["output"]["transport_cost"] - exact_lp) < 0.25
    assert all(g_tt.verify(d_circ, r_circ["output"], r_circ["certificate"]).values())

    # Blob (seed 1): Betti_1 == 0 and no significant loop, no shift.
    d_blob, _ = g_tt.instance(1)
    r_blob = g_tt.solve(d_blob, {})
    assert r_blob["output"]["betti_0"] == 1
    assert r_blob["output"]["betti_1"] == 0
    assert r_blob["output"]["significant_loops"] == 0
    assert r_blob["output"]["shift_detected"] is False
    assert all(g_tt.verify(d_blob, r_blob["output"], r_blob["certificate"]).values())

    # 1D exact Wasserstein shift check + leaf refutation.
    d_1d = {"mode": "ot", "spec": {"p_samples": [0.0, 0.1, 0.2, 0.3], "q_samples": [2.0, 2.1, 2.2, 2.3], "shift_threshold": 0.5}}
    r_1d = g_tt.solve(d_1d, {})
    assert abs(r_1d["output"]["transport_cost"] - 2.0) < 1e-9
    assert r_1d["output"]["shift_detected"] is True
    _assert_all_leaf_mutants_refuted(g_tt.INTELLIGENCES[0], d_1d, r_1d)

    # Abstentions: < 3 points, > 48 points, negative weights, Sinkhorn non-convergence.
    assert topology_transport.persistent_homology_01([[0.0, 0.0], [1.0, 0.0]])["status"] == "ABSTAIN"
    assert topology_transport.persistent_homology_01([[float(i), 0.0] for i in range(49)])["status"] == "ABSTAIN"
    assert topology_transport.optimal_transport_shift([0.0, 1.0], [0.0, 1.0], weights_p=[-1.0, 2.0])["status"] == "ABSTAIN"
    nonconv = topology_transport.optimal_transport_shift(
        [[0.0, 0.0], [1.0, 0.0], [0.5, 0.2], [2.0, 3.0]],
        [[0.0, 0.5], [0.2, 0.1], [1.1, 0.2], [2.1, 2.9]],
        weights_p=[0.6, 0.2, 0.1, 0.1],
        weights_q=[0.1, 0.1, 0.2, 0.6],
        reg=0.01,
        max_iter=10,
    )
    assert nonconv["status"] == "UNKNOWN"

    # Forged eval_radius=0.0 + betti_1=0 on noisy circle must be rejected.
    d_h = {"mode": "homology", "spec": {"points": d_circ["spec"]["points"]}}
    r_h = g_tt.solve(d_h, {})
    assert r_h["output"]["betti_1"] == 1
    bad_h_out = dict(r_h["output"], betti_0=len(d_h["spec"]["points"]), betti_1=0)
    bad_h_cert = dict(r_h["certificate"], eval_radius=0.0)
    chk_h = g_tt.verify(d_h, bad_h_out, bad_h_cert)
    assert chk_h["persistence_verified"] is False
    assert not all(chk_h.values())

    # Forged weights_p/weights_q/cost_matrix on explicit cost_matrix OT spec must be rejected.
    d_ot = {
        "mode": "ot",
        "spec": {
            "p_samples": [[0.0], [1.0]],
            "q_samples": [[0.0], [1.0]],
            "weights_p": [0.9, 0.1],
            "weights_q": [0.1, 0.9],
            "cost_matrix": [[0.0, 10.0], [10.0, 0.0]],
            "shift_threshold": 0.5,
        },
    }
    r_ot = g_tt.solve(d_ot, {})
    assert r_ot["output"]["shift_detected"] is True
    assert all(g_tt.verify(d_ot, r_ot["output"], r_ot["certificate"]).values())
    forged_ot_out = {"transport_cost": 0.0, "marginal_error": 0.0, "shift_detected": False}
    forged_ot_cert = {
        **r_ot["certificate"],
        "weights_p": [1.0, 0.0],
        "weights_q": [1.0, 0.0],
        "cost_matrix": [[0.0, 0.0], [0.0, 0.0]],
        "transport_plan": [[1.0, 0.0], [0.0, 0.0]],
    }
    chk_ot = g_tt.verify(d_ot, forged_ot_out, forged_ot_cert)
    assert chk_ot["ot_plan_nonneg_and_marginals"] is False
    assert chk_ot["ot_cost_recomputed"] is False
    assert not all(chk_ot.values())

    ragged_cert = {**r_ot["certificate"], "transport_plan": [[0.9], [0.1, 0.0]]}
    assert g_tt.verify(d_ot, r_ot["output"], ragged_cert) == {"ot_plan_shape": False}



# ------------------------------------------------------------------ #23 dynamical_queueing
def test_dynamical_queueing_cliff_lyapunov_and_sde():
    from greg.cognition import dynamical_queueing

    # Exact M/M/1 check (c=1, ca=1, cs=1): Wq = rho / (mu * (1 - rho)).
    d_mm1 = {"mode": "queueing", "spec": {"arrival_rate": 1.6, "service_rate": 2.0, "servers": 1, "ca": 1.0, "cs": 1.0}}
    r_mm1 = g_dq.solve(d_mm1, {})
    assert abs(r_mm1["output"]["rho"] - 0.8) < 1e-9
    assert abs(r_mm1["output"]["erlang_c_wq"] - 2.0) < 1e-9
    assert abs(r_mm1["output"]["kingman_wq"] - 2.0) < 1e-9
    assert r_mm1["output"]["cliff_warning"] is False

    # Warning cliff rho >= 0.85.
    r_warn = dynamical_queueing.queueing_cliff(1.8, 2.0, 1)
    assert r_warn["output"]["stability"] == "WARNING_CLIFF" and r_warn["output"]["cliff_warning"] is True

    # Unstable overloaded rho >= 1.0 -> NO inf/NaN!
    d_over = {"mode": "queueing", "spec": {"arrival_rate": 6.5, "service_rate": 2.0, "servers": 3, "ca": 1.0, "cs": 1.0}}
    r_over = g_dq.solve(d_over, {})
    assert r_over["status"] == "ANSWER"
    assert r_over["output"]["stability"] == "UNSTABLE_OVERLOADED"
    assert r_over["output"]["erlang_c_wq"] is None
    assert r_over["output"]["kingman_wq"] is None
    assert r_over["output"]["cliff_warning"] is True
    json.dumps(r_over, allow_nan=False)
    _assert_all_leaf_mutants_refuted(g_dq.INTELLIGENCES[0], d_over, r_over)

    # Continuous & discrete Lyapunov stability + SPD certification + forged non-SPD P refutation.
    d_cont = {"mode": "stability", "spec": {"A": [[-2.0, 0.5], [-0.3, -1.0]], "system_mode": "continuous"}}
    r_cont = g_dq.solve(d_cont, {})
    assert r_cont["output"]["stability"] == "ASYMPTOTICALLY_STABLE"
    assert r_cont["output"]["spd_certified"] is True
    assert r_cont["output"]["lyapunov_min_eig"] > 0.0
    assert r_cont["output"]["lyapunov_residual"] < 1e-8
    _assert_all_leaf_mutants_refuted(g_dq.INTELLIGENCES[0], d_cont, r_cont)
    bad_cert = copy.deepcopy(r_cont["certificate"])
    bad_cert["lyapunov_P"] = [[-1.0, 0.0], [0.0, -1.0]]
    assert not g_dq.verify(d_cont, r_cont["output"], bad_cert)["lyapunov_spd_cholesky"]

    d_disc = {"mode": "stability", "spec": {"A": [[0.5, 0.2], [-0.1, 0.4]], "system_mode": "discrete"}}
    r_disc = g_dq.solve(d_disc, {})
    assert r_disc["output"]["stability"] == "ASYMPTOTICALLY_STABLE"
    assert r_disc["output"]["spd_certified"] is True
    assert r_disc["output"]["lyapunov_residual"] < 1e-8
    assert all(g_dq.verify(d_disc, r_disc["output"], r_disc["certificate"]).values())

    # Jump-diffusion fat tail vs zero-jump diffusion + leaf refutation.
    d_sde = {"mode": "sde", "spec": {"x0": 0.0, "t_end": 1.0, "steps": 60, "paths": 128, "drift_type": "ou", "theta": 1.0, "mu": 0.0, "sigma": 0.1, "jump_rate": 2.0, "jump_mean": 0.5, "jump_std": 0.8, "tail_threshold": 1.0, "seed": 4}}
    d_no_j = {"mode": "sde", "spec": {**d_sde["spec"], "jump_rate": 0.0}}
    r_sde = g_dq.solve(d_sde, {})
    r_no_j = g_dq.solve(d_no_j, {})
    assert r_sde["output"]["max_excursion"] > r_no_j["output"]["max_excursion"]
    assert r_sde["output"]["variance"] > r_no_j["output"]["variance"]
    _assert_all_leaf_mutants_refuted(g_dq.INTELLIGENCES[0], d_sde, r_sde)

    # Abstentions.
    assert dynamical_queueing.check_stability([[1.0, 2.0]])["status"] == "ABSTAIN"
    assert dynamical_queueing.check_stability([[0.0] * 17 for _ in range(17)])["status"] == "ABSTAIN"
    assert dynamical_queueing.simulate_jump_diffusion({"steps": 1000, "paths": 500})["status"] == "ABSTAIN"
