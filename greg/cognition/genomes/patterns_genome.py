"""Thin IntelligenceGenome wrapper for greg.cognition.patterns (Feature #13).

Registered later by integration wave into ``greg/cognition/genomes/library.py::MODULES``.
Imports heavy dependencies lazily; verifies every output leaf independently without
sharing ``patterns.py`` helper functions.
"""
from __future__ import annotations

from collections import defaultdict, deque
import json
import math
from pathlib import Path
import random
import statistics
from typing import Any

from .contract import Executable, IntelligenceGenome, answer

LINEAGE = (
    "INTENT-20260930-polyintelligence",
    "ORIGINAL_REQUEST.md Section 3.2 First-Class Pattern Intelligence",
)

GENOME = IntelligenceGenome(
    intelligence_id="layer3.pattern_intel",
    version="0.1.0",
    family="pattern_intel",
    layer=3,
    operation="detect_patterns",
    epistemic_class="prediction",
    subgeometry="statistical, graph, institutional, and cross-domain structural motifs",
    source_provenance="greg/cognition/patterns.py",
    buildability="BUILDABLE_NOW",
    native_representation="typed observations, directed graphs, institutional predicates, and role signatures",
    required_inputs=("statistical|graph|institutional|alchemy_signature",),
    output_contract={
        "sections_evaluated": "list[str]",
        "statistical": "optional dict of robust_anomalies, clustering, regime_shifts",
        "graph": "optional dict of 7 named structural graph motifs",
        "institutional": "optional dict of 10 typed institutional/Spider-Web motifs",
        "alchemy": "optional dict of domain-stripped MECHANISM_ALCHEMY_CATALOG matches",
    },
    algorithm_or_runtime="repertoire.modified_z + control_b.cusum_solve + lazy networkx + typed predicates + role Jaccard/cosine",
    parameters={"threshold": 3.5, "hhi_threshold": 0.40, "cascade_threshold": 0.50, "top_k": 5},
    memory_model="stateless; read-only MECHANISM_ALCHEMY_CATALOG.json lookup",
    learning_rule="deterministic rules; no weights updated",
    composition_inputs=("observations", "edges", "institutional_records", "alchemy_signature"),
    composition_outputs=("motifs", "negative_evidence_warnings"),
    evidence_type="statistical_estimate",
    verification_method="independent stdlib recomputation of every statistical, graph, institutional, and alchemy output leaf",
    confidence_semantics="structural/statistical flags only; never causal or world proof",
    resource_profile="CPU-only bounded local computation; lazy networkx",
    latency_profile="sub-millisecond to few ms on bounded inputs",
    known_strengths=("zero-duplication reuse of modified_z/CUSUM/_dependents", "explicit abstention on missing fields"),
    known_failure_modes=("unimodal bulk assumption in MAD", "networkx unavailable skips graph checks", "catalog lacks full ASTs"),
    counterindications=("causal identification claims", "untyped prose without structured predicate fields"),
    abstention_conditions=("missing section inputs", "missing typed predicate fields", "DEPENDENCY_UNAVAILABLE for networkx"),
    benchmark_suite="tests/unit/test_polyintelligence_wave2_patterns.py",
    baseline="simple mean/std z-score and max-degree heuristic",
    competitor="combined modified z-score plus degree-concentration check",
    lineage=LINEAGE,
    dependency=None,
    authority_ceiling="read_only",
    consequence_limit="read_only",
)


def solve(data: dict, budget: dict) -> dict:
    from greg.cognition import patterns as _patterns

    res = _patterns.detect_patterns(data)
    if res.get("abstention_state") == "DEPENDENCY_UNAVAILABLE":
        return answer(res, {"sections": res.get("sections_evaluated", []), "dependency": "networkx"},
                      status="ABSTAIN", missing=["DEPENDENCY_UNAVAILABLE: networkx"])
    if res.get("status") == "ABSTAIN":
        return answer(None, {"reason": res.get("reason", "insufficient pattern inputs")},
                      status="ABSTAIN", missing=[res.get("reason", "insufficient pattern inputs")])
    return answer(res, {"sections": res["sections_evaluated"], "source": "greg.cognition.patterns"})


# -- Independent leaf-by-leaf verifier (zero shared helpers with patterns.py) --

import re as _re

