"""#30 Test-Time Synaptic Fast-Weight Plasticity (MesaNet-style Anchored RLS).

Implements exact O(d^2) Sherman-Morrison recursive least squares anchored to a
frozen prior W_0 via Tikhonov penalty ``lambda ||W - W_0||_F^2``, combined with:
  * RCDL nonparametric episodic slot growth on high-novelty residuals;
  * VSM System 3* automatic rollback to frozen W_0 if relative anchor drift
    exceeds ``max_anchor_drift`` (default 2% = 0.02).

Independent model-free ``verify()`` solves the augmented ridge least-squares
system ``[X; sqrt(lambda) I] W = [Y; sqrt(lambda) W_0]`` directly via
``numpy.linalg.lstsq`` (completely independent of Sherman-Morrison and without
squaring the condition number).

Read-only computational substrate: ``authority_created == False``.
Lazy-imports ``numpy`` inside functions.
"""
from __future__ import annotations

import math
import random
from typing import Any

from .genomes.contract import Executable, GenomeError, IntelligenceGenome, answer

MAX_DIM = 64
MAX_STEPS = 500
MAX_OUT_DIM = 16
MAX_COND = 1e8
DEFAULT_MAX_ANCHOR_DRIFT = 0.02
FAMILY = "fast_weights"
OPERATION = "rls_fast_weights"
INTELLIGENCE_ID = "basal.fast_weights.mesanet_rls"

LINEAGE = (
    "PART_B_30_FAST_WEIGHTS_MESANET_RLS",
    "Sherman-Morrison (1950) Recursive Least Squares O(d^2) rank-1 precision updates",
    "MesaNet-style Tikhonov-anchored test-time fast weights + RCDL nonparametric episodic slot growth + VSM System 3* rollback",
)


def _validate_inputs(data: Any) -> tuple[dict[str, Any] | None, str | None]:
    import numpy as np

    if not isinstance(data, dict):
        return None, "data must be a dict"
    raw_x = data.get("X")
    raw_y = data.get("Y")
    if not isinstance(raw_x, list) or not raw_x:
        return None, "X must be a non-empty 2D list"
    if len(raw_x) > MAX_STEPS:
        return None, f"len(X) exceeds MAX_STEPS={MAX_STEPS}"
    if not all(isinstance(row, list) and len(row) > 0 for row in raw_x):
        return None, "X rows must be non-empty lists"
    d = len(raw_x[0])
    if d > MAX_DIM:
        return None, f"feature dim {d} exceeds MAX_DIM={MAX_DIM}"
    if any(len(row) != d for row in raw_x):
        return None, "ragged X matrix"

    if not isinstance(raw_y, list) or len(raw_y) != len(raw_x):
        return None, "Y must be a list matching len(X)"
    is_2d = isinstance(raw_y[0], list)
    if is_2d:
        m = len(raw_y[0])
        if m == 0 or m > MAX_OUT_DIM:
            return None, f"output dim must be in [1, {MAX_OUT_DIM}]"
        if any(not isinstance(row, list) or len(row) != m for row in raw_y):
            return None, "ragged Y matrix"
        y_rows = raw_y
    else:
        if any(isinstance(v, list) for v in raw_y):
            return None, "mixed scalar/list rows in Y"
        m = 1
        y_rows = [[v] for v in raw_y]

    for row in raw_x:
        for v in row:
            if type(v) not in (int, float) or not math.isfinite(float(v)):
                return None, "non-finite or non-numeric value in X"
    for row in y_rows:
        for v in row:
            if type(v) not in (int, float) or not math.isfinite(float(v)):
                return None, "non-finite or non-numeric value in Y"

    lam = data.get("lam", 1.0)
    if type(lam) not in (int, float) or not math.isfinite(float(lam)) or float(lam) <= 0.0:
        return None, "lam must be finite and > 0"

    novelty_threshold = data.get("novelty_threshold", 0.5)
    if (
        type(novelty_threshold) not in (int, float)
        or not math.isfinite(float(novelty_threshold))
        or float(novelty_threshold) <= 0.0
    ):
        return None, "novelty_threshold must be finite and > 0"

    max_slots = data.get("max_slots", 32)
    if type(max_slots) is not int or not 0 <= max_slots <= MAX_STEPS:
        return None, f"max_slots must be int in [0, {MAX_STEPS}]"

    max_anchor_drift = data.get("max_anchor_drift", DEFAULT_MAX_ANCHOR_DRIFT)
    if (
        type(max_anchor_drift) not in (int, float)
        or not math.isfinite(float(max_anchor_drift))
        or float(max_anchor_drift) <= 0.0
    ):
        return None, "max_anchor_drift must be finite and > 0"

    raw_w0 = data.get("W_0")
    if raw_w0 is None:
        w0 = np.zeros((d, m), dtype=np.float64)
    else:
        if (
            not isinstance(raw_w0, list)
            or len(raw_w0) != d
            or any(not isinstance(r, list) or len(r) != m for r in raw_w0)
        ):
            return None, f"W_0 must be a {d}x{m} matrix"
        for row in raw_w0:
            for v in row:
                if type(v) not in (int, float) or not math.isfinite(float(v)):
                    return None, "non-finite or non-numeric value in W_0"
        w0 = np.asarray(raw_w0, dtype=np.float64)

    X = np.asarray(raw_x, dtype=np.float64)
    Y = np.asarray(y_rows, dtype=np.float64)
    return {
        "X": X,
        "Y": Y,
        "W_0": w0,
        "d": d,
        "m": m,
        "n": int(X.shape[0]),
        "lam": float(lam),
        "novelty_threshold": float(novelty_threshold),
        "max_slots": int(max_slots),
        "max_anchor_drift": float(max_anchor_drift),
    }, None


