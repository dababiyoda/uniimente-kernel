"""The founder's approval setting (greg/approval_policy.py) on real bodies: an unpaid approve stands (the default,
unchanged), or each run of its exact scope needs a fresh one (signed ``APPROVAL_POLICY``, founder key only).

Which of the two is right is Alfonso's ruling (acceptance F.G4); these tests choose neither. Every key is a per-test
Ed25519 key, never his.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess

import pytest

from greg import blockers, goal_gravity as gg
from greg.body import Body, status
from greg.console import approval_covers
from greg.founder import DEVICE_KINDS, FounderAuthError, sign_command
from greg.journal import iso
from greg.missions import MissionBook, MissionError
from greg.tribunal import morning_report
from provenance.ledger import sha256_json
from tests.greg_fixtures import drop, mission, note_check, workspace, write_strategy
from tests.unit.test_greg_ask_terms_surfaces import ROOT, _node_major
from tests.unit.test_greg_goal_gravity import GOAL, World as GoalWorld, fast  # noqa: F401
from tests.unit.test_greg_goal_gravity_paid_moves import PaidWorld, ship_move
from tests.unit.test_greg_revoked_device_authority import World, actions, explode_once, open_asks, sensor_outside_the_cone

KIND = "APPROVAL_POLICY"          # written out, so this file also runs on a tree without the setting
MID = "m:std"


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


@pytest.fixture
def goal_world(tmp_path, fast):  # noqa: F811
    return GoalWorld(tmp_path)


def setting(world, value, **kw):
    return world.sign(KIND, {"unpaid_approve": value}, **kw)


def standing(world, body, mid=MID, *, capabilities=("fs.read",), ceiling="read_only"):
    """A mission that keeps one file as signed, whose only repair (a workspace write) is outside its cone."""
    note = workspace(world.home, mid) / "c.txt"
    body.apply(world.sign("MISSION", mission(
        mid, checks=[note_check("c", note, "ok")], strategies=[write_strategy("w", "c.txt", "ok", ["c"])],
        capabilities=list(capabilities), ceiling=ceiling, closure={"kind": "infinite", "cadence_seconds": 60})))
    world.tick(body, 2)
    return note


def damage(world, body, note, n=4):
    """The world regresses, and the mission looks again."""
    note.write_text("damaged")
    world.clock.advance(61)
    world.tick(body, n)


def done(body, mid=MID):
    return [a["action_id"] for a in actions(body, mid) if a["status"] == "DONE"]


def approve_open(world, body, mid=MID, **kw):
    [ask] = open_asks(body, mid)
    body.apply(world.approve(ask["request_id"], **kw))
    return ask


def same_everywhere(body):
    """The incremental fold, a fold from the first event and the founder-facts pass read one state."""
    body.engine.book.rebuild()
    books = [body.engine.book, MissionBook(body.journal), gg.founder_facts(body.ledger).book]
    views = [(b.approval_setting, b.one_run, b.consumed, {k: m.approved_scopes for k, m in b.missions.items()})
             for b in books]
    assert views[0] == views[1] == views[2]
    return books[0]


# -- the default is today's behaviour --------------------------------------------------------------------------

def test_with_no_setting_an_approve_stands_and_no_surface_mentions_a_setting(world):
    with world.body() as body:
        note = standing(world, body)
        ask = approve_open(world, body)
        world.tick(body, 2)
        damage(world, body, note)
        damage(world, body, note)
        assert done(body) == ["w", "w", "w"] and note.read_text() == "ok"
        assert [r["request_id"] for r in map(lambda e: e.payload, body.journal.replay("decision.requested"))] \
            == [ask["request_id"]]
        assert "one run" not in approval_covers(ask)
        view = gg.projection(body.journal)
        assert view["approve_means"] == {"free": gg.APPROVE_MEANS, "paid": gg.APPROVE_MEANS_PAID}
        assert "approval_setting" not in view
        book = body.engine.book
        assert getattr(book, "approval_setting", None) is None and not getattr(book, "one_run", {})
    assert "approval_setting" not in status(world.home)


# -- each run asks ---------------------------------------------------------------------------------------------

def test_under_each_run_every_later_run_asks_again_and_waits(world):
    with world.body() as body:
        assert body.apply(setting(world, "each_run"))["result"]["authority_changed"] is False
        note = standing(world, body)
        rids = []
        for run in range(1, 4):
            rids.append(approve_open(world, body)["request_id"])
            world.tick(body, 3)
            assert len(done(body)) == run and note.read_text() == "ok"
            damage(world, body, note)
            assert len(done(body)) == run and note.read_text() == "damaged"      # it waits for the founder
        assert len(set(rids)) == 3
        book = same_everywhere(body)
        assert set(rids) <= book.consumed and all(book.answers[r]["answer"] == "approve" for r in rids)   # history
        body.apply(world.approve(rids[0]))                       # approving a used ask again funds nothing
        world.tick(body, 3)
        assert len(done(body)) == 3 and len(open_asks(body, MID)) == 1
        verdicts = [e.payload["verdict"] for e in body.journal.replay("mission.appraised")]
        assert verdicts and set(verdicts) == {"VERIFIED"}        # the separate appraiser accepts each approved run
        assert body.ledger.verify_chain()[0]


def test_the_setting_survives_a_restart(world):
    with world.body() as body:
        body.apply(setting(world, "each_run"))
        note = standing(world, body)
        approve_open(world, body)
        world.tick(body, 2)
    with world.body() as body:                                   # a new process's view of the same ledger
        damage(world, body, note)
        assert done(body) == ["w"] and len(open_asks(body, MID)) == 1
        assert same_everywhere(body).approval_setting["unpaid_approve"] == "each_run"


def test_acts_inside_the_signed_cone_still_ask_nothing(world):
    with world.body() as body:
        body.apply(setting(world, "each_run"))
        note = standing(world, body, capabilities=("fs.read", "fs.write"), ceiling="internal_write")
        world.tick(body, 2)
        damage(world, body, note)
        assert done(body) == ["w", "w"] and open_asks(body, MID) == []


# -- approvals given before the change, and switching back -------------------------------------------------------

def test_an_unused_approve_given_before_the_change_funds_exactly_one_run(world):
    with world.body() as body:
        note = standing(world, body)
        first = approve_open(world, body)
        body.apply(setting(world, "each_run"))
        world.tick(body, 3)
        assert done(body) == ["w"]                               # not lost
        damage(world, body, note)
        assert done(body) == ["w"]                               # and not standing
        [again] = open_asks(body, MID)
        assert again["request_id"] != first["request_id"] and again["scope_digest"] == first["scope_digest"]


def test_an_approve_that_already_ran_is_used_up_at_the_change(world):
    with world.body() as body:
        note = standing(world, body)
        first = approve_open(world, body)
        world.tick(body, 3)
        assert done(body) == ["w"]
        [scope] = body.engine.book.missions[MID].approved_scopes
        body.apply(setting(world, "each_run"))
        book = same_everywhere(body)
        assert book.missions[MID].approved_scopes == set() and first["request_id"] in book.consumed
        damage(world, body, note)
        assert done(body) == ["w"] and [a["scope_digest"] for a in open_asks(body, MID)] == [scope]


def test_an_ask_open_at_the_change_funds_one_run_and_every_surface_says_so(world):
    with world.body() as body:
        note = standing(world, body)
        [recorded] = open_asks(body, MID)
        body.apply(setting(world, "each_run"))
        [typed] = blockers.open_blockers(body.journal, engine=body.engine)
        assert "one run of it (your approval setting" in json.dumps(typed)
        [shown] = status(world.home)["decisions_required"]
        assert shown["one_run"] is True and "one run of it" in approval_covers(shown)
        assert open_asks(body, MID) == [recorded]                # the recorded ask is not rewritten
        approve_open(world, body)
        world.tick(body, 3)
        damage(world, body, note)
        assert done(body) == ["w"] and len(open_asks(body, MID)) == 1


def test_switching_back_restores_standing_for_later_asks_only(world):
    with world.body() as body:
        body.apply(setting(world, "each_run"))
        note = standing(world, body)
        used = approve_open(world, body)["request_id"]
        world.tick(body, 3)
        damage(world, body, note)
        second = approve_open(world, body)["request_id"]         # approved while each_run holds, not used yet
        body.apply(setting(world, "standing"))
        book = same_everywhere(body)
        assert used in book.consumed and second in book.one_run
        world.tick(body, 3)
        assert len(done(body)) == 2
        damage(world, body, note)
        assert len(done(body)) == 2                              # that approve was for one run: it stays one run
        third = approve_open(world, body)["request_id"]          # asked under standing
        world.tick(body, 3)
        damage(world, body, note)
        assert len(done(body)) == 4 and open_asks(body, MID) == []
        assert third not in same_everywhere(body).one_run


# -- retries, crashes and unknown outcomes: never counted twice, never lost ----------------------------------------

def test_a_dispatch_that_did_not_happen_does_not_use_the_approve_and_one_that_did_uses_it_once(world):
    """The write dies with no receipt. Not executed: the same approve still funds the retry. Then the next run asks."""
    with world.body() as body:
        body.apply(setting(world, "each_run"))
        calls = explode_once(body)
        note = standing(world, body)
        rid = approve_open(world, body)["request_id"]
        world.tick(body, 3)
        assert [a["status"] for a in actions(body, MID)] == ["UNCERTAIN"] and len(calls) == 1
        assert rid not in body.engine.book.consumed
        [ask] = open_asks(body, MID, kind="RECONCILIATION")
        assert open_asks(body, MID) == []                        # nothing asks for the approve again meanwhile
        body.apply(world.approve(ask["request_id"], answer="reconcile_not_executed"))
        world.tick(body, 4)
        assert [a["status"] for a in actions(body, MID)] == ["UNCERTAIN", "RECONCILED_NOT_EXECUTED", "DONE"]
        assert len(calls) == 2 and note.read_text() == "ok" and rid in body.engine.book.consumed
        damage(world, body, note)
        assert len(calls) == 2 and len(open_asks(body, MID)) == 1


def test_a_retry_the_recovery_rules_allow_runs_on_the_same_approve(world):
    """A retry-safe capability that dies with no receipt is dispatched again by the engine, with no founder answer:
    under each_run too, one approve carries it to its completion, and only then is it used."""
    from dataclasses import replace
    with world.body() as body:
        body.registry.manifests["fs.write"] = replace(body.registry.manifests["fs.write"], retry_safe=True)
        body.apply(setting(world, "each_run"))
        calls = explode_once(body)
        note = standing(world, body)
        rid = approve_open(world, body)["request_id"]
        world.tick(body, 4)
        assert [a["status"] for a in actions(body, MID)] == ["UNCERTAIN", "DONE"] and len(calls) == 2
        assert open_asks(body, MID, kind="RECONCILIATION") == [] and rid in body.engine.book.consumed
        damage(world, body, note)
        assert len(calls) == 2 and len(open_asks(body, MID)) == 1


def test_an_unknown_run_the_founder_says_happened_uses_the_approve(world):
    with world.body() as body:
        body.apply(setting(world, "each_run"))
        calls = explode_once(body, after_effect=True)
        note = standing(world, body)
        rid = approve_open(world, body)["request_id"]
        world.tick(body, 3)
        [ask] = open_asks(body, MID, kind="RECONCILIATION")
        body.apply(world.approve(ask["request_id"], answer="reconcile_executed"))
        world.tick(body, 3)
        assert rid in body.engine.book.consumed and len(calls) == 1
        damage(world, body, note)
        assert len(calls) == 1 and len(open_asks(body, MID)) == 1


@pytest.mark.parametrize("change", ["before", "while down"])
def test_a_crash_between_the_receipt_and_its_record_uses_the_approve_once(world, change):
    """The Gate wrote the receipt; the body died before ``mission.action``; the restarted body records that run from
    the receipt. The approve is used by it once, also when the setting was signed while the body was down."""
    with world.body() as body:
        if change == "before":
            body.apply(setting(world, "each_run"))
        note = standing(world, body)
        rid = approve_open(world, body)["request_id"]
        real = body.journal.record

        def record(kind, data, **kw):
            if kind == "mission.action":
                raise SystemExit("killed after the Gate's receipt")
            return real(kind, data, **kw)
        body.journal.record = record
        with pytest.raises(SystemExit):
            body.tick()
        assert note.read_text() == "ok" and actions(body, MID) == []
    if change == "while down":
        drop(world.home, setting(world, "each_run"), "a-setting.json")
    with world.body() as body:
        world.tick(body, 3)
        [row] = actions(body, MID)
        assert row["status"] == "DONE" and row["receipt"] and rid in same_everywhere(body).consumed
        assert open_asks(body, MID) == []
        damage(world, body, note)
        assert done(body) == ["w"] and len(open_asks(body, MID)) == 1


def test_no_ask_ahead_of_a_dispatch_still_running(world):
    """An approve given while a run is in flight would be used up by that run's late record."""
    with world.body() as body:
        standing(world, body)
        engine, now = body.engine, world.clock()

        class Busy:
            def busy(self, mission_id):
                return {"action_id": "w"}
        real, engine.background = engine.background, Busy()
        assert engine.ask_refusal(MID, "w", now=now) is None     # the default asks as before
        engine.background = real
        body.apply(setting(world, "each_run"))
        engine.background = Busy()
        assert "still running" in engine.ask_refusal(MID, "w", now=now)
        engine.background = real
        assert engine.ask_refusal(MID, "w", now=now) is None


