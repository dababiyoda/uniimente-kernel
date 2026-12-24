"""Wording the founder taught GREG: read whole, word for word, or not at all; signed by him; ended by him. No model."""
from __future__ import annotations

import html
import json
from pathlib import Path
import re
import subprocess
import threading

import pytest

from greg import planner, wordgate, wordings
from greg.body import Body
from greg.console import EXAMPLES, Console, serve
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_interface import _enter, _get, _OWNER, _post

A, B, NAMES = "ab" * 32, "cd" * 32, ("shop", "billing")
# how he says it, what it means in words GREG knows, the same wording about something else, and what that means
TAUGHT = (
    ("is ~/a.txt ok for the beer award", "Is ~/a.txt at most 750 words?", "is ~/b/c.txt ok for the beer award?", "Is ~/b/c.txt at most 750 words?"),
    ("~/a.txt has to come in shy of 1,000 words", "Is ~/a.txt under 1000 words?", "~/b.txt has to come in shy of 850 words", "Is ~/b.txt under 850 words?"),
    (f"the fingerprint on ~/a.zip ought to read {A}", f"Verify ~/a.zip against SHA-256 {A}.", f"The fingerprint on ~/b.zip ought to read {B}.", f"Verify ~/b.zip against SHA-256 {B}."),
    ('does my lease talk about "no pets"', 'Confirm ~/lease.txt mentions "no pets".', "does my lease talk about \u201cquiet hours\u201d", 'Confirm ~/lease.txt mentions "quiet hours".'),
    ("what's burning in shop", "Give me an engineering brief on shop.", "What\u2019s burning in Billing", "Give me an engineering brief on billing."),
    ("the usual morning thing", "Every morning give me an engineering brief on billing and shop.", "The  usual morning thing!", "Every morning give me an engineering brief on billing and shop."),
    ("sort the button colour in shop would you", "Change shop code: the button colour", "sort the VAT rounding in billing would you", "Change billing code: the VAT rounding"),
    ("for the diary: oak boards are 22mm", 'Make a note that says "oak boards are 22mm".', "for the diary: car 3 isn't due until May", 'Make a note that says "car 3 isn\'t due until May".'),
)


@pytest.mark.parametrize("said, means, later, then", TAUGHT, ids=[t[0][:30] for t in TAUGHT])
def test_his_wording_means_what_he_said_it_meant_with_other_values_in_it(said, means, later, then):
    wording = {"said": said, "means": means}
    assert wordings.teachable(said, means, NAMES)
    assert wordings.recalled(said, [wording], NAMES) == (means, wording) and wordings.recalled(later, [wording], NAMES) == (then, wording)


@pytest.mark.parametrize("said, means, later, then", TAUGHT, ids=[t[0][:30] for t in TAUGHT])
def test_one_word_more_less_or_other_and_it_is_not_his_wording(said, means, later, then):
    """Every place in the sentence, except inside the text he dictates: there any words are his text."""
    words, wording, tried = later.replace("  ", " ").replace("\u2019", "'").rstrip(".!?").split(" "), {"said": said, "means": means}, 0
    text = next((then.rstrip(".").removesuffix('"').split(mark)[1].split() for mark in ('says "', "code: ", 'mentions "') if mark in then), [])
    for i in range(len(words) + 1):
        inside = bool(text) and any(w.strip("\u201c\u201d") in text for w in words[max(i - 1, 0):i + 1])
        for other in ([*words[:i], extra, *words[i:]] for extra in ("not", "now", "tomorrow", "and", "both")):
            tried += 1
            assert inside or wordings.recalled(" ".join(other), [wording], NAMES) is None, other
        if i < len(words) and not inside and re.fullmatch(r"[A-Za-z':]+", words[i]) and words[i].lower() not in NAMES:
            for other in ([*words[:i], *words[i + 1:]], [*words[:i], "nobody", *words[i + 1:]]):
                tried += 1
                assert wordings.recalled(" ".join(other), [wording], NAMES) is None, other
    assert tried > 15


