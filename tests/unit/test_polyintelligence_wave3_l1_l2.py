"""Unit tests for Wave 3 Slice A: Layer 1 efference/homeostasis and Layer 2 stigmergy/quorum/ECON/auction."""
from __future__ import annotations

import ast
import hashlib
import json
import math
from pathlib import Path
import re
from types import SimpleNamespace

import pytest

from adapters import bridge_transport as bt
from events.spine import EVENT_TYPE_RE, EventError, EventSpine
from foundry.systems import observability
from greg import asks, daleobanks_bridge, metrics, organ_bridge, routing
from greg.capabilities import BUILTINS, InvocationContext, SecretBroker
from greg.cognition import cells, efference
from greg.cognition.genomes import collective, collective_b, crowd
from greg.journal import Journal
from greg.tools import contracts as tool_contracts
from greg.tools.gods_eye_view import GodsEyeViewAdapter
from greg.tools.hyperframes import HyperframesAdapter
from greg.tools.rea import ReaAdapter
from greg.tools.registry import list_adapters
from greg.tools.research_in import ResearchInAdapter
from greg.tools.voicestudio import VoiceStudioAdapter
from provenance.ledger import EvidenceLedger


def _make_journal() -> Journal:
    return Journal(EventSpine(EvidenceLedger("sha256:" + "0" * 64)), actor="spiffe://uniimente.internal/greg/w3a-test")


def _events_dicts(journal: Journal) -> list[dict]:
    return [
        {"type": e.type, "event_id": e.event_id, "payload": e.payload, "at": e.payload.get("at") or e.occurred_at}
        for e in journal.replay("")
    ]


# ---------------------------------------------------------------------------
# 1. Layer 1: efference.py + deterministic homeostatic hooks
# ---------------------------------------------------------------------------


def test_efference_predict_verify_and_structural_default():
    ro_hat = efference.predict_post_state("sensor.read", "read", {"id": 1}, consequence_class="read_only")
    assert ro_hat["structural_default"] is True
    assert ro_hat["guarded"] is False
    assert ro_hat["authority_created"] is False

    # Legacy read-only fixture returning None passes under structural default.
    res_none = efference.verify_post_state(ro_hat, None)
    assert res_none["ok"] is True and res_none["latched"] is False
    assert res_none["state"] == "OBSERVED_STRUCTURAL_DEFAULT"
    assert res_none["authority_created"] is False

    # Numeric residual computation.
    num_hat = efference.predict_post_state(
        "market.calc",
        "quote",
        {"sku": "x"},
        consequence_class="read_only",
        expected_keys=("price", "qty"),
        expected_numeric={"price": 10.0, "qty": 5.0},
    )
    assert num_hat["guarded"] is True and num_hat["structural_default"] is False
    res_num = efference.verify_post_state(num_hat, {"price": 13.0, "qty": 9.0})
    assert res_num["ok"] is True and res_num["latched"] is False
    assert res_num["residual"] == {"price": 3.0, "qty": 4.0}
    assert abs(res_num["residual_norm"] - 5.0) < 1e-9
    assert res_num["state"] == "OBSERVED_WITH_RESIDUAL"


@pytest.mark.parametrize(
    "consequence_class,o_next,expected_kwargs",
    [
        ("external_contact", None, {}),
        ("internal_write", None, {}),
        ("financial", "not-json{{{", {}),
        ("irreversible", b"\xff\xfe", {}),
        ("read_only", RuntimeError("boom"), {}),
        ("read_only", {"status": "ORGAN_CONTRADICTION"}, {}),
        ("read_only", {"efference_unreadable": True}, {}),
        ("read_only", {"a": 1}, {"expected_keys": ("a", "b")}),
        ("read_only", {"status": "ERROR"}, {"expected_status": "OK"}),
        ("read_only", {"sha256": "sha256:bad"}, {"expected_sha256": "sha256:good"}),
        ("read_only", {"x": float("nan")}, {"expected_numeric": {"x": 1.0}}),
    ],
)
def test_efference_unreadable_latch_matrix(consequence_class, o_next, expected_kwargs):
    o_hat = efference.predict_post_state(
        "target.op",
        "act",
        {"k": "v"},
        consequence_class=consequence_class,
        **expected_kwargs,
    )
    res = efference.verify_post_state(o_hat, o_next)
    assert res["ok"] is False
    assert res["latched"] is True
    assert res["latch_code"] == efference.EFFERENCE_UNREADABLE_LATCH
    assert res["state"] == "WAIT_ASK"
    assert res["retry_allowed"] is False
    assert res["authority_created"] is False


