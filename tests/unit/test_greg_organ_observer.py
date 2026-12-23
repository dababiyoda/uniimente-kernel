"""Acceptance E.G5 and E.G6(a): a separate observer reconciles organ records with the Body's Kernel receipts.

The observer (``python -m greg.organ_observer``) runs in its own process, opens the Body ledger read-only and each
organ's own record. It is not GREG's appraiser re-running organ code: it re-derives the DALEOBANKS DecisionLedger
chain itself and reports every mismatch as a contradiction. It also takes the census of constitutional planes.

The first tests drive the real DALEOBANKS organ (its interpreter: UNIIMENTE_DALEOBANKS_ROOT/UNIIMENTE_DALEOBANKS_PYTHON,
else ``../DALEOBANKS/.venv``) through a founder-signed, founder-approved mission on an in-process Body
(SANDBOX_VERIFIED). The rest stand in for DALEOBANKS's answer, as tests/unit/test_greg_daleobanks_outcome_projection.py
does, so the contradiction classes run in every CI job. Every founder key is a per-test key.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from greg import daleobanks_bridge as bridge
from tests.greg_fixtures import Clock, drop, make_body, mission, signed, workspace

ROOT = Path(__file__).resolve().parents[2]
DALEOBANKS = Path(os.environ.get("UNIIMENTE_DALEOBANKS_ROOT") or ROOT.parent / "DALEOBANKS")
PYTHON = Path(os.environ.get("UNIIMENTE_DALEOBANKS_PYTHON") or DALEOBANKS / ".venv/bin/python")
real_daleobanks = pytest.mark.skipif(not PYTHON.exists(), reason="no DALEOBANKS checkout with an installed interpreter")
MID = "m:observed-publish"


def _spec(params: dict) -> dict:
    return mission(MID, checks=[{"check_id": "known", "description": "the publish request's outcome is known",
                                 "sensor": {"capability": "daleobanks.outcome", "params": {},
                                            "target": "daleobanks:outcome"},
                                 "predicate": {"op": "equals", "field": "requested", "value": True}}],
                   strategies=[{"action_id": "request-publish", "capability": "daleobanks.publish",
                                "target": "daleobanks:publish", "params": params,
                                "advances": ["known"], "rationale": "one publish request through DALEOBANKS"}],
                   capabilities=["daleobanks.outcome"], targets=("daleobanks:*",))


def _publish_mission(tmp_path, *, real: bool) -> Path:
    """One founder-signed mission whose single action is a founder-approved daleobanks.publish request."""
    from greg.body import Body
    home, key, body_id, data = make_body(tmp_path, read_roots=[tmp_path / "data", DALEOBANKS] if real else None)
    (data / "post.txt").write_text("z3-solver 5.1.0.0 is on PyPI, after 5.0.0.0.")
    params = {"draft": str(data / "post.txt")}
    if real:
        params.update(daleobanks_root=str(DALEOBANKS), python=str(PYTHON))
    drop(home, signed(key, body_id, "MISSION", _spec(params)), "m.json")
    clock = Clock(datetime.now(UTC))
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(3):
            body.tick(); clock.advance(1)
        [request] = body.engine.book.open_requests()
    drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve",
                                                 "reason": "per-test founder key"}), "d.json")
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(4):
            body.tick(); clock.advance(1)
        assert [e for e in body.journal.replay("mission.achieved") if e.payload["mission_id"] == MID]
    return home


def _observer(home: Path, *extra: str) -> tuple[int, dict]:
    """The observer in its own process: it shares nothing with the Body but the files it reads."""
    done = subprocess.run([sys.executable, "-m", "greg.organ_observer", "--home", str(home), *extra], cwd=ROOT,
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode in (0, 3), done.stderr
    return done.returncode, json.loads(done.stdout)


def _organ_file(home: Path) -> Path:
    return workspace(home, MID) / "daleobanks" / "decision_ledger.jsonl"


@real_daleobanks
def test_a_separate_observer_reconciles_the_real_daleobanks_ledger_with_the_kernel_receipt(tmp_path):
    home = _publish_mission(tmp_path, real=True)
    organ = _organ_file(home)
    # DALEOBANKS's own verification of its own record, in its own interpreter.
    verify = ("import json,sys; from services.ledger import DecisionLedger; "
              "print(json.dumps(DecisionLedger(sys.argv[1]).verify_chain()))")
    own = subprocess.run([str(PYTHON), "-c", verify, str(organ)], check=False,
                         cwd=DALEOBANKS, env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(DALEOBANKS),
                                              "HOME": str(tmp_path)}, capture_output=True, text=True, timeout=120)
    assert own.returncode == 0 and json.loads(own.stdout.splitlines()[-1]) == [True, None], own.stderr
    code, report = _observer(home)
    assert code == 0 and report["verdict"] == "CONSISTENT", report["contradictions"]
    assert report["read_only"] is True and report["authority_created"] is False
    [observed] = [o for o in report["organs"] if o["capability"] == "daleobanks.publish"]
    assert observed["mission_id"] == MID and observed["organ_chain_ok"] is True and observed["witnessed_entries"]
    assert observed["receipt_status"] == "BLOCKED_BY_DALEOBANKS"         # disarmed: a request, never a post
    # A DALEOBANKS with its kernel_correlation interface (DALEOBANKS draft PR, E.G5 organ side) records the mission
    # and Gate grant on every publish entry, and the observer matches them; without it the match is by witnessed
    # entry hash only.
    records_correlation = (DALEOBANKS / "services" / "kernel_correlation.py").is_file()
    assert observed["correlation"] == ("metadata" if records_correlation else "content_addressed")
    if records_correlation:
        # one attempt, refused by DALEOBANKS's own disarmed gate, recorded as such; never a verified publication
        assert [a["state"] for a in observed["attempts"]] == ["REFUSED"] * len(observed["attempts"])
        assert observed["attempts"] and not any(a["publication_verified"] for a in observed["attempts"])
        assert observed["reconciliation"] == "RECONCILED"
    events = [json.loads(line)["event"] for line in organ.read_text().splitlines()]
    assert "publish_attempt" in events and "publish_result" in events
    # The receipt's Gate grant is the one the Body ledger dispatched for this action.
    from greg.body import observe
    with observe(home) as journal:
        dispatches = [r.payload["grant_id"] for r in journal.ledger.by_type("grant_dispatch")]
    assert observed["grant_id"] in dispatches
    # E.G6(a): the Body ledger is the only grant/receipt plane; DALEOBANKS's ledger is its own record, not a plane.
    assert report["planes"]["duplicate_planes"] == []
    assert report["kernel_records"]["receipt"] >= 1

    # Rewrite one witnessed organ entry and re-seal the chain so DALEOBANKS's own check still passes: only the
    # reconciliation with the Kernel receipt can catch it.
    entries = [json.loads(line) for line in organ.read_text().splitlines()]
    target = next(e for e in entries if e["event"] == "publish_result")
    target["payload"]["dry_run"] = False
    prev = "0" * 64
    for e in entries:
        e["prev_hash"] = prev
        e["hash"] = prev = hashlib.sha256(json.dumps({k: v for k, v in e.items() if k != "hash"}, sort_keys=True,
                                                     separators=(",", ":"), default=str).encode()).hexdigest()
    organ.write_text("".join(json.dumps(e, separators=(",", ":")) + "\n" for e in entries))
    code, report = _observer(home)
    assert code == 3 and report["verdict"] == "CONTRADICTED"
    assert any("rewritten" in c for c in report["contradictions"])
    assert any("does not count" in c for c in report["contradictions"])


@real_daleobanks
def test_a_second_constitutional_plane_beside_the_real_organ_run_is_reported(tmp_path):
    home = _publish_mission(tmp_path, real=True)
    from provenance.ledger import EvidenceLedger
    rogue = EvidenceLedger("sha256:" + "9" * 64, path=str(workspace(home, MID) / "daleobanks" / "plane.jsonl"))
    rogue.append("receipt", {"grant_id": "self-minted", "result": {"output": {}}})
    rogue.close()
    code, report = _observer(home)
    assert code == 3 and len(report["planes"]["duplicate_planes"]) == 2
    assert any("anchored to sha256:9" in c for c in report["contradictions"])
    assert any("second grant/receipt plane" in c for c in report["contradictions"])


def chain(*events):
    """A DecisionLedger written by DALEOBANKS's documented rule."""
    entries, prev = [], "0" * 64
    for seq, (event, payload) in enumerate(events, 1):
        entry = {"seq": seq, "ts": "2026-12-15T00:00:00+00:00", "event": event, "payload": payload, "prev_hash": prev}
        canonical = json.dumps(entry, sort_keys=True, separators=(",", ":"))
        entry["hash"] = prev = hashlib.sha256(canonical.encode()).hexdigest()
        entries.append(entry)
    return entries


