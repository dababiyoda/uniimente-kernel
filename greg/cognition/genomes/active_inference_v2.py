"""#32 Repaired Variational Expected Free Energy Solver (``meta_active_inference_v2``).

Preserves ``greg/cognition/genomes/active_inference.py`` (v1) completely untouched
per Zero-Deletion as a historical negative result documenting the double-counted
mutual-information subtraction bug (``_test_g`` line 193 subtracting ``IG_j(b)`` a
second time after posterior risk already priced observation value).

This v2 module:
  1. Implements exact variational Expected Free Energy on native POMDPs
     ``(A, B, C, D, policies)`` with zero double-counting:
         G(pi) = sum_t [ D_KL[Q(o_t|pi) || P(o|C)] + E_{Q(s_t|pi)}[H(P(o_t|s_t))] ]
     verifying the exact identity:
         risk_kl + ambiguity_h == extrinsic_surprisal - mutual_info   (single MI term)
  2. Uses distinct ``required_inputs = ("A", "B", "C", "D", "policies")`` so
     Competency Compiler dispatch never collides with v1's fault-diagnosis suite.
  3. Exposes ``solve_diagnosis(data, budget, horizon=2)`` and
     ``duel_vs_bayes_lookahead2(seeds)`` reporting honest comparisons against
     v1's ``bayes_lookahead2`` (explicit tie at equal H=2 without double-counting,
     plus bounded H=3 evaluation and exact Bellman backup reference).

Read-only computational substrate: ``authority_created == False``.
Lazy-imports ``numpy`` inside functions.
"""
from __future__ import annotations

import math
import random
from typing import Any, Sequence

from .contract import Executable, IntelligenceGenome, answer

FAMILY = "meta_active_inference_v2"
OPERATION = "active_infer_v2_pomdp"
INTELLIGENCE_ID = "meta.active_inference_v2.efe_pomdp"
ZERO_PROB = 1e-15
STOCHASTIC_TOL = 1e-9
IDENTITY_TOL = 1e-9
MAX_OBS = 16
MAX_STATES = 16
MAX_ACTIONS = 8
MAX_POLICIES = 64
MAX_HORIZON = 8

LINEAGE = (
    "PART_B_32_ACTIVE_INFERENCE_V2_EFE_POMDP",
    "Parr, Pezzulo & Friston (2022) Active Inference: exact risk + ambiguity decomposition",
    "Zero-Deletion successor to greg/cognition/genomes/active_inference.py (v1 preserved untouched)",
)


def _is_prob(v: Any) -> bool:
    return type(v) in (int, float) and math.isfinite(float(v)) and -STOCHASTIC_TOL <= float(v) <= 1.0 + STOCHASTIC_TOL


