"""The operational slice, case 3: a monthly invoice of medical trips (SYNTHETIC: no real party, payer or payment).

SPEC.md, the twelve folders and LABELS.json were written by someone who never saw the implementation; the rulebook and
the grading were committed at b698483a before a folder other than the clean one, or any label, was opened
(docs/evidence/operational-slice/2026-12-23/). The body test signs with a test key, not the founder's.
"""
from __future__ import annotations

import json
import shutil

import pytest

from greg.body import Body, drop_intake
from greg.missions import validate_mission
from greg.templates import request_case
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.request_case_3_grading import COLUMNS, FIXTURE, RULEBOOK, answer, grade, read

LABELS = json.loads((FIXTURE / "LABELS.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("name", sorted(LABELS))
def test_a_withheld_invoice_is_read_as_its_label_says_in_every_field(tmp_path, name):
    got = grade(answer(read(FIXTURE / "cases" / name, tmp_path)), LABELS[name])
    assert got == {**{k: True for k in got}, "unknown_reported_decided": []}


def test_the_rulebook_names_no_trip_no_authorization_and_no_month():
    text = RULEBOOK.read_text(encoding="utf-8")
    assert len(text.splitlines()) < 100 and "2031" not in text and "T1" not in text and "AU-" not in text


def test_the_clean_invoice_runs_on_a_body_from_the_request_to_a_reconciled_payment(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    folder, rulebook, number = data / "invoice", data / "trip-invoice.json", "LV-2031-03"
    shutil.copytree(FIXTURE / "cases" / "01-larch-valley", folder)
    shutil.copyfile(RULEBOOK, rulebook)
    held = {name: (folder / name).read_bytes() for name in ("acceptance.txt", "statement.csv")}
    for name in held:
        (folder / name).unlink()                # each exists only after a person has acted
    clock = Clock()
    body = Body(home, clock=clock).open()

    def send(kind, content):
        drop(home, signed(key, body_id, kind, content, now=clock.now))

    def tick(ticks=5):
        clock.advance(4000)
        for _ in range(ticks):
            body.tick()
            clock.advance(1)

    def events(kind):
        return [e.payload for e in body.journal.replay(kind) if e.payload.get("mission_id") == spec["mission_id"]]
    try:
        body.boot()
        send("BODY_DESIGNATE", {"purpose": "first_founder_body"})
        clock.advance(1)
        body.tick()
        spec = validate_mission(request_case(reference=number, request="March invoice", rulebook=rulebook, folder=folder,
                                             columns=COLUMNS))
        drop_intake(home, source="mail://provider.example/synthetic", channel="trip-invoices",
                    content=f"SYNTHETIC. Invoice {number} is saved to the case folder.")
        send("MISSION", spec)
        tick()
        [approval] = [a for a in events("decision.requested") if a["kind"] == "APPROVAL"]
        send("DECISION", {"request_id": approval["request_id"], "answer": "approve"})
        for name in ("acceptance.txt", "statement.csv"):
            tick()
            (folder / name).write_bytes(held[name])
        tick()
        asked = [a["evidence"]["function"] for a in events("decision.requested") if a["kind"] == "HUMAN_WORK"]
        assert asked == ["human.obtain_acceptance", "human.pay"] and len(events("mission.achieved")) == 1
        [appraisal] = events("mission.appraised")
        assert appraisal["verdict"] == "VERIFIED", appraisal["findings"]
        packets = [json.loads(p.read_text()) for p in (body.deliver_root / "cases").glob("*/packet.json")]
        last = max(packets, key=lambda p: p["sequence"])["assessment"]
        assert [r["amount"] for r in last["projection"]["actual"]] == ["190.47"]
        assert {e["action_id"] for e in events("mission.action") if e["status"] == "DONE"} == {"deliver-packet"}
    finally:
        body.close()