@pytest.mark.parametrize("status_", ["DONE", "UNCERTAIN"])
def test_a_completed_compensation_uses_its_approve_and_an_unknown_one_does_not(world, status_):
    from tests.unit.test_greg_revoked_device_review import compensated, superseded_and_asked
    with world.body() as body:
        body.apply(setting(world, "each_run"))
        _, ask = superseded_and_asked(world, body)
        if status_ == "UNCERTAIN":
            explode_once(body)
        body.apply(world.approve(ask["request_id"]))
        world.tick(body, 3)
        assert [c["status"] for c in compensated(body)] == [status_]
        book, used = same_everywhere(body), status_ == "DONE"
        assert (ask["request_id"] in book.consumed) is used
        assert any(ask["scope_digest"] in m.approved_scopes for m in book.missions.values()) is not used


def test_a_standing_observation_the_founder_approved_keeps_reading(world):
    """The setting is about acts. An approved SENSOR_SCOPE stays approved: used up, its mission would wait forever."""
    with world.body() as body:
        body.apply(setting(world, "each_run"))
        ask = sensor_outside_the_cone(world, body)
        body.apply(world.approve(ask["request_id"]))
        for _ in range(3):
            world.clock.advance(61)
            world.tick(body, 2)
        assert len([e for e in body.journal.replay("mission.observed")]) >= 3
        assert ask["scope_digest"] in body.engine.book.missions["m:scope"].approved_scopes
        # the same scope also approved as an act: using the act up leaves the observation's approval in place
        from greg import approval_policy
        book = body.engine.book
        book.requests["req-act"] = {**book.requests[ask["request_id"]], "request_id": "req-act", "kind": "APPROVAL"}
        book.answers["req-act"], book.one_run["req-act"] = {"answer": "approve"}, None
        approval_policy.ran(book, book.missions["m:scope"], {"status": "DONE", "scope_digest": ask["scope_digest"]}, "e")
        assert "req-act" in book.consumed and ask["scope_digest"] in book.missions["m:scope"].approved_scopes


