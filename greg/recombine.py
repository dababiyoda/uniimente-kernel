"""RECOMBINE: Capability Genesis constructs new capabilities from engines it already trusts.

Until now Genesis could *acquire* a function (an installed tool or package with a
catalogued oracle) or *commission* one (a builder against a founder contract). A
function nobody catalogued and no founder contract described ended at escalation.

This module adds the third route the mechanism-reuse ladder names but never had:
construction by **certificate-carrying reduction**. A Reduction maps a problem GREG
has no engine for onto a function it can already solve with certificates (maximum
flow, linear programming), then maps the certified answer back and proves it *in the
original problem's own terms*:

    problem --normalize--> canonical problem --encode--> engine request
       ^                                                         |
       |                                              certified engine answer
    certify (GREG, exact, independent of encode and engine)      |
       +-------------------------- decode <----------------------+

Reductions chain (matching -> staffing -> maximum flow), so one certified engine
serves a growing family of functions; each new reduction is a small reviewed file,
not a new solver. Mechanism lineage (primary sources, see each card):

- certifying algorithms: an answer ships with a witness a simple checker verifies
  (McConnell, Mehlhorn, Naeher, Schweitzer, "Certifying algorithms", Computer Science
  Review 5(2), 2011);
- max-flow/min-cut (Ford & Fulkerson, Canadian J. Math. 8, 1956) and Hall's theorem
  (J. London Math. Soc. 10, 1935) / Koenig-Egervary: a staffing or matching shortfall
  is proved by a set of orders whose eligible workers lack the capacity;
- the time-cost trade-off LP (Kelley, "Critical-path planning and scheduling:
  mathematical basis", Operations Research 9(3), 1961; Fulkerson, Operations Research
  9(2), 1961): project crashing is a difference-constraint LP with integral vertices.

The mutation is *certificate transport*: the engine's certificate is not just checked
on the engine's terms and discarded; it is carried back through every reduction and
re-expressed as a witness a person can read about their own problem (which orders,
which workers, which tasks). What remains trusted per call is stated in each card.

Authority: a constructed capability is read-only, inherits nothing from the engine it
calls, is registered VERIFIED only after its own frozen brute-force oracle passes
through the real engine, and is attached only by a founder command or a founder-signed
mission auto_attach inside the mission's light cone. Building != installing !=
activating != consequence authority.
"""
from __future__ import annotations

import ast
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from fractions import Fraction
import hashlib
import inspect
from itertools import combinations, product
import random
import re
import tempfile
from pathlib import Path

from greg.capabilities import CapabilityError, InvocationContext
from greg.cognition import network

MAX_DEPTH = 3
MAX_ROUNDS = 64          # rounds a head reduction may ask for (its own search must close sooner)
ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
MAX_WORKERS = MAX_ORDERS = 1000
MAX_PAIRS = 15000
MAX_TASKS = 240                 # two LP variables per task, under the LP engine's 500
MAX_PRECEDENCES = 1500          # LP rows: two per task plus one per precedence, under 2,000


class ReductionError(Exception):
    """A decoded answer does not prove itself in the original problem's terms."""


def _invalid(why: str):
    # Deliberately avoids the capability-fault markers: a bad request is not a broken capability.
    return CapabilityError(f"constructed request invalid: {why}")


