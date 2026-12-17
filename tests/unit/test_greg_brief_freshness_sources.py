"""A bounded brief mission closes only on a brief about its own sources.

Before: ``brief.freshness`` read the newest engineering brief in the delivery root, whoever it was for. A one-off
brief over ``acme/other`` therefore closed ACHIEVED in one tick, with no action, on a brief about ``acme/kernel``
that another mission had delivered, and the appraiser verified it: the founder was told the state of ``acme/other``
was waiting for him when no brief on it existed ("fabricated status" is one of the template's unacceptable
outcomes). Now the check counts only briefs whose sources cover the mission's own repositories and checkouts.
"""
from greg import briefs
from greg.body import Body, Layout
from greg.capabilities import BUILTINS, InvocationContext
from greg.templates import engineering_brief
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_briefs import _brief_mission, _open_request, _run, github, repo  # noqa: F401 (fixtures)


def _deliver(body, clock, home, key, body_id, spec):
    drop(home, signed(key, body_id, "MISSION", spec, now=clock.now))
    _run(body, clock)
    body.engine.book.rebuild()
    requests = [r for r in body.engine.book.open_requests() if r["mission_id"] == spec["mission_id"]]
    for request in requests:
        drop(home, signed(key, body_id, "DECISION", {"request_id": request["request_id"], "answer": "approve"},
                          now=clock.now))
    states = {}
    for tick in _run(body, clock, 3):
        states.update({s["mission_id"]: s["state"] for s in tick["missions"]})
    return states, requests


def test_a_brief_about_other_repositories_does_not_close_this_mission(tmp_path, repo, github):
    home, key, body_id, data = make_body(tmp_path)
    other = data / "other"
    other.mkdir()
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        first = {**_brief_mission(repo), "mission_id": "m:brief-kernel"}
        states, _ = _deliver(body, clock, home, key, body_id, first)
        assert states["m:brief-kernel"] == "ACHIEVED"

        second = {**engineering_brief(local={"other": str(other)}, github=["acme/other"]),
                  "mission_id": "m:brief-other"}
        assert second["success_checks"][0]["sensor"]["params"] == {
            "kind": "engineering", "github": ["acme/other"], "local": ["other"]}     # the check names its sources
        states, requests = _deliver(body, clock, home, key, body_id, second)
        actions = [e.payload for e in body.journal.replay("mission.action")
                   if e.payload["mission_id"] == "m:brief-other" and e.payload["status"] == "DONE"]
        assert requests and requests[0]["kind"] == "APPROVAL"          # it had to deliver its own brief
        assert len(actions) == 1 and states["m:brief-other"] == "ACHIEVED"
        output = body.ledger.find(actions[0]["receipt"]).payload["result"]["output"]
        assert set(output["inputs"]["github"]["repos"]) == {"acme/other"}
        closing = [e.payload for e in body.journal.replay("mission.observed")
                   if e.payload["mission_id"] == "m:brief-other" and e.payload["passed"]]
        assert closing and body.ledger.find(closing[-1]["receipt"]).payload["result"]["output"]["latest"] \
            == output["path"].rsplit("/", 1)[1]
        appraised = [e.payload for e in body.journal.replay("mission.appraised")
                     if e.payload["mission_id"] == "m:brief-other"]
        assert appraised and appraised[-1]["verdict"] == "VERIFIED"


def test_freshness_counts_only_briefs_covering_every_named_source(tmp_path, repo, github):
    home, key, body_id, data = make_body(tmp_path)
    clock = Clock()
    with Body(home, clock=clock) as body:
        body.boot()
        states, _ = _deliver(body, clock, home, key, body_id, {**_brief_mission(repo), "mission_id": "m:brief-kernel"})
        assert states["m:brief-kernel"] == "ACHIEVED"
        manifest, adapter = BUILTINS["brief.freshness"]
        ctx = InvocationContext(workspace=tmp_path / "w", read_roots=(data,), secrets=None, manifest=manifest,
                                deliver_root=Layout(home).home / "deliveries")
        covered = adapter({"kind": "engineering", "github": ["acme/kernel"], "local": ["kernel"]}, ctx)
        assert covered["count"] == 1 and covered["age_hours"] is not None
        assert adapter({"kind": "engineering", "github": ["acme/other"]}, ctx)["latest"] is None
        assert adapter({"kind": "engineering", "local": ["other"]}, ctx)["latest"] is None
        assert adapter({"kind": "engineering"}, ctx)["count"] == 1      # no sources named: unchanged behaviour


# Independent review of 54d48ac0: pin "every named source" and keep table headers out of the checkout rows.

BRIEF = "\n".join([
    "### acme/kernel — 2 open pull requests", "",
    "| PR | Title | Draft | Idle | Checks |", "|---|---|---|---|---|",
    "| #1 | a title | no | 1d | passing |", "",
    "### acme/organ — no open pull requests", "",
    "## Local checkouts", "",
    "| Repo | Branch | HEAD | vs cached origin/main | Uncommitted |", "|---|---|---|---|---|",
    "| kernel | main | 0123456789 | up to date | 0 |",
])


def test_a_brief_covering_only_some_named_sources_does_not_count():
    assert briefs.covers(BRIEF, ["acme/kernel", "acme/organ"], ["kernel"])
    assert not briefs.covers(BRIEF, ["acme/kernel", "acme/other"], ["kernel"])     # one repository missing
    assert not briefs.covers(BRIEF, ["acme/kernel", "acme/organ"], ["kernel", "organ"])   # one checkout missing
    assert not briefs.covers(BRIEF, ["acme/kernel", "acme/organ"], ["organ"])


def test_a_table_header_cell_is_not_a_checkout_row():
    for name in ("Repo", "PR"):
        assert not briefs.covers(BRIEF, [], [name])
