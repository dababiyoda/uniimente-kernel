"""Layer 4 associative microcircuit: Hebbian association with decay, predicting outcomes in a drifting cue stream.

``micro_hebbian_decay`` (operation ``micro_associate``). The reserved cortex family
``cortex.developmental.molecular_micro`` named a mechanism GREG lacked: cognition.micro is a ternary set-point rule
with no association or decay. This genome is a small associative circuit: binary cue units, two outcome units (outcome present, outcome
absent) and one synapse from every cue to each outcome unit. A synapse strengthens when its cue and its outcome unit
are active together (Hebb) and every synapse decays each step (forgetting); each outcome unit keeps a decaying
activity count. After each trial t the circuit predicts the next outcome by reading its synapses as decaying
conditional frequencies and summing their evidence in log-odds:

    n_y       <- lambda n_y + [outcome = y]                     (y in {present, absent})
    w_iy      <- lambda w_iy + x_i [outcome = y]                (Hebbian co-activity, decaying)
    logit p   = log((n_1 + a) / (n_0 + a))
                + sum_i log(P_1(x_i) / P_0(x_i)),  P_y(1) = (w_iy + a) / (n_y + 2a)   (cues active or silent)

The readout is the naive-Bayes combination of the synapses: it treats cues as conditionally independent given the
outcome, which is what lets a single relevant cue dominate irrelevant ones without error-driven competition. The
circuit tracks contingencies that change (extinction, reversal) at the forgetting rate. lambda is chosen per stream
by prequential log loss over a fixed grid on the observed prefix only (no lookahead).

Native benchmark: 600-trial streams of 6 binary cues (each active with probability 0.3) and a binary outcome whose
probability is a logistic function of the active cues' current weights; weights switch at 2-4 random change points
(new cue relevant, reversal, extinction). The circuit predicts every trial from the trials before it. Truth: the
generating probabilities. Score: minus the mean squared error of the predicted probabilities against the generating
probabilities over the stream; correct when the root mean squared error is at most 0.2. Baseline: the running base
rate. Competitor: Rescorla-Wagner (delta rule with logistic output, learning rate chosen by the same prequential
grid), the classical error-driven associative learner.
"""
from __future__ import annotations

import math
import random

from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int

LAMBDAS = (0.8, 0.9, 0.95, 0.98, 0.99)
RATES = (0.02, 0.05, 0.1, 0.2, 0.4)
PRIOR_A, PRIOR_B = 0.5, 0.5
MAX_CUES = 32
MAX_TRIALS = 20_000
RMSE_CORRECT = 0.2               # chosen on development seeds 0-9, before any held-out run
LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "founder 2026-12-15 'Build the remaining coverage "
           "gaps, all of them'", "greg/cognition/reserved.py RESERVED_WITHOUT_EXECUTOR "
           "cortex.developmental.molecular_micro")


def parse(data):
    cues, outcomes = data.get("cues"), data.get("outcomes")
    if not isinstance(cues, list) or not isinstance(outcomes, list) or len(cues) != len(outcomes) \
            or not 1 <= len(cues) <= MAX_TRIALS:
        raise GenomeError(f"cues and outcomes: equal-length lists of 1-{MAX_TRIALS} trials")
    width = len(cues[0]) if isinstance(cues[0], list) else 0
    if not 1 <= width <= MAX_CUES:
        raise GenomeError(f"each trial has 1-{MAX_CUES} binary cues")
    for row in cues:
        if not isinstance(row, list) or len(row) != width or any(v not in (0, 1) or type(v) is not int for v in row):
            raise GenomeError("every trial lists the same number of 0/1 cue values")
    if any(type(y) is not int or y not in (0, 1) for y in outcomes):
        raise GenomeError("outcomes are 0/1")
    return cues, outcomes, width


def _clip(p):
    return min(max(p, 1e-6), 1 - 1e-6)


def _readout(w1, w0, n1, n0, x):
    z = math.log((n1 + PRIOR_A) / (n0 + PRIOR_A))
    for i, xi in enumerate(x):
        p1, p0 = (w1[i] + PRIOR_A) / (n1 + 2 * PRIOR_A), (w0[i] + PRIOR_A) / (n0 + 2 * PRIOR_A)
        z += math.log(p1 / p0) if xi else math.log((1 - p1) / (1 - p0))
    return 1 / (1 + math.exp(-max(min(z, 30.0), -30.0)))


def hebbian_run(cues, outcomes, lam):
    """Predictions for every trial (each from the trials before it) and the final synapses and unit counts."""
    width = len(cues[0])
    w1, w0, n1, n0 = [0.0] * width, [0.0] * width, 0.0, 0.0
    preds = []
    for x, y in zip(cues, outcomes):
        preds.append(_readout(w1, w0, n1, n0, x))
        for i in range(width):
            w1[i] = lam * w1[i] + (x[i] if y else 0)
            w0[i] = lam * w0[i] + (0 if y else x[i])
        n1, n0 = lam * n1 + y, lam * n0 + (1 - y)
    return preds, {"outcome": w1, "no_outcome": w0}, {"outcome": n1, "no_outcome": n0}


