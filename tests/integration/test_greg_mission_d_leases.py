"""Mission D (multi-worker execution), acceptance D.G7: worker leases stay coherent over time, and the timeout path.

Before this file: lease.json recorded no expiry, the TimeoutExpired path of a worker was never driven, and a worker
could be receipted (and its result accepted) after its single-action grant had expired, because authority is
revalidated only before dispatch (policy/consequence_gate.py GRANT_TTL is 15 minutes; WorkOrder.timeout_seconds may
be 3600). The contract built here (the second of the two the acceptance record names): a WorkOrder is still
dispatched under its grant, its WorkerLease carries that grant's expiry, and a result that comes back after the
lease expired is recorded LEASE_EXPIRED, never committed, and never ACCEPTED by the independent appraisal, which
re-derives the expiry from the canonical ledger (the grant's issue record and the receipt's time), not from the
collector.

In-process Body with a test clock, a per-test Ed25519 key (not Alfonso's) and scripted worker doubles:
SANDBOX_VERIFIED. No model, network or real provider.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import time

import pytest

from greg import workers
from greg.body import Body
from policy import consequence_gate
from tests.greg_fixtures import Clock, drop, host_worker_confinement, make_body, signed, without_host_certificates, workspace
from tests.integration.test_greg_mission_d_handoffs import Double, _repo, _spec

MID = "m:two-workers"


def _when(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _one_worker(spec: dict) -> dict:
    spec["strategies"] = [s for s in spec["strategies"] if s["action_id"] == "worker-a"]
    spec["success_checks"] = [c for c in spec["success_checks"] if c["check_id"] == "a_accepted"]
    return spec


def _drive(tmp_path, monkeypatch, provider, *, one_worker=False, ticks=8, inspect=None, spec_kw=None):
    data = tmp_path / "data"
    data.mkdir()
    repo = _repo(data)
    home, key, bid, _ = make_body(tmp_path, read_roots=[data], worker_confinement=host_worker_confinement())
    monkeypatch.setitem(workers.PROVIDERS, "scripted", provider)
    spec = _spec(repo, **{"handoff": "bind", "requires": True, **(spec_kw or {})})
    drop(home, signed(key, bid, "MISSION", _one_worker(spec) if one_worker else spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        for _ in range(ticks):
            body.tick()
            clock.advance(60)
        out = {"m": body.engine.book.missions[MID], "home": home,
               "actions": [e.payload for e in body.journal.replay("mission.action")],
               "observed": [e.payload for e in body.journal.replay("mission.observed")],
               "issued": {r.payload["grant_id"]: r.payload for r in body.ledger.by_type("event")
                          if r.payload.get("type") == "greg.authority.grant_issued"},
               "receipts": {r.payload["grant_id"]: r for r in body.ledger.by_type("receipt")},
               "by_hash": {r.hash: r.payload for r in body.ledger.by_type("receipt")},
               "chain": body.ledger.verify_chain()[0]}
        if inspect is not None:
            out["inspected"] = inspect(body)
    return out


def _two_second_lease(monkeypatch):
    """A two-second grant. Since decision 2 (2026-12-15) GREG abstains from a worker whose lease leaves less than
    MIN_WORKER_SECONDS after the collection margin, so these tests, which drive a worker past such a lease, shrink
    both to fit it: the worker is still started, and still outlives its lease."""
    monkeypatch.setattr(consequence_gate, "GRANT_TTL", timedelta(seconds=2))
    monkeypatch.setattr(workers, "LEASE_COMMIT_MARGIN", 0.5)
    monkeypatch.setattr(workers, "MIN_WORKER_SECONDS", 0.5)


def _findings(run, check: str) -> list[str]:
    """The independent appraisal's findings, read from the receipt of the last observation of ``check``."""
    last = [o for o in run["observed"] if o["check_id"] == check][-1]
    return run["by_hash"][last["receipt"]]["result"]["output"]["findings"]


def _order(home, order: str) -> tuple[dict, dict]:
    root = workspace(home, MID) / "work-orders" / order
    return json.loads((root / "lease.json").read_text()), json.loads((root / "evidence.json").read_text())


def test_each_worker_lease_names_its_own_grant_and_carries_that_grants_expiry(tmp_path, monkeypatch):
    """Two workers in one signed mission: each WorkerLease names its own single-action grant, carries exactly
    that grant's expiry (as the Gate issued it and as the ledger recorded it), grants no push rights, and each grant
    has exactly one receipt."""
    def grants(body):
        return {gid: dict(body.office.grants.get(gid)) for gid in
                {r.payload["grant_id"] for r in body.ledger.by_type("receipt")}}
    run = _drive(tmp_path, monkeypatch, Double(), inspect=grants)
    assert run["m"].status == "ACHIEVED" and run["chain"]
    leases = {o: _order(run["home"], o)[0] for o in ("a", "b")}
    assert leases["a"]["grant_id"] != leases["b"]["grant_id"], "each worker runs under its own grant"
    for order, lease in leases.items():
        gid = lease["grant_id"]
        assert lease["push_rights"] is False and gid in run["inspected"], order
        assert lease["expires_at"] == run["inspected"][gid]["expires_at"], "the lease carries its grant's expiry"
        assert lease["expires_at"] == run["issued"][gid]["expires_at"], "and the ledger records the same expiry"
        evidence = _order(run["home"], order)[1]["summary"]
        assert evidence["lease"]["expires_at"] == lease["expires_at"] and evidence["lease"]["within_lease"] is True
        assert _when(evidence["lease"]["finished_at"]) < _when(lease["expires_at"])
    receipted = [r.payload["grant_id"] for r in run["receipts"].values()]
    assert len(receipted) == len(set(receipted)), "every grant is receipted at most once"


