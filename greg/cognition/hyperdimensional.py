"""#29 Holographic Hyperdimensional / Vector-Symbolic Algebra (HDC/VSA).

Implements 10,000-bit (configurable in [256, 20_000]) bipolar {-1, +1}^D and
ternary {-1, 0, +1}^D hypervectors with ``bind``, ``unbind``, ``bundle``,
``permute``, and ``cleanup_resonator`` for noise-tolerant one-shot structural
analogy transfer ``M = Y * inv(X)``.

Read-only computational substrate: ``authority_created == False``.
Lazy-imports ``numpy`` inside functions so module import stays stdlib-only.
"""
from __future__ import annotations

import hashlib
import math
import random
from typing import Any, Mapping, Sequence

from .genomes.contract import Executable, GenomeError, IntelligenceGenome, answer

MIN_DIM = 256
MAX_DIM = 20_000
DEFAULT_DIM = 10_000
MODES = ("bipolar", "ternary")
FAMILY = "hyperdimensional"
OPERATION = "hdc_vsa_analogy"
INTELLIGENCE_ID = "basal.hyperdimensional.vsa"

LINEAGE = (
    "PART_B_29_HYPERDIMENSIONAL_VSA",
    "Kanerva (2009) Hyperdimensional Computing: An Introduction to Computing in Distributed Representation",
    "Plate (1995) Holographic Reduced Representations & Frady et al. (2020) Resonator Networks",
)


def _seed_int(codebook_seed: int, mode: str, dim: int, symbol: str) -> int:
    payload = f"hdc:v1:{int(codebook_seed)}:{mode}:{int(dim)}:{symbol}".encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def make_hypervector(
    symbol: str,
    *,
    dim: int = DEFAULT_DIM,
    codebook_seed: int = 0,
    mode: str = "bipolar",
) -> Any:
    """Generate a deterministic bipolar or ternary hypervector for ``symbol``."""
    import numpy as np

    if type(dim) is not int or not MIN_DIM <= dim <= MAX_DIM:
        raise GenomeError(f"dim must be int in [{MIN_DIM}, {MAX_DIM}]")
    if mode not in MODES:
        raise GenomeError(f"mode must be one of {MODES}")
    if not isinstance(symbol, str) or not symbol:
        raise GenomeError("symbol must be a non-empty string")
    rng = np.random.Generator(np.random.PCG64(_seed_int(codebook_seed, mode, dim, symbol)))
    if mode == "bipolar":
        raw = rng.integers(0, 2, size=dim, dtype=np.int8)
        return np.where(raw == 0, np.int8(-1), np.int8(1))
    return (rng.integers(0, 3, size=dim, dtype=np.int8) - np.int8(1)).astype(np.int8)


def bind(a: Any, b: Any) -> Any:
    """Elementwise multiplicative binding (associative, commutative, self-inverse on bipolar)."""
    import numpy as np

    return (np.asarray(a, dtype=np.int8) * np.asarray(b, dtype=np.int8)).astype(np.int8)


def unbind(bound: Any, key: Any) -> Any:
    """Approximate/exact inverse binding (self-inverse on bipolar; correlation inverse on ternary)."""
    return bind(bound, key)


def bundle(vectors: Sequence[Any], *, mode: str = "bipolar") -> Any:
    """Deterministic majority/superposition bundling across hypervectors."""
    import numpy as np

    if not vectors:
        raise GenomeError("bundle requires at least one vector")
    if mode not in MODES:
        raise GenomeError(f"mode must be one of {MODES}")
    total = np.zeros(len(vectors[0]), dtype=np.int32)
    for v in vectors:
        total += np.asarray(v, dtype=np.int32)
    if mode == "bipolar":
        return np.where(total >= 0, np.int8(1), np.int8(-1))
    return np.sign(total).astype(np.int8)


def permute(vec: Any, shift: int = 1) -> Any:
    """Invertible cyclic coordinate permutation encoding order/sequence."""
    import numpy as np

    return np.roll(np.asarray(vec, dtype=np.int8), int(shift))