def _logloss(preds, outcomes):
    return -sum(math.log(_clip(p)) if y else math.log(_clip(1 - p)) for p, y in zip(preds, outcomes)) / len(preds)


def associate(data):
    cues, outcomes, width = parse(data)
    losses = {lam: _logloss(hebbian_run(cues, outcomes, lam)[0], outcomes) for lam in LAMBDAS}
    lam = min(LAMBDAS, key=lambda k: (losses[k], k))
    preds, w, tr = hebbian_run(cues, outcomes, lam)
    nxt = data.get("next_cues")
    return ({"predictions": preds, "synapses": w, "unit_counts": tr},
            {"lambda": lam, "prequential_logloss": {f"{k:g}": round(v, 9) for k, v in losses.items()},
             "prior": [PRIOR_A, PRIOR_B], "rule": "decaying Hebbian co-activity to two outcome units; naive-Bayes log-odds readout",
             "next_cues": nxt})


def solve(data, budget):
    out, cert = associate(data)
    return answer(out, cert)


# ------------------------------------------------------------------ independent verifier
def verify(data, output, certificate):
    cues, outcomes, width = parse(data)
    preds = output.get("predictions") if isinstance(output, dict) else None
    lam = certificate.get("lambda")
    if not isinstance(preds, list) or len(preds) != len(cues) or lam not in LAMBDAS:
        return {"shape": False}
    # recompute every synapse in closed form, w_iy(t) = sum_{s<t} lam^(t-1-s) x_i(s) [y(s) = y], and every prediction
    # from those sums with an independently written readout (blocks of trials keep the quadratic form in memory)
    import numpy as np
    n = len(cues)
    if not all(type(p) is float and math.isfinite(p) for p in preds):
        return {"shape": False}
    x, y = np.asarray(cues, dtype=float), np.asarray(outcomes, dtype=float)
    paired = {"outcome": x * y[:, None], "no_outcome": x * (1 - y)[:, None]}
    units = {"outcome": y, "no_outcome": 1 - y}

    def sums(rows):
        lag = np.asarray(rows)[:, None] - 1 - np.arange(n)[None, :]
        weight = np.where(lag >= 0, float(lam) ** np.maximum(lag, 0), 0.0)
        return {k: weight @ paired[k] for k in paired}, {k: weight @ units[k] for k in units}
    ok_pred = True
    for a in range(0, n, 256):
        rows = np.arange(a, min(a + 256, n))
        w, c = sums(rows)
        p1 = (w["outcome"] + PRIOR_A) / (c["outcome"][:, None] + 2 * PRIOR_A)
        p0 = (w["no_outcome"] + PRIOR_A) / (c["no_outcome"][:, None] + 2 * PRIOR_A)
        odds = (c["outcome"] + PRIOR_A) / (c["no_outcome"] + PRIOR_A) * np.prod(
            np.where(x[rows] == 1, p1 / p0, (1 - p1) / (1 - p0)), axis=1)
        ok_pred &= bool(np.all(np.abs(odds / (1 + odds) - np.asarray([preds[t] for t in rows])) <= 1e-7))
    w, c = sums([n])
    final, counts = {k: w[k][0] for k in w}, {k: float(c[k][0]) for k in c}
    told = output.get("unit_counts")
    syn = output.get("synapses")
    grid = {}
    for k in LAMBDAS:
        p, *_ = hebbian_run(cues, outcomes, k)
        grid[k] = _logloss(p, outcomes)
    return {"shape": True, "predictions_recomputed": bool(ok_pred),
            "synapses_recomputed": isinstance(syn, dict) and all(
                isinstance(syn.get(k), list) and len(syn[k]) == width
                and max(abs(a - b) for a, b in zip(syn[k], final[k])) <= 1e-7 for k in final),
            "unit_counts_recomputed": isinstance(told, dict) and set(told) == set(counts) and all(
                type(told[k]) in (int, float) and abs(told[k] - counts[k]) <= 1e-7 for k in counts),
            "lambda_minimises_prequential_loss": grid[lam] <= min(grid.values()) + 1e-12}


# ------------------------------------------------------------------ benchmark
def instance(seed):
    rng = random.Random(5_520_000 + seed)
    width, n = 6, 600
    changes = sorted(rng.sample(range(80, n - 60), rng.randint(2, 4)))
    weights = [0.0] * width
    bias = rng.uniform(-1.5, -0.5)
    relevant = rng.randrange(width)
    weights[relevant] = rng.uniform(2.0, 3.5)
    cues, outcomes, truth = [], [], []
    for t in range(n):
        if changes and t == changes[0]:
            changes.pop(0)
            kind = rng.choice(("new", "reversal", "extinction"))
            if kind == "new":
                weights[rng.randrange(width)] = rng.uniform(2.0, 3.5)
            elif kind == "reversal":
                i = max(range(width), key=lambda j: weights[j])
                weights[i] = -weights[i]
            else:
                weights = [0.0] * width
                weights[rng.randrange(width)] = rng.uniform(2.0, 3.5)
        x = [1 if rng.random() < 0.3 else 0 for _ in range(width)]
        p = 1 / (1 + math.exp(-(bias + sum(w * v for w, v in zip(weights, x)))))
        cues.append(x)
        truth.append(p)
        outcomes.append(1 if rng.random() < p else 0)
    return {"cues": cues, "outcomes": outcomes}, {"probabilities": truth}


