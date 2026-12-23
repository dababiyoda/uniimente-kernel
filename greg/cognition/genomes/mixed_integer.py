"""Layer 3: the best plan when some quantities are whole numbers and others are not (mixed-integer linear programs).

Family ``mixed_integer_highs`` (operation ``mixed_integer_program``), coverage item ``L3.con.mip``.

This first commit holds only the declared benchmark (request, problems, truth, score, subregions), written before any
engine was run on it. The full declaration is in the claim's pre-registration (#96 comment 8012838137).
"""
from __future__ import annotations

from fractions import Fraction
import math
import random

from .contract import GenomeError

MX_MAX_VARIABLES, MX_MAX_WHOLE, MX_MAX_LIMITS, MX_MAX_TERMS = 400, 120, 400, 6000
MX_NAME_MAX = 64
MX_NUMBER_MAX = 10 ** 9
MX_KINDS = ("whole", "continuous")
MX_SENSES = ("<=", ">=", "==")
MX_TOLERANCE = 1e-6                      # declared before any result: relative gap that still counts as the optimum
MX_ROW_TOLERANCE = 1e-7                  # declared before any result: relative row violation of a returned plan


# ------------------------------------------------------------------ request
def _exact(value, name):
    """The number the JSON text says: 0.1 is one tenth, not the nearest double."""
    if type(value) is int:
        out = Fraction(value)
    elif type(value) is float and math.isfinite(value):
        out = Fraction(repr(value))
    else:
        raise GenomeError(f"{name} must be a finite number")
    if abs(out) > MX_NUMBER_MAX:
        raise GenomeError(f"{name} is beyond {MX_NUMBER_MAX} in size")
    return out


def _terms(value, index, name):
    if not isinstance(value, list) or len(value) > MX_MAX_VARIABLES:
        raise GenomeError(f"{name}: a list of [variable, coefficient] pairs")
    out = {}
    for pair in value:
        if not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) is not str or pair[0] not in index:
            raise GenomeError(f"{name}: each term is [declared variable, coefficient]")
        j = index[pair[0]]
        if j in out:
            raise GenomeError(f"{name}: {pair[0]!r} appears twice")
        out[j] = _exact(pair[1], f"{name} coefficient of {pair[0]!r}")
    return {j: a for j, a in out.items() if a}


def _program(data):
    """(names, whole flags, lower, upper, rows [(name, {j: a}, sense, rhs)], goal {j: c}, "min" | "max"), exact."""
    if not isinstance(data, dict):
        raise GenomeError("data must be a JSON object")
    variables, limits, goal = (data.get(k) for k in ("mixed_variables", "mixed_constraints", "mixed_objective"))
    if not isinstance(variables, list) or not 1 <= len(variables) <= MX_MAX_VARIABLES:
        raise GenomeError(f"mixed_variables: a list of 1-{MX_MAX_VARIABLES} variables")
    names, whole, lower, upper = [], [], [], []
    for v in variables:
        if not isinstance(v, dict) or set(v) != {"name", "kind", "lower", "upper"}:
            raise GenomeError("each variable has exactly name, kind, lower and upper")
        name = v["name"]
        if type(name) is not str or not 1 <= len(name) <= MX_NAME_MAX:
            raise GenomeError(f"a variable name is a string of 1-{MX_NAME_MAX} characters")
        if v["kind"] not in MX_KINDS:
            raise GenomeError(f"{name}: kind is one of {MX_KINDS}")
        lo = None if v["lower"] is None else _exact(v["lower"], f"{name} lower")
        up = None if v["upper"] is None else _exact(v["upper"], f"{name} upper")
        if v["kind"] == "whole":
            if lo is None or up is None:
                raise GenomeError(f"{name}: a whole-number variable needs both bounds")
            lo, up = Fraction(math.ceil(lo)), Fraction(math.floor(up))
        names.append(name)
        whole.append(v["kind"] == "whole")
        lower.append(lo)
        upper.append(up)
    index = {name: j for j, name in enumerate(names)}
    if len(index) != len(names):
        raise GenomeError("variable names must be unique")
    if not isinstance(limits, list) or len(limits) > MX_MAX_LIMITS:
        raise GenomeError(f"mixed_constraints: a list of at most {MX_MAX_LIMITS} limits")
    rows, count = [], 0
    for row in limits:
        if not isinstance(row, dict) or set(row) != {"name", "terms", "sense", "rhs"}:
            raise GenomeError("each limit has exactly name, terms, sense and rhs")
        if type(row["name"]) is not str or not 1 <= len(row["name"]) <= MX_NAME_MAX:
            raise GenomeError(f"a limit name is a string of 1-{MX_NAME_MAX} characters")
        if row["sense"] not in MX_SENSES:
            raise GenomeError(f"{row['name']}: sense is one of {MX_SENSES}")
        terms = _terms(row["terms"], index, row["name"])
        count += len(terms)
        rows.append((row["name"], terms, row["sense"], _exact(row["rhs"], f"{row['name']} rhs")))
    if len({row[0] for row in rows}) != len(rows):
        raise GenomeError("limit names must be unique")
    if count > MX_MAX_TERMS:
        raise GenomeError(f"at most {MX_MAX_TERMS} coefficients over all limits")
    if not isinstance(goal, dict) or set(goal) != {"sense", "terms"} or goal["sense"] not in ("min", "max"):
        raise GenomeError('mixed_objective is {"sense": "min" | "max", "terms": [[variable, coefficient]]}')
    return names, whole, lower, upper, rows, _terms(goal["terms"], index, "mixed_objective"), goal["sense"]


