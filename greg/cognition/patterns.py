"""First-class deterministic Pattern Intelligence (Feature #13).

Zero-duplication design:
- Reuses ``greg.cognition.repertoire.modified_z`` for Iglewicz-Hoaglin robust anomalies.
- Reuses ``greg.cognition.genomes.control_b.cusum_solve`` for CUSUM regime shifts.
- Reuses ``greg.cognition.compiler._dependents`` for transitive bottleneck blast radius.
- Lazy-imports ``networkx`` for structural graph motifs, failing cleanly with
  ``DEPENDENCY_UNAVAILABLE`` if absent.
- Reads ``docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`` read-only, stripping domain
  organ/tool vocabulary and flagging ``NEGATIVE_EVIDENCE`` entries as warnings.
"""
from __future__ import annotations

from collections import defaultdict
import json
import math
from pathlib import Path
import re
from typing import Any, Mapping

CATALOG_PATH = Path(__file__).resolve().parents[2] / "docs" / "alchemy" / "MECHANISM_ALCHEMY_CATALOG.json"

GRAPH_MOTIF_NAMES = (
    "single_chokepoint",
    "dependency_concentration",
    "hub_spoke_fragility",
    "circular_dependency",
    "bottleneck_cascade",
    "fragile_bridge",
    "missing_verification_edge",
)

INSTITUTIONAL_MOTIF_NAMES = (
    "moral_hazard",
    "adverse_selection",
    "principal_agent_drift",
    "goodhart_corruption",
    "tragedy_of_commons",
    "gatekeeper_capture",
    "eligibility_failure",
    "routing_failure",
    "proof_failure",
    "settlement_failure",
)

_DEFAULT_ACTION_KINDS = frozenset({"action", "claim", "decision", "external", "write", "payout"})
_DEFAULT_VERIFY_KINDS = frozenset({"verify", "verified", "verifier", "witness", "audit", "proof"})

