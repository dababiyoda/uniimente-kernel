"""S30.A3 in process: a report the body issued is closed by one founder-signed TRIBUNAL_REVIEWED of its exact digest."""
import json

import pytest

from greg import body as body_module, cli, tribunal
from greg.body import Body, Layout
from greg.founder import DEVICE_KINDS, FounderAuthError
from greg.tribunal import morning_report
from tests.greg_fixtures import (Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy)


@pytest.fixture
def world(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    clock = Clock()

    class W:
        def submit(self, kind, body, **kw):
            env = signed(key, body_id, kind, body, now=clock(), **kw)
            drop(home, env)
            return env

        def run(self, ticks=1):
            with Body(home, clock=clock) as body:
                out = [body.tick() for _ in range(ticks) if clock.advance(1) is None]
            return out

        def issue(self):
            request = body_module.request_report(home)
            self.run()
            return body_module.issued_report(home, request, wait_seconds=0)

        def events(self, prefix):
            with Body(home) as body:
                return [e.payload for e in body.journal.replay(prefix)]

        def report(self):
            with Body(home) as body:
                return morning_report(body.journal, body.engine)
    w = W()
    w.home, w.key, w.body_id, w.clock = home, key, body_id, clock
    note = workspace(home, "m:night") / "n.txt"
    w.submit("MISSION", mission("m:night", checks=[note_check("n", note, "hi")],
                                strategies=[write_strategy("w", "n.txt", "hi", ["n"])],
                                capabilities=["fs.read", "fs.write"]))
    w.run(ticks=4)
    return w


def rejected(w):
    return [r["reason"] for r in w.events("command.rejected")]


def test_a_signed_review_of_the_issued_digest_closes_the_cycle_and_grants_nothing(world):
    report = world.issue()
    digest = report["report_digest"]
    assert report["metrics"]["actions_done"] == 1 and world.report()["review_cycle"] == {
        "last_review": None, "awaiting_review": [digest]}
    before = {k: len(world.events(k)) for k in ("authority.", "capability.", "decision.", "critique.", "mission.action")}
    env = world.submit("TRIBUNAL_REVIEWED", {"report_digest": digest})
    [result] = world.run()
    assert result["commands"][0]["status"] == "APPLIED"
    [closed] = world.events("tribunal.reported")
    [issued] = world.events("tribunal.issued")
    assert (closed["report_digest"], closed["through_event"], closed["signer"], closed["authority_changed"]) \
        == (digest, issued["through_event"], "founder", False)
    assert closed["at"] == issued["at"] and world.events("command.accepted")[-1]["envelope"] == env
    after = world.report()
    assert after["metrics"]["actions_done"] == 0 and after["window"]["after_event"] == issued["through_event"]
    assert after["review_cycle"]["last_review"]["signed"] and after["review_cycle"]["awaiting_review"] == []
    assert before == {k: len(world.events(k)) for k in before}


def test_wrong_unknown_and_malformed_digests_are_refused(world):
    digest = world.issue()["report_digest"]
    for body in ({"report_digest": digest[:-1] + ("0" if digest[-1] != "0" else "1")},
                 {"report_digest": world.report()["report_digest"]},       # read, never issued
                 {"report_digest": digest, "accept": True}, {}, {"report_digest": 7}):
        world.submit("TRIBUNAL_REVIEWED", body)
    world.run()
    assert len(rejected(world)) == 5 and all("ReviewError" in r for r in rejected(world))
    assert not world.events("tribunal.reported")


def test_an_unsigned_or_tampered_review_is_refused(world):
    digest = world.issue()["report_digest"]
    env = signed(world.key, world.body_id, "TRIBUNAL_REVIEWED", {"report_digest": "sha256:" + "0" * 64},
                 now=world.clock())
    drop(world.home, {**env, "body": {"report_digest": digest}}, "tampered.json")
    drop(world.home, {k: v for k, v in env.items() if k != "signature"}, "unsigned.json")
    world.run()
    assert len(rejected(world)) == 2 and all("FounderAuthError" in r for r in rejected(world))
    assert not world.events("tribunal.reported")


def test_a_replayed_review_does_nothing_and_a_second_one_is_refused(world):
    digest = world.issue()["report_digest"]
    env = world.submit("TRIBUNAL_REVIEWED", {"report_digest": digest})
    world.run()
    drop(world.home, env, "again.json")
    [result] = world.run()
    assert result["commands"][0]["status"] == "ALREADY_APPLIED"
    drop(world.home, signed(world.key, world.body_id, "TRIBUNAL_REVIEWED", {"report_digest": digest},
                            now=world.clock(), nonce=env["nonce"], ), "nonce.json")
    world.submit("TRIBUNAL_REVIEWED", {"report_digest": digest})
    world.run()
    assert sorted(r.split(":")[0] for r in rejected(world)) == ["FounderAuthError", "ReviewError"]
    assert len(world.events("tribunal.reported")) == 1


def test_reviewing_an_older_report_cannot_move_the_window_back(world):
    older, newer = world.issue()["report_digest"], world.issue()["report_digest"]
    world.submit("TRIBUNAL_REVIEWED", {"report_digest": newer})
    world.run()
    world.submit("TRIBUNAL_REVIEWED", {"report_digest": older})
    world.run()
    assert "window back" in rejected(world)[0]
    assert [r["report_digest"] for r in world.events("tribunal.reported")] == [newer]


def test_a_stop_between_the_review_and_its_acceptance_finishes_on_replay(world):
    digest = world.issue()["report_digest"]
    with Body(world.home, clock=world.clock) as body:
        first = tribunal.review(body.journal, {"report_digest": digest}, "sha256:" + "a" * 64, signer="founder",
                       now=world.clock())
        world.clock.advance(5)
        assert tribunal.review(body.journal, {"report_digest": digest}, "sha256:" + "a" * 64, signer="founder",
                      now=world.clock()) == first
    assert len(world.events("tribunal.reported")) == 1


def test_a_device_key_cannot_sign_a_review(world):
    """Whether a phone may close the cycle is the founder's decision; until then only the founder key does."""
    assert "TRIBUNAL_REVIEWED" not in DEVICE_KINDS
    from greg.founder import generate_founder_key, load_founder_key
    public = generate_founder_key(world.home.parent / "phone.pem", None)
    phone = load_founder_key(world.home.parent / "phone.pem", None)
    from datetime import timedelta
    from greg.journal import iso
    world.submit("DEVICE_ENROLL", {"public_key": public, "label": "phone", "kinds": ["CRITIQUE"],
                                   "expires_at": iso(world.clock() + timedelta(days=1))})
    digest = world.issue()["report_digest"]
    with Body(world.home, clock=world.clock) as body, pytest.raises(FounderAuthError, match="founder key required"):
        body.apply(signed(phone, world.body_id, "TRIBUNAL_REVIEWED", {"report_digest": digest}, now=world.clock()))


def test_a_paused_body_still_issues_and_reviews_but_steps_no_mission(world):
    world.submit("BODY_PAUSE", {})
    world.run()
    actions = len(world.events("mission.action"))
    digest = world.issue()["report_digest"]
    world.submit("TRIBUNAL_REVIEWED", {"report_digest": digest})
    [result] = world.run()
    assert result["paused"] and world.events("tribunal.reported")[0]["report_digest"] == digest
    assert len(world.events("mission.action")) == actions


def test_requests_hold_no_content_and_one_report_answers_all_waiting(world):
    first, second = body_module.request_report(world.home), body_module.request_report(world.home)
    folder = Layout(world.home).tribunal
    (folder / "not hex; rm -rf.request").write_text('{"kind": "BODY_STOP"}')
    world.run()
    [issued] = world.events("tribunal.issued")
    assert issued["requests"] == sorted([first, second]) and not list(folder.glob("*.request"))
    assert json.loads((folder / issued["file"]).read_text())["report_digest"] == issued["report_digest"]
    world.run(ticks=2)
    assert len(world.events("tribunal.issued")) == 1


def test_issue_without_a_running_body_withdraws_the_request_and_says_so(world, capsys):
    assert cli.main(["--home", str(world.home), "morning", "--issue", "--wait-seconds", "0"]) == 2
    assert "not running" in capsys.readouterr().err and not list(Layout(world.home).tribunal.glob("*.request"))
    assert cli.main(["--home", str(world.home), "morning", "--issue", "--mark-reviewed"]) == 2