# -- who may choose it -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("body_", [{}, {"unpaid_approve": "never"}, {"unpaid_approve": "standing", "mission": "m"},
                                   {"unpaid_approve": True}])
def test_any_other_body_is_refused(world, body_):
    with world.body() as body:
        with pytest.raises(ValueError):
            body.apply(world.sign(KIND, body_))
        assert same_everywhere(body).approval_setting is None


def test_a_device_key_cannot_choose_the_setting(world):
    assert KIND not in DEVICE_KINDS
    with world.body() as body:
        with pytest.raises((MissionError, ValueError)):
            world.enroll(body, "greedy", kinds=("DECISION", KIND))       # not delegable
        phone = world.enroll(body, "phone")
        body.apply(setting(world, "each_run"))
        with pytest.raises(FounderAuthError):
            body.apply(setting(world, "standing", key=phone))
        assert same_everywhere(body).approval_setting["unpaid_approve"] == "each_run"


@pytest.mark.parametrize("signed_by", ["nobody", "a stranger", "a device"])
@pytest.mark.parametrize("value", ["standing", "each_run"])
def test_a_record_no_founder_signature_stands_behind_changes_nothing(world, tmp_path, signed_by, value):
    """GREG's own process can append a ``command.accepted``: it neither widens nor narrows."""
    from greg.founder import generate_founder_key, load_founder_key
    with world.body() as body:
        if value == "standing":
            body.apply(setting(world, "each_run"))
        before = same_everywhere(body).approval_setting
        key = world.key
        if signed_by == "a stranger":
            generate_founder_key(tmp_path / "x.pem", None)
            key = load_founder_key(tmp_path / "x.pem", None)
        elif signed_by == "a device":
            key = world.enroll(body, "phone")
        env = setting(world, value, key=key)
        if signed_by == "nobody":
            env = {**env, "signature": "00" * 64}
        digest = sha256_json(env)
        body.journal.record("command.accepted", {
            "kind": KIND, "digest": digest, "nonce": env["nonce"], "founder_key_id": env["founder_key_id"],
            "signer": "founder", "issued_at": env["issued_at"], "accepted_at": iso(world.clock()), "envelope": env,
            "channel": "direct", "result": {}}, key=digest)
        assert same_everywhere(body).approval_setting == before


