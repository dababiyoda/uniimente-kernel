"""One founder-mode acceptance driver for every predicated path node (MU-G, directive S57.A4).

The same command judges a rehearsal, a test key's body and the founder's: only the last can be accepted. The
passphrase-protected key below is a per-test key that takes the founder's custody route, not Alfonso's key; what these
tests show is the rule, in a sandbox.
"""
from __future__ import annotations

import contextlib
import io
import json
from pathlib import Path

import pytest

from greg import cli, metrics, path_acceptance, rehearsal
from greg import path as devpath
from greg.body import Body, observe, status
from greg.founder import load_founder_key
from tests.greg_fixtures import (TEST_PASSPHRASE, Clock, attest_founder_tier, drop, make_body, mission, note_check,
                                 signed, workspace, write_strategy)

PREDICATED = [n["id"] for n in devpath.load()["nodes"] if n.get("predicate")]


def greg(*argv) -> tuple[int, dict | None, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main([str(a) for a in argv])
    return code, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue()


def rows(report: dict) -> dict:
    return {r["id"]: r for r in report["nodes"]}


def closed_n1(tmp_path, monkeypatch=None, *, protected: bool, designate: bool = True):
    """A body whose one mission stops for an approval, outlives a body that died, closes and is accepted: N1's nine
    conditions, signed by a passphrase-attested key or by a plain test key."""
    home, key, body_id, _ = make_body(tmp_path, passphrase=TEST_PASSPHRASE if protected else None)
    clock = Clock()

    def send(kind, body):
        drop(home, signed(key, body_id, kind, body, now=clock.now))

    def tick(body, n=3):
        for _ in range(n):
            body.tick()
            clock.advance(1)

    if designate:
        send("BODY_DESIGNATE", {"purpose": "first_founder_body"})
    if protected:
        attest_founder_tier(home, tmp_path / "founder.pem", TEST_PASSPHRASE, monkeypatch)
    target = workspace(home, "m:one-note") / "n.txt"
    body = Body(home, clock=clock).open()
    body.boot()
    tick(body, 1)
    send("MISSION", mission("m:one-note", checks=[note_check("n", target, "done")],
                            strategies=[write_strategy("w", "n.txt", "done", ["n"])], capabilities=["fs.read"],
                            ceiling="read_only"))
    tick(body)
    body.close()                                       # no shutdown record: the next boot is a recovery
    with Body(home, clock=clock) as body:
        body.boot()
        tick(body, 1)
        [ask] = [e.payload for e in body.journal.replay("decision.requested")]
        send("DECISION", {"request_id": ask["request_id"], "answer": "approve"})
        tick(body, 4)
        [done] = body.journal.replay("mission.achieved")
        send("CRITIQUE", {"target_event_id": done.event_id, "verdict": "accept",
                          "evidence_type": "founder_judgment", "text": "ok"})
        tick(body, 1)
    return home, key, body_id, clock


def test_every_predicated_node_is_run_and_an_empty_founder_body_is_not_yet(tmp_path, monkeypatch):
    home, key, body_id, _ = make_body(tmp_path, passphrase=TEST_PASSPHRASE)
    drop(home, signed(key, body_id, "BODY_DESIGNATE", {"purpose": "first_founder_body"}))
    attest_founder_tier(home, tmp_path / "founder.pem", TEST_PASSPHRASE, monkeypatch)
    with Body(home) as body:
        body.tick()
    ledger = (home / "ledger.jsonl").read_bytes()
    code, report, _ = greg("--home", home, "acceptance", "--path")
    assert code == 1 and report["result"] == "not_yet" and report["founder_mode"] is True and report["refusals"] == []
    by_id = rows(report)
    assert list(by_id) == [n["id"] for n in devpath.load()["nodes"] if n["evidence_source"] != "repository"]
    for node, row in by_id.items():
        if node in PREDICATED:
            assert row["verdict"] == "NOT_YET" and row["missing"] and row["next"], row
        else:                                          # nothing measures it: it can never read as accepted
            assert row["verdict"] == "NO_PREDICATE" and row["why"]
    assert (home / "ledger.jsonl").read_bytes() == ledger and report["authority_created"] is False
    assert json.loads(Path(report["kept_at"]).read_text())["ledger_head"] == report["ledger_head"]


def test_an_attested_keys_closure_is_accepted_and_the_next_node_is_not(tmp_path, monkeypatch):
    home, *_ = closed_n1(tmp_path, monkeypatch, protected=True)
    code, report, _ = greg("--home", home, "acceptance", "--path", "--node", "N1")
    assert code == 0 and report["accepted"] == ["N1"], report
    assert report["path_stops_at"] == "N2" and "not that Alfonso held it" in report["limits"]
    code, report, _ = greg("--home", home, "acceptance", "--path")
    assert code == 1 and rows(report)["N1"]["verdict"] == "ACCEPTED" and rows(report)["N2"]["verdict"] == "NOT_YET"


def test_the_same_closure_signed_by_a_test_key_is_refused_with_the_reason(tmp_path):
    home, *_ = closed_n1(tmp_path, protected=False)
    code, report, _ = greg("--home", home, "acceptance", "--path", "--node", "N1")
    row = rows(report)["N1"]
    assert code == 2 and report["result"] == "refused" and report["accepted"] == []
    assert row["verdict"] == "REFUSED" and row["why"] == [metrics.NOT_FOUNDER_TIER] and row["missions"] == ["m:one-note"]
    assert row["evidence_level"] == "STRUCTURAL_CANDIDATE" and row["overruled_predicate"] is False


def test_a_whole_path_rehearsal_is_refused_even_after_its_key_attests(tmp_path):
    result = rehearsal.rehearse_path(directory=tmp_path / "path")
    home = Path(result["home"])
    key = load_founder_key(result["throwaway_key"], None)
    body_id = json.loads((home / "body.json").read_text())["body_id"]
    drop(home, signed(key, body_id, "FOUNDER_TIER", {"key_custody": "passphrase"}))
    with Body(home) as body:
        body.tick()
        assert body.journal.replay("command.accepted")[-1].payload["kind"] == "FOUNDER_TIER"
    code, report, _ = greg("--home", home, "acceptance", "--path")
    assert code == 2 and report["refusals"] == [metrics.REHEARSAL_BODY] and report["accepted"] == []
    refused = {i for i, r in rows(report).items() if r["verdict"] == "REFUSED"}
    assert refused == {"N3", "N4", "N7"}                # what it rehearsed; the structure is reported, never counted
    assert all(metrics.REHEARSAL_BODY in rows(report)[i]["why"] for i in refused)


@pytest.mark.parametrize("why", ["rehearsal", "test-key", "undesignated", "chain"])
def test_a_predicate_that_wrongly_says_met_is_overruled_on_a_refused_body(tmp_path, monkeypatch, why):
    """The driver checks the body itself: one weakened predicate cannot accept a rehearsal or a test key."""
    home, *_ = closed_n1(tmp_path, monkeypatch, protected=why != "test-key", designate=why != "undesignated")
    if why == "rehearsal":
        config = json.loads((home / "body.json").read_text())
        (home / "body.json").write_text(json.dumps({**config, metrics.REHEARSAL_MARK: {"created_by": "greg rehearse"}}))
    for name in devpath.PREDICATES:
        monkeypatch.setitem(devpath.PREDICATES, name, lambda journal: {
            "met": True, "structurally_met": True, "evidence_level": metrics.FOUNDER_TIER, "value": 1})
    enrolled = status(home)["security"]["founder_keys_enrolled"]
    with observe(home) as journal:
        if why == "chain":
            monkeypatch.setattr(type(journal.ledger), "verify_chain", lambda self: (False, "broken at 3"))
        out = path_acceptance.judge(journal, enrolled)
    expected = {"rehearsal": metrics.REHEARSAL_BODY, "test-key": metrics.NOT_FOUNDER_TIER,
                "undesignated": path_acceptance.NOT_DESIGNATED, "chain": path_acceptance.BROKEN_CHAIN}[why]
    assert out["refusals"] == [expected] and out["result"] == "refused" and out["accepted"] == []
    for node in PREDICATED:
        assert rows(out)[node]["verdict"] == "REFUSED" and rows(out)[node]["overruled_predicate"] is True


def test_a_met_claim_below_the_founder_tier_is_refused_on_a_founder_body(tmp_path, monkeypatch):
    home, *_ = closed_n1(tmp_path, monkeypatch, protected=True)
    monkeypatch.setitem(devpath.PREDICATES, "genesis_closure", lambda journal: {
        "met": True, "structurally_met": True, "evidence_level": metrics.STRUCTURAL_CANDIDATE})
    monkeypatch.setitem(devpath.PREDICATES, "human_work_shared", lambda journal: {
        "met": True, "structurally_met": True, "evidence_level": metrics.FOUNDER_TIER})
    monkeypatch.setitem(devpath.PREDICATES, "sop_compounding", lambda journal: {
        "met": True, "structurally_met": True, "evidence_level": metrics.FOUNDER_TIER})
    report = path_acceptance.report(home)
    by_id = rows(report)
    assert by_id["N2"]["verdict"] == "REFUSED" and "STRUCTURAL_CANDIDATE" in by_id["N2"]["why"][0]
    assert by_id["N6"]["verdict"] == "AWAITING_EXTERNAL" and by_id["N6"]["why"] == [devpath.EXTERNAL_GATE]
    assert by_id["N4"]["verdict"] == "MET_AHEAD"         # after an unaccepted N3: reported, not counted
    assert report["result"] == "refused" and "N4" not in report["accepted"]


def test_a_node_added_to_the_path_is_judged_without_changing_the_driver(tmp_path, monkeypatch):
    home, *_ = closed_n1(tmp_path, monkeypatch, protected=True)
    data = json.loads(devpath.PATH_FILE.read_text())
    n5 = next(n for n in data["nodes"] if n["id"] == "N5")
    n5["predicate"] = "genesis_closure"
    with observe(home) as journal:
        out = path_acceptance.judge(journal, [], data=data)
    assert rows(out)["N5"]["verdict"] == "NOT_YET" and rows(out)["N5"]["predicate"] == "genesis_closure"


def test_an_unknown_node_and_a_node_without_path_are_errors(tmp_path):
    home, *_ = make_body(tmp_path)
    for argv, says in ((["--path", "--node", "N0"], "N0"), (["--path", "--node", "N99"], "N99"),
                       (["--node", "N1"], "--node needs --path")):
        code, out, err = greg("--home", home, "acceptance", *argv)
        assert code != 0 and out is None and says in err