def test_latch_ask_text_passes_asks_validate_and_screen():
    prose = efference.latch_ask_text(
        target="daleobanks.publish",
        action="pub_1",
        prediction_id="sha256:" + "a" * 64,
        reason="post-action observation is missing (None)",
    )
    msg = {
        "request_id": "req-efference-1",
        "kind": "EFFERENCE_LATCH",
        "mission_id": "m:test",
        "action_id": "pub_1",
        "scope_digest": "sha256:" + "b" * 64,
        "why_now": prose["why_now"],
        "recommendation": prose["recommendation"],
        "alternatives": ["reconcile", "re-observe", "stop"],
        "authority_requested": {"capability": "daleobanks.publish", "action": "reconcile_efference_latch", "money_usd": 0.0},
        "consequence_of_no_response": prose["consequence_of_no_response"],
        "created_at": "2026-12-25T12:00:00Z",
        "reality_status": "RECORDED_LOCAL_MESSAGE",
    }
    asks.validate(msg)
    findings = asks.screen(msg)
    assert findings == [], f"unexpected asks wording findings: {findings}"


def test_l1_iglewicz_hoaglin_memetic_entropy_and_algedonic():
    # Normal series with positive MAD.
    ih_ok = efference.iglewicz_hoaglin_gate([10.0, 11.2, 9.5, 10.7, 8.9, 11.4, 10.3])
    assert ih_ok["flagged"] is False and ih_ok["status"] == "SUPPORTED" and ih_ok["authority_created"] is False

    # Extreme outlier.
    ih_bad = efference.iglewicz_hoaglin_gate([10, 11, 10, 9, 10, 11, 100])
    assert ih_bad["flagged"] is True and 6 in ih_bad["outlier_indices"] and ih_bad["status"] == "CONTRADICTED"

    # MAD == 0 constant baseline with shift -> no ZeroDivisionError, flags outlier cleanly.
    ih_mad0 = efference.iglewicz_hoaglin_gate([5.0, 5.0, 5.0, 5.0], candidate=6.0)
    assert ih_mad0["mad"] == 0.0 and ih_mad0["mad_zero_flag"] is True and ih_mad0["flagged"] is True

    # Too short -> abstain.
    ih_short = efference.iglewicz_hoaglin_gate([1.0, 2.0])
    assert ih_short["status"] == "UNRESOLVED_ABSTAIN" and ih_short["flagged"] is False

    # Memetic entropy guard.
    ref = "clear measured engineering report grounded in verified receipts and explicit uncertainty bounds"
    same = "clear measured engineering report grounded in verified receipts with explicit uncertainty"
    drifted = "buy now moon rocket hype unlimited guaranteed jackpot secret hack"
    me_ok = efference.memetic_entropy_guard(ref, same, max_drift=0.35)
    me_bad = efference.memetic_entropy_guard(ref, drifted, max_drift=0.35)
    me_empty = efference.memetic_entropy_guard(ref, "", max_drift=0.35)
    assert me_ok["voice_stable"] is True and me_ok["drifted"] is False and me_ok["authority_created"] is False
    assert me_bad["voice_stable"] is False and me_bad["drifted"] is True and me_bad["status"] == "CONTRADICTED"
    assert me_empty["status"] == "UNRESOLVED_ABSTAIN" and me_empty["drifted"] is True

    # VSM System 5 Algedonic bypass.
    alg_nom = efference.algedonic_survival_bypass(severity=0.2, threshold=0.85, signal="latency")
    alg_hi = efference.algedonic_survival_bypass(severity=0.95, threshold=0.85, signal="drift_spike")
    alg_stop = efference.algedonic_survival_bypass(severity=0.0, threshold=0.85, signal="stop", stop_requested=True)
    alg_nan = efference.algedonic_survival_bypass(severity=float("nan"), threshold=0.85, signal="bad")
    assert alg_nom["triggered"] is False and alg_nom["action"] == "NOMINAL"
    assert alg_hi["triggered"] is True and alg_hi["bypass_intermediate_layers"] is True
    assert alg_stop["triggered"] is True and alg_stop["action"] == "STOP_AND_ESCALATE"
    assert alg_nan["triggered"] is True and alg_nan["authority_created"] is False


