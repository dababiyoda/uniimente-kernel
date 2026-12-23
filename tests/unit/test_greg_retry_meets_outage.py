"""A signed retry allowance (greg/retry.py) and a dependency outage's back-off (``m.transient``) on one strategy.

greg/missions.py ``_pursue`` checks both, the allowance first. Today they cannot meet: a retry block is admitted only on
``worker.commission``, and that capability never reports an outage (``failure_class: transient``); its host failures are
untyped refusals, which end the strategy, or an uncertain dispatch, which is reconciled. The first two tests pin that
fact from both sides. The third forces the meeting with a stand-in adapter, so that a later change that types a worker's
outage inherits a decided order: the back-off is waited out, and it never buys an attempt the founder did not sign.

Real bodies, a per-test key (not Alfonso's), an in-process Body on a test clock. Reality: UNIT-TESTED (SANDBOX body).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import errno

import pytest

from greg import retry, templates, worker_isolation, workers
from greg.body import Body, Layout
from greg.capabilities import BUILTINS, CapabilityError
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_workers import make_repo

ACTION, CAP = "commission-worker", 0.5


def commissioned(tmp_path, *, breaks=None, advance=60, ticks=8, retry_for=None):
    """One signed code change with one retry, driven for ``ticks`` turns; ``breaks(body)`` breaks something first, and
    ``retry_for`` signs a retry deadline that many seconds from now."""
    data = tmp_path / "data"
    data.mkdir()
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data])
    spec = templates.code_change(repo=str(make_repo(data)), objective="add sub()", order="add-sub", provider="script",
                                 script="print('unused')", allowed_paths=["pkg/*", "tests/*"], budget_usd=CAP,
                                 retries=1, workspace_root=Layout(home).workspace)
    block = retry.config(spec["strategies"][0])
    assert block["max_attempts"] == 2
    if retry_for is not None:
        block["deadline"] = (datetime.now(timezone.utc) + timedelta(seconds=retry_for)).isoformat()
    drop(home, signed(key, body_id, "MISSION", spec))
    clock, states = Clock(), []
    with Body(home, clock=clock) as body:
        if breaks is not None:
            breaks(body)
        for _ in range(ticks):
            states.append(body.tick()["missions"][0]["state"])
            clock.advance(advance)
        acts = [e.payload for e in body.journal.replay("mission.action") if e.payload["action_id"] == ACTION]
        asked = [e.payload["kind"] for e in body.journal.replay("decision.requested")]
        return acts, asked, states, body.engine.book.missions[spec["mission_id"]]


def test_a_retry_block_is_admitted_on_no_capability_but_the_worker_commission():
    block = retry.offer(per_attempt_usd=CAP, retries=1, deadline="2030-01-01T00:00:00Z")
    admits = {c for c in BUILTINS if not retry.validate(
        {"action_id": "a", "capability": c, "cost_usd": CAP, "retry": block}, 1.0, "2030-01-01T00:00:00Z")}
    assert admits == {"worker.commission"}
    assert retry.validate({"action_id": "a", "function": "work.commission", "cost_usd": CAP, "retry": block}, 1.0,
                          "2030-01-01T00:00:00Z"), "a strategy that names a function may resolve to any capability"


def _worker_cli_gone(monkeypatch):
    monkeypatch.setattr(workers.ScriptWorker, "available", lambda self: (False, "the worker is not installed now"))


def _no_isolation_now(monkeypatch):
    def refuse(**_):
        raise worker_isolation.WorkerIsolationError("worker OS filesystem isolation unavailable: test outage")
    monkeypatch.setattr(worker_isolation, "_backend", refuse)


def _no_process_now(monkeypatch):
    def refuse(*_, **__):
        raise OSError(errno.EAGAIN, "Resource temporarily unavailable")
    monkeypatch.setattr(workers, "_tracked_run", refuse)


@pytest.mark.parametrize("outage, status", [(_worker_cli_gone, "REFUSED"), (_no_isolation_now, "REFUSED"),
                                            (_no_process_now, "UNCERTAIN")])
def test_no_host_outage_of_a_worker_commission_is_reported_as_transient(tmp_path, monkeypatch, outage, status):
    outage(monkeypatch)                                        # the real adapter runs; only the host is broken
    acts, asked, states, m = commissioned(tmp_path, ticks=4)
    assert acts and acts[0]["status"] == status, acts
    assert not [a for a in acts if a.get("failure_class") == "transient"] and not m.transient, acts
    assert "DEPENDENCY_RETRY" not in states
    if status == "REFUSED":                                    # so it ends the strategy: no wait, no retry, one ask
        assert len(acts) == 1 and ACTION in m.failed and asked == ["NO_STRATEGY"], (acts, asked)


@pytest.mark.parametrize("outages, retry_for, ran, ends", [
    (1, None, 2, "DONE"),            # the host comes back: the one signed retry runs, after its back-off
    (99, None, 2, "REFUSED"),        # it stays down: two attempts, never a third
    (99, 30, 1, "REFUSED"),          # the signed deadline passes inside the 60 s back-off: no retry at all
])
def test_if_they_ever_meet_the_back_off_is_waited_out_and_buys_no_unsigned_attempt(tmp_path, outages, retry_for, ran,
                                                                                   ends):
    grants = []

    def breaks(body):
        def adapter(params, ctx):
            grants.append(ctx.grant_id)
            if len(grants) <= outages:
                raise CapabilityError("the worker's host is down", failure_class="transient")
            return {"status": "COMPLETED", "work_order": "add-sub", "grant_id": ctx.grant_id, "commit": "c" * 40}
        body.registry.adapters["worker.commission"] = adapter
    acts, asked, states, _ = commissioned(tmp_path, breaks=breaks, advance=20, ticks=14,     # 280 s: past 60 + 120
                                          retry_for=retry_for)
    assert len(grants) == len(set(grants)) == len(acts) == ran, (grants, acts)      # each attempt under its own grant
    down = min(outages, ran)
    assert [a.get("failure_class") for a in acts] == ["transient"] * down + [None] * (ran - down)
    if ran == 2:
        first, second = (datetime.fromisoformat(a["at"].replace("Z", "+00:00")) for a in acts)
        assert (second - first).total_seconds() == 60, "the retry did not wait for exactly its back-off"
    assert acts[-1]["status"] == ends and states[1] == "DEPENDENCY_RETRY", (states, acts)
    if ends == "REFUSED":            # the allowance ended, not the outage: the founder is asked once, at once
        assert asked == ["NO_STRATEGY"] and states.count("DEPENDENCY_RETRY") == 1, (asked, states)
