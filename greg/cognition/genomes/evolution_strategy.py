"""L3 covariance matrix adaptation for objectives that can only be read (admission wave v16, claim #96 comment
8012838137; coverage item L3.evo.es of MIND-COVERAGE-2026-10-21).

The question: minimise a function of d real variables in a box when all one can do is read it, and the readings are
noisy, stepped, or badly scaled and rotated, so that a gradient cannot be trusted.

The objective is declared by a small specification, never by code:

    t = 10 (x - optimum) / (upper - lower)              box units: the box is ten units wide in every coordinate
    q = diag(condition^(i / (2 (d - 1)))) R t           R is the product of the declared plane rotations, in order
    g = bowl     sum q_i^2
        valley   sum 100 (p_i^2 - p_{i+1})^2 + (1 - p_i)^2  with p = q + 1   (Rosenbrock)
        rugged   10 d + sum q_i^2 - 10 cos(2 pi q_i)                         (Rastrigin)
    value     = g, or plateau_step * floor(g / plateau_step) when a step is declared
    reading k = value | value + scale z_k | value * exp(scale z_k)      noise kind none | additive | multiplicative
    z_k       = sqrt(-2 ln(1 - u)) cos(2 pi v), u and v the numbers 2k+1 and 2k+2 of random.Random("noise:<seed>")

The k-th noise draw belongs to the k-th evaluation (k from 0), so every arm meets the same noise in the same order and
anyone can recompute a reading from its number. The minimum is 0, at the declared optimum.

This block holds the benchmark: the generator, the score and the plain-Python reading of a declaration that the scorer
and the verifier use. It was committed before the method was run on any problem.
"""
from __future__ import annotations

import math
import random

from .contract import GenomeError

ES_SHAPES = ("bowl", "valley", "rugged")
ES_NOISE_KINDS = ("none", "additive", "multiplicative")
ES_REGIMES = ("additive_noise", "plateaus", "badly_scaled", "multiplicative_noise", "rugged", "smooth")
ES_MAX_DIM, ES_MAX_EVALS, ES_MAX_PLANES = 40, 200_000, 1000
ES_KEYS = ("noisy_objective", "search_box", "evaluation_budget", "search_seed")
ES_SPEC_KEYS = {"shape", "optimum", "condition", "rotation_planes", "plateau_step", "noise"}
ES_RESOLUTION = 1e-6                      # gaps below a millionth of the reference value count as zero


# =================================================================== reading a declaration (scorer and verifier side)
def _plain(value, low, high) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def _declared(data):
    """The declaration as plain Python numbers, or None when it is not a well-formed request. Written apart from the
    solver's own reader (``_request``); it never raises."""
    try:
        spec, box = data["noisy_objective"], data["search_box"]
        budget, seed = data["evaluation_budget"], data["search_seed"]
        if set(spec) != ES_SPEC_KEYS or set(box) != {"lower", "upper"} or set(spec["noise"]) != {"kind", "scale",
                                                                                                 "seed"}:
            return None
        best, lower, upper = list(spec["optimum"]), list(box["lower"]), list(box["upper"])
        d = len(best)
        planes, noise = [tuple(p) for p in spec["rotation_planes"]], spec["noise"]
        good = (2 <= d <= ES_MAX_DIM and len(lower) == len(upper) == d and len(planes) <= ES_MAX_PLANES
                and all(_plain(v, -1e6, 1e6) for v in best + lower + upper)
                and all(b - a >= 1e-9 and a <= v <= b for a, v, b in zip(lower, best, upper))
                and all(len(p) == 3 and type(p[0]) is int and type(p[1]) is int and 0 <= p[0] < d and 0 <= p[1] < d
                        and p[0] != p[1] and _plain(p[2], -7.0, 7.0) for p in planes)
                and spec["shape"] in ES_SHAPES and _plain(spec["condition"], 1.0, 1e8)
                and _plain(spec["plateau_step"], 0.0, 1e12)
                and noise["kind"] in ES_NOISE_KINDS and _plain(noise["scale"], 0.0, 1e12)
                and (noise["kind"] == "none") == (noise["scale"] == 0)
                and (noise["kind"] != "multiplicative" or noise["scale"] <= 5.0)
                and type(noise["seed"]) is int and 0 <= noise["seed"] < 2**31
                and type(budget) is int and 1 <= budget <= ES_MAX_EVALS and type(seed) is int and 0 <= seed < 2**31)
    except (TypeError, KeyError, ValueError, AttributeError):
        return None
    if not good:
        return None
    return {"d": d, "lower": lower, "upper": upper, "best": best, "planes": planes, "shape": spec["shape"],
            "condition": spec["condition"], "step": spec["plateau_step"], "kind": noise["kind"],
            "scale": noise["scale"], "noise_seed": noise["seed"], "budget": budget, "seed": seed}