def test_an_older_command_never_replaces_a_newer_choice(world):
    with world.body() as body:
        old = setting(world, "standing")
        body.apply(setting(world, "each_run"))
        with pytest.raises(MissionError, match="outdated"):
            body.apply(old)
        now = world.clock()
        same = [sign_command(world.key, KIND, {"unpaid_approve": v}, body_id=world.body_id, now=now)
                for v in ("each_run", "standing")]
        body.apply(same[0])
        with pytest.raises(MissionError, match="outdated"):      # the same second: the narrower one holds
            body.apply(same[1])
        assert same_everywhere(body).approval_setting["unpaid_approve"] == "each_run"
        # and an accepted record of the old one, written past the body, is held to the same rule by the fold
        digest = sha256_json(old)
        body.journal.record("command.accepted", {
            "kind": KIND, "digest": digest, "nonce": old["nonce"], "founder_key_id": old["founder_key_id"],
            "signer": "founder", "issued_at": old["issued_at"], "accepted_at": iso(now), "envelope": old,
            "channel": "direct", "result": {}}, key=digest)
        assert same_everywhere(body).approval_setting["unpaid_approve"] == "each_run"


def test_a_revoked_device_review_places_an_unpaid_one_run_approve_as_used(world):
    from greg import revocation
    with world.body() as body:
        phone = world.enroll(body, "phone")
        body.apply(setting(world, "each_run"))
        note = standing(world, body)
        rid = approve_open(world, body, key=phone)["request_id"]
        world.tick(body, 3)
        damage(world, body, note)
        approve_open(world, body)                                # the founder's own approve funds the second run
        world.tick(body, 3)
        assert len(done(body)) == 2
        body.apply(world.revoke("phone", suspected_compromise=True))
        [review] = [e.payload for e in body.journal.replay(revocation.REVIEW_RECORD)]
        [command] = [c for c in review["commands"] if c.get("request_id") == rid]
        assert command["standing"].startswith("USED: it ran")
        assert len([e for e in review["effects"] if e.get("action_id") == "w"]) == 1      # its own run only