def _stub(monkeypatch, entries_for, *, published=False):
    """DALEOBANKS stood in for: it writes ``entries_for(ctx)`` to its workspace ledger and answers as the organ does."""
    def daleobanks(params, ctx, action):
        entries = entries_for(ctx)
        (ctx.workspace / "daleobanks").mkdir(parents=True, exist_ok=True)
        (ctx.workspace / "daleobanks" / "decision_ledger.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in entries))
        return {"results": {"x": {"post_id": "1" if published else "dry-1", "dry_run": not published}},
                "kill_switch_armed": published, "platforms": ["x"], "publish_gated": [],
                "ledger": {"chain_ok": True,
                           "tail": [{k: e[k] for k in ("seq", "event", "payload", "hash")} for e in entries]},
                "ethics": {"approved": True}, "critic": {}}
    monkeypatch.setattr(bridge, "_run", daleobanks)


def test_an_organ_that_records_the_correlation_is_matched_by_mission_and_gate_grant(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(
        ("publish_attempt", {"platform": "x", "greg_mission": ctx.mission_id, "greg_grant": ctx.grant_id}),
        ("publish_result", {"platform": "x", "dry_run": True})))
    code, report = _observer(_publish_mission(tmp_path, real=False))
    assert code == 0 and report["verdict"] == "CONSISTENT", report["contradictions"]
    assert report["organs"][0]["correlation"] == "metadata"


def test_an_organ_record_naming_another_grant_is_a_contradiction(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(
        ("publish_attempt", {"platform": "x", "greg_mission": ctx.mission_id, "greg_grant": "grant-elsewhere"}),
        ("publish_result", {"platform": "x", "dry_run": True})))
    code, report = _observer(_publish_mission(tmp_path, real=False))
    assert code == 3 and any("grant-elsewhere" in c for c in report["contradictions"])


def test_an_organ_publish_no_receipt_witnessed_is_a_contradiction(tmp_path, monkeypatch):
    def entries(ctx):
        return chain(("publish_attempt", {"platform": "x", "greg_mission": ctx.mission_id, "greg_grant": ctx.grant_id}),
                     ("publish_result", {"platform": "x", "dry_run": True}))
    _stub(monkeypatch, entries)
    home = _publish_mission(tmp_path, real=False)
    organ = _organ_file(home)
    held = [json.loads(line) for line in organ.read_text().splitlines()]
    attempt = held[0]["payload"]
    extra = chain(*[(e["event"], e["payload"]) for e in held], ("publish_attempt", attempt))
    organ.write_text("".join(json.dumps(e) + "\n" for e in extra))
    code, report = _observer(home)
    assert code == 3 and any("witnessed by no receipt" in c for c in report["contradictions"])


def test_a_missing_or_broken_organ_record_is_a_contradiction_not_a_pass(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(("publish_attempt", {"platform": "x"}),
                                         ("publish_result", {"platform": "x", "dry_run": True})))
    home = _publish_mission(tmp_path, real=False)
    organ = _organ_file(home)
    code, report = _observer(home)
    assert code == 0 and report["organs"][0]["correlation"] == "content_addressed"
    organ.write_text(organ.read_text().replace('"platform": "x"', '"platform": "y"', 1))
    code, report = _observer(home)
    assert code == 3 and any("chain breaks at seq 1" in c for c in report["contradictions"])
    organ.unlink()
    code, report = _observer(home)
    assert code == 3 and any("is absent" in c for c in report["contradictions"])


def test_a_receipted_post_the_organ_never_recorded_live_is_a_contradiction(tmp_path, monkeypatch):
    _stub(monkeypatch, lambda ctx: chain(("publish_attempt", {"platform": "x"}),
                                         ("publish_result", {"platform": "x", "dry_run": True})), published=True)
    code, report = _observer(_publish_mission(tmp_path, real=False))
    assert code == 3 and any("recorded no live publish_result" in c for c in report["contradictions"])


def test_the_observer_with_nothing_to_reconcile_says_so(tmp_path):
    home, *_ = make_body(tmp_path)
    code, report = _observer(home)
    assert code == 0 and report["verdict"] == "NOTHING_TO_OBSERVE" and report["organs"] == []


@pytest.mark.skipif(not (os.environ.get("GREG_TEST_RAILSCOUT") and os.environ.get("GREG_TEST_WMI")),
                    reason="set GREG_TEST_RAILSCOUT and GREG_TEST_WMI to real organ checkouts")
def test_the_real_venture_mission_adds_no_plane_and_its_organ_output_carries_no_authority(tmp_path):
    """E.G6(a) on the cross-organ mission: RailScout and WealthMachine run for one founder-signed, founder-approved
    venture.assess. Observed from a separate process, the Body ledger is the only grant/receipt plane, no ledger under
    the Body home is anchored to another constitution, and the assessment asserts no execution authority."""
    from greg.body import Body
    from greg.templates import venture_assessment
    rs, wmi = Path(os.environ["GREG_TEST_RAILSCOUT"]), Path(os.environ["GREG_TEST_WMI"])
    signal = rs / "examples" / "project-source-packet"
    home, key, body_id, _ = make_body(tmp_path, read_roots=[rs, wmi])
    spec = venture_assessment(railscout_root=str(rs), wmi_root=str(wmi), manifest=str(signal / "manifest.json"),
                              source_root=str(signal))
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        body.tick(); clock.advance(30)
        body.engine.book.rebuild()
        [request] = body.engine.book.open_requests()
    drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve"}))
    with Body(home, clock=clock) as body:
        for _ in range(3):
            body.tick(); clock.advance(30)
    code, report = _observer(home, "--root", str(tmp_path))
    [venture] = [o for o in report["organs"] if o["capability"] == "venture.assess"]
    assert report["planes"]["duplicate_planes"] == []
    counts = report["kernel_records"]
    assert counts["grant_dispatch"] == counts["receipt"] == counts["outcome"] >= 1
    if not (wmi / "src" / "services" / "kernel_assessment_record.py").is_file():
        # a WealthMachine without its receiving interface keeps no organ-side record: unreconciled, never consistent
        assert code == 0 and report["verdict"] == "UNRECONCILED", report["contradictions"]
        assert venture["reconciliation"] == "NO_ORGAN_RECORD" and venture["contradictions"] == []
        return
    # E.G5: WealthMachine's own durable record of this assessment reconciles with the Kernel receipt
    assert code == 0 and report["verdict"] == "CONSISTENT", report["contradictions"]
    assert venture["reconciliation"] == "RECONCILED" and venture["contradictions"] == []
    assert venture["decision"] in ("go", "defer", "kill", "needs_more_evidence")
    assert any("not proof of demand" in limit for limit in venture["limitations"])
    from greg.body import observe
    with observe(home) as journal:
        dispatches = [r.payload["grant_id"] for r in journal.ledger.by_type("grant_dispatch")]
    assert venture["grant_id"] in dispatches
    # An assessment WealthMachine performed for this mission under a grant no receipt witnesses is reported, and a
    # claim it never completed is an unknown outcome, not a pass.
    state = Path(venture["organ_record"])
    from events.bridge_state import BridgeState
    from provenance.ledger import sha256_json
    with observe(home) as journal:
        anchor = journal.ledger.by_type("genesis")[0].payload["constitution_hash"]
    extra = BridgeState(str(state), anchor, owner="wealthmachine", legal_principal="alfonso_lopez")
    identity, _ = extra.begin(caller="kernel", operation="venture.assess", key="grant-nobody-receipted",
                              body_digest=sha256_json({}))
    extra.close()
    code, report = _observer(home, "--root", str(tmp_path))
    assert code == 3 and any("never completed and no receipt witnesses it" in c for c in report["contradictions"])
    state.unlink()
    code, report = _observer(home, "--root", str(tmp_path))
    assert code == 3 and any("is absent" in c for c in report["contradictions"])