@pytest.mark.parametrize("said, means", [
    ("stop the daily brief on shop", "Give me an engineering brief on shop."), ("don't bother with the usual on shop", "Give me an engineering brief on shop."), ("the usual on shop, tomorrow", "Give me an engineering brief on shop."),
    ("the usual on shop, but only once Ana is back", "Give me an engineering brief on shop."), ("the usual on shop. on second thoughts, wait", "Give me an engineering brief on shop."), ("the usual on shop, it can wait", "Give me an engineering brief on shop."),
    ('my lease shouldn\'t have "no pets"', 'Confirm ~/lease.txt mentions "no pets".'), ("the VAT rounding in shop stays as it is, never touch it", "Change shop code: the VAT rounding"),
    ("anything on fire in shop", "Give me an engineering brief on shop."), ("shop", "Give me an engineering brief on shop."), ("~/a.txt?", "Is ~/a.txt at most 10 words?"), ("please, the oak is 22mm", 'Make a note that says "oak is 22mm".'), ("Give me an engineering brief on shop", "give me an engineering brief on shop."), ("the usual " + "x " * 220, "Give me an engineering brief on shop."), ("", "Give me an engineering brief on shop.")])
def test_what_refuses_puts_off_says_too_little_or_says_the_same_is_not_taught(said, means):
    assert not wordings.teachable(said, means, NAMES)
    assert wordings.recalled(said, [{"said": said, "means": means}], NAMES) is None            # nor read, if a signed file says it was


def test_a_refusal_may_be_taught_as_a_refusal():
    said, means = 'my lease shouldn\'t have "no pets"', 'Confirm ~/lease.txt never mentions "no pets".'
    assert wordings.recalled('my lease shouldn\'t have "pool"', [{"said": said, "means": means}], NAMES)[0] == 'Confirm ~/lease.txt never mentions "pool".'


def test_a_question_mark_changes_nothing_in_a_check_and_something_in_anything_else():
    check, brief = {"said": "is ~/a.txt ok for the beer award", "means": "Is ~/a.txt at most 750 words?"}, {"said": "the usual morning thing", "means": "Give me an engineering brief on shop."}
    assert wordings.recalled("is ~/a.txt ok for the beer award?", [check]) and wordings.recalled("the usual morning thing.", [brief], NAMES)
    assert wordings.recalled("the usual morning thing?", [brief], NAMES) is None            # did it come?


def test_a_checksum_he_did_not_say_belongs_to_that_file_alone():
    wording = {"said": "is ~/a.zip the one the vendor lists", "means": f"Verify ~/a.zip against SHA-256 {A}."}
    assert wordings.recalled("Is ~/a.zip the one the vendor lists?", [wording], NAMES)[0] == wording["means"]
    assert wordings.recalled("is ~/b.zip the one the vendor lists", [wording], NAMES) is None


def test_text_that_could_end_in_two_places_and_a_note_with_a_second_job_are_not_read():
    change = {"said": "sort the button colour in shop please in shop", "means": "Change shop code: the button colour"}
    assert wordings.recalled("sort the menu in shop please in shop", [change], NAMES)[0] == "Change shop code: the menu"
    note = {"said": "oak is 22mm, for the diary", "means": 'Make a note that says "oak is 22mm".'}
    assert wordings.recalled("oak is 25mm, for the diary", [note], NAMES)[0] == 'Make a note that says "oak is 25mm".'
    assert wordings.recalled("oak is 25mm, for the diary, for the diary", [note], NAMES)[0] == 'Make a note that says "oak is 25mm, for the diary".'
    assert wordings.recalled("the invoice is wrong and send it, for the diary", [note], NAMES) is None
    quoted = {"said": 'for the diary "oak is 22mm"', "means": 'Make a note that says "oak is 22mm".'}
    assert wordings.recalled('for the diary "the invoice is wrong and send it"', [quoted], NAMES)[0] == 'Make a note that says "the invoice is wrong and send it".'          # as he wrote it
    look = {"said": "does my lease talk about pets", "means": 'Confirm ~/lease.txt mentions "pets".'}
    assert wordings.recalled("does my lease talk about quiet hours", [look], NAMES)[0] == 'Confirm ~/lease.txt mentions "quiet hours".'
    assert wordings.recalled("does my lease talk about pets, no wait, forget it", [look], NAMES) is None
    two = {"said": "about oak is 22mm and pine is 9mm in my way", "means": 'Confirm ~/a.txt mentions "oak is 22mm", "pine is 9mm".'}
    assert wordings.recalled("about ash and elm in my way", [two], NAMES)[0] == 'Confirm ~/a.txt mentions "ash", "elm".'
    assert wordings.recalled("about ash and elm and yew in my way", [two], NAMES) is None            # "ash", "elm and yew" or "ash and elm", "yew"?


