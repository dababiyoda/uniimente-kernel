"""Layer 4: which nodes belong with this one? A local cluster around one or a few seeds, by graph diffusion.

``diffuse_local_cluster`` (operation ``local_cluster_diffusion``), coverage item ``L4.now.graph_diffusion``.

This first commit holds only the declared benchmark (problems, truth, score, subregions), written before any method
was run on it. The full declaration is in the claim's pre-registration (#96 comment 8012838137).
"""
from __future__ import annotations

import math
import random

from .contract import GenomeError

LC_MAX_LINKS = 10_000                    # the request limit: greg.cognition.contracts.strict_data, one list
LC_NAME_MAX = 64
LC_WRONG_F1 = 0.5                        # declared before any result: a lower F1 is a wrong answer


# ------------------------------------------------------------------ request
def _links(data):
    """(nodes sorted, {u: {v: weight}}, seeds sorted). Repeated links add up; self-links are refused."""
    if not isinstance(data, dict):
        raise GenomeError("data must be a JSON object")
    rows, seeds = data.get("affinity_links"), data.get("seed_nodes")
    if not isinstance(rows, list) or not 1 <= len(rows) <= LC_MAX_LINKS:
        raise GenomeError(f"affinity_links: a list of 1-{LC_MAX_LINKS} [node, node, weight] links")
    adj: dict = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 3:
            raise GenomeError("each link is [node, node, weight]")
        u, v, w = row
        if type(u) is not str or type(v) is not str or not u or not v or len(u) > LC_NAME_MAX or len(v) > LC_NAME_MAX:
            raise GenomeError(f"node names are strings of 1-{LC_NAME_MAX} characters")
        if u == v:
            raise GenomeError(f"{u!r} is linked to itself")
        if type(w) not in (int, float) or not 1e-6 <= w <= 1e6:
            raise GenomeError("a link weight is a number between 1e-6 and 1e6")
        a = adj.setdefault(u, {})
        a[v] = a.get(v, 0.0) + w
        b = adj.setdefault(v, {})
        b[u] = b.get(u, 0.0) + w
    if (not isinstance(seeds, list) or not 1 <= len(seeds) <= 20 or any(type(s) is not str for s in seeds)
            or len(set(seeds)) != len(seeds)):
        raise GenomeError("seed_nodes: 1-20 different node names")
    absent = [s for s in seeds if s not in adj]
    if absent:
        raise GenomeError(f"seed node {absent[0]!r} has no link")
    return adj, sorted(seeds)


# ------------------------------------------------------------------ benchmark, declared before any method was run
LC_REGIMES = ("clear", "blurred", "unequal", "hub", "no_group", "weighted", "disconnected", "few_seeds")
LC_MIXING = {"clear": (0.10, 0.25), "blurred": (0.35, 0.48), "unequal": (0.15, 0.35), "hub": (0.15, 0.30),
             "no_group": (0.15, 0.30), "weighted": (0.40, 0.55), "disconnected": (0.10, 0.30),
             "few_seeds": (0.20, 0.40)}


def _group_sizes(r, regime, nodes):
    sizes = []
    while sum(sizes) < nodes:
        sizes.append(int(round(math.exp(r.uniform(math.log(8), math.log(300))))) if regime == "unequal"
                     else r.randint(15, 60))
    return sizes