def _relative_drift(w: Any, w0: Any) -> float:
    import numpy as np

    denom = max(float(np.linalg.norm(w0, ord="fro")), 1e-12)
    return float(np.linalg.norm(w - w0, ord="fro") / denom)


def solve_fast_weights(data: dict[str, Any], budget: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run Tikhonov-anchored O(d^2) Sherman-Morrison RLS with RCDL slots and 2% rollback."""
    import numpy as np

    parsed, err = _validate_inputs(data)
    if err is not None:
        return answer(None, {"reason": err, "authority_created": False}, status="ABSTAIN", missing=[err])

    X = parsed["X"]
    Y = parsed["Y"]
    w0 = parsed["W_0"]
    d, lam = parsed["d"], parsed["lam"]
    novelty_threshold = parsed["novelty_threshold"]
    max_slots = parsed["max_slots"]
    max_drift = parsed["max_anchor_drift"]

    # Check conditioning via augmented SVD [X; sqrt(lam) * I] (never squaring cond(X)).
    eye_d = np.eye(d, dtype=np.float64)
    sqrt_lam = math.sqrt(lam)
    max_s_ratio = math.sqrt(MAX_COND)
    try:
        full_sv = np.linalg.svd(np.vstack([X, sqrt_lam * eye_d]), compute_uv=False)
        if (
            full_sv[-1] <= 0.0
            or not math.isfinite(float(full_sv[0]))
            or not math.isfinite(float(full_sv[-1]))
        ):
            return answer(
                None,
                {"reason": "ILL_CONDITIONED_GRAM", "gram_condition": float("inf"), "authority_created": False},
                status="UNKNOWN",
                missing=["anchored augmented matrix is singular or non-finite"],
            )
        full_s_ratio = float(full_sv[0] / full_sv[-1])
        full_cond = float(full_s_ratio ** 2) if full_s_ratio <= 1e150 else float("inf")
    except np.linalg.LinAlgError:
        return answer(
            None,
            {"reason": "ILL_CONDITIONED_GRAM", "authority_created": False},
            status="UNKNOWN",
            missing=["SVD failed on anchored augmented matrix"],
        )
    if not math.isfinite(full_cond) or full_s_ratio > max_s_ratio:
        return answer(
            None,
            {"reason": "ILL_CONDITIONED_GRAM", "gram_condition": full_cond, "authority_created": False},
            status="UNKNOWN",
            missing=[f"anchored Gram condition {full_cond:.3e} exceeds {MAX_COND:.1e}"],
        )
    # Check ||X_aug||_2 / sqrt(lam) > sqrt(MAX_COND): for d == 1, cond([X; sqrt(lam)]) is identically 1
    # yet P_0=(1/lam)I still cancels catastrophically in float64; for d > 1, Cauchy interlacing means
    # an intermediate rank-deficient prefix can exceed MAX_COND.
    sv0_over_sqrt_lam = float(full_sv[0]) / sqrt_lam
    if not math.isfinite(sv0_over_sqrt_lam) or sv0_over_sqrt_lam > max_s_ratio:
        if d == 1:
            sv_cond = (
                float(sv0_over_sqrt_lam ** 2)
                if math.isfinite(sv0_over_sqrt_lam) and sv0_over_sqrt_lam <= 1e150
                else float("inf")
            )
            return answer(
                None,
                {"reason": "ILL_CONDITIONED_GRAM", "gram_condition": sv_cond, "authority_created": False},
                status="UNKNOWN",
                missing=[f"d=1 Sherman-Morrison conditioning {sv_cond:.3e} exceeds {MAX_COND:.1e}"],
            )
        for t in range(parsed["n"]):
            try:
                p_sv = np.linalg.svd(np.vstack([X[: t + 1], sqrt_lam * eye_d]), compute_uv=False)
                if p_sv[-1] <= 0.0 or not math.isfinite(float(p_sv[0])) or not math.isfinite(float(p_sv[-1])):
                    return answer(
                        None,
                        {"reason": "ILL_CONDITIONED_GRAM", "step": t, "authority_created": False},
                        status="UNKNOWN",
                        missing=[f"prefix augmented matrix at step {t} is singular or non-finite"],
                    )
                p_ratio = float(p_sv[0] / p_sv[-1])
            except np.linalg.LinAlgError:
                return answer(
                    None,
                    {"reason": "ILL_CONDITIONED_GRAM", "step": t, "authority_created": False},
                    status="UNKNOWN",
                    missing=[f"SVD failed on prefix augmented matrix at step {t}"],
                )
            if not math.isfinite(p_ratio) or p_ratio > max_s_ratio:
                p_cond = float(p_ratio ** 2) if p_ratio <= 1e150 else float("inf")
                return answer(
                    None,
                    {"reason": "ILL_CONDITIONED_GRAM", "step": t, "gram_condition": p_cond, "authority_created": False},
                    status="UNKNOWN",
                    missing=[f"prefix Gram condition {p_cond:.3e} at step {t} exceeds {MAX_COND:.1e}"],
                )

    W = w0.copy()
    P = (1.0 / lam) * np.eye(d, dtype=np.float64)
    slots: list[dict[str, Any]] = []
    slot_steps: list[int] = []
    rolled_back = False
    rollback_step = -1
    trigger_drift = 0.0
    accepted_steps = 0

    for t in range(parsed["n"]):
        x_t = X[t]
        y_t = Y[t]
        e_t = y_t - (x_t @ W)
        res_norm = float(np.linalg.norm(e_t))

        # Exact O(d^2) Sherman-Morrison precision & fast-weight update.
        px = P @ x_t
        denom = 1.0 + float(x_t @ px)
        if not math.isfinite(denom) or denom <= 1e-15:
            return answer(
                None,
                {"reason": "DEGENERATE_DENOMINATOR", "step": t, "authority_created": False},
                status="UNKNOWN",
                missing=[f"non-positive Sherman-Morrison denominator at step {t}"],
            )
        k_t = px / denom
        w_cand = W + np.outer(k_t, e_t)
        p_cand = P - np.outer(k_t, px)
        p_cand = 0.5 * (p_cand + p_cand.T)

        drift_cand = _relative_drift(w_cand, w0)
        if not np.all(np.isfinite(w_cand)) or not np.all(np.isfinite(p_cand)) or not math.isfinite(drift_cand):
            return answer(
                None,
                {"reason": "NON_FINITE_UPDATE", "step": t, "authority_created": False},
                status="UNKNOWN",
                missing=[f"non-finite Sherman-Morrison update at step {t}"],
            )
        if drift_cand > max_drift:
            # VSM System 3* rollback: discard fast weights and revert cleanly to frozen W_0.
            W = w0.copy()
            rolled_back = True
            rollback_step = t
            trigger_drift = drift_cand
            accepted_steps = t
            break

        W = w_cand
        P = p_cand
        accepted_steps = t + 1
        if res_norm > novelty_threshold and len(slots) < max_slots:
            slots.append(
                {
                    "step": t,
                    "residual_norm": res_norm,
                    "x_norm": float(np.linalg.norm(x_t)),
                    "y_norm": float(np.linalg.norm(y_t)),
                }
            )
            slot_steps.append(t)

    if accepted_steps > 0:
        try:
            acc_sv = np.linalg.svd(np.vstack([X[:accepted_steps], sqrt_lam * eye_d]), compute_uv=False)
            if acc_sv[-1] <= 0.0 or not math.isfinite(float(acc_sv[0])) or not math.isfinite(float(acc_sv[-1])):
                return answer(
                    None,
                    {"reason": "ILL_CONDITIONED_GRAM", "authority_created": False},
                    status="UNKNOWN",
                    missing=["accepted prefix augmented matrix is singular or non-finite"],
                )
            gram_cond = float((acc_sv[0] / acc_sv[-1]) ** 2)
        except np.linalg.LinAlgError:
            return answer(
                None,
                {"reason": "ILL_CONDITIONED_GRAM", "authority_created": False},
                status="UNKNOWN",
                missing=["SVD failed on accepted prefix augmented matrix"],
            )
        if not math.isfinite(gram_cond):
            return answer(
                None,
                {"reason": "ILL_CONDITIONED_GRAM", "gram_condition": gram_cond, "authority_created": False},
                status="UNKNOWN",
                missing=["accepted prefix Gram condition is non-finite"],
            )
    else:
        gram_cond = 1.0

    anchor_drift = _relative_drift(W, w0)
    final_mse = float(np.mean((Y - X @ W) ** 2))
    baseline_mse = float(np.mean((Y - X @ w0) ** 2))

    out = {
        "weights": [[float(v) for v in row] for row in W.tolist()],
        "anchor_drift": float(anchor_drift),
        "trigger_drift": float(trigger_drift),
        "rolled_back": bool(rolled_back),
        "rollback_step": int(rollback_step),
        "accepted_steps": int(accepted_steps),
        "slot_count": int(len(slot_steps)),
        "slot_steps": [int(s) for s in slot_steps],
        "final_residual_mse": float(final_mse),
        "baseline_mse": float(baseline_mse),
        "gram_condition": float(gram_cond),
    }
    cert = {
        "method": "mesanet_tikhonov_anchored_rls_sherman_morrison",
        "lam": float(lam),
        "max_anchor_drift": float(max_drift),
        "novelty_threshold": float(novelty_threshold),
        "max_slots": int(max_slots),
        "rcdl_slots": slots,
        "rollback_target": "W_0" if rolled_back else "NONE",
        "authority_created": False,
    }
    return answer(out, cert)


def verify_fast_weights(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent model-free verifier solving augmented ridge least squares via numpy.linalg.lstsq."""
    import numpy as np

    expected_keys = {
        "weights",
        "anchor_drift",
        "trigger_drift",
        "rolled_back",
        "rollback_step",
        "accepted_steps",
        "slot_count",
        "slot_steps",
        "final_residual_mse",
        "baseline_mse",
        "gram_condition",
    }
    if not isinstance(output, dict) or set(output.keys()) != expected_keys:
        return {"output_well_formed": False}

    parsed, err = _validate_inputs(data)
    if err is not None:
        return {"input_valid": False}

    X, Y, w0 = parsed["X"], parsed["Y"], parsed["W_0"]
    d, m, lam = parsed["d"], parsed["m"], parsed["lam"]
    max_drift = parsed["max_anchor_drift"]
    novelty_threshold = parsed["novelty_threshold"]
    max_slots = parsed["max_slots"]

    raw_w = output["weights"]
    if (
        not isinstance(raw_w, list)
        or len(raw_w) != d
        or any(not isinstance(r, list) or len(r) != m for r in raw_w)
    ):
        return {"weights_shape": False}
    for row in raw_w:
        for v in row:
            if type(v) not in (int, float) or not math.isfinite(float(v)):
                return {"weights_finite": False}
    w_ret = np.asarray(raw_w, dtype=np.float64)

    eye_d = np.eye(d, dtype=np.float64)
    w0_norm = max(float(np.linalg.norm(w0, ord="fro")), 1e-12)

    sqrt_lam = math.sqrt(lam)
    max_s_ratio = math.sqrt(MAX_COND)
    try:
        full_sv = np.linalg.svd(np.vstack([X, sqrt_lam * eye_d]), compute_uv=False)
        if (
            full_sv[-1] <= 0.0
            or not math.isfinite(float(full_sv[0]))
            or not math.isfinite(float(full_sv[-1]))
        ):
            return {"gram_conditioned": False}
        full_s_ratio = float(full_sv[0] / full_sv[-1])
        if not math.isfinite(full_s_ratio) or full_s_ratio > max_s_ratio:
            return {"gram_conditioned": False}
    except np.linalg.LinAlgError:
        return {"gram_conditioned": False}
    sv0_over_sqrt_lam = float(full_sv[0]) / sqrt_lam
    if not math.isfinite(sv0_over_sqrt_lam) or sv0_over_sqrt_lam > max_s_ratio:
        if d == 1:
            return {"gram_conditioned": False}
        for t in range(parsed["n"]):
            try:
                p_sv = np.linalg.svd(np.vstack([X[: t + 1], sqrt_lam * eye_d]), compute_uv=False)
                if p_sv[-1] <= 0.0 or not math.isfinite(float(p_sv[0])) or not math.isfinite(float(p_sv[-1])):
                    return {"gram_conditioned": False}
                p_ratio = float(p_sv[0] / p_sv[-1])
                if not math.isfinite(p_ratio) or p_ratio > max_s_ratio:
                    return {"gram_conditioned": False}
            except np.linalg.LinAlgError:
                return {"gram_conditioned": False}

    # Replay augmented ridge least squares independently at each prefix step (zero Sherman-Morrison code).
    # Minimizes ||X_p W - Y_p||_F^2 + lam ||W - W_0||_F^2 without squaring cond(X).
    exp_rolled_back = False
    exp_rollback_step = -1
    exp_trigger_drift = 0.0
    exp_accepted = 0
    exp_slot_steps: list[int] = []
    w_prev = w0.copy()

    for t in range(parsed["n"]):
        e_norm = float(np.linalg.norm(Y[t] - X[t] @ w_prev))
        xp = X[: t + 1]
        yp = Y[: t + 1]
        aug_a = np.vstack([xp, sqrt_lam * eye_d])
        aug_b = np.vstack([yp, sqrt_lam * w0])
        try:
            w_exact, _, _, _ = np.linalg.lstsq(aug_a, aug_b, rcond=None)
        except np.linalg.LinAlgError:
            return {"gram_conditioned": False}
        drift_t = float(np.linalg.norm(w_exact - w0, ord="fro") / w0_norm)
        if drift_t > max_drift:
            exp_rolled_back = True
            exp_rollback_step = t
            exp_trigger_drift = drift_t
            exp_accepted = t
            w_final_exact = w0.copy()
            break
        w_prev = w_exact
        exp_accepted = t + 1
        if e_norm > novelty_threshold and len(exp_slot_steps) < max_slots:
            exp_slot_steps.append(t)
    else:
        w_final_exact = w_prev

    if exp_accepted > 0:
        try:
            acc_sv = np.linalg.svd(np.vstack([X[:exp_accepted], sqrt_lam * eye_d]), compute_uv=False)
            if acc_sv[-1] <= 0.0 or not math.isfinite(float(acc_sv[0])) or not math.isfinite(float(acc_sv[-1])):
                return {"gram_conditioned": False}
            exp_cond = float((acc_sv[0] / acc_sv[-1]) ** 2)
        except np.linalg.LinAlgError:
            return {"gram_conditioned": False}
    else:
        exp_cond = 1.0

    exp_anchor_drift = float(np.linalg.norm(w_final_exact - w0, ord="fro") / w0_norm)
    exp_final_mse = float(np.mean((Y - X @ w_final_exact) ** 2))
    exp_base_mse = float(np.mean((Y - X @ w0) ** 2))

    def _close(a: Any, b: float, tol: float = 1e-7) -> bool:
        return type(a) in (int, float) and math.isfinite(float(a)) and abs(float(a) - b) <= tol

    def _rel_tol(expected: float, base: float = 1e-7) -> float:
        return base * max(1.0, abs(expected))

    exp_w_norm = float(np.linalg.norm(w_final_exact, ord="fro"))
    slot_steps_valid = (
        isinstance(output["slot_steps"], list)
        and all(type(s) is int for s in output["slot_steps"])
        and output["slot_steps"] == exp_slot_steps
    )
    checks = {
        "weights_normal_eq_match": float(np.linalg.norm(w_ret - w_final_exact, ord="fro")) <= _rel_tol(exp_w_norm),
        "anchor_drift_exact": _close(output["anchor_drift"], exp_anchor_drift, tol=_rel_tol(exp_anchor_drift)),
        "trigger_drift_exact": _close(output["trigger_drift"], exp_trigger_drift, tol=_rel_tol(exp_trigger_drift)),
        "rolled_back_exact": type(output["rolled_back"]) is bool and output["rolled_back"] is exp_rolled_back,
        "rollback_step_exact": type(output["rollback_step"]) is int and output["rollback_step"] == exp_rollback_step,
        "accepted_steps_exact": type(output["accepted_steps"]) is int and output["accepted_steps"] == exp_accepted,
        "slot_count_exact": type(output["slot_count"]) is int and output["slot_count"] == len(exp_slot_steps),
        "slot_steps_exact": slot_steps_valid,
        "final_mse_exact": _close(output["final_residual_mse"], exp_final_mse, tol=_rel_tol(exp_final_mse)),
        "baseline_mse_exact": _close(output["baseline_mse"], exp_base_mse, tol=_rel_tol(exp_base_mse)),
        "gram_cond_exact": _close(output["gram_condition"], exp_cond, tol=1e-6 * max(1.0, abs(exp_cond))),
    }
    if isinstance(cert, dict) and "authority_created" in cert:
        checks["no_authority_created"] = cert["authority_created"] is False
    return checks


def solve(data: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    return solve_fast_weights(data, budget)


def verify(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    return verify_fast_weights(data, output, cert)


def instance(seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    import numpy as np

    rng = random.Random(30000 + int(seed))
    kind = int(seed) % 3
    d, m, n = 4, 1, 20
    w0 = np.array([[1.5], [-1.0], [0.8], [1.2]], dtype=np.float64)
    if kind == 0:
        # Mild drift strictly inside 2% anchor budget: RLS adapts cleanly and improves MSE.
        delta = np.array([[rng.uniform(-0.01, 0.01)] for _ in range(d)], dtype=np.float64)
        w_true = w0 + delta
        lam = 5.0
        novelty_thr = 0.05
    elif kind == 1:
        # Large shift triggering System 3* rollback (>2% anchor drift).
        delta = np.array([[0.8], [-0.7], [0.6], [-0.5]], dtype=np.float64)
        w_true = w0 + delta
        lam = 0.5
        novelty_thr = 0.2
    else:
        # Mild drift + one high-novelty residual pulse triggering RCDL slot growth.
        delta = np.array([[0.008], [-0.006], [0.005], [-0.004]], dtype=np.float64)
        w_true = w0 + delta
        lam = 15.0
        novelty_thr = 0.15

    X, Y = [], []
    for t in range(n):
        row = [round(rng.uniform(-1.0, 1.0), 4) for _ in range(d)]
        xv = np.array(row, dtype=np.float64)
        noise = 0.25 if (kind == 2 and t == 5) else rng.gauss(0.0, 0.01)
        yv = float((xv @ w_true)[0] + noise)
        X.append(row)
        Y.append([round(yv, 6)])

    data = {
        "X": X,
        "Y": Y,
        "W_0": w0.tolist(),
        "lam": lam,
        "novelty_threshold": novelty_thr,
        "max_slots": 16,
        "max_anchor_drift": DEFAULT_MAX_ANCHOR_DRIFT,
    }
    truth = {"kind": kind, "expect_rollback_possible": kind == 1}
    return data, truth


def score(data: dict[str, Any], truth: dict[str, Any], output: Any) -> dict[str, Any]:
    if not isinstance(output, dict) or "final_residual_mse" not in output:
        return {"quality": -10.0, "category": "abstain"}
    base_mse = float(output.get("baseline_mse", 1.0))
    final_mse = float(output.get("final_residual_mse", base_mse))
    if output.get("rolled_back") is True:
        return {"quality": 1.0 if abs(final_mse - base_mse) <= 1e-9 else -1.0, "category": "correct" if abs(final_mse - base_mse) <= 1e-9 else "wrong"}
    improvement = base_mse - final_mse
    return {"quality": 1.0 + improvement, "category": "correct" if final_mse <= base_mse + 1e-9 else "wrong"}


def baseline(data: dict[str, Any]) -> dict[str, Any] | None:
    """Frozen prior W_0 (zero plasticity)."""
    parsed, err = _validate_inputs(data)
    if err is not None:
        return None
    import numpy as np

    w0 = parsed["W_0"]
    base_mse = float(np.mean((parsed["Y"] - parsed["X"] @ w0) ** 2))
    return {
        "weights": w0.tolist(),
        "anchor_drift": 0.0,
        "trigger_drift": 0.0,
        "rolled_back": False,
        "rollback_step": -1,
        "accepted_steps": 0,
        "slot_count": 0,
        "slot_steps": [],
        "final_residual_mse": base_mse,
        "baseline_mse": base_mse,
        "gram_condition": 1.0,
    }


def competitor(data: dict[str, Any]) -> dict[str, Any] | None:
    """Unanchored online SGD (deployable streaming learner without Sherman-Morrison precision)."""
    import numpy as np

    parsed, err = _validate_inputs(data)
    if err is not None:
        return None
    X, Y, w0 = parsed["X"], parsed["Y"], parsed["W_0"]
    W = w0.copy()
    eta = 0.05
    rolled_back = False
    rb_step = -1
    for t in range(parsed["n"]):
        e_t = Y[t] - X[t] @ W
        W_cand = W + eta * np.outer(X[t], e_t)
        if _relative_drift(W_cand, w0) > parsed["max_anchor_drift"]:
            W = w0.copy()
            rolled_back = True
            rb_step = t
            break
        W = W_cand
    mse = float(np.mean((Y - X @ W) ** 2))
    base_mse = float(np.mean((Y - X @ w0) ** 2))
    return {
        "weights": W.tolist(),
        "anchor_drift": _relative_drift(W, w0),
        "trigger_drift": 0.0,
        "rolled_back": rolled_back,
        "rollback_step": rb_step,
        "accepted_steps": rb_step if rolled_back else parsed["n"],
        "slot_count": 0,
        "slot_steps": [],
        "final_residual_mse": mse,
        "baseline_mse": base_mse,
        "gram_condition": 1.0,
    }


def subregion(data: dict[str, Any]) -> str:
    return f"lam_{data.get('lam', 1.0)}_d_{len(data.get('X', [[]])[0])}"


EXECUTABLE = Executable(
    genome=IntelligenceGenome(
        intelligence_id=INTELLIGENCE_ID,
        version="1.0.0",
        family=FAMILY,
        layer=1,
        operation=OPERATION,
        epistemic_class="estimate",
        subgeometry="Tikhonov-anchored O(d^2) RLS fast-weight adaptation with RCDL episodic slots and 2% rollback",
        source_provenance="Sherman-Morrison (1950); MesaNet anchored fast-weight RLS; RCDL episodic slot growth; VSM System 3*",
        buildability="BUILDABLE_NOW",
        native_representation="streaming feature matrix X, targets Y, frozen prior W_0, Tikhonov lambda",
        required_inputs=("X", "Y", "W_0", "lam"),
        output_contract={
            "weights": "list[list[float]]",
            "anchor_drift": "float",
            "trigger_drift": "float",
            "rolled_back": "bool",
            "rollback_step": "int",
            "accepted_steps": "int",
            "slot_count": "int",
            "slot_steps": "list[int]",
            "final_residual_mse": "float",
            "baseline_mse": "float",
            "gram_condition": "float",
        },
        algorithm_or_runtime="O(d^2) Sherman-Morrison recursive least squares anchored to W_0 + RCDL slots + drift rollback",
        parameters={"max_anchor_drift": DEFAULT_MAX_ANCHOR_DRIFT, "max_dim": MAX_DIM, "max_cond": MAX_COND},
        memory_model="O(d^2) precision matrix + bounded RCDL episodic slots",
        learning_rule="exact rank-1 Sherman-Morrison update minimizing sum ||x^T W - y||^2 + lam ||W - W_0||_F^2",
        composition_inputs=("X", "Y", "W_0", "lam"),
        composition_outputs=("weights", "anchor_drift", "rolled_back", "slot_count"),
        evidence_type="exact_calculation",
        verification_method="independent closed-form normal equations (X^T X + lam I) W = X^T Y + lam W_0 via numpy.linalg.solve",
        confidence_semantics="exact ridge solution over accepted prefix on declared data; WORLD_UNVERIFIED",
        resource_profile="lazy numpy; O(N * d^2) updates",
        latency_profile="sub-millisecond to milliseconds for d <= 64",
        known_strengths=("exact streaming solution matching batch normal equations", "hard 2% System 3* drift rollback", "bounded RCDL novelty slots"),
        known_failure_modes=("ill-conditioned Gram abstains", "linear-in-weights fast adapter", "drift rollback discards adaptation when distribution jumps"),
        counterindications=("d > 64", "lambda <= 0", "non-stationary shifts incompatible with frozen anchor W_0"),
        abstention_conditions=("lambda <= 0", "non-finite/ragged inputs", "d > 64", "empty X", "cond(Gram) > 1e8"),
        benchmark_suite="anchored adaptation, high-novelty RCDL pulse, and >2% rollback shift streams (dev seeds 0-9)",
        baseline="frozen prior W_0",
        competitor="unanchored online SGD with drift guard",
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
