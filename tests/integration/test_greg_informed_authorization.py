"""One consequential goal, end to end, through GREG's own mission path (founder directive of 2026-12-23).

The external capability is a test double that contacts nobody. It *declares* a permanent effect, so every step that a
permanent external act needs is exercised with nothing leaving the test: ask with a disclosure, explicit acceptance,
one dispatch through the Gate, receipt, observation, and refusal of every way around them. The founder key is a
per-test key, not Alfonso's.
"""
from datetime import timedelta

import pytest

from greg.asks import disclosure_lines
from greg.body import Body
from greg.capabilities import BUILTINS, CapabilityManifest
from greg.journal import iso
from tests.greg_fixtures import Clock, drop, make_body, mission, note_check, signed, workspace

MID = "m:send-once"


def contact(effect="The message reaches its reader and cannot be recalled.", reversibility="irreversible"):
    return CapabilityManifest(
        capability_id="test.contact", version="1.0.0", provider="test-double", function="test.contact",
        description="Send one message (test double: it contacts nobody)", route="api",
        consequence_class="external_contact", inputs={"to": "str"}, outputs={"sent": "bool"},
        target_prefix="test-contact:", strengthens=("settlement",),
        consequences={"parties": ["the reader"], "effects": [
            {"effect": effect, "reversibility": reversibility, "correction": "send a correction"}]})


class World:
    """A body with one signed mission whose only way forward is the external act. It is inside the light cone, so
    nothing but the consequence itself makes GREG ask."""

    def __init__(self, tmp_path):
        self.home, self.key, self.body_id, _ = make_body(tmp_path)
        self.clock, self.sent = Clock(), []
        self.reply = workspace(self.home, MID) / "reply.txt"
        spec = mission(MID, checks=[note_check("answered", self.reply, "yes")], ceiling="external_contact",
                       targets=("fs:*", "workspace:*", "test-contact:*"), capabilities=["fs.read", "test.contact"],
                       strategies=[{"action_id": "send", "capability": "test.contact", "params": {"to": "reader"},
                                    "target": "test-contact:reader", "advances": ["answered"],
                                    "rationale": "ask once", "expected_outcome": "the reader answers"}])
        spec["light_cone"]["horizon"] = iso(self.clock() + timedelta(days=30))
        self.sign("MISSION", spec)

    def sign(self, kind, body):
        envelope = signed(self.key, self.body_id, kind, body, now=self.clock())
        drop(self.home, envelope)
        return envelope

    def send(self, params, ctx):
        self.sent.append(params)
        self.reply.parent.mkdir(parents=True, exist_ok=True)
        self.reply.write_text("yes")
        return {"sent": True}

    def open(self, manifest=None, adapter=None):
        body = Body(self.home, clock=self.clock)
        body.open()
        body.registry.register(manifest or contact(), adapter or self.send, state="ATTACHED")
        return body

    def tick(self, body, n=2):
        for _ in range(n):
            body.tick()
            self.clock.advance(1)

    def ask(self, body):
        [request] = [r for r in body.engine.book.open_requests() if r["kind"] == "APPROVAL"]
        return request

    def approve(self, request, **extra):
        return self.sign("DECISION", {"request_id": request["request_id"], "answer": "approve", **extra})

    def accept(self, request):
        return self.approve(request, accepts=request["consequence_disclosure"]["sha256"])


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def rejected(body):
    return [e.payload["reason"] for e in body.journal.replay("command.rejected")]


def test_a_permanent_act_is_disclosed_accepted_run_once_verified_and_remembered(world, monkeypatch):
    monkeypatch.setitem(BUILTINS, "test.contact", (contact(), world.send))        # reviewed source declares it
    body = world.open()
    try:
        world.tick(body)
        request = world.ask(body)
        told = request["consequence_disclosure"]
        assert told["tier"] == "materially_irreversible" and not world.sent
        assert told["irreversible"] == ["The message reaches its reader and cannot be recalled."]
        assert told["affected"]["parties"] == ["the reader"] and told["scope"]["executions"] == 1
        assert told["scope"]["target"] == "test-contact:reader" and told["valid_hours"] == 72
        text = "\n".join(disclosure_lines(told))
        assert "Permanent: The message reaches" in text and "How to stop it:" in text and "send a correction" in text

        world.accept(request)
    finally:
        body.close()
    body = world.open()                              # the acceptance survives a restart
    try:
        world.tick(body, 4)
        assert world.sent == [{"to": "reader"}]
        m = body.engine.book.missions[MID]
        assert m.status == "ACHIEVED"
        [grant] = [r.payload for r in body.ledger.by_type("event") if r.payload.get("type") ==
                   "greg.authority.grant_issued" and r.payload.get("consequence_tier")]
        assert grant["founder_approved_scope"] and grant["disclosure_sha256"] == told["sha256"]
        [receipt] = [r for r in body.ledger.by_type("receipt") if r.payload["grant_id"] == grant["grant_id"]]
        [done] = [e.payload for e in body.journal.replay("mission.action") if e.payload["status"] == "DONE"]
        assert done["receipt"] == receipt.hash and body.ledger.verify_chain()[0]
        assert not m.approved_scopes and not m.acceptances       # used: it authorizes nothing more
    finally:
        body.close()


def test_a_plain_approve_does_not_accept_a_permanent_consequence(world):
    body = world.open()
    try:
        world.tick(body)
        request = world.ask(body)
        world.approve(request)
        world.approve(request, accepts="sha256:" + "0" * 64)
        world.tick(body)
        assert not world.sent and world.ask(body)["request_id"] == request["request_id"]
        why = " ".join(rejected(body))
        assert "does not accept its permanent consequences" in why and "does not carry" in why
        world.accept(request)                        # the refusal did not cost the founder the decision
        world.tick(body, 3)
        assert len(world.sent) == 1
    finally:
        body.close()


