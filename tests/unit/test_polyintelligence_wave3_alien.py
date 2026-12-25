"""Unit tests for Wave 3 Slice C: Alien Computational Substrates (#29-#33)."""
from __future__ import annotations

import ast
import copy
import hashlib
import importlib
import json
from pathlib import Path
import re
import sys

import pytest

from developmental import symbiosoup_stage_b as ss
from greg.cognition import difflogic, fast_weights, hyperdimensional, wasm_metabolism
from greg.cognition.genomes import (
    active_inference as ai_v1,
    active_inference_v2 as ai_v2,
    difflogic_genome,
    fast_weights_genome,
    hyperdimensional_genome,
    wasm_metabolism_genome,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
GENOME_ITEMS = {
    "hyperdimensional": hyperdimensional_genome.EXECUTABLE,
    "fast_weights": fast_weights_genome.EXECUTABLE,
    "difflogic": difflogic_genome.EXECUTABLE,
    "meta_active_inference_v2": ai_v2.EXECUTABLE,
    "wasm_metabolism": wasm_metabolism_genome.EXECUTABLE,
}
NEW_NON_TEST_FILES = [
    REPO_ROOT / "greg/cognition/hyperdimensional.py",
    REPO_ROOT / "greg/cognition/fast_weights.py",
    REPO_ROOT / "greg/cognition/difflogic.py",
    REPO_ROOT / "greg/cognition/wasm_metabolism.py",
    REPO_ROOT / "greg/cognition/genomes/active_inference_v2.py",
    REPO_ROOT / "greg/cognition/genomes/hyperdimensional_genome.py",
    REPO_ROOT / "greg/cognition/genomes/fast_weights_genome.py",
    REPO_ROOT / "greg/cognition/genomes/difflogic_genome.py",
    REPO_ROOT / "greg/cognition/genomes/wasm_metabolism_genome.py",
    REPO_ROOT / "developmental/symbiosoup_stage_b.py",
]


def _leaf_mutants(value, path=()):
    """Mirror tests/unit/test_genomes_library.py:_leaf_mutants exactly."""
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


# ------------------------------------------------------------------ Shared governance & genome contract checks
def test_all_five_genomes_satisfy_contracts_and_lazy_imports():
    banned_re = re.compile(
        r"\b(effective_graduations|organ_stages|graduation_report|evolution_routing)\b|autonomy\.graduated"
    )
    heavy = {"numpy", "scipy", "networkx", "ortools", "z3", "wasmtime", "brotli"}
    for path in NEW_NON_TEST_FILES:
        src = path.read_text(encoding="utf-8")
        assert not banned_re.search(src), f"banned identifier in {path}"
        tree = ast.parse(src)
        top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
        names = {a.name.split(".")[0] for n in top for a in n.names} | {
            n.module.split(".")[0] for n in top if isinstance(n, ast.ImportFrom) and n.module
        }
        assert not (names & heavy), f"heavy top-level import {names & heavy} in {path}"

    seen_ids, seen_ops = set(), set()
    for family, item in GENOME_ITEMS.items():
        g = item.genome.validate()
        assert g.family == family
        assert g.intelligence_id not in seen_ids
        assert g.operation not in seen_ops
        seen_ids.add(g.intelligence_id)
        seen_ops.add(g.operation)
        assert item.competitor_deployable is True
        assert g.authority_ceiling == g.consequence_limit == "read_only"
        assert g.epistemic_class != "physical"
        assert g.evidence_type not in ("simulation", "control_trace", "developmental_trace")


@pytest.mark.parametrize("family", sorted(GENOME_ITEMS))
def test_every_single_leaf_mutant_is_refuted_by_independent_verifier(family):
    item = GENOME_ITEMS[family]
    out = None
    data = None
    for seed in range(10):
        data, truth = item.instance(seed)
        out = item.solve(data, {"latency_s": 5.0, "compute": 100000})
        if out["status"] == "ANSWER":
            break
    assert out is not None and out["status"] == "ANSWER", family
    json.dumps(data, allow_nan=False)
    json.dumps(out["output"], allow_nan=False)
    json.dumps(out["certificate"], allow_nan=False)
    checks = item.verify(data, out["output"], out["certificate"])
    assert checks and all(checks.values()), (family, checks)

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
            verdict = item.verify(data, forged, out["certificate"])
            accepted = bool(verdict) and all(verdict.values())
        except Exception:
            accepted = "raised"
        if accepted:
            survivors.append((path, accepted))
    assert not survivors, (family, survivors[:10])


# ------------------------------------------------------------------ #29 HDC / VSA
def test_hdc_primitives_and_resonator_cleanup():
    dim = 10_000
    a = hyperdimensional.make_hypervector("alpha", dim=dim, codebook_seed=42, mode="bipolar")
    b = hyperdimensional.make_hypervector("beta", dim=dim, codebook_seed=42, mode="bipolar")
    c = hyperdimensional.make_hypervector("gamma", dim=dim, codebook_seed=42, mode="bipolar")
    assert hyperdimensional.cosine_similarity(hyperdimensional.unbind(hyperdimensional.bind(a, b), a), b) == pytest.approx(1.0)
    p = hyperdimensional.permute(a, shift=3)
    assert abs(hyperdimensional.cosine_similarity(p, a)) < 0.08
    assert hyperdimensional.cosine_similarity(hyperdimensional.permute(p, shift=-3), a) == pytest.approx(1.0)
    bun = hyperdimensional.bundle([a, b, c], mode="bipolar")
    assert hyperdimensional.cosine_similarity(bun, a) > 0.4

    # Resonator factors a bound triple back into its constituent symbols.
    cb1 = {f"f1_{i}": hyperdimensional.make_hypervector(f"f1_{i}", dim=dim, codebook_seed=7) for i in range(6)}
    cb2 = {f"f2_{i}": hyperdimensional.make_hypervector(f"f2_{i}", dim=dim, codebook_seed=7) for i in range(6)}
    cb3 = {f"f3_{i}": hyperdimensional.make_hypervector(f"f3_{i}", dim=dim, codebook_seed=7) for i in range(6)}
    composite = hyperdimensional.bind(hyperdimensional.bind(cb1["f1_2"], cb2["f2_5"]), cb3["f3_1"])
    res = hyperdimensional.cleanup_resonator(composite, [cb1, cb2, cb3], max_iters=25)
    assert res["selected_symbols"] == ["f1_2", "f2_5", "f3_1"]
    assert res["composite_cosine"] == pytest.approx(1.0)


@pytest.mark.parametrize("seed", range(10))
def test_hdc_10k_analogy_recovers_under_30pct_noise(seed):
    data, truth = hyperdimensional.instance(seed)
    data = dict(data, dim=10_000, noise_rate=0.30)
    out = hyperdimensional.solve(data, {})
    assert out["status"] == "ANSWER", out["missing"]
    assert out["output"]["predicted_symbol"] == truth["target_symbol"]
    assert out["output"]["query_hamming_ratio"] == pytest.approx(0.30, abs=1e-6)
    checks = hyperdimensional.verify(data, out["output"], out["certificate"])
    assert all(checks.values()), checks


def test_hdc_abstentions():
    data, _ = hyperdimensional.instance(0)
    assert hyperdimensional.solve(dict(data, dim=128), {})["status"] == "ABSTAIN"
    assert hyperdimensional.solve(dict(data, dim=25_000), {})["status"] == "ABSTAIN"
    assert hyperdimensional.solve(dict(data, symbols=["a", "a"]), {})["status"] == "ABSTAIN"
    assert hyperdimensional.solve(dict(data, min_margin=0.99), {})["status"] == "UNKNOWN"


# ------------------------------------------------------------------ #30 MesaNet Anchored RLS Fast Weights
def test_fast_weights_matches_normal_equations_rcdl_and_rollback():
    # Seed 0: mild drift accepted; Seed 1: large shift rolls back to W_0; Seed 2: RCDL novelty slot pulse.
    for seed in range(6):
        data, _ = fast_weights.instance(seed)
        out = fast_weights.solve(data, {})
        assert out["status"] == "ANSWER", out["missing"]
        checks = fast_weights.verify(data, out["output"], out["certificate"])
        assert all(checks.values()), (seed, checks)
        if seed % 3 == 0:
            assert out["output"]["rolled_back"] is False
            assert out["output"]["anchor_drift"] <= 0.02
            assert out["output"]["final_residual_mse"] <= out["output"]["baseline_mse"]
        elif seed % 3 == 1:
            assert out["output"]["rolled_back"] is True
            assert out["output"]["weights"] == data["W_0"]
            assert out["output"]["trigger_drift"] > 0.02
            assert out["output"]["anchor_drift"] == pytest.approx(0.0, abs=1e-12)
        else:
            assert out["output"]["rolled_back"] is False
            assert out["output"]["slot_count"] >= 1
            assert out["certificate"]["rcdl_slots"]

    # Check leaf mutation on rollback seed too!
    rb_data, _ = fast_weights.instance(1)
    rb_out = fast_weights.solve(rb_data, {})
    for path, val in _leaf_mutants(rb_out["output"]):
        forged = copy.deepcopy(rb_out["output"])
        t = forged
        for k in path[:-1]:
            t = t[k]
        t[path[-1]] = val
        assert not all(fast_weights.verify(rb_data, forged, rb_out["certificate"]).values()), path


def test_fast_weights_multi_output_and_abstentions():
    data = {
        "X": [[1.0, 0.2], [-0.5, 1.0], [0.8, -0.4], [0.3, 0.7]],
        "Y": [[1.0, -0.5], [0.4, 0.8], [0.2, -0.7], [0.9, 0.4]],
        "W_0": [[1.0, -0.5], [0.5, 0.8]],
        "lam": 20.0,
        "novelty_threshold": 0.1,
        "max_anchor_drift": 0.05,
    }
    out = fast_weights.solve(data, {})
    assert out["status"] == "ANSWER"
    assert all(fast_weights.verify(data, out["output"], out["certificate"]).values())
    assert fast_weights.solve(dict(data, lam=0.0), {})["status"] == "ABSTAIN"
    assert fast_weights.solve(dict(data, X=[[1.0], [1.0, 2.0]]), {})["status"] == "ABSTAIN"
    assert fast_weights.solve(dict(data, X=[]), {})["status"] == "ABSTAIN"
    assert fast_weights.solve(dict(data, X=[[float("nan"), 1.0]]), {})["status"] == "ABSTAIN"
    big_d = {"X": [[0.1] * 65], "Y": [[0.1]], "W_0": [[0.0]] * 65, "lam": 1.0}
    assert fast_weights.solve(big_d, {})["status"] == "ABSTAIN"


# ------------------------------------------------------------------ #31 DiffLogic uint64 circuits
@pytest.mark.parametrize("seed", range(6))
def test_difflogic_synthesizes_exact_uint64_circuits(seed):
    data, truth = difflogic.instance(seed)
    out = difflogic.solve(data, {})
    assert out["status"] == "ANSWER", (truth["name"], out["missing"])
    o = out["output"]
    assert o["exact_equivalence"] is True
    assert o["zero_float_ops"] is True
    assert o["compiled_mask"] == truth["target_mask"]
    assert o["matched_rows"] == (1 << data["n_vars"])
    checks = difflogic.verify(data, o, out["certificate"])
    assert all(checks.values()), (truth["name"], checks)
    assert difflogic.eval_circuit_uint64(o["gates"], o["output_wire"], data["n_vars"]) == truth["target_mask"]


def test_difflogic_all_16_ops_and_rejections():
    # Every op_id 0..15 compiles and verifies cleanly as a 2-input truth table.
    for op_id in range(16):
        bits = [(op_id >> r) & 1 for r in range(4)]
        data = {"n_vars": 2, "target_bits": bits}
        out = difflogic.solve(data, {})
        assert out["status"] == "ANSWER"
        assert all(difflogic.verify(data, out["output"], out["certificate"]).values())

    # Verifier rejects floats, cyclic wire refs, and op_id=16.
    data, _ = difflogic.instance(0)
    out = difflogic.solve(data, {})
    float_forged = copy.deepcopy(out["output"])
    float_forged["gates"][0][0] = 0.0
    assert not all(difflogic.verify(data, float_forged, out["certificate"]).values())
    cyclic = copy.deepcopy(out["output"])
    cyclic["gates"][0][0] = data["n_vars"]  # self-reference!
    assert not all(difflogic.verify(data, cyclic, out["certificate"]).values())
    bad_op = copy.deepcopy(out["output"])
    bad_op["gates"][0][2] = 16
    assert not all(difflogic.verify(data, bad_op, out["certificate"]).values())

    # Abstentions.
    assert difflogic.solve({"n_vars": 7, "target_bits": [0] * 128}, {})["status"] == "ABSTAIN"
    assert difflogic.solve({"n_vars": 2, "target_bits": [0, 1, 0]}, {})["status"] == "ABSTAIN"
    assert difflogic.solve({"n_vars": 2, "target_bits": [0, 2, 0, 1]}, {})["status"] == "ABSTAIN"


# ------------------------------------------------------------------ #32 active_inference_v2
def test_active_inference_v2_kl_identity_and_distinct_dispatch():
    # Ensure zero collision with v1 required_inputs.
    assert set(ai_v2.EXECUTABLE.genome.required_inputs).isdisjoint(ai_v1.INTELLIGENCES[0].genome.required_inputs)

    for seed in range(10):
        data, truth = ai_v2.instance(seed)
        out = ai_v2.solve(data, {})
        assert out["status"] == "ANSWER"
        o = out["output"]
        assert o["mi_double_count_absent"] is True
        assert o["max_identity_gap"] <= 1e-9
        for r, a, e, m, g in zip(
            o["policy_risk_kl"],
            o["policy_ambiguity_h"],
            o["policy_extrinsic"],
            o["policy_mutual_info"],
            o["policy_efes"],
        ):
            assert abs((r + a) - (e - m)) <= 1e-9
            assert abs(g - (r + a)) <= 1e-9
        assert o["best_policy_index"] == truth["best_policy_index"]
        assert all(ai_v2.verify(data, o, out["certificate"]).values())


def test_active_inference_v2_honest_duel_and_abstentions():
    duel = ai_v2.duel_vs_bayes_lookahead2(seeds=range(10))
    # Honest report: at equal H=2 without double-counting, v2 ties bayes_lookahead2 (0 wins, 0 losses, 10 ties).
    assert duel["v2_h2_vs_bayes_lookahead2"] == {"wins": 0, "losses": 0, "ties": 10}
    assert duel["promote_v2_h2"] is False
    assert duel["wrongs"]["v2_h2"] == 0
    assert duel["wrongs"]["v2_h3"] == 0
    assert duel["mean_regret_over_L"]["v2_h2"] < duel["mean_regret_over_L"]["v1"]

    # Escalation cheaper than any test: v2 escalates immediately (unlike v1's over-testing bug).
    tiny_data, _ = ai_v1.instance(0)
    cheap_esc = dict(tiny_data, escalation_cost=0.5)
    v2_res = ai_v2.solve_diagnosis(cheap_esc, horizon=2)
    assert v2_res["policy"] == {"escalate": True}
    assert v2_res["expected_loss"] == pytest.approx(0.5)

    # Abstentions: non-stochastic A, unnormalized C, infinite KL.
    bad, _ = ai_v2.instance(0)
    bad_a = copy.deepcopy(bad)
    bad_a["A"][0][0] += 0.2
    assert ai_v2.solve(bad_a, {})["status"] == "ABSTAIN"
    bad_c = copy.deepcopy(bad)
    bad_c["C"] = [0.5, 0.5, 0.5]
    assert ai_v2.solve(bad_c, {})["status"] == "ABSTAIN"
    inf_kl = copy.deepcopy(bad)
    inf_kl["C"] = [1.0, 0.0, 0.0]
    assert ai_v2.solve(inf_kl, {})["status"] == "UNKNOWN"


# ------------------------------------------------------------------ #33a wasm_metabolism
def test_wasm_metabolism_fuel_metering_and_traps():
    cap = wasm_metabolism.build_capsule("add_loop", fuel_budget=5_000, penalty_c=0.25, p_succ=1.0)
    data = {"wasm_b64": cap["wasm_b64"], "manifest": cap["manifest"], "export_name": "add_loop", "args": [10]}
    out = wasm_metabolism.solve(data, {})
    assert out["status"] == "ANSWER"
    o = out["output"]
    assert o["result"] == 45
    assert 0 < o["fuel_used"] < 5_000
    assert o["parallel_compilation_disabled"] is True
    assert o["authority_created"] is False
    assert o["interface"] == "greg:cognition@0.1.0"
    assert o["metabolic_score"] == pytest.approx(1.0 - 0.25 * (o["fuel_used"] / 5_000))
    assert all(wasm_metabolism.verify(data, o, out["certificate"]).values())

    # OUT_OF_FUEL trap cleanly handled.
    tight = wasm_metabolism.build_capsule("add_loop", fuel_budget=15, penalty_c=0.2, p_succ=1.0)
    trap_res = wasm_metabolism.execute_capsule(tight["wasm_bytes"], tight["manifest"], "add_loop", [100])
    assert trap_res["status"] == "UNKNOWN"
    assert trap_res["trapped"] is True
    assert trap_res["trap_reason"] == "OUT_OF_FUEL"
    assert trap_res["fuel_used"] == 15
    assert trap_res["authority_created"] is False

    # Tampered SHA-256 rejected.
    bad_hash_manifest = dict(cap["manifest"], wasm_sha256="0" * 64)
    tampered = wasm_metabolism.execute_capsule(cap["wasm_bytes"], bad_hash_manifest, "add_loop", [5])
    assert tampered["status"] == "ABSTAIN" and tampered["reason"] == "WASM_SHA256_MISMATCH"

    # Disallowed host import rejected.
    import wasmtime

    net_wasm = bytes(
        wasmtime.wat2wasm(
            '(module (import "net" "connect" (func (param i32) (result i32))) '
            '(func (export "f") (result i32) (i32.const 1)))'
        )
    )
    net_manifest = {
        "interface": "greg:cognition@0.1.0",
        "exports": {"f": {"params": [], "result": "i32"}},
        "imports": [{"module": "net", "name": "connect"}],
        "wasm_sha256": hashlib.sha256(net_wasm).hexdigest(),
        "fuel_budget": 1000,
        "penalty_c": 0.1,
        "p_succ": 1.0,
    }
    dis = wasm_metabolism.execute_capsule(net_wasm, net_manifest, "f", [])
    assert dis["status"] == "ABSTAIN" and "DISALLOWED_IMPORT" in dis["reason"]


def test_wasm_metabolism_dependency_unavailable_mock(monkeypatch):
    cap = wasm_metabolism.build_capsule("add_loop", fuel_budget=1000)
    data = {"wasm_b64": cap["wasm_b64"], "manifest": cap["manifest"], "export_name": "add_loop", "args": [5]}
    monkeypatch.setitem(sys.modules, "wasmtime", None)
    out = wasm_metabolism.solve(data, {})
    assert out["status"] == "ABSTAIN"
    assert out["certificate"]["reason"] == "DEPENDENCY_UNAVAILABLE"
    assert out["certificate"]["authority_created"] is False
    assert wasm_metabolism.verify(data, {}, {}) == {"output_well_formed": False}


# ------------------------------------------------------------------ #33b symbiosoup_stage_b
def test_symbiosoup_lz77_huffman_roundtrip_and_fallback(monkeypatch):
    for payload in [
        b"",
        b"A",
        b"ABCD" * 64,
        b"symbio" * 20 + bytes(range(32)) + b"symbio" * 15,
        bytes((i * 37 + 13) % 256 for i in range(180)),
    ]:
        comp = ss.lz77_huffman_compress(payload)
        assert ss.lz77_huffman_decompress(comp) == payload

    rep = b"REPLICATOR_MOTIF_" * 30
    with_brotli = ss.high_order_entropy(rep, force_fallback=False)
    assert with_brotli["entropy_compressor"].startswith("brotli:")
    assert with_brotli["h_ho"] > 0.0

    monkeypatch.setitem(sys.modules, "brotli", None)
    with_fb = ss.high_order_entropy(rep, force_fallback=False)
    assert with_fb["entropy_compressor"] == "lz77_huffman_fallback"
    assert with_fb["h_ho"] > 0.0


def test_symbiosoup_stage_b_64_seeds_reticulate_dag_and_honest_inconclusive():
    catalog_path = REPO_ROOT / "docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json"
    before_bytes = catalog_path.read_bytes()

    # Multi-parent DAG fusion check.
    parent_a = {"id": "lin_a", "tape": bytes([1, 2, 3, 4] * 8), "generation": 1, "ancestry_dag": {"root_0": [], "lin_a": ["root_0"]}}
    parent_b = {"id": "lin_b", "tape": bytes([5, 6, 7, 8] * 8), "generation": 2, "ancestry_dag": {"root_1": [], "lin_b": ["root_1"]}}
    child = ss.symbiogenesis(parent_a, parent_b, node_id="lin_ab")
    assert child["parents"] == ["lin_a", "lin_b"]
    assert child["generation"] == 3
    assert len(child["tape"]) == 32
    assert child["ancestry_dag"]["lin_ab"] == ["lin_a", "lin_b"]
    assert child["ancestry_dag"]["lin_a"] == ["root_0"]
    assert child["ancestry_dag"]["lin_b"] == ["root_1"]
    assert child["live"] is False and child["authority_created"] is False

    entry = ss.to_alchemy_catalog_entry(child)
    for req_key in ("id", "repo", "pr_number", "title", "commit_sha", "archive_tag", "disposition", "carried_by", "recombination_tags", "archived_utc"):
        assert req_key in entry
    assert entry["parents"] == ["lin_a", "lin_b"]
    assert entry["authority_created"] is False and entry["live"] is False

    res = ss.run_symbiosoup_stage_b(n_seeds=64)
    assert res["seed_count"] == 64
    assert res["entropy_compressor"].startswith("brotli:")
    assert res["cubff_parity_verified"] is False
    assert res["live"] is False
    assert res["authority_created"] is False
    assert res["gate_access"] is False
    assert res["external_effects"] == 0
    assert len(res["best_lineage"]["parents"]) == 2
    stage_a = res["stage_a_verification"]
    assert stage_a["passed"] is True
    assert stage_a["status_tag"] == "INCONCLUSIVE"
    assert any("cubff_parity_verified is not True" in c for c in stage_a["checks"])
    # Repo catalog must remain completely untouched.
    assert catalog_path.read_bytes() == before_bytes


def test_iter2_wasm_stdlib_import_cert_authority_and_export_guards():
    import base64
    import subprocess
    import wasmtime

    # Stdlib-only python -S -B import must succeed without jsonschema.
    proc = subprocess.run(
        [sys.executable, "-S", "-B", "-c", "import greg.cognition.genomes.wasm_metabolism_genome"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr

    # Forged cert["authority_created"] = True must be rejected by verify_wasm_capsule.
    cap = wasm_metabolism.build_capsule("add_loop", fuel_budget=5_000)
    data = {"wasm_b64": cap["wasm_b64"], "manifest": cap["manifest"], "export_name": "add_loop", "args": [5]}
    out = wasm_metabolism.solve(data, {})
    forged_cert = dict(out["certificate"], authority_created=True)
    ver = wasm_metabolism.verify(data, out["output"], forged_cert)
    assert ver.get("no_authority_created") is False
    assert not all(ver.values())

    def _mk_cap(wat: str, export_name: str, params: list[str], result: str | None = "i32"):
        wb = bytes(wasmtime.wat2wasm(wat))
        manifest = {
            "interface": wasm_metabolism.WIT_INTERFACE,
            "exports": {export_name: {"params": params, "result": result}},
            "imports": [],
            "wasm_sha256": hashlib.sha256(wb).hexdigest(),
            "fuel_budget": 1_000,
            "penalty_c": 0.1,
            "p_succ": 1.0,
        }
        return wb, manifest

    # Missing export -> clean ABSTAIN / export_present=False.
    wb_ok, m_missing = _mk_cap('(module (func (export "real") (result i32) (i32.const 1)))', "ghost", [])
    assert wasm_metabolism.execute_capsule(wb_ok, m_missing, "ghost", [])["status"] == "ABSTAIN"
    assert wasm_metabolism.verify(
        {"wasm_b64": base64.b64encode(wb_ok).decode(), "manifest": m_missing, "export_name": "ghost", "args": []},
        out["output"],
        out["certificate"],
    ) == {"export_present": False}

    # Export is Memory (not Func) -> clean ABSTAIN / export_callable=False.
    wb_mem, m_mem = _mk_cap('(module (memory (export "mem") 1))', "mem", [])
    assert wasm_metabolism.execute_capsule(wb_mem, m_mem, "mem", [])["status"] == "ABSTAIN"
    assert wasm_metabolism.verify(
        {"wasm_b64": base64.b64encode(wb_mem).decode(), "manifest": m_mem, "export_name": "mem", "args": []},
        out["output"],
        out["certificate"],
    ) == {"export_callable": False}

    # Wrong manifest arity -> clean ABSTAIN.
    wb_ar, m_ar = _mk_cap('(module (func (export "f") (param i32) (result i32) (local.get 0)))', "f", ["i32", "i32"])
    assert wasm_metabolism.execute_capsule(wb_ar, m_ar, "f", [1, 2])["status"] == "ABSTAIN"

    # Void return -> clean ABSTAIN (never TypeError).
    wb_void, m_void = _mk_cap('(module (func (export "v")))', "v", [], result=None)
    assert wasm_metabolism.execute_capsule(wb_void, m_void, "v", [])["status"] == "ABSTAIN"
    assert wasm_metabolism.verify(
        {"wasm_b64": base64.b64encode(wb_void).decode(), "manifest": m_void, "export_name": "v", "args": []},
        out["output"],
        out["certificate"],
    ) == {"return_type_int": False}

    # f64 return -> rejected cleanly (no silent float -> int truncation).
    wb_f64, m_f64 = _mk_cap('(module (func (export "f") (result f64) (f64.const 3.9)))', "f", [], result="f64")
    f64_res = wasm_metabolism.execute_capsule(wb_f64, m_f64, "f", [])
    assert f64_res["status"] == "ABSTAIN"
    assert "INVALID_RETURN_TYPE" in f64_res["reason"]

    # Instantiation start-function trap -> clean UNKNOWN.
    wb_start, m_start = _mk_cap('(module (func $boom (unreachable)) (start $boom) (func (export "f") (result i32) (i32.const 1)))', "f", [])
    start_res = wasm_metabolism.execute_capsule(wb_start, m_start, "f", [])
    assert start_res["status"] == "UNKNOWN" and start_res["trapped"] is True and start_res["authority_created"] is False


def test_iter2_difflogic_all_16_op_names_match_bitmask_truth_table():
    def _expected_name(op_id: int) -> str:
        t = tuple((op_id >> (2 * a + b)) & 1 for a in (0, 1) for b in (0, 1))
        mapping = {
            (0, 0, 0, 0): "FALSE",
            (1, 0, 0, 0): "NOR",
            (0, 1, 0, 0): "NOT_A_AND_B",
            (1, 1, 0, 0): "NOT_A",
            (0, 0, 1, 0): "A_AND_NOT_B",
            (1, 0, 1, 0): "NOT_B",
            (0, 1, 1, 0): "XOR",
            (1, 1, 1, 0): "NAND",
            (0, 0, 0, 1): "AND",
            (1, 0, 0, 1): "XNOR",
            (0, 1, 0, 1): "B",
            (1, 1, 0, 1): "NOT_A_OR_B",
            (0, 0, 1, 1): "A",
            (1, 0, 1, 1): "A_OR_NOT_B",
            (0, 1, 1, 1): "OR",
            (1, 1, 1, 1): "TRUE",
        }
        return mapping[t]

    assert {k: difflogic.OP_NAMES[k] for k in range(16)} == {k: _expected_name(k) for k in range(16)}
    # NOT(x0) | x1 -> (a=0,b=0)->1, (a=0,b=1)->1, (a=1,b=0)->0, (a=1,b=1)->1 -> op 11 NOT_A_OR_B.
    # Remember difflogic input_masks: bit 0 is x0 (a in gate [0, 1, op]), bit 1 is x1 (b in gate [0, 1, op]).
    # r=0 (x0=0,x1=0)->1, r=1 (x0=1,x1=0)->0, r=2 (x0=0,x1=1)->1, r=3 (x0=1,x1=1)->1.
    out = difflogic.solve({"n_vars": 2, "target_bits": [1, 0, 1, 1]}, {})
    assert out["status"] == "ANSWER"
    assert out["certificate"]["op_names"] == ["NOT_A_OR_B"]
    assert all(difflogic.verify({"n_vars": 2, "target_bits": [1, 0, 1, 1]}, out["output"], out["certificate"]).values())

    # Single-variable negation shortcut uses op 3 (NOT_A), never op 5 (NOT_B).
    neg = difflogic.solve({"n_vars": 1, "target_bits": [1, 0]}, {})
    assert neg["status"] == "ANSWER" and neg["output"]["gates"] == [[0, 0, 3]]
    assert neg["certificate"]["op_names"] == ["NOT_A"]


def test_iter2_fast_weights_augmented_lstsq_conditioning_and_guards():
    import math
    import numpy as np

    rng = np.random.default_rng(302)
    verified_high_cond = 0
    for target_gram_cond in (1e9, 1e10, 1e11, 5e11):
        u, _ = np.linalg.qr(rng.standard_normal((12, 4)))
        v, _ = np.linalg.qr(rng.standard_normal((4, 4)))
        s_max = 10.0
        lam = 1e-6
        s_min_sq = (s_max ** 2 + lam) / target_gram_cond - lam
        s_min = math.sqrt(max(s_min_sq, 1e-12))
        svals = np.geomspace(s_max, s_min, 4)
        X = u @ np.diag(svals) @ v.T
        w0 = np.ones((4, 1), dtype=np.float64)
        Y = X @ (w0 + 1e-4)
        data = {
            "X": X.tolist(),
            "Y": Y.tolist(),
            "W_0": w0.tolist(),
            "lam": lam,
            "novelty_threshold": 0.5,
            "max_slots": 8,
            "max_anchor_drift": 0.5,
        }
        out = fast_weights.solve(data, {})
        assert out["status"] == "ANSWER", (target_gram_cond, out)
        checks = fast_weights.verify(data, out["output"], out["certificate"])
        assert all(checks.values()), (target_gram_cond, checks)
        verified_high_cond += 1
    assert verified_high_cond == 4

    # Direct verify_fast_weights on collinear / cond > MAX_COND returns {"gram_conditioned": False}, never crashes.
    collinear = {
        "X": [[1.0, 2.0], [2.0, 4.0], [3.0, 6.0]],
        "Y": [[1.0], [2.0], [3.0]],
        "W_0": [[1.0], [1.0]],
        "lam": 1e-18,
    }
    assert fast_weights.solve(collinear, {})["status"] == "UNKNOWN"
    good_out, _ = fast_weights.instance(0)
    ans = fast_weights.solve(good_out, {})
    dummy_out = dict(
        ans["output"],
        weights=[[1.0], [1.0]],
    )
    assert fast_weights.verify(collinear, dummy_out, {}) == {"gram_conditioned": False}


def test_iter2_symbiogenesis_rejects_cycles_collisions_and_missing_parents():
    tape = bytes([1, 2, 3, 4] * 4)
    # Dangling/missing parent.
    bad_missing_a = {"id": "A", "tape": tape, "ancestry_dag": {"A": ["GHOST_MISSING"]}}
    clean_b = {"id": "B", "tape": tape, "ancestry_dag": {"B": []}}
    with pytest.raises(ValueError, match="missing parent"):
        ss.symbiogenesis(bad_missing_a, clean_b, node_id="C")

    # Input DAG cycle.
    cyc_a = {"id": "A", "tape": tape, "ancestry_dag": {"A": ["X"], "X": ["A"]}}
    with pytest.raises(ValueError, match="cycle"):
        ss.symbiogenesis(cyc_a, clean_b, node_id="C")

    # Self-cycle via node_id == id_a.
    clean_a = {"id": "A", "tape": tape, "ancestry_dag": {"A": []}}
    with pytest.raises(ValueError, match="colliding or self-referencing"):
        ss.symbiogenesis(clean_a, clean_b, node_id="A")

    # Colliding node_id already present in merged_dag.
    rooted_a = {"id": "A", "tape": tape, "ancestry_dag": {"ROOT": [], "A": ["ROOT"]}}
    with pytest.raises(ValueError, match="colliding or self-referencing"):
        ss.symbiogenesis(rooted_a, clean_b, node_id="ROOT")


def test_iter3_fast_weights_cond_prefix_reltol_and_sweep():
    import numpy as np

    assert fast_weights.MAX_COND == 1e8

    # Default W_0=0 well-conditioned problem: trigger_drift ~ 9.8e11 passes via relative+absolute tolerance.
    data_z = {
        "X": [[1.0, 0.2], [-0.5, 1.0], [0.8, -0.4]],
        "Y": [[1.0], [0.4], [0.2]],
        "lam": 1e-4,
        "max_anchor_drift": 0.02,
    }
    oz = fast_weights.solve(data_z, {})
    assert oz["status"] == "ANSWER"
    assert oz["output"]["rolled_back"] is True
    assert oz["output"]["trigger_drift"] > 1e11
    vz = fast_weights.verify(data_z, oz["output"], oz["certificate"])
    assert all(vz.values()), vz

    # Extreme X=1e160 must return UNKNOWN / {"gram_conditioned": False} with no OverflowError.
    data_big = {"X": [[1e160, 0.0], [0.0, 1e160]], "Y": [[1.0], [1.0]], "lam": 1.0}
    ob = fast_weights.solve(data_big, {})
    assert ob["status"] == "UNKNOWN"
    assert ob["certificate"]["reason"] == "ILL_CONDITIONED_GRAM"
    base_data, _ = fast_weights.instance(0)
    base_out = fast_weights.solve(base_data, {})
    dummy = dict(base_out["output"], weights=[[0.0], [0.0]])
    assert fast_weights.verify(data_big, dummy, {}) == {"gram_conditioned": False}

    # 100-trial sweep spanning [1e5, 1e12), nonzero W_0, rank-deficient X, and default/high drift: zero disagreements.
    accepted = 0
    rejected = 0
    for seed in range(100):
        r = np.random.default_rng(30300 + seed)
        d = int(r.integers(2, 9))
        n = int(r.integers(d + 2, 22))
        lc = float(r.uniform(5.0, 12.0))
        u, _ = np.linalg.qr(r.standard_normal((n, d)))
        v, _ = np.linalg.qr(r.standard_normal((d, d)))
        svals = np.geomspace(1.0, 0.05, d)
        if seed % 3 == 0:
            svals[-1] = 0.0
        X = u @ np.diag(svals) @ v.T
        lam = 10.0 ** (-lc - 1.0)
        w0 = np.zeros((d, 2)) if seed % 4 == 0 else r.standard_normal((d, 2))
        Y = r.standard_normal((n, 2))
        md = 0.02 if seed % 2 == 0 else 1e15
        data = {
            "X": X.tolist(),
            "Y": Y.tolist(),
            "W_0": w0.tolist(),
            "lam": float(lam),
            "max_anchor_drift": md,
            "novelty_threshold": 0.5,
            "max_slots": 8,
        }
        out = fast_weights.solve(data, {})
        if out["status"] != "ANSWER":
            rejected += 1
            assert out["status"] == "UNKNOWN"
            assert out["certificate"]["reason"] in ("ILL_CONDITIONED_GRAM", "DEGENERATE_DENOMINATOR", "NON_FINITE_UPDATE")
            continue
        accepted += 1
        checks = fast_weights.verify(data, out["output"], out["certificate"])
        assert all(checks.values()), (seed, checks)
    assert accepted > 0 and rejected > 0

    # Intermediate rank-deficient prefix with full_cond ~ 1e4 but prefix_cond >> 1e8 must honestly return UNKNOWN.
    r_pre = np.random.default_rng(7000)
    d_p, n_p = 8, 17
    u_p, _ = np.linalg.qr(r_pre.standard_normal((n_p, d_p)))
    v_p, _ = np.linalg.qr(r_pre.standard_normal((d_p, d_p)))
    X_p = u_p @ np.diag(np.geomspace(10.0, 0.1, d_p)) @ v_p.T
    w0_p = 10.0 * r_pre.standard_normal((d_p, 2))
    Y_p = X_p @ w0_p + 5.0 * r_pre.standard_normal((n_p, 2))
    pre_data = {"X": X_p.tolist(), "Y": Y_p.tolist(), "W_0": w0_p.tolist(), "lam": 1.61e-10, "max_anchor_drift": 1e6}
    assert fast_weights.solve(pre_data, {})["status"] == "UNKNOWN"


def test_iter4_fast_weights_dim1_conditioning_and_sweeps():
    import warnings
    from decimal import Decimal, getcontext
    import numpy as np

    getcontext().prec = 80

    def _dec_ridge_1d(X, Y, w0, lam):
        x = [Decimal(str(r[0])) for r in X]
        y = [Decimal(str(r[0])) for r in Y]
        w0d = Decimal(str(w0[0][0]))
        ld = Decimal(str(lam))
        return float((sum(xi * yi for xi, yi in zip(x, y)) + ld * w0d) / (sum(xi * xi for xi in x) + ld))

    def _dummy_1d(w=0.0):
        return {
            "weights": [[w]],
            "anchor_drift": 0.0,
            "trigger_drift": 0.0,
            "rolled_back": False,
            "rollback_step": -1,
            "accepted_steps": 1,
            "slot_count": 0,
            "slot_steps": [],
            "final_residual_mse": 0.0,
            "baseline_mse": 0.0,
            "gram_condition": 1.0,
        }

    # Minimal cw3_4 B1 repro (data7) must reject honestly in both solve() and verify().
    data7 = {"X": [[1.0], [0.5], [-0.7]], "Y": [[2.0], [1.0], [-1.0]], "W_0": [[1.0]], "lam": 1e-18, "max_anchor_drift": 1e15}
    o7 = fast_weights.solve(data7, {})
    assert o7["status"] == "UNKNOWN"
    assert o7["certificate"]["reason"] == "ILL_CONDITIONED_GRAM"
    assert fast_weights.verify(data7, _dummy_1d(1.839080459770115), {}) == {"gram_conditioned": False}

    # Extreme d=1 X=1e160 must produce zero RuntimeWarning and reject cleanly in both solve() and verify().
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        data_big1 = {"X": [[1e160]], "Y": [[1.0]], "W_0": [[0.0]], "lam": 1.0}
        ob1 = fast_weights.solve(data_big1, {})
        vb1 = fast_weights.verify(data_big1, _dummy_1d(0.0), {})
    assert not caught, [str(w.message) for w in caught]
    assert ob1["status"] == "UNKNOWN" and ob1["certificate"]["reason"] == "ILL_CONDITIONED_GRAM"
    assert vb1 == {"gram_conditioned": False}

    # Subnormal lam=1e-320 d=1 must reject cleanly in both solve() and verify().
    data_sub1 = {"X": [[1.0], [0.5]], "Y": [[1.0], [0.5]], "W_0": [[0.0]], "lam": 1e-320}
    assert fast_weights.solve(data_sub1, {})["status"] == "UNKNOWN"
    assert fast_weights.verify(data_sub1, _dummy_1d(0.0), {}) == {"gram_conditioned": False}

    # d=1 sweeps (4..12 and 8..12) must have zero solver/verifier disagreements and match 80-digit Decimal.
    for base_seed, lo, hi in ((91000, 4.0, 12.0), (92000, 8.0, 12.0)):
        accepted = rejected = 0
        for seed in range(50):
            r = np.random.default_rng(base_seed + seed)
            lc = float(r.uniform(lo, hi))
            n = int(r.integers(3, 15))
            X = r.standard_normal((n, 1))
            Y = r.standard_normal((n, 1))
            w0 = r.standard_normal((1, 1))
            lam = float(10.0 ** (-lc))
            data = {"X": X.tolist(), "Y": Y.tolist(), "W_0": w0.tolist(), "lam": lam, "max_anchor_drift": 1e15}
            out = fast_weights.solve(data, {})
            if out["status"] != "ANSWER":
                rejected += 1
                assert out["status"] == "UNKNOWN" and out["certificate"]["reason"] == "ILL_CONDITIONED_GRAM"
                continue
            accepted += 1
            chk = fast_weights.verify(data, out["output"], out["certificate"])
            assert all(chk.values()), (base_seed, seed, chk)
            w_dec = _dec_ridge_1d(data["X"], data["Y"], data["W_0"], lam)
            assert abs(out["output"]["weights"][0][0] - w_dec) / max(1.0, abs(w_dec)) < 1e-7
        assert rejected > 0
        if lo < 8.0:
            assert accepted > 0
