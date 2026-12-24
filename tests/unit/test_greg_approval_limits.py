"""One approval covers repeats only within its limits (INTENT-20261223-REPEAT-APPROVAL-LIMITS).

Real bodies in a temporary home, a real (test) founder key, signed MISSION and DECISION commands, the real mission
engine, AuthorityOffice and Gate. A mission holds one file at "ok" for good; the test damages the file and the mission
repairs it under the founder's approval. The excluded kinds run the same file writer, declared as a capability of that
kind, so the rule is tested through the Gate without contacting or paying anyone. The test key is not Alfonso's.
"""
from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from greg import approval_limits as limits
from greg.body import Body
from greg.capabilities import BUILTINS, CapabilityError
from tests.greg_fixtures import Clock, drop, horizon, make_body, mission, note_check, signed, workspace, write_strategy

MID = "m:limits"


class World:
    """One standing mission; every ``fs.write`` it wants is outside its cone, so it needs an approval."""

    def __init__(self, tmp_path, *, read_in_cone=True):
        self.home, self.key, self.body_id, _ = make_body(tmp_path)
        self.ws, self.clock, self.n = workspace(self.home, MID), Clock(), 0
        spec = mission(
            MID, checks=[note_check("c", self.ws / "c.txt", "ok")],
            strategies=[write_strategy("w", "c.txt", "ok", ["c"])],
            capabilities=["fs.read"] if read_in_cone else ["fs.list"],
            closure={"kind": "infinite", "cadence_seconds": 60})
        spec["light_cone"]["horizon"] = horizon(90)
        self.submit("MISSION", spec)
        self.turns()

    def submit(self, kind, body, *, at=None):
        self.n += 1
        drop(self.home, signed(self.key, self.body_id, kind, body, now=at or self.clock.now), f"{self.n:03}.json")

    def turns(self, count=6):
        """The engine's own turns (no separate appraisal), in a body started afresh: every call is also a restart."""
        with Body(self.home, clock=self.clock) as body:
            body.ingest_inbox()
            for _ in range(count):
                body.engine.tick(self.clock())
                self.clock.advance(1)

    def approve(self, *, at=None):
        [ask] = self.open()
        self.submit("DECISION", {"request_id": ask["request_id"], "answer": "approve", "reason": "test"}, at=at)
        self.turns()
        return ask["request_id"]

    def damage(self):
        self.ws.mkdir(parents=True, exist_ok=True)
        (self.ws / "c.txt").write_text("damaged")
        self.clock.advance(61)
        self.turns()

    def open(self):
        with Body(self.home, clock=self.clock) as body:
            return body.engine.book.open_requests()

    def events(self, kind):
        with Body(self.home, clock=self.clock) as body:
            return [e.payload for e in body.journal.replay(kind)]

    def runs(self):
        return len([a for a in self.events("mission.action") if a["status"] == "DONE"])

    def ended(self, rid):
        return [w["limit"] for w in self.events("decision.withdrawn") if w["request_id"] == rid and w.get("limit")]


def declare(monkeypatch, **changes):
    """The file writer, declared as a capability of another kind."""
    manifest, *rest = BUILTINS["fs.write"]
    monkeypatch.setitem(BUILTINS, "fs.write", (dataclasses.replace(manifest, **changes), *rest))


# -- what repeats: read-only or reversible local work, within three limits ------------------------------------------

def test_a_reversible_local_action_repeats_without_a_new_ask(tmp_path):
    w = World(tmp_path)
    [ask] = w.open()
    assert ask["authority_requested"]["approval_lasts"] == limits.REPEATS
    assert "7 days" in limits.REPEATS and "20 runs" in limits.REPEATS and "first failed run" in limits.REPEATS
    w.approve()
    w.damage()
    w.damage()
    assert w.runs() == 3 and w.open() == [] and (w.ws / "c.txt").read_text() == "ok"


def test_an_approval_ends_after_its_twentieth_run(tmp_path):
    w = World(tmp_path)
    first = w.approve()
    for _ in range(19):
        w.damage()
    assert w.runs() == 20 and (w.ws / "c.txt").read_text() == "ok"      # the twentieth run is covered
    w.damage()
    assert w.runs() == 20 and (w.ws / "c.txt").read_text() == "damaged"  # the twenty-first is not
    [ask] = w.open()
    assert ask["kind"] == "APPROVAL" and ask["request_id"] != first and "20 runs" in w.ended(first)[0]
    w.approve()                                                          # a new approval counts from its own start
    w.damage()
    assert w.runs() == 22 and w.open() == []


