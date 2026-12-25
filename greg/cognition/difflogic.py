"""#31 Differentiable Logic-Gate Network Synthesizer (DiffLogic).

Relaxes all 16 two-input Boolean operators ``op_id in 0..15`` via differentiable
softmax probabilities during search (``bit(op_id, a, b) = (op_id >> (2*a + b)) & 1``)
and compiles verified argmax solutions into zero-float ``uint64`` bitwise
truth-table circuits for sub-millisecond L1/SECI execution (``n_vars <= 6``).

Independent model-free ``verify()`` is pure integer Python (zero floats, zero
numpy, zero relaxation code) exhaustively testing every assignment ``0..2^n-1``.

Read-only computational substrate: ``authority_created == False``.
Lazy-imports ``numpy`` inside the synthesizer only.
"""
from __future__ import annotations

import math
import random
from typing import Any

from .genomes.contract import Executable, IntelligenceGenome, answer

MAX_VARS = 6
DEFAULT_MAX_GATES = 24
DEFAULT_MAX_ITERS = 300
FAMILY = "difflogic"
OPERATION = "difflogic_synthesize"
INTELLIGENCE_ID = "basal.difflogic.uint64_circuit"

OP_NAMES = {
    0: "FALSE",
    1: "NOR",
    2: "NOT_A_AND_B",
    3: "NOT_A",
    4: "A_AND_NOT_B",
    5: "NOT_B",
    6: "XOR",
    7: "NAND",
    8: "AND",
    9: "XNOR",
    10: "B",
    11: "NOT_A_OR_B",
    12: "A",
    13: "A_OR_NOT_B",
    14: "OR",
    15: "TRUE",
}

LINEAGE = (
    "PART_B_31_DIFFLOGIC_UINT64_CIRCUIT",
    "Petersen et al. (2022) Deep Differentiable Logic Gate Networks (NeurIPS)",
    "Zero-float uint64 bitwise truth-table compilation with exhaustive pure-integer equivalence check",
)


def _is_exact_int(v: Any) -> bool:
    return type(v) is int