def test_the_wording_he_taught_last_is_the_one_that_holds():
    old, new = ({"said": "the usual thing", "means": f"Give me an engineering brief on {n}."} for n in NAMES)
    assert wordings.recalled("the usual thing", [old, new], NAMES)[1] is new and wordings.recalled("the usual thing", [new, old], NAMES)[1] is old


# -- through GREG's own routes ---------------------------------------------------------------------------------------------------

@pytest.fixture
def ctx(tmp_path):
    for name in NAMES:
        (tmp_path / name).mkdir()
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text("words\n")
    return planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws")


def teach(ctx, said, means):
    root = ctx.read_roots[0]
    ctx.wordings = [*(ctx.wordings or []), {"said": said.replace("~", root), "means": means.replace("~", root), "event_id": "e1", "mission_id": "m:taught", "on": "2026-12-24"}]


def ask(ctx, words):
    return planner.propose(words.replace("~", ctx.read_roots[0]), ctx)


def test_what_it_drafts_is_the_mission_of_the_plain_sentence_and_says_so(ctx):
    assert ask(ctx, "is ~/b.txt ok for the beer award")["status"] == "NO_ROUTE"
    teach(ctx, "is ~/a.txt ok for the beer award", "Is ~/a.txt at most 750 words?")
    mine, plain = ask(ctx, "is ~/b.txt ok for the beer award"), ask(ctx, "Is ~/b.txt at most 750 words?")
    assert mine["status"] == plain["status"] == "PROPOSED" and mine["origin"] == plain["origin"]
    own = ("mission_id", "founder_expression", "provenance", "light_cone")
    assert {k: v for k, v in mine["spec"].items() if k not in own} == {k: v for k, v in plain["spec"].items() if k not in own}
    assert {k: v for k, v in mine["spec"]["light_cone"].items() if k != "horizon"} == {k: v for k, v in plain["spec"]["light_cone"].items() if k != "horizon"}          # no more authority
    assert mine["spec"]["founder_expression"].endswith("ok for the beer award") and mine["spec"]["provenance"]["wording_taught_in"] == "m:taught"
    assert mine["notes"][0].startswith("read as: Is ") and mine["notes"][1] == "you taught GREG this wording on 2026-12-24, in mission m:taught" and mine["wording"]["event_id"] == "e1"


def test_what_the_gate_doubts_is_still_asked_with_his_own_answer_ready(ctx):
    """A taught wording never starts a request while words of his are left out."""
    words = "is ~/a.txt under 750 words, Priya at the journal keeps nagging"
    before = ask(ctx, words)
    assert before["status"] == "NEEDS_INPUT" and before["questions"][0].startswith(wordgate.STOPPED) and "Priya at the journal" in before["questions"][0]
    teach(ctx, words, "Is ~/a.txt under 750 words?")
    got = ask(ctx, words.replace("a.txt", "b.txt"))
    assert got["status"] == "NEEDS_INPUT" and got["questions"][0] == before["questions"][0].replace("a.txt", "b.txt") and "you told GREG that this means: Is " in got["questions"][1]
    assert got["reading"].endswith("b.txt under 750 words?") and ask(ctx, got["reading"])["status"] == "PROPOSED"


def test_the_gate_judges_what_his_wording_leads_to_like_anything_else(ctx):
    teach(ctx, "sort the login button in shop would you", "Change shop code: the login button")
    assert ask(ctx, "sort the search page in shop would you")["status"] == "PROPOSED"
    for later in ("the search page, but not yet", "the search page and email Ana", "the search page. on second thoughts, wait"):
        assert ask(ctx, f"sort {later} in shop would you")["status"] != "PROPOSED"
    teach(ctx, "is ~/a.txt ok for the beer award", "Is ~/a.txt at most 750 words?")
    assert ask(ctx, "is ~/gone.txt ok for the beer award")["status"] != "PROPOSED"          # no such file


def test_words_greg_understands_by_himself_are_not_read_his_way(ctx):
    teach(ctx, "Give me an engineering brief on shop", "Give me an engineering brief on billing.")
    got = ask(ctx, "Give me an engineering brief on shop")
    assert got["status"] == "PROPOSED" and "wording" not in got and any("shop" in n for n in got["notes"])


