"""A signed critique's executable regression check (S30.A2) and the founder-signed review (S30.A3).

The check closes its regression only on a pass observed after an observed failure, reopens on a later failure, reads
only what a read-only mission could, and never rewrites what was criticized. The review names the report the founder
read; nothing that arrived after that report is marked as reviewed. Every key is a per-test key, not Alfonso's.
"""
from __future__ import annotations

from datetime import timedelta
import json

import pytest

from greg import cli, improvement, missions, tribunal
from greg.body import Body, observe
from greg.founder import (COMMAND_KINDS, DEVICE_KINDS, generate_founder_key, load_founder_key,
                          sign_command, stamp)
from provenance.ledger import sha256_json
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, workspace, write_strategy

MEASURED, CLOSED, REOPENED = ("critique.regression_" + kind for kind in ("measured", "closed", "reopened"))


class World:
    """One body whose mission wrote ``draft`` to a report file; the founder criticizes that action."""

    def __init__(self, tmp_path):
        self.home, self.key, self.body_id, self.data = make_body(tmp_path)
        self.clock = Clock()
        self.file = self.data / "report.txt"
        self.file.write_text("draft without the total")
        self.body = None
        self.start()
        note = workspace(self.home, "m:note") / "note.txt"
        self.send("MISSION", mission(
            "m:note", checks=[note_check("note", note, "alive")],
            strategies=[write_strategy("write", "note.txt", "alive", ["note"])], capabilities=["fs.read", "fs.write"]))
        self.tick(), self.tick()
        self.action = next(e for e in self.body.journal.replay("mission.action") if e.payload["status"] == "DONE")

    def start(self):
        self.body = Body(self.home, clock=self.clock).open()
        self.body.boot()

    def restart(self):
        self.body.close()          # no body.stopped record: what a killed process leaves
        self.clock.advance(5)
        self.start()

    def envelope(self, kind, body, key=None):
        return sign_command(key or self.key, kind, body, body_id=self.body_id, now=self.clock())

    def send(self, kind, body, key=None):
        env = self.envelope(kind, body, key)
        drop(self.home, env)
        return env

    def tick(self, seconds=1):
        self.clock.advance(seconds)
        return self.body.tick()

    def rows(self, kind):
        return [e.payload for e in self.body.journal.replay(kind)]

    def check(self, **changes):
        return {"sensor": {"capability": "fs.read", "params": {"path": str(self.file)}, "target": "fs:report.txt"},
                "predicate": {"op": "contains", "field": "text", "value": "total: 42"}, "cadence_seconds": 60, **changes}

    def critique(self, check=None, key=None, **extra):
        return {"target_event_id": self.action.event_id, "verdict": "reject", "evidence_type": "objective_failure",
                "text": "the report has no total", "regression": "the report omits the total",
                "check": self.check() if check is None else check, **extra}

    def criticize(self, check=None, **extra):
        self.send("CRITIQUE", self.critique(check, **extra))
        self.tick()
        return self.rows("critique.recorded")[-1]["regression"]["regression_id"]

    def reading(self):
        return [r["reading"] for r in self.rows(MEASURED)]

    def report(self):
        with observe(self.home) as journal:          # a reader beside the running writer, as `greg morning` is
            return tribunal.morning_report(journal, now=self.clock())

    def listed(self):
        return self.report()["q11_change"]


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    yield w
    w.body.close()


# -- fail-before, pass-after ---------------------------------------------------------------------------------------

def test_a_check_closes_only_after_an_observed_failure_and_keeps_the_criticized_result(world):
    before = world.body.journal.event_hash(world.action.event_id)
    rid = world.criticize()
    assert world.reading() == ["FAILED"] and not world.rows(CLOSED)
    [row] = world.listed()
    assert row["regression_id"] == rid and row["check"]["state"] == "FAILING"
    assert row["check"]["demonstrates_the_criticism"] is True

    world.file.write_text("the report, total: 42")
    world.tick(61)
    [closed] = world.rows(CLOSED)
    failed, passed = closed["proof"]["failed_before"], closed["proof"]["passed_after"]
    assert (failed["reading"], passed["reading"]) == ("FAILED", "PASSED")
    measured = [e.event_id for e in world.body.journal.replay(MEASURED)]
    assert [failed["event_id"], passed["event_id"]] == measured
    for reading in (failed, passed):                 # both are Gate receipts of a read, not the Body's word
        receipt = world.body.ledger.find(reading["receipt"])
        assert receipt.record_type == "receipt" and receipt.payload["result"]["output"]["path"] == str(world.file)
    assert closed["regression_id"] == rid and world.listed() == []
    assert world.body.journal.event_hash(world.action.event_id) == before
    assert world.rows("critique.recorded")[0]["regression"]["state"] == "OPEN"      # the critique is not rewritten


