"""GREG's consumer contract with the RailScout evidence organ and WealthMachine's venture engine (gaps G.G6, L.G2).

``venture.assess`` reads a dozen fields of the receipt RailScout's appraiser returns: it maps them into the wire packet,
renders the memo from them and caps the verdict by their status. Before this contract a receipt missing one of them
(an organ upgrade that renamed ``failure``, say) failed as a bare KeyError deep in the mapping, and a receipt for
another signal, or an appraisal edited after hashing, was accepted. Now ``railscout_receipt_problems`` names every
field GREG reads, and a receipt that declares ``railscout.appraisal/1`` must carry the manifest GREG sent and a digest
that covers it. ``wealthmachine_assessment_problems`` does the same for WealthMachine's assessment, whose score, risk,
reasons, cases and plan the wire schema leaves optional, and refuses an assessment of a packet GREG did not send.

The real-organ test runs RailScout's own appraiser (RAILSCOUT PR #9 at 232f7242, an open draft) when
GREG_TEST_RAILSCOUT points at its checkout. Unset, it skips; with GREG_REQUIRE_RAILSCOUT=1 it fails instead, so the
RailScout consumer workflow cannot pass without having run it. A passing run shows that GREG consumes the receipt
RailScout produces from its own example packet; it says nothing about RailScout's appraisals being true.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from greg import ventures
from greg.capabilities import CapabilityError
from tests.unit.test_greg_ventures import RAILSCOUT_STUB, WMI_STUB, _ctx, _manifest, _write

VERSIONED_STUB = RAILSCOUT_STUB.replace(
    '''    body = json.dumps(appraisal, sort_keys=True).encode()
    return {"appraisal": appraisal, "receipt_sha256": hashlib.sha256(body).hexdigest()}''',
    '''    appraisal["version"] = "railscout.appraisal/1"
    body = {"manifest": manifest, "appraisal": appraisal}
    if os.path.exists(os.path.join(source_root, "TAMPER")):          # edit the appraisal after hashing
        digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                                .encode()).hexdigest()
        appraisal["next_action"] = "approve the venture now"
        return {**body, "receipt_sha256": digest}
    if os.path.exists(os.path.join(source_root, "OTHER")):           # appraise a manifest GREG did not send
        body["manifest"] = dict(manifest, question="another signal")
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return {**body, "receipt_sha256": hashlib.sha256(canonical).hexdigest()}''')
NO_FAILURE_STUB = RAILSCOUT_STUB.replace('"failure": failure,', '')


def _organs(tmp_path, stub):
    root = tmp_path / "data"
    rs, wmi = root / "railscout", root / "wmi"
    _write(rs / "railscout" / "__init__.py", "")
    _write(rs / "railscout" / "appraise.py", stub)
    _write(wmi / "src" / "services" / "opportunity_intake.py", WMI_STUB)
    signal = root / "signal"
    params = {"railscout_root": str(rs), "wmi_root": str(wmi), "manifest": str(_manifest(signal)),
              "source_root": str(signal)}
    return params, _ctx(tmp_path, [root])


def _receipt():
    appraisal = {"version": "railscout.appraisal/1", "question": "q", "transaction": "t", "status": "NEEDS_EVIDENCE",
                 "next_action": "n", "missing": ["buyer"], "market": {},
                 "sources": [{"id": "s1", "path": "a.txt", "sha256": "0" * 64, "collected_at": "2026-12-15T00:00:00Z"}],
                 "claims": [{"id": "C1", "source_id": "s1", "stance": "supports", "kind": "observation",
                             "assertion": "a", "byte_start": 0, "byte_end": 1}],
                 "failure": {"layer": "proof", "description": "d", "claim_ids": ["C1"]},
                 "candidate": {"current_form": "f"}}
    manifest = {"question": "q"}
    body = {"manifest": manifest, "appraisal": appraisal}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
                            .encode()).hexdigest()
    return {**body, "receipt_sha256": digest}, manifest


def test_a_receipt_missing_a_field_greg_reads_is_refused_by_name(tmp_path):
    params, ctx = _organs(tmp_path, NO_FAILURE_STUB)
    with pytest.raises(CapabilityError, match=r"consumer contract: .*appraisal\.failure is missing"):
        ventures.assess(params, ctx)
    assert not list((tmp_path / "out").rglob("*.md")), "no memo is delivered from a broken receipt"


def test_every_field_greg_reads_is_in_the_contract():
    receipt, manifest = _receipt()
    assert ventures.railscout_receipt_problems(receipt, manifest) == []
    for field in ("question", "transaction", "status", "next_action", "missing", "claims", "sources", "failure",
                  "candidate"):
        broken = copy.deepcopy(receipt)
        del broken["appraisal"][field]
        assert any(f"appraisal.{field} " in p for p in ventures.railscout_receipt_problems(broken)), field
    for path in (("failure", "layer"), ("failure", "description"), ("candidate", "current_form")):
        broken = copy.deepcopy(receipt)
        del broken["appraisal"][path[0]][path[1]]
        assert any(".".join(path) in p for p in ventures.railscout_receipt_problems(broken)), path
    for field in ("id", "source_id", "stance", "kind", "assertion", "byte_start", "byte_end"):
        broken = copy.deepcopy(receipt)
        del broken["appraisal"]["claims"][0][field]
        assert any(f"claims[0].{field}" in p for p in ventures.railscout_receipt_problems(broken)), field
    for field in ("id", "path", "sha256", "collected_at"):
        broken = copy.deepcopy(receipt)
        del broken["appraisal"]["sources"][0][field]
        assert any(f"sources[0].{field}" in p for p in ventures.railscout_receipt_problems(broken)), field
    broken = copy.deepcopy(receipt)
    broken["appraisal"]["claims"][0]["source_id"] = "s9"
    assert any("cites source 's9'" in p for p in ventures.railscout_receipt_problems(broken))
    broken = copy.deepcopy(receipt)
    broken["appraisal"]["sources"] = []
    assert any("sources is empty" in p for p in ventures.railscout_receipt_problems(broken))
    broken = copy.deepcopy(receipt)
    broken["appraisal"]["claims"][0]["byte_start"] = True
    assert any("byte_start" in p for p in ventures.railscout_receipt_problems(broken)), "a bool is not an offset"
    assert ventures.railscout_receipt_problems({"appraisal": {}, "receipt_sha256": "x"})[0].startswith("receipt_sha256")


def test_an_unknown_status_is_not_a_contract_breach_the_verdict_caps_it():
    receipt, manifest = _receipt()
    receipt["appraisal"].pop("version")                 # undeclared: the field contract only, no digest binding
    receipt["appraisal"]["status"] = "SOMETHING_NEW"
    assert ventures.railscout_receipt_problems(receipt) == []
    assert ventures.binding_verdict("SOMETHING_NEW", "go", [])[0] == "needs_more_evidence"


def test_a_versioned_receipt_is_bound_to_the_manifest_greg_sent(tmp_path):
    params, ctx = _organs(tmp_path, VERSIONED_STUB)
    out = ventures.assess(params, ctx)
    assert out["inputs"]["railscout"]["appraisal"]["version"] == "railscout.appraisal/1"
    ok, detail = ventures.verify_delivery(out, ctx.deliver_root)
    assert ok, detail

    other, other_ctx = _organs(tmp_path / "other", VERSIONED_STUB)
    (Path(other["source_root"]) / "OTHER").write_text("")
    with pytest.raises(CapabilityError, match="appraises a manifest other than the one GREG sent"):
        ventures.assess(other, other_ctx)

    tampered, tampered_ctx = _organs(tmp_path / "tampered", VERSIONED_STUB)
    (Path(tampered["source_root"]) / "TAMPER").write_text("")
    with pytest.raises(CapabilityError, match="does not cover the manifest and appraisal"):
        ventures.assess(tampered, tampered_ctx)

    receipt, manifest = _receipt()
    del receipt["manifest"]
    assert any("carries no manifest" in p for p in ventures.railscout_receipt_problems(receipt, manifest))


def test_the_appraiser_refuses_a_stored_receipt_edited_after_hashing(tmp_path):
    """An appraisal field the memo does not render, added after hashing, with the inputs digest recomputed: the memo
    still equals its render, and the appraiser names the broken binding before it re-runs any organ. (The re-run
    would also differ; this check needs no organ.)"""
    params, ctx = _organs(tmp_path, VERSIONED_STUB)
    out = ventures.assess(params, ctx)
    edited = copy.deepcopy(out)
    edited["inputs"]["railscout"]["appraisal"]["external_acceptance"] = "accepted by the buyer"
    edited["inputs_digest"] = ventures.inputs_digest(edited["inputs"])
    ok, detail = ventures.verify_delivery(edited, ctx.deliver_root)
    assert not ok and "breaks the consumer contract" in detail, detail


def test_a_field_of_another_type_is_refused_by_name():
    """Values the mapping or the memo would fail on (``.strip()`` of a list, ``", ".join`` of a number)."""
    receipt, _ = _receipt()
    receipt["appraisal"].pop("version")
    for change, named in (({"market": {"buyer": ["brokers"], "evidence": {"buyer": ["C1"]}}}, "market.buyer"),
                          ({"market": {"budget_owner": 7}}, "market.budget_owner"),
                          ({"market": {"buyer": "brokers", "evidence": None}}, "market.evidence"),
                          ({"missing": ["buyer", 3]}, "missing[1]"),
                          ({"strongest_counterexample": {"assertion": "a"}}, "strongest_counterexample"),
                          ({"sources": [dict(receipt["appraisal"]["sources"][0], id=["s1"])]}, "sources[0].id")):
        broken = {**receipt, "appraisal": {**receipt["appraisal"], **change}}
        assert any(named in p for p in ventures.railscout_receipt_problems(broken)), named
    assert ventures.railscout_receipt_problems(
        {**receipt, "appraisal": {**receipt["appraisal"], "strongest_counterexample": None}}) == []


ASSESSMENT_FIELDS = ("opportunity_packet_id", "go_no_go", "opportunity_score", "market_alignment", "risk_level",
                     "reasons", "cases", "validation_plan", "recommended_next_action", "requires_human_approval")


def _engine(params, old, new):
    stub = Path(params["wmi_root"]) / "src" / "services" / "opportunity_intake.py"
    text = stub.read_text()
    assert text.count(old) == 1, old
    stub.write_text(text.replace(old, new))


@pytest.mark.parametrize("old, new, named", [
    ('"opportunity_score": 0.72, ', "", "opportunity_score is missing or not a number"),
    ('"opportunity_score": 0.72, ', '"opportunity_score": True, ', "opportunity_score is missing or not a number"),
    ('"risk_level": "low",', "", "risk_level is missing or not a str"),
    ('"recommended_next_action": "validate", ', "", "recommended_next_action is missing"),
    ('"opportunity_packet_id": packet["id"]', '"opportunity_packet_id": "another-packet"',
     "assesses packet 'another-packet', not the one GREG sent"),
])
def test_an_assessment_greg_cannot_read_or_did_not_ask_for_is_refused_by_name(tmp_path, old, new, named):
    """Without the field the wire schema still admits the assessment, and the memo's render raised a KeyError."""
    params, ctx = _organs(tmp_path, RAILSCOUT_STUB)
    _engine(params, old, new)
    with pytest.raises(CapabilityError, match="WealthMachine assessment breaks GREG's consumer contract: .*" + named):
        ventures.assess(params, ctx)
    assert not list((tmp_path / "out").rglob("*.md")), "no memo is delivered from a broken assessment"


