"""Layer 3: what a different rule would have produced, from a log of another rule's choices.

Benchmark declaration (2026-12-23, committed before any solver, baseline or competitor was written or run). The full
text is in the wave's n3 declaration; this module holds its executable half: the worlds, the exact value of the new
rule, the score and the overlap thresholds. The genome itself is not here yet, so ``INTELLIGENCES`` is empty.

A world is a finite set of contexts with features, a logging rule, a new rule, a mean outcome per context and action,
and for sequences a transition matrix that depends on the action. The truth is the new rule's exact expected total
outcome: a finite sum over contexts and actions, by backward induction for sequences.
"""
from __future__ import annotations

import math

from .contract import GenomeError, finite

OP_MAX_STEPS, OP_MAX_DECISIONS, OP_MAX_ACTIONS, OP_MAX_FEATURES = 5, 10_000, 12, 12
OP_LEVEL = 0.9
# The overlap rule, fixed before any result (declaration, section B).
OP_FLOOR = 0.01                 # an action the log takes less often than this at a decision was never tried there
OP_MIN_SHARE = 0.98             # least share of the new rule's choices, at its least supported step, the log supports
OP_MIN_ESS = 30.0               # least effective number of logged sequences
OP_MAX_Z = 4.0                  # the log's action counts against its own recorded probabilities, in standard deviations
OP_KINDS = ("correct_model", "wrong_model", "two_step", "rare_action", "three_step", "wrong_model", "misrecorded",
            "correct_model", "sequence", "unsupported")
_OP_STEP = {"context", "action", "propensities", "outcome"}


def _op_rule(row, actions, what):
    """A probability for every action, summing to one."""
    if not isinstance(row, list) or len(row) != actions or not set(map(type, row)) <= {int, float}:
        raise GenomeError(f"{what}: one probability per action")
    if not all(0.0 <= v <= 1.0 for v in row) or abs(math.fsum(row) - 1.0) > 1e-6:
        raise GenomeError(f"{what}: probabilities in [0, 1] that sum to 1")
    return [float(v) for v in row]


def _op(data):
    """The request, checked: (sequences, target, level); a sequence is a list of (context, action, propensities,
    outcome) and ``target`` holds the new rule's probabilities for the same steps."""
    if not isinstance(data, dict):
        raise GenomeError("data must be a JSON object")
    log, rule = data.get("logged_decisions"), data.get("target_rule")
    if not isinstance(log, list) or not 1 <= len(log) <= OP_MAX_DECISIONS:
        raise GenomeError(f"logged_decisions: a list of 1 to {OP_MAX_DECISIONS} sequences")
    if not isinstance(rule, list) or len(rule) != len(log):
        raise GenomeError("target_rule: one entry per logged sequence")
    sequences, target, actions, features, total = [], [], None, None, 0
    for steps, wanted in zip(log, rule):
        if not isinstance(steps, list) or not 1 <= len(steps) <= OP_MAX_STEPS:
            raise GenomeError(f"logged_decisions: every sequence has 1 to {OP_MAX_STEPS} steps")
        if not isinstance(wanted, list) or len(wanted) != len(steps):
            raise GenomeError("target_rule: one list of probabilities per logged step")
        total += len(steps)
        if total > OP_MAX_DECISIONS:
            raise GenomeError(f"logged_decisions: at most {OP_MAX_DECISIONS} decisions in all")
        rows, goals = [], []
        for step, goal in zip(steps, wanted):
            if not isinstance(step, dict) or set(step) != _OP_STEP:
                raise GenomeError(f"logged_decisions: every step has exactly {sorted(_OP_STEP)}")
            context, action, chances, outcome = (step["context"], step["action"], step["propensities"],
                                                 step["outcome"])
            if actions is None:
                if not isinstance(chances, list) or not 2 <= len(chances) <= OP_MAX_ACTIONS:
                    raise GenomeError(f"propensities: 2 to {OP_MAX_ACTIONS} actions")
                if not isinstance(context, list) or len(context) > OP_MAX_FEATURES:
                    raise GenomeError(f"context: at most {OP_MAX_FEATURES} numbers")
                actions, features = len(chances), len(context)
            if (not isinstance(context, list) or len(context) != features
                    or not set(map(type, context)) <= {int, float} or not all(-1e9 <= v <= 1e9 for v in context)):
                raise GenomeError("context: the same number of finite numbers within 1e9 at every step")
            if type(action) is not int or not 0 <= action < actions:
                raise GenomeError(f"action: an integer from 0 to {actions - 1}")
            chances = _op_rule(chances, actions, "propensities")
            if chances[action] <= 0.0:
                raise GenomeError("propensities: the action that was taken must have a positive probability")
            rows.append(([float(v) for v in context], action, chances,
                         finite(outcome, low=-1e9, high=1e9, name="outcome")))
            goals.append(_op_rule(goal, actions, "target_rule"))
        sequences.append(rows)
        target.append(goals)
    return sequences, target, finite(data.get("level", OP_LEVEL), low=0.5, high=0.99, name="level")