# -- the goal surfaces ---------------------------------------------------------------------------------------------

def _goal_runs(world):
    return len([e for e in world.events("mission.action") if e["action_id"] == "w2" and e["status"] == "DONE"])


def test_a_goal_asks_before_every_run_and_every_goal_surface_says_so(goal_world):
    world = goal_world
    world.submit(KIND, {"unpaid_approve": "each_run"}, "0-setting.json")
    world.tick()
    gid, _ = world.start(GOAL(intent="ship d and keep it shipped"))
    world.tick(3)
    [ask] = world.w2_requests()
    assert ask["evidence"]["approve_means"] == gg.APPROVE_MEANS_EACH_RUN
    view = world.projection()
    assert view["approve_means"] == {"free": gg.APPROVE_MEANS_EACH_RUN, "paid": gg.APPROVE_MEANS_PAID}
    assert view["approval_setting"]["unpaid_approve"] == "each_run"
    world.submit("DECISION", {"request_id": ask["request_id"], "answer": "approve", "reason": "ship d"})
    world.tick(6)
    assert _goal_runs(world) == 1
    (world.ws / "d.txt").unlink()
    world.clock.advance(1.1 * 86400)
    world.tick(6)
    assert _goal_runs(world) == 1 and len(world.w2_requests()) == 2
    with world.body() as b:
        asks = gg.evidence(b.journal, gid)["asks"]
        assert [a["approve_means"] for a in asks] == [gg.APPROVE_MEANS_EACH_RUN] * 2


