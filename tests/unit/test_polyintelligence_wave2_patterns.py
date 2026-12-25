"""Unit tests for Wave 2 Slice A Feature #13: patterns.py and patterns_genome.EXECUTABLE."""
from __future__ import annotations

import copy
import sys
import pytest

from greg.cognition import patterns
from greg.cognition.genomes import patterns_genome
from greg.cognition.repertoire import modified_z


def test_statistical_motifs_and_repertoire_reuse():
    values = [10.0, 10.2, 9.8, 10.1, 9.9, 10.3, 9.7, 10.0, 99.0]
    exp_scores, exp_med, exp_mad, exp_scale = modified_z(values)

    stat = patterns.detect_statistical_motifs({
        "observations": values,
        "threshold": 3.5,
        "clusters": 2,
        "series": [1.0, 1.1, 0.9, 1.0, 1.1, 0.9, 8.0, 8.2, 7.9, 8.1, 8.3],
    })
    ra = stat["motifs"]["robust_anomalies"]
    assert ra["status"] == "EVALUATED"
    assert ra["present"] is True
    assert ra["anomalies"] == [8]
    assert ra["median"] == exp_med and ra["mad"] == exp_mad and ra["scale"] == exp_scale
    for got, exp in zip(ra["scores"], exp_scores):
        assert got == pytest.approx(exp, abs=1e-6)

    cl = stat["motifs"]["clustering"]
    assert cl["status"] == "EVALUATED"
    assert cl["k"] == 2
    assert cl["assignments"][8] != cl["assignments"][0]
    # Determinism check.
    stat2 = patterns.detect_statistical_motifs({"observations": values, "threshold": 3.5, "clusters": 2})
    assert stat2["motifs"]["clustering"] == cl

    rs = stat["motifs"]["regime_shifts"]
    assert rs["status"] == "EVALUATED"
    assert rs["present"] is True
    assert rs["direction"] == "up"
    assert rs["alarm"] is not None

    # Flat constant series -> no CUSUM alarm, no crash.
    flat = patterns.detect_statistical_motifs({"series": [5.0, 5.0, 5.0, 5.0, 5.0]})
    assert flat["motifs"]["regime_shifts"]["present"] is False
    assert flat["motifs"]["regime_shifts"]["alarm"] is None


def test_all_7_graph_motifs_positive_and_negative():
    star_and_cycle = {
        "nodes": ["hub", "a", "b", "c", "d"],
        "edges": [
            {"id": "e1", "source": "hub", "target": "a", "kind": "action"},
            {"id": "e2", "source": "hub", "target": "b", "kind": "dependency"},
            {"id": "e3", "source": "hub", "target": "c", "kind": "dependency"},
            {"id": "e4", "source": "hub", "target": "d", "kind": "dependency"},
            {"id": "e5", "source": "a", "target": "hub", "kind": "dependency"},
        ],
    }
    res = patterns.detect_graph_motifs(star_and_cycle)
    assert res["status"] == "EVALUATED"
    assert set(res["motifs"]) == set(patterns.GRAPH_MOTIF_NAMES)
    m = res["motifs"]
    assert m["single_chokepoint"]["present"] is True and "hub" in m["single_chokepoint"]["evidence"]
    assert m["dependency_concentration"]["present"] is True
    assert m["hub_spoke_fragility"]["present"] is True and m["hub_spoke_fragility"]["evidence"]["hubs"] == ["hub"]
    assert m["circular_dependency"]["present"] is True
    assert m["bottleneck_cascade"]["present"] is True
    assert m["fragile_bridge"]["present"] is True
    assert m["missing_verification_edge"]["present"] is True
    assert m["missing_verification_edge"]["evidence"][0]["id"] == "e1"

    # Negative check: 4-node undirected ring-like DAG with verification edge attached.
    clean = {
        "nodes": ["a", "b", "c", "d"],
        "edges": [
            {"id": "e1", "source": "a", "target": "b", "kind": "action", "verified": True},
            {"id": "e2", "source": "b", "target": "c", "kind": "dependency"},
            {"id": "e3", "source": "c", "target": "d", "kind": "dependency"},
            {"id": "e4", "source": "a", "target": "d", "kind": "dependency"},
            {"id": "v1", "source": "auditor", "target": "b", "kind": "verify", "target_edge": "e1"},
        ],
    }
    res_clean = patterns.detect_graph_motifs(clean)
    mc = res_clean["motifs"]
    assert mc["circular_dependency"]["present"] is False
    assert mc["missing_verification_edge"]["present"] is False
    assert mc["hub_spoke_fragility"]["present"] is False


