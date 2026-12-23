"""WU-04: a temporary organization is kept only when it beats every simpler form on held-out work (section 39, N5).

The full trial runs on one Body: fifteen founder-signed missions (five cases, three forms), real WorkOrders, a real
Foundry #48 team, real appraisals. The workers are scripted doubles, not AI workers, and the founder key is a per-test
key. Ledger time is stretched, not slept: each double's work moves the event clock by WORK_SECONDS, so the forms are
compared on the durations the ledger records without waiting for them.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import json
import threading

import pytest

from greg import organizations as orgs
from greg import path as devpath
from greg import workers
from greg.body import Body
from greg.journal import Journal
from greg.missions import validate_mission
from tests.greg_fixtures import Clock, drop, horizon, make_body, signed
from tests.unit.test_greg_workers import ScriptedWorker, acceptance_envelope, git, make_repo  # noqa: F401

WORK_SECONDS = 600


class Skew:
    """The event clock the ledger stamps with: real time plus the work the doubles did."""

    def __init__(self, monkeypatch):
        from events import spine
        self.seconds = 0.0
        skew = self

        class Stretched(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.now(tz or timezone.utc) + timedelta(seconds=skew.seconds)
        monkeypatch.setattr(spine, "datetime", Stretched)


class TimedWorker(ScriptedWorker):
    """Writes the one file its order allows. Inside a team both members work at once, so their time passes once."""
    METERS_SPEND = True

    def __init__(self, name, skew, *, slow_in_team=1.0, fails=()):
        super().__init__({}, cost=0.01)
        self.name, self.skew, self.slow_in_team, self.fails = name, skew, slow_in_team, set(fails)

    def run(self, order, cwd):
        self.calls += 1
        together = threading.current_thread().name.startswith("team-")
        if not together:
            self.skew.seconds += WORK_SECONDS
        elif self.name == "builder":                      # one of the two parallel members carries the shared time
            self.skew.seconds += WORK_SECONDS * self.slow_in_team
        if (order.order, together) not in self.fails:
            (cwd / order.acceptance["output"]).write_text(f"# {order.objective}\n\nDone.\n")
        return workers.WorkerReport(self.name, self.name, 0, 0.1, self.cost, claim={}, summary="WORK_REPORT: {}")


def description(repo, *, trial="calc", team=None, one_worker="builder", cases=5, metric="working_seconds", lift=0.2,
                documents=False):
    team = team or [{"role": "left", "provider": "builder"}, {"role": "right", "provider": "tester"}]
    base = git(repo, "rev-parse", "HEAD")

    def item(case, role):
        module = f"{trial}_{case}_{role}".replace("-", "_")
        if documents:                                      # appraised without a test run, so a whole trial stays quick
            return {"mode": "document", "objective": f"write {module}", "acceptance": {"output": f"{module}.md"},
                    "allowed_paths": [f"{module}.md"], "max_budget_usd": 0.1, "timeout_seconds": 120}
        return {"mode": "repository", "repo": str(repo), "base": base, "objective": f"add {module}.value()",
                "acceptance": {"run_changed_tests": True, "max_changed_files": 2},
                "allowed_paths": [f"pkg/{module}.py", f"tests/test_{module}.py"], "max_budget_usd": 0.1,
                "timeout_seconds": 120}
    return {"trial": trial, "objective": "two independent modules", "metric": metric, "min_lift": lift,
            "max_cost_ratio": 1.1, "horizon": horizon(), "one_worker": one_worker, "team": team,
            "cases": [{"case": f"c{n}", "items": {m["role"]: item(f"c{n}", m["role"]) for m in team}}
                      for n in range(1, cases + 1)]}


def run_trials(tmp_path, monkeypatch, *, slow_in_team=1.0, fails=()):
    """Every trial's missions signed, then the Body ticked until they settle. Returns the open journal's readings."""
    skew = Skew(monkeypatch)
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    for name in ("builder", "tester"):
        monkeypatch.setitem(workers.PROVIDERS, name, TimedWorker(name, skew, slow_in_team=slow_in_team, fails=fails))
    home, key, body_id, _ = make_body(tmp_path, read_roots=[data])
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, now=clock.now))
    body.tick()
    for spec in orgs.compose(description(repo, documents=True)):
        drop(home, signed(key, body_id, "MISSION", validate_mission(spec), now=clock.now))
    for _ in range(8):
        body.tick()
        clock.advance(60)
        if len(body.journal.replay("mission.appraised")) == 15:
            break
    return home, key, body_id, clock, body, repo


def test_a_team_that_beats_every_simpler_form_closes_n5(tmp_path, monkeypatch):
    *_, body, repo = run_trials(tmp_path, monkeypatch)
    try:
        [t] = orgs.trials(body.journal)
        assert t["verdict"] == orgs.KEEP_TEAM, t.get("why")
        assert t["forms"] == ["one_worker", "static_workflow", "team"] and t["cases_declared"] == 5
        assert set(t["versus"]) == {"one_worker", "static_workflow"}
        for v in t["versus"].values():
            assert (v["wins"], v["losses"], v["ties"], v["p_one_sided"]) == (5, 0, 0, 0.03125)
        for c in t["cases"]:                       # measured, not declared: one stretch of work against two
            assert WORK_SECONDS <= c["arms"]["team"]["working_seconds"] < 1.5 * WORK_SECONDS
            assert all(2 * WORK_SECONDS <= c["arms"][f]["working_seconds"] < 2.5 * WORK_SECONDS
                       for f in ("one_worker", "static_workflow"))
            assert {a["cost_usd"] for a in c["arms"].values()} == {0.02}
        n5 = devpath.organization_beats_simpler(body.journal)
        assert n5["structurally_met"] is True, n5["incomplete"]
        assert n5["met"] is False and n5["evidence_level"] == "STRUCTURAL_CANDIDATE"    # a test key moves no path
        assert orgs.outperformed(body.journal) == {}

        # The team's own receipts decide the authority half: change what they show and N5 no longer holds.
        for field, value, said in (("state", "ACTIVE", "team_not_dissolved"),
                                   ("grant", "grant:other", "member_outside_the_one_grant"),
                                   ("capabilities", ["foundry.apply", "http.post"], "coordinator_minted_authority")):
            [record] = [r for r in body.journal.ledger.by_type("receipt")
                        if (r.payload.get("result") or {}).get("output", {}).get("team", {}).get("journal")
                        and "c1-left" in r.payload["result"]["output"]["members"]]
            forged = copy.deepcopy(record)
            out = forged.payload["result"]["output"]
            if field == "state":
                out["team"]["state"] = value
            elif field == "grant":
                out["members"]["c1-left"]["grant_id"] = value
            else:
                out["team"]["members"]["left"]["capabilities"] = value
            assert devpath._team_overreach("m:x", [record], {"foundry.query", "foundry.apply"}) == []
            assert devpath._team_overreach("m:x", [forged], {"foundry.query", "foundry.apply"}) == [f"m:x_{said}"]
    finally:
        body.close()


def test_a_team_that_only_ties_is_dropped_and_then_ranks_behind_the_simpler_route(tmp_path, monkeypatch):
    """Same outcome in the same time is not a reason for an organization: the simplest form is retained."""
    home, key, body_id, clock, body, repo = run_trials(tmp_path, monkeypatch, slow_in_team=2.0)
    try:
        [t] = orgs.trials(body.journal)
        assert (t["verdict"], t["retain"]) == (orgs.KEEP_SIMPLER, "one_worker")
        assert "above 0.05" in t["why"][0]
        n5 = devpath.organization_beats_simpler(body.journal)
        assert n5["structurally_met"] is False and n5["incomplete"][0]["missing"][0] == "verdict_KEEP_SIMPLER"

        # The consumer: a mission signing both routes for the same work. The team is listed first and closes both
        # checks at once, so it used to be chosen; the losing shape now waits behind the plain workers.
        specs = {s["comparison"]["form"]: s for s in orgs.compose(description(repo, trial="next", documents=True))
                 if s["comparison"]["case"] == "c1"}
        both = copy.deepcopy(specs["team"])
        del both["comparison"]
        both["mission_id"] = "m:either"
        both["strategies"] += [{k: v for k, v in s.items() if k != "requires"} for s in specs["static_workflow"]["strategies"]]
        both["light_cone"]["capabilities"] = ["worker.appraise", "worker.commission", "worker.team"]
        both["light_cone"]["budget_usd"] = 0.4
        drop(home, signed(key, body_id, "MISSION", validate_mission(both), now=clock.now))
        for _ in range(6):
            body.tick()
            clock.advance(60)
        ran = [e.payload["capability"] for e in body.journal.replay("mission.dispatching")
               if e.payload["mission_id"] == "m:either"]
        assert ran == ["worker.commission", "worker.commission"]
        assert "m:either" in {e.payload["mission_id"] for e in body.journal.replay("mission.achieved")}
    finally:
        body.close()


# -- the rules of the verdict, on crafted ledgers of the same signed missions -----------------------------------------

@pytest.fixture
def ledger(tmp_path):
    """``build(trials..., outcome=)``: registered arms with dispatches, actions and appraisals written directly."""
    data = tmp_path / "data"
    data.mkdir()
    repo = make_repo(data)
    home, *_ = make_body(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path)
    body = Body(home).open()
    j = body.journal
    start = datetime.now(timezone.utc)

    def register(specs):
        for s in specs:
            j.record("mission.registered", {"mission_id": s["mission_id"], "spec": s, "command_digest": "d" * 64},
                     key=[s["mission_id"], "registered"])

    def work(s, *, accepted=True, ended=False, judged=True, status="DONE"):
        mid = s["mission_id"]
        for st in s["strategies"]:
            j.record("mission.dispatching", {"mission_id": mid, "action_id": st["action_id"], "attempt": 0,
                                             "capability": st["capability"], "scope_digest": "s", "proposal_id": "p"},
                     key=[mid, st["action_id"], 0])
            j.record("mission.action", {"mission_id": mid, "action_id": st["action_id"], "attempt": 0, "status": status,
                                        "capability": st["capability"], "reasons": [], "receipt": None, "route": "api",
                                        "cost_usd": 0.01, "scope_digest": "s", "at": "t"}, key=[mid, st["action_id"], "a"])
        if accepted:
            j.record("mission.achieved", {"mission_id": mid, "evidence": []}, key=[mid, "achieved"])
            j.record("mission.appraised", {"mission_id": mid, "verdict": "VERIFIED", "checks": {}}, key=[mid, "ap"])
        elif ended:
            if judged:                                     # the independent appraisal rejected its first item
                receipt = j.ledger.append("receipt", {"result": {"output": {"verdict": "REJECTED"}}})
                j.record("mission.observed", {"mission_id": mid, "check_id": s["success_checks"][0]["check_id"],
                                              "passed": False, "detail": "rejected", "receipt": receipt.hash, "rung": 0,
                                              "at": "t", "capability": "worker.appraise"}, key=[mid, "observed"])
            j.record("mission.lifecycle", {"mission_id": mid, "state": "ABANDONED", "reason": "x"}, key=[mid, "end"])
    register.work, register.journal, register.repo, register.start = work, j, repo, start
    yield register
    body.close()


def by_form(specs, form):
    return [s for s in specs if s["comparison"]["form"] == form]


def test_accepted_work_the_team_lost_retains_the_simpler_form_however_often_it_wins(ledger):
    specs = orgs.compose(description(ledger.repo, cases=12, metric="accepted"))
    ledger(specs)
    for s in specs:
        case, form = s["comparison"]["case"], s["comparison"]["form"]
        lost = form == "team" and case == "c12"
        won = form != "team" and case != "c12"
        ledger.work(s, accepted=not (lost or won), ended=lost or won)
    [t] = orgs.trials(ledger.journal)
    v = t["versus"]["one_worker"]
    assert (v["wins"], v["losses"]) == (11, 1) and v["p_one_sided"] < 0.05        # significant, and still refused
    assert t["verdict"] == orgs.KEEP_SIMPLER and v["why_not"] == ["the team lost accepted work: c12"]


def test_an_unfinished_missing_or_dropped_arm_never_yields_a_verdict(ledger):
    specs = orgs.compose(description(ledger.repo, metric="accepted"))
    ledger(specs[:-1])
    assert (orgs.trials(ledger.journal)[0]["verdict"]) == orgs.INCOMPLETE
    ledger(specs[-1:])
    for s in specs[1:]:
        ledger.work(s)
    [t] = orgs.trials(ledger.journal)
    assert t["verdict"] == orgs.INCOMPLETE and "c1/one_worker" in t["why"][0]
    ledger.journal.record("mission.lifecycle", {"mission_id": specs[0]["mission_id"], "state": "ABANDONED",
                                                "reason": "drop the baseline"}, key="dropped")
    [t] = orgs.trials(ledger.journal)
    assert t["verdict"] == orgs.INVALID and "ended before its work was judged" in t["why"][0]


@pytest.mark.parametrize("how", [{"judged": False}, {"judged": False, "status": "REFUSED"}])
def test_stopping_the_baselines_before_their_work_is_judged_is_not_a_win_for_the_team(ledger, how):
    specs = orgs.compose(description(ledger.repo, metric="accepted"))
    ledger(specs)
    for s in specs:
        team = s["comparison"]["form"] == "team"
        ledger.work(s, accepted=team, ended=not team, **({} if team else how))
    [t] = orgs.trials(ledger.journal)
    assert t["verdict"] == orgs.INVALID and "ended before its work was judged" in t["why"][0]
    assert not devpath.organization_beats_simpler(ledger.journal)["structurally_met"]


@pytest.mark.parametrize("form", ["team", "static_workflow"])
def test_an_interrupted_arm_has_no_measured_time_and_decides_nothing(ledger, form):
    specs = orgs.compose(description(ledger.repo))
    ledger(specs)
    for s in specs:
        hit = s["comparison"]["form"] == form and s["comparison"]["case"] == "c1"
        ledger.work(s, status="RECONCILED_NOT_EXECUTED" if hit else "DONE")
    [t] = orgs.trials(ledger.journal)
    assert t["verdict"] == orgs.INVALID and t["why"] == [
        f"c1/{form} was interrupted, so its working time and cost are not measured"]


def test_a_later_arm_cannot_reopen_a_decided_trial(ledger):
    specs = orgs.compose(description(ledger.repo, metric="accepted"))
    ledger(specs)
    for s in specs:
        ledger.work(s)
    before = orgs.trials(ledger.journal)
    assert before[0]["verdict"] == orgs.KEEP_SIMPLER
    late = copy.deepcopy(specs[0])
    late["mission_id"] = "m:late"
    ledger([late])
    assert orgs.trials(ledger.journal) == before and orgs.outperformed(ledger.journal)


def test_a_renamed_role_is_the_same_team_and_a_new_time_limit_is_the_same_work(ledger):
    first = description(ledger.repo, trial="one", metric="accepted")
    renamed = description(ledger.repo, trial="two", metric="accepted",
                          team=[{"role": "a", "provider": "builder"}, {"role": "b", "provider": "tester"}])
    reused = copy.deepcopy(first)
    reused["trial"] = "three"
    for case in reused["cases"]:
        for order in case["items"].values():
            order.update(timeout_seconds=121, objective="  " + order["objective"].upper())
    for d in (first, renamed, reused):
        specs = orgs.compose(d)
        ledger(specs)
        for s in specs:
            ledger.work(s)
    one, two, three = orgs.trials(ledger.journal)
    assert (one["attempt"], two["attempt"], three["attempt"]) == (1, 2, 3)
    assert one["team_shape"] == two["team_shape"]
    assert three["verdict"] == orgs.INVALID and "not held out" in three["why"][0]


MALFORMED = [[{"role": "x"}], ["x"], None, [{"role": "x", "order": []}]]


@pytest.mark.parametrize("members", MALFORMED)
def test_a_malformed_team_mission_stops_no_other_reading(ledger, members):
    """Worker parameters are free-form at signing, and every body turn reads the trials."""
    from greg import routing
    specs = orgs.compose(description(ledger.repo, metric="accepted"))
    other = copy.deepcopy(specs[-1])
    del other["comparison"]
    other["mission_id"] = "m:typo"
    other["strategies"][0]["params"]["members"] = members
    broken = orgs.compose(description(ledger.repo, trial="broken", metric="accepted"))
    broken[-1]["strategies"][0]["params"]["members"] = members
    for s in (other, *broken, *specs):
        validate_mission(s)
    ledger([other, *broken, *specs])
    for s in (other, *broken, *specs):
        ledger.work(s)
    bad, good = orgs.trials(ledger.journal)
    assert bad["verdict"] == orgs.INVALID and good["verdict"] == orgs.KEEP_SIMPLER
    assert routing.track_record(ledger.journal)["worker.team"]["outperformed"]
    assert not devpath.organization_beats_simpler(ledger.journal)["structurally_met"]


def test_a_malformed_team_mission_does_not_stop_the_body(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    repo = make_repo(tmp_path / "data")
    for name in ("builder", "tester"):
        monkeypatch.setitem(workers.PROVIDERS, name, TimedWorker(name, Skew(monkeypatch)))
    home, key, body_id, _ = make_body(tmp_path, read_roots=[tmp_path / "data"])
    clock = Clock()
    body = Body(home, clock=clock).open()
    try:
        body.boot()
        specs = orgs.compose(description(repo, documents=True))
        typo = copy.deepcopy(specs[2])
        del typo["comparison"], typo["strategies"][0]["params"]["members"][0]["order"]
        typo["mission_id"] = "m:typo"
        drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, now=clock.now))
        for s in (typo, specs[0]):
            drop(home, signed(key, body_id, "MISSION", validate_mission(s), now=clock.now))
        for _ in range(4):
            body.tick()
            clock.advance(60)
        assert specs[0]["mission_id"] in {e.payload["mission_id"] for e in body.journal.replay("mission.achieved")}
    finally:
        body.close()


def test_a_trial_declared_after_a_result_or_on_used_work_is_invalid(ledger):
    specs = orgs.compose(description(ledger.repo, metric="accepted"))
    ledger(specs[:-1])
    ledger.work(specs[0])                                          # a baseline ran before the last arm was signed
    ledger(specs[-1:])
    for s in specs[1:]:
        ledger.work(s)
    [t] = orgs.trials(ledger.journal)
    assert t["verdict"] == orgs.INVALID and any("before the whole trial was signed" in w for w in t["why"])

    # The same work under a new trial name: no arm of it ran early, but the work itself is not held out.
    again = description(ledger.repo, metric="accepted")
    again["trial"] = "calc-again"
    again = orgs.compose(again)
    ledger(again)
    for s in again:
        ledger.work(s)
    t = orgs.trials(ledger.journal)[1]
    assert t["verdict"] == orgs.INVALID and t["why"] == [
        "a work item had already been dispatched on this body: it is not held out"]


@pytest.mark.parametrize("change, said", [
    (lambda s: s["strategies"][0]["params"].update(max_budget_usd=0.2), "exactly the team's work items"),
    (lambda s: s["light_cone"].update(budget_usd=5), "different budgets"),
    (lambda s: s["light_cone"].update(horizon="2027-01-01T00:00:00Z"), "different budgets, horizons"),
    (lambda s: s.update(closure={"kind": "standing"}), "different budgets, horizons"),
    (lambda s: s["strategies"][1]["params"].update(provider="tester"), "own workers doing every item alone"),
    (lambda s: s["strategies"][1].pop("requires"), "does not wait for"),
    (lambda s: s["strategies"][0]["params"].update(base="HEAD"), "does not pin its base commit"),
    (lambda s: s["comparison"].update(min_lift=0.5), "one identical declaration"),
    (lambda s: s["success_checks"].pop(), "exactly one independent appraisal"),
])
def test_a_baseline_that_is_not_the_same_work_under_the_same_limits_is_invalid(ledger, change, said):
    specs = orgs.compose(description(ledger.repo, metric="accepted"))
    change(by_form(specs, "one_worker")[0])
    ledger(specs)
    for s in specs:
        ledger.work(s)
    [t] = orgs.trials(ledger.journal)
    assert t["verdict"] == orgs.INVALID and any(said in w for w in t["why"]), t


def test_three_members_are_also_compared_with_a_smaller_team(ledger):
    team = [{"role": r, "provider": p} for r, p in (("a", "builder"), ("b", "tester"), ("c", "builder"))]
    specs = orgs.compose(description(ledger.repo, team=team, metric="accepted"))
    smaller = by_form(specs, "simpler_organization")
    assert len(smaller) == 5 and [s["capability"] for s in smaller[0]["strategies"]] == ["worker.team", "worker.commission"]
    assert len(smaller[0]["strategies"][0]["params"]["members"]) == 2
    for s in specs:
        validate_mission(s)
    ledger(specs)
    for s in specs:                                        # every simpler form fails except the smaller team, which ties
        form = s["comparison"]["form"]
        ledger.work(s, accepted=form in ("team", "simpler_organization"), ended=form not in ("team", "simpler_organization"))
    [t] = orgs.trials(ledger.journal)
    assert t["versus"]["one_worker"]["beats"] and t["versus"]["static_workflow"]["beats"]
    assert (t["verdict"], t["retain"]) == (orgs.KEEP_SIMPLER, "simpler_organization")


def test_a_second_try_of_the_same_team_must_clear_a_stricter_threshold(ledger):
    for trial in ("one", "two"):
        specs = orgs.compose(description(ledger.repo, trial=trial, metric="accepted"))
        ledger(specs)
        for s in specs:
            ledger.work(s, accepted=s["comparison"]["form"] == "team", ended=s["comparison"]["form"] != "team")
    first, second = orgs.trials(ledger.journal)
    assert (first["attempt"], first["alpha"], first["verdict"]) == (1, 0.05, orgs.KEEP_TEAM)
    assert (second["attempt"], second["alpha"], second["verdict"]) == (2, 0.025, orgs.KEEP_SIMPLER)
    # The latest decided trial of a team stands, so the earlier win no longer reaches N5.
    n5 = devpath.organization_beats_simpler(ledger.journal)
    assert not n5["structurally_met"]
    assert n5["incomplete"][0]["missing"] == ["a later trial of the same team decided against it"]
    assert n5["incomplete"][1]["missing"][0] == "verdict_KEEP_SIMPLER"
    assert orgs.outperformed(ledger.journal) == {first["team_shape"]: "two"}


@pytest.mark.parametrize("change, said", [
    (lambda d: d["cases"].pop(), "at least 5"), (lambda d: d.update(one_worker="script"), "team's own providers"),
    (lambda d: d["team"].pop(), "2 to 8"), (lambda d: d["cases"][0]["items"].pop("left"), "one work item to each role"),
    (lambda d: d.pop("metric"), "metric")])
def test_a_trial_that_could_decide_nothing_is_refused_before_signing(tmp_path, change, said):
    (tmp_path / "data").mkdir()
    d = description(make_repo(tmp_path / "data"))
    change(d)
    with pytest.raises(orgs.OrganizationError, match=said):
        orgs.compose(d)


def test_the_cli_shows_a_whole_trial_and_its_worst_case_spend_before_signing(tmp_path, capsys):
    from greg import cli
    (tmp_path / "data").mkdir()
    repo = make_repo(tmp_path / "data")
    home, *_ = make_body(tmp_path)
    d = description(repo)
    d["team"][1]["provider"] = d["one_worker"] = "claude-code"
    (tmp_path / "trial.json").write_text(json.dumps(d))
    assert cli.main(["--home", str(home), "organizations", "trial", str(tmp_path / "trial.json"), "--print-only"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert len(shown["missions"]) == 15 and shown["worst_case_spend_usd"] == pytest.approx(3.0)
    d["cases"].pop()
    (tmp_path / "trial.json").write_text(json.dumps(d))
    assert cli.main(["--home", str(home), "organizations", "trial", str(tmp_path / "trial.json"), "--print-only"]) == 2
    assert not list((home / "inbox").glob("*.json"))
    assert cli.main(["--home", str(home), "organizations", "list"]) == 0