def test_a_goal_ask_recorded_before_the_change_is_shown_as_it_now_stands(goal_world):
    world = goal_world
    gid, _ = world.start(GOAL(intent="ship d"))
    world.tick(3)
    [ask] = world.w2_requests()
    assert ask["evidence"]["approve_means"] == gg.APPROVE_MEANS
    world.submit(KIND, {"unpaid_approve": "each_run"})
    world.tick()
    [shown] = [r for r in status(world.home)["decisions_required"] if r["request_id"] == ask["request_id"]]
    assert shown["evidence"]["approve_means"] == gg.APPROVE_MEANS_EACH_RUN
    with world.body() as b:
        assert gg.evidence(b.journal, gid)["asks"][0]["approve_means"] == gg.APPROVE_MEANS_EACH_RUN
        [asked] = morning_report(b.journal, b.engine)["q12_decisions_required"]
    assert asked["one_run"] is True and asked["evidence"]["approve_means"] == gg.APPROVE_MEANS_EACH_RUN
    assert world.w2_requests() == [ask]                          # the recorded ask is not rewritten


def test_a_paid_ask_reads_and_works_as_before(tmp_path, fast):  # noqa: F811
    world = PaidWorld(tmp_path)
    world.submit(KIND, {"unpaid_approve": "each_run"}, "0-setting.json")
    world.tick()
    world.start(GOAL(moves=(ship_move(estimated_cost_usd=0.10),)))
    world.tick(3)
    [ask] = world.w2_requests()
    assert ask["evidence"]["approve_means"] == gg.APPROVE_MEANS_PAID
    [shown] = status(world.home)["decisions_required"]
    assert "one_run" not in shown and "one paid approval funds one run" in approval_covers(shown)


def test_the_console_and_the_phone_state_the_setting_only_once_it_is_signed(goal_world, tmp_path):
    from greg.console import Console, render_home, render_mission_control
    world = goal_world
    world.start()
    world.tick(3)

    def pages():
        console = Console(world.home)
        return [render_home(console).decode(), render_mission_control(console, "authority").decode()]
    assert not any("approval setting" in page for page in pages())
    world.submit(KIND, {"unpaid_approve": "each_run"})
    world.tick()
    home, authority = pages()
    for page in (home, authority):
        assert "every later run asks you again" in page
    assert "one run of it (your approval setting: every later run is asked again)" in home      # beside the ask
    if shutil.which("node") is None or _node_major() < 20:
        pytest.skip("needs node >= 20")
    [ask] = status(world.home)["decisions_required"]
    script = tmp_path / "terms.mjs"
    script.write_text(f"import {{ askTerms }} from {json.dumps((ROOT / 'greg/phone/core.js').as_uri())};\n"
                      f"console.log(JSON.stringify(askTerms(JSON.parse({json.dumps(json.dumps(ask))}))));\n")
    out = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert approval_covers(ask) in json.loads(out.stdout)        # word for word the console's sentence


def test_the_cli_signs_and_shows_the_setting(world):
    from greg import cli

    def run(*argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            assert cli.main(["--home", str(world.home), "approvals", *argv]) == 0
        return out.getvalue()
    key = ["--key", str(world.tmp / "founder.pem"), "--no-passphrase"]
    shown = json.loads(run("show"))
    assert shown["unpaid_approve"] == "standing" and shown["signed"] is False
    run("each-run", *key)
    with Body(world.home) as body:
        assert [c["status"] for c in body.tick()["commands"]] == ["APPLIED"]
    shown = json.loads(run("show"))
    assert shown["unpaid_approve"] == "each_run" and shown["signed"] is True