def test_each_example_shown_to_him_is_one_greg_starts(ctx):
    for name in ("essay.txt", "lease.txt", "app.zip"):
        Path(ctx.read_roots[0], name).write_text("x\n")
    for sentence in EXAMPLES:
        assert ask(ctx, sentence.replace("(the 64 characters)", A).replace("(a repository)", "shop"))["status"] == "PROPOSED", sentence


# -- through the console, his signature and the body ------------------------------------------------------------------------------------

@pytest.fixture
def desk(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    for name in ("a.txt", "b.txt"):
        (data / name).write_text("words\n")
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    console = Console(home, key=key)
    server = serve(console, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    _enter(console, port)

    def tick():
        body.tick()
        clock.advance(1)

    def taught():
        return wordings.taught(body.journal)

    yield {"taught": taught, "home": home, "key": key, "body_id": body_id, "data": data, "body": body, "clock": clock, "console": console, "port": port, "tick": tick,
           "post": lambda path, **f: _post(port, path, {"csrf": console.csrf, **f})}
    _OWNER.pop(port, None)
    server.shutdown()
    server.server_close()
    body.close()


def _hidden(page, action, name):
    form = next(f for f in re.findall(r"<form[^>]*>.*?</form>", page, re.S) if f"{action}'" in f or f"{action}>" in f or f"{action} " in f)
    return html.unescape(re.search(rf"name='?{name}'? value='([^']*)'", form).group(1))


def test_he_says_it_another_way_once_signs_and_from_then_on_his_first_wording_works(desk):
    mine, other = (f"is {desk['data']}/{n} ok for the beer award" for n in ("a.txt", "b.txt"))
    _, page = desk["post"]("/ask", text=mine)
    assert "Say it again, another way" in page and "For example:" in page and "Remember how you first said it" not in page
    pid = _hidden(page, "/ask", "instead_of")
    url, page = desk["post"]("/ask", text=f"Is {desk['data']}/a.txt at most 750 words?", instead_of=pid)
    assert "Remember how you first said it?" in page and html.escape(mine) in page
    desk["post"]("/sign", proposal=url.rsplit("/", 1)[1], remember="yes")
    assert desk["taught"]() == []                                      # signed is not yet accepted: the body has not read it
    desk["tick"]()
    [taught] = desk["taught"]()
    assert taught["said"] == mine
    later = Console(desk["home"], key=desk["key"])                               # another day, another process: only the ledger remembers
    pid = later.ask(other)
    proposal = later.proposals[pid]["proposal"]
    assert proposal["status"] == "PROPOSED" and "b.txt" in json.dumps(proposal["spec"]["success_checks"])
    registered = len(desk["body"].journal.replay("mission.registered"))
    desk["tick"]()
    assert len(desk["body"].journal.replay("mission.registered")) == registered  # read, and still nothing runs without his signature
    later.sign_proposal(pid)
    desk["tick"]()
    assert len(desk["body"].journal.replay("mission.registered")) == registered + 1 and len(desk["taught"]()) == 1

    _, page = desk["post"]("/ask", text=other)
    assert "Your own wording" in page
    desk["post"]("/forget-wording", event_id=_hidden(page, "/forget-wording", "event_id"), proposal=_hidden(page, "/forget-wording", "proposal"))
    desk["tick"]()
    assert desk["taught"]() == [] and later.proposals[later.ask(other)]["proposal"]["status"] == "NO_ROUTE"


def test_signing_alone_teaches_nothing_and_nothing_is_offered_that_may_not_be_taught(desk):
    ask_, a, entries = desk["console"].ask, f"{desk['data']}/a.txt", desk["console"].proposals
    desk["console"].sign_proposal(ask_(f"Is {a} at most 750 words?", ask_(f"is {a} ok for the beer award")))
    desk["tick"]()
    assert desk["taught"]() == []
    plain = ask_(f"Is {a} at most 750 words?")
    refused = ask_(f"Is {a} at most 750 words?", ask_(f"stop the beer award thing with {a}"))
    after_a_draft = ask_(f"Is {a} at most 750 words?", plain)
    doubted = ask_(f"check {a} is under 750 words and if it is, post it to the council site")
    own_reading = ask_(entries[doubted]["proposal"]["reading"], doubted)
    assert entries[refused]["first"]["teachable"] is False and all(entries[p]["first"] is None for p in (plain, after_a_draft, own_reading))
    for pid in (plain, refused, after_a_draft, own_reading):
        with pytest.raises(ValueError):
            desk["console"].sign_proposal(pid, remember=True)
        assert "Sign, and remember" not in _get(desk["port"], f"/proposal/{pid}")
    assert "GREG will not remember" in _get(desk["port"], f"/proposal/{refused}")
    with pytest.raises(ValueError):
        desk["console"].forget_wording("evt-not-one-of-his")


def test_a_wording_he_taught_cannot_be_what_another_one_means(desk):
    ask_, a, entries = desk["console"].ask, f"{desk['data']}/a.txt", desk["console"].proposals
    desk["console"].sign_proposal(ask_(f"Is {a} at most 750 words?", ask_(f"is {a} ok for the beer award")), remember=True)
    desk["tick"]()
    second = ask_(f"is {a} ok for the beer award", ask_(f"beer award wise how is {a}"))
    assert entries[second]["proposal"]["status"] == "PROPOSED" and entries[second]["first"]["teachable"] is False


def test_ending_a_wording_says_nothing_against_the_mission_that_taught_it(desk):
    a = f"{desk['data']}/a.txt"
    desk["console"].sign_proposal(desk["console"].ask(f"Is {a} at most 750 words?", desk["console"].ask(f"is {a} ok for the beer award")), remember=True)
    desk["tick"]()
    [wording] = desk["taught"]()
    desk["console"].forget_wording(wording["event_id"])
    desk["tick"]()
    [critique] = [e.payload for e in desk["body"].journal.replay("critique.recorded")]
    assert desk["taught"]() == [] and critique["verdict"] == "note" and critique["target_event_id"] == wording["event_id"]          # a "reject" would withhold a procedure taught by that mission (greg/sop.py)
    assert wordings.ended({"verdict": "reject", "text": "wrong"}) and not wordings.ended({"verdict": "note", "text": "nice"}) and not wordings.ended({"verdict": "accept", "text": "yes"})


def test_after_two_tries_it_is_the_first_wording_that_is_remembered(desk):
    ask_, a = desk["console"].ask, f"{desk['data']}/a.txt"
    pid = ask_(f"Is {a} at most 750 words?", ask_(f"beer award wise how is {a}", ask_(f"is {a} ok for the beer award")))
    assert desk["console"].proposals[pid]["first"]["text"] == f"is {a} ok for the beer award"


def test_a_model_s_draft_cannot_stand_for_his_words(desk, monkeypatch):
    real = planner.propose
    monkeypatch.setattr(planner, "propose", lambda text, *a, **k: {**real(f"Is {desk['data']}/a.txt at most 750 words?", *a, **k), "origin": "model:x"} if "please model" in text else real(text, *a, **k))
    pid = desk["console"].ask("please model do the beer award thing", desk["console"].ask("the beer award thing"))
    assert desk["console"].proposals[pid]["proposal"]["status"] == "PROPOSED" and desk["console"].proposals[pid]["first"]["teachable"] is False


def test_the_contract_and_the_reader_agree_on_the_longest_wording():
    from greg.missions import MISSION_SCHEMA
    fields = MISSION_SCHEMA["properties"]["provenance"]["properties"]["wording"]["properties"]
    assert {f["maxLength"] for f in fields.values()} == {wordings.MOST}


def test_only_his_signature_teaches(desk, tmp_path):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    spec = desk["console"].proposals[desk["console"].ask(f"Is {desk['data']}/a.txt at most 750 words?")]["proposal"]["spec"]
    spec = {**spec, "provenance": {**spec["provenance"], "wording": {"said": "the usual thing", "means": "Give me an engineering brief on shop."}}}
    drop(desk["home"], signed(Ed25519PrivateKey.generate(), desk["body_id"], "MISSION", spec, now=desk["clock"].now))
    desk["tick"]()
    assert desk["taught"]() == []
    drop(desk["home"], signed(desk["key"], desk["body_id"], "MISSION", {**spec, "mission_id": "m:his-own"}, now=desk["clock"].now))
    desk["tick"]()
    assert [w["said"] for w in desk["taught"]()] == ["the usual thing"]
    assert "Wording you taught GREG" in _get(desk["port"], "/mc/command")