def test_graph_motifs_networkx_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "networkx", None)
    res = patterns.detect_graph_motifs({"edges": [["a", "b"]]})
    assert res["status"] == "DEPENDENCY_UNAVAILABLE"
    assert res["dependency"] == "networkx"
    assert res["authority_created"] is False


def test_all_10_institutional_motifs_and_abstention():
    records = {
        "moral_hazard": {"decision_maker_bears_loss": False, "decision_maker_captures_upside": True, "external_loss_exposed": True},
        "adverse_selection": {"hidden_quality_known_to_seller": True, "buyer_observes_quality": False, "price_pooled": True},
        "principal_agent_drift": {"agent_metric_delta": 5.0, "principal_outcome_delta": -2.0},
        "goodhart_corruption": {"proxy_metric_delta": 10.0, "true_objective_delta": 0.0, "proxy_targeted": True},
        "tragedy_of_commons": {"shared_resource_rival": True, "excludable": False, "aggregate_extraction_rate": 12.0, "sustainable_rate": 8.0},
        "gatekeeper_capture": {"gatekeeper_independent": False, "incumbent_funding_or_control_share": 0.7, "challenger_rejection_rate": 0.8, "incumbent_rejection_rate": 0.1},
        "eligibility_failure": {"eligible_by_rule": False, "admitted": True},
        "routing_failure": {"selected_method_eligible": True, "dominant_method_available": True, "selected_is_dominant": False},
        "proof_failure": {"claim_accepted": True, "independently_verified": False, "refuted_or_missing_cert": True},
        "settlement_failure": {"credit_awarded": True, "verified_outcome": False, "later_refuted": True},
    }
    assert set(records) == set(patterns.INSTITUTIONAL_MOTIF_NAMES)
    res = patterns.detect_institutional_motifs(records)
    for name in patterns.INSTITUTIONAL_MOTIF_NAMES:
        assert res["motifs"][name]["status"] == "DETECTED", name
        assert res["motifs"][name]["present"] is True

    # Missing required fields MUST abstain explicitly (never keyword guess!).
    abstain_res = patterns.detect_institutional_motifs({"moral_hazard": {"note": "classic moral hazard risk here"}})
    for name in patterns.INSTITUTIONAL_MOTIF_NAMES:
        assert abstain_res["motifs"][name]["status"] == "ABSTAIN"
        assert abstain_res["motifs"][name]["present"] is None
        assert abstain_res["motifs"][name]["missing_fields"]


def test_alchemy_isomorphism_domain_invariance_and_negative_evidence():
    sig_a = {"roles": ["DALEOBANKS", "PumpStation", "sandbox", "replay", "negative-evidence"]}
    sig_b = {"roles": ["WMI", "RAILSCOUT", "hyperframes", "REA", "sandbox", "replay", "negative-evidence"]}
    res_a = patterns.match_alchemy_isomorphisms(sig_a, top_k=10)
    res_b = patterns.match_alchemy_isomorphisms(sig_b, top_k=10)
    assert res_a["status"] == "EVALUATED"
    assert res_a["query_roles"] == res_b["query_roles"]
    assert res_a["matches"] == res_b["matches"]
    neg_matches = [m for m in res_a["matches"] if m["is_negative_evidence"]]
    assert neg_matches, "expected at least one NEGATIVE_EVIDENCE match (e.g. ADR-0002)"
    for nm in neg_matches:
        assert nm["disposition"] == "NEGATIVE_EVIDENCE"
        assert nm["warning"] and "NEGATIVE_EVIDENCE" in nm["warning"]