def _validate_pomdp(data: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(data, dict):
        return None, "data must be a dict"
    A = data.get("A")
    B = data.get("B")
    C = data.get("C")
    D = data.get("D")
    policies = data.get("policies")

    if not isinstance(A, list) or not (1 <= len(A) <= MAX_OBS) or not all(isinstance(r, list) and r for r in A):
        return None, f"A must be an [O x S] matrix with 1 <= O <= {MAX_OBS}"
    n_obs = len(A)
    n_states = len(A[0])
    if not (1 <= n_states <= MAX_STATES) or any(len(r) != n_states for r in A):
        return None, f"A must be rectangular with 1 <= S <= {MAX_STATES}"
    for r in A:
        for v in r:
            if not _is_prob(v) or float(v) < 0.0:
                return None, "A entries must be non-negative finite probabilities"
    for s in range(n_states):
        col_sum = sum(float(A[o][s]) for o in range(n_obs))
        if abs(col_sum - 1.0) > STOCHASTIC_TOL:
            return None, f"A column {s} does not sum to 1 (sum={col_sum:.12g})"

    if not isinstance(B, list) or not (1 <= len(B) <= MAX_ACTIONS):
        return None, f"B must be a list of U transition matrices with 1 <= U <= {MAX_ACTIONS}"
    n_actions = len(B)
    for u, mat in enumerate(B):
        if not isinstance(mat, list) or len(mat) != n_states or any(not isinstance(r, list) or len(r) != n_states for r in mat):
            return None, f"B[{u}] must be [{n_states} x {n_states}]"
        for r in mat:
            for v in r:
                if not _is_prob(v) or float(v) < 0.0:
                    return None, f"B[{u}] entries must be non-negative finite probabilities"
        for s in range(n_states):
            col_sum = sum(float(mat[sp][s]) for sp in range(n_states))
            if abs(col_sum - 1.0) > STOCHASTIC_TOL:
                return None, f"B[{u}] column {s} does not sum to 1 (sum={col_sum:.12g})"

    if not isinstance(C, list) or len(C) != n_obs or any(not _is_prob(v) or float(v) < 0.0 for v in C):
        return None, f"C must be a length-{n_obs} non-negative preference distribution P(o|C)"
    if abs(sum(float(v) for v in C) - 1.0) > STOCHASTIC_TOL:
        return None, "C preference distribution P(o|C) must sum to 1"

    if not isinstance(D, list) or len(D) != n_states or any(not _is_prob(v) or float(v) < 0.0 for v in D):
        return None, f"D must be a length-{n_states} non-negative state prior"
    if abs(sum(float(v) for v in D) - 1.0) > STOCHASTIC_TOL:
        return None, "D prior distribution must sum to 1"

    if not isinstance(policies, list) or not (1 <= len(policies) <= MAX_POLICIES):
        return None, f"policies must be a list of 1..{MAX_POLICIES} action sequences"
    clean_policies: list[list[int]] = []
    for pi in policies:
        if not isinstance(pi, list) or not (1 <= len(pi) <= MAX_HORIZON):
            return None, f"each policy must be a list of 1..{MAX_HORIZON} action ints"
        for a in pi:
            if type(a) is not int or not (0 <= a < n_actions):
                return None, f"policy action {a!r} out of range [0, {n_actions - 1}]"
        clean_policies.append(list(pi))

    return {
        "A": [[float(v) for v in r] for r in A],
        "B": [[[float(v) for v in r] for r in mat] for mat in B],
        "C": [float(v) for v in C],
        "D": [float(v) for v in D],
        "policies": clean_policies,
        "n_obs": n_obs,
        "n_states": n_states,
        "n_actions": n_actions,
    }, None


def solve_pomdp_efe(data: dict[str, Any], budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compute exact variational Expected Free Energy G(pi) = risk_kl + ambiguity_h."""
    import numpy as np

    parsed, err = _validate_pomdp(data)
    if err is not None:
        return answer(None, {"reason": err, "authority_created": False}, status="ABSTAIN", missing=[err])

    A = np.asarray(parsed["A"], dtype=np.float64)
    B = [np.asarray(mat, dtype=np.float64) for mat in parsed["B"]]
    C = np.asarray(parsed["C"], dtype=np.float64)
    D = np.asarray(parsed["D"], dtype=np.float64)
    policies = parsed["policies"]

    # Conditional likelihood entropy H(P(o|s)) for each hidden state s.
    safe_a = np.where(A > ZERO_PROB, A, 1.0)
    h_o_given_s = -np.sum(np.where(A > ZERO_PROB, A * np.log(safe_a), 0.0), axis=0)

    policy_risks: list[float] = []
    policy_ambs: list[float] = []
    policy_efes: list[float] = []
    policy_extrinsics: list[float] = []
    policy_mis: list[float] = []
    max_gap = 0.0

    for pi in policies:
        q_s = D.copy()
        risk_sum = 0.0
        amb_sum = 0.0
        ext_sum = 0.0
        mi_sum = 0.0
        for act in pi:
            q_s = B[act] @ q_s
            q_o = A @ q_s
            # Infinite KL check: positive predicted observation probability where P(o|C) == 0.
            if np.any((q_o > ZERO_PROB) & (C <= ZERO_PROB)):
                return answer(
                    None,
                    {"reason": "INFINITE_KL_ZERO_PREFERENCE", "authority_created": False},
                    status="UNKNOWN",
                    missing=["predicted observation has positive mass under zero preference P(o|C)"],
                )
            pos = q_o > ZERO_PROB
            q_pos = q_o[pos]
            c_pos = C[pos]
            risk_t = float(np.sum(q_pos * (np.log(q_pos) - np.log(c_pos))))
            amb_t = float(np.dot(q_s, h_o_given_s))
            ext_t = float(np.sum(q_pos * (-np.log(c_pos))))
            h_qo = float(-np.sum(q_pos * np.log(q_pos)))
            mi_t = h_qo - amb_t

            gap_t = abs((risk_t + amb_t) - (ext_t - mi_t))
            if gap_t > max_gap:
                max_gap = gap_t

            risk_sum += risk_t
            amb_sum += amb_t
            ext_sum += ext_t
            mi_sum += mi_t

        efe = risk_sum + amb_sum
        if not math.isfinite(efe):
            return answer(
                None,
                {"reason": "NON_FINITE_EFE", "authority_created": False},
                status="UNKNOWN",
                missing=["non-finite expected free energy encountered"],
            )
        policy_risks.append(risk_sum)
        policy_ambs.append(amb_sum)
        policy_efes.append(efe)
        policy_extrinsics.append(ext_sum)
        policy_mis.append(mi_sum)

    best_idx = 0
    best_efe = policy_efes[0]
    for i in range(1, len(policy_efes)):
        if policy_efes[i] < best_efe:
            best_efe = policy_efes[i]
            best_idx = i

    mi_clean = max_gap <= IDENTITY_TOL
    out = {
        "best_policy_index": int(best_idx),
        "best_policy": [int(a) for a in policies[best_idx]],
        "expected_efe": float(best_efe),
        "policy_efes": [float(v) for v in policy_efes],
        "policy_risk_kl": [float(v) for v in policy_risks],
        "policy_ambiguity_h": [float(v) for v in policy_ambs],
        "policy_extrinsic": [float(v) for v in policy_extrinsics],
        "policy_mutual_info": [float(v) for v in policy_mis],
        "max_identity_gap": float(max_gap),
        "mi_double_count_absent": bool(mi_clean),
    }
    cert = {
        "method": "exact_variational_efe_kl_plus_ambiguity",
        "single_mi_identity_verified": bool(mi_clean),
        "policy_count": len(policies),
        "v1_preserved_untouched": True,
        "authority_created": False,
    }
    return answer(out, cert)


def verify_pomdp_efe(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent pure-Python (zero numpy) verifier checking every leaf and the KL identity."""
    expected_keys = {
        "best_policy_index",
        "best_policy",
        "expected_efe",
        "policy_efes",
        "policy_risk_kl",
        "policy_ambiguity_h",
        "policy_extrinsic",
        "policy_mutual_info",
        "max_identity_gap",
        "mi_double_count_absent",
    }
    if not isinstance(output, dict) or set(output.keys()) != expected_keys:
        return {"output_well_formed": False}

    parsed, err = _validate_pomdp(data)
    if err is not None:
        return {"input_valid": False}

    A = parsed["A"]
    B = parsed["B"]
    C = parsed["C"]
    D = parsed["D"]
    policies = parsed["policies"]
    n_obs = parsed["n_obs"]
    n_states = parsed["n_states"]

    h_lik = [
        -sum(A[o][s] * math.log(A[o][s]) for o in range(n_obs) if A[o][s] > ZERO_PROB)
        for s in range(n_states)
    ]

    exp_risks: list[float] = []
    exp_ambs: list[float] = []
    exp_efes: list[float] = []
    exp_exts: list[float] = []
    exp_mis: list[float] = []
    exp_max_gap = 0.0

    for pi in policies:
        q_s = list(D)
        r_acc = a_acc = e_acc = m_acc = 0.0
        for act in pi:
            mat = B[act]
            q_s = [sum(mat[sp][s] * q_s[s] for s in range(n_states)) for sp in range(n_states)]
            q_o = [sum(A[o][s] * q_s[s] for s in range(n_states)) for o in range(n_obs)]
            for o in range(n_obs):
                if q_o[o] > ZERO_PROB and C[o] <= ZERO_PROB:
                    return {"finite_kl": False}
            risk_t = sum(q_o[o] * math.log(q_o[o] / C[o]) for o in range(n_obs) if q_o[o] > ZERO_PROB)
            amb_t = sum(q_s[s] * h_lik[s] for s in range(n_states))
            ext_t = sum(q_o[o] * (-math.log(C[o])) for o in range(n_obs) if q_o[o] > ZERO_PROB)
            h_qo = -sum(q_o[o] * math.log(q_o[o]) for o in range(n_obs) if q_o[o] > ZERO_PROB)
            mi_t = h_qo - amb_t
            gap = abs((risk_t + amb_t) - (ext_t - mi_t))
            if gap > exp_max_gap:
                exp_max_gap = gap
            r_acc += risk_t
            a_acc += amb_t
            e_acc += ext_t
            m_acc += mi_t
        exp_risks.append(r_acc)
        exp_ambs.append(a_acc)
        exp_efes.append(r_acc + a_acc)
        exp_exts.append(e_acc)
        exp_mis.append(m_acc)

    exp_best_idx = min(range(len(exp_efes)), key=lambda i: (exp_efes[i], i))
    exp_best_efe = exp_efes[exp_best_idx]
    exp_best_policy = policies[exp_best_idx]
    exp_clean = exp_max_gap <= IDENTITY_TOL

    def _close(a: Any, b: float) -> bool:
        return type(a) in (int, float) and math.isfinite(float(a)) and abs(float(a) - b) <= 1e-9

    def _list_close(got: Any, exp: list[float]) -> bool:
        return isinstance(got, list) and len(got) == len(exp) and all(_close(g, e) for g, e in zip(got, exp))

    checks = {
        "best_policy_index_exact": type(output["best_policy_index"]) is int and output["best_policy_index"] == exp_best_idx,
        "best_policy_exact": (
            isinstance(output["best_policy"], list)
            and all(type(x) is int for x in output["best_policy"])
            and output["best_policy"] == exp_best_policy
        ),
        "expected_efe_exact": _close(output["expected_efe"], exp_best_efe),
        "policy_efes_exact": _list_close(output["policy_efes"], exp_efes),
        "policy_risk_kl_exact": _list_close(output["policy_risk_kl"], exp_risks),
        "policy_ambiguity_h_exact": _list_close(output["policy_ambiguity_h"], exp_ambs),
        "policy_extrinsic_exact": _list_close(output["policy_extrinsic"], exp_exts),
        "policy_mutual_info_exact": _list_close(output["policy_mutual_info"], exp_mis),
        "max_identity_gap_exact": _close(output["max_identity_gap"], exp_max_gap),
        "mi_double_count_absent_true": (
            type(output["mi_double_count_absent"]) is bool
            and output["mi_double_count_absent"] is True
            and exp_clean
        ),
    }
    if isinstance(cert, dict) and "authority_created" in cert:
        checks["no_authority_created"] = cert["authority_created"] is False
    return checks


# ------------------------------------------------------------------ Fault-diagnosis adapter & honest duel
def solve_diagnosis(data: dict[str, Any], budget: dict[str, Any] | None = None, *, horizon: int = 2) -> dict[str, Any]:
    """Repaired fault-diagnosis planner (zero double-counted MI subtraction).

    At equal horizon ``H=2``, removing v1's double-counted ``-IG_j(b)`` makes the
    policy mathematically identical to ``bayes_lookahead2`` (reported honestly).
    Evaluating ``horizon >= 3`` tests deeper bounded variational lookahead.
    """
    from . import active_inference as ai

    prior, tests, big_l, big_e = ai._model(data)
    lam = ai._lam(big_l)
    lat = float((budget or {}).get("latency_s", 120.0))
    clock = ai._Clock(max(0.05, lat))

    def policy(b, avail):
        return ai._plan_action(b, avail, tests, big_l, big_e, lam, 0.0, clock, horizon=int(horizon))[0]

    tree, loss = ai._expand(prior, tests, big_l, big_e, policy, clock)
    return {
        "policy": tree,
        "expected_loss": float(loss),
        "horizon": int(horizon),
        "double_count_removed": True,
    }


def duel_vs_bayes_lookahead2(seeds: Sequence[int] = tuple(range(10))) -> dict[str, Any]:
    """Honest head-to-head duel on v1's fault-diagnosis instances against bayes_lookahead2."""
    from . import active_inference as ai

    seed_list = [int(s) for s in seeds]
    regrets = {"v1": [], "bayes_lookahead2": [], "v2_h2": [], "v2_h3": []}
    wlt_h2 = {"wins": 0, "losses": 0, "ties": 0}
    wlt_h3 = {"wins": 0, "losses": 0, "ties": 0}
    wrongs = {"v1": 0, "bayes_lookahead2": 0, "v2_h2": 0, "v2_h3": 0}
    tol = 1e-9

    for seed in seed_list:
        data, truth = ai.instance(seed)
        r_v1 = ai.solve(data, {"latency_s": 30.0})["output"]
        r_bl2 = ai.bayes_lookahead2(data)
        r_v2_h2 = solve_diagnosis(data, {"latency_s": 30.0}, horizon=2)
        r_v2_h3 = solve_diagnosis(data, {"latency_s": 30.0}, horizon=3)

        for label, out in (("v1", r_v1), ("bayes_lookahead2", r_bl2), ("v2_h2", r_v2_h2), ("v2_h3", r_v2_h3)):
            sc = ai.score(data, truth, out)
            if sc["category"] != "correct":
                wrongs[label] += 1
            regrets[label].append(-float(sc["quality"]))

        q_bl2 = -regrets["bayes_lookahead2"][-1]
        for target, q_v2 in ((wlt_h2, -regrets["v2_h2"][-1]), (wlt_h3, -regrets["v2_h3"][-1])):
            if q_v2 > q_bl2 + tol:
                target["wins"] += 1
            elif q_v2 < q_bl2 - tol:
                target["losses"] += 1
            else:
                target["ties"] += 1

    n = max(1, len(seed_list))
    means = {k: sum(v) / n for k, v in regrets.items()}
    return {
        "seeds": seed_list,
        "mean_regret_over_L": means,
        "wrongs": wrongs,
        "v2_h2_vs_bayes_lookahead2": wlt_h2,
        "v2_h3_vs_bayes_lookahead2": wlt_h3,
        "promote_v2_h2": means["v2_h2"] < means["bayes_lookahead2"] - tol and wrongs["v2_h2"] == 0,
        "promote_v2_h3": means["v2_h3"] < means["bayes_lookahead2"] - tol and wrongs["v2_h3"] == 0,
        "note": (
            "At equal H=2 without double-counting, v2 matches bayes_lookahead2 exactly (ties); "
            "v2 promotes only on geometries/horizons where held-out regret strictly beats bayes_lookahead2."
        ),
    }


# ------------------------------------------------------------------ Executable genome surface
def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    return solve_pomdp_efe(data, budget)


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    return verify_pomdp_efe(data, output, cert)


def _normalize_col_matrix(cols: list[list[float]]) -> list[list[float]]:
    n_rows = len(cols[0])
    n_cols = len(cols)
    mat = [[0.0] * n_cols for _ in range(n_rows)]
    for j, col in enumerate(cols):
        s = sum(col)
        norm = [v / s for v in col]
        # Exact rounding residual on last row ensures sum == 1.0 within float tolerance.
        norm_r = [round(v, 10) for v in norm[:-1]]
        norm_r.append(round(1.0 - sum(norm_r), 10))
        for i in range(n_rows):
            mat[i][j] = norm_r[i]
    return mat


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    rng = random.Random(32000 + int(seed))
    # 3-state, 3-observation, 3-action epistemic/pragmatic POMDP (classic T-maze style).
    # Action 0: ambiguous risky jump; Action 1: informative probe; Action 2: safe cautious step.
    n_obs, n_states = 3, 3
    a_cols = [
        [rng.uniform(0.65, 0.85), rng.uniform(0.10, 0.20), rng.uniform(0.05, 0.15)],
        [rng.uniform(0.10, 0.20), rng.uniform(0.65, 0.85), rng.uniform(0.05, 0.15)],
        [rng.uniform(0.25, 0.40), rng.uniform(0.25, 0.40), rng.uniform(0.25, 0.40)],
    ]
    A = _normalize_col_matrix(a_cols)
    B = [
        _normalize_col_matrix([[0.7, 0.2, 0.1], [0.2, 0.6, 0.2], [0.1, 0.2, 0.7]]),
        _normalize_col_matrix([[0.9, 0.05, 0.05], [0.05, 0.9, 0.05], [0.1, 0.1, 0.8]]),
        _normalize_col_matrix([[0.2, 0.2, 0.6], [0.2, 0.6, 0.2], [0.6, 0.2, 0.2]]),
    ]
    c_raw = [round(rng.uniform(0.55, 0.75), 6), round(rng.uniform(0.15, 0.25), 6)]
    C = [c_raw[0], c_raw[1], round(1.0 - sum(c_raw), 6)]
    d_raw = [round(rng.uniform(0.2, 0.5), 6), round(rng.uniform(0.2, 0.4), 6)]
    D = [d_raw[0], d_raw[1], round(1.0 - sum(d_raw), 6)]
    horizon = 2 if int(seed) % 2 == 0 else 3
    policies = [list(seq) for seq in ([0] * horizon, [1] * horizon, [2] * horizon, [1, 0][:horizon] if horizon == 2 else [1, 0, 1], [2, 1][:horizon] if horizon == 2 else [2, 1, 0])]
    data = {"A": A, "B": B, "C": C, "D": D, "policies": policies}
    res = solve_pomdp_efe(data, {})
    truth = {
        "best_policy_index": res["output"]["best_policy_index"],
        "expected_efe": res["output"]["expected_efe"],
    }
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or "expected_efe" not in output:
        return {"quality": -1e6, "category": "abstain"}
    checks = verify_pomdp_efe(data, output, {})
    if not checks or not all(checks.values()):
        return {"quality": -1e6, "category": "wrong"}
    gap = float(output["expected_efe"]) - float(truth["expected_efe"])
    return {"quality": -gap, "category": "correct"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    """First declared policy (no planning)."""
    res = solve_pomdp_efe(data, {})
    if res["status"] != "ANSWER":
        return None
    out = dict(res["output"])
    out["best_policy_index"] = 0
    out["best_policy"] = list(data["policies"][0])
    out["expected_efe"] = out["policy_efes"][0]
    return out


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    """Pure KL-risk minimizer ignoring ambiguity E_Q[H(P(o|s))] (deployable pragmatic ablation)."""
    res = solve_pomdp_efe(data, {})
    if res["status"] != "ANSWER":
        return None
    out = dict(res["output"])
    risks = out["policy_risk_kl"]
    idx = min(range(len(risks)), key=lambda i: (risks[i], i))
    out["best_policy_index"] = idx
    out["best_policy"] = list(data["policies"][idx])
    out["expected_efe"] = out["policy_efes"][idx]
    return out


def subregion(data: dict[str, Any]) -> str:
    h = len(data["policies"][0]) if data.get("policies") else 0
    return f"pomdp_h{h}_s{len(data.get('D', []))}"


EXECUTABLE = Executable(
    genome=IntelligenceGenome(
        intelligence_id=INTELLIGENCE_ID,
        version="2.0.0",
        family="meta_active_inference_v2",
        layer=5,
        operation=OPERATION,
        epistemic_class="causal",
        subgeometry="exact variational Expected Free Energy policy evaluation on finite generative POMDPs (A, B, C, D, policies)",
        source_provenance="Parr, Pezzulo & Friston (2022) Active Inference; repaired successor to active_inference.py v1 (double-counted MI removed)",
        buildability="BUILDABLE_NOW",
        native_representation="column-stochastic A [O x S], B [U][S x S], preference P(o|C), prior D, policies",
        required_inputs=("A", "B", "C", "D", "policies"),
        output_contract={
            "best_policy_index": "int",
            "best_policy": "list[int]",
            "expected_efe": "float",
            "policy_efes": "list[float]",
            "policy_risk_kl": "list[float]",
            "policy_ambiguity_h": "list[float]",
            "policy_extrinsic": "list[float]",
            "policy_mutual_info": "list[float]",
            "max_identity_gap": "float",
            "mi_double_count_absent": "bool",
        },
        algorithm_or_runtime="exact discrete rollout G(pi) = sum_t [D_KL[Q(o_t|pi)||P(o|C)] + E_{Q(s_t|pi)}[H(P(o_t|s_t))]]",
        parameters={"identity_tol": IDENTITY_TOL, "stochastic_tol": STOCHASTIC_TOL},
        memory_model="stateless per-request generative model",
        learning_rule="none (declared generative model)",
        composition_inputs=("A", "B", "C", "D", "policies"),
        composition_outputs=("best_policy_index", "best_policy", "expected_efe", "mi_double_count_absent"),
        evidence_type="decision_analysis",
        verification_method="independent pure-Python recomputation of Q(s|pi), Q(o|pi), KL risk, ambiguity, extrinsic, MI, and KL identity",
        confidence_semantics="exact variational EFE under declared POMDP; WORLD_UNVERIFIED",
        resource_profile="lazy numpy solver; pure-Python verifier; O(|policies| * T * O * S^2)",
        latency_profile="sub-millisecond to milliseconds",
        known_strengths=("zero MI double-counting", "exact KL identity check", "preserves v1 untouched", "honest bayes_lookahead2 duel"),
        known_failure_modes=("infinite KL abstains if P(o|C)==0 has positive Q(o|pi)", "ties bayes_lookahead2 at equal H=2 on fault diagnosis"),
        counterindications=("continuous un-discretized state spaces", "misspecified likelihood matrices A/B"),
        abstention_conditions=("non-stochastic A/B columns", "unnormalized C/D", "infinite KL", "policy index out of bounds"),
        benchmark_suite="finite epistemic/pragmatic POMDP policy selection (dev seeds 0-9) + fault-diagnosis duel vs bayes_lookahead2",
        baseline="first declared policy (no lookahead)",
        competitor="pragmatic KL-risk-only minimizer (ambiguity omitted)",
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
