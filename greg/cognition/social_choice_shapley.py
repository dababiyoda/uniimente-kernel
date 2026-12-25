"""Scientific Organ #27: Schulze / Kemeny-Young Condorcet, Shapley Attribution & DRF Allocation.

Pure Python stdlib (zero optional dependencies).
Exposes ``attribute_tissue_dag(nodes, dag_value_fn, *, seed=0)`` for ``settlement.py``.
No files, network, subprocesses, or external authority are touched.
"""
from __future__ import annotations

import itertools
import math
import random
from typing import Any, Callable, Sequence

_MAX_KEMENY_EXACT = 7
_MAX_SHAPLEY_EXACT = 10
_MAX_SHAPLEY_PLAYERS = 32
_MAX_CANDIDATES = 40
_MAX_BALLOTS = 500


def _abstain(reason: str, *, state: str = "UNRESOLVED_ABSTAIN") -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {"reason": reason, "authority_created": False},
        "status": "ABSTAIN",
        "abstention_state": state,
        "missing": [reason],
        "authority_created": False,
    }


def _is_finite_num(v: Any) -> bool:
    return type(v) in (int, float) and math.isfinite(v) and -1e12 <= float(v) <= 1e12


def _parse_ballots(
    ballots: Any,
    candidates: Any,
) -> tuple[list[str], list[list[list[str]]]] | None:
    if (
        not isinstance(candidates, (list, tuple))
        or not (2 <= len(candidates) <= _MAX_CANDIDATES)
        or any(not isinstance(c, str) or not c for c in candidates)
        or len(set(candidates)) != len(candidates)
    ):
        return None
    if not isinstance(ballots, (list, tuple)) or not (1 <= len(ballots) <= _MAX_BALLOTS):
        return None
    cand_set = set(candidates)
    parsed: list[list[list[str]]] = []
    for ballot in ballots:
        if not isinstance(ballot, (list, tuple)) or not ballot:
            return None
        groups: list[list[str]] = []
        seen: set[str] = set()
        for entry in ballot:
            if isinstance(entry, str):
                grp = [entry]
            elif isinstance(entry, (list, tuple)) and entry and all(isinstance(x, str) for x in entry):
                grp = list(entry)
            else:
                return None
            for c in grp:
                if c not in cand_set or c in seen:
                    return None
                seen.add(c)
            groups.append(grp)
        # Unranked candidates are implicitly tied at the bottom.
        missing = sorted(cand_set - seen)
        if missing:
            groups.append(missing)
        parsed.append(groups)
    return list(candidates), parsed


def _pairwise_counts(cands: list[str], ballots: list[list[list[str]]]) -> dict[tuple[str, str], int]:
    d: dict[tuple[str, str], int] = {(a, b): 0 for a in cands for b in cands if a != b}
    for groups in ballots:
        for gi in range(len(groups)):
            for gj in range(gi + 1, len(groups)):
                for a in groups[gi]:
                    for b in groups[gj]:
                        d[(a, b)] += 1
    return d


def _condorcet_winner(cands: list[str], d: dict[tuple[str, str], int]) -> str | None:
    for c in sorted(cands):
        if all(d[(c, o)] > d[(o, c)] for o in cands if o != c):
            return c
    return None


def _margin_sum(ranking: list[str], d: dict[tuple[str, str], int]) -> int:
    total = 0
    for i in range(len(ranking)):
        for j in range(i + 1, len(ranking)):
            a, b = ranking[i], ranking[j]
            total += d[(a, b)] - d[(b, a)]
    return total