def lc_instance(seed):
    """Planted groups in a larger graph with heavy-tailed degrees. The truth is the seed's hidden group."""
    r = random.Random(f"genome:diffuse_local_cluster:{seed}")
    regime = LC_REGIMES[seed % len(LC_REGIMES)]
    nodes, mean_degree = r.randint(600, 1400), r.uniform(7.0, 11.0)
    mixing = r.uniform(*LC_MIXING[regime])
    loose = int(nodes * r.uniform(0.30, 0.45)) if regime == "no_group" else 0
    sizes = _group_sizes(r, regime, nodes - loose)
    group_of = [g for g, size in enumerate(sizes) for _ in range(size)] + [None] * loose
    n = len(group_of)
    if regime == "disconnected":                       # consecutive groups share a component
        left, part, component = 0, -1, []
        for _ in sizes:
            if left == 0:
                part, left = part + 1, r.randint(1, 6)
            component.append(part)
            left -= 1
    else:
        component = [0] * len(sizes)
    pull = [min(r.paretovariate(2.5), 6.0) for _ in range(n)]
    scale = mean_degree * n / sum(pull)
    degree = [p * scale for p in pull]
    links: dict = {}

    def weigh(inside):
        if regime != "weighted":
            return 1
        return round(r.lognormvariate(math.log(3.0) if inside else 0.0, 0.4), 3)
    members = [[] for _ in sizes]
    for v, g in enumerate(group_of):
        if g is not None:
            members[g].append(v)
    for group in members:                              # links inside each group
        inner = [(1 - mixing) * degree[v] for v in group]
        total = sum(inner)
        for i, a in enumerate(group):
            for j in range(i + 1, len(group)):
                if r.random() < inner[i] * inner[j] / total:
                    links[(a, group[j])] = weigh(True)
    outer = [degree[v] * (mixing if group_of[v] is not None else 1.0) for v in range(n)]
    pools: dict = {}
    for v in range(n):
        pools.setdefault(0 if group_of[v] is None else component[group_of[v]], []).append(v)
    for pool in pools.values():                        # links between groups, inside one component
        if len({group_of[v] for v in pool}) < 2 and group_of[pool[0]] is not None:
            continue
        weights = [outer[v] for v in pool]
        for _ in range(int(round(sum(weights) / 2))):
            for _ in range(50):
                a, b = r.choices(pool, weights, k=2)
                same = a == b or (group_of[a] is not None and group_of[a] == group_of[b])
                if not same and (a, b) not in links and (b, a) not in links:
                    links[(a, b)] = weigh(False)
                    break
    linked = sorted({v for pair in links for v in pair})
    if regime == "no_group":
        chosen = [r.choice([v for v in linked if group_of[v] is None])]
    else:
        inside = [v for v in linked if group_of[v] is not None]
        g = r.randrange(len(sizes)) if regime == "unequal" else group_of[r.choice(inside)]
        candidates = [v for v in inside if group_of[v] == g]
        chosen = r.sample(candidates, r.randint(2, 3) if regime == "few_seeds" else 1)
    if regime == "hub":
        for h in range(r.randint(3, 6)):               # groupless nodes with very many links
            hub = n + h
            group_of.append(None)
            for v in r.sample(range(n), r.randint(80, 200)):
                links[(hub, v)] = 1
        for h in r.sample(range(n, len(group_of)), r.randint(1, 2)):
            links[(h, chosen[0])] = 1
        linked = sorted({v for pair in links for v in pair})
    order = list(range(len(group_of)))
    r.shuffle(order)
    name = [f"n{order[v]:04d}" for v in range(len(group_of))]
    rows = [[name[a], name[b], w] if r.random() < 0.5 else [name[b], name[a], w] for (a, b), w in links.items()]
    r.shuffle(rows)
    if len(rows) > LC_MAX_LINKS:
        raise GenomeError(f"instance {seed} has {len(rows)} links")
    home = group_of[chosen[0]]
    group = None if home is None else sorted(name[v] for v in linked if group_of[v] == home)
    return ({"affinity_links": rows, "seed_nodes": sorted(name[v] for v in chosen)},
            {"group": group, "regime": regime, "nodes": len(linked), "mixing": round(mixing, 4)})


def lc_score(data, truth, output):
    """F1 against the planted group; below 0.5 it is wrong and scores F1 - 1. No output means "no group"."""
    group = truth["group"]
    if output is None:
        return {"quality": 1.0, "category": "correct"} if group is None else {"quality": 0.0, "category": "abstain"}
    members = output.get("members") if isinstance(output, dict) else None
    if (not isinstance(members, list) or not members or any(type(v) is not str for v in members)
            or len(set(members)) != len(members) or group is None):
        return {"quality": -1.0, "category": "wrong"}
    f1 = 2 * len(set(members) & set(group)) / (len(members) + len(group))
    if f1 < LC_WRONG_F1:
        return {"quality": f1 - 1.0, "category": "wrong"}
    return {"quality": f1, "category": "correct"}


def lc_subregion(data):
    """What the request itself shows: more than one piece, unequal weights, several seeds or none of these."""
    adj, seeds = _links(data)
    start = next(iter(adj))
    seen, stack = {start}, [start]
    while stack:
        for v in adj[stack.pop()]:
            if v not in seen:
                seen.add(v)
                stack.append(v)
    if len(seen) < len(adj):
        return "several_pieces"
    if len({row[2] for row in data["affinity_links"]}) > 1:
        return "weighted"
    return "several_seeds" if len(seeds) > 1 else "one_seed"


INTELLIGENCES: list = []
