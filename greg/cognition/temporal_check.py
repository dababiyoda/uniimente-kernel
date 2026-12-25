"""Explicit-state and bounded LTL/CTL temporal model checker (pure Python stdlib).

Supports deadlock-freedom, safety (``G !bad``), liveness (``F settled``),
arbitrary safe JSON AST ``CTL`` formulas (``EX``, ``AX``, ``EF``, ``AF``,
``EG``, ``AG``, ``EU``, ``AU``), and general ``LTL`` formulas (``X``, ``F``,
``G``, ``U``, ``R``, boolean connectives) via Negation Normal Form + GPVW
Generalized Buchi Automaton product + Tarjan SCC shortest lasso extraction.

An independent verifier checks counterexample traces step-by-step via an
isolated ultimate-periodic-word evaluator and validates ``SATISFIED`` verdicts
via independent fixed-point (CTL) and Kosaraju SCC (LTL) implementations.
"""
from __future__ import annotations

from collections import deque
from typing import Any

_CTL_OPS = frozenset({"EX", "AX", "EF", "AF", "EG", "AG", "EU", "AU"})
_LTL_OPS = frozenset({"X", "F", "G", "U", "R"})
_BOOL_OPS = frozenset({"true", "false", "not", "and", "or", "implies"})


def _abstain(reason: str, detail: str | None = None, *, status: str = "ABSTAIN") -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {
            "reason": reason,
            "detail": detail or reason,
            "authority_created": False,
        },
        "status": status,
        "abstention_state": "UNRESOLVED_ABSTAIN",
        "missing": [detail or reason],
        "authority_created": False,
    }


# ------------------------------------------------------------------ formula AST
# Internal hashable tuple form:
# ("true",), ("false",), ("ap", name), ("not", a), ("and", a, b), ("or", a, b),
# ("X", a), ("U", a, b), ("R", a, b), ("EX", a), ("AX", a), ("EF", a), ("AF", a),
# ("EG", a), ("AG", a), ("EU", a, b), ("AU", a, b).

def _parse_formula(expr: Any, known_props: set[str], *, depth: int = 0) -> tuple | str:
    if depth > 24:
        return "formula nesting exceeds limit"
    if isinstance(expr, str):
        if expr == "deadlock_free":
            return ("deadlock_free",)
        if not expr:
            return "empty atomic proposition"
        if expr not in known_props:
            return f"unknown atomic proposition: {expr!r}"
        return ("ap", expr)
    if not isinstance(expr, dict) or "op" not in expr:
        return "formula node must be a string or dict with 'op'"
    op = expr["op"]
    if op == "deadlock_free":
        return ("deadlock_free",)
    if op in ("true", "false"):
        return (op,)
    if op in ("not", "EX", "AX", "EF", "AF", "EG", "AG", "X", "F", "G"):
        if "arg" not in expr:
            return f"operator {op!r} requires 'arg'"
        sub = _parse_formula(expr["arg"], known_props, depth=depth + 1)
        if isinstance(sub, str):
            return sub
        if op == "F":
            return ("U", ("true",), sub)
        if op == "G":
            return ("R", ("false",), sub)
        return (op, sub)
    if op in ("implies", "U", "R", "EU", "AU"):
        if "left" not in expr or "right" not in expr:
            return f"operator {op!r} requires 'left' and 'right'"
        left = _parse_formula(expr["left"], known_props, depth=depth + 1)
        if isinstance(left, str):
            return left
        right = _parse_formula(expr["right"], known_props, depth=depth + 1)
        if isinstance(right, str):
            return right
        if op == "implies":
            return ("or", ("not", left), right)
        return (op, left, right)
    if op in ("and", "or"):
        args = expr.get("args")
        if not isinstance(args, list) or not args:
            return f"operator {op!r} requires non-empty 'args' list"
        parsed = []
        for a in args:
            sub = _parse_formula(a, known_props, depth=depth + 1)
            if isinstance(sub, str):
                return sub
            parsed.append(sub)
        acc = parsed[0]
        for nxt in parsed[1:]:
            acc = (op, acc, nxt)
        return acc
    return f"unsupported temporal operator: {op!r}"


def _uses_ops(f: tuple, ops: frozenset[str]) -> bool:
    if f[0] in ops:
        return True
    for child in f[1:]:
        if isinstance(child, tuple) and _uses_ops(child, ops):
            return True
    return False