# ------------------------------------------------------------------ 1. Schulze Condorcet method
def schulze_ranking(ballots: list[Any], candidates: list[str]) -> dict[str, Any]:
    """Clone-proof Schulze beatpath rank aggregation with deterministic tie-breaking."""
    parsed = _parse_ballots(ballots, candidates)
    if parsed is None:
        return _abstain("invalid ballots or candidates")
    cands, norm_ballots = parsed
    d = _pairwise_counts(cands, norm_ballots)
    p: dict[tuple[str, str], int] = {}
    for a in cands:
        for b in cands:
            if a != b:
                p[(a, b)] = d[(a, b)] if d[(a, b)] > d[(b, a)] else 0

    for i in cands:
        for j in cands:
            if i == j:
                continue
            for k in cands:
                if i == k or j == k:
                    continue
                cand_strength = min(p[(j, i)], p[(i, k)])
                if cand_strength > p[(j, k)]:
                    p[(j, k)] = cand_strength

    # Sort by beats count descending, total beatpath strength margin descending, name ascending.
    def _rank_key(c: str) -> tuple[int, int, str]:
        wins = sum(1 for o in cands if o != c and p[(c, o)] > p[(o, c)])
        strength = sum(p[(c, o)] - p[(o, c)] for o in cands if o != c)
        return (-wins, -strength, c)

    ranking = sorted(cands, key=_rank_key)
    cw = _condorcet_winner(cands, d)
    msum = _margin_sum(ranking, d)

    output = {
        "mode": "schulze",
        "ranking": ranking,
        "condorcet_winner": cw,
        "margin_sum": msum,
    }
    certificate = {
        "mode": "schulze",
        "n_candidates": len(cands),
        "n_ballots": len(norm_ballots),
        "pairwise": {f"{a}>{b}": v for (a, b), v in sorted(d.items())},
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


def verify_schulze(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "ranking", "condorcet_winner", "margin_sum"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "schulze":
        return {"shape": False}
    parsed = _parse_ballots(spec.get("ballots"), spec.get("candidates"))
    if parsed is None:
        return {"inputs": False}
    cands, norm_ballots = parsed
    ranking = output.get("ranking")
    if (
        not isinstance(ranking, list)
        or len(ranking) != len(cands)
        or set(ranking) != set(cands)
        or type(output["margin_sum"]) is not int
        or (output["condorcet_winner"] is not None and not isinstance(output["condorcet_winner"], str))
    ):
        return {"types": False}

    d = _pairwise_counts(cands, norm_ballots)
    p = {(a, b): (d[(a, b)] if d[(a, b)] > d[(b, a)] else 0) for a in cands for b in cands if a != b}
    for i in cands:
        for j in cands:
            if i == j:
                continue
            for k in cands:
                if i != k and j != k:
                    val = min(p[(j, i)], p[(i, k)])
                    if val > p[(j, k)]:
                        p[(j, k)] = val

    beats_ok = all(
        p[(ranking[i], ranking[j])] >= p[(ranking[j], ranking[i])]
        for i in range(len(ranking))
        for j in range(i + 1, len(ranking))
    )
    expected_ranking = sorted(
        cands,
        key=lambda c: (
            -sum(1 for o in cands if o != c and p[(c, o)] > p[(o, c)]),
            -sum(p[(c, o)] - p[(o, c)] for o in cands if o != c),
            c,
        ),
    )
    cw_re = _condorcet_winner(cands, d)
    msum_re = _margin_sum(ranking, d)
    return {
        "beatpath_consistent": beats_ok,
        "ranking_exact": ranking == expected_ranking,
        "condorcet_winner_exact": output["condorcet_winner"] == cw_re,
        "margin_sum_exact": output["margin_sum"] == msum_re,
    }


# ------------------------------------------------------------------ 2. Exact Kemeny-Young ranking
def kemeny_young_ranking(
    ballots: list[Any],
    candidates: list[str],
    *,
    max_exact_candidates: int = _MAX_KEMENY_EXACT,
) -> dict[str, Any]:
    """Exact Kemeny-Young ranking maximizing total pairwise ballot agreement (n <= 7)."""
    parsed = _parse_ballots(ballots, candidates)
    if parsed is None:
        return _abstain("invalid ballots or candidates")
    cands, norm_ballots = parsed
    cap = min(_MAX_KEMENY_EXACT, int(max_exact_candidates))
    if len(cands) > cap:
        return _abstain(f"Kemeny-Young exact search capped at {cap} candidates; use schulze")

    d = _pairwise_counts(cands, norm_ballots)
    best_score = -1
    best_perm: tuple[str, ...] | None = None
    for perm in itertools.permutations(sorted(cands)):
        score = sum(d[(perm[i], perm[j])] for i in range(len(perm)) for j in range(i + 1, len(perm)))
        if score > best_score:
            best_score = score
            best_perm = perm

    assert best_perm is not None
    ranking = list(best_perm)
    cw = _condorcet_winner(cands, d)
    msum = _margin_sum(ranking, d)
    output = {
        "mode": "kemeny_young",
        "ranking": ranking,
        "condorcet_winner": cw,
        "margin_sum": msum,
    }
    certificate = {
        "mode": "kemeny_young",
        "kemeny_score": int(best_score),
        "n_candidates": len(cands),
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


def verify_kemeny_young(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "ranking", "condorcet_winner", "margin_sum"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "kemeny_young":
        return {"shape": False}
    parsed = _parse_ballots(spec.get("ballots"), spec.get("candidates"))
    if parsed is None:
        return {"inputs": False}
    cands, norm_ballots = parsed
    if len(cands) > _MAX_KEMENY_EXACT:
        return {"exact_cap": False}
    ranking = output.get("ranking")
    if (
        not isinstance(ranking, list)
        or len(ranking) != len(cands)
        or set(ranking) != set(cands)
        or type(output["margin_sum"]) is not int
    ):
        return {"types": False}

    d = _pairwise_counts(cands, norm_ballots)
    rep_score = sum(d[(ranking[i], ranking[j])] for i in range(len(ranking)) for j in range(i + 1, len(ranking)))
    best_score = -1
    best_perm: tuple[str, ...] | None = None
    for perm in itertools.permutations(sorted(cands)):
        sc = sum(d[(perm[i], perm[j])] for i in range(len(perm)) for j in range(i + 1, len(perm)))
        if sc > best_score:
            best_score = sc
            best_perm = perm
    assert best_perm is not None
    return {
        "kemeny_optimal": rep_score == best_score and list(best_perm) == ranking,
        "cert_score_match": cert.get("kemeny_score") == rep_score,
        "condorcet_winner_exact": output["condorcet_winner"] == _condorcet_winner(cands, d),
        "margin_sum_exact": output["margin_sum"] == _margin_sum(ranking, d),
    }


# ------------------------------------------------------------------ 3. Shapley values & tissue DAG attribution
def _coalition_key(subset: frozenset[str] | set[str] | list[str]) -> str:
    return ",".join(sorted(subset))


def _make_value_fn(players: list[str], coalition_values: Any) -> tuple[Callable[[frozenset[str]], float] | None, str | None]:
    if callable(coalition_values):
        def _wrapped(s: frozenset[str]) -> float:
            val = coalition_values(s)
            if not _is_finite_num(val):
                raise ValueError("non-finite coalition value")
            return float(val)
        return _wrapped, None
    if isinstance(coalition_values, dict):
        # Validate required keys when exact mode (n <= 10).
        table: dict[str, float] = {}
        for k, v in coalition_values.items():
            if not isinstance(k, str) or not _is_finite_num(v):
                return None, "invalid coalition_values dict entry"
            norm_k = ",".join(sorted(x for x in k.split(",") if x))
            table[norm_k] = float(v)
        if len(players) <= _MAX_SHAPLEY_EXACT:
            for r in range(len(players) + 1):
                for comb in itertools.combinations(sorted(players), r):
                    key = ",".join(comb)
                    if key not in table:
                        return None, f"missing coalition key: {key!r}"
        return (lambda s: table[_coalition_key(s)]), None
    return None, "coalition_values must be a dict or callable"


def shapley_values(
    players: list[str],
    coalition_values: dict[str, float] | Callable[[frozenset[str]], float],
    *,
    seed: int = 0,
    permutations: int = 512,
) -> dict[str, Any]:
    """Compute exact Shapley values (n <= 10) or seeded antithetic permutation MC (10 < n <= 32)."""
    if (
        not isinstance(players, (list, tuple))
        or not (1 <= len(players) <= _MAX_SHAPLEY_PLAYERS)
        or any(not isinstance(p, str) or not p for p in players)
        or len(set(players)) != len(players)
    ):
        return _abstain("players must be 1..32 unique non-empty strings")
    if type(seed) is not int or not (0 <= seed <= 2**31 - 1):
        return _abstain("seed must be a non-negative integer")
    if type(permutations) is not int or not (2 <= permutations <= 20_000):
        return _abstain("permutations must be an integer in [2, 20000]")

    plist = sorted(players)
    n = len(plist)
    v_fn, err = _make_value_fn(plist, coalition_values)
    if v_fn is None:
        return _abstain(err or "invalid coalition_values")

    try:
        v_empty = v_fn(frozenset())
        v_grand = v_fn(frozenset(plist))
    except (KeyError, ValueError) as exc:
        return _abstain(f"coalition value lookup failed: {exc}")

    if n <= _MAX_SHAPLEY_EXACT:
        fact = [math.factorial(k) for k in range(n + 1)]
        denom = float(fact[n])
        # Precompute subset values once.
        sub_vals: dict[int, float] = {}
        try:
            for mask in range(1 << n):
                sub = frozenset(plist[i] for i in range(n) if mask & (1 << i))
                sub_vals[mask] = v_fn(sub)
        except (KeyError, ValueError) as exc:
            return _abstain(f"coalition value error: {exc}")

        values: dict[str, float] = {}
        for i, p in enumerate(plist):
            bit = 1 << i
            phi = 0.0
            for mask in range(1 << n):
                if mask & bit:
                    continue
                k = mask.bit_count()
                weight = (fact[k] * fact[n - k - 1]) / denom
                phi += weight * (sub_vals[mask | bit] - sub_vals[mask])
            values[p] = float(phi)
        exact = True
        method = "exact"
    else:
        n_pairs = max(1, (permutations + 1) // 2)
        actual_perms = 2 * n_pairs
        rng = random.Random(seed)
        totals = {p: 0.0 for p in plist}
        try:
            for _ in range(n_pairs):
                perm = list(plist)
                rng.shuffle(perm)
                for order in (perm, list(reversed(perm))):
                    cur: set[str] = set()
                    prev_v = v_empty
                    for p in order:
                        cur.add(p)
                        nxt_v = v_fn(frozenset(cur))
                        totals[p] += nxt_v - prev_v
                        prev_v = nxt_v
        except (KeyError, ValueError) as exc:
            return _abstain(f"coalition value error: {exc}")
        values = {p: float(totals[p] / actual_perms) for p in plist}
        exact = False
        method = "permutation_mc"

    eff_sum = float(sum(values.values()))
    output = {
        "mode": "shapley",
        "values": values,
        "efficiency_sum": eff_sum,
        "exact": exact,
    }
    certificate = {
        "mode": "shapley",
        "method": method,
        "seed": seed,
        "permutations": permutations,
        "v_empty": float(v_empty),
        "v_grand": float(v_grand),
        "efficiency_error": abs(eff_sum - (v_grand - v_empty)),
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


def attribute_tissue_dag(
    nodes: Sequence[str],
    dag_value_fn: Callable[[frozenset[str]], float],
    *,
    seed: int = 0,
    permutations: int = 512,
) -> dict[str, Any]:
    """Settlement helper: attribute multi-solver Tissue DAG value across constituent nodes."""
    node_list = list(nodes)
    res = shapley_values(node_list, dag_value_fn, seed=seed, permutations=permutations)
    if res["status"] != "ANSWER":
        return {
            "values": {},
            "normalized_shares": {},
            "efficiency_sum": 0.0,
            "grand_coalition_value": 0.0,
            "empty_value": 0.0,
            "exact": False,
            "method": "abstained",
            "reason": "; ".join(res["missing"]),
            "authority_created": False,
        }
    vals = res["output"]["values"]
    eff_sum = float(res["output"]["efficiency_sum"])
    v_empty = float(res["certificate"]["v_empty"])
    v_grand = float(res["certificate"]["v_grand"])
    if abs(eff_sum) <= 1e-12:
        norm = {k: 0.0 for k in vals}
    else:
        norm = {k: float(v / eff_sum) for k, v in vals.items()}
    return {
        "values": vals,
        "normalized_shares": norm,
        "efficiency_sum": eff_sum,
        "grand_coalition_value": v_grand,
        "empty_value": v_empty,
        "exact": bool(res["output"]["exact"]),
        "method": res["certificate"]["method"],
        "authority_created": False,
    }


def verify_shapley(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "values", "efficiency_sum", "exact"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "shapley":
        return {"shape": False}
    players = spec.get("players")
    cvals = spec.get("coalition_values")
    if (
        not isinstance(players, list)
        or not (1 <= len(players) <= _MAX_SHAPLEY_PLAYERS)
        or len(set(players)) != len(players)
        or any(not isinstance(p, str) or not p for p in players)
        or type(output["exact"]) is not bool
        or not _is_finite_num(output["efficiency_sum"])
    ):
        return {"types": False}
    vals = output.get("values")
    if (
        not isinstance(vals, dict)
        or set(vals) != set(players)
        or any(not _is_finite_num(v) for v in vals.values())
    ):
        return {"values_shape": False}

    v_fn, err = _make_value_fn(sorted(players), cvals)
    if v_fn is None or err is not None:
        return {"coalitions_valid": False}
    plist = sorted(players)
    v_empty = v_fn(frozenset())
    v_grand = v_fn(frozenset(plist))
    eff_re = sum(float(vals[p]) for p in plist)
    eff_ok = (
        math.isclose(float(output["efficiency_sum"]), eff_re, rel_tol=1e-7, abs_tol=1e-9)
        and math.isclose(eff_re, v_grand - v_empty, rel_tol=1e-6, abs_tol=1e-8)
    )

    if len(plist) <= _MAX_SHAPLEY_EXACT:
        if output["exact"] is not True:
            return {"exact_flag": False}
        # Independent exact recomputation via subset marginal formula.
        n = len(plist)
        fact = [math.factorial(k) for k in range(n + 1)]
        expected: dict[str, float] = {}
        for i, p in enumerate(plist):
            others = [q for q in plist if q != p]
            phi = 0.0
            for r in range(n):
                w = (fact[r] * fact[n - r - 1]) / fact[n]
                for comb in itertools.combinations(others, r):
                    s = frozenset(comb)
                    phi += w * (v_fn(s | {p}) - v_fn(s))
            expected[p] = phi
        values_ok = all(
            math.isclose(float(vals[p]), expected[p], rel_tol=1e-6, abs_tol=1e-8) for p in plist
        )
        # Verify dummy/null-player axiom independently.
        null_ok = True
        for p in plist:
            others = [q for q in plist if q != p]
            is_null = all(
                abs(v_fn(frozenset(comb) | {p}) - v_fn(frozenset(comb))) <= 1e-12
                for r in range(n)
                for comb in itertools.combinations(others, r)
            )
            if is_null and abs(float(vals[p])) > 1e-8:
                null_ok = False
        return {
            "efficiency_axiom": eff_ok,
            "values_exact": values_ok,
            "null_player_axiom": null_ok,
        }

    # MC replay check for n > 10.
    seed = spec.get("seed", 0)
    perms = spec.get("permutations", 512)
    re = shapley_values(plist, cvals, seed=seed, permutations=perms)
    if re["status"] != "ANSWER":
        return {"mc_replay": False}
    return {
        "exact_flag": output["exact"] is False,
        "efficiency_axiom": eff_ok,
        "values_match_seed": all(
            math.isclose(float(vals[p]), float(re["output"]["values"][p]), rel_tol=1e-6, abs_tol=1e-8)
            for p in plist
        ),
    }


# ------------------------------------------------------------------ 4. Dominant-Resource Fairness (DRF)
def dominant_resource_fairness(
    demands: list[list[float]],
    capacities: list[float],
    *,
    names: list[str] | None = None,
    max_units: list[float] | None = None,
) -> dict[str, Any]:
    """Progressive water-filling DRF allocation across organs / agents."""
    if not isinstance(capacities, (list, tuple)) or not (1 <= len(capacities) <= 32):
        return _abstain("capacities must be 1..32 positive numbers")
    if any(not _is_finite_num(c) or float(c) <= 0.0 for c in capacities):
        return _abstain("all capacities must be strictly positive finite numbers")
    caps = [float(c) for c in capacities]
    m = len(caps)
    if not isinstance(demands, (list, tuple)) or not (1 <= len(demands) <= 64):
        return _abstain("demands must be 1..64 resource vectors")
    n = len(demands)
    dmat: list[list[float]] = []
    for row in demands:
        if not isinstance(row, (list, tuple)) or len(row) != m or any(not _is_finite_num(v) or float(v) < 0.0 for v in row):
            return _abstain("each demand vector must match len(capacities) with non-negative values")
        dmat.append([float(v) for v in row])

    if names is None:
        agent_names = [f"organ_{i}" for i in range(n)]
    else:
        if not isinstance(names, (list, tuple)) or len(names) != n or len(set(names)) != n or any(not isinstance(s, str) or not s for s in names):
            return _abstain("names must match len(demands) with unique non-empty strings")
        agent_names = list(names)

    unit_caps: list[float | None]
    if max_units is None:
        unit_caps = [None] * n
    else:
        if not isinstance(max_units, (list, tuple)) or len(max_units) != n or any(not _is_finite_num(u) or float(u) < 0.0 for u in max_units):
            return _abstain("max_units must match len(demands) with non-negative values")
        unit_caps = [float(u) for u in max_units]

    dom_demand = [max(dmat[i][r] / caps[r] for r in range(m)) for i in range(n)]
    alloc = [0.0] * n
    used = [0.0] * m
    active = {i for i in range(n) if dom_demand[i] > 0.0 and (unit_caps[i] is None or unit_caps[i] > 0.0)}
    bottleneck = 0

    while active:
        rem = [max(0.0, caps[r] - used[r]) for r in range(m)]
        # Max dominant share increase allowed by each resource.
        best_ds = float("inf")
        tight_r = 0
        for r in range(m):
            rate = sum(dmat[i][r] / dom_demand[i] for i in active)
            if rate > 0.0:
                ds = rem[r] / rate
                if ds < best_ds - 1e-15:
                    best_ds = ds
                    tight_r = r
        # Check if any agent hits max_units cap before resource saturates.
        capped_agents: list[int] = []
        best_cap_ds = float("inf")
        for i in sorted(active):
            cap_i = unit_caps[i]
            if cap_i is not None:
                rem_u = cap_i - alloc[i]
                ds_i = rem_u * dom_demand[i]
                if ds_i <= best_ds + 1e-12:
                    if ds_i < best_cap_ds - 1e-15:
                        best_cap_ds = ds_i
                        capped_agents = [i]
                    elif abs(ds_i - best_cap_ds) <= 1e-15:
                        capped_agents.append(i)
        if capped_agents and best_cap_ds < best_ds:
            for i in active:
                alloc[i] += best_cap_ds / dom_demand[i]
            for r in range(m):
                used[r] = sum(alloc[i] * dmat[i][r] for i in range(n))
            for i in capped_agents:
                active.remove(i)
        else:
            if not math.isfinite(best_ds):
                break
            for i in active:
                alloc[i] += best_ds / dom_demand[i]
            for r in range(m):
                used[r] = sum(alloc[i] * dmat[i][r] for i in range(n))
            bottleneck = tight_r
            break
    else:
        # Pick tightest utilized resource when all agents capped.
        bottleneck = max(range(m), key=lambda r: used[r] / caps[r])

    dom_shares = [alloc[i] * dom_demand[i] for i in range(n)]
    output = {
        "mode": "drf",
        "allocations": {agent_names[i]: float(alloc[i]) for i in range(n)},
        "dominant_shares": {agent_names[i]: float(dom_shares[i]) for i in range(n)},
        "bottleneck_resource": int(bottleneck),
    }
    certificate = {
        "mode": "drf",
        "resource_utilization": [float(used[r] / caps[r]) for r in range(m)],
        "dominant_resources": [int(max(range(m), key=lambda r: dmat[i][r] / caps[r])) for i in range(n)],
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


def verify_drf(spec: dict[str, Any], output: dict[str, Any], cert: dict[str, Any]) -> dict[str, bool]:
    req = {"mode", "allocations", "dominant_shares", "bottleneck_resource"}
    if not isinstance(output, dict) or set(output) != req or output.get("mode") != "drf":
        return {"shape": False}
    demands = spec.get("demands")
    caps = spec.get("capacities")
    names = spec.get("names")
    max_units = spec.get("max_units")
    re = dominant_resource_fairness(demands, caps, names=names, max_units=max_units)
    if re["status"] != "ANSWER":
        return {"inputs": False}
    agent_names = list(re["output"]["allocations"])
    allocs = output.get("allocations")
    dshares = output.get("dominant_shares")
    bneck = output.get("bottleneck_resource")
    if (
        not isinstance(allocs, dict) or set(allocs) != set(agent_names)
        or not isinstance(dshares, dict) or set(dshares) != set(agent_names)
        or type(bneck) is not int or not (0 <= bneck < len(caps))
        or any(not _is_finite_num(v) or float(v) < -1e-9 for v in allocs.values())
        or any(not _is_finite_num(v) or float(v) < -1e-9 for v in dshares.values())
    ):
        return {"types": False}

    # Independent capacity feasibility & saturation checks.
    m = len(caps)
    used = [sum(float(allocs[nm]) * float(demands[i][r]) for i, nm in enumerate(agent_names)) for r in range(m)]
    feasible = all(used[r] <= float(caps[r]) + 1e-7 for r in range(m))
    dom_ok = all(
        math.isclose(
            float(dshares[nm]),
            float(allocs[nm]) * max(float(demands[i][r]) / float(caps[r]) for r in range(m)),
            rel_tol=1e-6,
            abs_tol=1e-8,
        )
        for i, nm in enumerate(agent_names)
    )
    alloc_exact = all(
        math.isclose(float(allocs[nm]), float(re["output"]["allocations"][nm]), rel_tol=1e-6, abs_tol=1e-8)
        for nm in agent_names
    )
    bneck_ok = bneck == re["output"]["bottleneck_resource"]
    # Equal dominant share across uncapped active agents.
    active_shares = [
        float(dshares[nm])
        for i, nm in enumerate(agent_names)
        if max(float(demands[i][r]) / float(caps[r]) for r in range(m)) > 0.0
        and (max_units is None or float(allocs[nm]) < float(max_units[i]) - 1e-7)
    ]
    fair_ok = (max(active_shares) - min(active_shares) <= 1e-6) if active_shares else True
    return {
        "capacity_feasible": feasible,
        "dominant_shares_exact": dom_ok,
        "allocations_exact": alloc_exact,
        "bottleneck_exact": bneck_ok,
        "dominant_share_equalized": fair_ok,
    }


def aggregate_social_shapley_drf(mode: str, spec: dict[str, Any]) -> dict[str, Any]:
    """Dispatch helper for #27 Schulze, Kemeny-Young, Shapley, and DRF."""
    if not isinstance(spec, dict):
        return _abstain("spec must be a dict")
    if mode == "schulze":
        return schulze_ranking(spec.get("ballots"), spec.get("candidates"))
    if mode == "kemeny_young":
        return kemeny_young_ranking(
            spec.get("ballots"),
            spec.get("candidates"),
            max_exact_candidates=spec.get("max_exact_candidates", _MAX_KEMENY_EXACT),
        )
    if mode == "shapley":
        return shapley_values(
            spec.get("players"),
            spec.get("coalition_values"),
            seed=spec.get("seed", 0),
            permutations=spec.get("permutations", 512),
        )
    if mode == "drf":
        return dominant_resource_fairness(
            spec.get("demands"),
            spec.get("capacities"),
            names=spec.get("names"),
            max_units=spec.get("max_units"),
        )
    return _abstain(f"unsupported social_choice_shapley mode: {mode!r}")