def test_every_assessment_field_greg_reads_is_in_the_contract(tmp_path):
    params, ctx = _organs(tmp_path, RAILSCOUT_STUB)
    inputs = ventures.assess(params, ctx)["inputs"]
    assessment, packet = inputs["assessment"], inputs["packet"]
    assert ventures.wealthmachine_assessment_problems(assessment, packet) == []
    assert set(ventures.STABLE_ASSESSMENT) <= set(ASSESSMENT_FIELDS), "the appraiser compares only contracted fields"
    for field in ASSESSMENT_FIELDS:
        broken = {k: v for k, v in assessment.items() if k != field}
        assert any(p.startswith(field) for p in ventures.wealthmachine_assessment_problems(broken, packet)), field
    for field in ("case", "stance", "severity", "argument"):
        broken = copy.deepcopy(assessment)
        del broken["cases"][1][field]
        assert ventures.wealthmachine_assessment_problems(broken, packet) == [
            f"cases[1].{field} is missing or not a str"], field
    assert ventures.wealthmachine_assessment_problems(["go"], packet) == ["the assessment is not an object"]


@pytest.mark.parametrize("organ, drop, named", [
    ("railscout", ("appraisal", "failure"), "RailScout receipt: appraisal.failure is missing"),
    ("railscout", (), "RailScout receipt: the receipt is not an object"),
    ("assessment", ("risk_level",), "WealthMachine assessment: risk_level is missing"),
    ("assessment", ("requires_human_approval",), "requires_human_approval is missing"),
])
def test_the_appraiser_refutes_a_stored_receipt_that_lacks_a_field_instead_of_raising(tmp_path, organ, drop, named):
    params, ctx = _organs(tmp_path, RAILSCOUT_STUB)
    edited = copy.deepcopy(ventures.assess(params, ctx))
    target = edited["inputs"]
    path = (organ, *drop)
    for key in path[:-1]:
        target = target[key]
    del target[path[-1]]
    edited["inputs_digest"] = ventures.inputs_digest(edited["inputs"])
    ok, detail = ventures.verify_delivery(edited, ctx.deliver_root)
    assert not ok and "consumer contract" in detail and named in detail, detail