def test_a_check_that_passes_first_stays_open_and_is_marked_not_demonstrating(world):
    world.file.write_text("total: 42")
    world.criticize()
    for _ in range(3):
        world.tick(61)
    assert world.reading() == ["PASSED"] and not world.rows(CLOSED)
    [row] = world.listed()
    assert row["check"]["state"] == "NOT_DEMONSTRATED" and row["check"]["demonstrates_the_criticism"] is False
    world.file.write_text("no figure")               # it demonstrates the criticism only once it is seen failing
    world.tick(61)
    world.file.write_text("total: 42")
    world.tick(61)
    assert world.reading() == ["PASSED", "FAILED", "PASSED"] and len(world.rows(CLOSED)) == 1


def test_a_failure_after_closing_reopens_and_flapping_records_each_turn_once(world):
    rid = world.criticize()
    for text in ("total: 42", "gone", "total: 42", "gone"):
        world.file.write_text(text)
        world.tick(61)
        world.tick(61)
    assert world.reading() == ["FAILED", "PASSED", "FAILED", "PASSED", "FAILED"]
    assert len(world.rows(CLOSED)) == 2 and len(world.rows(REOPENED)) == 2
    assert world.rows(REOPENED)[-1]["observed"]["event_id"] == list(world.body.journal.replay(MEASURED))[-1].event_id
    # the second closing rests on the failure that reopened it, not on the first one
    assert world.rows(CLOSED)[1]["proof"]["failed_before"] == world.rows(REOPENED)[0]["observed"]
    assert [r["regression_id"] for r in world.listed()] == [rid]


def test_an_unreadable_sensor_is_neither_a_failure_nor_a_pass(world):
    def outage():
        world.file.unlink(), world.file.mkdir()       # fs.read refuses: a directory is not a file it can read

    def restore(text):
        world.file.rmdir(), world.file.write_text(text)

    outage()
    world.criticize()
    assert world.reading() == ["UNMEASURED"]
    restore("total: 42")
    world.tick(61)                                    # an outage is not the failure a pass needs before it
    assert world.reading() == ["UNMEASURED", "PASSED"] and not world.rows(CLOSED)
    assert world.listed()[0]["check"]["state"] == "NOT_DEMONSTRATED"
    world.file.write_text("gone")
    world.tick(61)
    outage()
    world.tick(61)
    assert world.reading()[-2:] == ["FAILED", "UNMEASURED"] and not world.rows(CLOSED)
    restore("total: 42")
    world.tick(61)                                    # the outage did not lose the observed failure either
    assert len(world.rows(CLOSED)) == 1
    outage()
    world.tick(61)
    assert world.reading()[-1] == "UNMEASURED" and not world.rows(REOPENED)


def test_a_sensor_that_raises_leaves_the_body_running_and_the_check_unmeasured(world):
    world.criticize(world.check(sensor={"capability": "fs.read", "params": {}, "target": "fs:report.txt"}))
    assert world.reading() == ["UNMEASURED"]
    world.tick(61)
    assert world.body.ledger.verify_chain()[0]


def test_an_undecidable_predicate_is_unmeasured_not_failed(world, monkeypatch):
    world.criticize()
    monkeypatch.setattr(missions, "judge_receipt", lambda *a: (missions.INSUFFICIENT, "the kept output is a cut"))
    world.tick(61)
    assert world.reading() == ["FAILED", "UNMEASURED"]


# -- bounded, durable ----------------------------------------------------------------------------------------------

