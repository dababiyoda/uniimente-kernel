"""Bounded retry of a worker strategy (founder Decision 1, 2026-12-15; greg/retry.py).

A new code-change mission may carry one disclosed retry: a per-attempt cap, a cumulative ceiling shown before signing,
a deadline, and reconcile-before-retry. GREG reconciles an interrupted attempt itself only when its own retained
evidence establishes the attempt collected and committed nothing; the retry then runs under a fresh grant and the
interrupted attempt's cap stays booked. A mission without the block keeps one attempt per signed decision.

The engine tests run a Body in process. ``_interrupt`` makes the first dispatches of worker.commission die inside the
adapter (the Gate keeps its claim and no receipt), and ``_finish`` stands in for a worker run that completes: this file
shows the engine's reconciliation and retry decisions; the supervised-Body test (tests/integration/
test_greg_bounded_retry_body.py) shows them with a real `codex` provider path and real kills.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import re
import subprocess
import sys

import pytest

from greg import planner, retry, routing, templates
from greg.body import Body, Layout
from greg.missions import MissionError, validate_mission
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_interface import GOOD, FakeModel, inventory
from tests.unit.test_greg_workers import make_repo

CAP = 0.5
ORDER = "add-sub"


def _spec(repo, home, *, retries=1, **kw):
    return templates.code_change(repo=str(repo), objective="add sub()", order=ORDER, provider="codex",
                                 allowed_paths=["pkg/*", "tests/*"], budget_usd=CAP, retries=retries,
                                 workspace_root=Layout(home).workspace, **kw)


# -- the signed contract ---------------------------------------------------------------------------------------

def test_the_resilient_option_discloses_its_exposure_and_the_default_keeps_one_attempt(tmp_path):
    single = _spec(tmp_path, tmp_path, retries=0)
    assert "retry" not in single["strategies"][0] and single["light_cone"]["budget_usd"] == CAP
    resilient = validate_mission(_spec(tmp_path, tmp_path))
    block = resilient["strategies"][0]["retry"]
    assert block == {"per_attempt_usd": CAP, "retries": 1, "max_attempts": 2, "cumulative_usd": 1.0,
                     "deadline": resilient["light_cone"]["horizon"], "eligible_when": "non_execution_established",
                     "reconcile_first": True, "verified_by": "worker.appraise"}
    assert resilient["light_cone"]["budget_usd"] == 1.0 and resilient["strategies"][0]["cost_usd"] == CAP
    summary = planner.authority_summary(resilient, [])
    assert summary["max_exposure_usd"] == 1.0
    assert "up to 2 attempt(s) at $0.50 each, at most $1.00 in all" in summary["bounded_retry"][0]["words"]
    assert "bounded_retry" not in planner.authority_summary(single, [])


@pytest.mark.parametrize("change, why", [
    (lambda s: s["strategies"][0]["retry"].update(per_attempt_usd=0.4, cumulative_usd=0.8), "must equal"),
    (lambda s: s["strategies"][0]["retry"].update(cumulative_usd=0.9), "per_attempt_usd x max_attempts"),
    (lambda s: s["light_cone"].update(budget_usd=0.6), "exceeds the mission budget"),
    (lambda s: s["strategies"][0]["retry"].update(max_attempts=1), "retries + 1"),
    (lambda s: s["strategies"][0]["retry"].update(deadline="2999-01-01T00:00:00Z"), "no later than"),
    (lambda s: s["strategies"][0]["params"].update(max_budget_usd=0.9), "max_budget_usd"),
    (lambda s: s["strategies"][0]["retry"].update(retries=2, max_attempts=3, cumulative_usd=1.5), "mission contract"),
    (lambda s: s["strategies"][0]["retry"].update(eligible_when="always"), "mission contract"),
])
def test_an_inconsistent_retry_block_is_refused_at_signing(tmp_path, change, why):
    spec = _spec(tmp_path, tmp_path)
    if why == "exceeds the mission budget":
        spec["light_cone"]["budget_usd"] = 0.6
    else:
        change(spec)
    with pytest.raises(MissionError, match=re.escape(why)):
        validate_mission(spec)


def test_a_retry_is_offered_only_for_a_worker_commission(tmp_path):
    spec = _spec(tmp_path, tmp_path)
    spec["strategies"][1]["retry"] = dict(spec["strategies"][0]["retry"], per_attempt_usd=0.0)
    with pytest.raises(MissionError):
        validate_mission(spec)


def test_a_model_draft_never_carries_a_retry_allowance():
    draft = json.loads(json.dumps(GOOD))
    for strategy in draft["strategies"]:
        strategy["retry"] = {"retries": 1}
    ctx = planner.PlannerContext(read_roots=(), capabilities=inventory(), repositories={}, today="2026-09-26")
    proposal = planner.propose("Tell me if my kernel checkout gets dirty", ctx,
                               transport=FakeModel([json.dumps(draft)]))
    assert proposal["status"] == "PROPOSED", proposal
    assert not [s for s in proposal["spec"]["strategies"] if "retry" in s]
    assert routing.founder_reconciled({"route": "retry_reconciliation", "receipt": None})


def test_the_cli_shows_the_exposure_before_anything_is_signed(tmp_path):
    spec = _spec(tmp_path, tmp_path)
    path = tmp_path / "mission.json"
    path.write_text(json.dumps(spec))
    shown = subprocess.run([sys.executable, "-m", "greg", "--home", str(tmp_path / "nohome"), "mission", "show",
                            str(path)], capture_output=True, text=True, check=True)
    out = json.loads(shown.stdout)["signing_lets_greg"]
    assert out["max_exposure_usd"] == 1.0 and out["bounded_retry"][0]["max_attempts"] == 2
    assert not (tmp_path / "nohome" / "inbox").exists(), "showing signs and drops nothing"


def test_may_dispatch_counts_attempts_and_the_deadline():
    now = datetime.now(timezone.utc)
    s = {"retry": retry.offer(per_attempt_usd=CAP, retries=1, deadline=(now + timedelta(hours=1)).isoformat())}
    assert retry.may_dispatch(s, 0, now)[0] and retry.may_dispatch(s, 1, now)[0]
    assert not retry.may_dispatch(s, 2, now)[0]
    assert retry.may_dispatch(s, 0, now + timedelta(hours=2))[0], "the first attempt is not a retry"
    assert not retry.may_dispatch(s, 1, now + timedelta(hours=2))[0]
    assert retry.may_dispatch({}, 7, now)[0], "without the block nothing changes"


# -- on the mission path ----------------------------------------------------------------------------------------

def _interrupt(body, n=1, before=None):
    """The first ``n`` dispatches of worker.commission die inside the adapter (claim, no receipt). ``before`` runs
    first, standing in for what the interrupted run left on disk. Later dispatches finish without a provider."""
    calls = []

    def adapter(params, ctx):
        calls.append({"grant_id": ctx.grant_id, "expires_at": ctx.grant_expires_at})
        if len(calls) <= n:
            left = before(ctx) if before is not None else None
            if left is not None:
                return left                             # stopped mid-run, collected and receipted
            raise RuntimeError("power lost mid-effect")
        return {"status": "COMPLETED", "work_order": ORDER, "grant_id": ctx.grant_id, "commit": "c" * 40}
    body.registry.adapters["worker.commission"] = adapter
    return calls


def _drive(tmp_path, *, retries=1, crashes=1, before=None, ticks=8, answers=(), advance=60, mutate=None, **kw):
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data])
    spec = _spec(repo, home, retries=retries, **kw)
    if mutate is not None:
        mutate(spec)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock, asked = Clock(), []
    with Body(home, clock=clock) as body:
        calls = _interrupt(body, crashes, before)
        pending = list(answers)
        for _ in range(ticks):
            body.tick()
            clock.advance(advance)
            open_asks = [r for r in body.engine.book.open_requests() if r["mission_id"] == spec["mission_id"]]
            for r in open_asks:
                if r["request_id"] not in [a["request_id"] for a in asked]:
                    asked.append(r)
            if pending and open_asks:
                answer = pending.pop(0)
                drop(home, signed(key, body_id, "DECISION", {"request_id": open_asks[0]["request_id"],
                                                             "answer": answer, "reason": "test founder"}))
        acts = [e.payload for e in body.journal.replay("mission.action") if e.payload["action_id"] == "commission-worker"]
        issued = [r.payload for r in body.ledger.by_type("event") if r.payload.get("type") == "greg.authority.grant_issued"]
        m = body.engine.book.missions[spec["mission_id"]]
    return acts, asked, calls, issued, m, home


def test_with_the_retry_an_interruption_with_no_result_is_reconciled_by_evidence_and_retried_under_a_new_grant(tmp_path):
    acts, asked, calls, issued, m, _ = _drive(tmp_path)
    assert [a["status"] for a in acts] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED", "DONE"], acts
    assert not [r for r in asked if r["kind"] in ("RECONCILIATION", "APPROVAL")], "no founder decision"
    settled = acts[1]
    assert settled["route"] == "retry_reconciliation" and settled["proof"]["holds"] and settled["receipt"] is None
    assert settled["reconciles"]["grant_id"] == calls[0]["grant_id"]
    assert len(calls) == 2 and calls[1]["grant_id"] != calls[0]["grant_id"], "a fresh grant, never the original"
    assert [g["grant_id"] for g in issued if g["grant_id"] in {c["grant_id"] for c in calls}] == \
        [c["grant_id"] for c in calls], "each attempt's grant was issued for it by the Gate"
    assert settled["cost_usd"] == CAP, "the interrupted attempt's cap stays booked"
    assert m.spent_usd == pytest.approx(2 * CAP) and m.spent_usd <= 1.0 + 1e-9 and m.reserved_usd == 0.0


def _overspent(ctx):
    return {"status": "UNCERTAIN", "work_order": ORDER, "grant_id": ctx.grant_id, "commit": None,
            "worker": {"cost_usd": CAP + 0.3}}


def test_an_interrupted_run_that_reported_more_than_its_cap_goes_to_the_founder(tmp_path):
    """The retry's disclosed ceiling is two caps. A first run that spent more leaves no room for a second one inside it,
    so nothing runs again unasked, and the question states what was really spent."""
    acts, asked, calls, _, m, _ = _drive(tmp_path, before=_overspent, ticks=4)
    assert [a["status"] for a in acts] == ["UNCERTAIN"] and len(calls) == 1
    [ask] = asked
    assert ask["kind"] == "RECONCILIATION"
    assert ask["evidence"]["booked_usd_by_answer"]["reconcile_not_executed"] == pytest.approx(CAP + 0.3)


def test_without_the_retry_the_single_attempt_mission_asks_twice_as_before(tmp_path):
    acts, asked, calls, _, m, _ = _drive(tmp_path, retries=0, answers=["reconcile_not_executed", "approve"], ticks=10)
    decisions = [r["kind"] for r in asked if r["kind"] in ("RECONCILIATION", "APPROVAL")]
    assert decisions == ["RECONCILIATION", "APPROVAL"], "the old signature keeps its authority"
    assert [a["status"] for a in acts] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED", "DONE"]
    assert acts[1]["route"] == "founder_reconciliation" and len(calls) == 2


def test_a_retried_attempt_that_is_interrupted_again_goes_to_the_founder_and_nothing_runs_a_third_time(tmp_path):
    acts, asked, calls, _, m, _ = _drive(tmp_path, crashes=2, answers=["reconcile_not_executed"], ticks=10)
    assert [a["status"] for a in acts] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED", "UNCERTAIN",
                                           "RECONCILED_NOT_EXECUTED"], acts
    assert [a.get("route") for a in acts if a["status"] == "RECONCILED_NOT_EXECUTED"] \
        == ["retry_reconciliation", "founder_reconciliation"], "the second interruption is the founder's"
    kinds = [r["kind"] for r in asked]
    assert kinds[0] == "RECONCILIATION" and "APPROVAL" not in kinds
    assert len(calls) == 2, "the allowance is one retry"
    assert m.spent_usd == pytest.approx(2 * CAP), "both interrupted caps booked, within the ceiling"


def _left_a_result(ctx):
    root = ctx.workspace / "work-orders" / ORDER
    root.mkdir(parents=True, exist_ok=True)
    (root / "evidence.json").write_text(json.dumps({"status": "COMPLETED", "summary": {
        "grant_id": ctx.grant_id, "commit": "d" * 40}}))


def _left_a_branch(ctx):
    ref = ctx.workspace / "work-orders" / ORDER / "repo" / ".git" / "refs" / "heads" / "greg" / ORDER
    ref.parent.mkdir(parents=True, exist_ok=True)
    ref.write_text("d" * 40 + "\n")


@pytest.mark.parametrize("before, unmet", [(_left_a_result, "no_collected_result"),
                                           (_left_a_branch, "no_review_branch")])
def test_an_interruption_that_may_have_left_its_result_is_never_retried_without_the_founder(tmp_path, before, unmet):
    acts, asked, calls, _, _, home = _drive(tmp_path, before=before)
    assert [a["status"] for a in acts] == ["UNCERTAIN"] and len(calls) == 1
    assert [r["kind"] for r in asked] == ["RECONCILIATION"]


def test_after_the_deadline_the_founder_reconciles_and_no_retry_runs(tmp_path):
    def passed(spec):
        spec["strategies"][0]["retry"]["deadline"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    acts, asked, calls, _, _, _ = _drive(tmp_path, mutate=passed, ticks=6, answers=["reconcile_not_executed"])
    assert len(calls) == 1, "nothing ran after the deadline"
    assert asked[0]["kind"] == "RECONCILIATION" and "APPROVAL" not in [r["kind"] for r in asked]
    assert [a["route"] for a in acts[1:]] == ["founder_reconciliation"]


def test_a_deadline_that_passes_after_the_reconciliation_stops_the_retry(tmp_path):
    def soon(spec):
        spec["strategies"][0]["retry"]["deadline"] = (datetime.now(timezone.utc) + timedelta(seconds=30)).isoformat()
    acts, asked, calls, _, _, _ = _drive(tmp_path, mutate=soon, ticks=6)
    assert [a["route"] for a in acts[1:]] == ["retry_reconciliation"] and len(calls) == 1
    assert [r["kind"] for r in asked] == ["NO_STRATEGY"], "the founder decides; the spent allowance is not extended"


def test_the_proof_is_a_pure_function_of_retained_facts(tmp_path):
    now = datetime.now(timezone.utc)
    s = {"action_id": "w", "capability": "worker.commission", "cost_usd": CAP,
         "params": {"order": ORDER, "mode": "repository"},
         "retry": retry.offer(per_attempt_usd=CAP, retries=1, deadline=(now + timedelta(hours=1)).isoformat())}
    args = dict(strategy=s, capability_id="worker.commission", consequence_class="internal_write",
                mission_workspace=tmp_path, attempt=0, grant_id="g1", spent_on_strategy_usd=CAP, now=now)
    assert retry.proof(**args)["holds"]
    assert not retry.proof(**{**args, "attempt": 1})["predicates"]["attempt_remaining"]
    assert not retry.proof(**{**args, "spent_on_strategy_usd": 0.6})["predicates"]["within_cumulative_ceiling"]
    assert not retry.proof(**{**args, "consequence_class": "external_contact"})["holds"]
    assert not retry.proof(**{**args, "now": now + timedelta(hours=2)})["predicates"]["before_deadline"]
    root = tmp_path / "work-orders" / ORDER
    root.mkdir(parents=True)
    (root / "lease.json").write_text(json.dumps({"grant_id": "g0"}))
    assert not retry.proof(**args)["predicates"]["evidence_of_this_attempt"], "files from another grant"
    (root / "lease.json").write_text(json.dumps({"grant_id": "g1"}))
    (root / "evidence.json").write_text(json.dumps({"status": "UNCERTAIN", "summary": {"grant_id": "g1",
                                                                                        "commit": None}}))
    assert retry.proof(**args)["holds"], "a run stopped mid-way that collected nothing"
    (root / "repo" / ".git").mkdir(parents=True)
    (root / "repo" / ".git" / "packed-refs").write_text(f"{'e' * 40} refs/heads/greg/{ORDER}\n")
    assert not retry.proof(**args)["predicates"]["no_review_branch"]
    assert not retry.proof(**{**args, "strategy": {k: v for k, v in s.items() if k != "retry"}})["holds"]



# -- the separate appraiser settles a bounded retry's dispatch claim only as signed (H.G14 meets Decision 1) -------

def _appraised(tmp_path, monkeypatch, *, tamper=None):
    """One code_change mission in an in-process Body (test clock, per-test key): the first worker.commission dies
    inside its dispatch, the retry runs the real worker against a codex stub that writes the change, and the separate
    appraiser judges the closure. ``tamper`` rewrites the engine's retry reconciliation record before it is kept."""
    from tests.greg_fixtures import host_worker_confinement
    from tests.integration import test_greg_bounded_retry_body as live
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    live.write_stub(bin_dir / "codex", "report")
    monkeypatch.setenv("PATH", f"{bin_dir}:{__import__('os').environ.get('PATH', '')}")
    from greg import workers
    codex = workers.PROVIDERS["codex"]                 # built at import: find the stub now that it is on PATH
    monkeypatch.setitem(workers.PROVIDERS, "codex", workers.CliAgentWorker(
        "codex", codex.template, stdin=codex.stdin, runner=codex.runner, reviewed=codex.reviewed))
    data = tmp_path / "data"
    data.mkdir()
    repo = live.make_repo(data)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data], worker_confinement=host_worker_confinement())
    spec = templates.code_change(
        repo=str(repo), objective="add sub()", order=live.ORDER, allowed_paths=["pkg/*", "tests/*"],
        tests=[["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_calc.py"]], budget_usd=CAP,
        provider="codex", timeout_seconds=60, workspace_root=Layout(home).workspace, retries=1)
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        real, calls = body.registry.adapters["worker.commission"], []

        def first_dies(params, ctx):
            calls.append(ctx.grant_id)
            if len(calls) == 1:
                raise RuntimeError("power lost mid-effect")
            return real(params, ctx)
        body.registry.adapters["worker.commission"] = first_dies
        if tamper is not None:
            keep = body.engine.journal.record

            def record(kind, payload, **kw):
                if kind == "mission.action" and payload.get("route") == "retry_reconciliation":
                    payload = tamper(dict(payload))
                return keep(kind, payload, **kw)
            monkeypatch.setattr(body.engine.journal, "record", record)
        for _ in range(20):
            body.tick()
            clock.advance(60)
            if list(body.journal.replay("mission.appraised")):
                break
        routes = [e.payload.get("route") for e in body.journal.replay("mission.action")]
        verdicts = [e.payload for e in body.journal.replay("mission.appraised")]
    return routes, calls, verdicts