def test_l1_existing_genome_wrappers():
    # CUSUM detects mean shift.
    cus = efference.cusum_check([0.0] * 10 + [5.0] * 15, mu0=0.0, sigma=1.0, delta=2.0, arl0=500.0)
    assert cus["status"] == "ANSWER" and cus["output"]["alarm"] is not None
    assert cus["primitive"] == "basal.sensing.cusum_two_sided" and cus["authority_created"] is False

    # NLMS online learner.
    xs = [[float(i), 1.0] for i in range(1, 10)]
    ys = [2.0 * row[0] + 1.0 for row in xs]
    nlms = efference.nlms_predict_update(xs, ys)
    assert nlms["status"] == "ANSWER" and len(nlms["output"]["predictions"]) == len(xs)
    assert nlms["primitive"] == "basal.learner.nlms" and nlms["authority_created"] is False

    # Token bucket admission.
    tb = efference.token_bucket_admit([0.0, 0.1, 0.2, 0.3], [1.0, 5.0, 2.0, 10.0], token_rate=1.0, bucket_size=2)
    assert tb["status"] == "ANSWER" and tb["output"]["admitted_count"] >= 2
    assert tb["primitive"] == "basal.rate.value_tiered_token_bucket" and tb["authority_created"] is False

    # Hamming SECDED single-bit repair & double-bit detection.
    # Valid secded_8_4 codeword for data 0000 is 00000000; 1-bit flip -> corrected; 2-bit flip -> uncorrectable.
    ham = efference.hamming_secded_check(["00000000", "00000001", "00000011"])
    assert ham["status"] == "ANSWER" and ham["output"]["status"] == ["ok", "corrected", "uncorrectable"]
    assert ham["primitive"] == "basal.repair.hamming_syndrome" and ham["authority_created"] is False


# ---------------------------------------------------------------------------
# 2. All 5 tool adapters + registry invariant + outbound canary hook slot
# ---------------------------------------------------------------------------


def test_all_five_tool_adapters_efference_and_canary_slot(monkeypatch):
    assert list_adapters() == ("voicestudio", "hyperframes", "gods_eye_view", "rea")

    def _check_dry(env: dict):
        assert env["ok"] is True and env["dry_run"] is True
        expected_sha = "sha256:" + hashlib.sha256(tool_contracts.canonical_json(env["payload"]).encode()).hexdigest()
        assert env["result_sha256"] == expected_sha
        assert env["efference"]["latched"] is False
        assert env["efference"]["authority_created"] is False

    vs = VoiceStudioAdapter()
    hf = HyperframesAdapter()
    gev = GodsEyeViewAdapter()
    rea = ReaAdapter()
    ri = ResearchInAdapter()

    _check_dry(vs.invoke("list_voices", {}, dry_run=True))
    _check_dry(hf.invoke("inspect", {}, dry_run=True))
    _check_dry(gev.invoke("health_status", {}, dry_run=True))
    _check_dry(rea.invoke("doctor", {}, dry_run=True))
    _check_dry(ri.invoke("health", {}, dry_run=True))

    # Guarded live unreadable post-observations latch to EFFERENCE_UNREADABLE_LATCH.
    vs_live = VoiceStudioAdapter(transport=lambda *a, **kw: None)
    vs_env = vs_live.invoke("list_voices", {}, dry_run=False, context={"stop_check": lambda: False})
    assert vs_env["ok"] is False and vs_env["error_code"] == efference.EFFERENCE_UNREADABLE_LATCH
    assert vs_env["payload"]["retry_allowed"] is False

    rea_live = ReaAdapter(
        sandbox_probe=lambda: True,
        node_version_probe=lambda: "v24.14.0",
        transport=lambda *a, **kw: None,
    )
    rea_env = rea_live.invoke("list_tools", {}, dry_run=False, context={"stop_check": lambda: False})
    assert rea_env["ok"] is False and rea_env["error_code"] == efference.EFFERENCE_UNREADABLE_LATCH

    ri_live = ResearchInAdapter(
        http_request=lambda *a, **kw: (200, {}, {"unreadable": True}),
    )
    # Wait: research_in wraps resp_body inside payload={"status": 200, "body": resp_body, "live": False}
    # Passing top-level unreadable payload directly to _efference_finalize_envelope tests the latch contract.
    ri_ohat = ri._efference_predict("health", {}, consequence_class="read_only", dry_run=False, expected_keys=("status", "body", "live"))
    ri_latched = ri._efference_finalize_envelope(
        ri_ohat,
        ri._ok_envelope(action="health", dry_run=False, payload={"unreadable": True}),
        force_guard=True,
    )
    assert ri_latched["ok"] is False and ri_latched["error_code"] == efference.EFFERENCE_UNREADABLE_LATCH
    ri_ok_env = ri_live.invoke("health", {}, dry_run=False, context={"stop_check": lambda: False})
    assert ri_ok_env["ok"] is True and ri_ok_env["efference"]["latched"] is False

    gev_live = GodsEyeViewAdapter(
        node_version_probe=lambda: "v24.14.0",
        http_get=lambda *a, **kw: (200, {}, {"sats": 3}),
    )
    gev_ok = gev_live.invoke("get_public_feed", {"endpoint": "/api/celestrak/stations"}, dry_run=False, context={"stop_check": lambda: False})
    assert gev_ok["ok"] is True and gev_ok["payload"]["body"] == {"sats": 3} and gev_ok["efference"]["latched"] is False

    hf_live = HyperframesAdapter(
        node_path="/usr/bin/node",
        node_version_probe=lambda: "v24.14.0",
        runner=lambda *a, **kw: {"returncode": 0, "stdout": "ok", "stderr": ""},
    )
    hf_ok = hf_live.invoke("inspect", {}, dry_run=False, context={"stop_check": lambda: False})
    assert hf_ok["ok"] is True and hf_ok["efference"]["latched"] is False

    # OutboundCanaryError hook slot must block emission and never be swallowed.
    def _trip(env):
        if "LEAK_ME" in json.dumps(env):
            raise tool_contracts.OutboundCanaryError("canary tripped")

    tool_contracts.set_outbound_canary_hook(_trip)
    try:
        assert tool_contracts.get_outbound_canary_hook() is _trip
        with pytest.raises(tool_contracts.OutboundCanaryError, match="canary tripped"):
            ri.invoke("search", {"q": "LEAK_ME"}, dry_run=True)
        vs_leak = VoiceStudioAdapter(transport=lambda *a, **kw: {"audio": "LEAK_ME"})
        with pytest.raises(tool_contracts.OutboundCanaryError, match="canary tripped"):
            vs_leak.invoke("list_voices", {}, dry_run=False, context={"stop_check": lambda: False})
        hf_leak = HyperframesAdapter(
            node_path="/usr/bin/node",
            node_version_probe=lambda: "v24.14.0",
            runner=lambda *a, **kw: {"returncode": 0, "stdout": "LEAK_ME", "stderr": ""},
        )
        with pytest.raises(tool_contracts.OutboundCanaryError, match="canary tripped"):
            hf_leak.invoke("inspect", {}, dry_run=False, context={"stop_check": lambda: False})
    finally:
        tool_contracts.set_outbound_canary_hook(None)


