"""The Grading Desk as the person grading reads it, over HTTP: the text, the checks, the errors and the confirmation."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import html
import json
import re
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from greg import grading
from greg.body import Body, Layout, observe
from tests.greg_fixtures import make_body, mission, write_strategy
from tests.unit.test_greg_grading import BASE_TUPLE, _req_get, _req_post, _start_console

BRIEF = "SIGNAL: does it pay?\n\nVERDICT: needs_more_evidence.\nNOT EVIDENCED: buyer.\n\nNEXT STEP: ask."
HOSTILE = "</textarea></div><script>alert(1)</script><img src=x onerror=alert(2)> action=/stop"


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def _item(body, summary=BRIEF, **extra) -> dict:
    return grading.submit_item(body.journal, organ="venture-brief", tuple_=BASE_TUPLE, summary=summary,
                               artifact_sha256=_digest(summary), producer_actor="brief writer", now=body.clock(), **extra)


@contextmanager
def _desk(home, key):
    console, server, port, opener = _start_console(home, key)

    def get() -> str:
        return _req_get(port, console.owner_path, "/grading", opener)

    def grade(item: dict, verdict: str, **fields) -> str:
        return _req_post(port, console.owner_path, "/grading/grade",
                         {"csrf": console.csrf, "item_id": item["item_id"], "verdict": verdict, **fields}, opener)[1]
    try:
        yield get, grade
    finally:
        server.shutdown()
        server.server_close()


def _refused(call) -> str:
    with pytest.raises(HTTPError) as err:
        call()
    assert err.value.code == 400 and err.value.headers["Content-Type"].startswith("text/html")
    return err.value.read().decode()


def _files(home) -> list:
    return list(Layout(home).inbox.glob("*-critique-*.json"))


def test_a_brief_keeps_its_line_breaks_and_hostile_text_stays_text(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        _item(body, BRIEF + HOSTILE)
    with _desk(home, key) as (get, _):
        page = get()
    shown, = re.findall(r"<div class=brief>(.*?)</div>", page, re.S)
    assert html.unescape(shown) == BRIEF + HOSTILE              # exact: no link rewriting inside organ text either
    assert re.search(r"\.brief\{white-space:pre-wrap", page)
    assert "<script" not in page and "<img" not in page
    assert "<td>" not in page                                  # no narrow table column to grade in


def _checked(body, output: dict, *, digest=None) -> dict:
    """One item whose signed mission has a receipted DALEOBANKS check with this output."""
    check = {"check_id": "brief_a_verified", "description": "checked",
             "sensor": {"capability": "daleobanks.verify", "target": "daleobanks:verify", "params": {"draft": "brief-a.txt"}},
             "predicate": {"op": "equals", "field": "internal_verdict", "value": "VERIFIED"}}
    spec = mission("m:brief-1", checks=[check], capabilities=["daleobanks.verify"],
                   strategies=[write_strategy("write-a", "brief-a.txt", BRIEF, ["brief_a_verified"])])
    journal = body.journal
    journal.record("mission.registered", {"mission_id": "m:brief-1", "spec": spec, "command_digest": "sha256:c"},
                   key="m:brief-1")
    receipt = journal.ledger.append("greg.invocation", {"result": {"output": {"draft_sha256": digest or _digest(BRIEF),
                                                                             **output}}})
    journal.record("mission.observed", {"mission_id": "m:brief-1", "check_id": "brief_a_verified",
                                        "receipt": receipt.hash, "detail": "", "passed": True}, key="o1")
    return journal.record(grading.ITEM_EVENT, {
        "item_id": "brief-1", "organ": "venture-brief", "tuple": BASE_TUPLE, "summary": BRIEF, "held_out": False,
        "artifact_sha256": _digest(BRIEF), "producer_actor": "brief writer", "critic_verdict": None,
        "mission_id": "m:brief-1", "action_id": "write-a"}, key="brief-1").payload


@pytest.mark.parametrize("output,digest,there,absent", [
    ({"style_findings": ["EthicsGuard: \\b(scam|fraud)\\b <script>x</script>"]}, None,
     "EthicsGuard: \\b(scam|fraud)\\b &lt;script&gt;", "found nothing"),
    ({"style_findings": []}, None, "word rules for public posts found nothing", "can be shown"),
    ({}, None, "No DALEOBANKS check of this text can be shown", "found nothing"),
    ({"style_findings": []}, "sha256:another-text", "No DALEOBANKS check of this text can be shown", "found nothing"),
])
def test_the_style_check_of_exactly_this_text_is_shown_with_the_brief(tmp_path, output, digest, there, absent):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        _checked(body, output, digest=digest)
    with _desk(home, key) as (get, _):
        page = get()
    assert there in page and absent not in page and "<script" not in page


def test_a_refused_grade_says_why_on_the_desk_and_keeps_what_was_typed(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        first, item = _item(body, "First"), _item(body)
    with _desk(home, key) as (get, grade):
        page = _refused(lambda: grade(item, "reject", reason=" \r\n "))
        assert "Nothing was signed." in page and "A reject needs a reason" in page and "ValueError" not in page
        assert page.index("<h2>Item 2</h2>") < page.index("<h2>Item 1</h2>")       # the form to correct comes first
        assert "Write what should change" in _refused(lambda: grade(item, "approve_with_edits"))
        long = HOSTILE + "x" * 2000
        page = _refused(lambda: grade(item, "approve_with_edits", edits=long, reason="why"))
        assert "the limit is 2000" in page and "<script" not in page
        assert long in [html.unescape(t).removeprefix("\n") for t in re.findall(r"<textarea[^>]*>(.*?)</textarea>", page, re.S)]
        assert "the limit is 1000" in _refused(lambda: grade(first, "reject", reason="y" * 1001))
        assert _files(home) == []


def test_each_grade_is_confirmed_then_shown_as_waiting_and_then_as_recorded(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        items = [_item(body, f"Brief {n}\n\nbody") for n in (1, 2, 3)]
    with _desk(home, key) as (get, grade):
        assert get().count("return confirm(") == 9
        page = grade(items[0], "approve")
        assert "You signed &quot;Approve&quot; for item 1." in page
        assert "<b>2</b> to grade" in page and "waiting to be recorded" in page and "You signed: Approve." in page
        again = _refused(lambda: grade(items[0], "approve"))
        assert "already signed" in again and len(_files(home)) == 1
        grade(items[1], "approve_with_edits", edits="cut it\r\n<b>now</b>")
        grade(items[2], "reject", reason="r" * 1000)
        with Body(home) as body:
            assert {r["status"] for r in body.ingest_inbox()} == {"APPLIED"}
        page = get()
        assert "<b>0</b> to grade · <b>3</b> graded" in page and page.count("Changed your mind? Reject it") == 2
        assert "Grades on the record" in page and "cut it\n&lt;b&gt;now&lt;/b&gt;" in page
    with observe(home) as journal:
        kept = [(e.payload["item_id"], e.payload["verdict"], e.payload["reason"], e.payload["edits"])
                for e in journal.replay(grading.GRADED_EVENT)]
    assert kept == [(items[0]["item_id"], "approve", "approved in grading desk", None),
                    (items[1]["item_id"], "approve_with_edits", "", "cut it\n<b>now</b>"),
                    (items[2]["item_id"], "reject", "r" * 1000, None)]


def test_a_grade_the_body_refuses_is_said_and_can_be_given_again(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (get, grade):
        grade(item, "approve")
        path, = _files(home)
        path.write_text(path.read_text().replace("approved in grading desk", "altered"))      # breaks the signature
        with Body(home) as body:
            assert [r["status"] for r in body.ingest_inbox()] == ["REJECTED"]
        page = get()
        assert "Your grade was not recorded." in page and "The body refused it" in page and "You signed: " not in page
        assert "<b>1</b> to grade" in page
        grade(item, "approve")
        assert len(_files(home)) == 1


def test_a_grade_already_on_the_record_is_not_signed_again(tmp_path):
    """Another page, another console or a restart: this console holds no note of the first grade."""
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
        grading.record_grade(body.journal, item["item_id"], "approve", reason="first", actor="founder",
                             now=body.clock())
    with _desk(home, key) as (_, grade):
        assert "Your own grade is still open" in grade(item, "approve")         # record_grade alone proves no founder
        with Body(home) as body:
            assert [r["status"] for r in body.ingest_inbox()] == ["APPLIED"]
    with _desk(home, key) as (_, grade):
        for verdict, edits in (("approve", ""), ("approve_with_edits", "more")):
            assert "already has your recorded grade" in _refused(lambda: grade(item, verdict, edits=edits))
        assert _files(home) == []


def test_a_grade_recorded_while_the_form_was_open_is_read_after_the_inbox(tmp_path):
    """The body records the grade and moves its file: the console must see the record, not only the empty inbox."""
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (_, grade):
        grade(item, "approve")
        with Body(home) as body:
            assert [r["status"] for r in body.ingest_inbox()] == ["APPLIED"]
        assert "already has your recorded grade" in _refused(lambda: grade(item, "approve"))
        assert _files(home) == []


@pytest.mark.parametrize("recorded_first", [True, False])
def test_the_founder_can_always_take_an_approval_back(tmp_path, recorded_first):
    """After the approval is recorded, and also while it still waits in the inbox: the reject is what counts."""
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (get, grade):
        grade(item, "approve")
        if recorded_first:
            with Body(home) as body:
                body.ingest_inbox()
            assert "Changed your mind? Reject it" in get()
        assert "needs a reason" in _refused(lambda: grade(item, "reject"))
        grade(item, "reject", reason="wrong buyer")
        assert "already signed" in _refused(lambda: grade(item, "reject", reason="a double tap"))
        with Body(home) as body:
            body.ingest_inbox()
        page = get()
        assert "wrong buyer" in page and "Changed your mind" not in page and "<b>1</b> graded" in page
    with observe(home) as journal:
        assert grading.desk_snapshot(journal)["graded"][-1]["verdict"] == "reject"


@pytest.mark.parametrize("edits,reason", [('"' * 1700, ""), ("a\n" * 900, "b\n" * 300 + "\\" * 300)])
def test_a_grade_too_long_once_encoded_is_refused_before_signing_and_kept(tmp_path, edits, reason):
    """Each field is within its own limit; the stored text is not, and the body would refuse it after signing."""
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (_, grade):
        page = _refused(lambda: grade(item, "approve_with_edits", edits=edits, reason=reason))
    kept = [html.unescape(t).removeprefix("\n") for t in re.findall(r"<textarea[^>]*>(.*?)</textarea>", page, re.S)]
    assert "too long together" in page and edits in kept and reason in kept and _files(home) == []


def test_an_item_id_is_not_rewritten_as_a_link(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    odd = "x action=/stop href=/y"
    with Body(home) as body:
        body.journal.record(grading.ITEM_EVENT, {
            "item_id": odd, "organ": "venture-brief", "tuple": BASE_TUPLE, "summary": BRIEF, "held_out": False,
            "artifact_sha256": _digest(BRIEF), "producer_actor": "brief writer", "critic_verdict": None}, key=odd)
    with _desk(home, key) as (get, grade):
        page = get()
        ids = re.findall(r"name=item_id value='([^']*)'", page) + re.findall(r"<code>([^<]*)</code>", page)
        assert len(ids) == 4 and {html.unescape(i) for i in ids} == {odd}
        assert "You signed" in grade({"item_id": html.unescape(ids[0])}, "approve")


def test_a_browser_may_name_our_own_origin_when_it_posts_a_form(tmp_path):
    """Under no-referrer a browser sends "Origin: null" with our own forms, and the console refuses that."""
    home, key, _, _ = make_body(tmp_path)
    console, server, port, opener = _start_console(home, key)
    try:
        request = Request(f"http://127.0.0.1:{port}{console.owner_path}grading")
        with opener.open(request) as response:
            assert response.headers["Referrer-Policy"] == "same-origin"
    finally:
        server.shutdown()
        server.server_close()


def test_a_console_without_a_key_says_it_cannot_grade(tmp_path):
    home, _, _, _ = make_body(tmp_path)
    with Body(home) as body:
        _item(body)
    with _desk(home, None) as (get, _):
        page = get()
    assert "started without your key" in page
    assert not re.search(r"<button class='[a-z]*'>", page)


def _old(home, key, item, verdict, text):
    """A grade signed 25 hours ago, as if the body had not run since."""
    from datetime import datetime, timedelta, timezone
    from greg.body import inbox_stamp
    from greg.founder import sign_command
    with observe(home) as journal:
        event = journal.retained(grading.ITEM_EVENT, item["item_id"])
    envelope = sign_command(key, "CRITIQUE", {"target_event_id": event.event_id, "verdict": verdict, "text": text,
                                              "evidence_type": "founder_judgment"},
                            body_id=Layout(home).read_config()["body_id"],
                            now=datetime.now(timezone.utc) - timedelta(hours=25))
    (Layout(home).inbox / f"{inbox_stamp(envelope['issued_at'])}-critique-{envelope['nonce'][:8]}.json").write_text(
        json.dumps(envelope))


def test_a_reject_that_waits_or_is_refused_is_shown_beside_the_approval_it_should_replace(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (get, grade):
        grade(item, "approve")
        with Body(home) as body:
            body.ingest_inbox()
        assert "Your grade was not recorded" not in get()
        grade(item, "reject", reason="wrong")
        for _ in range(2):                                          # not only once
            page = get()
            assert "You signed: Reject." in page and "within 24 hours" in page and "Changed your mind" not in page
        with Body(home) as body:
            body.ingest_inbox()
        assert "You signed: Reject." not in get()
    other = _approved_then_refused_reject(tmp_path / "late")
    assert "Your grade was not recorded." in other and "Changed your mind? Reject it" in other


def _approved_then_refused_reject(folder):
    folder.mkdir()
    home, key, _, _ = make_body(folder)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (get, grade):
        grade(item, "approve")
        with Body(home) as body:
            body.ingest_inbox()
        grade(item, "reject", reason="wrong")
        path, = _files(home)
        path.write_text(path.read_text().replace("wrong", "altered"))           # the body refuses it
        with Body(home) as body:
            assert [r["status"] for r in body.ingest_inbox()] == ["REJECTED"]
        return get()


def test_a_grade_that_waited_too_long_is_said_and_can_be_signed_again(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    _old(home, key, item, "reject", "wrong")
    with _desk(home, key) as (get, grade):                          # a console that did not sign it
        assert "it waited more than 24 hours" in get()              # before the body has read it
        with Body(home) as body:
            assert [r["status"] for r in body.ingest_inbox()] == ["REJECTED"]
        page = get()
        assert "Your grade was not recorded." in page and "You signed Reject" in page and "expired" in page
        grade(item, "reject", reason="wrong")
        with Body(home) as body:
            body.ingest_inbox()
        page = get()
        assert "not recorded" not in page and "<b>1</b> graded" in page


def test_a_second_console_knows_what_the_first_one_signed(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (_, first), _desk(home, key) as (get, second):
        first(item, "approve")
        assert "You signed: Approve." in get()
        assert "already signed" in _refused(lambda: second(item, "approve_with_edits", edits="shorter"))
        second(item, "reject", reason="no")
        assert len(_files(home)) == 2


def test_a_file_not_signed_by_this_founder_cannot_hold_back_a_reject(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (get, grade):
        grade(item, "reject", reason="real")
        path, = _files(home)
        forged = json.loads(path.read_text()) | {"signature": "00" * 64}
        path.with_name(path.name.replace("-critique-", "-critique-f")).write_text(json.dumps(forged))
        path.unlink()
        assert "You signed" not in get().replace("You signed &quot;Reject&quot; for item 1.", "")
        grade(item, "reject", reason="real")


def test_a_refused_reject_is_shown_though_the_approval_was_recorded_after_it_was_signed(tmp_path):
    home, key, _, _ = make_body(tmp_path)
    with Body(home) as body:
        item = _item(body)
    with _desk(home, key) as (get, grade):
        grade(item, "approve")
        grade(item, "reject", reason="wrong")
        last = sorted(_files(home))[-1]
        held = tmp_path / last.name
        last.rename(held)                                            # the body stopped between the two files
        with Body(home) as body:
            assert [r["status"] for r in body.ingest_inbox()] == ["APPLIED"]
        held.write_text(held.read_text().replace("wrong", "altered"))
        held.rename(last)
        with Body(home) as body:
            assert [r["status"] for r in body.ingest_inbox()] == ["REJECTED"]
        assert "Your grade was not recorded." in get()