def test_a_bounded_retry_settles_its_interrupted_claim_and_the_closure_is_verified(tmp_path, monkeypatch):
    routes, calls, verdicts = _appraised(tmp_path, monkeypatch)
    assert "retry_reconciliation" in routes and len(calls) == 2 and calls[0] != calls[1]
    [verdict] = verdicts
    assert verdict["verdict"] == "VERIFIED", verdict["findings"]
    assert verdict["checks"]["dispatch_claims_settled"] is True


def test_a_retry_reconciliation_under_another_mandate_does_not_settle_the_claim(tmp_path, monkeypatch):
    """Mutant: the engine settles the interrupted attempt as a bounded retry under a command the founder did not sign
    for this mission. The claim stays unsettled and the closure is refuted."""
    routes, _, verdicts = _appraised(tmp_path, monkeypatch, tamper=lambda p: {**p, "mandate": "sha256:" + "0" * 64})
    assert "retry_reconciliation" in routes
    [verdict] = verdicts
    assert verdict["verdict"] == "REFUTED", verdict
    assert verdict["checks"]["dispatch_claims_settled"] is False
    assert any("bounded-retry reconciliation" in f for f in verdict["findings"]), verdict["findings"]


# -- a reported overspend counts against the signed ceiling (Decision 1 meets #504's booking rule) -------------