# ---------------------------------------------------------------------------
# 3. organ_bridge.py & observability.py (3A-Journal-Safe)
# ---------------------------------------------------------------------------


def test_organ_bridge_efference_post_binding_and_correlate_clean(monkeypatch):
    monkeypatch.setenv(bt.SIGNING_KEY_ENV, "test-w3a-bridge-key")
    journal = _make_journal()
    cache = bt.NonceCache()
    mid = "m:w3a-organ"

    p_body = json.dumps({"id": "p-1"}).encode()
    p_headers = bt.build_headers(p_body, identity="daleobanks", schema_version="1.1", idempotency_key="p-1", trace_id="tr-1")

    # Tampered message -> ZERO events (including zero efference.*!).
    with pytest.raises(bt.BridgeSecurityError):
        organ_bridge.record_exchange(
            journal,
            mission_id=mid,
            headers=p_headers,
            body=p_body + b"x",
            nonce_cache=cache,
            expected_sender="daleobanks",
            expected_operation="opportunity.evaluate",
        )
    assert journal.replay("") == []

    # Valid exchange emits efference.predicted + efference.residual, NEVER mission.*!
    organ_bridge.record_exchange(
        journal,
        mission_id=mid,
        headers=p_headers,
        body=p_body,
        nonce_cache=cache,
        expected_sender="daleobanks",
        expected_operation="opportunity.evaluate",
    )
    assert len(journal.replay("efference.predicted")) == 1
    assert len(journal.replay("efference.residual")) == 1
    assert journal.replay("mission.observed") == []
    assert journal.replay("mission.appraised") == []
    assert journal.replay("mission.action") == []
    assert journal.replay("mission.achieved") == []

    # Replayed message -> ZERO extra events.
    before = len(journal.replay(""))
    with pytest.raises(bt.BridgeSecurityError):
        organ_bridge.record_exchange(
            journal,
            mission_id=mid,
            headers=p_headers,
            body=p_body,
            nonce_cache=cache,
            expected_sender="daleobanks",
            expected_operation="opportunity.evaluate",
        )
    assert len(journal.replay("")) == before

    # Bad trace binding -> rejected at _check_binding, ZERO extra efference.* events.
    b_body = json.dumps({"id": "p-2"}).encode()
    b_headers = bt.build_headers(
        b_body,
        identity="wealthmachine",
        schema_version="1.1",
        idempotency_key="p-2",
        recipient="kernel",
        operation="assessment.report",
        trace_id="tr-OTHER",
    )
    with pytest.raises(organ_bridge.MissionBindingError):
        organ_bridge.record_exchange(
            journal,
            mission_id=mid,
            headers=b_headers,
            body=b_body,
            nonce_cache=cache,
            expected_sender="wealthmachine",
            expected_recipient="kernel",
            expected_operation="assessment.report",
        )
    assert len(journal.replay("efference.predicted")) == 1

    # Second valid exchange + appraisal: observability.correlate() skips efference.* spans.
    a_body = json.dumps({"opportunity_packet_id": "p-1", "go_no_go": "needs_more_evidence"}).encode()
    a_headers = bt.build_headers(
        a_body,
        identity="wealthmachine",
        schema_version="1.1",
        idempotency_key="a-1",
        recipient="kernel",
        operation="assessment.report",
        trace_id="tr-1",
        request_digest=bt.body_digest(p_body),
    )
    organ_bridge.record_exchange(
        journal,
        mission_id=mid,
        headers=a_headers,
        body=a_body,
        nonce_cache=cache,
        expected_sender="wealthmachine",
        expected_recipient="kernel",
        expected_operation="assessment.report",
        request_digest=bt.body_digest(p_body),
    )
    organ_bridge.record_appraisal(
        journal,
        mission_id=mid,
        reproduced={"go_no_go": True},
        invariants={"human_approval_required": True},
        appraiser="kernel-appraiser",
    )
    spans = observability.correlate(_events_dicts(journal), mid)["missions"][mid]["spans"]
    assert [s["kind"] for s in spans] == ["organ.observed", "organ.observed", "organ.appraised"]
    assert len(journal.replay("efference.predicted")) == 2
    assert len(journal.replay("efference.residual")) == 2
    assert metrics.vepmc(journal)["VEPMC"] == 0
    assert routing.track_record(journal) == {}