def test_patterns_genome_executable_dev_seeds_and_forged_refutation():
    exe = patterns_genome.EXECUTABLE
    assert exe.genome.family == "pattern_intel"
    assert exe.genome.operation == "detect_patterns"
    assert exe.competitor_deployable is True
    assert exe.genome.authority_ceiling == "read_only"
    assert exe.genome.consequence_limit == "read_only"

    for seed in range(10):
        data, truth = exe.instance(seed)
        sol = exe.solve(data, {"latency_s": 2.0, "compute": 10000})
        assert sol["status"] == "ANSWER"
        checks = exe.verify(data, sol["output"], sol["certificate"])
        assert checks and all(checks.values()), f"seed {seed} failed: {checks}"
        sc = exe.score(data, truth, sol["output"])
        assert sc["category"] == "correct"

    # Forged leaves across every section must be refuted!
    data, _ = exe.instance(0)
    sol = exe.solve(data, {"latency_s": 2.0, "compute": 10000})

    forged_stat = copy.deepcopy(sol["output"])
    forged_stat["statistical"]["motifs"]["robust_anomalies"]["anomalies"] = []
    assert not all(exe.verify(data, forged_stat, sol["certificate"]).values())

    forged_graph = copy.deepcopy(sol["output"])
    forged_graph["graph"]["motifs"]["single_chokepoint"]["evidence"] = []
    assert not all(exe.verify(data, forged_graph, sol["certificate"]).values())

    forged_inst = copy.deepcopy(sol["output"])
    forged_inst["institutional"]["motifs"]["moral_hazard"]["present"] = False
    forged_inst["institutional"]["motifs"]["moral_hazard"]["status"] = "NOT_DETECTED"
    assert not all(exe.verify(data, forged_inst, sol["certificate"]).values())

    forged_alc = copy.deepcopy(sol["output"])
    forged_alc["alchemy"]["matches"].append({
        "id": "ALC-supply-rea-adr-0002-replay-removed",
        "disposition": "NEGATIVE_EVIDENCE",
        "is_negative_evidence": True,
        "warning": None,
        "score": 0.01,
    })
    assert not all(exe.verify(data, forged_alc, sol["certificate"]).values())


def test_w2_iter2_all_nine_organs_and_tools_invariant_and_section_omission_rejected():
    base_roles = ["sandbox", "replay", "negative-evidence"]
    ref = patterns.match_alchemy_isomorphisms({"roles": base_roles}, top_k=10)
    all_names = (
        "DALEOBANKS",
        "WealthMachineIntelligence",
        "WMI",
        "RAILSCOUT",
        "PumpStation",
        "pump_station",
        "RESEARCH-IN",
        "VoiceStudio",
        "hyperframes",
        "gods-eye-view-EGGREGORE-TOOL",
        "REA-Reverse-Engineering-Anything",
    )
    for name in all_names:
        cur = patterns.match_alchemy_isomorphisms({"roles": [name, *base_roles]}, top_k=10)
        assert cur["query_roles"] == ref["query_roles"], (name, cur["query_roles"], ref["query_roles"])
        assert cur["matches"] == ref["matches"], (name, cur["matches"])

    # Deleting any expected section from output must fail patterns_genome.verify().
    exe = patterns_genome.EXECUTABLE
    for seed in range(4):
        data, _ = exe.instance(seed)
        sol = exe.solve(data, {"latency_s": 2.0, "compute": 10000})
        for section in ("statistical", "graph", "institutional", "alchemy"):
            forged = copy.deepcopy(sol["output"])
            forged.pop(section)
            checks = exe.verify(data, forged, sol["certificate"])
            assert checks.get(f"{section}_present") is False, (seed, section, checks)
            assert not all(checks.values()), (seed, section, checks)


def test_w2_iter3_patterns_genome_rejects_forged_dep_unavailable(monkeypatch):
    exe = patterns_genome.EXECUTABLE
    data, _ = exe.instance(0)
    sol = exe.solve(data, {"latency_s": 2.0, "compute": 10000})
    forged = copy.deepcopy(sol["output"])
    forged["graph"] = {"status": "DEPENDENCY_UNAVAILABLE", "dependency": "networkx"}
    checks = exe.verify(data, forged, sol["certificate"])
    assert checks.get("graph_dependency_actually_missing") is False
    assert not all(checks.values())

    # When networkx genuinely cannot be imported, verification accepts DEPENDENCY_UNAVAILABLE.
    monkeypatch.setitem(sys.modules, "networkx", None)
    checks_missing = exe.verify(data, forged, sol["certificate"])
    assert checks_missing.get("graph_dependency_actually_missing") is True