# Domain-specific organ, tool, repo, and administrative identifiers stripped before isomorphism matching.
_DOMAIN_STOPWORDS = frozenset({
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
_ID_STRIP_RE = re.compile(r"\b(?:wo|pr|adr|alc|rfc)[-_]?\d+\b", re.I)
_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Canonical abstract structural role lexicon (surface synonyms -> domain-free mechanism role).
_ROLE_SYNONYMS: dict[str, str] = {
    "sandbox": "bounded_isolation",
    "isolation": "bounded_isolation",
    "isolated": "bounded_isolation",
    "container": "bounded_isolation",
    "vm": "bounded_isolation",
    "wasm": "bounded_isolation",
    "wasmtime": "bounded_isolation",
    "airgap": "bounded_isolation",
    "boundary": "security_boundary",
    "security": "security_boundary",
    "allowlist": "security_boundary",
    "stop": "halt_safety",
    "cleanup": "halt_safety",
    "terminate": "halt_safety",
    "kill": "halt_safety",
    "abort": "halt_safety",
    "latch": "halt_safety",
    "process": "execution_lifecycle",
    "tree": "execution_lifecycle",
    "worker": "execution_lifecycle",
    "supervisor": "execution_lifecycle",
    "lifecycle": "execution_lifecycle",
    "witness": "independent_verification",
    "proof": "independent_verification",
    "receipt": "independent_verification",
    "certificate": "independent_verification",
    "verify": "independent_verification",
    "verified": "independent_verification",
    "verifier": "independent_verification",
    "consistency": "independent_verification",
    "audit": "independent_verification",
    "quorum": "consensus_quorum",
    "consensus": "consensus_quorum",
    "vote": "consensus_quorum",
    "negative": "falsification_record",
    "evidence": "falsification_record",
    "failure": "falsification_record",
    "refuted": "falsification_record",
    "replay": "deterministic_replay",
    "deterministic": "deterministic_replay",
    "journal": "append_only_ledger",
    "ledger": "append_only_ledger",
    "log": "append_only_ledger",
    "concurrency": "flow_control",
    "queue": "flow_control",
    "cancel": "flow_control",
    "auto": "flow_control",
    "ci": "flow_control",
    "obsolete": "flow_control",
    "runs": "flow_control",
    "alignment": "governance_coordination",
    "codeowners": "governance_coordination",
    "labels": "governance_coordination",
    "sop": "governance_coordination",
    "board": "governance_coordination",
    "routing": "routing_control",
    "route": "routing_control",
    "eligibility": "eligibility_gate",
    "eligible": "eligibility_gate",
    "settlement": "settlement_ledger",
    "settle": "settlement_ledger",
    "auction": "resource_allocation",
    "budget": "resource_allocation",
    "leverage": "asymmetric_leverage",
    "deterrence": "accountability_frame",
    "collateral": "harm_bounding",
    "chokepoint": "graph_bottleneck",
    "bottleneck": "graph_bottleneck",
    "bridge": "graph_bottleneck",
    "cycle": "cyclic_dependency",
    "circular": "cyclic_dependency",
    "cascade": "blast_radius",
    "incentive": "incentive_alignment",
    "hazard": "moral_hazard_risk",
    "goodhart": "metric_corruption",
    "capture": "gatekeeper_capture_risk",
}


def _finite_float(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


# ------------------------------------------------------------------ 1. Statistical motifs

def _kmeans_deterministic(points: list[list[float]], k: int, max_iter: int = 50) -> dict[str, Any]:
    """Deterministic farthest-first seeded k-means (zero RNG nondeterminism)."""
    n = len(points)
    dim = len(points[0])
    k = max(1, min(k, n))

    def dist2(a: list[float], b: list[float]) -> float:
        return sum((x - y) ** 2 for x, y in zip(a, b))

    # Deterministic farthest-first seed initialization starting from index 0 (lexicographically smallest point).
    ordered_idx = sorted(range(n), key=lambda i: (points[i], i))
    chosen = [ordered_idx[0]]
    while len(chosen) < k:
        nxt = max(
            (i for i in ordered_idx if i not in chosen),
            key=lambda i: (min(dist2(points[i], points[c]) for c in chosen), -i),
        )
        chosen.append(nxt)
    centroids = [list(points[i]) for i in chosen]
    assignments = [0] * n
    for _ in range(max_iter):
        new_assign = [
            min(range(k), key=lambda c: (dist2(p, centroids[c]), c))
            for p in points
        ]
        if new_assign == assignments and _ > 0:
            break
        assignments = new_assign
        for c in range(k):
            members = [points[i] for i, a in enumerate(assignments) if a == c]
            if members:
                centroids[c] = [sum(m[d] for m in members) / len(members) for d in range(dim)]
    inertia = sum(dist2(points[i], centroids[assignments[i]]) for i in range(n))
    return {
        "status": "EVALUATED",
        "k": k,
        "seed": 0,
        "init": "farthest_first_deterministic",
        "assignments": assignments,
        "centroids": [[round(x, 8) for x in c] for c in centroids],
        "inertia": round(inertia, 8),
    }


def detect_statistical_motifs(data: Mapping[str, Any]) -> dict[str, Any]:
    """Detect clustering, CUSUM regime shifts (control_b), and Iglewicz-Hoaglin anomalies (repertoire)."""
    from .genomes.control_b import cusum_solve
    from .repertoire import modified_z

    out: dict[str, Any] = {"status": "EVALUATED", "motifs": {}}
    raw_obs = data.get("observations")
    raw_pts = data.get("points")

    # 1a. Robust anomalies via repertoire.modified_z (zero duplication).
    if isinstance(raw_obs, list) and len(raw_obs) >= 3:
        vals = [_finite_float(v) for v in raw_obs]
        if any(v is None for v in vals):
            out["motifs"]["robust_anomalies"] = {"status": "ABSTAIN", "reason": "non-finite observation"}
        else:
            fvals = [float(v) for v in vals if v is not None]
            threshold = _finite_float(data.get("threshold", 3.5))
            if threshold is None or threshold < 0.0:
                threshold = 3.5
            scores, median, mad, scale = modified_z(fvals)
            anomalies = [i for i, z in enumerate(scores) if abs(z) > threshold]
            out["motifs"]["robust_anomalies"] = {
                "status": "EVALUATED",
                "present": bool(anomalies),
                "anomalies": anomalies,
                "scores": [round(s, 8) for s in scores],
                "median": median,
                "mad": mad,
                "scale": scale,
                "threshold": threshold,
            }
    elif "observations" in data:
        out["motifs"]["robust_anomalies"] = {"status": "ABSTAIN", "reason": "at least 3 observations required"}

    # 1b. Deterministic fixed-seed clustering.
    pts: list[list[float]] | None = None
    if isinstance(raw_pts, list) and len(raw_pts) >= 2:
        parsed_pts = []
        valid = True
        dim = None
        for p in raw_pts:
            if isinstance(p, (list, tuple)) and p:
                row = [_finite_float(x) for x in p]
                if any(x is None for x in row):
                    valid = False
                    break
                if dim is None:
                    dim = len(row)
                elif len(row) != dim:
                    valid = False
                    break
                parsed_pts.append([float(x) for x in row if x is not None])
            else:
                fp = _finite_float(p)
                if fp is None or (dim is not None and dim != 1):
                    valid = False
                    break
                dim = 1
                parsed_pts.append([fp])
        if valid:
            pts = parsed_pts
    elif isinstance(raw_obs, list) and len(raw_obs) >= 2:
        vals = [_finite_float(v) for v in raw_obs]
        if all(v is not None for v in vals):
            pts = [[float(v)] for v in vals if v is not None]

    if pts is not None:
        k = data.get("clusters", 2)
        if isinstance(k, bool) or not isinstance(k, int) or k < 1:
            k = 2
        out["motifs"]["clustering"] = _kmeans_deterministic(pts, k)
    elif "points" in data or "observations" in data:
        out["motifs"]["clustering"] = {"status": "ABSTAIN", "reason": "at least 2 valid numeric points required"}

    # 1c. Regime shifts via control_b.cusum_solve (zero duplication).
    series = data.get("series") if "series" in data else raw_obs
    if isinstance(series, list) and len(series) >= 4:
        svals = [_finite_float(v) for v in series]
        if any(v is None for v in svals):
            out["motifs"]["regime_shifts"] = {"status": "ABSTAIN", "reason": "non-finite series value"}
        else:
            fs = [float(v) for v in svals if v is not None]
            cusum_cfg = data.get("cusum") if isinstance(data.get("cusum"), Mapping) else {}
            if all(k in cusum_cfg for k in ("mu0", "sigma", "delta", "arl0")):
                params = {
                    "stream": fs,
                    "mu0": float(cusum_cfg["mu0"]),
                    "sigma": float(cusum_cfg["sigma"]),
                    "delta": float(cusum_cfg["delta"]),
                    "arl0": float(cusum_cfg["arl0"]),
                }
                baseline_source = "caller_declared"
            else:
                # Derive baseline from first third of series transparently.
                split = max(2, len(fs) // 3)
                prefix = fs[:split]
                mu0 = sum(prefix) / len(prefix)
                var = sum((x - mu0) ** 2 for x in prefix) / max(1, len(prefix) - 1)
                sigma = math.sqrt(var)
                baseline_source = "prefix_estimate"
                params = {
                    "stream": fs,
                    "mu0": mu0,
                    "sigma": sigma,
                    "delta": max(sigma * 1.5, 1e-6),
                    "arl0": float(cusum_cfg.get("arl0", 200.0)),
                }
            if params["sigma"] <= 0.0:
                out["motifs"]["regime_shifts"] = {
                    "status": "EVALUATED",
                    "present": False,
                    "alarm": None,
                    "direction": None,
                    "baseline_source": baseline_source,
                    "note": "zero baseline variance; CUSUM alarm not triggered",
                }
            else:
                res = cusum_solve(params, {"latency_s": 1.0, "compute": 10000})
                alarm = res["output"]["alarm"]
                out["motifs"]["regime_shifts"] = {
                    "status": "EVALUATED",
                    "present": alarm is not None,
                    "alarm": alarm,
                    "direction": res["output"]["direction"],
                    "baseline_source": baseline_source,
                    "k": round(res["certificate"]["k"], 8),
                    "h": round(res["certificate"]["h"], 8),
                }
    elif "series" in data:
        out["motifs"]["regime_shifts"] = {"status": "ABSTAIN", "reason": "at least 4 series samples required"}

    return out


# ------------------------------------------------------------------ 2. Structural graph motifs

def _normalize_edges(raw_edges: list) -> list[dict[str, Any]]:
    edges = []
    for idx, e in enumerate(raw_edges):
        if isinstance(e, (list, tuple)) and len(e) >= 2:
            edges.append({
                "id": f"e{idx}",
                "source": str(e[0]),
                "target": str(e[1]),
                "kind": str(e[2]) if len(e) >= 3 and isinstance(e[2], str) else "dependency",
                "verified": False,
                "requires_verification": False,
                "target_edge": None,
            })
        elif isinstance(e, Mapping) and "source" in e and "target" in e:
            edges.append({
                "id": str(e.get("id", f"e{idx}")),
                "source": str(e["source"]),
                "target": str(e["target"]),
                "kind": str(e.get("kind", "dependency")),
                "verified": bool(e.get("verified", False)),
                "requires_verification": bool(e.get("requires_verification", False)),
                "target_edge": str(e["target_edge"]) if e.get("target_edge") is not None else None,
            })
    return edges


def detect_graph_motifs(graph_spec: Mapping[str, Any]) -> dict[str, Any]:
    """Detect all 7 named structural graph motifs (lazy networkx with DEPENDENCY_UNAVAILABLE fallback)."""
    try:
        import networkx as nx
    except ImportError:
        return {
            "status": "DEPENDENCY_UNAVAILABLE",
            "dependency": "networkx",
            "abstention_state": "DEPENDENCY_UNAVAILABLE",
            "motifs": {},
            "authority_created": False,
        }

    from .compiler import _dependents

    raw_edges = graph_spec.get("edges")
    if not isinstance(raw_edges, list):
        return {
            "status": "ABSTAIN",
            "reason": "graph_spec requires an 'edges' list",
            "abstention_state": "UNRESOLVED_ABSTAIN",
            "motifs": {},
            "authority_created": False,
        }
    edges = _normalize_edges(raw_edges)
    nodes = sorted({str(n) for n in (graph_spec.get("nodes") or [])}
                   | {e["source"] for e in edges} | {e["target"] for e in edges})
    directed = bool(graph_spec.get("directed", True))
    edge_direction = str(graph_spec.get("edge_direction", "feeds"))
    hhi_threshold = float(graph_spec.get("hhi_threshold", 0.40))
    cascade_threshold = float(graph_spec.get("cascade_threshold", 0.50))
    action_kinds = frozenset(graph_spec.get("action_edge_kinds", _DEFAULT_ACTION_KINDS))
    verify_kinds = frozenset(graph_spec.get("verification_edge_kinds", _DEFAULT_VERIFY_KINDS))

    G_dir = nx.DiGraph()
    G_dir.add_nodes_from(nodes)
    for e in edges:
        G_dir.add_edge(e["source"], e["target"])
    G_undir = nx.Graph()
    G_undir.add_nodes_from(nodes)
    for e in edges:
        if e["source"] != e["target"]:
            G_undir.add_edge(e["source"], e["target"])
    n = len(nodes)

    # 1. single_chokepoint (articulation points).
    chokepoints = sorted(nx.articulation_points(G_undir)) if n >= 3 else []
    # 2. dependency_concentration (HHI on in-degree / out-degree).
    in_degs = [d for _, d in G_dir.in_degree()] if directed else [d for _, d in G_undir.degree()]
    out_degs = [d for _, d in G_dir.out_degree()] if directed else in_degs
    in_sum = sum(in_degs)
    out_sum = sum(out_degs)
    in_hhi = sum((d / in_sum) ** 2 for d in in_degs) if in_sum > 0 else 0.0
    out_hhi = sum((d / out_sum) ** 2 for d in out_degs) if out_sum > 0 else 0.0
    max_hhi = max(in_hhi, out_hhi)
    conc_present = n >= 3 and max_hhi >= hhi_threshold
    # 3. hub_spoke_fragility.
    undir_degs = dict(G_undir.degree())
    deg_sum = sum(undir_degs.values())
    hub_nodes = []
    max_deg_share = 0.0
    if n >= 4 and deg_sum > 0:
        top_node, top_deg = max(sorted(undir_degs.items()), key=lambda kv: kv[1])
        max_deg_share = top_deg / deg_sum
        # Check removal fragmentation.
        rem = G_undir.copy()
        rem.remove_node(top_node)
        n_comp = nx.number_connected_components(rem)
        if max_deg_share >= 0.45 and n_comp >= 2 and (top_deg >= n - 2):
            hub_nodes = [top_node]
    # 4. circular_dependency (SCCs + bounded simple_cycles).
    sccs = [sorted(c) for c in nx.strongly_connected_components(G_dir) if len(c) >= 2]
    self_loops = sorted(e["source"] for e in edges if e["source"] == e["target"])
    cycles = []
    if directed:
        for i, cyc in enumerate(nx.simple_cycles(G_dir)):
            if i >= 64:
                break
            cycles.append(list(cyc))
    cycles.sort(key=lambda c: (len(c), c))
    circ_present = bool(sccs or self_loops or cycles)
    # 5. bottleneck_cascade (reuse compiler._dependents directly).
    pre: dict[str, set[str]] = {u: set() for u in nodes}
    for e in edges:
        if edge_direction == "depends_on":
            pre[e["source"]].add(e["target"])
        else:
            pre[e["target"]].add(e["source"])
    deps_map = _dependents(pre)
    cascade_nodes = []
    min_blast = max(2, int(math.ceil(cascade_threshold * max(1, n - 1))))
    if n >= 3:
        for u in nodes:
            blast = sorted(deps_map.get(u, set()))
            if len(blast) >= min_blast:
                cascade_nodes.append({"node": u, "blast_count": len(blast), "dependents": blast})
    # 6. fragile_bridge (cut-edges).
    bridges = sorted([sorted((u, v)) for u, v in nx.bridges(G_undir)]) if n >= 2 else []
    # 7. missing_verification_edge.
    verified_targets = set()
    verified_edge_ids = set()
    for e in edges:
        if e["kind"] in verify_kinds:
            verified_targets.add(e["target"])
            if e["target_edge"]:
                verified_edge_ids.add(e["target_edge"])
    unverified_actions = []
    for e in edges:
        needs_v = e["kind"] in action_kinds or e["requires_verification"]
        if needs_v and not e["verified"] and e["id"] not in verified_edge_ids and e["target"] not in verified_targets:
            unverified_actions.append({"id": e["id"], "source": e["source"], "target": e["target"], "kind": e["kind"]})

    motifs = {
        "single_chokepoint": {
            "status": "EVALUATED", "present": bool(chokepoints),
            "evidence": chokepoints, "score": round(len(chokepoints) / max(1, n), 6),
        },
        "dependency_concentration": {
            "status": "EVALUATED", "present": conc_present,
            "evidence": {"in_hhi": round(in_hhi, 6), "out_hhi": round(out_hhi, 6), "threshold": hhi_threshold},
            "score": round(max_hhi, 6),
        },
        "hub_spoke_fragility": {
            "status": "EVALUATED", "present": bool(hub_nodes),
            "evidence": {"hubs": hub_nodes, "max_degree_share": round(max_deg_share, 6)},
            "score": round(max_deg_share if hub_nodes else 0.0, 6),
        },
        "circular_dependency": {
            "status": "EVALUATED", "present": circ_present,
            "evidence": {"sccs": sccs, "self_loops": self_loops, "cycles": cycles},
            "score": round(1.0 if circ_present else 0.0, 6),
        },
        "bottleneck_cascade": {
            "status": "EVALUATED", "present": bool(cascade_nodes),
            "evidence": cascade_nodes,
            "score": round(max((c["blast_count"] / max(1, n - 1) for c in cascade_nodes), default=0.0), 6),
        },
        "fragile_bridge": {
            "status": "EVALUATED", "present": bool(bridges),
            "evidence": bridges, "score": round(len(bridges) / max(1, len(edges)), 6),
        },
        "missing_verification_edge": {
            "status": "EVALUATED", "present": bool(unverified_actions),
            "evidence": unverified_actions,
            "score": round(len(unverified_actions) / max(1, len(edges)), 6),
        },
    }
    return {"status": "EVALUATED", "motifs": motifs, "node_count": n, "edge_count": len(edges),
            "authority_created": False}


# ------------------------------------------------------------------ 3. Institutional & Spider-Web motifs

def _require_fields(rec: Mapping[str, Any], required: tuple[str, ...]) -> list[str]:
    return [k for k in required if k not in rec or rec[k] is None]


def _eval_bool_motif(
    rec: Mapping[str, Any] | None,
    required: tuple[str, ...],
    predicate,
    evidence_builder,
) -> dict[str, Any]:
    if not isinstance(rec, Mapping):
        return {"status": "ABSTAIN", "present": None, "missing_fields": list(required), "evidence": None}
    missing = _require_fields(rec, required)
    if missing:
        return {"status": "ABSTAIN", "present": None, "missing_fields": missing, "evidence": None}
    try:
        hit = bool(predicate(rec))
    except (TypeError, ValueError):
        return {"status": "ABSTAIN", "present": None, "missing_fields": list(required),
                "evidence": "invalid field types"}
    return {
        "status": "DETECTED" if hit else "NOT_DETECTED",
        "present": hit,
        "missing_fields": [],
        "evidence": evidence_builder(rec),
    }


def detect_institutional_motifs(records: Mapping[str, Any]) -> dict[str, Any]:
    """Evaluate all 10 institutional & Spider-Web motifs strictly on typed structural predicates."""
    if not isinstance(records, Mapping):
        return {
            "status": "ABSTAIN",
            "reason": "institutional records must be a mapping keyed by motif name",
            "motifs": {name: {"status": "ABSTAIN", "present": None, "missing_fields": ["record"], "evidence": None}
                       for name in INSTITUTIONAL_MOTIF_NAMES},
            "authority_created": False,
        }

    def _is_bool(x):
        if type(x) is not bool:
            raise TypeError("bool required")
        return x

    def _is_num(x):
        f = _finite_float(x)
        if f is None:
            raise TypeError("finite number required")
        return f

    specs = {
        "moral_hazard": (
            ("decision_maker_bears_loss", "decision_maker_captures_upside", "external_loss_exposed"),
            lambda r: _is_bool(r["decision_maker_captures_upside"]) and _is_bool(r["external_loss_exposed"])
                      and not _is_bool(r["decision_maker_bears_loss"]),
        ),
        "adverse_selection": (
            ("hidden_quality_known_to_seller", "buyer_observes_quality", "price_pooled"),
            lambda r: _is_bool(r["hidden_quality_known_to_seller"]) and not _is_bool(r["buyer_observes_quality"])
                      and _is_bool(r["price_pooled"]),
        ),
        "principal_agent_drift": (
            ("agent_metric_delta", "principal_outcome_delta"),
            lambda r: _is_num(r["agent_metric_delta"]) > 0.0 and _is_num(r["principal_outcome_delta"]) < 0.0,
        ),
        "goodhart_corruption": (
            ("proxy_metric_delta", "true_objective_delta", "proxy_targeted"),
            lambda r: _is_bool(r["proxy_targeted"]) and _is_num(r["proxy_metric_delta"]) > 0.0
                      and _is_num(r["true_objective_delta"]) <= 0.0,
        ),
        "tragedy_of_commons": (
            ("shared_resource_rival", "excludable", "aggregate_extraction_rate", "sustainable_rate"),
            lambda r: _is_bool(r["shared_resource_rival"]) and not _is_bool(r["excludable"])
                      and _is_num(r["aggregate_extraction_rate"]) > _is_num(r["sustainable_rate"]),
        ),
        "gatekeeper_capture": (
            ("gatekeeper_independent", "incumbent_funding_or_control_share",
             "challenger_rejection_rate", "incumbent_rejection_rate"),
            lambda r: (not _is_bool(r["gatekeeper_independent"])
                       or _is_num(r["incumbent_funding_or_control_share"]) >= 0.5)
                      and _is_num(r["challenger_rejection_rate"]) > _is_num(r["incumbent_rejection_rate"]),
        ),
        "eligibility_failure": (
            ("eligible_by_rule", "admitted"),
            lambda r: _is_bool(r["admitted"]) and not _is_bool(r["eligible_by_rule"]),
        ),
        "routing_failure": (
            ("selected_method_eligible", "dominant_method_available", "selected_is_dominant"),
            lambda r: (not _is_bool(r["selected_method_eligible"]))
                      or (_is_bool(r["dominant_method_available"]) and not _is_bool(r["selected_is_dominant"])),
        ),
        "proof_failure": (
            ("claim_accepted", "independently_verified", "refuted_or_missing_cert"),
            lambda r: _is_bool(r["claim_accepted"])
                      and (not _is_bool(r["independently_verified"]) or _is_bool(r["refuted_or_missing_cert"])),
        ),
        "settlement_failure": (
            ("credit_awarded", "verified_outcome", "later_refuted"),
            lambda r: _is_bool(r["credit_awarded"])
                      and (not _is_bool(r["verified_outcome"]) or _is_bool(r["later_refuted"])),
        ),
    }

    motifs = {}
    for name in INSTITUTIONAL_MOTIF_NAMES:
        req, pred = specs[name]
        # Support either per-motif nested dict or flat top-level fields.
        rec = records.get(name) if isinstance(records.get(name), Mapping) else (
            records if all(k in records for k in req) else records.get(name)
        )
        motifs[name] = _eval_bool_motif(
            rec, req, pred,
            lambda r, keys=req: {k: r[k] for k in keys},
        )
    return {"status": "EVALUATED", "motifs": motifs, "authority_created": False}


# ------------------------------------------------------------------ 4. Cross-domain Foundry isomorphism

def _canonical_roles(obj: Any) -> tuple[str, ...]:
    """Strip domain organ/tool vocabulary and project text/tags onto abstract structural roles."""
    raw_parts: list[str] = []
    if isinstance(obj, str):
        raw_parts.append(obj)
    elif isinstance(obj, Mapping):
        for key in ("roles", "constraints", "causal_tags", "recombination_tags", "primitive_kind", "title",
                    "description", "structural_signature"):
            val = obj.get(key)
            if isinstance(val, str):
                raw_parts.append(val)
            elif isinstance(val, (list, tuple, set)):
                raw_parts.extend(str(x) for x in val)
            elif isinstance(val, Mapping):
                raw_parts.extend(str(k) for k in val)
                raw_parts.extend(str(v) for v in val.values() if isinstance(v, (str, int, float)))
    elif isinstance(obj, (list, tuple, set)):
        raw_parts.extend(str(x) for x in obj)

    roles = set()
    for part in raw_parts:
        cleaned = _ID_STRIP_RE.sub(" ", part.lower())
        for tok in _TOKEN_RE.findall(cleaned):
            if tok in _DOMAIN_STOPWORDS or tok.isdigit() or len(tok) <= 1:
                continue
            roles.add(_ROLE_SYNONYMS.get(tok, tok))
    return tuple(sorted(roles))


def match_alchemy_isomorphisms(
    signature: Mapping[str, Any] | list[str] | str,
    *,
    catalog_path: str | Path | None = None,
    top_k: int = 5,
) -> dict[str, Any]:
    """Match an abstract structural signature against MECHANISM_ALCHEMY_CATALOG.json (read-only)."""
    path = Path(catalog_path) if catalog_path is not None else CATALOG_PATH
    if not path.is_file():
        return {
            "status": "DEPENDENCY_UNAVAILABLE",
            "reason": f"catalog not found: {path}",
            "query_roles": list(_canonical_roles(signature)),
            "matches": [],
            "authority_created": False,
        }
    catalog = json.loads(path.read_text(encoding="utf-8"))
    entries = catalog.get("entries") or []
    q_roles = set(_canonical_roles(signature))
    if not q_roles:
        return {
            "status": "ABSTAIN",
            "reason": "no structural roles remain after stripping domain vocabulary",
            "query_roles": [],
            "matches": [],
            "authority_created": False,
        }

    ranked = []
    for entry in entries:
        e_roles = set(_canonical_roles({
            "recombination_tags": entry.get("recombination_tags") or [],
            "primitive_kind": entry.get("primitive_kind") or "",
            "title": entry.get("title") or "",
            "structural_signature": entry.get("structural_signature") or [],
        }))
        if not e_roles:
            continue
        inter = q_roles & e_roles
        if not inter:
            continue
        union = q_roles | e_roles
        jaccard = len(inter) / len(union)
        cosine = len(inter) / math.sqrt(len(q_roles) * len(e_roles))
        score = 0.5 * jaccard + 0.5 * cosine
        is_neg = entry.get("disposition") == "NEGATIVE_EVIDENCE"
        ranked.append({
            "id": entry.get("id"),
            "title": entry.get("title"),
            "disposition": entry.get("disposition"),
            "score": round(score, 6),
            "jaccard": round(jaccard, 6),
            "cosine": round(cosine, 6),
            "matched_roles": sorted(inter),
            "is_negative_evidence": is_neg,
            "warning": (
                "NEGATIVE_EVIDENCE: historical failure recorded; do not recommend without resolving root cause"
                if is_neg else None
            ),
        })
    ranked.sort(key=lambda r: (-r["score"], -len(r["matched_roles"]), str(r["id"])))
    k = max(1, int(top_k))
    return {
        "status": "EVALUATED",
        "catalog_entry_count": len(entries),
        "query_roles": sorted(q_roles),
        "matches": ranked[:k],
        "negative_evidence_warnings": [r for r in ranked[:k] if r["is_negative_evidence"]],
        "authority_created": False,
    }


# ------------------------------------------------------------------ 5. Unified entrypoint

def detect_patterns(request: Mapping[str, Any], *, catalog_path: str | Path | None = None) -> dict[str, Any]:
    """Run requested pattern-intelligence sections deterministically (read-only)."""
    if not isinstance(request, Mapping):
        return {
            "status": "ABSTAIN",
            "abstention_state": "UNRESOLVED_ABSTAIN",
            "reason": "pattern request must be a mapping",
            "sections_evaluated": [],
            "authority_created": False,
            "execution_authority": "none",
        }
    out: dict[str, Any] = {}
    sections = []
    abstention = "NONE"

    if isinstance(request.get("statistical"), Mapping):
        out["statistical"] = detect_statistical_motifs(request["statistical"])
        sections.append("statistical")
    if isinstance(request.get("graph"), Mapping):
        out["graph"] = detect_graph_motifs(request["graph"])
        sections.append("graph")
        if out["graph"].get("status") == "DEPENDENCY_UNAVAILABLE":
            abstention = "DEPENDENCY_UNAVAILABLE"
    if isinstance(request.get("institutional"), Mapping):
        out["institutional"] = detect_institutional_motifs(request["institutional"])
        sections.append("institutional")
    if "alchemy_signature" in request and request["alchemy_signature"] is not None:
        out["alchemy"] = match_alchemy_isomorphisms(
            request["alchemy_signature"],
            catalog_path=catalog_path,
            top_k=int(request.get("top_k", 5)),
        )
        sections.append("alchemy")

    if not sections:
        return {
            "status": "ABSTAIN",
            "abstention_state": "UNRESOLVED_ABSTAIN",
            "reason": "no pattern section provided (expected statistical, graph, institutional, or alchemy_signature)",
            "sections_evaluated": [],
            "authority_created": False,
            "execution_authority": "none",
        }

    return {
        "status": "DEPENDENCY_UNAVAILABLE" if abstention == "DEPENDENCY_UNAVAILABLE" else "ANSWER",
        "abstention_state": abstention,
        "sections_evaluated": sections,
        **out,
        "authority_created": False,
        "execution_authority": "none",
    }
