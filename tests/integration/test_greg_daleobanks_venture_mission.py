"""Three real organs in one founder-signed mission on a Body, and an observer that reconciles the organ's record.

Acceptance E.G3: ``templates.venture_post`` runs the real RailScout and WealthMachine (``venture.assess``), carries
only their binding verdict through a typed edge into a draft (``fs.write``), has the real DALEOBANKS check it
(``daleobanks.verify``), and asks DALEOBANKS's own publishing gate to post it (``daleobanks.publish``,
external_contact, so it waits for a founder DECISION). DALEOBANKS stays disarmed: no LIVE, no platform credentials,
no network posting. Nothing is published anywhere.

Acceptance E.G5: ``tests/greg_daleobanks_observer.py`` runs as a separate process. It opens the Body ledger
read-only and reads DALEOBANKS's DecisionLedger with DALEOBANKS's own code, and reports every disagreement between the
two as a contradiction; a planted mismatch in the organ's record is caught.

Skipped unless GREG_TEST_RAILSCOUT, GREG_TEST_WMI and GREG_TEST_DALEOBANKS name real checkouts; DALEOBANKS's
interpreter is GREG_TEST_DALEOBANKS_PYTHON or the checkout's .venv. The founder key is a per-test key, not Alfonso's.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from greg.body import Body, Layout
from greg.templates import venture_post
from tests.greg_fixtures import Clock, drop, make_body, signed

ROOT = Path(__file__).resolve().parents[2]


def _organs():
    rs, wmi, dbk = (os.environ.get(k) for k in ("GREG_TEST_RAILSCOUT", "GREG_TEST_WMI", "GREG_TEST_DALEOBANKS"))
    if not (rs and wmi and dbk):
        return None
    python = Path(os.environ.get("GREG_TEST_DALEOBANKS_PYTHON") or Path(dbk) / ".venv/bin/python")
    if not python.exists():
        return None
    return Path(rs), Path(wmi), Path(dbk), python


ORGANS = _organs()
pytestmark = pytest.mark.skipif(ORGANS is None, reason="set GREG_TEST_RAILSCOUT, GREG_TEST_WMI and "
                                                       "GREG_TEST_DALEOBANKS (with GREG_TEST_DALEOBANKS_PYTHON or a "
                                                       ".venv in it) to real organ checkouts")


def _tick(body, clock, n=1):
    states = []
    for _ in range(n):
        clock.advance(30)
        states.append(body.tick()["missions"][0]["state"])
    return states


def observe(home: Path, mission_id: str) -> dict:
    """The observer in its own process, as an outside party would run it."""
    _, _, dbk, python = ORGANS
    proc = subprocess.run([sys.executable, "-m", "tests.greg_daleobanks_observer", str(home), mission_id, str(dbk),
                           str(python)], cwd=ROOT, capture_output=True, text=True, timeout=120,
                          env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert proc.returncode == 0, proc.stdout[-1000:] + proc.stderr[-2000:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def ran(tmp_path_factory):
    """One run of the mission; the tests below read what it left, and copy it before planting anything."""
    rs, wmi, dbk, python = ORGANS
    for name in ("LIVE", "X_API_KEY", "X_ACCESS_TOKEN", "X_BEARER_TOKEN"):
        assert not os.environ.get(name), f"{name} is set: this test must never run an armed DALEOBANKS"
    tmp = tmp_path_factory.mktemp("venture-post")
    home, key, body_id, _ = make_body(tmp, read_roots=[rs, wmi, dbk, python.parent.parent])
    signal = rs / "examples" / "project-source-packet"
    spec = venture_post(railscout_root=str(rs), wmi_root=str(wmi), manifest=str(signal / "manifest.json"),
                        source_root=str(signal), daleobanks_root=str(dbk), python=str(python),
                        preauthorize_internal=True)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    workspace = Layout(home).home / "workspace" / spec["mission_id"].replace(":", "_")
    organ_ledger = workspace / "daleobanks" / "decision_ledger.jsonl"
    with Body(home, clock=clock) as body:
        body.boot()
        before = _tick(body, clock, 6)
        body.engine.book.rebuild()
        requests = body.engine.book.open_requests()
        draft = (workspace / "venture-post.txt").read_text()
        asked_before_approval = organ_ledger.is_file() and "greg_publish_request" in organ_ledger.read_text()
    assert before[-1] == "WAITING", before
    assert [r["authority_requested"].get("capability") for r in requests] == ["daleobanks.publish"], requests
    drop(home, signed(key, body_id, "DECISION", {"request_id": requests[0]["request_id"], "answer": "approve"}))
    with Body(home, clock=clock) as body:
        after = _tick(body, clock, 4)
        ledger = body.ledger
        events = {name: [e.payload for e in body.journal.replay(name)]
                  for name in ("mission.action", "mission.appraised")}
        grants = [r.payload for r in ledger.by_type("event") if r.payload.get("type") == "greg.authority.grant_issued"]
        receipts = {r.hash: r.payload for r in ledger.by_type("receipt")}
        chain = ledger.verify_chain()
    return dict(home=home, spec=spec, before=before, after=after, draft=draft, events=events, grants=grants,
                receipts=receipts, chain=chain, organ_ledger=organ_ledger, workspace=workspace,
                asked_before_approval=asked_before_approval)


def test_one_signed_mission_runs_three_real_organs_and_nothing_is_published(ran):
    spec, events = ran["spec"], ran["events"]
    assert "ACHIEVED" in ran["after"], ran["after"]
    assert not ran["asked_before_approval"], "DALEOBANKS was asked to publish before the founder decided"
    done = [e for e in events["mission.action"] if e["mission_id"] == spec["mission_id"] and e["status"] == "DONE"]
    by_capability = {e["capability"]: e for e in done}
    assert sorted(by_capability) == ["daleobanks.publish", "fs.write", "venture.assess"], done
    assert len(done) == 3, "each consequential action ran exactly once"

    assess = ran["receipts"][by_capability["venture.assess"]["receipt"]]["result"]["output"]
    assert assess["railscout_status"] == "NEEDS_EVIDENCE" and assess["verdict"] == "needs_more_evidence"
    assert assess["inputs"]["canonical"]["assessment_execution_authority"] is False     # RailScout + WMI ran
    assert "needs_more_evidence" in ran["draft"], "the draft carries the organs' verdict through the typed edge"

    # One Gate grant per consequential action, each on the Body ledger and named on that action's receipt.
    grant_ids = {g["grant_id"] for g in ran["grants"]}
    used = [ran["receipts"][e["receipt"]]["grant_id"] for e in done]
    assert len(set(used)) == 3 and set(used) <= grant_ids, (used, grant_ids)
    assert ran["chain"][0], ran["chain"]

    publish = ran["receipts"][by_capability["daleobanks.publish"]["receipt"]]
    out = publish["result"]["output"]
    assert out["status"] == "BLOCKED_BY_DALEOBANKS" and out["published"] == {}
    assert out["kill_switch_armed"] is False and all(v["dry_run"] for v in out["dry_run"].values())
    assert out["daleobanks_ledger"]["chain_ok"] is True                              # the real DALEOBANKS ran
    asked = [e["payload"] for e in out["daleobanks_ledger"]["tail"] if e["event"] == "greg_publish_request"]
    assert asked == [{"greg_mission": spec["mission_id"], "greg_grant": publish["grant_id"],
                      "content_sha256": hashlib.sha256(ran["draft"].encode()).hexdigest(),
                      "chars": len(ran["draft"])}]
    assert any(e["event"] == "publish_attempt" for e in out["daleobanks_ledger"]["tail"])

    appraised = [e for e in events["mission.appraised"] if e["mission_id"] == spec["mission_id"]]
    assert appraised and appraised[-1]["verdict"] == "VERIFIED", appraised


def test_the_outcome_sensor_reports_the_dry_run_block(ran):
    from greg.capabilities import BUILTINS, InvocationContext, SecretBroker
    from greg.daleobanks_bridge import publish_status
    from greg.journal import Journal
    from events.spine import EventSpine
    from provenance.ledger import EvidenceLedger
    config = json.loads((ran["home"] / "body.json").read_text())
    ledger = EvidenceLedger(config["constitution_hash"], str(ran["home"] / "ledger.jsonl"), read_only=True)
    try:
        ctx = InvocationContext(workspace=ran["workspace"], read_roots=(), secrets=SecretBroker(ran["home"] / "v.json"),
                                manifest=BUILTINS["daleobanks.outcome"][0], mission_id=ran["spec"]["mission_id"],
                                journal=Journal(EventSpine(ledger), actor="spiffe://uniimente.internal/greg/test"))
        status = publish_status({}, ctx)
    finally:
        ledger.close()
    assert status["requested"] and status["outcome"] == "BLOCKED_DRY_RUN" and status["organ_consistent"], status


def test_a_separate_observer_finds_the_organ_record_and_the_receipts_tell_one_story(ran):
    report = observe(ran["home"], ran["spec"]["mission_id"])
    assert report["contradictions"] == [] and report["consistent"], report
    assert report["body_chain_ok"] and report["organ_chain_ok"]
    assert "greg_publish_request" in report["organ_events"] and "publish_attempt" in report["organ_events"]


def _copy(ran, tmp_path) -> Path:
    import shutil
    home = tmp_path / "body"
    shutil.copytree(ran["home"], home)
    return home


def _organ_file(home: Path, ran) -> Path:
    return home / ran["workspace"].relative_to(ran["home"].resolve()) / "daleobanks" / "decision_ledger.jsonl"


def test_a_tampered_organ_record_is_reported_as_a_contradiction(ran, tmp_path):
    """Plant a mismatch in DALEOBANKS's own record: the observer must say so, never pass it silently."""
    home = _copy(ran, tmp_path)
    organ = _organ_file(home, ran)
    lines = organ.read_text().splitlines()
    entries = [json.loads(line) for line in lines]
    i = next(n for n, e in enumerate(entries) if e["event"] == "greg_publish_request")
    entries[i]["payload"]["greg_grant"] = "grant-that-the-kernel-never-issued"
    lines[i] = json.dumps(entries[i])
    organ.write_text("\n".join(lines) + "\n")
    report = observe(home, ran["spec"]["mission_id"])
    assert not report["consistent"]
    assert any("chain does not verify" in c for c in report["contradictions"]), report
    assert any("grant mismatch" in c for c in report["contradictions"]), report