def cosine_similarity(a: Any, b: Any) -> float:
    """Exact cosine similarity; raises GenomeError on zero-norm vectors."""
    import numpy as np

    va = np.asarray(a, dtype=np.float64)
    vb = np.asarray(b, dtype=np.float64)
    na = float(np.linalg.norm(va))
    nb = float(np.linalg.norm(vb))
    if na == 0.0 or nb == 0.0:
        raise GenomeError("zero-norm hypervector in cosine_similarity")
    return float(np.dot(va, vb) / (na * nb))


def hamming_ratio(a: Any, b: Any) -> float:
    """Fraction of coordinates that differ between two hypervectors."""
    import numpy as np

    va = np.asarray(a, dtype=np.int8)
    vb = np.asarray(b, dtype=np.int8)
    return float(np.mean(va != vb))


def apply_bit_noise(vec: Any, noise_rate: float, *, seed: int = 0, mode: str = "bipolar") -> Any:
    """Deterministically corrupt exactly round(noise_rate * dim) coordinates."""
    import numpy as np

    if mode not in MODES:
        raise GenomeError(f"mode must be one of {MODES}")
    if type(noise_rate) not in (int, float) or not math.isfinite(noise_rate) or not 0.0 <= float(noise_rate) <= 0.49:
        raise GenomeError("noise_rate must be in [0.0, 0.49]")
    out = np.asarray(vec, dtype=np.int8).copy()
    dim = out.shape[0]
    n_flip = int(round(float(noise_rate) * dim))
    if n_flip <= 0:
        return out
    rng = np.random.Generator(np.random.PCG64(_seed_int(seed, f"noise:{mode}", dim, f"{float(noise_rate):.12g}")))
    idx = rng.choice(dim, size=n_flip, replace=False)
    if mode == "bipolar":
        out[idx] = -out[idx]
    else:
        # Cycle {-1 -> 0 -> 1 -> -1} deterministically so every selected index strictly changes.
        out[idx] = ((out[idx].astype(np.int16) + 2) % 3 - 1).astype(np.int8)
    return out


def cleanup_resonator(
    query: Any,
    factor_codebooks: Sequence[Mapping[str, Any]],
    *,
    max_iters: int = 25,
    mode: str = "bipolar",
) -> dict[str, Any]:
    """Iterative factorized resonator cleanup recovering bound factors from a composite vector."""
    import numpy as np

    if not factor_codebooks:
        raise GenomeError("factor_codebooks must be non-empty")
    if mode not in MODES:
        raise GenomeError(f"mode must be one of {MODES}")
    q = np.asarray(query, dtype=np.float64)
    dim = q.shape[0]
    if float(np.linalg.norm(q)) == 0.0:
        raise GenomeError("zero-norm query vector")

    names_list: list[list[str]] = []
    mats: list[Any] = []
    estimates: list[Any] = []
    for cb in factor_codebooks:
        if not cb:
            raise GenomeError("empty factor codebook")
        names = sorted(cb.keys())
        mat = np.stack([np.asarray(cb[n], dtype=np.float64) for n in names], axis=0)
        names_list.append(names)
        mats.append(mat)
        init = mat.sum(axis=0)
        if mode == "bipolar":
            est = np.where(init >= 0.0, 1.0, -1.0)
        else:
            est = np.sign(init)
            if float(np.linalg.norm(est)) == 0.0:
                est = mat[0].copy()
        estimates.append(est)

    n_factors = len(factor_codebooks)
    prev_picks: list[str] | None = None
    converged = False
    iters_run = 0
    for it in range(1, max(1, int(max_iters)) + 1):
        iters_run = it
        picks: list[str] = []
        for f in range(n_factors):
            unbound = q.copy()
            for j in range(n_factors):
                if j != f:
                    unbound = unbound * estimates[j]
            sims = mats[f] @ unbound
            weights = sims
            combined = weights @ mats[f]
            if mode == "bipolar":
                estimates[f] = np.where(combined >= 0.0, 1.0, -1.0)
            else:
                cand = np.sign(combined)
                estimates[f] = cand if float(np.linalg.norm(cand)) > 0.0 else mats[f][int(np.argmax(sims))]
            picks.append(names_list[f][int(np.argmax(mats[f] @ unbound))])
        if picks == prev_picks:
            converged = True
            break
        prev_picks = picks

    # Compute exact cosine similarity of final composite product with query and per-factor cosines.
    composite = np.ones(dim, dtype=np.float64)
    per_factor_cos: list[float] = []
    final_picks = prev_picks or [names_list[f][0] for f in range(n_factors)]
    for f, name in enumerate(final_picks):
        v = np.asarray(factor_codebooks[f][name], dtype=np.float64)
        composite = composite * v
    for f, name in enumerate(final_picks):
        unbound = q.copy()
        for j, oname in enumerate(final_picks):
            if j != f:
                unbound = unbound * np.asarray(factor_codebooks[j][oname], dtype=np.float64)
        per_factor_cos.append(cosine_similarity(unbound, factor_codebooks[f][name]))
    return {
        "selected_symbols": final_picks,
        "factor_cosines": per_factor_cos,
        "composite_cosine": cosine_similarity(q, composite),
        "iterations": iters_run,
        "converged": converged,
    }