# ---------------------------------------------------------------------------
# 4. greg/daleobanks_bridge.py (no orbit import, unreadable JSON latch)
# ---------------------------------------------------------------------------


def test_daleobanks_bridge_unreadable_latch_memetic_and_no_orbit(tmp_path, monkeypatch):
    # Ensure daleobanks_bridge.py performs no top-level orbit import (lazy import only inside render_orbit_surface).
    src = Path(daleobanks_bridge.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Import):
            assert all("orbit" not in alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert "orbit" not in (node.module or "")

    journal = _make_journal()
    fake_root = tmp_path / "db"
    fake_root.mkdir()
    fake_py = fake_root / "python"
    fake_py.write_text("#!/bin/sh\nexit 0\n")
    fake_py.chmod(0o755)
    draft = tmp_path / "draft.txt"
    source = tmp_path / "source.txt"
    draft.write_text("buy now moon hype secret jackpot")
    source.write_text("measured factual report")
    ctx = InvocationContext(
        workspace=tmp_path / "ws",
        read_roots=(tmp_path,),
        secrets=SecretBroker(tmp_path / "s.json"),
        manifest=BUILTINS["daleobanks.verify"][0],
        mission_id="m:db-w3a",
        grant_id="g-1",
        journal=journal,
    )
    params = {"daleobanks_root": str(fake_root), "python": str(fake_py), "draft": str(draft), "source": str(source)}

    # Unreadable JSON stdout triggers EFFERENCE_UNREADABLE_LATCH + journal latch event.
    monkeypatch.setattr(
        daleobanks_bridge.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout="<<<not json>>>", stderr=""),
    )
    with pytest.raises(daleobanks_bridge.CapabilityError, match=efference.EFFERENCE_UNREADABLE_LATCH):
        daleobanks_bridge._run(params, ctx, "verify")
    assert len(journal.replay("efference.latched")) == 1
    assert journal.replay("efference.residual")[0].payload["latched"] is True

    # Memetic-Entropy voice drift check inside verify() is monotonically stricter.
    monkeypatch.setattr(
        daleobanks_bridge,
        "_run",
        lambda *a: {
            "ethics": {"approved": True, "reasons": []},
            "critic": {"blocking_issues": []},
            "firewall": {"risk": 0.0, "patterns": []},
        },
    )
    ver = daleobanks_bridge.verify(
        {**params, "voice_reference": "measured engineering report grounded in verified primary receipts"},
        ctx,
    )
    assert ver["authority_created"] is False
    assert ver["verdict"] == "REJECTED"
    assert ver["memetic_entropy"]["drifted"] is True
    assert ver["efference"]["latched"] is False

    # publish() latches efference on ORGAN_CONTRADICTION (live while disarmed).
    pub_ctx = InvocationContext(
        workspace=tmp_path / "ws",
        read_roots=(tmp_path,),
        secrets=SecretBroker(tmp_path / "s.json"),
        manifest=BUILTINS["daleobanks.publish"][0],
        mission_id="m:db-w3a",
        grant_id="g-2",
        journal=journal,
    )
    monkeypatch.setattr(
        daleobanks_bridge,
        "_run",
        lambda *a: {
            "kill_switch_armed": False,
            "results": {"x": {"post_id": "live-123", "dry_run": False}},
            "publish_gated": [],
            "platforms": ["x"],
            "ledger": {"chain_ok": True, "tail": []},
            "ethics": {"approved": True, "reasons": []},
            "critic": {"blocking_issues": []},
        },
    )
    pub = daleobanks_bridge.publish(params, pub_ctx)
    assert pub["status"] == "ORGAN_CONTRADICTION"
    assert pub["published"] == {}
    assert pub["efference"]["latched"] is True
    assert pub["efference"]["latch_code"] == efference.EFFERENCE_UNREADABLE_LATCH
    assert pub["authority_created"] is False