def test_a_rechained_forgery_still_contradicts_the_kernel_receipts(ran, tmp_path):
    """A forger who re-chains DALEOBANKS's ledger with its own code passes the organ's chain check, so the grant,
    digest and witnessed-entry comparisons against the Body's receipts are what catch it."""
    _, _, dbk, python = ORGANS
    home = _copy(ran, tmp_path)
    organ = _organ_file(home, ran)
    forge = r'''
import json, sys
from services.ledger import DecisionLedger
src, dst = sys.argv[1], sys.argv[2]
old = [json.loads(l) for l in open(src) if l.strip()]
new = DecisionLedger(dst)
for e in old:
    p = dict(e.get("payload") or {})
    if e["event"] == "greg_publish_request":
        p["greg_grant"], p["content_sha256"] = "forged-grant", "0" * 64
    if e["event"] == "publish_attempt":
        p["chars"] = p.get("chars", 0) + 1
    if e["event"] == "publish_result":
        p["post_id"], p["dry_run"] = "1999999999", False      # a claimed live post the Body never receipted
    new.record(e["event"], p)
'''
    rebuilt = organ.with_name("rebuilt.jsonl")
    subprocess.run([str(python), "-c", forge, str(organ), str(rebuilt)], cwd=dbk, check=True, capture_output=True,
                   env={"PATH": f"{python.parent}:/usr/bin:/bin", "PYTHONPATH": str(dbk), "HOME": str(tmp_path),
                        "LEDGER_PATH": str(rebuilt)})
    rebuilt.replace(organ)
    report = observe(home, ran["spec"]["mission_id"])
    found = report["contradictions"]
    assert report["organ_chain_ok"] is True, "the forgery verifies by the organ's own code"
    assert any("grant mismatch" in c for c in found), found
    assert any("draft digest mismatch" in c for c in found), found
    assert any("witnessed by the Body receipt is missing or changed" in c for c in found), found
    assert any("character counts" in c for c in found), found
    assert any("publish results differ" in c for c in found), found