def _validate_data(data: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(data, dict):
        return None, "data must be a dict"
    dim = data.get("dim", DEFAULT_DIM)
    if type(dim) is not int or not MIN_DIM <= dim <= MAX_DIM:
        return None, f"dim must be int in [{MIN_DIM}, {MAX_DIM}]"
    mode = data.get("mode", "bipolar")
    if mode not in MODES:
        return None, f"mode must be one of {MODES}"
    codebook_seed = data.get("codebook_seed", 0)
    if type(codebook_seed) is not int:
        return None, "codebook_seed must be int"
    noise_rate = data.get("noise_rate", 0.0)
    if type(noise_rate) not in (int, float) or not math.isfinite(noise_rate) or not 0.0 <= float(noise_rate) <= 0.49:
        return None, "noise_rate must be finite float in [0.0, 0.49]"
    noise_seed = data.get("noise_seed", 0)
    if type(noise_seed) is not int:
        return None, "noise_seed must be int"
    min_margin = data.get("min_margin", 0.015)
    if type(min_margin) not in (int, float) or not math.isfinite(min_margin) or float(min_margin) < 0.0:
        return None, "min_margin must be non-negative finite float"
    symbols = data.get("symbols")
    if not isinstance(symbols, list) or len(symbols) < 2 or not all(isinstance(s, str) and s for s in symbols):
        return None, "symbols must be a list of >= 2 non-empty strings"
    if len(set(symbols)) != len(symbols):
        return None, "duplicate symbol names in symbols"

    source_fields = data.get("source_fields")
    target_fields = data.get("target_fields")
    query_filler = data.get("query_filler")
    if not isinstance(source_fields, list) or not source_fields:
        return None, "source_fields must be a non-empty list of [role, filler] pairs"
    if not isinstance(target_fields, list) or not target_fields:
        return None, "target_fields must be a non-empty list of [role, filler] pairs"
    for label, pairs in (("source_fields", source_fields), ("target_fields", target_fields)):
        for pair in pairs:
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(isinstance(x, str) and x for x in pair)
            ):
                return None, f"{label} entries must be [role, filler] string pairs"
    if not isinstance(query_filler, str) or not query_filler:
        return None, "query_filler must be a non-empty string"

    candidate_symbols = data.get("candidate_symbols", symbols)
    if (
        not isinstance(candidate_symbols, list)
        or len(candidate_symbols) < 2
        or not all(isinstance(s, str) and s in symbols for s in candidate_symbols)
        or len(set(candidate_symbols)) != len(candidate_symbols)
    ):
        return None, "candidate_symbols must be unique members of symbols (len >= 2)"

    all_referenced = (
        set(symbols)
        | {r for r, _ in source_fields}
        | {v for _, v in source_fields}
        | {r for r, _ in target_fields}
        | {v for _, v in target_fields}
        | {query_filler}
    )
    return {
        "dim": dim,
        "mode": mode,
        "codebook_seed": codebook_seed,
        "noise_rate": float(noise_rate),
        "noise_seed": noise_seed,
        "min_margin": float(min_margin),
        "symbols": list(symbols),
        "candidate_symbols": list(candidate_symbols),
        "source_fields": [(r, v) for r, v in source_fields],
        "target_fields": [(r, v) for r, v in target_fields],
        "query_filler": query_filler,
        "all_referenced": sorted(all_referenced),
    }, None