# ---------------------------------------------------------------------------
# 5. greg/missions.py::_pursue() efference latch -> neutral asks.record()
# ---------------------------------------------------------------------------


def test_missions_pursue_efference_latch_and_neutral_ask(tmp_path):
    from greg.body import Body
    from greg.capabilities import CapabilityManifest
    from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace

    home, key, body_id, _ = make_body(tmp_path)
    mid = "m:w3a-latch"
    note = workspace(home, mid) / "note.txt"
    spec = mission(
        mid,
        checks=[note_check("note", note, "done")],
        strategies=[
            {
                "action_id": "bad_obs_step",
                "capability": "w3a.unreadable_sensor",
                "target": "sensor:bad",
                "params": {},
                "advances": ["note"],
                "cost_usd": 0.0,
                "rationale": "read sensor observation for note check",
            }
        ],
        capabilities=["fs.read", "w3a.unreadable_sensor"],
        targets=["sensor:bad", "fs:note.txt"],
    )
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        manifest = CapabilityManifest(
            capability_id="w3a.unreadable_sensor",
            version="1.0.0",
            provider="test-fixture",
            function="sensor.read",
            description="test unreadable sensor",
            route="internal",
            consequence_class="read_only",
            inputs={"type": "object"},
            outputs={"type": "object"},
            target_prefix="sensor:",
            retry_safe=False,
            strengthens=("proof",),
        )
        body.registry.register(
            manifest,
            lambda params, ctx: {"efference_unreadable": True, "raw": "???"},
            state="ATTACHED",
        )
        body.boot()
        body.tick()

        assert len(body.journal.replay("efference.predicted")) >= 1
        residuals = [e.payload for e in body.journal.replay("efference.residual") if e.payload.get("mission_id") == mid]
        assert residuals and residuals[0]["latched"] is True
        latches = [e.payload for e in body.journal.replay("efference.latched") if e.payload.get("mission_id") == mid]
        assert latches and latches[0]["latch_code"] == efference.EFFERENCE_UNREADABLE_LATCH
        assert latches[0]["retry_allowed"] is False

        req_events = [
            e.payload
            for e in body.journal.replay("decision.requested")
            if e.payload.get("mission_id") == mid and e.payload.get("kind") == "EFFERENCE_LATCH"
        ]
        assert len(req_events) == 1
        assert body.journal.replay("ask.wording_withheld") == []

        actions = [e.payload for e in body.journal.replay("mission.action") if e.payload.get("mission_id") == mid]
        assert actions and actions[0]["status"] == "UNCERTAIN"
        assert metrics.vepmc(body.journal)["VEPMC"] == 0


# ---------------------------------------------------------------------------
# 6. Layer 2: Journal-backed stigmergy, evaporation, quorum, Dawid-Skene, ECON, Bertsekas
# ---------------------------------------------------------------------------