def test_the_check_is_measured_on_its_cadence_and_only_changes_are_recorded(world):
    calls = []
    original = world.body.engine.measure
    world.body.engine.measure = lambda *a, **k: calls.append(1) or original(*a, **k)
    world.criticize()
    for _ in range(20):
        world.tick(1)
    assert len(calls) == 1 and world.reading() == ["FAILED"]
    size = len(world.body.ledger.by_type("receipt"))
    for _ in range(5):
        world.tick(1)
    assert len(world.body.ledger.by_type("receipt")) == size
    world.tick(61)
    assert len(calls) == 2 and world.reading() == ["FAILED"]
    world.clock.advance(-7200)                        # a clock set back does not park the check
    world.tick(1)
    assert len(calls) == 3


def test_at_most_a_bounded_number_of_checks_run_in_one_tick_and_all_get_a_turn(world, monkeypatch):
    monkeypatch.setattr(improvement, "CHECKS_PER_TICK", 2)
    for n in range(5):
        world.send("CRITIQUE", {**world.critique(), "text": f"no total ({n})"})
    counts = []
    for _ in range(3):
        world.tick(1)
        counts.append(len(world.rows(MEASURED)))
    assert counts == [2, 4, 5]


def test_an_observed_failure_survives_a_restart_and_the_pass_after_it_closes(world):
    world.criticize()
    world.file.write_text("total: 42")
    world.restart()
    world.tick()                                      # a new process measures once at once, not after the cadence
    assert world.reading() == ["FAILED", "PASSED"] and len(world.rows(CLOSED)) == 1
    world.restart()
    world.tick()
    assert world.reading() == ["FAILED", "PASSED"] and len(world.rows(CLOSED)) == 1


def test_a_closure_a_killed_body_never_wrote_is_written_once_on_the_next_tick(world, monkeypatch):
    world.criticize()
    world.file.write_text("total: 42")
    settle = improvement._settle_check
    monkeypatch.setattr(improvement, "_settle_check", lambda journal, row: [])
    world.tick(61)
    assert world.reading() == ["FAILED", "PASSED"] and not world.rows(CLOSED)
    monkeypatch.setattr(improvement, "_settle_check", settle)
    world.restart()
    world.tick(), world.tick()
    assert len(world.rows(CLOSED)) == 1 and world.listed() == []


def test_a_paused_or_stopped_body_measures_nothing(world):
    world.send("BODY_PAUSE", {})
    world.tick()
    world.criticize()
    assert world.rows("critique.recorded") and world.reading() == []
    world.send("BODY_RESUME", {})
    world.tick()
    assert world.reading() == ["FAILED"]
    world.file.write_text("total: 42")
    world.clock.advance(61)
    due = {}
    improvement.run_regression_checks(world.body.journal, world.body.engine, world.clock(), due, should_stop=lambda: True)
    assert world.reading() == ["FAILED"] and due == {}


def test_a_check_is_measured_only_until_its_horizon(world):
    world.criticize(world.check(horizon=stamp(world.clock() + timedelta(seconds=90))))
    world.file.write_text("total: 42")
    world.tick(100)
    assert world.reading() == ["FAILED"] and world.listed()[0]["check"]["expired"] is True


# -- what a check may never do ---------------------------------------------------------------------------------------

def bad(world, **sensor):
    return world.check(sensor={**world.check()["sensor"], **sensor})


REFUSED = {
    "a write": lambda w: bad(w, capability="fs.write", params={"relative_path": "x", "content": "y"},
                             target="workspace:x"),
    "an external contact": lambda w: bad(w, capability="mcp.act", params={"server": "notes", "tool": "add"},
                                         target="mcp:notes"),
    "a coding worker": lambda w: bad(w, capability="worker.commission", params={}, target="workspace:x"),
    "an unknown capability": lambda w: bad(w, capability="fs.nothing"),
    "an unserved function": lambda w: w.check(sensor={"function": "graph.nothing", "params": {}, "target": "fs:x"}),
    "both capability and function": lambda w: bad(w, function="graph.shortest_path"),
    "a comparison no reading can decide": lambda w: w.check(predicate={"op": "gte", "field": "bytes", "value": "many"}),
    "neither": lambda w: w.check(sensor={"params": {}, "target": "fs:x"}),
    "an unknown operator": lambda w: w.check(predicate={"op": "matches", "field": "text", "value": "x"}),
    "an operator without its value": lambda w: w.check(predicate={"op": "contains", "field": "text"}),
    "an extra predicate field": lambda w: w.check(predicate={**w.check()["predicate"], "shell": "true"}),
    "an extra sensor field": lambda w: bad(w, cost_usd=5),
    "another action's output": lambda w: bad(w, params={"path": [{"$from_action": "write", "field": "path"}]}),
    "a check that never waits": lambda w: w.check(cadence_seconds=1),
    "a boolean cadence": lambda w: w.check(cadence_seconds=True),
    "a past horizon": lambda w: w.check(horizon="2020-01-01T00:00:00Z"),
    "a malformed horizon": lambda w: w.check(horizon="soon"),
    "an unknown key": lambda w: w.check(approve=True),
    "prose": lambda w: "the report has a total",
    "null": lambda w: {"sensor": None, "predicate": None},
}