class TimesOut(workers.CliAgentWorker):
    """The real CliAgentWorker path (envelope, prompt file, scrubbed environment) whose runner times out."""

    def __init__(self):
        self.calls = 0

        def runner(argv, **kwargs):
            self.calls += 1
            raise subprocess.TimeoutExpired(argv, kwargs.get("timeout"))
        super().__init__("scripted", [sys.executable, "-c", "pass"], runner=runner, reviewed=True)


def test_worker_timeout_is_recorded_and_never_accepted(tmp_path, monkeypatch):
    without_host_certificates(monkeypatch)
    provider = TimesOut()
    run = _drive(tmp_path, monkeypatch, provider, one_worker=True, ticks=4)
    assert provider.calls >= 1
    lease, evidence = _order(run["home"], "a")
    summary = evidence["summary"]
    assert summary["status"] == "FAILED" and "exceeded 60s" in summary["worker"]["error"]
    assert summary["commit"] is None and summary["branch"] is None, "a timed-out run is never committed"
    assert summary["spend"]["status"] == "unknown" and summary["cost_usd"] == 0.5, "the signed cap is booked"
    done = [a for a in run["actions"] if a["action_id"] == "worker-a" and a.get("receipt")]
    assert len(done) == provider.calls and all(a["cost_usd"] == 0.5 for a in done)
    assert run["m"].spent_usd == pytest.approx(0.5 * provider.calls), "each timed-out run books its signed cap"
    verdicts = [o for o in run["observed"] if o["check_id"] == "a_accepted"]
    assert verdicts and not any(o["passed"] for o in verdicts) and "REJECTED" in verdicts[-1]["detail"]
    assert run["m"].status != "ACHIEVED" and run["chain"]


class Outlives(Double):
    """Worker 'a' does correct work but returns after its lease (a two-second grant here) has expired."""

    def run(self, order, cwd):
        report = super().run(order, cwd)
        if order.order == "a":
            time.sleep(2.5)
        return report


def test_a_worker_that_outlives_its_lease_is_never_committed_or_accepted(tmp_path, monkeypatch):
    _two_second_lease(monkeypatch)
    run = _drive(tmp_path, monkeypatch, Outlives(), one_worker=True, ticks=3)
    lease, evidence = _order(run["home"], "a")
    summary = evidence["summary"]
    assert lease["expires_at"] and summary["lease"]["within_lease"] is False
    assert _when(summary["lease"]["finished_at"]) >= _when(lease["expires_at"])
    assert summary["status"] == "LEASE_EXPIRED" and summary["commit"] is None and summary["branch"] is None
    receipt = run["receipts"][lease["grant_id"]]
    assert _when(receipt.ts_utc) >= _when(run["issued"][lease["grant_id"]]["expires_at"])
    verdicts = [o for o in run["observed"] if o["check_id"] == "a_accepted"]
    assert verdicts and not any(o["passed"] for o in verdicts)
    assert "REJECTED" in verdicts[-1]["detail"]
    assert any("after its lease expired" in f for f in _findings(run, "a_accepted"))
    assert run["m"].status != "ACHIEVED" and run["m"].spent_usd >= 0.4 and run["chain"]


def test_the_appraisal_reads_the_lease_from_the_ledger_not_from_the_collector(tmp_path, monkeypatch):
    """The collector's clock says the worker finished inside its lease; the canonical ledger (the grant's issue
    record and its receipt's time) says the action outlived it. The independent appraisal believes the ledger."""
    _two_second_lease(monkeypatch)
    monkeypatch.setattr(workers, "_utcnow", lambda: datetime.now(timezone.utc) - timedelta(hours=1))
    run = _drive(tmp_path, monkeypatch, Outlives(), one_worker=True, ticks=3)
    summary = _order(run["home"], "a")[1]["summary"]
    assert summary["lease"]["within_lease"] is True and summary["status"] == "COMPLETED"   # the collector was fooled
    verdicts = [o for o in run["observed"] if o["check_id"] == "a_accepted"]
    assert verdicts and not any(o["passed"] for o in verdicts)
    findings = _findings(run, "a_accepted")
    assert any("after its grant expired" in f for f in findings), findings
    assert not any("after its lease expired" in f for f in findings), "the collector's reading was in time"
    assert run["m"].status != "ACHIEVED"


def test_an_edited_lease_record_is_refused_against_the_canonical_receipt(tmp_path, monkeypatch):
    """Rewriting the retained evidence to say the worker finished inside its lease does not make it acceptable:
    the lease record is bound to the commission's canonical receipt."""
    _two_second_lease(monkeypatch)

    def forge_then_appraise(body):
        from greg.capabilities import BUILTINS, InvocationContext
        root = workspace(body.layout.home, MID) / "work-orders" / "a"
        evidence = json.loads((root / "evidence.json").read_text())
        evidence["summary"]["lease"]["within_lease"] = True
        evidence["summary"]["status"] = "COMPLETED"
        (root / "evidence.json").write_text(json.dumps(evidence))
        ctx = InvocationContext(workspace=root.parents[1], read_roots=tuple(Path(r) for r in body.config["read_roots"]), secrets=None,
                                manifest=BUILTINS["worker.appraise"][0], journal=body.journal, mission_id=MID)
        return workers.appraise({"order": "a"}, ctx)
    run = _drive(tmp_path, monkeypatch, Outlives(), one_worker=True, ticks=3, inspect=forge_then_appraise)
    assert run["inspected"]["verdict"] == "REJECTED"
    assert run["inspected"]["findings"] == ["retained lease differs from the canonical commission receipt"]