def test_layer2_digital_cell_and_blackboard_idempotent_revisioned_keys():
    # DigitalCellContract cannot escalate authority.
    contract = cells.DigitalCellContract(cell_id="cell-1", role="synthesizer", scope="s:test")
    assert contract.to_dict()["authority_created"] is False
    with pytest.raises(ValueError):
        cells.DigitalCellContract(cell_id="cell-bad", role="x", scope="s:test", authority_created=True)
    with pytest.raises(ValueError):
        cells.DigitalCellContract(cell_id="cell-bad", role="x", scope="s:test", authority_ceiling="external_contact")

    # All L2 event kinds match EventSpine EVENT_TYPE_RE.
    for kind in (
        cells.STIGMERGY_HYPOTHESIS_EVENT,
        cells.STIGMERGY_PHEROMONE_EVENT,
        cells.STIGMERGY_EVAPORATED_EVENT,
        cells.STIGMERGY_QUORUM_EVENT,
        cells.ECON_LIKELIHOOD_EVENT,
        cells.AUCTION_ALLOCATED_EVENT,
    ):
        assert EVENT_TYPE_RE.match("greg." + kind), kind

    journal = _make_journal()
    board = cells.StigmergicBlackboard(journal, "scope:alpha")
    ev1 = board.post_hypothesis("h1", "claim one", citations=["doc:1"], initial_weight=2.0, rev=1)
    # Identical retry is idempotent.
    ev1_dup = board.post_hypothesis("h1", "claim one", citations=["doc:1"], initial_weight=2.0, rev=1)
    assert ev1_dup.event_id == ev1.event_id
    # Conflicting payload with same revision is rejected by Journal.record().
    with pytest.raises(EventError):
        board.post_hypothesis("h1", "TAMPERED claim", citations=["doc:1"], initial_weight=2.0, rev=1)
    # Higher revision updates cleanly.
    board.post_hypothesis("h1", "refined claim one", citations=["doc:1", "doc:2"], initial_weight=3.0, rev=2)
    board.evaporate_branch("h1", factor=0.5, reason="counterexample", rev=1)
    state = board.project_state()
    assert state["hypotheses"]["h1"]["weight"] == pytest.approx(1.5)
    assert state["hypotheses"]["h1"]["evaporated"] is True
    assert state["authority_created"] is False


def test_layer2_research_in_synthesis_and_railscout_allocation_replay():
    journal = _make_journal()

    hypotheses = [
        {"id": "H_A", "statement": "Route A minimizes delay", "citations": ["c1", "c2"], "initial_weight": 1.0},
        {"id": "H_B", "statement": "Route B minimizes delay", "citations": ["c3"], "initial_weight": 1.0},
    ]
    # Clear Dawid-Skene signal: w0,w1,w2 reliable, w3 spammer/adversary.
    votes = {
        "i0": {"w0": 0, "w1": 0, "w2": 0, "w3": 1},
        "i1": {"w0": 0, "w1": 0, "w2": 0, "w3": 1},
        "i2": {"w0": 1, "w1": 1, "w2": 1, "w3": 0},
        "i3": {"w0": 1, "w1": 1, "w2": 1, "w3": 0},
        "i4": {"w0": 0, "w1": 0, "w2": 0, "w3": 1},
        "i5": {"w0": 1, "w1": 1, "w2": 1, "w3": 0},
    }
    observers = [
        {"observer_id": "o1", "group": "g1", "accuracy": 0.90, "vote": "H_A"},
        {"observer_id": "o2", "group": "g2", "accuracy": 0.90, "vote": "H_A"},
        {"observer_id": "o3", "group": "g3", "accuracy": 0.85, "vote": "H_A"},
        {"observer_id": "o4", "group": "g4", "accuracy": 0.80, "vote": "H_B"},
    ]
    res = cells.run_research_in_synthesis(
        journal,
        scope="research-in:m1",
        problem_id="p:research-1",
        hypotheses=hypotheses,
        votes=votes,
        num_classes=2,
        observer_rows=observers,
        quorum=0.80,
        minimum_independent=2,
        refuted_hypotheses=["H_B"],
        evaporation_factor=0.6,
    )
    assert res["authority_created"] is False
    assert res["abstention_state"] == "NONE"
    assert res["output"]["winner"] == "H_A"
    assert res["output"]["quorum_reached"] is True
    assert res["output"]["early_exit"] is True
    assert res["output"]["groups_saved"] >= 1
    assert res["output"]["blackboard_hypotheses"]["H_B"]["weight"] == pytest.approx(0.4)
    assert res["output"]["blackboard_hypotheses"]["H_B"]["evaporated"] is True
    ds_rel = res["output"]["dawid_skene"]["worker_reliability"]
    assert ds_rel["w0"] > ds_rel["w3"]
    assert res["output"]["econ_posterior"]["H_A"] > res["output"]["econ_posterior"]["H_B"]

    # Idempotent replay yields identical evidence_refs.
    res_replay = cells.run_research_in_synthesis(
        journal,
        scope="research-in:m1",
        problem_id="p:research-1",
        hypotheses=hypotheses,
        votes=votes,
        num_classes=2,
        observer_rows=observers,
        quorum=0.80,
        minimum_independent=2,
        refuted_hypotheses=["H_B"],
        evaporation_factor=0.6,
    )
    assert res_replay["evidence_refs"] == res["evidence_refs"]

    # Direct ECON & quorum_early_exit sanity checks.
    econ = cells.econ_pool_log_likelihoods(["A", "B"], [{"A": 2.0, "B": 0.0}, {"A": 1.0, "B": 0.0}])
    assert econ["choice"] == "A" and math.isclose(sum(econ["posterior"].values()), 1.0, rel_tol=1e-9)
    assert cells.dawid_skene_reliability({"crowd_votes": votes, "num_classes": 2})["converged"] is True

    # RAILSCOUT Bertsekas auction allocation with dual-bound optimality certificate.
    alloc_receipt = cells.run_railscout_allocation(
        journal,
        scope="railscout:m1",
        problem_id="p:railscout-1",
        task_values=[[10, 4], [7, 9], [2, 8]],
        agent_capacities=[1, 2],
        task_labels=["t0", "t1", "t2"],
        agent_labels=["a0", "a1"],
    )
    assert alloc_receipt["authority_created"] is False
    assert alloc_receipt["abstention_state"] == "NONE"
    assert alloc_receipt["output"]["optimal_certified"] is True
    assert alloc_receipt["output"]["total_value"] == 27
    assert alloc_receipt["output"]["duality_gap"] < 1.0
    assert len(journal.replay(cells.AUCTION_ALLOCATED_EVENT)) == 1
    assert cells.bertsekas_allocate_checked([[10, 4], [7, 9], [2, 8]], [1, 2])["optimal_certified"] is True
    assert metrics.vepmc(journal)["VEPMC"] == 0