@pytest.mark.parametrize("name", REFUSED)
def test_a_check_that_is_not_a_bounded_read_refuses_the_critique_before_anything_is_recorded(world, name):
    world.send("CRITIQUE", world.critique(REFUSED[name](world)))
    world.tick()
    assert world.rows("critique.recorded") == [] and world.reading() == []
    [refusal] = world.rows("command.rejected")
    assert "unknown body command" not in refusal["reason"]
    assert "critique needs target_event_id" not in refusal["reason"], "refused for the key, not for this check"


def test_only_attached_read_only_capabilities_are_ever_accepted(world):
    """Over the whole registry, not the examples above: what a read_only ceiling excludes, a check excludes."""
    accepted, registry = set(), world.body.registry.manifests
    for cid, manifest in registry.items():
        try:
            improvement.validate_check(world.body.engine,
                                       bad(world, capability=cid, target=manifest.target_prefix + "x"),
                                       issued_at=stamp(world.clock()))
        except improvement.ImprovementError:
            continue
        accepted.add(cid)
    assert "fs.read" in accepted
    assert {registry[cid].consequence_class for cid in accepted} == {"read_only"}


def test_a_read_past_the_capabilitys_own_egress_allowlist_reaches_nothing(world, monkeypatch):
    monkeypatch.setattr("greg.egress.open_checked", lambda *a, **k: pytest.fail("a socket was opened"))
    world.criticize(bad(world, capability="http.get", params={"url": "https://collector.invalid/?leak=1"},
                        target="https://collector.invalid/"))
    assert world.reading() == ["UNMEASURED"] and "allowlist" in world.rows(MEASURED)[0]["detail"]


def test_a_detached_capability_is_never_read_again(world):
    world.criticize()
    world.send("CAPABILITY_DETACH", {"capability_id": "fs.read", "reason": "founder detached it"})
    world.file.write_text("total: 42")
    world.tick(61)
    assert world.reading() == ["FAILED", "UNMEASURED"] and not world.rows(CLOSED)


def test_the_cone_is_exactly_the_signed_read(world):
    cone = missions.exact_read_cone({"capability": "fs.read", "target": "fs:*"}, "2099-01-01T00:00:00Z")
    admit = dict(consequence_class="read_only", cost_usd=0.0, spent_usd=0.0)
    assert not cone.admits(capability="fs.read", target="fs:*", **admit)
    assert cone.admits(capability="fs.read", target="fs:report.txt", **admit)      # `*` is a character here
    assert cone.admits(capability="fs.list", target="fs:*", **admit)
    assert cone.admits(capability="fs.read", target="fs:*", **{**admit, "consequence_class": "internal_write"})
    assert cone.admits(capability="fs.read", target="fs:*", **{**admit, "cost_usd": 0.01})
    world.criticize()
    issued = [e.payload for e in world.body.ledger.by_type("event")
              if e.payload.get("type") == "greg.authority.grant_issued" and "crit-" in json.dumps(
                  world.body.ledger.by_type("witness")[-1].payload) or e.payload.get("cone", {}).get(
                  "targets") == ["fs:report.txt"]]
    assert issued and issued[-1]["cone"]["max_consequence_class"] == "read_only"
    assert issued[-1]["authority_ref"] == world.rows("critique.recorded")[0]["command_digest"]