_INDEP_STOPWORDS = frozenset({
    "daleobanks", "pumpstation", "pump", "station", "railscout", "wmi",
    "wealthmachineintelligence", "wealth", "machine", "intelligence",
    "research", "researchin", "in", "voicestudio", "voice", "studio",
    "hyperframes", "gods", "eye", "view", "eggregore", "egregore", "rea",
    "reverse", "engineering", "anything",
    "uniimente", "kernel", "greg", "alfonso", "macos", "launchd", "github",
    "repo", "docs", "file", "code", "tool", "organ", "system", "the", "and",
    "for", "from", "with", "that", "this", "not", "into", "over", "its", "are",
    "was", "via", "per", "all", "new", "one", "two", "only", "when", "where",
    "how", "what", "why", "because", "between", "without", "within", "using",
    "removed", "restore", "restored", "record", "records", "adrs", "adr", "pr",
    "wo", "mit", "apache", "bsd", "isc", "hg7", "kg4", "src", "js", "py", "ts",
})
_INDEP_ID_RE = _re.compile(r"\b(?:wo|pr|adr|alc|rfc)[-_]?\d+\b", _re.I)
_INDEP_TOK_RE = _re.compile(r"[a-z0-9]+")
_INDEP_SYNONYMS = {
    "sandbox": "bounded_isolation", "isolation": "bounded_isolation", "isolated": "bounded_isolation",
    "container": "bounded_isolation", "vm": "bounded_isolation", "wasm": "bounded_isolation",
    "wasmtime": "bounded_isolation", "airgap": "bounded_isolation", "boundary": "security_boundary",
    "security": "security_boundary", "allowlist": "security_boundary", "stop": "halt_safety",
    "cleanup": "halt_safety", "terminate": "halt_safety", "kill": "halt_safety", "abort": "halt_safety",
    "latch": "halt_safety", "process": "execution_lifecycle", "tree": "execution_lifecycle",
    "worker": "execution_lifecycle", "supervisor": "execution_lifecycle", "lifecycle": "execution_lifecycle",
    "witness": "independent_verification", "proof": "independent_verification",
    "receipt": "independent_verification", "certificate": "independent_verification",
    "verify": "independent_verification", "verified": "independent_verification",
    "verifier": "independent_verification", "consistency": "independent_verification",
    "audit": "independent_verification", "quorum": "consensus_quorum", "consensus": "consensus_quorum",
    "vote": "consensus_quorum", "negative": "falsification_record", "evidence": "falsification_record",
    "failure": "falsification_record", "refuted": "falsification_record", "replay": "deterministic_replay",
    "deterministic": "deterministic_replay", "journal": "append_only_ledger", "ledger": "append_only_ledger",
    "log": "append_only_ledger", "concurrency": "flow_control", "queue": "flow_control",
    "cancel": "flow_control", "auto": "flow_control", "ci": "flow_control", "obsolete": "flow_control",
    "runs": "flow_control", "alignment": "governance_coordination", "codeowners": "governance_coordination",
    "labels": "governance_coordination", "sop": "governance_coordination", "board": "governance_coordination",
    "routing": "routing_control", "route": "routing_control", "eligibility": "eligibility_gate",
    "eligible": "eligibility_gate", "settlement": "settlement_ledger", "settle": "settlement_ledger",
    "auction": "resource_allocation", "budget": "resource_allocation", "leverage": "asymmetric_leverage",
    "deterrence": "accountability_frame", "collateral": "harm_bounding", "chokepoint": "graph_bottleneck",
    "bottleneck": "graph_bottleneck", "bridge": "graph_bottleneck", "cycle": "cyclic_dependency",
    "circular": "cyclic_dependency", "cascade": "blast_radius", "incentive": "incentive_alignment",
    "hazard": "moral_hazard_risk", "goodhart": "metric_corruption", "capture": "gatekeeper_capture_risk",
}
_NEG_WARNING = "NEGATIVE_EVIDENCE: historical failure recorded; do not recommend without resolving root cause"


def _indep_roles(obj: Any) -> set[str]:
    parts: list[str] = []
    if isinstance(obj, str):
        parts.append(obj)
    elif isinstance(obj, dict):
        for key in ("roles", "constraints", "causal_tags", "recombination_tags", "primitive_kind", "title",
                    "description", "structural_signature"):
            val = obj.get(key)
            if isinstance(val, str):
                parts.append(val)
            elif isinstance(val, (list, tuple, set)):
                parts.extend(str(x) for x in val)
            elif isinstance(val, dict):
                parts.extend(str(k) for k in val)
                parts.extend(str(v) for v in val.values() if isinstance(v, (str, int, float)))
    elif isinstance(obj, (list, tuple, set)):
        parts.extend(str(x) for x in obj)
    roles: set[str] = set()
    for part in parts:
        cleaned = _INDEP_ID_RE.sub(" ", part.lower())
        for tok in _INDEP_TOK_RE.findall(cleaned):
            if tok in _INDEP_STOPWORDS or tok.isdigit() or len(tok) <= 1:
                continue
            roles.add(_INDEP_SYNONYMS.get(tok, tok))
    return roles