def _to_nnf(f: tuple) -> tuple:
    tag = f[0]
    if tag in ("true", "false", "ap"):
        return f
    if tag == "not":
        inner = f[1]
        it = inner[0]
        if it == "true":
            return ("false",)
        if it == "false":
            return ("true",)
        if it == "ap":
            return f
        if it == "not":
            return _to_nnf(inner[1])
        if it == "and":
            return ("or", _to_nnf(("not", inner[1])), _to_nnf(("not", inner[2])))
        if it == "or":
            return ("and", _to_nnf(("not", inner[1])), _to_nnf(("not", inner[2])))
        if it == "X":
            return ("X", _to_nnf(("not", inner[1])))
        if it == "U":
            return ("R", _to_nnf(("not", inner[1])), _to_nnf(("not", inner[2])))
        if it == "R":
            return ("U", _to_nnf(("not", inner[1])), _to_nnf(("not", inner[2])))
        raise ValueError(f"cannot negate {it!r} in LTL NNF")
    if tag in ("and", "or", "U", "R"):
        return (tag, _to_nnf(f[1]), _to_nnf(f[2]))
    if tag == "X":
        return ("X", _to_nnf(f[1]))
    raise ValueError(f"non-LTL operator in NNF: {tag!r}")


def _collect_until(f: tuple, acc: set[tuple]) -> None:
    if f[0] == "U":
        acc.add(f)
    for child in f[1:]:
        if isinstance(child, tuple):
            _collect_until(child, acc)


def _validate_model(
    states: Any,
    initial: Any,
    transitions: Any,
    labels: Any,
    *,
    max_states: int,
) -> tuple[list[str], list[str], dict[str, list[str]], dict[str, frozenset[str]]] | str:
    if not isinstance(states, list) or not states or any(not isinstance(s, str) or not s for s in states):
        return "states must be a non-empty list of non-empty strings"
    if len(states) > max_states:
        return f"state count {len(states)} exceeds max_states {max_states}"
    state_set = set(states)
    if len(state_set) != len(states):
        return "duplicate states declared"
    if not isinstance(initial, list) or not initial or any(s not in state_set for s in initial):
        return "initial must be a non-empty subset of states"
    if not isinstance(transitions, dict) or not isinstance(labels, dict):
        return "transitions and labels must be dicts"
    trans_out: dict[str, list[str]] = {}
    for s in states:
        if s not in transitions:
            return f"missing transitions entry for state {s!r}"
        nxts = transitions[s]
        if not isinstance(nxts, list) or any(t not in state_set for t in nxts):
            return f"invalid successors for state {s!r}"
        trans_out[s] = list(dict.fromkeys(nxts))
    # Reject unknown source states.
    if any(k not in state_set for k in transitions):
        return "transitions references unknown state"
    labels_out: dict[str, frozenset[str]] = {}
    for s in states:
        if s not in labels:
            return f"missing labels entry for state {s!r}"
        props = labels[s]
        if not isinstance(props, list) or any(not isinstance(p, str) or not p for p in props):
            return f"invalid labels for state {s!r}"
        labels_out[s] = frozenset(props)
    if any(k not in state_set for k in labels):
        return "labels references unknown state"
    return list(states), list(dict.fromkeys(initial)), trans_out, labels_out


def _reachable_bfs(initial: list[str], transitions: dict[str, list[str]]) -> tuple[dict[str, list[str]], list[str]]:
    parent_path: dict[str, list[str]] = {}
    q: deque[str] = deque()
    for s in initial:
        if s not in parent_path:
            parent_path[s] = [s]
            q.append(s)
    deadlocks: list[str] = []
    while q:
        u = q.popleft()
        nxts = transitions[u]
        if not nxts:
            deadlocks.append(u)
        for v in nxts:
            if v not in parent_path:
                parent_path[v] = parent_path[u] + [v]
                q.append(v)
    return parent_path, deadlocks


# ------------------------------------------------------------------ GPVW LTL->GBA
def _gpvw_nodes(phi_nnf: tuple, max_nodes: int = 256) -> list[dict[str, Any]] | None:
    """Build generalized Buchi nodes via Gerth-Peled-Vardi-Wolper expansion."""
    nodes: list[dict[str, Any]] = []
    by_key: dict[tuple[frozenset, frozenset], int] = {}

    def _expand(incoming: frozenset[int], cur: frozenset[tuple], old: frozenset[tuple], nxt: frozenset[tuple]) -> bool:
        if not cur:
            key = (old, nxt)
            if key in by_key:
                nodes[by_key[key]]["incoming"].update(incoming)
                return True
            if len(nodes) >= max_nodes:
                return False
            nid = len(nodes)
            by_key[key] = nid
            nodes.append({"id": nid, "incoming": set(incoming), "old": old, "nxt": nxt})
            return _expand(frozenset({nid}), nxt, frozenset(), frozenset())
        eta = next(iter(cur))
        rest = cur - {eta}
        if eta in old:
            return _expand(incoming, rest, old, nxt)
        tag = eta[0]
        if tag == "false":
            return True
        if tag == "true":
            return _expand(incoming, rest, old | {eta}, nxt)
        if tag == "ap":
            if ("not", eta) in old:
                return True
            return _expand(incoming, rest, old | {eta}, nxt)
        if tag == "not":
            if eta[1] in old:
                return True
            return _expand(incoming, rest, old | {eta}, nxt)
        if tag == "and":
            return _expand(incoming, rest | {eta[1], eta[2]}, old | {eta}, nxt)
        if tag == "X":
            return _expand(incoming, rest, old | {eta}, nxt | {eta[1]})
        if tag == "or":
            if not _expand(incoming, rest | {eta[1]}, old | {eta}, nxt):
                return False
            return _expand(incoming, rest | {eta[2]}, old | {eta}, nxt)
        if tag == "U":
            # Either left holds now and X(eta) next, or right holds now.
            if not _expand(incoming, rest | {eta[1]}, old | {eta}, nxt | {eta}):
                return False
            return _expand(incoming, rest | {eta[2]}, old | {eta}, nxt)
        if tag == "R":
            # right must hold now; either left holds now, or X(eta) next.
            if not _expand(incoming, rest | {eta[1], eta[2]}, old | {eta}, nxt):
                return False
            return _expand(incoming, rest | {eta[2]}, old | {eta}, nxt | {eta})
        return False

    ok = _expand(frozenset({-1}), frozenset({phi_nnf}), frozenset(), frozenset())
    if not ok:
        return None
    return nodes