def _surface(p, x) -> float:
    """g(x) of a declaration ``p``, one coordinate and one plane at a time: no noise, no plateau."""
    d = p["d"]
    v = [10.0 * (a - b) / (hi - lo) for a, b, lo, hi in zip(x, p["best"], p["lower"], p["upper"])]
    for i, j, angle in p["planes"]:
        c, s = math.cos(angle), math.sin(angle)
        v[i], v[j] = c * v[i] - s * v[j], s * v[i] + c * v[j]
    q = [a * p["condition"] ** (i / (2.0 * (d - 1))) for i, a in enumerate(v)]
    if p["shape"] == "bowl":
        return math.fsum(a * a for a in q)
    if p["shape"] == "valley":
        w = [a + 1.0 for a in q]
        return math.fsum(100.0 * (a * a - b) ** 2 + (1.0 - a) ** 2 for a, b in zip(w, w[1:]))
    return math.fsum(10.0 - 10.0 * math.cos(2.0 * math.pi * a) + a * a for a in q)


def _true_value(p, x) -> float:
    """The declared value at x without noise."""
    g = _surface(p, x)
    return p["step"] * math.floor(g / p["step"]) if p["step"] > 0 else g


# =================================================================== benchmark
def es_instance(seed):
    """Six regimes in turn (seed mod 6): two noisy, one stepped, one badly scaled and rotated, one rugged, and a smooth
    control on which a gradient method should win. Every optimum coordinate lies 0.15 to 0.40 box widths from the
    centre and at least 0.10 from a bound; the box is 0.01 to 100 units wide, differently in each coordinate."""
    r = random.Random(f"genome:evo_cma_es:{seed}")
    regime = ES_REGIMES[seed % len(ES_REGIMES)]
    d = r.choice((5, 8, 12, 20))
    budget = d * r.choice((200, 400, 800))
    width = [10 ** r.uniform(-2, 2) for _ in range(d)]
    lower = [float(f"{r.uniform(-1, 1) * w:.6g}") for w in width]
    upper = [float(f"{a + w:.8g}") for a, w in zip(lower, width)]
    best = [float(f"{a + (0.5 + r.choice((-1, 1)) * r.uniform(0.15, 0.40)) * (b - a):.10g}")
            for a, b in zip(lower, upper)]
    planes = [[i, j, round(r.uniform(-math.pi, math.pi), 6)] for i in range(d) for j in range(i + 1, d)]
    decades = {"additive_noise": (1, 4), "plateaus": (1, 4), "badly_scaled": (4, 6.5), "multiplicative_noise": (0, 1),
               "rugged": (0, 2), "smooth": (0, 2)}[regime]
    spec = {"shape": {"multiplicative_noise": "valley", "rugged": "rugged"}.get(regime, "bowl"), "optimum": best,
            "condition": float(f"{10 ** r.uniform(*decades):.6g}"), "rotation_planes": planes, "plateau_step": 0.0,
            "noise": {"kind": "none", "scale": 0.0, "seed": r.randrange(2**31)}}
    data = {"noisy_objective": spec, "search_box": {"lower": lower, "upper": upper}, "evaluation_budget": budget,
            "search_seed": r.randrange(2**31)}
    p = _declared(data)
    draws = sorted(_surface(p, [r.uniform(a, b) for a, b in zip(lower, upper)]) for _ in range(1001))
    reference = draws[500]                                   # the median of 1001 uniform points
    if regime == "additive_noise":
        spec["noise"].update(kind="additive", scale=float(f"{reference * 10 ** r.uniform(-3, -1):.6g}"))
    elif regime == "multiplicative_noise":
        spec["noise"].update(kind="multiplicative", scale=round(r.uniform(0.1, 1.0), 4))
    elif regime == "plateaus":
        spec["plateau_step"] = float(f"{reference * 10 ** r.uniform(-4, -1.5):.6g}")
    return data, {"minimum": 0.0, "reference": reference, "regime": regime}


def es_subregion(data):
    """The regime a declaration belongs to, read from the declaration alone."""
    p = _declared(data)
    if p is None:
        raise GenomeError("not a well-formed request")
    if p["kind"] != "none":
        return f"{p['kind']}_noise"
    if p["step"] > 0:
        return "plateaus"
    if p["shape"] == "rugged":
        return "rugged"
    return "badly_scaled" if p["condition"] >= 1e4 else "smooth"


def es_score(data, truth, output):
    """Quality 1 at the optimum and 0 at the value of a median random point, on a log scale of six decades. Wrong: a
    malformed point, a point outside the box, a false noise-free value, or a value above the median random point's."""
    if not isinstance(output, dict) or not isinstance(output.get("x"), list):
        return {"quality": -1.0, "category": "abstain"}
    p = _declared(data)
    x, claimed = output["x"], output.get("noise_free_value")
    if (len(x) != p["d"] or not all(_plain(v, a, b) for v, a, b in zip(x, p["lower"], p["upper"]))
            or not _plain(claimed, 0.0, math.inf)):
        return {"quality": -2.0, "category": "wrong"}
    value = _true_value(p, x)
    if abs(value - claimed) > 1e-6 * value + 1e-9 or value > truth["reference"]:
        return {"quality": -2.0, "category": "wrong"}
    gap = value - truth["minimum"]
    scale = math.log10(1 + 1 / ES_RESOLUTION)
    return {"quality": 1.0 - math.log10(1 + gap / (ES_RESOLUTION * truth["reference"])) / scale, "category": "correct"}


INTELLIGENCES: list = []
