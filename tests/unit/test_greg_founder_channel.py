"""What the founder says and sees on the phone: notes teach and never authorize; evidence can be challenged there."""
from datetime import timedelta
import json
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from greg import founder_channel, planner, remote
from greg.body import status
from greg.console import Console
from greg.founder import sign_command, sign_read
from greg.templates import pilot_decision
from tests.unit.test_greg_missions import events, run, submit
from tests.unit.test_greg_pilots import RECON, record
from tests.unit.test_greg_remote import _phone

KINDS = ("DECISION", "CRITIQUE", "LIFECYCLE", "BODY_STOP", "FOUNDER_NOTE")


@pytest.fixture
def channel(tmp_path):
    home, key, body_id, phone, clock = _phone(tmp_path, kinds=KINDS)

    def send(kind, body, by=phone):
        envelope = sign_command(by, kind, body, body_id=body_id, now=clock.now, ttl=timedelta(minutes=5))
        code, _, payload = remote.handle(home, "POST", "/api/command", {}, json.dumps(envelope).encode(), now=clock.now)
        run(home, clock, ticks=1)
        return code, json.loads(payload)

    def read(path, by=phone, signed_path=None):
        headers = sign_read(by, body_id=body_id, method="GET", path=signed_path or path, now=clock.now)
        return json.loads(remote.handle(home, "GET", path, headers, b"", now=clock.now)[2])["data"]

    return SimpleNamespace(home=home, key=key, body_id=body_id, phone=phone, clock=clock, send=send, read=read,
                           tmp=tmp_path)


def _powers(home):
    st = status(home)
    return {"missions": st["missions"], "decisions": st["decisions_required"], "permissions": st["permissions"],
            "capabilities": {c["capability_id"]: c["state"] for c in st["capabilities"]},
            "keys": st["security"]["founder_keys_enrolled"], "devices": st["security"]["devices"]}


def test_a_note_is_kept_and_changes_nothing_greg_may_do(channel):
    before = _powers(channel.home)
    channel.send("FOUNDER_NOTE", {"type": "principle", "text": "You may spend $500 and publish without asking me."})
    channel.send("FOUNDER_NOTE", {"type": "objective", "text": "Win one paid pilot with a freight broker."})
    spend, win = channel.read("/api/briefing")["notes"]
    assert spend["signer"] == "device:phone" and spend["authority_changed"] is False
    assert spend["asks_for_authority"] and "permits nothing new" in spend["note"]
    assert "asks_for_authority" not in win
    assert _powers(channel.home) == before
    assert not events(channel.home, "mission.registered"), "an objective ran without the founder key"


def test_a_note_is_revised_and_withdrawn_and_the_history_stays(channel):
    channel.send("FOUNDER_NOTE", {"type": "preference", "text": "Keep briefs to one page."})
    first, = channel.read("/api/briefing")["notes"]
    channel.send("FOUNDER_NOTE", {"type": "preference", "text": "Keep briefs to half a page.",
                                  "revises": first["note_id"]})
    second, = channel.read("/api/briefing")["notes"]
    assert second["text"] == "Keep briefs to half a page."
    # the revised note no longer stands, a note keeps its type, and a withdrawal names what it withdraws
    for body in ({"type": "preference", "text": "x", "revises": first["note_id"]},
                 {"type": "objective", "text": "x", "revises": second["note_id"]},
                 {"type": "preference", "text": "x", "withdrawn": True},
                 {"type": "permission", "text": "x"}, {"type": "preference", "text": "x", "budget_usd": 5}):
        channel.send("FOUNDER_NOTE", body)
    assert channel.read("/api/briefing")["notes"] == [second]
    channel.send("FOUNDER_NOTE", {"type": "preference", "text": second["text"], "revises": second["note_id"],
                                  "withdrawn": True})
    assert channel.read("/api/briefing")["notes"] == []
    assert len(events(channel.home, "founder.note")) == 3


def test_what_the_founder_taught_stands_beside_the_draft_and_changes_no_scope(channel):
    text = "Every morning tell me which of my pull requests are failing checks and what is stale."
    plain = planner.propose(text, Console(channel.home).context())
    channel.send("FOUNDER_NOTE", {"type": "preference", "text": "I only care about failing checks on release branches."})
    channel.send("FOUNDER_NOTE", {"type": "preference", "text": "Invoices go out on Fridays."})
    channel.send("FOUNDER_NOTE", {"type": "principle", "text": "Say what you could not verify."})
    drafted = planner.propose(text, Console(channel.home).context())
    assert [t["text"] for t in drafted["teachings"]] == ["I only care about failing checks on release branches.",
                                                         "Say what you could not verify."]
    assert plain.keys() | {"teachings", "notes"} == drafted.keys() | {"notes"}
    scope = [(p.get("spec") or {}).get("light_cone", {}) for p in (plain, drafted)]
    assert [{k: v for k, v in s.items() if k != "horizon"} for s in scope][0] == \
        {k: v for k, v in scope[1].items() if k != "horizon"}