def _railscout_checkout() -> Path:
    root = os.environ.get("GREG_TEST_RAILSCOUT")
    if not root:
        if os.environ.get("GREG_REQUIRE_RAILSCOUT") == "1":
            pytest.fail("GREG_REQUIRE_RAILSCOUT=1 and GREG_TEST_RAILSCOUT is unset: the RailScout consumer contract "
                        "cannot be checked against the real organ, and it may not skip", pytrace=False)
        pytest.skip("set GREG_TEST_RAILSCOUT to a RailScout checkout (RAILSCOUT PR #9's appraiser)")
    return Path(root)


def test_the_real_railscout_receipt_meets_the_consumer_contract(tmp_path):
    rs = _railscout_checkout()
    signal = rs / "examples" / "project-source-packet"
    manifest = json.loads((signal / "manifest.json").read_text())
    receipt = ventures._organ(ventures._RAILSCOUT, manifest, str(rs), str(signal), cwd=rs)
    assert receipt["appraisal"]["version"] == ventures.RAILSCOUT_RECEIPT_VERSION
    assert ventures.railscout_receipt_problems(receipt, manifest) == []
    packet = ventures.packet_from_appraisal(receipt)
    assert packet["source_ref"] == receipt["receipt_sha256"] and packet["evidence"]
    assert any("cites source" in p for p in ventures.railscout_receipt_problems(
        {**receipt, "appraisal": {**receipt["appraisal"], "claims": [
            dict(receipt["appraisal"]["claims"][0], source_id="nowhere")]}}, manifest))