def test_an_approval_ends_seven_days_after_it_was_signed(tmp_path):
    w = World(tmp_path)
    signed_at = w.clock.now
    first = w.approve()
    w.clock.now = signed_at + limits.MAX_AGE - timedelta(seconds=120)
    w.damage()
    assert w.runs() == 2 and w.open() == []
    w.clock.now = signed_at + limits.MAX_AGE - timedelta(seconds=61)     # the next look is exactly 7 days on
    w.damage()
    assert w.runs() == 2 and [a["request_id"] == first for a in w.open()] == [False] and "7 days" in w.ended(first)[0]


def test_the_seven_days_run_from_the_signature_not_from_when_the_body_read_it(tmp_path):
    w = World(tmp_path)
    signed_at = w.clock.now
    w.clock.advance(3000)                    # the command waited in the inbox, inside its own validity
    first = w.approve(at=signed_at)
    assert w.runs() == 1
    w.clock.now = signed_at + limits.MAX_AGE - timedelta(seconds=61)
    w.damage()
    assert w.runs() == 1 and w.ended(first)


def test_the_first_failed_run_ends_an_approval(tmp_path, monkeypatch):
    w = World(tmp_path)
    first = w.approve()
    manifest, write, *rest = BUILTINS["fs.write"]
    calls = []

    def fails(params, ctx):
        calls.append(1)
        raise CapabilityError("the disk was busy", failure_class="transient")   # an outage: retried on its own before
    monkeypatch.setitem(BUILTINS, "fs.write", (manifest, fails, *rest))
    w.damage()
    assert len(calls) == 1 and "did not succeed (REFUSED)" in w.ended(first)[0]
    monkeypatch.setitem(BUILTINS, "fs.write", (manifest, write, *rest))
    w.clock.advance(7200)
    w.turns()
    assert w.runs() == 1 and [a["kind"] for a in w.open()] == ["APPROVAL"]      # the retry waits for a new approval
    w.approve()
    assert w.runs() == 2 and (w.ws / "c.txt").read_text() == "ok"


def test_a_refusal_before_anything_ran_is_not_a_failed_run(tmp_path):
    runs = [{"status": "DONE"}]
    assert limits.ended(repeatable=True, runs=runs, signed_at=Clock().now, now=Clock().now) is None

    class Row:
        def __init__(self, i, **p):
            self.event_id, self.payload = i, {"mission_id": MID, "scope_digest": "s",
                                                 "action_id": "w", "attempt": i, **p}

    class Journal:
        def replay(self, kind):
            return [Row(1, status="REFUSED", receipt=None), Row(2, status="UNAVAILABLE", receipt=None),
                    Row(3, status="REFUSED", receipt="r"), Row(4, status="UNCERTAIN", receipt=None),
                    Row(5, status="DONE", receipt="r", scope_digest="another")] if kind == "mission.action" else []
    at = {i: i for i in range(6)}
    assert [r["at"] for r in limits._runs(Journal(), MID, "s", 0, at, retry_safe=True)] == [3, 4]
    assert [r["at"] for r in limits._runs(Journal(), MID, "s", 3, at, retry_safe=True)] == [4]
    assert [r["at"] for r in limits._runs(Journal(), MID, "s", 0, at)] == [3]       # unknown: the founder is asked


@pytest.mark.parametrize("answer, runs", [("reconcile_not_executed", 1), ("reconcile_executed", 1)])
def test_an_interrupted_run_counts_as_what_the_founder_says_it_was(tmp_path, monkeypatch, answer, runs):
    """The body dies inside an outside act. "It did not run" leaves the approval unused, so it runs once; "it ran"
    uses the approval up, so it does not run again."""
    declare(monkeypatch, consequence_class="external_contact")
    w = World(tmp_path)
    [ask] = w.open()
    w.submit("DECISION", {"request_id": ask["request_id"], "answer": "approve", "reason": "test"})
    manifest, write, *rest = BUILTINS["fs.write"]
    calls = []

    def dies(params, ctx):
        raise KeyboardInterrupt("the body died inside the act")
    monkeypatch.setitem(BUILTINS, "fs.write", (manifest, dies, *rest))
    with pytest.raises(KeyboardInterrupt):
        w.turns()

    def counted(params, ctx):
        calls.append(1)
        return write(params, ctx)
    monkeypatch.setitem(BUILTINS, "fs.write", (manifest, counted, *rest))
    w.turns()
    [question] = w.open()
    assert question["kind"] == "RECONCILIATION" and calls == [] and w.ended(ask["request_id"]) == []
    w.submit("DECISION", {"request_id": question["request_id"], "answer": answer, "reason": "test"})
    w.turns()
    assert w.runs() == runs and len(calls) == (1 if answer == "reconcile_not_executed" else 0)
    w.damage()
    assert len(calls) == (1 if answer == "reconcile_not_executed" else 0) and w.ended(ask["request_id"])