# ---------------------------------------------------------------------------
# 7. Hygiene check: zero banned identifiers in owned non-test .py files
# ---------------------------------------------------------------------------


def test_owned_files_free_of_banned_identifiers():
    banned = re.compile(
        r"\b(effective_graduations|organ_stages|graduation_report|evolution_routing)\b|autonomy\.graduated"
    )
    root = Path(__file__).resolve().parents[2]
    owned = [
        "greg/cognition/efference.py",
        "greg/tools/contracts.py",
        "greg/tools/voicestudio.py",
        "greg/tools/hyperframes.py",
        "greg/tools/gods_eye_view.py",
        "greg/tools/rea.py",
        "greg/tools/research_in.py",
        "greg/organ_bridge.py",
        "foundry/systems/observability.py",
        "greg/daleobanks_bridge.py",
        "greg/missions.py",
        "greg/cognition/cells.py",
        "greg/cognition/genomes/collective.py",
        "greg/cognition/genomes/collective_b.py",
        "greg/cognition/genomes/crowd.py",
    ]
    for rel in owned:
        text = (root / rel).read_text(encoding="utf-8")
        assert banned.search(text) is None, f"banned identifier found in {rel}"


def test_iter2_daleobanks_bridge_latches_parseable_invalid_json(tmp_path, monkeypatch):
    fake_root = tmp_path / "db"
    fake_root.mkdir()
    fake_py = fake_root / "python"
    fake_py.write_text("#!/bin/sh\nexit 0\n")
    fake_py.chmod(0o755)
    draft = tmp_path / "draft.txt"
    source = tmp_path / "source.txt"
    draft.write_text("clean factual note")
    source.write_text("clean factual note")
    params = {"daleobanks_root": str(fake_root), "python": str(fake_py), "draft": str(draft), "source": str(source)}

    cases = [
        ("verify", "null"),
        ("verify", "{}"),
        ("verify", "[]"),
        ("verify", json.dumps({"ethics": None, "critic": {}, "firewall": {}})),
        ("publish", "null"),
        ("publish", "{}"),
        ("publish", json.dumps({"kill_switch_armed": False, "results": {}})),
        ("publish", json.dumps({"kill_switch_armed": False, "results": None, "ethics": {}, "critic": {}})),
    ]
    for idx, (action, stdout_val) in enumerate(cases):
        journal = _make_journal()
        ctx = InvocationContext(
            workspace=tmp_path / f"ws-{idx}",
            read_roots=(tmp_path,),
            secrets=SecretBroker(tmp_path / f"s-{idx}.json"),
            manifest=BUILTINS[f"daleobanks.{action}"][0],
            mission_id=f"m:db-iter2-{idx}",
            grant_id=f"g-{idx}",
            journal=journal,
        )
        monkeypatch.setattr(
            daleobanks_bridge.subprocess,
            "run",
            lambda *a, _out=stdout_val, **kw: SimpleNamespace(returncode=0, stdout=_out, stderr=""),
        )
        with pytest.raises(daleobanks_bridge.CapabilityError, match=efference.EFFERENCE_UNREADABLE_LATCH):
            daleobanks_bridge._run(params, ctx, action)
        assert len(journal.replay("efference.predicted")) == 1
        assert len(journal.replay("efference.residual")) == 1
        assert journal.replay("efference.residual")[0].payload["latched"] is True
        assert len(journal.replay("efference.latched")) == 1
        assert journal.replay("efference.latched")[0].payload["retry_allowed"] is False
        assert journal.replay("efference.latched")[0].payload["authority_created"] is False