def _op_rounded(rows):
    """Probabilities to four decimals that still sum to one: the last decimal goes to the largest entry. The world
    uses the rounded rule, so the exact value is that of the rule in the request."""
    out = []
    for row in rows.tolist():
        cells = [round(v, 4) for v in row]
        top = max(range(len(cells)), key=cells.__getitem__)
        cells[top] = round(1.0 - math.fsum(c for i, c in enumerate(cells) if i != top), 4)
        out.append(cells)
    return out


def _op_world(kind, rng):
    """One finite world of ``kind``; every array is indexed by context, then action."""
    import numpy as np
    steps = {"two_step": 2, "three_step": 3}.get(kind, 1)
    contexts = int(rng.integers(6, 11) if steps > 1 else rng.integers(8, 17))
    actions, d = int(rng.integers(3, 5)), 3
    x = np.round(rng.uniform(-1.5, 1.5, (contexts, d)), 3)
    start = rng.dirichlet(np.full(contexts, 4.0))
    mean = rng.uniform(-0.5, 0.5, actions) + x @ rng.normal(0.0, 0.5, (actions, d)).T
    if kind == "wrong_model" or (kind != "correct_model" and rng.random() < 0.5):
        bend = rng.uniform(0.6, 1.4, actions) * rng.choice((-1.0, 1.0), actions)
        twist = rng.uniform(0.4, 1.0, actions) * rng.choice((-1.0, 1.0), actions)
        mean = (mean + bend * np.cos(2.2 * x[:, :1] + rng.uniform(0.0, 2.0 * math.pi, actions))
                + twist * x[:, :1] * x[:, 1:2])
    push = np.exp(x @ rng.normal(0.0, 0.7, (actions, d)).T)
    mix = rng.uniform(0.15, 0.35)
    log = (1.0 - mix) * push / push.sum(1, keepdims=True) + mix / actions
    best = np.argmax(mean + rng.normal(0.0, 0.4, mean.shape), axis=1)
    pick = np.eye(actions)[best]
    if kind == "rare_action":
        rare, seldom = int(rng.integers(actions)), rng.uniform(0.02, 0.05)
        log[:, rare] = 0.0
        log *= (1.0 - seldom) / log.sum(1, keepdims=True)
        log[:, rare] = seldom
        often = rng.uniform(0.3, 0.6)
        new = (1.0 - often) * log / (1.0 - seldom)
        new[:, rare] = often
    elif steps > 1:
        weight = rng.uniform(0.3, 0.7)
        new = weight * pick + (1.0 - weight) * log
    else:
        slack = rng.uniform(0.0, 0.3)
        new = (1.0 - slack) * pick + slack / actions
    if kind == "unsupported":
        share, gone = rng.uniform(0.1, 0.4), 0.0
        for c in rng.permutation(contexts).tolist():
            if gone >= share:
                break
            log[c, best[c]] = 0.0
            log[c] /= log[c].sum()
            gone += float(start[c])
    log, new = _op_rounded(log), _op_rounded(new)
    recorded = log
    if kind == "misrecorded":
        noisy = np.asarray(log) * np.exp(rng.normal(0.0, 0.35, (contexts, actions)))
        recorded = _op_rounded(noisy / noisy.sum(1, keepdims=True))
    move = rng.dirichlet(np.full(contexts, 0.6), (contexts, actions)) if steps > 1 else None
    return {"steps": steps, "x": x.tolist(), "start": start, "mean": mean, "log": log, "recorded": recorded,
            "new": new, "move": move, "noise": float(rng.uniform(0.5, 1.0))}