def _validate_target(data: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(data, dict):
        return None, "data must be a dict"
    n_vars = data.get("n_vars")
    if not _is_exact_int(n_vars) or not 1 <= n_vars <= MAX_VARS:
        return None, f"n_vars must be int in [1, {MAX_VARS}]"
    target_bits = data.get("target_bits")
    expected_len = 1 << n_vars
    if not isinstance(target_bits, list) or len(target_bits) != expected_len:
        return None, f"target_bits must be a list of length 2^{n_vars}={expected_len}"
    if any(not _is_exact_int(b) or b not in (0, 1) for b in target_bits):
        return None, "target_bits entries must be exact ints 0 or 1"
    max_iters = data.get("max_iters", DEFAULT_MAX_ITERS)
    if not _is_exact_int(max_iters) or max_iters < 1 or max_iters > 2000:
        return None, "max_iters must be int in [1, 2000]"
    max_gates = data.get("max_gates", DEFAULT_MAX_GATES)
    if not _is_exact_int(max_gates) or max_gates < 1 or max_gates > 64:
        return None, "max_gates must be int in [1, 64]"
    seed = data.get("seed", 0)
    if not _is_exact_int(seed):
        return None, "seed must be int"
    return {
        "n_vars": n_vars,
        "target_bits": list(target_bits),
        "max_iters": max_iters,
        "max_gates": max_gates,
        "seed": seed,
    }, None


def _input_masks(n_vars: int) -> list[int]:
    n_rows = 1 << n_vars
    masks = []
    for i in range(n_vars):
        m = 0
        for r in range(n_rows):
            if (r >> i) & 1:
                m |= 1 << r
        masks.append(m)
    return masks


def _target_mask(target_bits: list[int]) -> int:
    m = 0
    for r, b in enumerate(target_bits):
        if b:
            m |= 1 << r
    return m


def _apply_op_mask(wa: int, wb: int, op_id: int, full_mask: int) -> int:
    """Zero-float uint64 bitwise evaluation of one 2-input Boolean operator across up to 64 rows."""
    nwa = (~wa) & full_mask
    nwb = (~wb) & full_mask
    out = 0
    if op_id & 1:
        out |= nwa & nwb
    if op_id & 2:
        out |= nwa & wb
    if op_id & 4:
        out |= wa & nwb
    if op_id & 8:
        out |= wa & wb
    return out


def eval_circuit_uint64(gates: list[list[int]], output_wire: int, n_vars: int) -> int:
    """Sub-millisecond pure-integer uint64 truth-table evaluator (zero floats)."""
    full_mask = (1 << (1 << n_vars)) - 1
    wires = _input_masks(n_vars)
    for in_a, in_b, op_id in gates:
        wires.append(_apply_op_mask(wires[in_a], wires[in_b], op_id, full_mask))
    return wires[output_wire] & full_mask


def _prune_circuit(gates: list[list[int]], output_wire: int, n_vars: int) -> tuple[list[list[int]], int]:
    """Drop unreachable gates while keeping acyclic topological indices intact."""
    keep: set[int] = set()
    stack = [output_wire]
    while stack:
        w = stack.pop()
        if w < n_vars or w in keep:
            continue
        keep.add(w)
        a, b, _ = gates[w - n_vars]
        stack.append(a)
        stack.append(b)
    remap = {i: i for i in range(n_vars)}
    new_gates: list[list[int]] = []
    for old_idx in sorted(keep):
        a, b, op_id = gates[old_idx - n_vars]
        new_id = n_vars + len(new_gates)
        remap[old_idx] = new_id
        new_gates.append([remap[a], remap[b], op_id])
    return new_gates, remap[output_wire]


def _build_layer_topology(n_vars: int, max_gates: int) -> list[list[tuple[int, int]]]:
    """Deterministic compact feed-forward topology pairing earlier wires."""
    if n_vars == 1:
        return [[(0, 0)]]
    # Layer 0: all unique pairs of input wires (bounded for n_vars <= 6: max 15 pairs).
    pairs_l0: list[tuple[int, int]] = []
    for i in range(n_vars):
        for j in range(i + 1, n_vars):
            pairs_l0.append((i, j))
    if len(pairs_l0) >= max_gates:
        return [pairs_l0[:max_gates]]

    layers: list[list[tuple[int, int]]] = [pairs_l0]
    used = len(pairs_l0)
    prev_start = 0
    cur_end = n_vars + used
    l0_start = n_vars

    # Layer 1: combine layer-0 outputs (or layer-0 with inputs) to hit depth-2/3 Boolean rules.
    remaining = max_gates - used
    if remaining <= 0:
        return layers
    cand_l1: list[tuple[int, int]] = []
    l0_wires = list(range(l0_start, cur_end))
    for idx_i in range(len(l0_wires)):
        for idx_j in range(idx_i + 1, len(l0_wires)):
            cand_l1.append((l0_wires[idx_i], l0_wires[idx_j]))
    # Include cross pairs between l0 wires and inputs for MUX/majority/parity efficiency.
    for w in l0_wires:
        for inp in range(n_vars):
            cand_l1.append((w, inp))
    width_l1 = min(len(cand_l1), max(1, remaining - 2)) if remaining > 3 else min(len(cand_l1), remaining)
    # Strided pick if capped to retain diversity across inputs.
    if len(cand_l1) > width_l1:
        step = len(cand_l1) / width_l1
        chosen_l1 = [cand_l1[int(i * step)] for i in range(width_l1)]
    else:
        chosen_l1 = cand_l1[:width_l1]
    if chosen_l1:
        layers.append(chosen_l1)
        used += len(chosen_l1)
        l1_start = cur_end
        cur_end += len(chosen_l1)
    else:
        l1_start = prev_start

    # Final output aggregator layer if budget allows.
    rem = max_gates - used
    if rem > 0 and cur_end - l1_start >= 2:
        chosen_l2: list[tuple[int, int]] = []
        for idx_i in range(l1_start, cur_end):
            for idx_j in range(idx_i + 1, cur_end):
                chosen_l2.append((idx_i, idx_j))
                if len(chosen_l2) >= rem:
                    break
            if len(chosen_l2) >= rem:
                break
        if chosen_l2:
            layers.append(chosen_l2)
    return layers


def _truth_matrix() -> Any:
    import numpy as np

    mat = np.zeros((16, 4), dtype=np.float64)
    for op_id in range(16):
        for k in range(4):
            mat[op_id, k] = float((op_id >> k) & 1)
    return mat


def _softmax_rows(logits: Any, tau: float) -> Any:
    import numpy as np

    scaled = logits / max(tau, 0.05)
    scaled = scaled - np.max(scaled, axis=1, keepdims=True)
    ex = np.exp(scaled)
    return ex / np.sum(ex, axis=1, keepdims=True)


def _relax_search(
    n_vars: int,
    target_bits: list[int],
    *,
    max_iters: int,
    max_gates: int,
    seed: int,
) -> tuple[list[list[int]], int, int] | None:
    """Differentiable softmax relaxation over all 16 Boolean ops with analytical backprop."""
    import numpy as np

    n_rows = 1 << n_vars
    full_mask = (1 << n_rows) - 1
    tgt_mask = _target_mask(target_bits)

    # Exact shortcut check for single-variable/constant functions (still compiles valid 1-gate circuit).
    input_masks = _input_masks(n_vars)
    for i in range(n_vars):
        if input_masks[i] == tgt_mask:
            return [[i, i, 12]], n_vars, 0  # A
        if ((~input_masks[i]) & full_mask) == tgt_mask:
            return [[i, i, 3]], n_vars, 0  # NOT_A
    if tgt_mask == 0:
        return [[0, 0, 0]], n_vars, 0
    if tgt_mask == full_mask:
        return [[0, 0, 15]], n_vars, 0

    # Check if any single 2-input gate matches immediately.
    if n_vars >= 2:
        for i in range(n_vars):
            for j in range(i + 1, n_vars):
                for op_id in range(16):
                    if _apply_op_mask(input_masks[i], input_masks[j], op_id, full_mask) == tgt_mask:
                        return [[i, j, op_id]], n_vars, 0

    layers = _build_layer_topology(n_vars, max_gates)
    flat_pairs = [pair for layer in layers for pair in layer]
    n_gates = len(flat_pairs)
    if n_gates == 0:
        return None

    tmat = _truth_matrix()  # (16, 4)
    y_target = np.asarray(target_bits, dtype=np.float64)
    input_vals = np.zeros((n_vars, n_rows), dtype=np.float64)
    for i in range(n_vars):
        for r in range(n_rows):
            input_vals[i, r] = float((r >> i) & 1)

    restarts = 4
    iters_per_restart = max(1, max_iters // restarts)
    lr = 0.35

    for restart in range(restarts):
        rng = np.random.Generator(np.random.PCG64((int(seed) + 1) * 1009 + restart * 97 + n_vars * 31))
        logits = rng.normal(0.0, 0.4, size=(n_gates, 16))
        m_adam = np.zeros_like(logits)
        v_adam = np.zeros_like(logits)
        beta1, beta2, eps = 0.9, 0.999, 1e-8

        for step in range(1, iters_per_restart + 1):
            frac = step / max(1, iters_per_restart)
            tau = 1.0 * (1.0 - frac) + 0.15 * frac
            probs = _softmax_rows(logits, tau)  # (G, 16)
            t_coeffs = probs @ tmat  # (G, 4)

            wires = [input_vals[i] for i in range(n_vars)]
            p_cache: list[Any] = []
            q_cache: list[Any] = []
            phi_cache: list[Any] = []

            for g in range(n_gates):
                a_idx, b_idx = flat_pairs[g]
                p = wires[a_idx]
                q = wires[b_idx]
                om_p = 1.0 - p
                om_q = 1.0 - q
                phi = np.stack([om_p * om_q, om_p * q, p * om_q, p * q], axis=0)  # (4, R)
                wires.append(t_coeffs[g] @ phi)
                p_cache.append(p)
                q_cache.append(q)
                phi_cache.append(phi)

            # Check discrete compiled argmax circuit at periodic steps and final step.
            if step == 1 or step % 10 == 0 or step == iters_per_restart:
                cand_gates = [[flat_pairs[g][0], flat_pairs[g][1], int(np.argmax(logits[g]))] for g in range(n_gates)]
                w_masks = _input_masks(n_vars)
                for w_idx, (ia, ib, oid) in enumerate(cand_gates):
                    wm = _apply_op_mask(w_masks[ia], w_masks[ib], oid, full_mask)
                    w_masks.append(wm)
                    if wm == tgt_mask:
                        pruned, out_w = _prune_circuit(cand_gates, n_vars + w_idx, n_vars)
                        return pruned, out_w, restart * iters_per_restart + step

            # Soft-min attention loss over all gate wires to locate best matching node cleanly.
            gate_outs = np.stack(wires[n_vars:], axis=0)  # (G, R)
            mses = np.mean((gate_outs - y_target[None, :]) ** 2, axis=1)  # (G,)
            sel_logits = -mses * 20.0
            sel_logits -= np.max(sel_logits)
            sel_w = np.exp(sel_logits)
            sel_w /= np.sum(sel_w)

            d_wires = [np.zeros(n_rows, dtype=np.float64) for _ in range(n_vars + n_gates)]
            for g in range(n_gates):
                d_wires[n_vars + g] = (2.0 / n_rows) * sel_w[g] * (gate_outs[g] - y_target)

            grad_logits = np.zeros_like(logits)
            for g in range(n_gates - 1, -1, -1):
                dy = d_wires[n_vars + g]
                if not np.any(dy):
                    continue
                d_t = phi_cache[g] @ dy  # (4,)
                d_p_op = tmat @ d_t  # (16,)
                pg = probs[g]
                grad_logits[g] = (pg * (d_p_op - float(np.dot(pg, d_p_op)))) / max(tau, 0.05)
                tc = t_coeffs[g]
                p = p_cache[g]
                q = q_cache[g]
                ia, ib = flat_pairs[g]
                d_wires[ia] += dy * ((tc[2] - tc[0]) * (1.0 - q) + (tc[3] - tc[1]) * q)
                d_wires[ib] += dy * ((tc[1] - tc[0]) * (1.0 - p) + (tc[3] - tc[2]) * p)

            # Deterministic Adam update.
            m_adam = beta1 * m_adam + (1.0 - beta1) * grad_logits
            v_adam = beta2 * v_adam + (1.0 - beta2) * (grad_logits ** 2)
            m_hat = m_adam / (1.0 - beta1 ** step)
            v_hat = v_adam / (1.0 - beta2 ** step)
            logits -= lr * m_hat / (np.sqrt(v_hat) + eps)

    return None


def synthesize_difflogic(data: dict[str, Any], budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """Synthesize a verified zero-float uint64 Boolean circuit via differentiable relaxation."""
    parsed, err = _validate_target(data)
    if err is not None:
        return answer(None, {"reason": err, "authority_created": False}, status="ABSTAIN", missing=[err])

    n_vars = parsed["n_vars"]
    target_bits = parsed["target_bits"]
    found = _relax_search(
        n_vars,
        target_bits,
        max_iters=parsed["max_iters"],
        max_gates=parsed["max_gates"],
        seed=parsed["seed"],
    )
    if found is None:
        return answer(
            None,
            {
                "reason": "NO_EXACT_CIRCUIT_FOUND",
                "n_vars": n_vars,
                "max_iters": parsed["max_iters"],
                "max_gates": parsed["max_gates"],
                "authority_created": False,
            },
            status="UNKNOWN",
            missing=["differentiable relaxation did not converge to 100% truth-table equivalence"],
        )

    gates, output_wire, steps_used = found
    tgt_mask = _target_mask(target_bits)
    compiled_mask = eval_circuit_uint64(gates, output_wire, n_vars)
    total_rows = 1 << n_vars
    matched_rows = sum(1 for r in range(total_rows) if ((compiled_mask >> r) & 1) == target_bits[r])
    exact_eq = (compiled_mask == tgt_mask) and (matched_rows == total_rows)
    if not exact_eq:
        return answer(
            None,
            {"reason": "EQUIVALENCE_CHECK_FAILED", "authority_created": False},
            status="UNKNOWN",
            missing=["compiled circuit failed exact truth-table equality"],
        )

    out = {
        "n_vars": int(n_vars),
        "gates": [[int(a), int(b), int(op)] for a, b, op in gates],
        "output_wire": int(output_wire),
        "gate_count": int(len(gates)),
        "compiled_mask": int(compiled_mask),
        "target_mask": int(tgt_mask),
        "matched_rows": int(matched_rows),
        "total_rows": int(total_rows),
        "exact_equivalence": True,
        "zero_float_ops": True,
    }
    cert = {
        "method": "difflogic_softmax_16op_uint64_compile",
        "search_steps": int(steps_used),
        "seed": int(parsed["seed"]),
        "op_names": [OP_NAMES[op] for _, _, op in gates],
        "authority_created": False,
    }
    return answer(out, cert)


def _contains_float(obj: Any) -> bool:
    if isinstance(obj, float):
        return True
    if isinstance(obj, list):
        return any(_contains_float(x) for x in obj)
    if isinstance(obj, dict):
        return any(_contains_float(v) for v in obj.values())
    return False


def verify_difflogic(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Model-free pure-integer exhaustive verifier over all 2^n assignments (zero floats, zero numpy)."""
    expected_keys = {
        "n_vars",
        "gates",
        "output_wire",
        "gate_count",
        "compiled_mask",
        "target_mask",
        "matched_rows",
        "total_rows",
        "exact_equivalence",
        "zero_float_ops",
    }
    if not isinstance(output, dict) or set(output.keys()) != expected_keys:
        return {"output_well_formed": False}

    parsed, err = _validate_target(data)
    if err is not None:
        return {"input_valid": False}

    if _contains_float(output):
        return {"zero_floats_in_output": False}

    n_vars = parsed["n_vars"]
    target_bits = parsed["target_bits"]
    total_rows = 1 << n_vars
    expected_target_mask = sum((b << r) for r, b in enumerate(target_bits))

    gates = output["gates"]
    if not isinstance(gates, list) or not gates:
        return {"gates_well_formed": False}

    dag_ok = True
    ops_ok = True
    for idx, g in enumerate(gates):
        if not isinstance(g, list) or len(g) != 3 or not all(_is_exact_int(x) for x in g):
            return {"gates_well_formed": False}
        in_a, in_b, op_id = g
        limit = n_vars + idx
        if not (0 <= in_a < limit and 0 <= in_b < limit):
            dag_ok = False
        if not (0 <= op_id <= 15):
            ops_ok = False

    if not dag_ok or not ops_ok:
        return {"acyclic_dag": dag_ok, "valid_op_ids": ops_ok}

    out_wire = output["output_wire"]
    if not _is_exact_int(out_wire) or not (0 <= out_wire < n_vars + len(gates)):
        return {"output_wire_valid": False}

    # Independent exhaustive row-by-row simulation (no bitmask shortcut shared with solver).
    computed_mask = 0
    matched = 0
    for r in range(total_rows):
        wire_vals = [(r >> i) & 1 for i in range(n_vars)]
        for in_a, in_b, op_id in gates:
            va = wire_vals[in_a]
            vb = wire_vals[in_b]
            wire_vals.append((op_id >> (2 * va + vb)) & 1)
        pred = wire_vals[out_wire]
        if pred:
            computed_mask |= 1 << r
        if pred == target_bits[r]:
            matched += 1

    exact_eq = (computed_mask == expected_target_mask) and (matched == total_rows)
    checks = {
        "n_vars_exact": _is_exact_int(output["n_vars"]) and output["n_vars"] == n_vars,
        "gate_count_exact": _is_exact_int(output["gate_count"]) and output["gate_count"] == len(gates),
        "acyclic_dag": dag_ok,
        "valid_op_ids": ops_ok,
        "compiled_mask_exact": _is_exact_int(output["compiled_mask"]) and output["compiled_mask"] == computed_mask,
        "target_mask_exact": _is_exact_int(output["target_mask"]) and output["target_mask"] == expected_target_mask,
        "matched_rows_exact": _is_exact_int(output["matched_rows"]) and output["matched_rows"] == matched,
        "total_rows_exact": _is_exact_int(output["total_rows"]) and output["total_rows"] == total_rows,
        "exact_equivalence_true": type(output["exact_equivalence"]) is bool and output["exact_equivalence"] is True and exact_eq,
        "zero_float_ops_true": type(output["zero_float_ops"]) is bool and output["zero_float_ops"] is True,
    }
    if isinstance(cert, dict) and "authority_created" in cert:
        checks["no_authority_created"] = cert["authority_created"] is False
    return checks


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    return synthesize_difflogic(data, budget)


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    return verify_difflogic(data, output, cert)


def _table(n_vars: int, fn) -> list[int]:
    return [1 if fn([(r >> i) & 1 for i in range(n_vars)]) else 0 for r in range(1 << n_vars)]


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    kind = int(seed) % 6
    if kind == 0:
        n_vars, bits, name = 2, _table(2, lambda x: x[0] ^ x[1]), "xor2"
    elif kind == 1:
        n_vars, bits, name = 3, _table(3, lambda x: (x[0] + x[1] + x[2]) >= 2), "majority3"
    elif kind == 2:
        n_vars, bits, name = 3, _table(3, lambda x: x[0] ^ x[1] ^ x[2]), "parity3"
    elif kind == 3:
        n_vars, bits, name = 3, _table(3, lambda x: x[1] if x[0] else x[2]), "mux2to1"
    elif kind == 4:
        n_vars, bits, name = 4, _table(4, lambda x: (x[0] ^ x[1]) & (x[2] | (1 - x[3]))), "combo4"
    else:
        n_vars, bits, name = 4, _table(4, lambda x: (x[0] == x[2]) and (x[1] == x[3])), "eq2bit"
    data = {
        "n_vars": n_vars,
        "target_bits": bits,
        "max_iters": DEFAULT_MAX_ITERS,
        "max_gates": DEFAULT_MAX_GATES,
        "seed": int(seed),
    }
    truth = {"name": name, "target_mask": _target_mask(bits), "n_vars": n_vars}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or "gate_count" not in output:
        return {"quality": -10.0, "category": "abstain"}
    ok = output.get("exact_equivalence") is True and output.get("compiled_mask") == truth["target_mask"]
    if not ok:
        return {"quality": -5.0, "category": "wrong"}
    return {"quality": 10.0 - 0.1 * float(output["gate_count"]), "category": "correct"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    """Single-gate best match (no multi-gate composition)."""
    parsed, err = _validate_target(data)
    if err is not None:
        return None
    n_vars = parsed["n_vars"]
    bits = parsed["target_bits"]
    total = 1 << n_vars
    full_mask = (1 << total) - 1
    tgt = _target_mask(bits)
    in_masks = _input_masks(n_vars)
    best_tuple = (-1, 0, 0, 0, 0)
    for i in range(n_vars):
        for j in range(n_vars):
            for op in range(16):
                cm = _apply_op_mask(in_masks[i], in_masks[j], op, full_mask)
                hits = sum(1 for r in range(total) if ((cm >> r) & 1) == bits[r])
                if hits > best_tuple[0]:
                    best_tuple = (hits, i, j, op, cm)
    hits, i, j, op, cm = best_tuple
    return {
        "n_vars": n_vars,
        "gates": [[i, j, op]],
        "output_wire": n_vars,
        "gate_count": 1,
        "compiled_mask": cm,
        "target_mask": tgt,
        "matched_rows": hits,
        "total_rows": total,
        "exact_equivalence": cm == tgt,
        "zero_float_ops": True,
    }


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    """Canonical sum-of-products (DNF) gate compiler (exact, deployable, typically more gates)."""
    parsed, err = _validate_target(data)
    if err is not None:
        return None
    n_vars = parsed["n_vars"]
    bits = parsed["target_bits"]
    total = 1 << n_vars
    tgt = _target_mask(bits)
    gates: list[list[int]] = []
    # Build inverted input wires lazily.
    inv_wire: dict[int, int] = {}
    for i in range(n_vars):
        gates.append([i, i, 3])  # NOT_A (NOT i)
        inv_wire[i] = n_vars + len(gates) - 1
    minterms: list[int] = []
    for r, b in enumerate(bits):
        if b == 0:
            continue
        lits = [i if ((r >> i) & 1) else inv_wire[i] for i in range(n_vars)]
        cur = lits[0]
        for nxt in lits[1:]:
            gates.append([cur, nxt, 8])  # AND
            cur = n_vars + len(gates) - 1
        minterms.append(cur)
    if not minterms:
        gates.append([0, 0, 0])
        out_w = n_vars + len(gates) - 1
    else:
        cur = minterms[0]
        for nxt in minterms[1:]:
            gates.append([cur, nxt, 14])  # OR
            cur = n_vars + len(gates) - 1
        out_w = cur
    cm = eval_circuit_uint64(gates, out_w, n_vars)
    return {
        "n_vars": n_vars,
        "gates": gates,
        "output_wire": out_w,
        "gate_count": len(gates),
        "compiled_mask": cm,
        "target_mask": tgt,
        "matched_rows": total if cm == tgt else 0,
        "total_rows": total,
        "exact_equivalence": cm == tgt,
        "zero_float_ops": True,
    }


def subregion(data: dict[str, Any]) -> str:
    return f"vars_{data.get('n_vars', 0)}"


EXECUTABLE = Executable(
    genome=IntelligenceGenome(
        intelligence_id=INTELLIGENCE_ID,
        version="1.0.0",
        family=FAMILY,
        layer=1,
        operation=OPERATION,
        epistemic_class="deductive",
        subgeometry="differentiable 16-op logic-gate network synthesis compiled to zero-float uint64 circuits",
        source_provenance="Petersen et al. (2022) DiffLogic + pure-integer uint64 truth-table verification",
        buildability="BUILDABLE_NOW",
        native_representation="Boolean truth table target_bits of length 2^n_vars (n_vars <= 6)",
        required_inputs=("n_vars", "target_bits"),
        output_contract={
            "n_vars": "int",
            "gates": "list[[in_a, in_b, op_id]]",
            "output_wire": "int",
            "gate_count": "int",
            "compiled_mask": "int",
            "target_mask": "int",
            "matched_rows": "int",
            "total_rows": "int",
            "exact_equivalence": "bool",
            "zero_float_ops": "bool",
        },
        algorithm_or_runtime="softmax relaxation over 16 Boolean ops with analytical Adam backprop -> pruned uint64 DAG",
        parameters={"max_vars": MAX_VARS, "max_iters": DEFAULT_MAX_ITERS, "max_gates": DEFAULT_MAX_GATES},
        memory_model="stateless; emits pure-integer circuit",
        learning_rule="gradient descent on soft-min MSE over relaxed 16-operator expectations",
        composition_inputs=("n_vars", "target_bits"),
        composition_outputs=("gates", "output_wire", "compiled_mask", "exact_equivalence"),
        evidence_type="exhaustive_check",
        verification_method="pure-integer zero-float exhaustive evaluation of every assignment 0..2^n-1 + acyclic DAG & op_id check",
        confidence_semantics="100% exhaustive proof over all 2^n Boolean inputs when exact_equivalence is True",
        resource_profile="lazy numpy during search only; zero-float pure-integer execution and verification",
        latency_profile="milliseconds synthesis; sub-microsecond uint64 evaluation",
        known_strengths=("zero-float compiled execution", "exact exhaustive verification", "compact pruned DAGs vs DNF"),
        known_failure_modes=("non-convex relaxation can stall on deep parity/random tables", "capped at n_vars <= 6"),
        counterindications=("n_vars > 6", "continuous numerical optimization", "partial approximate tables required"),
        abstention_conditions=("n_vars outside [1, 6]", "non-binary target", "wrong table length", "search fails to reach 100% match"),
        benchmark_suite="xor2, majority3, parity3, mux2to1, combo4, eq2bit (dev seeds 0-9)",
        baseline="best single 2-input Boolean gate",
        competitor="canonical sum-of-products (DNF) gate compiler",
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