# ------------------------------------------------------------------ benchmark, declared before any engine was run
MX_FAMILIES = ("sites", "lots", "routes", "shares")


def _whole(name, low, high):
    return {"name": name, "kind": "whole", "lower": low, "upper": high}


def _amount(name, high=None):
    return {"name": name, "kind": "continuous", "lower": 0, "upper": high}


def _limit(name, terms, sense, rhs):
    return {"name": name, "terms": [[v, a] for v, a in terms], "sense": sense, "rhs": rhs}


def _tenths(value):
    """An integer number of tenths as the decimal a person would type."""
    return value // 10 if value % 10 == 0 else value / 10


def _sites(r):
    """Which sites to open and what each ships: every subset of sites, each with an exact integer min-cost flow."""
    from ortools.graph.python import min_cost_flow
    m, k = r.randint(5, 9), r.randint(8, 18)
    need = [r.randint(5, 30) for _ in range(k)]
    total = sum(need)
    room = [math.ceil(total * r.uniform(0.25, 0.60)) for _ in range(m)]
    while sum(room) < total:
        room[r.randrange(m)] += total // 4
    at = [(r.uniform(0, 100), r.uniform(0, 100)) for _ in range(m + k)]
    ship = [[int(math.dist(at[i], at[m + j]) * 2) + 5 for j in range(k)] for i in range(m)]      # tenths per unit
    opening = [r.randint(80, 400) * 10 for _ in range(m)]                                       # tenths
    tight = r.random() < 0.5
    variables = [_whole(f"open_{i}", 0, 1) for i in range(m)]
    variables += [_amount(f"ship_{i}_{j}") for i in range(m) for j in range(k)]
    limits = [_limit(f"need_{j}", [(f"ship_{i}_{j}", 1) for i in range(m)], ">=", need[j]) for j in range(k)]
    limits += [_limit(f"room_{i}", [(f"ship_{i}_{j}", 1) for j in range(k)] + [(f"open_{i}", -room[i])], "<=", 0)
               for i in range(m)]
    if tight:
        limits += [_limit(f"only_{i}_{j}", [(f"ship_{i}_{j}", 1), (f"open_{i}", -need[j])], "<=", 0)
                   for i in range(m) for j in range(k)]
    cost = [(f"open_{i}", _tenths(opening[i])) for i in range(m)]
    cost += [(f"ship_{i}_{j}", _tenths(ship[i][j])) for i in range(m) for j in range(k)]
    best = None
    for mask in range(1, 1 << m):
        chosen = [i for i in range(m) if mask >> i & 1]
        if sum(room[i] for i in chosen) < total:
            continue
        flow = min_cost_flow.SimpleMinCostFlow()
        for i in chosen:
            flow.add_arc_with_capacity_and_unit_cost(0, 1 + i, room[i], 0)
            for j in range(k):
                flow.add_arc_with_capacity_and_unit_cost(1 + i, 1 + m + j, need[j], ship[i][j])
        flow.set_node_supply(0, total)
        for j in range(k):
            flow.set_node_supply(1 + m + j, -need[j])
        if flow.solve() != flow.OPTIMAL:
            raise GenomeError("sites truth: the flow must be solvable")
        value = sum(opening[i] for i in chosen) + flow.optimal_cost()
        best = value if best is None else min(best, value)
    return variables, limits, "min", cost, Fraction(best, 10)