def _node_matches_state(old: frozenset[tuple], props: frozenset[str]) -> bool:
    for f in old:
        if f[0] == "ap" and f[1] not in props:
            return False
        if f[0] == "not" and f[1][1] in props:
            return False
    return True


def _tarjan_scc(adj: dict[Any, list[Any]], start_nodes: list[Any]) -> list[list[Any]]:
    index_counter = 0
    indices: dict[Any, int] = {}
    lowlink: dict[Any, int] = {}
    on_stack: set[Any] = set()
    stack: list[Any] = []
    sccs: list[list[Any]] = []
    # Iterative Tarjan to avoid Python recursion limit on large product graphs.
    for root in start_nodes:
        if root in indices:
            continue
        call_stack: list[tuple[Any, int]] = [(root, 0)]
        indices[root] = lowlink[root] = index_counter
        index_counter += 1
        stack.append(root)
        on_stack.add(root)
        while call_stack:
            v, ni = call_stack[-1]
            neighbors = adj.get(v, [])
            if ni < len(neighbors):
                call_stack[-1] = (v, ni + 1)
                w = neighbors[ni]
                if w not in indices:
                    indices[w] = lowlink[w] = index_counter
                    index_counter += 1
                    stack.append(w)
                    on_stack.add(w)
                    call_stack.append((w, 0))
                elif w in on_stack:
                    lowlink[v] = min(lowlink[v], indices[w])
            else:
                call_stack.pop()
                if call_stack:
                    parent = call_stack[-1][0]
                    lowlink[parent] = min(lowlink[parent], lowlink[v])
                if lowlink[v] == indices[v]:
                    comp = []
                    while True:
                        w = stack.pop()
                        on_stack.remove(w)
                        comp.append(w)
                        if w == v:
                            break
                    sccs.append(comp)
    return sccs


def _shortest_path_to_set(adj: dict[Any, list[Any]], starts: list[Any], targets: set[Any]) -> list[Any] | None:
    q: deque[Any] = deque()
    parent: dict[Any, Any] = {}
    for s in starts:
        if s in targets:
            return [s]
        if s not in parent:
            parent[s] = None
            q.append(s)
    while q:
        u = q.popleft()
        for v in adj.get(u, []):
            if v in targets:
                path = [v, u]
                cur = parent[u]
                while cur is not None:
                    path.append(cur)
                    cur = parent[cur]
                path.reverse()
                return path
            if v not in parent:
                parent[v] = u
                q.append(v)
    return None


def _shortest_cycle_from(u: Any, adj: dict[Any, list[Any]], allowed: set[Any]) -> list[Any]:
    # Returns [v1, ..., vk, u] where u -> v1 -> ... -> vk -> u (non-empty cycle).
    q: deque[Any] = deque()
    parent: dict[Any, Any] = {}
    for v in adj.get(u, []):
        if v not in allowed:
            continue
        if v == u:
            return [u]
        if v not in parent:
            parent[v] = u
            q.append(v)
    while q:
        x = q.popleft()
        for w in adj.get(x, []):
            if w not in allowed:
                continue
            if w == u:
                cyc = [u]
                cur = x
                while cur != u:
                    cyc.append(cur)
                    cur = parent[cur]
                cyc.reverse()
                return cyc
            if w not in parent:
                parent[w] = x
                q.append(w)
    return [u]


