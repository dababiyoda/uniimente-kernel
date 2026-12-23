"""greg/black_start.py in-process (acceptance H.G13). The real-process scenario is
tests/integration/test_greg_recovery_scenarios_process.py::test_black_start_environment."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace

import pytest

from greg import black_start
from greg.body import Body
from greg.founder import generate_founder_key, stamp
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace, write_strategy


def test_a_checkout_whose_constitution_is_not_the_ratified_one_escalates(tmp_path, monkeypatch):
    """The ledger and body.json agree with each other, but the constitution this checkout compiles is another one:
    stage 2's constitution_hash_matches_ratified_version fails, so the outcome is to escalate, exit 3."""
    home, *_ = make_body(tmp_path)
    import compiler.ucl_compiler as ucl
    monkeypatch.setattr(ucl, "compile_constitution",
                        lambda root: SimpleNamespace(constitution_hash="sha256:" + "1" * 64))
    report = black_start.assess(home)
    assert report["integrity"]["chain_verified"] and not report["integrity"]["constitution_matches"]
    assert report["outcome"] == black_start.ESCALATE and black_start.exit_code(report) == 3
    assert "constitution this checkout compiles" in black_start.notification(report)["text"]


def test_a_body_that_never_ran_is_shown_down_with_nothing_to_revoke(tmp_path):
    home, *_ = make_body(tmp_path)
    report = black_start.assess(home)
    assert report["outcome"] == "shown_down" and black_start.exit_code(report) == 0
    assert report["shutdown"]["why"] == "the body never ran a main loop"
    assert report["credentials"]["device_delegations"] == [] and report["credentials"]["nodes"] == []
    assert len(report["credentials"]["founder_keys"]) == 1


def test_an_expired_delegation_is_still_listed_for_revocation(tmp_path):
    """Expiry is enforced at verification, on a clock a recovered copy may not trust: the core lists it anyway."""
    now = datetime.now(timezone.utc)
    home, key, body_id, _ = make_body(tmp_path)
    phone = generate_founder_key(tmp_path / "phone.pem", None)
    with Body(home) as body:
        body.apply(signed(key, body_id, "DEVICE_ENROLL", {"public_key": phone, "label": "old phone",
                                                          "kinds": ["DECISION"],
                                                          "expires_at": stamp(now + timedelta(days=1))}))
    listed = black_start.assess(home, now=now + timedelta(days=60))["credentials"]["device_delegations"]
    assert [d["label"] for d in listed] == ["old phone"]


def test_not_a_body_home_is_refused(tmp_path):
    with pytest.raises(black_start.BlackStartError, match="not a body home"):
        black_start.assess(tmp_path)


def test_the_notification_never_lands_in_the_home(tmp_path):
    home, *_ = make_body(tmp_path)
    report = black_start.assess(home)
    for inside in (home / "n.json", home / "inbox" / "n.json"):
        with pytest.raises(black_start.BlackStartError, match="outside the assessed home"):
            black_start.write_notification(report, inside)
    written = black_start.write_notification(report, tmp_path / "n.json")
    assert json.loads(written.read_text())["reality_status"] == black_start.NOT_SENT
    with pytest.raises(FileExistsError):
        black_start.write_notification(report, written)


# -- obligations (directive S47.A4) ------------------------------------------------------------------------------------

class Died(BaseException):
    """The process ends here: nothing after it is recorded."""


def owing_home(tmp_path, adapter=None):
    """One mission registered, with ``adapter`` (or nothing) in place of its one write."""
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", mission(
        "m:owed", checks=[note_check("c", workspace(home, "m:owed") / "c.txt", "ok")],
        strategies=[write_strategy("w", "c.txt", "ok", ["c"])], capabilities=["fs.read", "fs.write"])))
    return home, key, body_id


def ticked(home, clock, ticks=3, write=None):
    with Body(home, clock=clock) as body:
        if write is not None:
            body.registry.adapters["fs.write"] = write
        for _ in range(ticks):
            body.tick()
            clock.advance(1)


def files(home):
    return {str(p.relative_to(home)): p.read_bytes() for p in sorted(home.rglob("*"))
            if p.is_file() and not p.name.endswith(".lock")}


def test_nothing_is_owed_once_the_mission_is_achieved(tmp_path):
    home, *_ = owing_home(tmp_path)
    ticked(home, Clock())
    owed = black_start.assess(home)["obligations"]
    assert owed == {"settled_here": "none", "missions": [], "dispatches_of_unknown_outcome": [],
                    "compensations_owed": [], "founder_asks": []}


def test_an_uncertain_dispatch_is_listed_with_its_mission_and_the_ask_that_settles_it(tmp_path):
    def explode(params, ctx):
        raise RuntimeError("the line dropped after the write was sent")
    home, *_ = owing_home(tmp_path)
    ticked(home, Clock(), write=explode)
    before = files(home)
    report = black_start.assess(home)
    owed = report["obligations"]
    assert [(m["mission_id"], m["status"]) for m in owed["missions"]] == [("m:owed", "ACTIVE")]
    [dispatch] = owed["dispatches_of_unknown_outcome"]
    assert (dispatch["mission_id"], dispatch["action_id"], dispatch["attempt"]) == ("m:owed", "w", 0)
    assert dispatch["why"] == "recorded UNCERTAIN"
    assert [(a["kind"], a["mission_id"]) for a in owed["founder_asks"]] == [("RECONCILIATION", "m:owed")]
    text = black_start.notification(report)["text"]
    assert "1 mission(s) not ended, 1 dispatch(es) of unknown outcome" in text and "Nothing was settled" in text
    assert files(home) == before                       # the inventory wrote nothing and settled nothing


def test_a_dispatch_the_body_died_inside_is_listed_though_no_outcome_was_recorded(tmp_path):
    def die(params, ctx):
        raise Died
    home, *_ = owing_home(tmp_path)
    with pytest.raises(Died):
        ticked(home, Clock(), write=die)
    [dispatch] = black_start.assess(home)["obligations"]["dispatches_of_unknown_outcome"]
    assert (dispatch["action_id"], dispatch["why"]) == ("w", "dispatch announced, no outcome recorded")


@pytest.mark.parametrize("status, still_owed", [(None, True), ("REFUSED", True), ("UNCERTAIN", True), ("DONE", False),
                                                ("FOUNDER_DECIDED", False), ("DECLINED", False)])
def test_a_compensation_is_owed_until_it_is_settled(tmp_path, status, still_owed):
    """Crafted rows: a compensation that ran and did not complete is still owed."""
    home, *_ = owing_home(tmp_path)
    ticked(home, Clock())
    row = {"mission_id": "m:owed", "action_id": "w"}
    with Body(home) as body:
        body.journal.record("mission.compensation_required", {**row, "consequence_class": "internal_write",
                                                              "reason": "no compensation declared"})
        if status:
            body.journal.record("mission.compensated", {**row, "status": status, "receipt": None, "reasons": []})
    owed = black_start.assess(home)["obligations"]["compensations_owed"]
    assert [o["action_id"] for o in owed] == (["w"] if still_owed else [])


def test_history_that_does_not_verify_yields_no_inventory(tmp_path):
    home, *_ = owing_home(tmp_path)
    ticked(home, Clock())
    ledger = home / "ledger.jsonl"
    ledger.write_text(ledger.read_text().replace("m:owed", "m:gone", 1))
    report = black_start.assess(home)
    assert report["outcome"] == black_start.ESCALATE and report["obligations"] is None
    assert "Still owed" not in black_start.notification(report)["text"]