def score(data, truth, output):
    preds = output.get("predictions") if isinstance(output, dict) else None
    if not isinstance(preds, list) or len(preds) != len(truth["probabilities"]):
        return {"quality": -1.0, "category": "abstain"}
    mse = sum((p - q) ** 2 for p, q in zip(preds, truth["probabilities"])) / len(preds)
    return {"quality": -mse, "category": "correct" if math.sqrt(mse) <= RMSE_CORRECT else "wrong"}


def base_rate(data):
    """Baseline: the running base rate of the outcome (cues ignored)."""
    cues, outcomes, _ = parse(data)
    preds, ones = [], 0
    for t, y in enumerate(outcomes):
        preds.append((ones + PRIOR_A) / (t + PRIOR_A + PRIOR_B))
        ones += y
    return {"predictions": preds}


def _rw_run(cues, outcomes, rate):
    width = len(cues[0])
    v, b, preds = [0.0] * width, 0.0, []
    for x, y in zip(cues, outcomes):
        z = b + sum(v[i] for i in range(width) if x[i])
        p = 1 / (1 + math.exp(-max(min(z, 30), -30)))
        preds.append(p)
        err = y - p
        b += rate * err
        for i in range(width):
            if x[i]:
                v[i] += rate * err
    return preds


def rescorla_wagner(data):
    """Competitor: Rescorla-Wagner delta rule (logistic output), learning rate by the same prequential grid."""
    cues, outcomes, _ = parse(data)
    best = min(RATES, key=lambda r: (_logloss(_rw_run(cues, outcomes, r), outcomes), r))
    return {"predictions": _rw_run(cues, outcomes, best)}


def subregion(data) -> str:
    return "stream_600"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="developmental.micro.hebbian_decay_association", version="1.0.0",
            family="micro_hebbian_decay", layer=4, operation="micro_associate", epistemic_class="prediction",
            subgeometry="binary cue streams (1-32 cues) with a binary outcome whose contingencies drift; "
                        "one-step-ahead outcome probabilities",
            source_provenance="Hebbian association (Hebb 1949) with synaptic decay (forgetting); the decayed "
                              "co-activity / trace ratio is an exponentially forgetting conditional frequency",
            buildability="BUILDABLE_NOW", native_representation="per-trial 0/1 cue vectors and 0/1 outcomes",
            required_inputs=("cues", "outcomes"),
            output_contract={"predictions": "[n] P(outcome) per trial from the prior trials",
                             "synapses": "{outcome: [cues], no_outcome: [cues]}", "unit_counts": "{outcome, no_outcome}"},
            algorithm_or_runtime="per cue and outcome unit: w <- lambda w + x [y]; unit counts decay alike; "
                                 "naive-Bayes log-odds readout of every synapse; lambda by prequential log loss",
            parameters={"lambda_grid": list(LAMBDAS), "prior_a": PRIOR_A, "prior_b": PRIOR_B},
            memory_model="two synapses per cue and two unit counts (decaying)",
            learning_rule="Hebbian co-activity with multiplicative decay; lambda selected on the observed prefix",
            composition_inputs=("cues", "outcomes"), composition_outputs=("predictions", "synapses"),
            evidence_type="statistical_estimate",
            verification_method="independent recomputation of every prediction and synapse from the closed-form "
                                "recursion; the selected lambda checked against the whole grid",
            confidence_semantics="a forgetting frequency estimate; no calibration claim beyond the measured score",
            resource_profile="pure Python, O(trials x cues x grid)", latency_profile="tens of milliseconds",
            known_strengths=("tracks extinction and new contingencies at the forgetting rate",
                             "cheap and inspectable synapses",
                             "one relevant cue dominates irrelevant ones through the log-odds readout"),
            known_failure_modes=("correlated cues are double-counted (conditional independence is assumed)",
                                 "cue conjunctions are not learned"),
            counterindications=("continuous cues", "contingencies that depend on cue conjunctions"),
            abstention_conditions=("malformed streams",),
            benchmark_suite="600-trial streams, 6 cues at p 0.3, logistic outcome, 2-4 contingency changes "
                            "(new, reversal, extinction); dev seeds 0-9",
            baseline="running base rate (cues ignored)",
            competitor="Rescorla-Wagner delta rule with logistic output, learning rate by prequential log loss",
            lineage=LINEAGE),
        solve=solve, verify=verify, instance=instance, score=score, baseline=base_rate,
        competitor=rescorla_wagner, subregion=subregion, tolerance=1e-9),
]