def _mapping_digest(mapping_vec: Any) -> str:
    import numpy as np

    return hashlib.sha256(np.asarray(mapping_vec, dtype=np.int8).tobytes()).hexdigest()


def analogy_transfer(
    source_x: Any,
    source_y: Any,
    query_x: Any,
    candidates: Mapping[str, Any],
) -> dict[str, Any]:
    """Direct one-shot structural analogy ``M = Y * inv(X)``, ``Z_hat = M * Q``."""
    mapping = bind(source_y, source_x)
    z_hat = bind(mapping, query_x)
    scores = {name: cosine_similarity(z_hat, vec) for name, vec in sorted(candidates.items())}
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    best_sym, best_cos = ranked[0]
    ru_sym, ru_cos = ranked[1] if len(ranked) > 1 else ("", 0.0)
    return {
        "predicted_symbol": best_sym,
        "cosine_similarity": best_cos,
        "runner_up_symbol": ru_sym,
        "runner_up_cosine": ru_cos,
        "margin": best_cos - ru_cos,
        "mapping_digest": _mapping_digest(mapping),
        "scores": scores,
    }


def solve_hdc_analogy(data: dict[str, Any], budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run holistic HDC/VSA structural analogy ``M = Y * inv(X)`` under configurable bit noise."""
    parsed, err = _validate_data(data)
    if err is not None:
        return answer(None, {"reason": err, "authority_created": False}, status="ABSTAIN", missing=[err])

    dim = parsed["dim"]
    mode = parsed["mode"]
    cb_seed = parsed["codebook_seed"]
    cb = {
        sym: make_hypervector(sym, dim=dim, codebook_seed=cb_seed, mode=mode)
        for sym in parsed["all_referenced"]
    }

    try:
        x_rec = bundle([bind(cb[r], cb[v]) for r, v in parsed["source_fields"]], mode=mode)
        y_rec = bundle([bind(cb[r], cb[v]) for r, v in parsed["target_fields"]], mode=mode)
        q_clean = cb[parsed["query_filler"]]
        q_noisy = apply_bit_noise(q_clean, parsed["noise_rate"], seed=parsed["noise_seed"], mode=mode)
        q_hamming = hamming_ratio(q_clean, q_noisy)
        cands = {s: cb[s] for s in parsed["candidate_symbols"]}
        transfer = analogy_transfer(x_rec, y_rec, q_noisy, cands)
    except GenomeError as exc:
        return answer(None, {"reason": str(exc), "authority_created": False}, status="ABSTAIN", missing=[str(exc)])

    margin = float(transfer["margin"])
    converged = margin >= parsed["min_margin"]
    if not converged:
        return answer(
            None,
            {
                "reason": "AMBIGUOUS_MARGIN",
                "margin": margin,
                "min_margin": parsed["min_margin"],
                "authority_created": False,
            },
            status="UNKNOWN",
            missing=[f"top-2 cosine margin {margin:.6f} below min_margin {parsed['min_margin']:.6f}"],
        )

    out = {
        "predicted_symbol": str(transfer["predicted_symbol"]),
        "cosine_similarity": float(transfer["cosine_similarity"]),
        "runner_up_symbol": str(transfer["runner_up_symbol"]),
        "runner_up_cosine": float(transfer["runner_up_cosine"]),
        "margin": margin,
        "mapping_digest": str(transfer["mapping_digest"]),
        "query_hamming_ratio": float(q_hamming),
        "dim": int(dim),
        "mode": str(mode),
        "converged": bool(converged),
    }
    cert = {
        "method": "hdc_vsa_holistic_analogy",
        "codebook_seed": int(cb_seed),
        "noise_rate": float(parsed["noise_rate"]),
        "noise_seed": int(parsed["noise_seed"]),
        "min_margin": float(parsed["min_margin"]),
        "authority_created": False,
    }
    return answer(out, cert)


def verify_hdc_analogy(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent model-free verifier re-deriving vectors, mapping, noise, and full argmax."""
    import numpy as np

    expected_keys = {
        "predicted_symbol",
        "cosine_similarity",
        "runner_up_symbol",
        "runner_up_cosine",
        "margin",
        "mapping_digest",
        "query_hamming_ratio",
        "dim",
        "mode",
        "converged",
    }
    if not isinstance(output, dict) or set(output.keys()) != expected_keys:
        return {"output_well_formed": False}

    parsed, err = _validate_data(data)
    if err is not None:
        return {"input_valid": False}

    dim = parsed["dim"]
    mode = parsed["mode"]
    cb_seed = parsed["codebook_seed"]

    def _gen(sym: str) -> Any:
        tag = f"hdc:v1:{cb_seed}:{mode}:{dim}:{sym}".encode("utf-8")
        s_int = int.from_bytes(hashlib.sha256(tag).digest()[:8], "big")
        g = np.random.Generator(np.random.PCG64(s_int))
        if mode == "bipolar":
            bits = g.integers(0, 2, size=dim, dtype=np.int8)
            return np.where(bits == 0, np.int8(-1), np.int8(1))
        return (g.integers(0, 3, size=dim, dtype=np.int8) - np.int8(1)).astype(np.int8)

    def _pack(pairs: list[tuple[str, str]]) -> Any:
        acc = np.zeros(dim, dtype=np.int32)
        for r, v in pairs:
            acc += _gen(r).astype(np.int32) * _gen(v).astype(np.int32)
        return np.where(acc >= 0, np.int8(1), np.int8(-1)) if mode == "bipolar" else np.sign(acc).astype(np.int8)

    x_vec = _pack(parsed["source_fields"])
    y_vec = _pack(parsed["target_fields"])
    mapping = (y_vec * x_vec).astype(np.int8)
    expected_digest = hashlib.sha256(mapping.tobytes()).hexdigest()

    q_clean = _gen(parsed["query_filler"])
    q_noisy = q_clean.copy()
    n_flip = int(round(parsed["noise_rate"] * dim))
    if n_flip > 0:
        ntag = f"hdc:v1:{parsed['noise_seed']}:noise:{mode}:{dim}:{parsed['noise_rate']:.12g}".encode("utf-8")
        nrng = np.random.Generator(np.random.PCG64(int.from_bytes(hashlib.sha256(ntag).digest()[:8], "big")))
        idx = nrng.choice(dim, size=n_flip, replace=False)
        if mode == "bipolar":
            q_noisy[idx] = -q_noisy[idx]
        else:
            q_noisy[idx] = ((q_noisy[idx].astype(np.int16) + 2) % 3 - 1).astype(np.int8)

    z_hat = (mapping * q_noisy).astype(np.float64)
    z_norm = float(np.linalg.norm(z_hat))
    if z_norm == 0.0:
        return {"nonzero_query_norm": False}

    sims: list[tuple[float, str]] = []
    for sym in parsed["candidate_symbols"]:
        sv = _gen(sym).astype(np.float64)
        sn = float(np.linalg.norm(sv))
        if sn == 0.0:
            return {"nonzero_candidate_norm": False}
        sims.append((float(np.dot(z_hat, sv) / (z_norm * sn)), sym))
    sims.sort(key=lambda pair: (-pair[0], pair[1]))
    best_cos, best_sym = sims[0]
    ru_cos, ru_sym = sims[1]
    expected_margin = best_cos - ru_cos
    expected_ham = float(np.mean(q_clean != q_noisy))
    expected_conv = expected_margin >= parsed["min_margin"]

    def _close(a: Any, b: float) -> bool:
        return type(a) in (int, float) and math.isfinite(float(a)) and abs(float(a) - b) <= 1e-9

    checks = {
        "dim_exact": type(output["dim"]) is int and output["dim"] == dim,
        "mode_exact": type(output["mode"]) is str and output["mode"] == mode,
        "mapping_digest_exact": type(output["mapping_digest"]) is str and output["mapping_digest"] == expected_digest,
        "query_hamming_exact": _close(output["query_hamming_ratio"], expected_ham),
        "predicted_symbol_argmax": type(output["predicted_symbol"]) is str and output["predicted_symbol"] == best_sym,
        "cosine_exact": _close(output["cosine_similarity"], best_cos),
        "runner_up_exact": type(output["runner_up_symbol"]) is str and output["runner_up_symbol"] == ru_sym,
        "runner_up_cosine_exact": _close(output["runner_up_cosine"], ru_cos),
        "margin_exact": _close(output["margin"], expected_margin),
        "converged_exact": type(output["converged"]) is bool and output["converged"] is expected_conv and expected_conv,
    }
    if isinstance(cert, dict) and "authority_created" in cert:
        checks["no_authority_created"] = cert["authority_created"] is False
    return checks


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    return solve_hdc_analogy(data, budget)


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    return verify_hdc_analogy(data, output, cert)


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(29000 + int(seed))
    mode = "bipolar" if int(seed) % 3 != 2 else "ternary"
    roles = ["role_country", "role_currency", "role_capital"]
    countries = [f"country_{i}" for i in range(6)]
    currencies = [f"currency_{i}" for i in range(10)]
    capitals = [f"capital_{i}" for i in range(6)]
    c_src, c_tgt = rng.sample(countries, 2)
    cur_src, cur_tgt = rng.sample(currencies, 2)
    cap_src, cap_tgt = rng.sample(capitals, 2)
    noise_rate = 0.30 if int(seed) % 2 == 0 else 0.25
    data = {
        "dim": DEFAULT_DIM,
        "mode": mode,
        "codebook_seed": 700 + int(seed),
        "noise_rate": noise_rate,
        "noise_seed": 900 + int(seed),
        "min_margin": 0.015,
        "symbols": countries + currencies + capitals,
        "candidate_symbols": currencies,
        "source_fields": [[roles[0], c_src], [roles[1], cur_src], [roles[2], cap_src]],
        "target_fields": [[roles[0], c_tgt], [roles[1], cur_tgt], [roles[2], cap_tgt]],
        "query_filler": cur_src,
    }
    truth = {"target_symbol": cur_tgt, "noise_rate": noise_rate, "mode": mode}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or "predicted_symbol" not in output:
        return {"quality": -1.0, "category": "abstain"}
    correct = output["predicted_symbol"] == truth["target_symbol"]
    margin = float(output.get("margin", 0.0))
    if correct:
        return {"quality": 1.0 + margin, "category": "correct"}
    return {"quality": -1.0, "category": "wrong"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    low_dim_data = dict(data, dim=MIN_DIM)
    res = solve_hdc_analogy(low_dim_data, {})
    return res["output"]


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    """Unthresholded additive integer-sum VSA at D=2048 (deployable holographic baseline)."""
    import numpy as np

    parsed, err = _validate_data(data)
    if err is not None:
        return None
    dim = min(2048, parsed["dim"])
    mode = parsed["mode"]
    cb = {s: make_hypervector(s, dim=dim, codebook_seed=parsed["codebook_seed"], mode=mode) for s in parsed["all_referenced"]}
    x_sum = sum(bind(cb[r], cb[v]).astype(np.int32) for r, v in parsed["source_fields"])
    y_sum = sum(bind(cb[r], cb[v]).astype(np.int32) for r, v in parsed["target_fields"])
    q = apply_bit_noise(cb[parsed["query_filler"]], parsed["noise_rate"], seed=parsed["noise_seed"], mode=mode).astype(np.float64)
    z_hat = x_sum.astype(np.float64) * y_sum.astype(np.float64) * q
    z_norm = float(np.linalg.norm(z_hat))
    if z_norm == 0.0:
        return None
    sims = sorted(
        ((float(np.dot(z_hat, cb[s].astype(np.float64)) / (z_norm * float(np.linalg.norm(cb[s].astype(np.float64))))), s)
         for s in parsed["candidate_symbols"]),
        key=lambda kv: (-kv[0], kv[1]),
    )
    return {
        "predicted_symbol": sims[0][1],
        "cosine_similarity": sims[0][0],
        "runner_up_symbol": sims[1][1],
        "runner_up_cosine": sims[1][0],
        "margin": sims[0][0] - sims[1][0],
        "mapping_digest": "",
        "query_hamming_ratio": hamming_ratio(cb[parsed["query_filler"]], q),
        "dim": dim,
        "mode": mode,
        "converged": True,
    }


def subregion(data: dict[str, Any]) -> str:
    return f"{data.get('mode', 'bipolar')}_noise_{int(round(float(data.get('noise_rate', 0.0)) * 100))}"


EXECUTABLE = Executable(
    genome=IntelligenceGenome(
        intelligence_id=INTELLIGENCE_ID,
        version="1.0.0",
        family=FAMILY,
        layer=1,
        operation=OPERATION,
        epistemic_class="estimate",
        subgeometry="10,000-bit holographic HDC/VSA structural analogy transfer under bit noise",
        source_provenance="Kanerva (2009) HDC/VSA; Plate (1995) HRR; Frady et al. (2020) resonator networks",
        buildability="BUILDABLE_NOW",
        native_representation="deterministic bipolar/ternary hypervectors over declared symbol codebook",
        required_inputs=("symbols", "source_fields", "target_fields", "query_filler"),
        output_contract={
            "predicted_symbol": "str",
            "cosine_similarity": "float",
            "runner_up_symbol": "str",
            "runner_up_cosine": "float",
            "margin": "float",
            "mapping_digest": "str",
            "query_hamming_ratio": "float",
            "dim": "int",
            "mode": "str",
            "converged": "bool",
        },
        algorithm_or_runtime="bind/bundle/unbind holistic record analogy M = Y * inv(X) + exact cosine cleanup",
        parameters={"default_dim": DEFAULT_DIM, "modes": list(MODES), "max_noise_rate": 0.49},
        memory_model="stateless deterministic codebook generation from seed",
        learning_rule="one-shot algebraic binding M = Y * inv(X) (no gradient descent)",
        composition_inputs=("symbols", "source_fields", "target_fields", "query_filler"),
        composition_outputs=("predicted_symbol", "cosine_similarity", "margin"),
        evidence_type="exact_calculation",
        verification_method="independent vector regeneration, mapping hash, noise replay, and full argmax cosine check",
        confidence_semantics="exact algebraic cosine similarity on declared codebook seed; WORLD_UNVERIFIED",
        resource_profile="lazy numpy; O(D * |candidates|) integer/float dot products",
        latency_profile="milliseconds at D=10,000",
        known_strengths=("microsecond-scale one-shot analogy", "robust under 30% bit noise", "holographic fault tolerance"),
        known_failure_modes=("crowded bundles reduce SNR", "ambiguous margin abstains", "ternary zero coordinates attenuate signal"),
        counterindications=("exact symbolic arithmetic requiring zero interference", "dim < 256", "unbounded free-form prose"),
        abstention_conditions=("dim outside [256, 20000]", "empty/duplicate symbols", "zero-norm vector", "margin < min_margin"),
        benchmark_suite="10,000-bit bipolar/ternary role-filler analogies under 25-30% bit noise (dev seeds 0-9)",
        baseline="low-dimensional (dim=256) bipolar HDC analogy",
        competitor="unthresholded integer-sum VSA at D=2048",
        lineage=LINEAGE,
        dependency="numpy",
    ),
    solve=solve,
    verify=verify,
    instance=instance,
    score=score,
    baseline=baseline,
    competitor=competitor,
    subregion=subregion,
    competitor_deployable=True,
)

INTELLIGENCES = [EXECUTABLE]