def _receipted(tmp_path, monkeypatch, reported_usd, *, ticks=4, engine=None):
    """A signed one-retry mission whose first run is stopped mid-work and leaves a receipt with its provider's report
    (``_InterruptedOnceWorker``: a provider double, the real commission path)."""
    from greg import workers
    from tests.greg_fixtures import host_worker_confinement
    from tests.unit.test_greg_mission_reconciliation import _InterruptedOnceWorker, _paid_mission, _work_repo
    worker = _InterruptedOnceWorker(reported_usd=reported_usd)
    monkeypatch.setitem(workers.PROVIDERS, "interrupted-once", worker)
    data, repo = _work_repo(tmp_path)
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data], worker_confinement=host_worker_confinement())
    spec = _paid_mission(repo, "interrupted-once", budget=2 * CAP)
    commission = next(st for st in spec["strategies"] if st["capability"] == "worker.commission")
    commission["retry"] = retry.offer(per_attempt_usd=CAP, retries=1, deadline=spec["light_cone"]["horizon"])
    drop(home, signed(key, body_id, "MISSION", spec))
    clock = Clock()
    with Body(home, clock=clock) as body:
        if engine is not None:
            engine(body)
        for _ in range(ticks):
            body.tick()
            clock.advance(60)
        acts = [e.payload for e in body.journal.replay("mission.action") if e.payload["action_id"] == commission["action_id"]]
        asked = [r for r in body.engine.book.open_requests() if r["mission_id"] == spec["mission_id"]]
        verdicts = [e.payload for e in body.journal.replay("mission.appraised")]
    return worker, acts, asked, verdicts


