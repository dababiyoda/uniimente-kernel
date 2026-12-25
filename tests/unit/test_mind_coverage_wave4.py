"""Tests for additive Wave 4 coverage delta (MIND-COVERAGE-2026-12-25-WAVE4.{json,md}) and trace."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "greg_mind_wave4_trace.py"
TRACE_PATH = ROOT / "docs" / "evidence" / "greg-mind-exercise" / "2026-12-25-wave4" / "trace.json"
COV_JSON = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-25-WAVE4.json"
COV_MD = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-25-WAVE4.md"
PRIOR_PATH = ROOT / "docs" / "collaboration" / "MIND-COVERAGE-2026-12-23-GRAVITY.json"


def _load_mod():
    spec = importlib.util.spec_from_file_location("greg_mind_wave4_trace", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mod():
    return _load_mod()


@pytest.fixture(scope="module")
def trace():
    return json.loads(TRACE_PATH.read_text(encoding="utf-8"))


def test_wave4_trace_verifies_and_matches_committed_coverage(mod, trace):
    ok, why = mod.verify(trace)
    assert ok is True, why
    assert mod.exercised(trace) == trace["exercised"]

    rebuilt = mod.build_coverage(trace)
    assert COV_JSON.read_text(encoding="utf-8") == json.dumps(rebuilt, indent=1, allow_nan=False) + "\n"
    assert COV_MD.read_text(encoding="utf-8") == mod.markdown(rebuilt)


def test_wave4_schema_prior_unchanged_and_invariants(mod, trace):
    cov = json.loads(COV_JSON.read_text(encoding="utf-8"))
    assert cov["schema"] == "mind-coverage-delta/4"
    assert cov["prior"] == "docs/collaboration/MIND-COVERAGE-2026-12-23-GRAVITY.json"
    assert cov["signer"] == "test_key"
    assert cov["reality"] == "temporary_body_vepmc_0"
    assert cov["vepmc"] == 0
    assert cov["authority_created"] is False

    live_prior_sha = hashlib.sha256(PRIOR_PATH.read_bytes()).hexdigest()
    assert cov["prior_sha256"] == live_prior_sha
    assert trace["prior_sha256"] == live_prior_sha

    prior = json.loads(PRIOR_PATH.read_text(encoding="utf-8"))
    assert prior["counts"]["1"].get("EXERCISED", 0) == 0
    assert prior["counts"]["2"].get("EXERCISED", 0) == 0
    assert cov["counts"]["1"]["EXERCISED"] > 0
    assert cov["counts"]["2"]["EXERCISED"] > 0
    assert sum(cov["counts"]["1"].values()) == sum(prior["counts"]["1"].values()) == 23
    assert sum(cov["counts"]["2"].values()) == sum(prior["counts"]["2"].values()) == 8
    assert cov["counts"]["3"] == prior["counts"]["3"]
    assert cov["counts"]["4"] == prior["counts"]["4"]
    assert cov["counts"]["5"] == prior["counts"]["5"]

    # Confirm all 6 previously stranded INTEGRATED items remain honestly disclosed.
    assert {r["id"] for r in cov["still_integrated"]} == {
        "L3.semantic", "L3.human_adjudication", "L4.organ_formation",
        "L5.antifragility", "L5.new_intelligence", "L5.interp.deterrence",
    }
    assert all(r["why"].strip() for r in cov["still_integrated"])

    # Verify live L1 efference latch & L2 journal cell steps recorded honestly.
    by_name = {s["name"]: s for s in trace["steps"]}
    assert by_name["l1-efference-hooks"]["latch_code"] == "EFFERENCE_UNREADABLE_LATCH"
    assert by_name["l1-efference-hooks"]["retry_allowed"] is False
    assert by_name["l1-efference-hooks"]["efference_asks"] == 1
    assert by_name["l1-efference-hooks"]["algedonic_triggered"] is True
    assert by_name["l2-journal-cells"]["quorum_reached"] is True
    assert by_name["l2-journal-cells"]["bertsekas_optimal_certified"] is True
    assert by_name["l2-journal-cells"]["stigmergy_event_count"] >= 1
    assert by_name["l2-journal-cells"]["econ_event_count"] >= 1
    assert by_name["l2-journal-cells"]["auction_event_count"] >= 1


def test_wave4_verify_rejects_tampering(mod, trace):
    bad_auth = copy.deepcopy(trace)
    bad_auth["steps"][0]["receipt"]["authority_created"] = True
    ok, _ = mod.verify(bad_auth)
    assert ok is False

    bad_vepmc = copy.deepcopy(trace)
    next(s for s in bad_vepmc["steps"] if s["name"] == "governance")["vepmc"] = 1
    ok2, _ = mod.verify(bad_vepmc)
    assert ok2 is False

    bad_ex = copy.deepcopy(trace)
    bad_ex["exercised"]["L2.human_collective"] = {"step": "fake"}
    ok3, _ = mod.verify(bad_ex)
    assert ok3 is False