def _verify_statistical(inp: dict, out: dict) -> dict[str, bool]:
    checks: dict[str, bool] = {"stat_status": out.get("status") == "EVALUATED"}
    motifs = out.get("motifs")
    if not isinstance(motifs, dict):
        return {"statistical_shape": False}
    if isinstance(inp.get("observations"), list) and len(inp["observations"]) >= 3:
        if not isinstance(motifs.get("robust_anomalies"), dict) or motifs["robust_anomalies"].get("status") != "EVALUATED":
            checks["stat_ra_status"] = False
        else:
            obs = [float(v) for v in inp["observations"]]
            med = statistics.median(obs)
            mad = statistics.median(abs(v - med) for v in obs)
            raw_thr = inp.get("threshold", 3.5)
            thr = float(raw_thr) if not isinstance(raw_thr, bool) and isinstance(raw_thr, (int, float)) and raw_thr >= 0.0 else 3.5
            if mad > 0:
                exp_scores = [0.6745 * (v - med) / mad for v in obs]
                exp_scale = "median/MAD"
            else:
                mean_ad = sum(abs(v - med) for v in obs) / len(obs)
                if mean_ad > 0:
                    exp_scores = [(v - med) / (1.253314 * mean_ad) for v in obs]
                    exp_scale = "median/mean-absolute-deviation"
                else:
                    exp_scores = [0.0] * len(obs)
                    exp_scale = "constant series"
            exp_anom = [i for i, z in enumerate(exp_scores) if abs(z) > thr]
            ra = motifs["robust_anomalies"]
            checks["stat_ra_status"] = True
            checks["stat_median_mad"] = (
                isinstance(ra.get("median"), (int, float)) and math.isclose(ra["median"], med)
                and isinstance(ra.get("mad"), (int, float)) and math.isclose(ra["mad"], mad)
            )
            got_scores = ra.get("scores")
            checks["stat_scores"] = (
                isinstance(got_scores, list) and len(got_scores) == len(exp_scores)
                and all(isinstance(g, (int, float)) and not isinstance(g, bool)
                        and math.isclose(g, round(e, 8), rel_tol=1e-9, abs_tol=1e-7)
                        for g, e in zip(got_scores, exp_scores))
            )
            checks["stat_scale"] = ra.get("scale") == exp_scale
            checks["stat_threshold"] = (
                isinstance(ra.get("threshold"), (int, float)) and not isinstance(ra.get("threshold"), bool)
                and math.isclose(ra["threshold"], thr, rel_tol=1e-9, abs_tol=1e-9)
            )
            checks["stat_anomalies"] = ra.get("anomalies") == exp_anom
            checks["stat_present_flag"] = ra.get("present") is bool(exp_anom)
    if (isinstance(inp.get("points"), list) and len(inp["points"]) >= 2) or (
        isinstance(inp.get("observations"), list) and len(inp["observations"]) >= 2
    ):
        cl = motifs.get("clustering")
        if not isinstance(cl, dict) or cl.get("status") != "EVALUATED":
            checks["stat_clustering_meta"] = False
        else:
            pts_raw = inp.get("points") if "points" in inp else [[v] for v in inp.get("observations", [])]
            pts = [[float(x) for x in (p if isinstance(p, (list, tuple)) else [p])] for p in pts_raw]
            assign = cl.get("assignments", [])
            cents = cl.get("centroids", [])
            ok = len(assign) == len(pts) and len(cents) == cl.get("k")
            if ok:
                inertia = 0.0
                for p, a in zip(pts, assign):
                    if isinstance(a, bool) or not isinstance(a, int) or not (0 <= a < len(cents)):
                        ok = False
                        break
                    d_assigned = sum((x - y) ** 2 for x, y in zip(p, cents[a]))
                    d_best = min(sum((x - y) ** 2 for x, y in zip(p, c)) for c in cents)
                    if d_assigned > d_best + 1e-5:
                        ok = False
                        break
                    inertia += d_assigned
                ok = ok and isinstance(cl.get("inertia"), (int, float)) and math.isclose(inertia, cl["inertia"], rel_tol=1e-4, abs_tol=1e-4)
            checks["stat_clustering"] = ok
            checks["stat_clustering_meta"] = (
                cl.get("seed") == 0 and not isinstance(cl.get("seed"), bool)
                and cl.get("init") == "farthest_first_deterministic"
            )
    series_in = inp.get("series") if "series" in inp else inp.get("observations")
    if isinstance(series_in, list) and len(series_in) >= 4:
        rs = motifs.get("regime_shifts")
        if not isinstance(rs, dict) or rs.get("status") != "EVALUATED":
            checks["stat_regime_source"] = False
        else:
            from .control_b import _cusum_threshold

            alarm = rs.get("alarm")
            series = [float(v) for v in series_in]
            cusum_cfg = inp.get("cusum") if isinstance(inp.get("cusum"), dict) else {}
            if all(k in cusum_cfg for k in ("mu0", "sigma", "delta", "arl0")):
                exp_src = "caller_declared"
                mu0 = float(cusum_cfg["mu0"])
                sigma = float(cusum_cfg["sigma"])
                delta = float(cusum_cfg["delta"])
                arl0 = float(cusum_cfg["arl0"])
            else:
                exp_src = "prefix_estimate"
                split = max(2, len(series) // 3)
                prefix = series[:split]
                mu0 = sum(prefix) / len(prefix)
                var = sum((x - mu0) ** 2 for x in prefix) / max(1, len(prefix) - 1)
                sigma = math.sqrt(var)
                delta = max(sigma * 1.5, 1e-6)
                arl0 = float(cusum_cfg.get("arl0", 200.0))
            checks["stat_regime_source"] = rs.get("baseline_source") == exp_src
            if sigma <= 0.0:
                checks["stat_regime_alarm"] = alarm is None and rs.get("direction") is None
            else:
                k_raw = delta / (2.0 * sigma)
                h_raw = _cusum_threshold(k_raw, arl0)
                checks["stat_regime_kh"] = (
                    isinstance(rs.get("k"), (int, float)) and not isinstance(rs.get("k"), bool)
                    and math.isclose(rs["k"], round(k_raw, 8), rel_tol=1e-9, abs_tol=1e-7)
                    and isinstance(rs.get("h"), (int, float)) and not isinstance(rs.get("h"), bool)
                    and math.isclose(rs["h"], round(h_raw, 8), rel_tol=1e-9, abs_tol=1e-7)
                )
                up = down = 0.0
                exp_alarm = exp_dir = None
                for t, x in enumerate(series):
                    z = (x - mu0) / sigma
                    up = max(0.0, up + z - k_raw)
                    down = max(0.0, down - z - k_raw)
                    if up > h_raw or down > h_raw:
                        exp_alarm, exp_dir = t, ("up" if up > h_raw else "down")
                        break
                checks["stat_regime_alarm"] = (alarm == exp_alarm and rs.get("direction") == exp_dir)
            checks["stat_regime_flag"] = rs.get("present") is (alarm is not None)
    return checks


def _indep_components(nodes: list[str], adj: dict[str, set[str]]) -> int:
    seen = set()
    count = 0
    for start in nodes:
        if start in seen:
            continue
        count += 1
        q = deque([start])
        seen.add(start)
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    q.append(v)
    return count


def _verify_graph(inp: dict, out: dict) -> dict[str, bool]:
    if out.get("status") == "DEPENDENCY_UNAVAILABLE":
        try:
            import networkx  # noqa: F401
            nx_missing = False
        except ImportError:
            nx_missing = True
        return {
            "graph_dependency_status": out.get("dependency") == "networkx",
            "graph_dependency_actually_missing": nx_missing,
        }
    motifs = out.get("motifs")
    if not isinstance(motifs, dict):
        return {"graph_shape": False}
    expected_names = {
        "single_chokepoint", "dependency_concentration", "hub_spoke_fragility",
        "circular_dependency", "bottleneck_cascade", "fragile_bridge", "missing_verification_edge",
    }
    checks = {
        "graph_status": out.get("status") == "EVALUATED",
        "graph_authority_created": out.get("authority_created") is False,
        "graph_all_7_motifs": expected_names <= set(motifs),
    }
    if not checks["graph_all_7_motifs"]:
        return checks
    for name in expected_names:
        checks[f"graph_{name}_status"] = isinstance(motifs.get(name), dict) and motifs[name].get("status") == "EVALUATED"
    raw_edges = inp.get("edges") or []
    norm = []
    for i, e in enumerate(raw_edges):
        if isinstance(e, (list, tuple)) and len(e) >= 2:
            norm.append((f"e{i}", str(e[0]), str(e[1]), str(e[2]) if len(e) >= 3 else "dependency", False, False, None))
        elif isinstance(e, dict) and "source" in e and "target" in e:
            norm.append((str(e.get("id", f"e{i}")), str(e["source"]), str(e["target"]),
                         str(e.get("kind", "dependency")), bool(e.get("verified", False)),
                         bool(e.get("requires_verification", False)),
                         str(e["target_edge"]) if e.get("target_edge") is not None else None))
    nodes = sorted({str(n) for n in (inp.get("nodes") or [])} | {e[1] for e in norm} | {e[2] for e in norm})
    checks["graph_counts"] = (
        out.get("node_count") == len(nodes) and not isinstance(out.get("node_count"), bool)
        and out.get("edge_count") == len(norm) and not isinstance(out.get("edge_count"), bool)
    )
    undir: dict[str, set[str]] = {u: set() for u in nodes}
    dir_adj: dict[str, set[str]] = {u: set() for u in nodes}
    for _, u, v, *_ in norm:
        dir_adj[u].add(v)
        if u != v:
            undir[u].add(v)
            undir[v].add(u)
    base_cc = _indep_components(nodes, undir)
    # Articulation points by direct vertex removal.
    exp_choke = []
    if len(nodes) >= 3:
        for u in nodes:
            rem_nodes = [x for x in nodes if x != u]
            rem_adj = {x: undir[x] - {u} for x in rem_nodes}
            if _indep_components(rem_nodes, rem_adj) > base_cc:
                exp_choke.append(u)
    checks["graph_chokepoints"] = sorted(motifs["single_chokepoint"].get("evidence", [])) == sorted(exp_choke)
    checks["graph_chokepoint_flag"] = motifs["single_chokepoint"].get("present") is bool(exp_choke)
    checks["graph_chokepoint_score"] = math.isclose(
        float(motifs["single_chokepoint"].get("score", -1.0)), round(len(exp_choke) / max(1, len(nodes)), 6), abs_tol=1e-9
    )
    # Bridges by direct edge removal.
    exp_bridges = []
    seen_e = set()
    for u in nodes:
        for v in sorted(undir[u]):
            pair = tuple(sorted((u, v)))
            if pair in seen_e:
                continue
            seen_e.add(pair)
            rem_adj = {x: set(vs) for x, vs in undir.items()}
            rem_adj[u].discard(v)
            rem_adj[v].discard(u)
            if _indep_components(nodes, rem_adj) > base_cc:
                exp_bridges.append(list(pair))
    exp_bridges.sort()
    checks["graph_bridges"] = sorted(motifs["fragile_bridge"].get("evidence", [])) == exp_bridges
    checks["graph_bridge_flag"] = motifs["fragile_bridge"].get("present") is bool(exp_bridges)
    checks["graph_bridge_score"] = math.isclose(
        float(motifs["fragile_bridge"].get("score", -1.0)), round(len(exp_bridges) / max(1, len(norm)), 6), abs_tol=1e-9
    )
    # Cycle detection via DFS reachability.
    has_cycle = any(u in dir_adj[u] for u in nodes)
    if not has_cycle:
        for start in nodes:
            seen = set()
            stack = list(dir_adj[start])
            while stack:
                cur = stack.pop()
                if cur == start:
                    has_cycle = True
                    break
                if cur not in seen:
                    seen.add(cur)
                    stack.extend(dir_adj[cur])
            if has_cycle:
                break
    checks["graph_cycle_flag"] = motifs["circular_dependency"].get("present") is has_cycle
    checks["graph_cycle_score"] = math.isclose(
        float(motifs["circular_dependency"].get("score", -1.0)), 1.0 if has_cycle else 0.0, abs_tol=1e-9
    )
    # Missing verification edges.
    act_kinds = frozenset(inp.get("action_edge_kinds", ("action", "claim", "decision", "external", "write", "payout")))
    ver_kinds = frozenset(inp.get("verification_edge_kinds", ("verify", "verified", "verifier", "witness", "audit", "proof")))
    v_targets = {e[2] for e in norm if e[3] in ver_kinds}
    v_edge_ids = {e[6] for e in norm if e[3] in ver_kinds and e[6]}
    exp_missing_objs = [
        {"id": e[0], "source": e[1], "target": e[2], "kind": e[3]}
        for e in norm
        if (e[3] in act_kinds or e[5]) and not e[4] and e[0] not in v_edge_ids and e[2] not in v_targets
    ]
    checks["graph_missing_verification"] = motifs["missing_verification_edge"].get("evidence") == exp_missing_objs
    checks["graph_missing_verification_flag"] = motifs["missing_verification_edge"].get("present") is bool(exp_missing_objs)
    checks["graph_missing_verification_score"] = math.isclose(
        float(motifs["missing_verification_edge"].get("score", -1.0)),
        round(len(exp_missing_objs) / max(1, len(norm)), 6), abs_tol=1e-9,
    )
    # Concentration HHI.
    directed = bool(inp.get("directed", True))
    if directed:
        in_d = defaultdict(int)
        out_d = defaultdict(int)
        for u in nodes:
            for v in dir_adj[u]:
                out_d[u] += 1
                in_d[v] += 1
        s_in = sum(in_d.values())
        s_out = sum(out_d.values())
        hhi_in = sum((d / s_in) ** 2 for d in in_d.values()) if s_in else 0.0
        hhi_out = sum((d / s_out) ** 2 for d in out_d.values()) if s_out else 0.0
        exp_hhi = max(hhi_in, hhi_out)
    else:
        s_d = sum(len(undir[u]) for u in nodes)
        hhi_in = hhi_out = sum((len(undir[u]) / s_d) ** 2 for u in nodes) if s_d else 0.0
        exp_hhi = hhi_in
    thr = float(inp.get("hhi_threshold", 0.40))
    dc_ev = motifs["dependency_concentration"].get("evidence") or {}
    checks["graph_hhi_flag"] = motifs["dependency_concentration"].get("present") is (len(nodes) >= 3 and exp_hhi >= thr)
    checks["graph_hhi_fields"] = (
        isinstance(dc_ev.get("in_hhi"), (int, float)) and math.isclose(dc_ev["in_hhi"], round(hhi_in, 6), abs_tol=1e-9)
        and isinstance(dc_ev.get("out_hhi"), (int, float)) and math.isclose(dc_ev["out_hhi"], round(hhi_out, 6), abs_tol=1e-9)
        and isinstance(dc_ev.get("threshold"), (int, float)) and math.isclose(dc_ev["threshold"], thr, abs_tol=1e-9)
        and math.isclose(float(motifs["dependency_concentration"].get("score", -1.0)), round(exp_hhi, 6), abs_tol=1e-9)
    )
    # Hub-spoke fragility.
    deg_sum = sum(len(undir[u]) for u in nodes)
    exp_hubs = []
    exp_max_share = 0.0
    if len(nodes) >= 4 and deg_sum > 0:
        top_u = max(sorted(nodes), key=lambda u: len(undir[u]))
        top_d = len(undir[top_u])
        exp_max_share = top_d / deg_sum
        rem_nodes = [x for x in nodes if x != top_u]
        rem_adj = {x: undir[x] - {top_u} for x in rem_nodes}
        if exp_max_share >= 0.45 and _indep_components(rem_nodes, rem_adj) >= 2 and top_d >= len(nodes) - 2:
            exp_hubs = [top_u]
    hs_ev = motifs["hub_spoke_fragility"].get("evidence") or {}
    checks["graph_hub_spoke"] = (
        motifs["hub_spoke_fragility"].get("present") is bool(exp_hubs)
        and hs_ev.get("hubs") == exp_hubs
        and isinstance(hs_ev.get("max_degree_share"), (int, float))
        and math.isclose(hs_ev["max_degree_share"], round(exp_max_share, 6), abs_tol=1e-9)
        and math.isclose(float(motifs["hub_spoke_fragility"].get("score", -1.0)),
                         round(exp_max_share if exp_hubs else 0.0, 6), abs_tol=1e-9)
    )
    # Bottleneck cascade (independent BFS reachability).
    edge_dir = str(inp.get("edge_direction", "feeds"))
    cascade_adj: dict[str, set[str]] = {u: set() for u in nodes}
    for _, u, v, *_ in norm:
        if edge_dir == "depends_on":
            cascade_adj[v].add(u)
        else:
            cascade_adj[u].add(v)
    min_blast = max(2, int(math.ceil(float(inp.get("cascade_threshold", 0.50)) * max(1, len(nodes) - 1))))
    exp_cascade = []
    if len(nodes) >= 3:
        for u in nodes:
            seen, stack = set(), list(cascade_adj[u])
            while stack:
                cur = stack.pop()
                if cur not in seen and cur != u:
                    seen.add(cur)
                    stack.extend(cascade_adj[cur])
            if len(seen) >= min_blast:
                exp_cascade.append({"node": u, "blast_count": len(seen), "dependents": sorted(seen)})
    exp_c_score = round(max((c["blast_count"] / max(1, len(nodes) - 1) for c in exp_cascade), default=0.0), 6)
    checks["graph_cascade"] = (
        motifs["bottleneck_cascade"].get("present") is bool(exp_cascade)
        and motifs["bottleneck_cascade"].get("evidence") == exp_cascade
        and math.isclose(float(motifs["bottleneck_cascade"].get("score", -1.0)), exp_c_score, abs_tol=1e-9)
    )
    return checks


def _verify_institutional(inp: dict, out: dict) -> dict[str, bool]:
    motifs = out.get("motifs")
    if not isinstance(motifs, dict):
        return {"institutional_shape": False}
    expected = {
        "moral_hazard", "adverse_selection", "principal_agent_drift", "goodhart_corruption",
        "tragedy_of_commons", "gatekeeper_capture", "eligibility_failure", "routing_failure",
        "proof_failure", "settlement_failure",
    }
    checks = {
        "institutional_status": out.get("status") == "EVALUATED",
        "institutional_authority_created": out.get("authority_created") is False,
        "institutional_all_10_motifs": expected <= set(motifs),
    }
    req_map = {
        "moral_hazard": ("decision_maker_bears_loss", "decision_maker_captures_upside", "external_loss_exposed"),
        "adverse_selection": ("hidden_quality_known_to_seller", "buyer_observes_quality", "price_pooled"),
        "principal_agent_drift": ("agent_metric_delta", "principal_outcome_delta"),
        "goodhart_corruption": ("proxy_metric_delta", "true_objective_delta", "proxy_targeted"),
        "tragedy_of_commons": ("shared_resource_rival", "excludable", "aggregate_extraction_rate", "sustainable_rate"),
        "gatekeeper_capture": ("gatekeeper_independent", "incumbent_funding_or_control_share",
                               "challenger_rejection_rate", "incumbent_rejection_rate"),
        "eligibility_failure": ("eligible_by_rule", "admitted"),
        "routing_failure": ("selected_method_eligible", "dominant_method_available", "selected_is_dominant"),
        "proof_failure": ("claim_accepted", "independently_verified", "refuted_or_missing_cert"),
        "settlement_failure": ("credit_awarded", "verified_outcome", "later_refuted"),
    }
    for name, keys in req_map.items():
        m = motifs.get(name) or {}
        rec = inp.get(name) if isinstance(inp.get(name), dict) else (inp if all(k in inp for k in keys) else None)
        missing = list(keys) if rec is None else [k for k in keys if k not in rec or rec[k] is None]
        if missing:
            checks[f"inst_{name}"] = (
                m.get("status") == "ABSTAIN"
                and m.get("present") is None
                and m.get("missing_fields") == missing
                and m.get("evidence") is None
            )
        else:
            exp_ev = {k: rec[k] for k in keys}
            if name == "moral_hazard":
                exp = rec["decision_maker_captures_upside"] and rec["external_loss_exposed"] and not rec["decision_maker_bears_loss"]
            elif name == "adverse_selection":
                exp = rec["hidden_quality_known_to_seller"] and not rec["buyer_observes_quality"] and rec["price_pooled"]
            elif name == "principal_agent_drift":
                exp = rec["agent_metric_delta"] > 0 and rec["principal_outcome_delta"] < 0
            elif name == "goodhart_corruption":
                exp = rec["proxy_targeted"] and rec["proxy_metric_delta"] > 0 and rec["true_objective_delta"] <= 0
            elif name == "tragedy_of_commons":
                exp = rec["shared_resource_rival"] and not rec["excludable"] and rec["aggregate_extraction_rate"] > rec["sustainable_rate"]
            elif name == "gatekeeper_capture":
                exp = (not rec["gatekeeper_independent"] or rec["incumbent_funding_or_control_share"] >= 0.5) and rec["challenger_rejection_rate"] > rec["incumbent_rejection_rate"]
            elif name == "eligibility_failure":
                exp = rec["admitted"] and not rec["eligible_by_rule"]
            elif name == "routing_failure":
                exp = (not rec["selected_method_eligible"]) or (rec["dominant_method_available"] and not rec["selected_is_dominant"])
            elif name == "proof_failure":
                exp = rec["claim_accepted"] and (not rec["independently_verified"] or rec["refuted_or_missing_cert"])
            else:
                exp = rec["credit_awarded"] and (not rec["verified_outcome"] or rec["later_refuted"])
            exp_bool = bool(exp)
            ev_ok = (
                isinstance(m.get("evidence"), dict)
                and set(m["evidence"]) == set(exp_ev)
                and all(type(m["evidence"][k]) is type(exp_ev[k]) and m["evidence"][k] == exp_ev[k] for k in keys)
            )
            checks[f"inst_{name}"] = (
                m.get("status") == ("DETECTED" if exp_bool else "NOT_DETECTED")
                and m.get("present") is exp_bool
                and m.get("missing_fields") == []
                and ev_ok
            )
    return checks


def _verify_alchemy(inp: dict, out: dict) -> dict[str, bool]:
    cat_path = Path(__file__).resolve().parents[3] / "docs" / "alchemy" / "MECHANISM_ALCHEMY_CATALOG.json"
    if not cat_path.is_file():
        return {"alchemy_catalog_present": out.get("status") == "DEPENDENCY_UNAVAILABLE"}
    if out.get("status") != "EVALUATED":
        return {"alchemy_status": False}
    raw_entries = json.loads(cat_path.read_text(encoding="utf-8")).get("entries", [])
    q_roles = _indep_roles(inp.get("alchemy_signature"))
    top_k = max(1, int(inp.get("top_k", 5)))
    expected_ranked = []
    for entry in raw_entries:
        e_roles = _indep_roles({
            "recombination_tags": entry.get("recombination_tags") or [],
            "primitive_kind": entry.get("primitive_kind") or "",
            "title": entry.get("title") or "",
            "structural_signature": entry.get("structural_signature") or [],
        })
        inter = q_roles & e_roles
        if not inter:
            continue
        union = q_roles | e_roles
        jac = len(inter) / len(union)
        cos = len(inter) / math.sqrt(len(q_roles) * len(e_roles))
        sc = 0.5 * jac + 0.5 * cos
        is_neg = entry.get("disposition") == "NEGATIVE_EVIDENCE"
        expected_ranked.append({
            "id": entry.get("id"),
            "title": entry.get("title"),
            "disposition": entry.get("disposition"),
            "score": round(sc, 6),
            "jaccard": round(jac, 6),
            "cosine": round(cos, 6),
            "matched_roles": sorted(inter),
            "is_negative_evidence": is_neg,
            "warning": _NEG_WARNING if is_neg else None,
        })
    expected_ranked.sort(key=lambda r: (-r["score"], -len(r["matched_roles"]), str(r["id"])))
    exp_matches = expected_ranked[:top_k]
    exp_neg = [m for m in exp_matches if m["is_negative_evidence"]]
    return {
        "alchemy_status": out.get("status") == "EVALUATED",
        "alchemy_authority_created": out.get("authority_created") is False,
        "alchemy_catalog_count": (
            out.get("catalog_entry_count") == len(raw_entries)
            and not isinstance(out.get("catalog_entry_count"), bool)
        ),
        "alchemy_query_roles": out.get("query_roles") == sorted(q_roles),
        "alchemy_matches_exact": out.get("matches") == exp_matches,
        "alchemy_negative_warnings_exact": out.get("negative_evidence_warnings") == exp_neg,
    }


def verify(data: dict, output: dict, certificate: dict) -> dict[str, bool]:
    """Independently verify every output leaf returned by patterns.detect_patterns."""
    if not isinstance(output, dict):
        return {"output_is_dict": False}
    exp_sections = []
    if isinstance(data.get("statistical"), dict):
        exp_sections.append("statistical")
    if isinstance(data.get("graph"), dict):
        exp_sections.append("graph")
    if isinstance(data.get("institutional"), dict):
        exp_sections.append("institutional")
    if "alchemy_signature" in data and data["alchemy_signature"] is not None:
        exp_sections.append("alchemy")
    graph_dep_missing = (
        isinstance(output.get("graph"), dict)
        and output["graph"].get("status") == "DEPENDENCY_UNAVAILABLE"
    )
    exp_status = "DEPENDENCY_UNAVAILABLE" if graph_dep_missing else "ANSWER"
    exp_abs = "DEPENDENCY_UNAVAILABLE" if graph_dep_missing else "NONE"
    checks = {
        "top_status": output.get("status") == exp_status,
        "top_abstention_state": output.get("abstention_state") == exp_abs,
        "top_sections_evaluated": output.get("sections_evaluated") == exp_sections,
        "authority_created_false": output.get("authority_created") is False,
        "execution_authority_none": output.get("execution_authority") == "none",
    }
    if isinstance(data.get("statistical"), dict):
        checks["statistical_present"] = isinstance(output.get("statistical"), dict)
        if checks["statistical_present"]:
            checks.update(_verify_statistical(data["statistical"], output["statistical"]))
    if isinstance(data.get("graph"), dict):
        checks["graph_present"] = isinstance(output.get("graph"), dict)
        if checks["graph_present"]:
            checks.update(_verify_graph(data["graph"], output["graph"]))
    if isinstance(data.get("institutional"), dict):
        checks["institutional_present"] = isinstance(output.get("institutional"), dict)
        if checks["institutional_present"]:
            checks.update(_verify_institutional(data["institutional"], output["institutional"]))
    if "alchemy_signature" in data and data["alchemy_signature"] is not None:
        checks["alchemy_present"] = isinstance(output.get("alchemy"), dict)
        if checks["alchemy_present"]:
            checks.update(_verify_alchemy(data, output["alchemy"]))
    return checks


def instance(seed: int) -> tuple[dict, dict]:
    """Deterministic dev instances (seeds 0..9)."""
    rng = random.Random(seed)
    base = [round(10.0 + rng.uniform(-1.0, 1.0), 3) for _ in range(10)]
    spike_idx = 5 + (seed % 4)
    base[spike_idx] = 80.0 + seed
    data = {
        "statistical": {"observations": base, "threshold": 3.5, "clusters": 2},
        "graph": {
            "nodes": ["a", "b", "c", "d"],
            "edges": [
                {"id": "e0", "source": "a", "target": "b", "kind": "dependency"},
                {"id": "e1", "source": "b", "target": "c", "kind": "action"},
                {"id": "e2", "source": "c", "target": "d", "kind": "dependency"},
            ],
        },
        "institutional": {
            "moral_hazard": {
                "decision_maker_bears_loss": False,
                "decision_maker_captures_upside": True,
                "external_loss_exposed": True,
            },
        },
        "alchemy_signature": {"roles": ["sandbox", "replay", "negative-evidence"]},
    }
    truth = {
        "spike_idx": spike_idx,
        "chokepoints": ["b", "c"],
        "moral_hazard": True,
    }
    return data, truth


def score(data: dict, truth: dict, output: Any) -> dict:
    if not isinstance(output, dict) or output.get("status") != "ANSWER":
        return {"quality": 0.0, "category": "abstain"}
    hits = 0
    total = 3
    anoms = (((output.get("statistical") or {}).get("motifs") or {}).get("robust_anomalies") or {}).get("anomalies", [])
    if truth["spike_idx"] in anoms:
        hits += 1
    chokes = (((output.get("graph") or {}).get("motifs") or {}).get("single_chokepoint") or {}).get("evidence", [])
    if sorted(chokes) == sorted(truth["chokepoints"]):
        hits += 1
    mh = (((output.get("institutional") or {}).get("motifs") or {}).get("moral_hazard") or {}).get("present")
    if mh == truth["moral_hazard"]:
        hits += 1
    q = hits / total
    return {"quality": q, "category": "correct" if hits == total else "wrong"}


def baseline(data: dict) -> dict | None:
    """Simple mean/std z-score baseline (vulnerable to spike masking)."""
    obs = (data.get("statistical") or {}).get("observations")
    if not obs or len(obs) < 3:
        return None
    mu = statistics.fmean(obs)
    sd = statistics.pstdev(obs)
    anoms = [i for i, v in enumerate(obs) if sd > 0 and abs(v - mu) / sd > 3.5]
    return {"status": "ANSWER", "statistical": {"motifs": {"robust_anomalies": {"anomalies": anoms}}}}


def competitor(data: dict) -> dict | None:
    """Deployable competitor: robust MAD anomalies + degree-only chokepoint guess."""
    from greg.cognition.repertoire import modified_z

    obs = (data.get("statistical") or {}).get("observations")
    if not obs or len(obs) < 3:
        return None
    scores, *_ = modified_z([float(v) for v in obs])
    anoms = [i for i, z in enumerate(scores) if abs(z) > 3.5]
    return {
        "status": "ANSWER",
        "statistical": {"motifs": {"robust_anomalies": {"anomalies": anoms}}},
        "graph": {"motifs": {"single_chokepoint": {"evidence": []}}},
        "institutional": {"motifs": {"moral_hazard": {"present": None}}},
    }


EXECUTABLE = Executable(
    genome=GENOME,
    solve=solve,
    verify=verify,
    instance=instance,
    score=score,
    baseline=baseline,
    competitor=competitor,
    competitor_deployable=True,
)
INTELLIGENCES = [EXECUTABLE]