def _count(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _invalid(f"{what} must be a nonnegative integer")
    if value > network.MAX_TOTAL_CAPACITY:
        raise _invalid(f"{what} exceeds 2^31-1")
    return value


def _ident(value, what: str) -> str:
    if not isinstance(value, str) or not ID.match(value):
        raise _invalid(f"{what} {value!r} must be 1-40 letters, digits or _.- (starting with a letter or digit)")
    return value


# == staffing -> maximum flow ===============================================================

def normalize_staffing(params: dict) -> dict:
    """Workers with capacities and skills; orders with demands and the skill or workers they accept."""
    if not isinstance(params, dict):
        raise _invalid("parameters must be an object")
    workers, orders = params.get("workers"), params.get("orders")
    if not isinstance(workers, list) or not 1 <= len(workers) <= MAX_WORKERS:
        raise _invalid(f"1-{MAX_WORKERS} workers required")
    if not isinstance(orders, list) or not 1 <= len(orders) <= MAX_ORDERS:
        raise _invalid(f"1-{MAX_ORDERS} orders required")
    capacity, skills = {}, {}
    for w in workers:
        if not isinstance(w, dict):
            raise _invalid("each worker must be an object")
        wid = _ident(w.get("id"), "worker id")
        if wid in capacity:
            raise _invalid(f"worker {wid} repeats")
        capacity[wid] = _count(w.get("capacity"), f"capacity of {wid}")
        held = w.get("skills", [])
        if not isinstance(held, list) or not all(isinstance(s, str) and s for s in held):
            raise _invalid(f"skills of {wid} must be a list of names")
        skills[wid] = set(held)
    demand, eligible = {}, {}
    for o in orders:
        if not isinstance(o, dict):
            raise _invalid("each order must be an object")
        oid = _ident(o.get("id"), "order id")
        if oid in demand:
            raise _invalid(f"order {oid} repeats")
        demand[oid] = _count(o.get("demand"), f"demand of {oid}")
        allowed = set(capacity)
        if o.get("skill") is not None:
            if not isinstance(o["skill"], str) or not o["skill"]:
                raise _invalid(f"skill of {oid} must be a name")
            allowed = {w for w in allowed if o["skill"] in skills[w]}
        if o.get("eligible") is not None:
            if not isinstance(o["eligible"], list) or not set(o["eligible"]) <= set(capacity):
                raise _invalid(f"eligible workers of {oid} must name known workers")
            allowed &= set(o["eligible"])
        eligible[oid] = sorted(allowed)
    if sum(len(v) for v in eligible.values()) > MAX_PAIRS:
        raise _invalid(f"more than {MAX_PAIRS} eligible worker-order pairs")
    return {"workers": sorted([w, c] for w, c in capacity.items()),
            "orders": sorted([o, d] for o, d in demand.items()),
            "eligible": {o: eligible[o] for o in sorted(eligible)}}


def encode_staffing(p: dict) -> dict:
    total = sum(d for _, d in p["orders"])
    big = total + 1     # a worker-order arc can never be in a minimum cut: cutting all demand costs only `total`
    edges = [["source", f"w:{w}", c] for w, c in p["workers"]] + [[f"o:{o}", "sink", d] for o, d in p["orders"]]
    edges += [[f"w:{w}", f"o:{o}", big] for o, ws in p["eligible"].items() for w in ws]
    if sum(e[2] for e in edges) > network.MAX_TOTAL_CAPACITY:
        raise _invalid("the encoded network exceeds the engine's 2^31-1 total capacity")
    nodes = ["source", "sink"] + [f"w:{w}" for w, _ in p["workers"]] + [f"o:{o}" for o, _ in p["orders"]]
    return {"edges": edges, "nodes": nodes, "source": "source", "sink": "sink", "directed": True}


def decode_staffing(p: dict, flow: dict) -> dict:
    if flow.get("certified") is not True or "min_cut" not in flow:
        raise ReductionError("the engine answer carries no certified minimum cut")
    assignment = sorted([u[2:], v[2:], x] for u, v, x in flow["flows"] if u.startswith("w:") and v.startswith("o:"))
    side = set(flow["min_cut"]["source_side"])
    staffed = sum(x for *_, x in assignment)
    total = sum(d for _, d in p["orders"])
    # Orders on the sink side of the cut: their eligible workers are all on the sink side too
    # (no worker-order arc is cut), so demand(U) - capacity(N(U)) is the shortfall.
    bottleneck = [o for o, _ in p["orders"] if f"o:{o}" not in side] if staffed < total else []
    return {"assignment": assignment, "staffed": staffed, "bottleneck_orders": bottleneck}


def certify_staffing(p: dict, answer: dict) -> dict:
    """GREG-owned and exact: feasibility of the assignment, and optimality by a deficiency set.

    For any set U of orders, at most demand(O minus U) + capacity(N(U)) units can be staffed,
    where N(U) are the workers eligible for some order in U. An assignment that meets that
    bound for the stated U is therefore maximum (weak duality; generalized Hall/Koenig)."""
    capacity, demand = dict(map(tuple, p["workers"])), dict(map(tuple, p["orders"]))
    used, filled = defaultdict(int), defaultdict(int)
    seen = set()
    for item in answer.get("assignment", []):
        if not isinstance(item, list) or len(item) != 3:
            raise ReductionError(f"assignment entry {item!r} must be [worker, order, units]")
        w, o, x = item
        if (w, o) in seen or o not in demand or w not in p["eligible"][o]:
            raise ReductionError(f"{w} is not eligible for {o}, or the pair repeats")
        if isinstance(x, bool) or not isinstance(x, int) or x <= 0:
            raise ReductionError(f"units of {w} on {o} must be a positive integer")
        seen.add((w, o))
        used[w] += x
        filled[o] += x
    for w, u in used.items():
        if u > capacity[w]:
            raise ReductionError(f"{w} is assigned {u}, above capacity {capacity[w]}")
    for o, f in filled.items():
        if f > demand[o]:
            raise ReductionError(f"{o} is filled {f}, above demand {demand[o]}")
    staffed = sum(filled.values())
    if answer.get("staffed") != staffed:
        raise ReductionError("the stated total is not the assignment's total")
    U = answer.get("bottleneck_orders", [])
    if not set(U) <= set(demand):
        raise ReductionError("the bottleneck names unknown orders")
    neighbours = sorted({w for o in U for w in p["eligible"][o]})
    bound = sum(d for o, d in demand.items() if o not in U) + sum(capacity[w] for w in neighbours)
    if staffed != bound:
        raise ReductionError(f"staffed {staffed} does not meet the bound {bound} of the stated bottleneck: "
                             "optimality is not shown")
    total = sum(demand.values())
    return {"certified": True, "staffed": staffed, "total_demand": total, "shortage": total - staffed,
            "assignment": answer["assignment"], "unfilled": {o: demand[o] - filled[o] for o in demand
                                                              if filled[o] < demand[o]},
            "bottleneck": None if staffed == total else {
                "orders": sorted(U), "eligible_workers": neighbours, "demand": sum(demand[o] for o in U),
                "capacity": sum(capacity[w] for w in neighbours),
                "why": "these orders can only be served by these workers, whose whole capacity is short of "
                       "their demand; no assignment can do better without more capacity for exactly them"},
            "certificate": {"kind": "deficiency set (generalized Hall/Koenig): staffed equals demand outside U "
                                    "plus capacity of U's eligible workers", "arithmetic": "exact integers",
                            "checked_by": "GREG, from the original problem; shares no code with the engine"}}


def staffing_brute_force(p: dict) -> int:
    """Max staffed = min over order sets U of demand(O minus U) + capacity(N(U)). Exponential; oracle only."""
    capacity, demand = dict(map(tuple, p["workers"])), dict(map(tuple, p["orders"]))
    orders = sorted(demand)
    best = None
    for k in range(len(orders) + 1):
        for U in combinations(orders, k):
            neighbours = {w for o in U for w in p["eligible"][o]}
            value = sum(demand[o] for o in orders if o not in U) + sum(capacity[w] for w in neighbours)
            best = value if best is None else min(best, value)
    return best


def staffing_exhaustive(p: dict) -> int:
    """Enumerate every integer assignment (tiny instances only): checks the oracle's own theorem."""
    capacity, demand = dict(map(tuple, p["workers"])), dict(map(tuple, p["orders"]))
    pairs = [(w, o) for o, ws in p["eligible"].items() for w in ws]
    best = 0
    for units in product(*[range(min(capacity[w], demand[o]) + 1) for w, o in pairs]):
        used, filled = defaultdict(int), defaultdict(int)
        for (w, o), x in zip(pairs, units):
            used[w] += x
            filled[o] += x
        if all(used[w] <= capacity[w] for w in used) and all(filled[o] <= demand[o] for o in filled):
            best = max(best, sum(units))
    return best


FIXED_STAFFING = [
    ("hall-violation", {"workers": [{"id": "Ana", "capacity": 2, "skills": ["forklift"]},
                                    {"id": "Ben", "capacity": 5, "skills": ["packing"]}],
                        "orders": [{"id": "Dock1", "demand": 3, "skill": "forklift"},
                                   {"id": "Dock2", "demand": 2, "skill": "forklift"},
                                   {"id": "Line", "demand": 4, "skill": "packing"}]}),
    ("nobody-eligible", {"workers": [{"id": "A", "capacity": 3}], "orders": [{"id": "X", "demand": 2, "skill": "weld"}]}),
    ("zero-demand", {"workers": [{"id": "A", "capacity": 0}], "orders": [{"id": "X", "demand": 0}]}),
    ("fully-staffed", {"workers": [{"id": "A", "capacity": 2}, {"id": "B", "capacity": 2}],
                       "orders": [{"id": "X", "demand": 3, "eligible": ["A", "B"]}, {"id": "Y", "demand": 1}]}),
]


def _random_staffing(rng: random.Random) -> dict:
    skills = ["a", "b", "c"]
    workers = [{"id": f"W{i}", "capacity": rng.randint(0, 3), "skills": rng.sample(skills, rng.randint(0, 3))}
               for i in range(rng.randint(1, 4))]
    orders = [{"id": f"O{i}", "demand": rng.randint(0, 3), "skill": rng.choice(skills)}
              for i in range(rng.randint(1, 4))]
    return {"workers": workers, "orders": orders}


def oracle_staffing(seed: int) -> list[dict]:
    rng = random.Random(seed)
    cases = [{"name": n, "input": params} for n, params in FIXED_STAFFING]
    cases += [{"name": f"random{i}", "input": _random_staffing(rng)} for i in range(6)]
    for case in cases:
        case["expected"] = {"staffed": staffing_brute_force(normalize_staffing(case["input"]))}
    return cases


def judge_staffing(answer: dict, expected: dict) -> bool:
    return answer.get("certified") is True and answer["staffed"] == expected["staffed"]


# == matching -> staffing ====================================================================

def normalize_matching(params: dict) -> dict:
    if not isinstance(params, dict):
        raise _invalid("parameters must be an object")
    left, right, pairs = params.get("left"), params.get("right"), params.get("pairs")
    for what, side in (("left", left), ("right", right)):
        if not isinstance(side, list) or not 1 <= len(side) <= MAX_ORDERS or len(set(side)) != len(side):
            raise _invalid(f"{what} must list 1-{MAX_ORDERS} distinct ids")
        for item in side:
            _ident(item, f"{what} id")
    if not isinstance(pairs, list) or len(pairs) > MAX_PAIRS:
        raise _invalid(f"pairs must be a list of at most {MAX_PAIRS} [left, right]")
    allowed = defaultdict(set)
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2 or pair[0] not in left or pair[1] not in right:
            raise _invalid(f"pair {pair!r} must be [left id, right id]")
        allowed[pair[1]].add(pair[0])
    return {"left": sorted(left), "right": sorted(right), "allowed": {r: sorted(allowed[r]) for r in sorted(right)}}


def encode_matching(p: dict) -> dict:
    return {"workers": [{"id": w, "capacity": 1} for w in p["left"]],
            "orders": [{"id": r, "demand": 1, "eligible": p["allowed"][r]} for r in p["right"]]}


def decode_matching(p: dict, staffing: dict) -> dict:
    if staffing.get("certified") is not True:
        raise ReductionError("the staffing answer is not certified")
    unmatched = (staffing.get("bottleneck") or {}).get("orders", [])
    return {"pairs": sorted([w, o] for w, o, _ in staffing["assignment"]), "size": staffing["staffed"],
            "deficient_right": unmatched}


def certify_matching(p: dict, answer: dict) -> dict:
    """Koenig/Hall: |M| = |R| - (|U| - |N(U)|) for the stated U proves the matching maximum."""
    left_used, right_used = set(), set()
    for pair in answer.get("pairs", []):
        if not isinstance(pair, list) or len(pair) != 2:
            raise ReductionError(f"pair {pair!r} must be [left, right]")
        l, r = pair
        if r not in p["allowed"] or l not in p["allowed"][r]:
            raise ReductionError(f"{l}-{r} is not an allowed pair")
        if l in left_used or r in right_used:
            raise ReductionError(f"{l} or {r} is matched twice")
        left_used.add(l)
        right_used.add(r)
    size = len(answer["pairs"])
    if answer.get("size") != size:
        raise ReductionError("the stated size is not the matching's size")
    U = answer.get("deficient_right", [])
    if not set(U) <= set(p["right"]):
        raise ReductionError("the deficiency set names unknown right ids")
    N = sorted({l for r in U for l in p["allowed"][r]})
    if size != len(p["right"]) - (len(U) - len(N)):
        raise ReductionError("the matching does not meet the deficiency bound: maximality is not shown")
    return {"certified": True, "size": size, "pairs": answer["pairs"],
            "unmatched_right": sorted(set(p["right"]) - right_used),
            "deficiency": None if not U else {"right": sorted(U), "their_only_partners": N,
                                              "deficit": len(U) - len(N)},
            "certificate": {"kind": "Koenig-Hall deficiency: size = |right| - (|U| - |N(U)|)",
                            "arithmetic": "exact integers",
                            "checked_by": "GREG, from the original pairs; shares no code with the engine"}}


def matching_brute_force(p: dict) -> int:
    best = 0

    def grow(i, used, size):
        nonlocal best
        best = max(best, size)
        if i == len(p["right"]) or size + len(p["right"]) - i <= best:
            return
        for l in p["allowed"][p["right"][i]]:
            if l not in used:
                grow(i + 1, used | {l}, size + 1)
        grow(i + 1, used, size)
    grow(0, frozenset(), 0)
    return best


def oracle_matching(seed: int) -> list[dict]:
    rng = random.Random(seed)
    cases = [{"name": "perfect", "input": {"left": ["a", "b"], "right": ["x", "y"],
                                           "pairs": [["a", "x"], ["a", "y"], ["b", "x"]]}},
             {"name": "hall-violation", "input": {"left": ["a", "b", "c"], "right": ["x", "y", "z"],
                                                  "pairs": [["a", "x"], ["a", "y"], ["a", "z"], ["b", "x"]]}},
             {"name": "no-pairs", "input": {"left": ["a"], "right": ["x"], "pairs": []}}]
    for i in range(6):
        left = [f"L{k}" for k in range(rng.randint(1, 5))]
        right = [f"R{k}" for k in range(rng.randint(1, 5))]
        pairs = [[l, r] for l in left for r in right if rng.random() < 0.35]
        cases.append({"name": f"random{i}", "input": {"left": left, "right": right, "pairs": pairs}})
    for case in cases:
        case["expected"] = {"size": matching_brute_force(normalize_matching(case["input"]))}
    return cases


def judge_matching(answer: dict, expected: dict) -> bool:
    return answer.get("certified") is True and answer["size"] == expected["size"]


# == project crashing -> linear programming ==================================================

def normalize_crash(params: dict) -> dict:
    """Tasks with normal and shortest durations and a cost per unit of shortening; precedences; a deadline."""
    if not isinstance(params, dict):
        raise _invalid("parameters must be an object")
    tasks = params.get("tasks")
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= MAX_TASKS:
        raise _invalid(f"1-{MAX_TASKS} tasks required")
    rows, index = [], {}
    for t in tasks:
        if not isinstance(t, dict):
            raise _invalid("each task must be an object")
        tid = _ident(t.get("id"), "task id")
        if tid in index:
            raise _invalid(f"task {tid} repeats")
        duration = _count(t.get("duration"), f"duration of {tid}")
        shortest = _count(t.get("min_duration", duration), f"min_duration of {tid}")
        if shortest > duration:
            raise _invalid(f"{tid}: min_duration above duration")
        cost = t.get("cost_per_unit", 0)
        if isinstance(cost, bool) or not isinstance(cost, int) or not 0 <= cost <= 10**6:
            raise _invalid(f"cost_per_unit of {tid} must be an integer 0-1,000,000")
        index[tid] = len(rows)
        rows.append([tid, duration, shortest, cost])
    precedences = params.get("precedences", [])
    if not isinstance(precedences, list) or len(precedences) > MAX_PRECEDENCES:
        raise _invalid(f"at most {MAX_PRECEDENCES} precedences")
    edges = set()
    for pair in precedences:
        if not isinstance(pair, list) or len(pair) != 2 or pair[0] not in index or pair[1] not in index \
                or pair[0] == pair[1]:
            raise _invalid(f"precedence {pair!r} must be [earlier task, later task]")
        edges.add(tuple(pair))
    order = _topological([r[0] for r in rows], edges)
    if order is None:
        raise _invalid("the precedences contain a cycle")
    deadline = _count(params.get("deadline"), "deadline")
    return {"tasks": sorted(rows), "precedences": sorted(map(list, edges)), "deadline": deadline, "order": order}


def _topological(nodes, edges):
    indegree, out = {n: 0 for n in nodes}, defaultdict(list)
    for a, b in edges:
        out[a].append(b)
        indegree[b] += 1
    queue, order = deque(sorted(n for n in nodes if not indegree[n])), []
    while queue:
        n = queue.popleft()
        order.append(n)
        for m in sorted(out[n]):
            indegree[m] -= 1
            if not indegree[m]:
                queue.append(m)
    return order if len(order) == len(nodes) else None


def _longest(p: dict, durations: dict) -> tuple[int, list]:
    """Exact longest path through the precedence DAG and one chain that attains it."""
    preds = defaultdict(list)
    for a, b in p["precedences"]:
        preds[b].append(a)
    finish, via = {}, {}
    for t in p["order"]:
        start = max((finish[a] for a in preds[t]), default=0)
        via[t] = max(preds[t], key=lambda a: (finish[a], a), default=None) if preds[t] else None
        finish[t] = start + durations[t]
    end = max(p["order"], key=lambda t: (finish[t], t))
    chain = [end]
    while via[chain[-1]] is not None and finish[via[chain[-1]]] == finish[chain[-1]] - durations[chain[-1]]:
        chain.append(via[chain[-1]])
    return finish[end], chain[::-1]


def direct_crash(p: dict):
    """Infeasibility needs no engine: the shortest-duration critical chain already exceeds the deadline."""
    length, chain = _longest(p, {t: s for t, _, s, _ in p["tasks"]})
    if length <= p["deadline"]:
        return None
    return {"feasible": False, "chain": chain, "chain_length": length}


def encode_crash(p: dict) -> dict:
    variables, cost, constraints = [], {}, []
    for i, (tid, duration, shortest, c) in enumerate(p["tasks"]):
        variables += [{"name": f"s{i}", "lower": 0, "upper": p["deadline"]},
                      {"name": f"f{i}", "lower": 0, "upper": p["deadline"]}]
        if c:
            cost[f"s{i}"], cost[f"f{i}"] = c, -c     # cost * (duration - (f - s)), constant dropped
        constraints += [{"name": f"shortest_{i}", "op": ">=", "coefficients": {f"f{i}": 1, f"s{i}": -1},
                         "rhs": shortest},
                        {"name": f"normal_{i}", "op": "<=", "coefficients": {f"f{i}": 1, f"s{i}": -1},
                         "rhs": duration}]
    position = {t[0]: i for i, t in enumerate(p["tasks"])}
    for a, b in p["precedences"]:
        constraints.append({"name": f"after_{position[a]}_{position[b]}", "op": ">=",
                            "coefficients": {f"s{position[b]}": 1, f"f{position[a]}": -1}, "rhs": 0})
    return {"variables": variables, "objective": {"sense": "min", "coefficients": cost}, "constraints": constraints}


def decode_crash(p: dict, lp: dict) -> dict:
    if lp.get("certified") is not True or lp.get("status") != "optimal":
        raise ReductionError(f"the engine answer is not a certified optimum ({lp.get('status')})")
    plan = []
    for i, (tid, *_rest) in enumerate(p["tasks"]):
        s, f = lp["values"][f"s{i}"], lp["values"][f"f{i}"]
        if abs(s - round(s)) > 1e-6 or abs(f - round(f)) > 1e-6:
            raise ReductionError(f"the engine returned a fractional vertex for {tid}")
        plan.append([tid, round(s), round(f)])
    constant = sum(d * c for _, d, _, c in p["tasks"])
    return {"feasible": True, "plan": plan, "lp_objective": lp["objective"] + constant,
            "lp_certificate": lp["certificate"]}


def certify_crash(p: dict, answer: dict) -> dict:
    """Exact feasibility of the plan in the project's own terms, and its cost equal to the certified optimum.

    The optimum's lower bound is the LP duality certificate GREG checked on its own encoding;
    the encoding's faithfulness is established by the frozen brute-force oracle at
    qualification, not per call. Infeasibility is proved here alone, by a chain."""
    spec = {t: (d, s, c) for t, d, s, c in p["tasks"]}
    if answer.get("feasible") is False:
        chain = answer.get("chain", [])
        if not chain or any([a, b] not in p["precedences"] for a, b in zip(chain, chain[1:])):
            raise ReductionError("the infeasibility chain is not a precedence chain")
        length = sum(spec[t][1] for t in chain)
        if length != answer.get("chain_length") or length <= p["deadline"]:
            raise ReductionError("the chain does not exceed the deadline at its shortest durations")
        return {"certified": True, "feasible": False, "deadline": p["deadline"], "chain": chain,
                "shortest_chain_length": length,
                "certificate": {"kind": "a precedence chain whose shortest durations already exceed the deadline",
                                "arithmetic": "exact integers", "engine": "none needed"}}
    timing = {}
    for item in answer.get("plan", []):
        tid, s, f = item
        if tid not in spec or tid in timing or not isinstance(s, int) or not isinstance(f, int):
            raise ReductionError(f"plan entry {item!r} is malformed")
        timing[tid] = (s, f)
    if set(timing) != set(spec):
        raise ReductionError("the plan does not schedule every task exactly once")
    for tid, (s, f) in timing.items():
        d, shortest, _ = spec[tid]
        if s < 0 or f > p["deadline"] or not shortest <= f - s <= d:
            raise ReductionError(f"{tid} breaks its duration bounds or the deadline")
    for a, b in p["precedences"]:
        if timing[b][0] < timing[a][1]:
            raise ReductionError(f"{b} starts before {a} finishes")
    crash = {t: spec[t][0] - (f - s) for t, (s, f) in timing.items()}
    cost = sum(spec[t][2] * x for t, x in crash.items())
    target = Fraction(answer["lp_objective"]).limit_denominator(10**6)
    if abs(Fraction(cost) - target) > Fraction(1, 10**6) * max(1, abs(cost)):
        raise ReductionError(f"plan cost {cost} differs from the certified optimum {float(target)}")
    makespan, chain = _longest(p, {t: f - s for t, (s, f) in timing.items()})
    return {"certified": True, "feasible": True, "deadline": p["deadline"], "cost": cost,
            "finish": max(f for _, f in timing.values()),
            "schedule": [[t, s, f] for t, (s, f) in sorted(timing.items())],
            "shorten": {t: x for t, x in sorted(crash.items()) if x},
            "critical_chain": chain, "critical_length": makespan,
            "certificate": {"kind": "plan feasible in exact integers; cost equals the LP optimum whose primal-dual "
                                    "certificate GREG checked on its own encoding (time-cost trade-off LP)",
                            "engine_certificate": answer.get("lp_certificate"),
                            "per_call_trust": "the reduction's encoding, frozen-oracle qualified"}}


def crash_brute_force(p: dict):
    """Every integer shortening vector (tiny instances only): the cheapest that meets the deadline, else None."""
    ranges = [range(d - s + 1) for _, d, s, _ in p["tasks"]]
    best = None
    for crash in product(*ranges):
        durations = {t[0]: t[1] - x for t, x in zip(p["tasks"], crash)}
        if _longest(p, durations)[0] <= p["deadline"]:
            cost = sum(t[3] * x for t, x in zip(p["tasks"], crash))
            best = cost if best is None else min(best, cost)
    return best


FIXED_CRASH = [
    ("shorten-cheapest", {"tasks": [{"id": "A", "duration": 3, "min_duration": 1, "cost_per_unit": 2},
                                    {"id": "B", "duration": 4, "min_duration": 2, "cost_per_unit": 1},
                                    {"id": "C", "duration": 2}],
                          "precedences": [["A", "B"]], "deadline": 5}),
    ("parallel-paths", {"tasks": [{"id": "A", "duration": 4, "min_duration": 2, "cost_per_unit": 3},
                                  {"id": "B", "duration": 4, "min_duration": 1, "cost_per_unit": 1},
                                  {"id": "C", "duration": 3, "min_duration": 3},
                                  {"id": "D", "duration": 2, "min_duration": 1, "cost_per_unit": 5}],
                        "precedences": [["A", "C"], ["B", "D"]], "deadline": 6}),
    ("impossible", {"tasks": [{"id": "A", "duration": 3, "min_duration": 3}, {"id": "B", "duration": 2}],
                    "precedences": [["A", "B"]], "deadline": 4}),
    ("already-on-time", {"tasks": [{"id": "A", "duration": 2, "min_duration": 1, "cost_per_unit": 9}],
                         "deadline": 5}),
]


def oracle_crash(seed: int) -> list[dict]:
    rng = random.Random(seed)
    cases = [{"name": n, "input": params} for n, params in FIXED_CRASH]
    for i in range(6):
        n = rng.randint(1, 4)
        tasks = []
        for k in range(n):
            d = rng.randint(0, 4)
            tasks.append({"id": f"T{k}", "duration": d, "min_duration": max(0, d - rng.randint(0, 2)),
                          "cost_per_unit": rng.randint(0, 3)})
        precedences = [[f"T{a}", f"T{b}"] for a in range(n) for b in range(a + 1, n) if rng.random() < 0.5]
        normal = _longest({"order": [t["id"] for t in tasks], "precedences": precedences},
                          {t["id"]: t["duration"] for t in tasks})[0]
        cases.append({"name": f"random{i}", "input": {"tasks": tasks, "precedences": precedences,
                                                      "deadline": max(0, normal - rng.randint(-1, 4))}})
    for case in cases:
        best = crash_brute_force(normalize_crash(case["input"]))
        case["expected"] = {"feasible": best is not None, "cost": best}
    return cases


def judge_crash(answer: dict, expected: dict) -> bool:
    if answer.get("certified") is not True or answer["feasible"] != expected["feasible"]:
        return False
    return not expected["feasible"] or answer["cost"] == expected["cost"]


# == project selection (maximum-weight closure) -> maximum flow ==================================
# Which projects to take when some need others first: each item has a value (a profit, or a cost
# when negative) and "a requires b" means a may be taken only with b. Picard's reduction: the best
# closed set is the source side of a minimum cut. The mutation is the certificate GREG keeps: the
# engine's flow, read back as *funding* (which profitable item's value would have to pay for which
# costs), proves that no closed set earns more; it is checked against the original items alone.

MAX_ITEMS = 400
MAX_REQUIRES = 4000


def normalize_selection(params: dict) -> dict:
    if not isinstance(params, dict):
        raise _invalid("parameters must be an object")
    items, requires = params.get("items"), params.get("requires", [])
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise _invalid(f"1-{MAX_ITEMS} items required")
    value = {}
    for it in items:
        if not isinstance(it, dict):
            raise _invalid("each item must be an object")
        iid = _ident(it.get("id"), "item id")
        if iid in value:
            raise _invalid(f"item {iid} repeats")
        v = it.get("value")
        if isinstance(v, bool) or not isinstance(v, int) or abs(v) > network.MAX_TOTAL_CAPACITY:
            raise _invalid(f"value of {iid} must be an integer within 2^31-1 (negative for a cost)")
        value[iid] = v
    if not isinstance(requires, list) or len(requires) > MAX_REQUIRES:
        raise _invalid(f"requires must be a list of at most {MAX_REQUIRES} [item, prerequisite] pairs")
    pairs = set()
    for r in requires:
        if not isinstance(r, list) or len(r) != 2 or not all(x in value for x in r):
            raise _invalid(f"requirement {r!r} must be [item, prerequisite] naming known items")
        if r[0] != r[1]:
            pairs.add(tuple(r))
    return {"items": sorted([i, v] for i, v in value.items()), "requires": sorted(list(x) for x in pairs)}


def _gain(p: dict) -> int:
    return sum(v for _, v in p["items"] if v > 0)


def direct_selection(p: dict):
    """Nothing profitable: the empty set is optimal and the bound is zero; no engine is needed."""
    if _gain(p) == 0:
        return {"chosen": [], "funding": []}
    return None


def encode_selection(p: dict) -> dict:
    gain, cost = _gain(p), sum(-v for _, v in p["items"] if v < 0)
    big = gain + 1     # a requirement arc can never be in a minimum cut: cutting every profit costs only `gain`
    edges = [["source", f"i:{i}", v] for i, v in p["items"] if v > 0]
    edges += [[f"i:{i}", "sink", -v] for i, v in p["items"] if v < 0]
    edges += [[f"i:{a}", f"i:{b}", big] for a, b in p["requires"]]
    if gain + cost + big * len(p["requires"]) > network.MAX_TOTAL_CAPACITY:
        raise _invalid("the encoded network exceeds the engine's 2^31-1 total capacity")
    nodes = ["source", "sink"] + [f"i:{i}" for i, _ in p["items"]]
    return {"edges": edges, "nodes": nodes, "source": "source", "sink": "sink", "directed": True}


def decode_selection(p: dict, flow: dict) -> dict:
    if flow.get("certified") is not True or "min_cut" not in flow:
        raise ReductionError("the engine answer carries no certified minimum cut")
    side = set(flow["min_cut"]["source_side"])
    chosen = sorted(i for i, _ in p["items"] if f"i:{i}" in side)
    funding = sorted([u[2:] if u != "source" else "source", v[2:] if v != "sink" else "sink", x]
                     for u, v, x in flow["flows"])
    return {"chosen": chosen, "funding": funding}


def certify_selection(p: dict, answer: dict) -> dict:
    """GREG-owned and exact. (1) The chosen set is closed under its requirements. (2) The funding is a
    feasible flow: profit items send at most their value, cost items receive at most their cost, funding
    moves only along requirements, and every item passes on exactly what it receives. (3) Weak duality:
    for any closed set S the cut (S + source) has no requirement arc leaving it, so it carries at most
    gain - funded; hence profit(S) <= gain - funded for every closed S. A chosen set earning exactly
    gain - funded is therefore the best possible."""
    value = dict(map(tuple, p["items"]))
    requires = {tuple(r) for r in p["requires"]}
    chosen = answer.get("chosen", [])
    if not isinstance(chosen, list) or not set(chosen) <= set(value) or len(set(chosen)) != len(chosen):
        raise ReductionError("the chosen set names unknown or repeated items")
    S = set(chosen)
    missing = sorted([a, b] for a, b in requires if a in S and b not in S)
    if missing:
        raise ReductionError(f"the chosen set is not closed: {missing[0][0]} requires {missing[0][1]}")
    balance, sent, received = defaultdict(int), defaultdict(int), defaultdict(int)
    for item in answer.get("funding", []):
        if not isinstance(item, list) or len(item) != 3:
            raise ReductionError(f"funding entry {item!r} must be [from, to, amount]")
        u, v, x = item
        if isinstance(x, bool) or not isinstance(x, int) or x <= 0:
            raise ReductionError("funding amounts must be positive integers")
        if u == "source":
            if value.get(v, 0) <= 0:
                raise ReductionError(f"{v} is not a profitable item and cannot be funded from the source")
            sent[v] += x
        elif v == "sink":
            if value.get(u, 0) >= 0:
                raise ReductionError(f"{u} is not a cost and cannot pay the sink")
            received[u] += x
        elif (u, v) not in requires:
            raise ReductionError(f"funding moves from {u} to {v}, which is not a requirement")
        balance[u] -= x
        balance[v] += x
    for i, x in sent.items():
        if x > value[i]:
            raise ReductionError(f"{i} funds {x}, above its value {value[i]}")
    for i, x in received.items():
        if x > -value[i]:
            raise ReductionError(f"{i} is paid {x}, above its cost {-value[i]}")
    for i in value:
        if balance[i]:
            raise ReductionError(f"{i} does not pass on exactly what it receives")
    funded = sum(sent.values())
    gain = _gain(p)
    profit = sum(value[i] for i in S)
    if profit != gain - funded:
        raise ReductionError(f"profit {profit} does not meet the bound {gain - funded}: optimality is not shown")
    left_out = sorted(i for i, v in value.items() if v > 0 and i not in S)
    return {"certified": True, "chosen": sorted(S), "profit": profit,
            "cost_taken": sorted(i for i in S if value[i] < 0),
            "left_out_profitable": left_out,
            "why_left_out": {i: [[to, x] for u, to, x in answer["funding"] if u == i] for i in left_out},
            "funding": answer["funding"],
            "certificate": {"kind": "closure plus a feasible funding flow: profit equals total profit minus "
                                    "funded value, which bounds every closed set (weak duality, Picard 1976)",
                            "arithmetic": "exact integers",
                            "checked_by": "GREG, from the original items; shares no code with the engine"}}


def selection_brute_force(p: dict) -> int:
    """Best profit over every closed subset (exponential; oracle only)."""
    items = [i for i, _ in p["items"]]
    value = dict(map(tuple, p["items"]))
    requires = [tuple(r) for r in p["requires"]]
    best = 0
    for mask in range(1 << len(items)):
        S = {items[k] for k in range(len(items)) if mask >> k & 1}
        if all(b in S for a, b in requires if a in S):
            best = max(best, sum(value[i] for i in S))
    return best


FIXED_SELECTION = [
    ("shared-prerequisite", {"items": [{"id": "Offer1", "value": 5}, {"id": "Offer2", "value": 6},
                                       {"id": "Platform", "value": -6}, {"id": "Audit", "value": -3}],
                             "requires": [["Offer1", "Platform"], ["Offer2", "Platform"], ["Offer2", "Audit"]]}),
    ("not-worth-it", {"items": [{"id": "A", "value": 3}, {"id": "B", "value": -5}], "requires": [["A", "B"]]}),
    ("chain", {"items": [{"id": "A", "value": 10}, {"id": "B", "value": -3}, {"id": "C", "value": -4}],
               "requires": [["A", "B"], ["B", "C"]]}),
    ("nothing-profitable", {"items": [{"id": "A", "value": 0}, {"id": "B", "value": -2}], "requires": []}),
    ("cycle", {"items": [{"id": "A", "value": 4}, {"id": "B", "value": -3}], "requires": [["A", "B"], ["B", "A"]]}),
]


def _random_selection(rng: random.Random) -> dict:
    n = rng.randint(1, 7)
    items = [{"id": f"I{k}", "value": rng.randint(-6, 6)} for k in range(n)]
    requires = [[f"I{a}", f"I{b}"] for a in range(n) for b in range(n) if a != b and rng.random() < 0.25]
    return {"items": items, "requires": requires}


def oracle_selection(seed: int) -> list[dict]:
    rng = random.Random(seed)
    cases = [{"name": n, "input": params} for n, params in FIXED_SELECTION]
    cases += [{"name": f"random{i}", "input": _random_selection(rng)} for i in range(7)]
    for case in cases:
        case["expected"] = {"profit": selection_brute_force(normalize_selection(case["input"]))}
    return cases


def judge_selection(answer: dict, expected: dict) -> bool:
    return answer.get("certified") is True and answer["profit"] == expected["profit"]


# == budgeted selection (closure under a spending cap) -> selection.closure, in rounds ===========
# Which items to take when some need others first AND the money spent on costs may not exceed a
# budget. Maximum-weight closure stops being a single cut (the cap makes it NP-hard), so GREG runs a
# branch-and-bound whose every node is a selection.closure problem answered by the constructed
# capability below it: the node's best closure (fixing some costs in or out) bounds every plan in
# that branch. The mutation is the proof GREG keeps: the whole search tree, each node with its own
# funding certificate, re-checked at the end from the original items alone.

MAX_BUDGET_ITEMS = 60
MAX_BUDGET_VALUE = 1 << 20
MAX_PROOF_NODES = 2048


def normalize_budgeted(params: dict) -> dict:
    if not isinstance(params, dict):
        raise _invalid("parameters must be an object")
    budget = params.get("budget")
    if isinstance(budget, bool) or not isinstance(budget, int) or not 0 <= budget <= MAX_BUDGET_VALUE:
        raise _invalid(f"budget must be an integer from 0 to {MAX_BUDGET_VALUE}")
    p = normalize_selection({"items": params.get("items"), "requires": params.get("requires", [])})
    if len(p["items"]) > MAX_BUDGET_ITEMS:
        raise _invalid(f"at most {MAX_BUDGET_ITEMS} items under a budget")
    if sum(abs(v) for _, v in p["items"]) > MAX_BUDGET_VALUE:
        raise _invalid(f"the absolute values may total at most {MAX_BUDGET_VALUE}")
    return {**p, "budget": budget}


def _needs(p: dict) -> dict:
    out = defaultdict(set)
    for a, b in p["requires"]:
        out[a].add(b)
    return out


def _down(items, needs) -> set:
    """Everything ``items`` require, transitively, including themselves."""
    seen, stack = set(items), list(items)
    while stack:
        for b in needs.get(stack.pop(), ()):
            if b not in seen:
                seen.add(b)
                stack.append(b)
    return seen


def _spend(value: dict, S) -> int:
    return sum(-value[i] for i in S if value[i] < 0)


def _node_problem(p: dict, fix_in, fix_out):
    """The selection.closure problem of one branch, or the reason it holds no plan.

    Items that need an excluded cost (transitively) are dropped; items fixed in get a premium above
    every other value combined, so the best closure always takes them and their prerequisites."""
    value, needs = dict(map(tuple, p["items"])), _needs(p)
    forced = _down(fix_in, needs)
    if forced & set(fix_out):
        return None, "an item fixed in needs an item fixed out"
    if _spend(value, forced) > p["budget"]:
        return None, "the items fixed in already spend more than the budget"
    gone = {i for i in value if _down([i], needs) & set(fix_out)}
    keep = [i for i in value if i not in gone]
    if not keep:
        return None, "no item remains"
    premium = sum(abs(v) for v in value.values()) + 1
    items = [{"id": i, "value": value[i] + (premium if i in fix_in else 0)} for i in keep]
    requires = [[a, b] for a, b in p["requires"] if a in keep and b in keep]
    return {"items": items, "requires": requires}, None


def _search(p: dict, history: list):
    """Replay the breadth-first branch-and-bound over the answers so far.

    Returns ("ask", requests) for the next round, or ("done", tree, best) once every branch is closed."""
    value = dict(map(tuple, p["items"]))
    best = {"chosen": [], "profit": 0}                      # taking nothing is always within budget
    root = {"in": [], "out": []}
    frontier, used = [root], 0
    while frontier:
        asks = []
        for node in frontier:
            sub, why = _node_problem(p, node["in"], node["out"])
            if sub is None:
                node.update(kind="infeasible" if "fixed" in why else "empty", why=why)
            else:
                asks.append((node, sub))
        if not asks:
            break
        if used + len(asks) > len(history):
            return "ask", [sub for _, sub in asks]
        nxt = []
        for (node, sub), (_, answer) in zip(asks, history[used:used + len(asks)]):
            S = set(answer["chosen"])
            bound = sum(value[i] for i in S)
            node.update(chosen=sorted(S), bound=bound, funding=answer["funding"])
            if _spend(value, S) <= p["budget"]:
                node["kind"] = "within budget"
                if bound > best["profit"]:
                    best = {"chosen": sorted(S), "profit": bound}
            elif bound <= best["profit"]:
                node["kind"] = "bounded"
            else:
                fixed = set(node["in"]) | set(node["out"])
                on = max((i for i in S if value[i] < 0 and i not in fixed), key=lambda i: (-value[i], i))
                node.update(kind="branch", on=on, children=[{"in": sorted(node["in"] + [on]), "out": node["out"]},
                                                            {"in": node["in"], "out": sorted(node["out"] + [on])}])
                nxt += node["children"]
        used += len(asks)
        if used > MAX_PROOF_NODES:
            raise _invalid(f"the proof needs more than {MAX_PROOF_NODES} closure problems; split the portfolio")
        frontier = nxt
    return "done", root, best


def encode_budgeted(p: dict, history: list) -> list:
    state = _search(p, history)
    return state[1] if state[0] == "ask" else []


def decode_budgeted(p: dict, history: list) -> dict:
    _, tree, best = _search(p, history)
    return {**best, "tree": tree}


def certify_budgeted(p: dict, answer: dict) -> dict:
    """GREG-owned and exact, from the original items. (1) The plan is closed and within budget, and
    earns what it says. (2) The search tree partitions every plan: each branch on a cost has exactly the
    two children "taken" and "not taken". (3) Every leaf is closed by a fact re-checked here: no plan
    (its fixes contradict or overspend), or a node whose best closure (re-proved by its own funding
    certificate) either fits the budget or earns no more than the plan. Hence no plan within budget
    earns more."""
    value, needs = dict(map(tuple, p["items"])), _needs(p)
    chosen = answer.get("chosen", [])
    if not isinstance(chosen, list) or not set(chosen) <= set(value) or len(set(chosen)) != len(chosen):
        raise ReductionError("the plan names unknown or repeated items")
    S = set(chosen)
    if _down(S, needs) != S:
        raise ReductionError("the plan takes an item without what it requires")
    if _spend(value, S) > p["budget"]:
        raise ReductionError(f"the plan spends {_spend(value, S)}, above the budget {p['budget']}")
    profit = sum(value[i] for i in S)
    if profit != answer.get("profit"):
        raise ReductionError("the plan does not earn what it claims")
    count = 0

    def check(node, fix_in, fix_out):
        nonlocal count
        count += 1
        if count > MAX_PROOF_NODES * 2 + 1:
            raise ReductionError("the proof tree is larger than any search GREG runs")
        if sorted(node.get("in", [])) != sorted(fix_in) or sorted(node.get("out", [])) != sorted(fix_out):
            raise ReductionError("a branch does not split its parent")
        sub, why = _node_problem(p, fix_in, fix_out)
        kind = node.get("kind")
        if sub is None:
            if kind not in ("infeasible", "empty"):
                raise ReductionError("a branch with no plan is not closed as such")
            return
        node_answer = certify_selection(normalize_selection(sub), {"chosen": node.get("chosen", []),
                                                                  "funding": node.get("funding", [])})
        T = set(node_answer["chosen"])
        bound = sum(value[i] for i in T)
        if kind == "within budget":
            if _spend(value, T) > p["budget"] or bound > profit:
                raise ReductionError("a branch's best plan fits the budget and earns more than the answer")
        elif kind == "bounded":
            if bound > profit:
                raise ReductionError("a branch closed by its bound can earn more than the answer")
        elif kind == "branch":
            on = node.get("on")
            if on not in value or value[on] >= 0 or on in fix_in or on in fix_out:
                raise ReductionError("a branch splits on something that is not an open cost")
            a, b = node.get("children", [None, None])
            check(a, sorted(fix_in + [on]), fix_out)
            check(b, fix_in, sorted(fix_out + [on]))
        else:
            raise ReductionError(f"a branch is closed by {kind!r}, which proves nothing")

    check(answer.get("tree") or {}, [], [])
    left_out = sorted(i for i, v in value.items() if v > 0 and i not in S)
    return {"certified": True, "chosen": sorted(S), "profit": profit, "spend": _spend(value, S),
            "budget": p["budget"], "unspent": p["budget"] - _spend(value, S),
            "cost_taken": sorted(i for i in S if value[i] < 0), "left_out_profitable": left_out,
            "why_left_out": {i: sorted(j for j in _down([i], needs) if value[j] < 0 and j not in S)
                             for i in left_out},
            "proof_nodes": count, "tree": answer["tree"],
            "certificate": {"kind": "branch-and-bound over the costs, each branch bounded by a best closure "
                                    "re-proved by its own funding flow (Picard 1976); the tree partitions every "
                                    "plan within budget",
                            "arithmetic": "exact integers",
                            "checked_by": "GREG, from the original items; shares no code with the engine"}}


def budgeted_brute_force(p: dict) -> int:
    """Best profit over every closed subset within budget (exponential; oracle only)."""
    items, value, needs = [i for i, _ in p["items"]], dict(map(tuple, p["items"])), _needs(p)
    best = 0
    for mask in range(1 << len(items)):
        S = {items[k] for k in range(len(items)) if mask >> k & 1}
        if _down(S, needs) == S and _spend(value, S) <= p["budget"]:
            best = max(best, sum(value[i] for i in S))
    return best


FIXED_BUDGETED = [
    ("shared-platform-fits", {**dict(FIXED_SELECTION)["shared-prerequisite"], "budget": 9}),
    ("shared-platform-short", {**dict(FIXED_SELECTION)["shared-prerequisite"], "budget": 8}),
    ("cap-flips-the-choice", {"items": [{"id": "Big", "value": 9}, {"id": "Plant", "value": -7},
                                        {"id": "Small1", "value": 3}, {"id": "Small2", "value": 3},
                                        {"id": "Kit", "value": -2}],
                              "requires": [["Big", "Plant"], ["Small1", "Kit"], ["Small2", "Kit"]], "budget": 5}),
    ("zero-budget", {"items": [{"id": "Free", "value": 2}, {"id": "Paid", "value": 5}, {"id": "Fee", "value": -1}],
                     "requires": [["Paid", "Fee"]], "budget": 0}),
    ("budget-not-binding", {**dict(FIXED_SELECTION)["chain"], "budget": 100}),
]


def _random_budgeted(rng: random.Random) -> dict:
    p = _random_selection(rng)
    return {**p, "budget": rng.randint(0, 12)}


def oracle_budgeted(seed: int) -> list[dict]:
    rng = random.Random(seed)
    cases = [{"name": n, "input": inp} for n, inp in FIXED_BUDGETED]
    cases += [{"name": f"random{i}", "input": _random_budgeted(rng)} for i in range(7)]
    for case in cases:
        case["expected"] = {"profit": budgeted_brute_force(normalize_budgeted(case["input"]))}
    return cases


def judge_budgeted(answer: dict, expected: dict) -> bool:
    return answer.get("certified") is True and answer["profit"] == expected["profit"]


# == emergence: what a construction does that no source does alone (directive section 20) ==========
# "If there is no precise answer, it may merely be integration." Each reduction states the simplest
# alternative in `baseline`; here that alternative runs. A construction qualifies only when, on the frozen
# cases, it is never worse than its baseline and strictly better on at least one, with its certificate
# checked in the problem's own terms on every case. A reduction without a runnable baseline, or whose
# baseline reaches the exact answer on every case, is integration, and Genesis refuses it.

@dataclass(frozen=True)
class Emergence:
    claim: str            # what the construction does that neither its engine nor its baseline does
    baseline: object      # the stated simplest alternative, executable: normalized problem -> answer
    agrees: object        # (baseline answer, expected) -> True when the baseline reaches the exact answer
    expect: object        # normalized problem -> the oracle's expected answer (brute force)
    traps: tuple = ()     # frozen (name, input) cases built to the baseline's stated weakness


def baseline_staffing(p: dict) -> dict:
    """Greedy assignment: each order in turn takes what its eligible workers have left."""
    left, staffed = dict(map(tuple, p["workers"])), 0
    for o, d in p["orders"]:
        for w in p["eligible"][o]:
            x = min(left[w], d)
            left[w], d, staffed = left[w] - x, d - x, staffed + x
    return {"staffed": staffed}


def baseline_matching(p: dict) -> dict:
    """Greedy matching: each right id takes its first free partner."""
    used = set()
    for r in p["right"]:
        free = [l for l in p["allowed"][r] if l not in used]
        used.update(free[:1])
    return {"size": len(used)}


def baseline_crash(p: dict) -> dict:
    """Trial and error: shorten the cheapest task left on a critical chain by one unit until the deadline holds."""
    spec = {t: (d, s, c) for t, d, s, c in p["tasks"]}
    durations, cost = {t: v[0] for t, v in spec.items()}, 0
    while True:
        length, chain = _longest(p, durations)
        if length <= p["deadline"]:
            return {"feasible": True, "cost": cost}
        shortenable = [t for t in chain if durations[t] > spec[t][1]]
        if not shortenable:
            return {"feasible": False, "cost": None}
        t = min(shortenable, key=lambda t: (spec[t][2], t))
        durations[t], cost = durations[t] - 1, cost + spec[t][2]


def baseline_selection(p: dict) -> dict:
    """Rank items by value and take each with its missing prerequisites when that alone pays."""
    value, needs, chosen = dict(map(tuple, p["items"])), _needs(p), set()
    for item, v in sorted(p["items"], key=lambda iv: (-iv[1], iv[0])):
        added = _down({item}, needs) - chosen
        if v > 0 and item not in chosen and sum(value[i] for i in added) > 0:
            chosen |= added
    return {"profit": sum(value[i] for i in chosen)}


def baseline_budgeted(p: dict) -> dict:
    """The uncapped best portfolio, then, while over the cap, drop the costliest cost and all that needs it, and any
    cost no kept offer still needs; never worse than taking nothing (the empty plan is always within the cap)."""
    value, needs, items = dict(map(tuple, p["items"])), _needs(p), [i for i, _ in p["items"]]
    best = set()
    for mask in range(1 << len(items)):
        S = {items[k] for k in range(len(items)) if mask >> k & 1}
        if _down(S, needs) == S and (sum(value[i] for i in S), -len(S)) > (sum(value[i] for i in best), -len(best)):
            best = S
    while _spend(value, best) > p["budget"]:
        cost = max((i for i in best if value[i] < 0), key=lambda i: (-value[i], i))
        best = {i for i in best if cost not in _down({i}, needs)}
        needed = _down({i for i in best if value[i] > 0}, needs)
        best = {i for i in best if value[i] > 0 or i in needed}
    return {"profit": max(0, sum(value[i] for i in best))}


def agrees_crash(answer: dict, expected: dict) -> bool:
    return answer["feasible"] == expected["feasible"] and (not expected["feasible"] or answer["cost"] == expected["cost"])


def expect_crash(p: dict) -> dict:
    best = crash_brute_force(p)
    return {"feasible": best is not None, "cost": best}


TRAP_STAFFING = (("first-come-takes-the-flexible-worker", {
    "workers": [{"id": "Ana", "capacity": 1, "skills": ["dock", "line"]}, {"id": "Ben", "capacity": 1, "skills": ["dock"]}],
    "orders": [{"id": "Dock", "demand": 1, "skill": "dock"}, {"id": "Line", "demand": 1, "skill": "line"}]}),)
TRAP_BUDGETED = (("costliest-cost-pays-most", {
    "items": [{"id": "Anchor", "value": 20}, {"id": "Plant", "value": -6}, {"id": "Small", "value": 3},
              {"id": "Kit", "value": -2}],
    "requires": [["Anchor", "Plant"], ["Small", "Kit"]], "budget": 6}),)
TRAP_CRASH = (("shared-predecessor", {
    "tasks": [{"id": "Site", "duration": 2, "min_duration": 1, "cost_per_unit": 3},
              {"id": "East", "duration": 2, "min_duration": 1, "cost_per_unit": 2},
              {"id": "West", "duration": 2, "min_duration": 1, "cost_per_unit": 2}],
    "precedences": [["Site", "East"], ["Site", "West"]], "deadline": 3}),)


def _source(fn) -> str:
    try:
        return inspect.getsource(fn)
    except (OSError, TypeError):
        return repr(fn)


def trap_cases(reduction) -> list[dict]:
    """The emergence spec's frozen trap cases, with their brute-force expected answers."""
    spec = reduction.emergence
    return [{"name": f"trap:{name}", "input": params, "expected": spec.expect(reduction.normalize(params))}
            for name, params in (spec.traps if spec else ())]


def emergence(reduction, cases: list, answers: list) -> dict:
    """Did the construction beat its own stated baseline on these frozen cases? (verdict EMERGENT or INTEGRATION)"""
    spec = reduction.emergence
    report = {"baseline": reduction.baseline, "cases": len(cases)}
    if spec is None:
        return {**report, "verdict": "INTEGRATION",
                "why": "no runnable baseline: what the construction adds over the simplest alternative is unmeasured"}
    report.update(claim=spec.claim, baseline_digest=hashlib.sha256("\n".join(
        [_source(spec.baseline), _source(spec.agrees), repr(spec.traps)]).encode()).hexdigest(),
        spec_digest=emergence_digest(reduction))
    if not str(spec.claim).strip():
        return {**report, "verdict": "INTEGRATION",
                "why": "the construction does not state what it does that no source does alone"}
    certified, matched, beaten, worse = 0, [], [], []
    for case, answer in zip(cases, answers):
        right = not isinstance(answer, Exception) and reduction.judge(answer, case["expected"])
        certified += right
        try:
            reached = bool(spec.agrees(spec.baseline(reduction.normalize(case["input"])), case["expected"]))
        except Exception as exc:                  # a broken baseline would make every construction look emergent
            return {**report, "verdict": "INTEGRATION",
                    "why": f"the baseline could not run on {case['name']}: {type(exc).__name__}: {str(exc)[:120]}"}
        if reached:
            matched.append(case["name"])
            if not right:
                worse.append(case["name"])
        elif right:
            beaten.append(case["name"])
    report.update(construction_certified=certified, baseline_matched=len(matched), beaten_on=beaten)
    if worse:
        return {**report, "verdict": "INTEGRATION", "baseline_better_on": worse,
                "why": "the baseline reaches the exact answer where the construction does not"}
    if certified < len(cases):
        return {**report, "verdict": "INTEGRATION", "why": "the construction is not certified exact on every case"}
    if not beaten:
        return {**report, "verdict": "INTEGRATION",
                "why": "the baseline reaches the exact answer on every frozen case: nothing is shown to emerge"}
    return {**report, "verdict": "EMERGENT"}


def emergence_digest(reduction) -> str | None:
    """Identity of the gate a construction must pass: its claim, baseline, agreement rule, oracle and traps. It is
    kept out of the capability id (a stricter gate must not rename a qualified construction), so a restore compares
    it with the qualification on record instead and re-gates on any difference."""
    spec = reduction.emergence
    if spec is None:
        return None
    return hashlib.sha256("\n".join([spec.claim, _source(spec.baseline), _source(spec.agrees), _source(spec.expect),
                                     repr(spec.traps)]).encode()).hexdigest()


def integration_refusal(report: dict | None, *, earlier: bool = False) -> str | None:
    """The record of a construction refused only by the gate: every case answered right, nothing shown to emerge.
    None when it failed its oracle (that is a failed qualification, whatever the gate says) or passed."""
    gate = (report or {}).get("emergence") or {}
    if report is not None and not report.get("failures") and gate.get("verdict") == "INTEGRATION":
        return ("failed the emergence gate" + (" earlier on this deficit (recorded; not re-run)" if earlier else "")
                + ", refused as integration: " + str(gate.get("why"))[:300])
    return None


def gate_current(qualification: dict | None, reduction) -> bool:
    """Was this construction qualified EMERGENT under the gate its reduction states now?"""
    gate = (qualification or {}).get("emergence") or {}
    return gate.get("verdict") == "EMERGENT" and gate.get("spec_digest") == emergence_digest(reduction) is not None


# == the reduction library ===================================================================

@dataclass(frozen=True)
class Reduction:
    reduction_id: str
    function: str              # what GREG constructs
    target: str                # what it reduces to (a catalogued engine, or another reduction)
    description: str
    inputs: dict
    normalize: object
    encode: object
    decode: object
    certify: object
    oracle: object
    judge: object
    baseline: str              # the simplest alternative, stated honestly
    card: dict                 # Mechanism Card (directive section 6 fields)
    direct: object = None      # answers that need no engine (proved from the problem alone)
    epistemic_classes: tuple = ("optimization",)   # the Competency Compiler's geometry vocabulary
    # rounds: encode(problem, history) asks the level below for a list of requests, round after round,
    # until it returns []; decode(problem, history) then answers. Allowed only at the head of a chain.
    rounds: bool = False
    emergence: Emergence | None = None   # the runnable baseline it must beat (section 20); None is integration


CARD_FIELDS = ("source", "source_version_and_license", "observed_behavior", "underlying_function",
               "state_and_transitions", "inputs_and_outputs", "resource_consumption", "feedback_loops",
               "selection_rules", "trust_and_authority_boundaries", "failure_behavior", "recovery_behavior",
               "evidence_and_uncertainties", "reusable_primitive", "candidate_transformation", "new_failure_risk",
               "intended_greg_capability", "independent_verifier", "integration_interface",
               "replacement_and_rollback",     # to here: the directive's Mechanism Card (section 6), field for field
               "incentives", "invariants")     # section 20: decompose the source into incentives and useful invariants
ROOT = Path(__file__).resolve().parents[1]
CHECK_REFERENCE = re.compile(r"(?P<file>[A-Za-z0-9_][A-Za-z0-9_./-]*\.py)::(?P<name>[A-Za-z_]\w*(?:::[A-Za-z_]\w*)?)")


def _refuses(check) -> bool:
    """Whether a definition can refuse: it asserts something that is not a constant, raises anything but a stub's
    NotImplementedError, or expects a raise (``pytest.raises``)."""
    for node in ast.walk(check):
        if isinstance(node, ast.Assert) and not isinstance(node.test, ast.Constant):
            return True
        if isinstance(node, ast.Raise):
            raised = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            if not (isinstance(raised, ast.Name) and raised.id == "NotImplementedError"):
                return True
        if isinstance(node, ast.Attribute) and node.attr == "raises":
            return True
    return False


def _never_judges(node) -> bool:
    """A test, or its class, marked to be skipped or to be allowed to fail."""
    return any(isinstance(n, ast.Attribute) and n.attr in ("skip", "xfail")
               for decorator in node.decorator_list for n in ast.walk(decorator))


def incentives_problem(value) -> str | None:
    """Who gains from what in the source mechanism, or "none, because ..." with the reason."""
    if not isinstance(value, str) or not value.strip():
        return "the card states no incentives (who gains from what), nor \"none, because ...\""
    if re.match(r"\s*(none|n/a|not applicable|unknown|tbd)\b", value, re.I) \
            and not re.match(r"\s*none, because\s+\S+\s+\S+", value, re.I):
        return "\"none\" needs its reason: \"none, because ...\""
    if len(re.findall(r"[^\W\d_]{2,}", value)) < 3:
        return "the incentives do not say who gains from what"
    return None


def check_problem(reference, root: Path = ROOT) -> str | None:
    """Does ``file.py::name`` (or ``file.py::Class::method``) name a check in this tree? The definition is found in
    the parsed source, never imported or run, and it must be able to refuse (:func:`_refuses`). Under ``tests/`` it must
    be a test pytest collects and does not skip."""
    found = CHECK_REFERENCE.fullmatch(reference) if isinstance(reference, str) else None
    if found is None or ".." in found["file"].split("/"):
        return f"{reference!r} is not a check inside this repository (file.py::function)"
    path = root / found["file"]
    if not path.is_file() or root.resolve() not in path.resolve().parents:
        return f"{reference}: no such file"
    try:
        scope = ast.parse(path.read_text(encoding="utf-8")).body
    except (SyntaxError, ValueError):
        return f"{reference}: the file does not parse"
    *owners, name = found["name"].split("::")
    is_test = found["file"].startswith("tests/") or path.name.startswith("test_")
    skipped = False
    for owner in owners:
        group = next((n for n in scope if isinstance(n, ast.ClassDef) and n.name == owner), None)
        skipped = group is not None and _never_judges(group)
        scope = group.body if group else []
    check = next((n for n in scope if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name), None)
    if check is None:
        return f"{reference}: no such function"
    if is_test and not (path.name.startswith("test_") and name.startswith("test")
                        and all(owner.startswith("Test") for owner in owners)):
        return f"{reference}: not a test pytest collects"
    if is_test and (skipped or _never_judges(check)):
        return f"{reference}: a skipped or expected-to-fail test enforces nothing"
    if not _refuses(check):
        return f"{reference}: refuses nothing, so it enforces nothing"
    return None


def invariants_problems(value, root: Path = ROOT) -> list[str]:
    """Each invariant is stated once and names the existing check that enforces it.

    An installation packaged without ``tests/`` (foundry/owned-source.json lists none) cannot resolve a test. There a
    test is read by its form only, and at least one invariant must name a check in the installed code itself. Where the
    directory exists, a test that is not in it is refused."""
    if not isinstance(value, list) or not value:
        return ["the card states no invariant"]
    problems, seen, resolved = [], set(), 0
    without_tests = not (root / "tests").is_dir()
    for row in value:
        if not isinstance(row, dict) or set(row) != {"invariant", "enforced_by"} \
                or not isinstance(row["invariant"], str) or not row["invariant"].strip():
            problems.append(f"an invariant must be a statement and the check that enforces it, not {row!r:.120}")
            continue
        stated = " ".join(row["invariant"].lower().split())
        if stated in seen:
            problems.append(f"the invariant is stated twice: {stated[:80]}")
        seen.add(stated)
        named = CHECK_REFERENCE.fullmatch(row["enforced_by"]) if isinstance(row["enforced_by"], str) else None
        if without_tests and named and row["enforced_by"].startswith("tests/") and ".." not in named["file"].split("/"):
            continue
        resolved += 1
        if problem := check_problem(row["enforced_by"], root):
            problems.append(problem)
    if not problems and not resolved:
        problems.append("no invariant names a check in the installed code, and this installation has no tests/")
    return problems


def card_problems(card, root: Path = ROOT) -> list[str]:
    """Why this Mechanism Card is refused; empty when it is complete and its invariants are enforced."""
    if not isinstance(card, dict):
        return ["there is no mechanism card"]
    problems = [f"the card has no {field}" for field in CARD_FIELDS[:-2] if not card.get(field)]
    incentives = incentives_problem(card.get("incentives"))
    return problems + ([incentives] if incentives else []) + invariants_problems(card.get("invariants"), root)


def path_card_problems(path, root: Path = ROOT) -> list[str]:
    """Every refused card on a reduction chain, not only its head's."""
    return [f"{r.reduction_id}: {problem}" for r in path for problem in card_problems(r.card, root)]

_SHARED = {
    "source_version_and_license": "published theorems (no software version); GREG's implementation is original code "
                                  "in this repository under its license; no third-party code copied",
    "state_and_transitions": "stateless per call: normalize -> encode -> engine -> decode -> certify; capability "
                             "lifecycle DISCOVERED -> VERIFIED -> ATTACHED | DETACHED | QUARANTINED on the journal",
    "feedback_loops": "a certificate failure in service is a capability fault; two in a row quarantine the "
                      "construction (and the engine when the engine faulted) and re-form the function",
    "selection_rules": "chosen only when no ATTACHED or VERIFIED implementation exists; ahead of the builder and "
                       "founder rungs; exactly one reduction per function, chains at most 3 deep, acyclic",
    "trust_and_authority_boundaries": "read-only; runs only while its pinned engine is ATTACHED; creates no "
                                      "authority; attached only by founder command or signed read-only auto_attach",
    "acquisition": "reasoned from published theorems; no binary or protected artifact inspected; REA not needed "
                   "because the mechanisms are public mathematics and the engines' source is installed",
}


def _card(*, source, observed, function, io, resources, failure, recovery, evidence, primitive, mutation, risk,
          capability, verifier, interface, rollback, incentives, invariants, classification="BUILDABLE"):
    card = {**_SHARED, "mode": "RECOMBINE", "classification": classification, "source": source,
            "observed_behavior": observed, "underlying_function": function, "inputs_and_outputs": io,
            "resource_consumption": resources, "failure_behavior": failure, "recovery_behavior": recovery,
            "evidence_and_uncertainties": evidence, "reusable_primitive": primitive,
            "candidate_transformation": mutation, "new_failure_risk": risk, "intended_greg_capability": capability,
            "independent_verifier": verifier, "integration_interface": interface,
            "replacement_and_rollback": rollback, "incentives": incentives, "invariants": invariants}
    assert set(CARD_FIELDS) <= set(card)
    return card


REDUCTIONS: dict[str, Reduction] = {r.function: r for r in (
    Reduction(
        "staffing-via-maxflow", "assignment.staffing", "graph.max_flow",
        "Assign workers with capacities and skills to orders with demands; the most units that can be staffed, "
        "and, when short, the exact orders and workers that make it impossible to do better",
        {"workers": "list", "orders": "list"}, normalize_staffing, encode_staffing, decode_staffing,
        certify_staffing, oracle_staffing, judge_staffing,
        "greedy assignment (not optimal in general, and gives no proof of a shortage)",
        _card(source=["Ford & Fulkerson, Canadian J. Math. 8:399-404 (1956)",
                      "P. Hall, J. London Math. Soc. 10:26-30 (1935)",
                      "McConnell et al., Certifying algorithms, Computer Science Review 5(2):119-161 (2011)"],
              observed="a maximum flow's residual graph leaves a source side whose cut arcs are saturated; any "
                       "flow value equals the cut capacity only at the optimum",
              function="max-flow/min-cut duality on a bipartite transportation network",
              io={"in": "workers[{id, capacity, skills}], orders[{id, demand, skill?, eligible?}]",
                  "out": "staffed, shortage, assignment[[worker, order, units]], bottleneck{orders, "
                         "eligible_workers, demand, capacity}"},
              resources="one engine call; network of workers + orders + 2 nodes and one arc per eligible pair; "
                        "certificate linear in pairs",
              failure="engine lies (refused by the max-flow certificate, then by the deficiency check); request "
                      "too large for int32 total capacity (refused before the engine)",
              recovery="engine quarantined and re-acquired from another package; construction re-formed over it",
              evidence="frozen brute-force oracle (subset formula, itself cross-checked against exhaustive "
                       "enumeration); 600 seeded cases each through NetworkX and SciPy with no mismatch",
              primitive="source -> worker (capacity) -> order (uncuttable) -> sink (demand)",
              mutation="certificate transport: the residual minimum cut becomes a deficiency set of orders and "
                       "the only workers who can serve them",
              risk="integer units only; a skill model richer than one skill per order needs a new reduction",
              capability="assignment.staffing: certified staffing with a named bottleneck",
              verifier="GREG deficiency-set check in exact integers + frozen brute-force oracle",
              interface="Genesis 'constructed' route; mission function assignment.staffing; template "
                        "constructed-question",
              incentives="none, because one asker states the problem and GREG alone answers and checks it; workers and "
                         "order owners do not act inside it. A misreported capacity or skill is not detected here",
              invariants=[{"invariant": "a plan is feasible, and called the best possible only when it meets the "
                                        "bound of the shortage it names",
                           "enforced_by": "greg/recombine.py::certify_staffing"},
                          {"invariant": "a false shortage is refused",
                           "enforced_by": "tests/unit/test_greg_recombine.py::"
                                          "test_the_deficiency_set_names_who_is_short_and_refutes_a_false_shortage"}],
              rollback="CAPABILITY_DETACH of the composed id; the engine and the history stay")),
    Reduction(
        "matching-via-staffing", "assignment.matching", "assignment.staffing",
        "Largest one-to-one matching between two sets under allowed pairs, with a Hall deficiency proving "
        "nothing larger exists",
        {"left": "list", "right": "list", "pairs": "list"}, normalize_matching, encode_matching, decode_matching,
        certify_matching, oracle_matching, judge_matching,
        "augmenting paths by hand (Hopcroft-Karp) would be a new solver to qualify; reusing staffing adds none",
        _card(source=["D. Koenig (1931) / E. Egervary (1931)", "P. Hall (1935)"],
              observed="with unit capacities and demands, staffing is matching and its deficiency set is a Hall "
                       "violator",
              function="Koenig-Hall duality between maximum matchings and deficiency sets",
              io={"in": "left[ids], right[ids], pairs[[left, right]]",
                  "out": "size, pairs, unmatched_right, deficiency{right, their_only_partners, deficit}"},
              resources="as staffing with unit numbers",
              failure="inherits staffing's; a non-allowed pair or a repeated vertex is refused by GREG's check",
              recovery="as staffing", evidence="frozen brute-force maximum matching; chain test through the real "
                                                 "engine",
              primitive="unit capacities and unit demands",
              mutation="reduction onto a constructed capability, not an engine: one reviewed function set, zero "
                       "new solvers",
              risk="depth: a fault in staffing's reduction affects matching too (both quarantine together)",
              capability="assignment.matching: certified matching with a Hall witness",
              verifier="Koenig-Hall size check in exact integers + frozen brute force",
              interface="Genesis 'constructed' route; mission function assignment.matching",
              incentives="none, because the pairs are allowed or not and carry no preference: neither side gains by "
                         "being matched to one partner over another, so there is nothing to bid or misreport for",
              invariants=[{"invariant": "no id is matched twice, and a matching is called maximum only when it "
                                        "meets the Koenig-Hall bound",
                           "enforced_by": "greg/recombine.py::certify_matching"},
                          {"invariant": "a matching that is not maximum is refused",
                           "enforced_by": "tests/unit/test_greg_recombine.py::"
                                          "test_the_matching_certificate_refuses_a_matching_that_is_not_maximum"}],
              rollback="CAPABILITY_DETACH; staffing and the engine stay")),
    Reduction(
        "crash-via-lp", "project.crash", "lp.optimize",
        "Cheapest way to finish a project by a deadline by shortening tasks within their limits, or a proof "
        "that no shortening can meet it",
        {"tasks": "list", "precedences": "list", "deadline": "int"}, normalize_crash, encode_crash, decode_crash,
        certify_crash, oracle_crash, judge_crash,
        "trial-and-error shortening of critical tasks by hand: neither cheapest nor proved",
        _card(source=["J.E. Kelley, Operations Research 9(3):296-320 (1961)",
                      "D.R. Fulkerson, Operations Research 9(2):167-178 (1961)"],
              observed="time-cost trade-off in start/finish variables is a difference-constraint system; with "
                       "integer data its vertices are integral",
              function="linear programming duality on a totally unimodular constraint system",
              io={"in": "tasks[{id, duration, min_duration, cost_per_unit}], precedences, deadline",
                  "out": "cost, schedule, shorten, critical_chain; or feasible=false with a chain"},
              resources="one engine call with 2 variables per task and 2 rows per task plus one per precedence; "
                        "none when infeasibility is proved directly",
              failure="engine returns a fractional or wrong vertex (refused); impossible deadline (proved by a "
                      "chain without the engine)",
              recovery="engine quarantined and re-acquired (HiGHS via SciPy, or GLOP via OR-Tools)",
              evidence="frozen brute force over integer shortenings; 416 seeded engine cases each on SciPy/HiGHS and "
                       "OR-Tools/GLOP and 184 proved without the engine, no mismatch",
              primitive="start/finish variables with duration bounds and precedence differences",
              mutation="infeasibility proved without the engine by a shortest-duration chain; feasibility and cost "
                       "re-checked in exact integers against the original project",
              risk="optimality rests on the LP certificate over GREG's own encoding; the encoding is trusted per "
                   "call because the frozen oracle qualified it (not re-proved per call)",
              capability="project.crash: certified cheapest on-time plan or certified impossibility",
              verifier="exact plan check + LP duality certificate on GREG's encoding + frozen brute force",
              interface="Genesis 'constructed' route; mission function project.crash",
              incentives="a contractor paid to shorten a task gains from an overstated crash cost or duration; the "
                         "method takes the stated costs as true and minimizes their sum, so it does not detect that",
              invariants=[{"invariant": "the plan keeps every duration bound, precedence and the deadline, and "
                                        "costs the certified optimum",
                           "enforced_by": "greg/recombine.py::certify_crash"},
                          {"invariant": "a deadline is called impossible only with a chain that exceeds it at "
                                        "its shortest durations",
                           "enforced_by": "tests/unit/test_greg_recombine.py::"
                                          "test_an_impossible_deadline_is_proved_without_any_engine"}],
              rollback="CAPABILITY_DETACH; the LP engine and the history stay"),
        direct=direct_crash),
    Reduction(
        "selection-via-maxflow", "selection.closure", "graph.max_flow",
        "Which projects, offers or investments to take when some require others first: the most profitable "
        "set that includes every prerequisite, with a funding proof that nothing earns more and why each "
        "profitable item left out does not pay for what it needs",
        {"items": "list", "requires": "list"}, normalize_selection, encode_selection, decode_selection,
        certify_selection, oracle_selection, judge_selection,
        "rank items by value and add prerequisites greedily (misses shared prerequisites; proves nothing)",
        _card(source=["J.-C. Picard, Maximal closure of a graph and applications to combinatorial problems, "
                      "Management Science 22(11):1268-1272 (1976)",
                      "J.M.W. Rhys, A selection problem of shared fixed costs and network flows, Management "
                      "Science 17(3):200-207 (1970)",
                      "M.L. Balinski, On a selection problem, Management Science 17(3):230-231 (1970)",
                      "Ford & Fulkerson, Canadian J. Math. 8:399-404 (1956)"],
              observed="with profits on source arcs, costs on sink arcs and uncuttable requirement arcs, the "
                       "source side of a minimum cut is a best closed set; its profit is total profit minus the "
                       "cut",
              function="maximum-weight closure via max-flow/min-cut duality",
              io={"in": "items[{id, value (negative = cost)}], requires[[item, prerequisite]]",
                  "out": "chosen, profit, cost_taken, left_out_profitable, why_left_out{item: [[to, amount]]}, "
                         "funding[[from, to, amount]]"},
              resources="one engine call over items + 2 nodes and one arc per requirement (none when nothing is "
                        "profitable); certificate linear in arcs",
              failure="engine lies (refused by the max-flow certificate, then by GREG's closure, funding and "
                      "duality checks); request beyond int32 total capacity refused before the engine",
              recovery="as staffing: engine quarantined and re-acquired, construction re-formed over it",
              evidence="frozen brute force over every closed subset; shared-prerequisite, cycle and chain cases",
              primitive="profit source arcs, cost sink arcs, uncuttable requirement arcs (Picard network)",
              mutation="certificate transport: the engine's flow becomes funding a person can read (Offer2's value "
                       "would all go to the Audit it needs, so it is left out) and is re-proved as a weak-duality "
                       "bound over every closed set",
              risk="integer values only; probabilistic or time-dependent value needs a different model; the "
                   "answer is a decision aid, not a commitment to spend",
              capability="selection.closure: certified best project/offer portfolio under prerequisites",
              verifier="GREG closure + funding-flow + duality check in exact integers; frozen brute force",
              interface="Genesis 'constructed' route; mission function selection.closure; template "
                        "constructed-question",
              incentives="a project's sponsor gains from an overstated value or an unstated prerequisite; the method "
                         "takes both as stated, so it does not detect that",
              invariants=[{"invariant": "nothing is chosen without what it requires, and its profit meets the "
                                        "bound on every closed set",
                           "enforced_by": "greg/recombine.py::certify_selection"},
                          {"invariant": "a shared prerequisite is paid for once and a wrong portfolio is refused",
                           "enforced_by": "tests/unit/test_greg_recombine.py::"
                                          "test_the_selection_certificate_proves_a_shared_prerequisite_"
                                           "and_refutes_wrong_portfolios"}],
              rollback="CAPABILITY_DETACH of the composed id; the engine and the history stay"),
        direct=direct_selection),
)}

REDUCTIONS["selection.budgeted"] = Reduction(
    "budgeted-selection-via-closure", "selection.budgeted", "selection.closure",
    "Which projects or offers to take when some require others first and the money spent on costs may not "
    "exceed a budget: the most profitable plan within the cap, with a proof tree that no plan within it earns "
    "more",
    {"items": "list", "requires": "list", "budget": "int"}, normalize_budgeted, encode_budgeted, decode_budgeted,
    certify_budgeted, oracle_budgeted, judge_budgeted,
    "the uncapped best portfolio, then drop costs until it fits (misses cheaper combinations; proves nothing)",
    _card(source=["J.-C. Picard, Maximal closure of a graph and applications to combinatorial problems, "
                  "Management Science 22(11):1268-1272 (1976)",
                  "A.H. Land & A.G. Doig, An automatic method of solving discrete programming problems, "
                  "Econometrica 28(3):497-520 (1960)",
                  "D.S. Johnson & K.A. Niemi, On knapsacks, partitions, and a new dynamic programming technique "
                  "for trees, Mathematics of Operations Research 8(1):1-14 (1983)"],
          observed="a spending cap turns maximum-weight closure into a precedence-constrained knapsack (NP-hard); "
                   "the uncapped best closure of any branch still bounds every capped plan in it",
          function="branch-and-bound on the costs with maximum-weight-closure relaxations",
          io={"in": "items[{id, value (negative = cost)}], requires[[item, prerequisite]], budget",
              "out": "chosen, profit, spend, unspent, left_out_profitable, why_left_out{item: [costs it needs]}, "
                     "proof_nodes, tree"},
          resources="one closure problem per search node, asked in breadth-first rounds (each round one isolated "
                    f"engine batch); at most {MAX_PROOF_NODES} nodes, else the request is refused",
          failure="a node answer that fails its funding certificate refuses the whole answer; a portfolio whose "
                  "proof would exceed the node cap is refused before any claim",
          recovery="as selection.closure: the engine is quarantined and re-acquired, the constructions re-formed",
          evidence="frozen brute force over every closed subset within budget; shared-platform, cap-flips-choice, "
                   "zero-budget and non-binding cases",
          primitive="Picard closure as a relaxation; branching on a cost taken or not taken",
          mutation="the search tree becomes the certificate: every leaf carries its own re-provable funding flow, "
                   "and GREG re-checks the partition and every bound from the original items",
          risk="worst-case exponential in the number of costs (capped and refused, never truncated silently); "
               "integer values only",
          capability="selection.budgeted: certified best portfolio under prerequisites and a spending cap",
          verifier="GREG partition + per-node funding certificates + budget and closure checks in exact integers; "
                   "frozen brute force",
          interface="Genesis 'constructed' route (chain: budgeted -> selection.closure -> graph.max_flow); template "
                    "portfolio-in-words with 'Spend at most N.'",
          incentives="a sponsor competing for one budget gains from an overstated value or an understated cost; the "
                     "method takes both as stated, so it does not detect that",
          invariants=[{"invariant": "the plan stays within the budget, takes what it requires, and every other "
                                    "plan is closed by a re-checked fact",
                       "enforced_by": "greg/recombine.py::certify_budgeted"},
                      {"invariant": "an overspending, unclosed or unproved plan is refused",
                       "enforced_by": "tests/unit/test_greg_budgeted_selection.py::"
                                      "test_the_certificate_refutes_overspending_unclosed_and_unproved_plans"}],
          rollback="CAPABILITY_DETACH of the composed id; selection.closure and the engine stay"),
    rounds=True)


def agrees_staffing(answer: dict, expected: dict) -> bool:
    return answer["staffed"] == expected["staffed"]


def agrees_matching(answer: dict, expected: dict) -> bool:
    return answer["size"] == expected["size"]


def agrees_profit(answer: dict, expected: dict) -> bool:
    return answer["profit"] == expected["profit"]


def expect_staffing(p: dict) -> dict:
    return {"staffed": staffing_brute_force(p)}


def expect_matching(p: dict) -> dict:
    return {"size": matching_brute_force(p)}


def expect_selection(p: dict) -> dict:
    return {"profit": selection_brute_force(p)}


def expect_budgeted(p: dict) -> dict:
    return {"profit": budgeted_brute_force(p)}


EMERGENCE = {
    "assignment.staffing": Emergence(
        "the most units any assignment can staff and, when short, the exact orders and the only workers who can "
        "serve them, checked from the original problem; the max-flow engine answers flows on a network, not "
        "staffing, and greedy assignment misses the optimum and proves nothing",
        baseline_staffing, agrees_staffing, expect_staffing, TRAP_STAFFING),
    "assignment.matching": Emergence(
        "a maximum matching with a Koenig-Hall deficiency checked from the original pairs, through the qualified "
        "staffing construction and no new solver; greedy matching stops at a maximal matching and proves nothing",
        baseline_matching, agrees_matching, expect_matching),
    "project.crash": Emergence(
        "the cheapest shortening that meets the deadline, or a chain proving none exists, checked in the "
        "project's own terms; the LP engine answers a linear program, not a schedule, and trial and error "
        "shortens two branches where shortening their shared predecessor is cheaper, and proves nothing",
        baseline_crash, agrees_crash, expect_crash, TRAP_CRASH),
    "selection.closure": Emergence(
        "the most profitable closed set with a funding flow proving that no closed set earns more; ranking by "
        "value misses an offer that pays only with a prerequisite shared by others, and proves nothing",
        baseline_selection, agrees_profit, expect_selection),
    "selection.budgeted": Emergence(
        "the most profitable plan within the cap with a search tree whose every bound is re-proved; dropping "
        "the costliest cost from the uncapped best throws away the offer that pays most when a cheaper "
        "combination elsewhere is what must go, and proves nothing",
        baseline_budgeted, agrees_profit, expect_budgeted, TRAP_BUDGETED),
}
REDUCTIONS["assignment.matching"] = replace(
    REDUCTIONS["assignment.matching"],
    baseline="greedy matching (maximal, not maximum, and proves nothing); augmenting paths by hand (Hopcroft-Karp) "
             "would be exact but a new solver to qualify; reusing staffing adds none")
for _function, _reduction in list(REDUCTIONS.items()):      # in place: the library object stays the same
    REDUCTIONS[_function] = replace(_reduction, emergence=EMERGENCE.get(_function))


def source_digest(reduction: Reduction) -> str:
    """Content identity of a reduction's executable parts; a change is a different implementation."""
    parts = [reduction.reduction_id, reduction.function, reduction.target]
    for fn in (reduction.normalize, reduction.encode, reduction.decode, reduction.certify, reduction.oracle,
               reduction.judge, reduction.direct):
        parts.append(inspect.getsource(fn) if fn is not None else "-")
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def chain_digest(path) -> str:
    return hashlib.sha256("|".join(source_digest(r) for r in path).encode()).hexdigest()


def chain(function: str, catalog: dict, reductions: dict | None = None):
    """Reductions from ``function`` to a catalogued package engine, or None. Depth-bounded, acyclic."""
    reductions = REDUCTIONS if reductions is None else reductions
    path, seen, current = [], set(), function
    while current in reductions:
        if current in seen or len(path) >= MAX_DEPTH:
            return None
        seen.add(current)
        path.append(reductions[current])
        current = reductions[current].target
    if not path or catalog.get(current, {}).get("kind") != "package":
        return None
    if any(r.rounds for r in path[1:]):          # only a chain's head may search in rounds
        return None
    return path, current


def fits(data: dict, reductions: dict | None = None) -> list[Reduction]:
    """Reductions whose declared inputs a request carries, most specific first.

    How the Mind recognizes a problem shape it can have constructed: the Competency Compiler names
    such a function in its CapabilityDeficit instead of an unbuildable geometry label."""
    reductions = REDUCTIONS if reductions is None else reductions
    keys = set(data) if isinstance(data, dict) else set()
    return sorted((r for r in reductions.values() if set(r.inputs) <= keys),
                  key=lambda r: (-len(r.inputs), r.function))


def library(query: str = "", reductions: dict | None = None) -> list[dict]:
    """Searchable index of reduction cards, deduplicated by content digest."""
    reductions = REDUCTIONS if reductions is None else reductions
    rows, seen = [], set()
    words = [w for w in query.lower().split() if w]
    for r in reductions.values():
        digest = source_digest(r)
        if digest in seen:
            continue
        seen.add(digest)
        text = " ".join([r.function, r.target, r.description, r.baseline, str(r.card)]).lower()
        if all(w in text for w in words):
            rows.append({"reduction_id": r.reduction_id, "function": r.function, "target": r.target,
                         "description": r.description, "baseline": r.baseline, "source_digest": digest,
                         "card": r.card})
    return rows


# == the composed adapter and its qualification ==============================================

def _engine_fault(engine_id: str, exc: CapabilityError) -> CapabilityError:
    if str(exc).startswith("capability refused:"):
        return CapabilityError(f"capability refused: composed engine {engine_id} faulted: {str(exc)[20:220]}",
                               failure_class=getattr(exc, "failure_class", None))
    return exc


def composed_adapter(path, registry):
    """Run a reduction chain over the engine pinned in the manifest; every level re-certifies.

    ``adapter.batch`` answers many requests with one isolated engine run when the engine's
    adapter offers ``batch`` (installed packages do), else one call each. The single-call
    adapter is the same code path with a batch of one."""

    def batch(params_list, ctx: InvocationContext) -> list:
        prov = ctx.manifest.provenance
        if chain_digest(path) != prov["chain_digest"]:
            raise CapabilityError("capability refused: composed capability's reduction code changed since "
                                  "qualification; quarantine required")
        if path[0].rounds:
            return in_rounds(params_list, ctx, prov)
        return run(path, params_list, ctx, prov)

    def in_rounds(params_list, ctx, prov) -> list:
        """A head that asks the chain below for several rounds of answers (each round one isolated
        engine batch for every request still searching); its own certificate closes the result."""
        head, below = path[0], path[1:]
        states = []
        for params in params_list:
            try:
                problem = head.normalize(params)
                shortcut = head.direct(problem) if head.direct else None
                states.append([problem, [], shortcut, None])
            except CapabilityError as exc:
                states.append(exc)
        for _ in range(MAX_ROUNDS):
            asks = []
            for k, st in enumerate(states):
                if isinstance(st, Exception) or st[2] is not None or st[3] == "done":
                    continue
                try:
                    requests = head.encode(st[0], st[1])
                except CapabilityError as exc:
                    states[k] = exc
                    continue
                if not requests:
                    st[3] = "done"
                asks += [(k, r) for r in requests]
            if not asks:
                break
            answers = run(below, [r for _, r in asks], ctx, prov)
            for (k, request), answer in zip(asks, answers):
                if isinstance(states[k], Exception):
                    continue
                if isinstance(answer, Exception):
                    states[k] = answer
                    continue
                states[k][1].append((request, answer))
        out = []
        for st in states:
            if isinstance(st, Exception):
                out.append(st)
                continue
            problem, history, shortcut, done = st
            try:
                if shortcut is None and done != "done":
                    raise ReductionError(f"the search did not finish within {MAX_ROUNDS} rounds")
                answer = head.certify(problem, shortcut if shortcut is not None else head.decode(problem, history))
            except ReductionError as exc:
                out.append(CapabilityError(f"capability refused: composed capability failed its certificate: "
                                           f"{exc}"))
                continue
            engines = sorted({a.get("engine") for _, a in history} - {None, "none needed"})
            out.append({**answer, "composed_of": [r.reduction_id for r in path],
                        "engine": ", ".join(engines) or "none needed", "subproblems_answered": len(history),
                        "authority_created": False})
        return out

    def run(path, params_list, ctx, prov) -> list:
        descended = []
        for params in params_list:                      # descend: request errors stay per request
            levels, current, shortcut = [], params, None
            try:
                for r in path:
                    problem = r.normalize(current)
                    levels.append((r, problem))
                    shortcut = r.direct(problem) if r.direct else None
                    if shortcut is not None:
                        break
                    current = r.encode(problem)
                descended.append((levels, current, shortcut))
            except CapabilityError as exc:
                descended.append(exc)
        pending = [i for i, d in enumerate(descended) if not isinstance(d, Exception) and d[2] is None]
        engine_answers = {}
        if pending:
            engine_id = prov["target_capability_id"]
            ok, why = registry.usable(engine_id)
            if not ok:
                raise CapabilityError(f"capability refused: composed capability's engine {engine_id} is not "
                                      f"usable ({why})")
            engine, engine_ctx = registry.adapters[engine_id], replace(ctx, manifest=registry.manifests[engine_id])
            requests = [descended[i][1] for i in pending]
            if hasattr(engine, "batch"):
                try:
                    results = engine.batch(requests, engine_ctx)
                except CapabilityError as exc:
                    raise _engine_fault(engine_id, exc) from exc
            else:
                results = []
                for request in requests:
                    try:
                        results.append(engine(request, engine_ctx))
                    except CapabilityError as exc:
                        results.append(exc)
            for i, result in zip(pending, results):
                engine_answers[i] = _engine_fault(engine_id, result) if isinstance(result, CapabilityError) \
                    else result
        out = []
        for i, d in enumerate(descended):               # ascend: every level re-certifies
            if isinstance(d, Exception):
                out.append(d)
                continue
            levels, _, shortcut = d
            try:
                if shortcut is None:
                    answer = engine_answers[i]
                    if isinstance(answer, Exception):
                        out.append(answer)
                        continue
                    engine_label = answer.get("engine")
                    r, problem = levels[-1]
                    answer = r.certify(problem, r.decode(problem, answer))
                else:
                    engine_label = None
                    r, problem = levels[-1]
                    answer = r.certify(problem, shortcut)
                for r, problem in reversed(levels[:-1]):
                    answer = r.certify(problem, r.decode(problem, answer))
            except ReductionError as exc:
                out.append(CapabilityError(f"capability refused: composed capability failed its certificate: "
                                           f"{exc}"))
                continue
            out.append({**answer, "composed_of": [r.reduction_id for r in path],
                        "engine": engine_label or "none needed", "authority_created": False})
        return out

    def adapter(params, ctx: InvocationContext):
        [answer] = batch([params], ctx)
        if isinstance(answer, Exception):
            raise answer
        return answer

    adapter.batch = batch
    return adapter


def qualify(path, adapter, manifest, seed: int) -> tuple[bool, dict]:
    """The constructed function's own frozen brute-force oracle and its baseline's traps, run through the real
    engine in one batch; it qualifies only when every case is certified exact and it beats its baseline. A reduction
    whose mechanism card is refused (:func:`card_problems`) does not reach the oracle. Genesis asks that
    first and records no qualification for it, so a corrected card is judged on the next pass."""
    head = path[0]
    if refused := path_card_problems(path):
        return False, {"cases": 0, "failures": [], "card_problems": refused, "chain": [r.reduction_id for r in path]}
    traps = trap_cases(head)
    cases = head.oracle(seed) + traps
    report = {"cases": len(cases), "traps": len(traps), "failures": [],
              "oracle": f"brute force for {head.function} (GREG)",
              "through": "the attached engine, exactly as in service (one isolated batch)",
              "chain": [r.reduction_id for r in path]}
    with tempfile.TemporaryDirectory(prefix="greg-recombine-") as tmp:
        ctx = InvocationContext(workspace=Path(tmp), read_roots=(Path(tmp),), secrets=None, manifest=manifest)
        try:
            answers = adapter.batch([case["input"] for case in cases], ctx)
        except CapabilityError as exc:
            answers = [exc] * len(cases)
    outage = next((a for a in answers if isinstance(a, CapabilityError) and a.failure_class == "transient"), None)
    if outage is not None:
        raise outage                              # the host could not run the engine: no result either way
    engine_calls = 0
    for case, answer in zip(cases, answers):
        if isinstance(answer, Exception):
            report["failures"].append({"case": case["name"], "error": str(answer)[:200]})
            continue
        engine_calls += answer.get("engine") != "none needed"
        if not head.judge(answer, case["expected"]):
            report["failures"].append({"case": case["name"], "expected": str(case["expected"])[:120]})
    report["engine_calls"] = engine_calls
    report["emergence"] = emergence(head, cases, answers)
    return not report["failures"] and report["emergence"]["verdict"] == "EMERGENT", report