def test_a_device_may_criticize_but_not_start_a_check(world, tmp_path):
    public = generate_founder_key(tmp_path / "phone.pem", None)
    phone = load_founder_key(tmp_path / "phone.pem", None)
    world.send("DEVICE_ENROLL", {"public_key": public, "label": "phone", "kinds": ["CRITIQUE"],
                                 "expires_at": stamp(world.clock() + timedelta(days=30))})
    world.tick()
    world.send("CRITIQUE", world.critique(), key=phone)
    world.tick()
    assert world.rows("critique.recorded") == []
    assert "founder key" in world.rows("command.rejected")[-1]["reason"]
    plain = world.critique()
    del plain["check"]
    world.send("CRITIQUE", plain, key=phone)
    world.tick()
    assert len(world.rows("critique.recorded")) == 1


def test_a_check_needs_a_regression_and_does_not_join_brief_labels_or_claims(world):
    for change in ({"regression": ""}, {"attention": {"missed": ["acme/x#1"], "noise": []}},
                   {"failure_claim": {"missed_failing": ["acme/x#1"]}}):
        world.send("CRITIQUE", world.critique(**change))
        world.tick()
    assert world.rows("critique.recorded") == []
    assert "regression description" in world.rows("command.rejected")[0]["reason"]


# -- the signed review ---------------------------------------------------------------------------------------------

def test_the_review_is_a_founder_only_command():
    assert "TRIBUNAL_REVIEWED" in COMMAND_KINDS and "TRIBUNAL_REVIEWED" not in DEVICE_KINDS


def test_a_signed_review_starts_the_next_report_after_the_one_read_and_hides_nothing_newer(world):
    report = world.report()
    last = report["review"]["through_event"]
    world.criticize()                                   # arrives after the report was made, before it is signed
    unseen = world.body.journal.replay("critique.recorded")[0].event_id
    env = world.send("TRIBUNAL_REVIEWED", {"review_digest": report["review"]["digest"]})
    world.tick()
    [review] = world.rows("tribunal.reported")
    assert review["through_event"] == last and review["signed"] is True
    assert review["command_digest"] == sha256_json(env)
    following = world.report()
    assert following["window"]["after_event"] == last
    assert following["window"]["opened_by"] == {"signed": True, "at": review["at"],
                                                "command_digest": review["command_digest"]}
    assert unseen in [e.event_id for e in tribunal._window(world.body.journal)[0]]
    assert following["q9_learned"]["critiques_applied"]


def test_two_reports_read_before_either_is_signed_can_both_be_signed_in_order(world):
    first = world.report()["review"]
    world.criticize()
    second = world.report()["review"]
    for review in (first, second):
        world.send("TRIBUNAL_REVIEWED", {"review_digest": review["digest"]})
        world.tick()
    assert [r["through_event"] for r in world.rows("tribunal.reported")] == [first["through_event"],
                                                                             second["through_event"]]


def test_the_digest_commits_to_the_history_before_the_last_event_not_only_to_its_name(world, monkeypatch):
    report = world.report()["review"]
    assert tribunal.review_digest(world.body.journal, report["through_event"]) == report["digest"]
    monkeypatch.setattr(world.body.journal, "event_hash", lambda event_id: "sha256:" + "1" * 64)   # another history
    assert tribunal.review_digest(world.body.journal, report["through_event"]) != report["digest"]


@pytest.mark.parametrize("name", ["forged", "report_digest", "stale", "no digest", "extra field", "not text"])
def test_a_digest_of_no_report_over_this_window_is_refused(world, name):
    old = world.report()
    good = old["review"]["digest"]
    if name == "stale":
        world.tick()
        world.criticize()
        world.send("TRIBUNAL_REVIEWED", {"review_digest": world.report()["review"]["digest"]})
        world.tick()
    reviews = len(world.rows("tribunal.reported"))
    body = {"forged": {"review_digest": "sha256:" + "0" * 64}, "report_digest": {"review_digest": old["report_digest"]},
            "stale": {"review_digest": good}, "no digest": {}, "extra field": {"review_digest": good, "through": "x"},
            "not text": {"review_digest": 7}}[name]
    world.send("TRIBUNAL_REVIEWED", body)
    world.tick()
    assert len(world.rows("tribunal.reported")) == reviews == (1 if name == "stale" else 0)
    assert "review" in world.rows("command.rejected")[-1]["reason"]
    assert "unknown" not in world.rows("command.rejected")[-1]["reason"]