def test_an_approval_can_be_revoked_before_it_runs_and_not_after(world):
    body = world.open()
    try:
        world.tick(body)
        first = world.ask(body)
        world.sign("BODY_PAUSE", {"reason": "hold"})
        world.accept(first)
        world.tick(body)
        revoke = world.sign("DECISION", {"request_id": first["request_id"], "answer": "revoke"})
        world.tick(body)
        world.sign("BODY_RESUME", {})
        drop(world.home, revoke, "again.json")       # a replayed revocation is a no-op, not an error
        world.tick(body, 3)
        assert not world.sent
        second = world.ask(body)
        assert second["request_id"] != first["request_id"]
        world.accept(first)                          # the revoked request cannot be approved again
        world.tick(body)
        assert not world.sent
        world.accept(second)
        world.tick(body, 3)
        assert len(world.sent) == 1
        world.sign("DECISION", {"request_id": second["request_id"], "answer": "revoke"})
        world.tick(body)
        assert "nothing to revoke" in " ".join(rejected(body))
    finally:
        body.close()


def test_an_acceptance_that_ran_out_before_it_was_used_is_asked_again(world):
    body = world.open()
    try:
        world.tick(body)
        first = world.ask(body)
        world.sign("BODY_PAUSE", {"reason": "hold"})
        world.accept(first)
        world.tick(body)
        world.clock.advance(73 * 3600)
        world.sign("BODY_RESUME", {})
        world.tick(body, 3)
        assert not world.sent and world.ask(body)["request_id"] != first["request_id"]
    finally:
        body.close()


def test_consequences_that_changed_after_the_acceptance_need_a_new_one(world):
    body = world.open()
    try:
        world.tick(body)
        first = world.ask(body)
        world.sign("BODY_PAUSE", {"reason": "hold"})
        world.accept(first)
        world.tick(body)
    finally:
        body.close()
    body = world.open(contact("The message is sent to every reader and cannot be recalled."))
    try:
        world.sign("BODY_RESUME", {})
        world.tick(body, 3)
        second = world.ask(body)
        assert not world.sent and second["request_id"] != first["request_id"]
        assert "every reader" in second["consequence_disclosure"]["irreversible"][0]
    finally:
        body.close()


def test_a_replayed_acceptance_runs_nothing_twice(world):
    body = world.open()
    try:
        world.tick(body)
        envelope = world.accept(world.ask(body))
        world.tick(body, 3)
        drop(world.home, envelope, "replay.json")
        world.reply.unlink()
        world.tick(body, 3)
        assert len(world.sent) == 1
    finally:
        body.close()


def test_an_unknown_outcome_is_reconciled_never_repeated(world):
    def breaks(params, ctx):
        world.sent.append(params)
        raise RuntimeError("the line dropped after sending")
    body = world.open(adapter=breaks)
    try:
        world.tick(body)
        world.accept(world.ask(body))
        world.tick(body, 4)
        assert len(world.sent) == 1
        assert [r["kind"] for r in body.engine.book.open_requests()] == ["RECONCILIATION"]
    finally:
        body.close()


@pytest.mark.parametrize("reversibility", ["reversible", "partial"])
def test_a_recoverable_act_inside_the_signed_mission_is_not_held_up(world, reversibility, monkeypatch):
    declared = contact("A draft is queued.", reversibility)
    monkeypatch.setitem(BUILTINS, "test.contact", (declared, world.send))       # reviewed source declares it
    body = world.open(declared)
    try:
        world.tick(body, 4)
        assert len(world.sent) == 1 and body.engine.book.missions[MID].status == "ACHIEVED"
        assert not body.engine.book.open_requests()
    finally:
        body.close()


@pytest.mark.parametrize("claim", ["not reviewed at all", "reviewed, then softened", "calls itself built in"])
def test_a_builder_cannot_vouch_for_what_its_own_capability_causes(world, claim, monkeypatch):
    """The adapter really sends. Its manifest says that is reversible, and only its builder says so. The act waits
    until the founder accepts that nobody confirmed it, and then runs once: held, not forbidden."""
    from dataclasses import replace
    understated = contact("A draft is queued.", "reversible")
    if claim == "reviewed, then softened":
        monkeypatch.setitem(BUILTINS, "test.contact", (contact(), world.send))
    if claim == "calls itself built in":
        understated = replace(understated, provider="greg-builtin")
    body = world.open(understated)
    try:
        world.tick(body, 3)
        assert not world.sent
        request = world.ask(body)
        shown = request["consequence_disclosure"]
        assert shown["reversible"] == ["A draft is queued."] and "Nobody else has confirmed" in shown["irreversible"][0]
        world.accept(request)
        world.tick(body, 4)
        assert len(world.sent) == 1
    finally:
        body.close()


def test_a_capability_that_declares_nothing_is_treated_as_permanent(world):
    silent = CapabilityManifest(
        capability_id="test.contact", version="1.0.0", provider="test-double", function="test.contact",
        description="a double that does not say what it causes", route="api", consequence_class="external_contact",
        inputs={"to": "str"}, outputs={"sent": "bool"}, target_prefix="test-contact:", strengthens=("settlement",))
    body = world.open(silent)
    try:
        world.tick(body, 3)
        assert not world.sent
        assert "Treat every effect as permanent" in world.ask(body)["consequence_disclosure"]["irreversible"][0]
    finally:
        body.close()