def test_a_run_that_reported_more_than_its_cap_leaves_no_room_for_the_retry_and_the_founder_is_told(tmp_path, monkeypatch):
    """Cap $0.50, ceiling $1.00, the stopped run reported $0.80: a $0.50 retry could take the strategy to $1.30.
    Before the fix the retry booked the $0.50 cap, ran, and hid $0.30 of what the provider said it spent."""
    worker, acts, asked, _ = _receipted(tmp_path, monkeypatch, 0.80)
    assert acts[0]["status"] == "UNCERTAIN" and acts[0]["receipt"], acts
    assert len(worker.runs) == 1 and len(acts) == 1, "no retry past the signed ceiling"
    [ask] = asked
    assert ask["kind"] == "RECONCILIATION"
    assert ask["evidence"]["booked_usd_by_answer"]["reconcile_not_executed"] == 0.8


def test_a_run_that_reported_less_than_its_cap_is_still_retried_with_its_cap_booked(tmp_path, monkeypatch):
    worker, acts, _, _ = _receipted(tmp_path, monkeypatch, 0.12)
    assert [a["status"] for a in acts][:2] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED"], acts
    assert acts[1]["route"] == "retry_reconciliation" and acts[1]["cost_usd"] == CAP and len(worker.runs) == 2


def test_the_appraiser_refutes_a_retry_that_booked_the_cap_for_a_run_that_reported_more(tmp_path, monkeypatch):
    """An engine that hides the $0.80 report from its own booking retries and claims closure. The separate appraiser
    reads the report from the interrupted dispatch's receipt and refutes the account of the budget."""
    def blind(body):
        monkeypatch.setattr(body.engine, "_interrupted_output", lambda dispatch: None)
    worker, acts, _, verdicts = _receipted(tmp_path, monkeypatch, 0.80, ticks=12, engine=blind)
    assert len(worker.runs) == 2 and acts[1]["cost_usd"] == CAP, acts
    [verdict] = verdicts
    assert verdict["verdict"] == "REFUTED", verdict
    assert any("re-derived booking is $0.80" in f for f in verdict["findings"]), verdict["findings"]