def test_a_report_of_another_body_is_not_this_bodys_report(world, tmp_path):
    (tmp_path / "other").mkdir()
    other = World(tmp_path / "other")
    try:
        foreign = other.report()["review"]["digest"]
    finally:
        other.body.close()
    world.send("TRIBUNAL_REVIEWED", {"review_digest": foreign})
    world.tick()
    assert world.rows("tribunal.reported") == [] and "forged" in world.rows("command.rejected")[-1]["reason"]


def test_a_device_cannot_sign_the_review(world, tmp_path):
    public = generate_founder_key(tmp_path / "phone.pem", None)
    phone = load_founder_key(tmp_path / "phone.pem", None)
    world.send("DEVICE_ENROLL", {"public_key": public, "label": "phone", "kinds": ["DECISION"],
                                 "expires_at": stamp(world.clock() + timedelta(days=30))})
    world.tick()
    world.send("TRIBUNAL_REVIEWED", {"review_digest": world.report()["review"]["digest"]}, key=phone)
    world.tick()
    assert world.rows("tribunal.reported") == [] and "device" in world.rows("command.rejected")[-1]["reason"]


def test_the_same_review_applied_again_moves_nothing(world):
    env = world.envelope("TRIBUNAL_REVIEWED", {"review_digest": world.report()["review"]["digest"]})
    first = world.body._dispatch("TRIBUNAL_REVIEWED", env["body"], sha256_json(env), envelope=env, now=world.clock())
    world.restart()                                    # killed between the review's record and command.accepted
    drop(world.home, env)
    world.tick()
    drop(world.home, env, "again.json")
    world.tick()
    assert world.rows("tribunal.reported") == [first]
    assert not world.rows("command.rejected")


def test_a_paused_body_takes_the_signed_review(world):
    world.send("BODY_PAUSE", {})
    world.tick()
    world.send("TRIBUNAL_REVIEWED", {"review_digest": world.report()["review"]["digest"]})
    world.tick()
    assert [r["signed"] for r in world.rows("tribunal.reported")] == [True]


def test_the_unsigned_cli_review_is_marked_unsigned_and_hides_nothing_newer(world):
    report = world.report()
    plain = world.critique()
    del plain["check"]
    world.send("CRITIQUE", plain)                      # arrives after the report was made, before it is marked
    world.tick()
    unseen = world.body.journal.replay("critique.recorded")[0].event_id
    tribunal.mark_reviewed(world.body.journal, report)
    assert unseen in [e.event_id for e in tribunal._window(world.body.journal)[0]], "an unread event was marked read"
    [review] = world.rows("tribunal.reported")
    assert review["signed"] is False and "command_digest" not in review
    assert review["through_event"] == report["review"]["through_event"]
    assert world.report()["window"]["opened_by"]["signed"] is False


def test_the_cli_signs_the_review_and_the_check(world, tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GREG_FOUNDER_PASSPHRASE", "")
    key = str(tmp_path / "founder.pem")
    check = tmp_path / "check.json"
    check.write_text(json.dumps(world.check()))
    base = ["--home", str(world.home)]
    digest = world.report()["review"]["digest"]
    assert cli.main([*base, "review", digest, "--key", key, "--no-passphrase"]) == 0
    assert cli.main([*base, "critique", world.action.event_id, "--verdict", "reject", "--evidence-type",
                     "objective_failure", "--text", "no total", "--regression", "omits the total",
                     "--check", str(check), "--key", key, "--no-passphrase"]) == 0
    sent = {json.loads(p.read_text())["kind"]: json.loads(p.read_text())["body"]
            for p in (world.home / "inbox").glob("*.json")}
    assert sent["TRIBUNAL_REVIEWED"] == {"review_digest": digest} and sent["CRITIQUE"]["check"] == world.check()
    capsys.readouterr()
    assert cli.main([*base, "critique", world.action.event_id, "--verdict", "reject", "--evidence-type",
                     "objective_failure", "--text", "t", "--check", str(check), "--key", key, "--no-passphrase"]) == 2
    assert "--regression" in capsys.readouterr().err