def test_the_requirement_switch_turns_a_missing_checkout_into_a_failure(monkeypatch):
    monkeypatch.delenv("GREG_TEST_RAILSCOUT", raising=False)
    monkeypatch.setenv("GREG_REQUIRE_RAILSCOUT", "1")
    with pytest.raises(pytest.fail.Exception, match="may not skip"):
        _railscout_checkout()
    monkeypatch.delenv("GREG_REQUIRE_RAILSCOUT")
    with pytest.raises(pytest.skip.Exception):
        _railscout_checkout()


def test_the_consumer_workflow_runs_the_real_organ_without_a_skip_and_runs_the_gate():
    """GitHub Actions cannot run here, so this reads the workflow: RailScout is checked out at a pinned commit, the
    real-organ tests run with GREG_REQUIRE_RAILSCOUT=1 and the checkout paths, and the contract gate runs."""
    import shlex
    import yaml
    root = Path(__file__).resolve().parents[2]
    data = yaml.safe_load((root / ".github/workflows/railscout-consumer.yml").read_text())
    assert "pull_request" in data.get("on", data.get(True))
    steps = [s for job in data["jobs"].values() for s in job["steps"]]
    checkouts = {s["with"].get("repository"): s["with"] for s in steps if str(s.get("uses", "")).startswith(
        "actions/checkout") and s["with"].get("repository")}
    assert len(checkouts["dababiyoda/RAILSCOUT"]["ref"]) == 40, "pinned by commit"
    runs = {s.get("name"): (s, [shlex.split(l) for l in str(s.get("run", "")).splitlines() if l.strip()])
            for s in steps}
    gate = "scripts/ci/check_railscout_contract_mutants.py"
    assert any(["python", gate] in cmds for _, cmds in runs.values()) and (root / gate).is_file()
    [(step, cmds)] = [(s, c) for s, c in runs.values() if any("tests/unit/test_greg_railscout_contract.py" in x
                                                             for x in c)]
    assert str(step["env"]["GREG_REQUIRE_RAILSCOUT"]) == "1"
    assert step["env"]["GREG_TEST_RAILSCOUT"].endswith(checkouts["dababiyoda/RAILSCOUT"]["path"])
    assert step["env"]["GREG_TEST_WMI"].endswith(checkouts["dababiyoda/WealthMachineIntelligence"]["path"])
    assert "tests/unit/test_greg_ventures.py" in cmds[0]