def _op_exact(world, per_action):
    """sum over contexts c and actions a, by backward induction: E[f_1 + ... + f_H] style recursions on the chain.
    ``per_action(c, a, later)`` is the contribution of action a in context c given the expected ``later`` value."""
    contexts, later = range(len(world["x"])), None
    for _ in range(world["steps"]):
        ahead = later
        later = []
        for c in contexts:
            cells = []
            for a in range(len(world["new"][c])):
                after = None if ahead is None else math.fsum(float(p) * v for p, v in zip(world["move"][c][a], ahead))
                cells.append(per_action(c, a, after))
            later.append(math.fsum(cells))
    return math.fsum(float(p) * v for p, v in zip(world["start"], later))


def _op_value(world):
    """The new rule's exact expected total outcome."""
    return _op_exact(world, lambda c, a, after: world["new"][c][a] * (float(world["mean"][c][a]) + (after or 0.0)))


def _op_second_moment(world):
    """The exact expected square of a whole sequence's importance weight (infinite without support)."""
    def cell(c, a, after):
        new, log = world["new"][c][a], world["log"][c][a]
        return 0.0 if new == 0.0 else math.inf if log == 0.0 else new * new / log * (1.0 if after is None else after)
    return _op_exact(world, cell)


def op_instance(seed):
    import numpy as np
    rng = np.random.default_rng((16_400_000, seed))
    kind = OP_KINDS[seed % len(OP_KINDS)]
    if kind == "sequence":
        kind = ("two_step", "three_step")[seed // len(OP_KINDS) % 2]
    while True:
        world = _op_world(kind, rng)
        n = int(rng.integers(*((500, 901) if world["steps"] > 1 else (1200, 2001) if kind == "rare_action"
                               else (600, 1501))))
        if kind == "unsupported" or n / _op_second_moment(world) >= 60.0:
            break
    log, rule = [], []
    contexts, actions = len(world["x"]), len(world["new"][0])
    for c in rng.choice(contexts, n, p=world["start"]).tolist():
        rows, goals = [], []
        for _ in range(world["steps"]):
            a = int(rng.choice(actions, p=world["log"][c]))
            rows.append({"context": list(world["x"][c]), "action": a, "propensities": list(world["recorded"][c]),
                         "outcome": round(float(world["mean"][c][a]) + world["noise"] * float(rng.normal()), 4)})
            goals.append(list(world["new"][c]))
            if world["move"] is not None:
                c = int(rng.choice(contexts, p=world["move"][c][a]))
        log.append(rows)
        rule.append(goals)
    return ({"logged_decisions": log, "target_rule": rule, "level": OP_LEVEL},
            {"value": _op_value(world), "answerable": kind != "unsupported", "kind": kind})


def op_score(data, truth, output):
    """Minus the interval score against the exact value, in standard deviations of the logged total outcome. Declining
    an answerable problem is scored as the range of the logged totals; declining an unsupported one is right."""
    level = data.get("level", OP_LEVEL)
    totals = [math.fsum(step["outcome"] for step in steps) for steps in data["logged_decisions"]]
    centre = math.fsum(totals) / len(totals)
    scale = math.sqrt(math.fsum((v - centre) ** 2 for v in totals) / len(totals)) or 1.0
    value = truth["value"]

    def quality(low, high):
        return -((high - low) + (2.0 / (1.0 - level)) * (max(0.0, low - value) + max(0.0, value - high))) / scale
    if output is None:
        return {"quality": quality(min(totals), max(totals)) if truth["answerable"] else 0.0, "category": "abstain"}
    low, high = (output.get("lower"), output.get("upper")) if isinstance(output, dict) else (None, None)
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (low, high)) or low > high:
        return {"quality": quality(min(totals), max(totals)) - 10.0, "category": "wrong"}
    if not truth["answerable"]:
        return {"quality": -10.0, "category": "wrong"}
    missed = max(low - value, value - high) > high - low
    return {"quality": quality(low, high), "category": "wrong" if missed else "correct"}


INTELLIGENCES: list = []