# -- everything else: one approval, one run -------------------------------------------------------------------------

@pytest.mark.parametrize("kind", [
    {"consequence_class": "external_contact"},                       # publishing and messages
    {"consequence_class": "financial"},                              # money, even where the price is zero
    {"consequence_class": "irreversible"},
    {"credentials": ("a_token",)},                                   # a local write that is handed a credential
    {"network": "egress-allowlist", "egress_allowlist": ("example.org",)},   # a "local" write that can send
], ids=["external_contact", "financial", "irreversible", "credentials", "network"])
def test_an_excluded_kind_runs_once_per_approval(tmp_path, monkeypatch, kind):
    declare(monkeypatch, **kind)
    w = World(tmp_path)
    assert w.open()[0]["authority_requested"]["approval_lasts"] == limits.ONE_RUN
    first = w.approve()
    assert w.runs() == 1
    w.damage()
    assert w.runs() == 1, "the action ran again under an approval that covered one run"
    [ask] = w.open()
    assert ask["request_id"] != first and "one run" in w.ended(first)[0]
    w.approve()
    assert w.runs() == 2


def test_only_reviewed_local_writes_and_free_reads_without_credentials_repeat():
    repeat = {cid for cid, (m, *_) in BUILTINS.items() if limits.repeats(m, 0.0)}
    assert repeat >= limits.REVERSIBLE_LOCAL and limits.REVERSIBLE_LOCAL <= set(BUILTINS)
    assert limits.READS_WITH_STORED_TOKEN == {"brief.engineering", "github.pulls"} <= repeat      # a founder point
    for cid in repeat - limits.REVERSIBLE_LOCAL - limits.READS_WITH_STORED_TOKEN:
        assert BUILTINS[cid][0].consequence_class == "read_only" and not BUILTINS[cid][0].credentials, cid
    for cid in ("daleobanks.publish", "mcp.act", "market.settle", "linux.keyboard", "linux.pointer", "mac.notify",
                "worker.commission", "browser.session", "foundry.apply", "body.backup"):
        assert cid not in repeat, cid
    assert not limits.repeats(None, 0.0) and not limits.repeats(BUILTINS["fs.write"][0], 0.01)


def test_an_unused_one_run_approval_still_funds_its_run_after_a_restart(tmp_path, monkeypatch):
    declare(monkeypatch, consequence_class="external_contact")
    w = World(tmp_path)
    [ask] = w.open()
    w.submit("DECISION", {"request_id": ask["request_id"], "answer": "approve", "reason": "test"})
    with Body(w.home, clock=w.clock) as body:
        body.ingest_inbox()                  # the body stops between reading the answer and running the action
    w.turns()
    assert w.runs() == 1


# -- observations approved outside the cone -------------------------------------------------------------------------

def test_an_approved_observation_ends_after_twenty_looks(tmp_path):
    w = World(tmp_path, read_in_cone=False)
    [ask] = w.open()
    assert ask["kind"] == "SENSOR_SCOPE" and ask["authority_requested"]["approval_lasts"] == limits.REPEATS
    (w.ws / "c.txt").parent.mkdir(parents=True, exist_ok=True)
    (w.ws / "c.txt").write_text("ok")
    first = w.approve()
    for _ in range(25):
        w.clock.advance(61)
        w.turns(2)
    looked = [o for o in w.events("mission.observed") if o.get("approved_scope")]
    assert len(looked) == 20 and "20 runs" in w.ended(first)[0]
    assert [(a["kind"], a["request_id"] != first) for a in w.open()] == [("SENSOR_SCOPE", True)]


def test_the_withdrawal_only_narrows(tmp_path):
    """No limit ever adds a scope, and an open or rejected ask is never touched."""
    w = World(tmp_path)
    with Body(w.home, clock=w.clock) as body:
        body.engine.book.rebuild()
        assert limits.end_used(body.journal, body.engine.book, body.registry, MID,
                               w.clock.now + timedelta(days=30)) == []
    assert len(w.open()) == 1
    w.approve()
    with Body(w.home, clock=w.clock) as body:
        before = set(body.engine.book.missions[MID].approved_scopes)
        [rid] = limits.end_used(body.journal, body.engine.book, body.registry, MID, w.clock.now + timedelta(days=30))
        body.engine.book.rebuild()
        assert before and body.engine.book.missions[MID].approved_scopes == set()
        assert limits.end_used(body.journal, body.engine.book, body.registry, MID, w.clock.now) == []