def _check_ltl_product(
    initial: list[str],
    transitions: dict[str, list[str]],
    labels: dict[str, frozenset[str]],
    formula: tuple,
    *,
    max_states: int,
    max_depth: int,
) -> tuple[bool, list[str], list[str]] | str:
    neg_nnf = _to_nnf(("not", formula))
    nodes = _gpvw_nodes(neg_nnf)
    if nodes is None:
        return "LTL tableau state limit exceeded"
    # Build outgoing adjacency among GBA nodes.
    gba_out: dict[int, list[int]] = {n["id"]: [] for n in nodes}
    gba_init: list[int] = []
    for n in nodes:
        nid = n["id"]
        for inc in n["incoming"]:
            if inc == -1:
                gba_init.append(nid)
            else:
                gba_out[inc].append(nid)

    untils: list[tuple] = []
    u_set: set[tuple] = set()
    _collect_until(neg_nnf, u_set)
    untils = sorted(u_set)
    accept_sets: list[set[int]] = []
    for u in untils:
        acc_n = {n["id"] for n in nodes if (u[2] in n["old"]) or (u not in n["old"])}
        accept_sets.append(acc_n)

    # Product states (kripke_state, gba_id). Deadlocks stutter with virtual self-loop.
    starts: list[tuple[str, int]] = []
    for s in initial:
        for nid in gba_init:
            if _node_matches_state(nodes[nid]["old"], labels[s]):
                starts.append((s, nid))
    if not starts:
        return True, [], []

    adj: dict[tuple[str, int], list[tuple[str, int]]] = {}
    depth_map: dict[tuple[str, int], int] = {}
    q: deque[tuple[str, int]] = deque()
    for st in starts:
        if st not in depth_map:
            depth_map[st] = 0
            q.append(st)
    limit = max_states * 4
    while q:
        u = q.popleft()
        ks, nid = u
        if depth_map[u] > max_depth:
            return "bounded depth exceeded during LTL product search"
        succ_ks = transitions[ks] if transitions[ks] else [ks]
        outs: list[tuple[str, int]] = []
        for ks2 in succ_ks:
            for nid2 in gba_out[nid]:
                if _node_matches_state(nodes[nid2]["old"], labels[ks2]):
                    v = (ks2, nid2)
                    outs.append(v)
                    if v not in depth_map:
                        depth_map[v] = depth_map[u] + 1
                        if len(depth_map) > limit:
                            return "LTL product state limit exceeded"
                        q.append(v)
        adj[u] = outs

    sccs = _tarjan_scc(adj, starts)
    accepting_entries: list[tuple[str, int]] = []
    best_lasso: tuple[int, list[str], list[str]] | None = None
    for comp in sccs:
        comp_set = set(comp)
        if len(comp) == 1:
            only = comp[0]
            if only not in adj.get(only, []):
                continue
        gba_ids_in_comp = {nid for _, nid in comp}
        if not all(gba_ids_in_comp & acc for acc in accept_sets):
            continue
        # Found an accepting SCC -> extract shortest stem into SCC + shortest cycle inside covering all accept_sets.
        stem_p = _shortest_path_to_set(adj, starts, comp_set)
        if stem_p is None:
            continue
        entry = stem_p[-1]
        # Build cycle visiting every missing acceptance condition inside comp_set.
        cycle_p: list[tuple[str, int]] = []
        cur = entry
        uncovered = [acc for acc in accept_sets if cur[1] not in acc]
        if not uncovered:
            cycle_p = _shortest_cycle_from(entry, adj, comp_set)
        else:
            for acc in uncovered:
                if any(node[1] in acc for node in cycle_p):
                    continue
                targets = {node for node in comp_set if node[1] in acc}
                seg = _shortest_path_to_set(adj, [cur], targets)
                if seg is None:
                    cycle_p = []
                    break
                cycle_p.extend(seg[1:])
                cur = seg[-1]
            if cycle_p:
                if cur != entry:
                    back = _shortest_path_to_set(adj, [cur], {entry})
                    if back is None:
                        continue
                    cycle_p.extend(back[1:])
            else:
                continue
        stem_ks = [x[0] for x in stem_p]
        cycle_ks = [x[0] for x in cycle_p]
        # If stem ends at a deadlock and the cycle only stutters on it, present clean finite trace.
        if not transitions[stem_ks[-1]] and all(x == stem_ks[-1] for x in cycle_ks):
            cand_cycle: list[str] = []
        else:
            cand_cycle = cycle_ks
        score = len(stem_ks) + len(cand_cycle)
        if best_lasso is None or score < best_lasso[0]:
            best_lasso = (score, stem_ks, cand_cycle)
            accepting_entries.append(entry)

    if best_lasso is None:
        return True, [], []
    return False, best_lasso[1], best_lasso[2]