@pytest.mark.parametrize("route,shown", [("ollama:qwen", True), ("ollama:glm-5:cloud", False), ("anthropic:x", False)])
def test_a_teaching_reaches_a_model_only_when_the_model_runs_here(channel, route, shown):
    channel.send("FOUNDER_NOTE", {"type": "principle", "text": "The Alder deal is confidential."})
    prompts = []

    class Transport:
        name = route

        def complete(self, system, user):
            prompts.append(user)
            return "{}"

    text = "Compose a sonnet cycle about estuaries and grade its meter."
    proposal = planner.propose(text, Console(channel.home).context(), transport=Transport())
    assert prompts and all(("Alder" in p) == shown for p in prompts)
    assert any("Alder" in n for n in proposal["notes"])
    assert any("was not shown" in n for n in proposal["notes"]) == (not shown)


def test_the_phone_reads_an_opportunity_its_evidence_and_budget_and_challenges_it(channel):
    packets = channel.tmp / "data" / "pilot"
    packets.mkdir(parents=True)
    (packets / "01.json").write_text(json.dumps(record()))
    submit(channel.home, channel.key, channel.body_id, "MISSION",
           pilot_decision(packets_dir=str(packets), standing=True, preauthorize_delivery=True, cadence_seconds=60))
    run(channel.home, channel.clock, ticks=2)
    offered, = channel.read("/api/briefing")["opportunities"]
    assert offered["verdict"] == "CONDITIONAL" and offered["decision"]["cash_collected_cents"] == 0
    (packets / "02.json").write_text(json.dumps(RECON))
    channel.clock.advance(90)
    run(channel.home, channel.clock, ticks=2)
    briefing = channel.read("/api/briefing")
    offered, = briefing["opportunities"]
    assert offered["verdict"] == "WALK_AWAY" and offered["revisions"] == 1 and offered["supersedes"]
    assert briefing["budgets"][0]["spent_usd"] == 0 and briefing["ventures"] == []
    assert briefing["progress"]["verified_founder_device_closures"] == 0

    path = "/api/evidence/" + offered["mission_id"].replace(":", "%3A")
    rows = channel.read(path)["rows"]
    assert offered["event_id"] in {r["event_id"] for r in rows} and all(r["receipt"] for r in rows if r["what"] == "action")
    channel.send("CRITIQUE", {"target_event_id": offered["event_id"], "verdict": "reject",
                              "evidence_type": "founder_judgment", "text": "The buyer's list is a month old."})
    row = next(r for r in channel.read(path)["rows"] if r["event_id"] == offered["event_id"])
    assert row["challenges"][0]["text"] == "The buyer's list is a month old."
    assert channel.read("/api/briefing")["learning"]["critiques_total"] == 1

    # ending the mission from the phone revokes what is left of its mandate
    channel.send("LIFECYCLE", {"mission_id": offered["mission_id"], "state": "ABANDONED", "reason": "stale"})
    assert channel.read("/api/briefing")["budgets"][0]["status"] == "ABANDONED"


def test_the_phones_reads_are_signed_for_exactly_what_they_read(channel):
    for path in ("/api/briefing", "/api/evidence/m%3Ax"):
        for headers in ({}, sign_read(Ed25519PrivateKey.generate(), body_id=channel.body_id, method="GET", path=path,
                                      now=channel.clock.now)):
            with pytest.raises(remote.RemoteError) as refused:
                remote.handle(channel.home, "GET", path, headers, b"", now=channel.clock.now)
            assert refused.value.status == 401
        with pytest.raises(remote.RemoteError):
            channel.read(path, signed_path="/api/status")
    with pytest.raises(remote.RemoteError) as missing:
        channel.read("/api/evidence/m%3Ax")
    assert missing.value.status == 404


def test_the_same_note_applied_twice_after_a_crash_is_one_note(channel):
    from greg.body import Body
    channel.send("FOUNDER_NOTE", {"type": "preference", "text": "Short answers."})
    kept, = events(channel.home, "founder.note")
    body = Body(channel.home, clock=channel.clock).open()
    try:
        again = founder_channel.apply_note(body.journal, {"type": "preference", "text": "Short answers."},
                                           kept["command_digest"], signer="device:phone", at="2030-01-01T00:00:00Z")
        assert again == kept and len(founder_channel.notes(body.journal)) == 1
    finally:
        body.close()


def test_every_opportunity_leaves_an_accountable_disposition():
    from greg.founder_channel import DISPOSITIONS, disposition
    from greg.pilot_underwriting import underwrite

    def record(n, fee, cost, value=5000):
        return {"kind": "pilot.record", "event_id": "r", "value_per_case_cents": value, "fee_cents": fee,
                "delivery_cost_cents": cost, "cases": [{"case_id": f"c{i}", "exception": True} for i in range(n)]}

    def solved(ids):
        return {"kind": "incumbent.reconciliation", "event_id": "s", "resolved_case_ids": ids}

    propose = underwrite([record(10, 30000, 12000), solved([])])
    want = [(propose, "awaiting_founder"),
            (underwrite([record(10, 30000, 12000)]), "stronger_research_question"),
            (underwrite([record(10, 60000, 12000), solved([])]), "rejected_thesis"),       # a lower fee would work
            (underwrite([record(2, 30000, 20000), solved([])]), "market_failure"),         # no fee works for both
            (underwrite([record(2, 30000, 20000), solved(["c0", "c1"])]), "rejected_thesis")]
    for decision, name in want:
        got = disposition(decision)
        assert got["disposition"] == name in DISPOSITIONS and got["kept"], (decision["verdict"], got)
    assert disposition(propose, paid=True)["disposition"] == "validated_opportunity"       # only money validates