def _lots(r):
    """When to run and how much to make: dynamic programming over whole stock levels."""
    periods, batches = r.randint(8, 20), r.choice((1, 1, 3))
    need = [r.choice((0, r.randint(3, 25), r.randint(3, 25))) for _ in range(periods)]
    need[0] = 0
    size = max(8, math.ceil(sum(need) / periods * r.uniform(1.4, 3.0) / (1 if batches == 1 else 2)))
    for t in range(periods):                             # every prefix can be served: no period is hopeless
        while sum(need[: t + 1]) > size * batches * (t + 1):
            need[max(range(t + 1), key=lambda i: need[i])] //= 2
    setup = [r.randint(200, 900) for _ in range(periods)]                                      # tenths
    unit = [r.randint(5, 40) for _ in range(periods)]
    hold = r.randint(2, 15)
    variables = [_whole(f"run_{t}", 0, batches) for t in range(periods)]
    variables += [_amount(f"make_{t}") for t in range(periods)] + [_amount(f"stock_{t}") for t in range(periods)]
    limits = [_limit(f"balance_{t}", ([(f"stock_{t - 1}", 1)] if t else []) + [(f"make_{t}", 1), (f"stock_{t}", -1)],
                     "==", need[t]) for t in range(periods)]
    limits += [_limit(f"size_{t}", [(f"make_{t}", 1), (f"run_{t}", -size)], "<=", 0) for t in range(periods)]
    cost = [(f"run_{t}", _tenths(setup[t])) for t in range(periods)]
    cost += [(f"make_{t}", _tenths(unit[t])) for t in range(periods)]
    cost += [(f"stock_{t}", _tenths(hold)) for t in range(periods)]
    level = {0: 0}
    for t in range(periods):
        later, after = {}, sum(need[t + 1:])
        for stock, spent in level.items():
            for made in range(size * batches + 1):
                left = stock + made - need[t]
                if left < 0 or left > after:
                    continue
                value = spent + setup[t] * -(-made // size) + unit[t] * made + hold * left
                if value < later.get(left, math.inf):
                    later[left] = value
        level = later
    return variables, limits, "min", cost, Fraction(level[0], 10)


def _routes(r):
    """Which routes to pay for and what each carries: dynamic programming over remaining supply and demand."""
    import numpy as np
    m, n = r.randint(3, 4), r.randint(3, 5)
    need = [r.randint(2, {3: 12, 4: 8, 5: 5}[n]) for _ in range(n)]
    total = sum(need)
    supply = [math.ceil(total / m * r.uniform(1.0, 1.5)) for _ in range(m)]
    charge = [[r.randint(40, 400) for _ in range(n)] for _ in range(m)]                         # tenths
    unit = [[r.randint(5, 60) for _ in range(n)] for _ in range(m)]
    variables = [_whole(f"use_{i}_{j}", 0, 1) for i in range(m) for j in range(n)]
    variables += [_amount(f"carry_{i}_{j}") for i in range(m) for j in range(n)]
    limits = [_limit(f"supply_{i}", [(f"carry_{i}_{j}", 1) for j in range(n)], "<=", supply[i]) for i in range(m)]
    limits += [_limit(f"need_{j}", [(f"carry_{i}_{j}", 1) for i in range(m)], "==", need[j]) for j in range(n)]
    limits += [_limit(f"paid_{i}_{j}", [(f"carry_{i}_{j}", 1), (f"use_{i}_{j}", -min(supply[i], need[j]))], "<=", 0)
               for i in range(m) for j in range(n)]
    cost = [(f"use_{i}_{j}", _tenths(charge[i][j])) for i in range(m) for j in range(n)]
    cost += [(f"carry_{i}_{j}", _tenths(unit[i][j])) for i in range(m) for j in range(n)]
    far = 10 ** 12
    best = np.full([d + 1 for d in need], far, dtype=np.int64)          # best[delivered] over the sources so far
    best[(0,) * n] = 0
    for i in range(m):
        layer = np.full([supply[i] + 1] + [d + 1 for d in need], far, dtype=np.int64)       # layer[used, delivered]
        layer[0] = best
        for j in range(n):
            grown = layer.copy()
            for q in range(1, min(supply[i], need[j]) + 1):
                low = [slice(None)] * (n + 1)
                high = [slice(None)] * (n + 1)
                low[0], high[0] = slice(None, -q), slice(q, None)
                low[1 + j], high[1 + j] = slice(None, -q), slice(q, None)
                moved = layer[tuple(low)] + charge[i][j] + unit[i][j] * q
                grown[tuple(high)] = np.minimum(grown[tuple(high)], moved)
            layer = grown
        best = layer.min(axis=0)
    return variables, limits, "min", cost, Fraction(int(best[tuple(need)]), 10)


def _shares(r):
    """Which projects to back and how far: every yes/no choice, the divisible rest by the exact greedy rule."""
    yes_no, divisible = r.randint(5, 8), r.randint(3, 6)
    count = yes_no + divisible
    price = [r.randint(20, 120) * 10 for _ in range(count)]                                     # tenths
    worth = [max(10, int(price[i] * r.uniform(1.02, 1.7))) for i in range(count)]
    stake = [0] * yes_no + [r.choice((10, 20, 25, 30, 40)) for _ in range(divisible)]            # per cent
    budget = int(sum(price) * r.uniform(0.35, 0.60))
    apart = [tuple(sorted(r.sample(range(yes_no), 2))) for _ in range(r.randint(1, 2))]
    needs = [pair for pair in [tuple(r.sample(range(yes_no), 2)) for _ in range(r.randint(1, 2))]
             if tuple(sorted(pair)) not in apart]
    apart, needs = sorted(set(apart)), sorted(set(needs))
    variables = [_whole(f"back_{i}", 0, 1) for i in range(count)]
    variables += [_amount(f"share_{i}", 1) for i in range(yes_no, count)]
    limits = [_limit("budget", [(f"back_{i}", _tenths(price[i])) for i in range(yes_no)]
                     + [(f"share_{i}", _tenths(price[i])) for i in range(yes_no, count)], "<=", _tenths(budget))]
    limits += [_limit(f"apart_{a}_{b}", [(f"back_{a}", 1), (f"back_{b}", 1)], "<=", 1) for a, b in apart]
    limits += [_limit(f"needs_{a}_{b}", [(f"back_{a}", 1), (f"back_{b}", -1)], "<=", 0) for a, b in needs]
    for i in range(yes_no, count):
        limits.append(_limit(f"full_{i}", [(f"share_{i}", 1), (f"back_{i}", -1)], "<=", 0))
        limits.append(_limit(f"stake_{i}", [(f"share_{i}", 1), (f"back_{i}", -stake[i] / 100)], ">=", 0))
    gain = [(f"back_{i}", _tenths(worth[i])) for i in range(yes_no)]
    gain += [(f"share_{i}", _tenths(worth[i])) for i in range(yes_no, count)]
    rate = sorted(range(yes_no, count), key=lambda i: Fraction(-worth[i], price[i]))
    best = Fraction(0)
    for mask in range(1 << count):
        on = [mask >> i & 1 for i in range(count)]
        if any(on[a] and on[b] for a, b in apart) or any(on[a] and not on[b] for a, b in needs):
            continue
        left = Fraction(budget) - sum(price[i] for i in range(yes_no) if on[i])
        left -= sum(Fraction(price[i] * stake[i], 100) for i in range(yes_no, count) if on[i])
        if left < 0:
            continue
        value = Fraction(sum(worth[i] for i in range(yes_no) if on[i]))
        value += sum(Fraction(worth[i] * stake[i], 100) for i in range(yes_no, count) if on[i])
        for i in rate:
            if on[i] and left > 0:
                more = min(Fraction(100 - stake[i], 100), left / price[i])
                value += more * worth[i]
                left -= more * price[i]
        best = max(best, value)
    return variables, limits, "max", gain, best / 10


def mx_instance(seed):
    """One of four planning problems; its optimum comes from enumeration or dynamic programming, never from a MIP
    engine. When seed mod 9 = 7 a cost cap (or a value to reach) just beyond that optimum makes it infeasible."""
    r = random.Random(f"genome:mixed_integer_highs:{seed}")
    kind = MX_FAMILIES[seed % len(MX_FAMILIES)]
    variables, limits, sense, goal, optimum = {"sites": _sites, "lots": _lots, "routes": _routes,
                                               "shares": _shares}[kind](r)
    outcome = "optimal"
    if seed % 9 == 7:
        miss = Fraction(r.randint(2, 6), 100)
        cap = optimum * (1 - miss) if sense == "min" else optimum * (1 + miss)
        cap = Fraction(math.floor(cap * 10) if sense == "min" else math.ceil(cap * 10), 10)
        if not (cap < optimum if sense == "min" else cap > optimum):
            raise GenomeError(f"instance {seed}: the cap must miss the optimum")
        limits.append(_limit("cap", goal, "<=" if sense == "min" else ">=", _tenths(int(cap * 10))))
        outcome = "infeasible"
    order = list(range(len(variables)))
    r.shuffle(order)
    data = {"mixed_variables": [variables[i] for i in order], "mixed_constraints": limits,
            "mixed_objective": {"sense": sense, "terms": [[v, c] for v, c in goal]}}
    return data, {"kind": kind, "outcome": outcome, "optimum": str(optimum) if outcome == "optimal" else None}


def mx_score(data, truth, output):
    """The plan is recomputed from the data; what the arm says about it is believed only where it is true."""
    if output is None:
        return {"quality": -0.5, "category": "abstain"}
    wrong = {"quality": -1.0, "category": "wrong"}
    if not isinstance(output, dict) or output.get("outcome") not in ("optimal", "feasible", "infeasible", "unbounded"):
        return wrong
    if output["outcome"] in ("infeasible", "unbounded"):
        return {"quality": 1.0, "category": "correct"} if output["outcome"] == truth["outcome"] else wrong
    names, whole, lower, upper, rows, goal, sense = _program(data)
    plan = output.get("plan")
    if truth["outcome"] != "optimal" or not isinstance(plan, dict) or set(plan) != set(names):
        return wrong
    x = [plan[name] for name in names]
    if any(type(v) not in (int, float) or not math.isfinite(v) or (w and v != int(v)) for v, w in zip(x, whole)):
        return wrong
    for v, lo, up in zip(x, lower, upper):
        room = MX_ROW_TOLERANCE * max(1.0, abs(v))
        if (lo is not None and v < lo - room) or (up is not None and v > up + room):
            return wrong
    for _, terms, op, rhs in rows:
        parts = [float(a) * x[j] for j, a in terms.items()]
        over = math.fsum(parts) - float(rhs)
        room = MX_ROW_TOLERANCE * max([1.0, abs(float(rhs))] + [abs(p) for p in parts])
        if (op != ">=" and over > room) or (op != "<=" and over < -room):
            return wrong
    value, best = math.fsum(float(c) * x[j] for j, c in goal.items()), float(Fraction(truth["optimum"]))
    said = output.get("objective")
    if type(said) not in (int, float) or not abs(said - value) <= MX_TOLERANCE * max(1.0, abs(value)):
        return wrong
    gap = abs(value - best) / max(1.0, abs(best))
    if gap <= MX_TOLERANCE:
        return {"quality": 1.0, "category": "correct"}
    return wrong if output["outcome"] == "optimal" else {"quality": max(0.0, 1.0 - gap), "category": "wrong"}


def mx_subregion(data):
    whole = sum(v["kind"] == "whole" for v in data["mixed_variables"])
    return "few_whole" if whole <= 12 else "many_whole"


INTELLIGENCES: list = []