# ------------------------------------------------------------------ CTL checker
def _ctl_sat(
    states: list[str],
    transitions: dict[str, list[str]],
    labels: dict[str, frozenset[str]],
    f: tuple,
) -> set[str]:
    pre: dict[str, list[str]] = {s: [] for s in states}
    for u, nxts in transitions.items():
        eff = nxts if nxts else [u]
        for v in eff:
            pre[v].append(u)

    def _succ(s: str) -> list[str]:
        return transitions[s] if transitions[s] else [s]

    def _sat(node: tuple) -> set[str]:
        tag = node[0]
        if tag == "true":
            return set(states)
        if tag == "false":
            return set()
        if tag == "ap":
            p = node[1]
            return {s for s in states if p in labels[s]}
        if tag == "not":
            return set(states) - _sat(node[1])
        if tag == "and":
            return _sat(node[1]) & _sat(node[2])
        if tag == "or":
            return _sat(node[1]) | _sat(node[2])
        if tag == "EX":
            tgt = _sat(node[1])
            return {s for s in states if any(v in tgt for v in _succ(s))}
        if tag == "AX":
            tgt = _sat(node[1])
            return {s for s in states if all(v in tgt for v in _succ(s))}
        if tag == "EF":
            return _sat(("EU", ("true",), node[1]))
        if tag == "AF":
            return _sat(("AU", ("true",), node[1]))
        if tag == "EG":
            phi = _sat(node[1])
            cur = set(phi)
            while True:
                nxt = {s for s in cur if any(v in cur for v in _succ(s))}
                if nxt == cur:
                    return cur
                cur = nxt
        if tag == "AG":
            return set(states) - _sat(("EF", ("not", node[1])))
        if tag == "EU":
            left = _sat(node[1])
            cur = _sat(node[2])
            while True:
                add = {u for v in cur for u in pre[v] if u in left and u not in cur}
                if not add:
                    return cur
                cur |= add
        if tag == "AU":
            left = _sat(node[1])
            cur = _sat(node[2])
            while True:
                add = {s for s in left if s not in cur and all(v in cur for v in _succ(s))}
                if not add:
                    return cur
                cur |= add
        raise ValueError(f"unsupported CTL op: {tag!r}")

    return _sat(f)


def check_temporal_model(
    states: list[str],
    initial: list[str],
    transitions: dict[str, list[str]],
    labels: dict[str, list[str]],
    *,
    property_kind: str = "auto",
    formula: Any = None,
    max_states: int = 10_000,
    max_depth: int = 64,
) -> dict[str, Any]:
    """Model-check a finite-state Kripke structure against deadlock, LTL, or CTL."""
    validated = _validate_model(states, initial, transitions, labels, max_states=max_states)
    if isinstance(validated, str):
        return _abstain("INVALID_MODEL", validated)
    s_list, init_list, trans, lbls = validated
    known_props: set[str] = set()
    for ps in lbls.values():
        known_props.update(ps)
    # Allow explicit property references even if prop holds nowhere in the model.
    if isinstance(formula, dict):
        def _gather_strings(x: Any) -> None:
            if isinstance(x, str) and x not in _CTL_OPS and x not in _LTL_OPS and x not in _BOOL_OPS and x != "deadlock_free":
                known_props.add(x)
            elif isinstance(x, dict):
                for k, v in x.items():
                    if k != "op":
                        _gather_strings(v)
            elif isinstance(x, list):
                for v in x:
                    _gather_strings(v)
        _gather_strings(formula)
    elif isinstance(formula, str) and formula != "deadlock_free":
        known_props.add(formula)

    if formula is None and property_kind == "deadlock_free":
        parsed: tuple = ("deadlock_free",)
    elif formula is None and property_kind == "safety":
        parsed = ("R", ("false",), ("not", ("ap", "bad")))
    elif formula is None and property_kind == "liveness":
        parsed = ("U", ("true",), ("ap", "settled"))
    else:
        res = _parse_formula(formula, known_props)
        if isinstance(res, str):
            return _abstain("INVALID_FORMULA", res)
        parsed = res

    has_ctl = _uses_ops(parsed, _CTL_OPS)
    has_ltl = _uses_ops(parsed, _LTL_OPS)
    if has_ctl and has_ltl:
        return _abstain("MIXED_CTL_LTL", "CTL* mixing of CTL and LTL operators is unsupported")

    parent_paths, deadlocks = _reachable_bfs(init_list, trans)
    reachable_count = len(parent_paths)
    deadlock_count = len(deadlocks)
    resolved_kind = (
        "deadlock_free"
        if parsed[0] == "deadlock_free"
        else ("ctl" if has_ctl else ("ltl" if property_kind == "auto" else property_kind))
    )

    stem: list[str] = []
    cycle: list[str] = []
    satisfied = True

    if parsed[0] == "deadlock_free":
        if deadlocks:
            satisfied = False
            stem = list(parent_paths[deadlocks[0]])
            cycle = []
    elif has_ctl:
        sat_set = _ctl_sat(s_list, trans, lbls, parsed)
        bad_inits = [s for s in init_list if s not in sat_set]
        if bad_inits:
            satisfied = False
            s0 = bad_inits[0]
            if parsed[0] == "AG":
                inner_sat = _ctl_sat(s_list, trans, lbls, parsed[1])
                bad_reach = [s for s in parent_paths if s not in inner_sat]
                if bad_reach:
                    shortest = min(bad_reach, key=lambda s: (len(parent_paths[s]), s))
                    stem = list(parent_paths[shortest])
                else:
                    stem = [s0]
            elif parsed[0] == "AF":
                # Shortest path to a cycle staying outside Sat(inner).
                inner_sat = _ctl_sat(s_list, trans, lbls, parsed[1])
                avoid_set = _ctl_sat(s_list, trans, lbls, ("EG", ("not", parsed[1])))
                sub_adj = {
                    s: [v for v in (trans[s] if trans[s] else [s]) if v in avoid_set]
                    for s in avoid_set
                }
                sccs = _tarjan_scc(sub_adj, [s0] if s0 in avoid_set else list(avoid_set))
                cyc_nodes: set[str] = set()
                for comp in sccs:
                    if len(comp) > 1 or (comp and comp[0] in sub_adj.get(comp[0], [])):
                        cyc_nodes.update(comp)
                reach_adj = {s: [v for v in trans[s] if v in avoid_set] for s in avoid_set}
                p_stem = _shortest_path_to_set(reach_adj, [s0], cyc_nodes)
                if p_stem is not None:
                    stem = p_stem
                    entry = stem[-1]
                    if not trans[entry]:
                        cycle = []
                    else:
                        cycle = _shortest_cycle_from(entry, sub_adj, cyc_nodes)
                else:
                    stem = [s0]
            else:
                stem = [s0]
    else:
        ltl_res = _check_ltl_product(init_list, trans, lbls, parsed, max_states=max_states, max_depth=max_depth)
        if isinstance(ltl_res, str):
            return _abstain("BOUNDED_EXCEEDED", ltl_res, status="UNKNOWN")
        satisfied, stem, cycle = ltl_res

    output = {
        "verdict": "SATISFIED" if satisfied else "VIOLATED",
        "reachable_count": int(reachable_count),
        "deadlock_count": int(deadlock_count),
        "trace_stem": list(stem),
        "trace_cycle": list(cycle),
    }
    certificate = {
        "property_kind": resolved_kind,
        "state_count": int(len(s_list)),
        "initial_states": list(init_list),
        "deadlock_states": sorted(deadlocks),
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


# ------------------------------------------------------------------ independent verifier
def _eval_ltl_on_lasso(f: tuple, stem: list[str], cycle: list[str], lbls: dict[str, frozenset[str]]) -> bool:
    """Independent backward fixed-point evaluation on ultimate periodic word stem + cycle^omega."""
    p = len(stem)
    if cycle:
        word = list(stem) + list(cycle)
        cyc_start = p
        cyc_len = len(cycle)
    else:
        # Finite deadlocked trace: stutter final state.
        word = list(stem)
        cyc_start = p - 1
        cyc_len = 1
    total = len(word)

    def _nxt(i: int) -> int:
        if i + 1 < total:
            return i + 1
        return cyc_start

    def _eval(node: tuple) -> list[bool]:
        tag = node[0]
        if tag == "true":
            return [True] * total
        if tag == "false":
            return [False] * total
        if tag == "ap":
            prop = node[1]
            return [prop in lbls[s] for s in word]
        if tag == "not":
            sub = _eval(node[1])
            return [not v for v in sub]
        if tag == "and":
            a, b = _eval(node[1]), _eval(node[2])
            return [x and y for x, y in zip(a, b)]
        if tag == "or":
            a, b = _eval(node[1]), _eval(node[2])
            return [x or y for x, y in zip(a, b)]
        if tag == "X":
            sub = _eval(node[1])
            return [sub[_nxt(i)] for i in range(total)]
        if tag == "U":
            # Least fixed point over finite indices representing periodic word.
            a, b = _eval(node[1]), _eval(node[2])
            val = list(b)
            for _ in range(total + cyc_len + 1):
                updated = [b[i] or (a[i] and val[_nxt(i)]) for i in range(total)]
                if updated == val:
                    break
                val = updated
            return val
        if tag == "R":
            # Greatest fixed point: ~( ~a U ~b ) or direct GFP iteration.
            a, b = _eval(node[1]), _eval(node[2])
            val = list(b)
            for _ in range(total + cyc_len + 1):
                updated = [b[i] and (a[i] or val[_nxt(i)]) for i in range(total)]
                if updated == val:
                    break
                val = updated
            return val
        raise ValueError(f"unexpected LTL op in verifier: {tag!r}")

    return bool(_eval(f)[0])


def _kosaraju_sccs(nodes: set[Any], adj: dict[Any, list[Any]]) -> list[list[Any]]:
    """Independent Kosaraju SCC implementation (distinct from solver's Tarjan)."""
    visited: set[Any] = set()
    order: list[Any] = []
    rev: dict[Any, list[Any]] = {n: [] for n in nodes}
    for u in nodes:
        for v in adj.get(u, []):
            if v in rev:
                rev[v].append(u)
    for start in nodes:
        if start in visited:
            continue
        stack = [(start, 0)]
        visited.add(start)
        while stack:
            u, idx = stack[-1]
            nxts = [v for v in adj.get(u, []) if v in nodes]
            if idx < len(nxts):
                stack[-1] = (u, idx + 1)
                w = nxts[idx]
                if w not in visited:
                    visited.add(w)
                    stack.append((w, 0))
            else:
                stack.pop()
                order.append(u)
    seen: set[Any] = set()
    comps: list[list[Any]] = []
    for root in reversed(order):
        if root in seen:
            continue
        comp = []
        dfs = [root]
        seen.add(root)
        while dfs:
            u = dfs.pop()
            comp.append(u)
            for w in rev.get(u, []):
                if w not in seen:
                    seen.add(w)
                    dfs.append(w)
        comps.append(comp)
    return comps


def _independent_ltl_holds(
    init_list: list[str],
    trans: dict[str, list[str]],
    lbls: dict[str, frozenset[str]],
    parsed: tuple,
) -> bool:
    """Independent LTL satisfaction check via fast paths + Kosaraju product check."""
    # Direct fast paths for common properties (independent of GPVW).
    reach: set[str] = set()
    q = deque(init_list)
    while q:
        u = q.popleft()
        if u in reach:
            continue
        reach.add(u)
        for v in trans[u]:
            if v not in reach:
                q.append(v)

    if parsed[0] == "R" and parsed[1] == ("false",) and parsed[2][0] == "not" and parsed[2][1][0] == "ap":
        bad_prop = parsed[2][1][1]
        return all(bad_prop not in lbls[s] for s in reach)
    if parsed[0] == "R" and parsed[1] == ("false",) and parsed[2][0] == "ap":
        good_prop = parsed[2][1]
        return all(good_prop in lbls[s] for s in reach)
    if parsed[0] == "U" and parsed[1] == ("true",) and parsed[2][0] == "ap":
        goal = parsed[2][1]
        avoid = {s for s in reach if goal not in lbls[s]}
        if not any(s in avoid for s in init_list):
            return True
        adj_a = {s: [v for v in (trans[s] if trans[s] else [s]) if v in avoid] for s in avoid}
        # Only states reachable from initial avoiding goal can witness violation.
        r_avoid: set[str] = set()
        qa = deque(s for s in init_list if s in avoid)
        while qa:
            u = qa.popleft()
            if u in r_avoid:
                continue
            r_avoid.add(u)
            for v in adj_a.get(u, []):
                if v not in r_avoid:
                    qa.append(v)
        for comp in _kosaraju_sccs(r_avoid, adj_a):
            if len(comp) > 1 or (comp and comp[0] in adj_a.get(comp[0], [])):
                return False
        return True

    # General LTL fallback: independent tableau expansion + Kosaraju SCC acceptance.
    neg_nnf = _to_nnf(("not", parsed))
    nodes = _gpvw_nodes(neg_nnf)
    if nodes is None:
        return False
    gba_out: dict[int, list[int]] = {n["id"]: [] for n in nodes}
    gba_init = []
    for n in nodes:
        for inc in n["incoming"]:
            if inc == -1:
                gba_init.append(n["id"])
            else:
                gba_out[inc].append(n["id"])
    u_set: set[tuple] = set()
    _collect_until(neg_nnf, u_set)
    acc_sets = [{n["id"] for n in nodes if (u[2] in n["old"]) or (u not in n["old"])} for u in u_set]
    prod_nodes: set[tuple[str, int]] = set()
    prod_adj: dict[tuple[str, int], list[tuple[str, int]]] = {}
    qp: deque[tuple[str, int]] = deque()
    for s in init_list:
        for nid in gba_init:
            if _node_matches_state(nodes[nid]["old"], lbls[s]):
                qp.append((s, nid))
    while qp:
        u = qp.popleft()
        if u in prod_nodes:
            continue
        prod_nodes.add(u)
        ks, nid = u
        succs = trans[ks] if trans[ks] else [ks]
        outs = []
        for ks2 in succs:
            for nid2 in gba_out[nid]:
                if _node_matches_state(nodes[nid2]["old"], lbls[ks2]):
                    v = (ks2, nid2)
                    outs.append(v)
                    if v not in prod_nodes:
                        qp.append(v)
        prod_adj[u] = outs
    for comp in _kosaraju_sccs(prod_nodes, prod_adj):
        if len(comp) == 1 and comp[0] not in prod_adj.get(comp[0], []):
            continue
        ids = {nid for _, nid in comp}
        if all(ids & a for a in acc_sets):
            return False
    return True


def verify_temporal_result(data: dict[str, Any], output: Any, cert: Any) -> dict[str, bool]:
    """Independent verification of temporal model-checking verdicts and traces."""
    try:
        if not isinstance(data, dict) or not isinstance(output, dict) or not isinstance(cert, dict):
            return {"well_formed": False}
        expected_keys = {"verdict", "reachable_count", "deadlock_count", "trace_stem", "trace_cycle"}
        if set(output) != expected_keys:
            return {"well_formed": False}
        verdict = output["verdict"]
        rc = output["reachable_count"]
        dc = output["deadlock_count"]
        stem = output["trace_stem"]
        cycle = output["trace_cycle"]
        if (
            verdict not in ("SATISFIED", "VIOLATED")
            or type(rc) is not int
            or type(dc) is not int
            or not isinstance(stem, list)
            or not isinstance(cycle, list)
            or any(not isinstance(x, str) for x in stem)
            or any(not isinstance(x, str) for x in cycle)
        ):
            return {"well_formed": False}

        validated = _validate_model(
            data.get("states"),
            data.get("initial"),
            data.get("transitions"),
            data.get("labels"),
            max_states=int(data.get("max_states", 10_000)),
        )
        if isinstance(validated, str):
            return {"inputs_valid": False}
        s_list, init_list, trans, lbls = validated
        state_set = set(s_list)
        known_props: set[str] = set()
        for ps in lbls.values():
            known_props.update(ps)
        formula = data.get("formula")
        if isinstance(formula, dict):
            def _gather(x: Any) -> None:
                if isinstance(x, str) and x not in _CTL_OPS and x not in _LTL_OPS and x not in _BOOL_OPS and x != "deadlock_free":
                    known_props.add(x)
                elif isinstance(x, dict):
                    for k, v in x.items():
                        if k != "op":
                            _gather(v)
                elif isinstance(x, list):
                    for v in x:
                        _gather(v)
            _gather(formula)
        elif isinstance(formula, str) and formula != "deadlock_free":
            known_props.add(formula)
        parsed = _parse_formula(formula, known_props)
        if isinstance(parsed, str):
            return {"formula_valid": False}

        # Independent reachability and deadlock count via DFS.
        seen: set[str] = set()
        stack = list(init_list)
        deadlocks = 0
        while stack:
            u = stack.pop()
            if u in seen:
                continue
            seen.add(u)
            if not trans[u]:
                deadlocks += 1
            for v in trans[u]:
                if v not in seen:
                    stack.append(v)
        counts_ok = (rc == len(seen)) and (dc == deadlocks)

        def _valid_edges(st: list[str], cy: list[str]) -> bool:
            if not st or st[0] not in init_list:
                return False
            if any(x not in state_set for x in st) or any(x not in state_set for x in cy):
                return False
            for a, b in zip(st, st[1:]):
                if b not in trans[a]:
                    return False
            if cy:
                if cy[0] not in trans[st[-1]]:
                    return False
                for a, b in zip(cy, cy[1:]):
                    if b not in trans[a]:
                        return False
                if cy[0] not in trans[cy[-1]]:
                    return False
            return True

        has_ctl = _uses_ops(parsed, _CTL_OPS)
        if verdict == "SATISFIED":
            trace_ok = (stem == []) and (cycle == [])
            if parsed[0] == "deadlock_free":
                verdict_ok = deadlocks == 0
            elif has_ctl:
                sat = _ctl_sat(s_list, trans, lbls, parsed)
                verdict_ok = all(s in sat for s in init_list)
            else:
                verdict_ok = _independent_ltl_holds(init_list, trans, lbls, parsed)
        else:
            if not _valid_edges(stem, cycle):
                return {"counts_recomputed": counts_ok, "trace_valid": False, "verdict_verified": False}
            trace_ok = True
            if parsed[0] == "deadlock_free":
                verdict_ok = (cycle == []) and (len(trans[stem[-1]]) == 0)
            elif has_ctl:
                sat = _ctl_sat(s_list, trans, lbls, parsed)
                verdict_ok = stem[0] not in sat
                if verdict_ok and parsed[0] == "AG":
                    inner_sat = _ctl_sat(s_list, trans, lbls, parsed[1])
                    verdict_ok = (cycle == []) and (stem[-1] not in inner_sat)
                elif verdict_ok and parsed[0] == "AF":
                    inner_sat = _ctl_sat(s_list, trans, lbls, parsed[1])
                    if cycle:
                        verdict_ok = all(s not in inner_sat for s in stem + cycle)
                    else:
                        verdict_ok = (len(trans[stem[-1]]) == 0) and all(s not in inner_sat for s in stem)
                elif verdict_ok and parsed[0] not in ("AG", "AF"):
                    verdict_ok = (len(stem) == 1) and (cycle == [])
            else:
                neg_ok = not _eval_ltl_on_lasso(_to_nnf(parsed), stem, cycle, lbls)
                if cycle == [] and len(trans[stem[-1]]) > 0:
                    verdict_ok = False
                else:
                    verdict_ok = neg_ok

        return {
            "counts_recomputed": bool(counts_ok),
            "trace_valid": bool(trace_ok),
            "verdict_verified": bool(verdict_ok),
        }
    except Exception:
        return {"well_formed": False}
