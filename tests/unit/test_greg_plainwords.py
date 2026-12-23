"""More of the ways people ask for the jobs GREG already does, read whole or not at all. No model."""
from __future__ import annotations

import subprocess

import pytest

from greg import planner, plainwords

SHA = "ab" * 32
Q, F = plainwords.PHRASE, plainwords.FILE


@pytest.fixture
def ctx(tmp_path):
    for name in ("shop", "billing"):
        (tmp_path / name).mkdir()
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
    (tmp_path / "a.txt").write_text("words\n")
    return planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws")


def ask(words: str, ctx) -> dict:
    return planner.propose(words.replace("{a}", f"{ctx.read_roots[0]}/a.txt"), ctx)


def said(proposal: dict):
    """What the mission would do: the largest count, the phrases and whether they must be there, the note, or the change and its repository."""
    first = proposal["spec"]["strategies"][:1]
    if proposal["origin"] == "template:code-change":
        return next(n for n in proposal["notes"] if n.startswith("repository: "))[12:], first[0]["params"]["objective"]
    if proposal["origin"] == "template:workspace-note":
        return first[0]["params"]["content"].strip()
    checks = proposal["spec"]["success_checks"]
    if proposal["origin"] == "template:word-limit":
        return checks[0]["predicate"]["value"]
    return sorted({p for c in checks for p in c["sensor"]["params"]["phrases"]}), {c["predicate"]["value"] for c in checks}


# -- a limit on words -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words, most", [
    ("under 500 words", 499), ("fewer than a thousand words", 999), ("less than 250 words", 249), ("at most 1,500 words", 1500), ("no more than 300 words allowed", 300), ("within 2,000 words", 2000), ("up to 95 words", 95),
    ("800 words or less", 800), ("150 words tops", 150), ("250 words at the most", 250), ("the word limit is 650", 650), ("is it too long? the cap is 250 words", 250), ("a 500-word limit", 500), ("max 2k words", 2000), ("fit in five hundred words", 500),
    ("under two hundred and fifty words", 249), ("twelve hundred words max", 1200), ("can't be more than 500 words", 500), ("mustn't exceed 500 words", 500), ("Did it go over 1200 words?", 1200), ("is it over the 500-word limit?", 500), ("is it more than ninety-five words", 95)])
def test_a_limit_is_read_in_the_ways_people_write_one(words, most):
    assert [n for *_, n in plainwords.limits(words)] == [most]


@pytest.mark.parametrize("words", ["it must go over 1200 words", "make sure it runs over 500 words", "between 300 and 500 words", "at least 500 words", "the limit is 650", "does it need to be over 500 words", "is it over 500.5 words", "tell me if it goes over 500 words",
                                   "when it gets over 500 words", "500 words about the shop"])
def test_what_is_not_a_limit_or_is_the_other_way_round_is_not_read_as_one(words):
    assert plainwords.limits(words) == []


# -- whether a file says something ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words, absent", [
    (f"does {F} say {Q}", False), (f"is {Q} anywhere in {F}", False), (f"just check {F} for {Q}", False), (f"is {Q} still in {F} or not", False), (f"are {Q} and {Q} both in {F}", False),
    (f"is {Q} gone from {F}?", True), (f"{F} doesnt have {Q} in it", True), (f"{F} has neither {Q} nor {Q}", True), (f"neither {Q} nor {Q} is in {F}", True), (f"make sure {Q} isn't in {F}", True), (f"there should be no {Q} in {F}", True),
    (f"{F} has no mention of {Q}", True), (f"{Q} must never appear in {F}", True), (f"is {F} free of {Q}", True), (f"is {Q} no longer in {F}?", True),
    (f"isn't {Q} in {F}?", None), (f"{F} without {Q}", None), (f"is {Q} missing from {F}", None), (f"{F} should say only {Q}", None), (f"{F} says {Q} but not {Q}", None), (f"{F} has {Q} and doesn't have {Q}", None), (f"take {Q} out of {F}", None)])
def test_present_absent_or_left_open(words, absent):
    assert plainwords.absence(words) is absent


# -- notes and changes: the whole request, or nothing ---------------------------------------------------------------------------------

@pytest.mark.parametrize("words, note", [
    ("make a note that table 9 wobbles", "table 9 wobbles"), ("Can you take a note? The annual plan is 240 and the monthly one is 25", "The annual plan is 240 and the monthly one is 25"), ("note to self - linen supplier closes all of august", "linen supplier closes all of august"),
    ("pop this in a note for me, thanks: boiler in number 22 was fitted in 2019", "boiler in number 22 was fitted in 2019"), ("Jot this down: walk-in fridge was serviced on 12 March", "walk-in fridge was serviced on 12 March"),
    ("Could you write down for me that the spare key is with the neighbour? Cheers", "the spare key is with the neighbour"), ("new note. size 14 runs small", "size 14 runs small"), ("remember that Dr Okafor covers Thursdays", "Dr Okafor covers Thursdays")])
def test_a_dictated_note_is_written_as_he_said_it(ctx, words, note):
    proposal = ask(words, ctx)
    assert proposal["status"] == "PROPOSED" and said(proposal) == note, proposal
    assert proposal["spec"]["founder_expression"] == words and proposal["notes"][0] == f'read as: Make a note that says "{note}".'


@pytest.mark.parametrize("words", [
    "make a note that table 9 wobbles and remind me on friday", "make a note that table 9 wobbles. Also brief me on shop", "make a note that table 9 wobbles, actually no don't", "make a note every time a delivery is late", "make a note of that", "make a note of who calls today",
    "note to Dana: call me", "make a note for the plumber: gate code 4411", "don't make a note that table 9 wobbles", "make a note tomorrow that table 9 wobbles", "did you make a note that table 9 wobbles?", "make a note, please", "take the note down",
    "make a note that the client said \"no refunds\" twice", "make a note that table 9 wobbles, in Spanish"])
def test_a_note_with_anything_more_in_it_is_asked(ctx, words):
    assert ask(words, ctx)["status"] != "PROPOSED"


def test_words_that_may_be_something_to_look_up_are_offered_and_not_started(ctx):
    proposal = ask("write down the PRs failing on shop", ctx)
    assert proposal["status"] == "NEEDS_INPUT" and "spec" not in proposal
    proposal = ask("jot down order 40m natural linen", ctx)
    assert proposal["status"] == "NEEDS_INPUT" and proposal["reading"] == 'Make a note that says "order 40m natural linen".' and "look nothing up" in proposal["questions"][0]
    assert said(ask(proposal["reading"], ctx)) == "order 40m natural linen"


@pytest.mark.parametrize("words, repository, change", [
    ("In shop, make the checkout button green.", "shop", "make the checkout button green"), ("shop repo: sizes in the dropdown should go XS to XL, not alphabetical", "shop", "sizes in the dropdown should go XS to XL, not alphabetical"),
    ("billing should round invoice totals to two decimals, get that done pls", "billing", "round invoice totals to two decimals"), ("I want the shop code to refuse orders with a quantity of zero", "shop", "refuse orders with a quantity of zero"),
    ("Hi! Could somebody add a phone number field to the booking form in the shop code? Thank you", "shop", "add a phone number field to the booking form"), ("remove the fax number from the footer, shop repo", "shop", "remove the fax number from the footer"),
    ("Would you send a worker to billing to put the tenant's name at the top of every receipt?", "billing", "put the tenant's name at the top of every receipt"), ("Have a coder work on billing: change the late fee from 5% to 3%.", "billing", "change the late fee from 5% to 3%"),
    ("fix the typo \"recieved\" on the payment page of billing", "billing", "fix the typo \"recieved\" on the payment page"), ("in the shop app, stop the cart from emptying itself", "shop", "stop the cart from emptying itself")])
def test_a_change_named_the_other_way_round_reaches_the_coding_worker_in_his_words(ctx, words, repository, change):
    proposal = ask(words, ctx)
    assert proposal["status"] == "PROPOSED" and said(proposal) == (repository, change), proposal
    assert proposal["spec"]["founder_expression"] == words and proposal["notes"][0].startswith("read as: Change ")


@pytest.mark.parametrize("words", [
    "In shop, make the checkout button green and tell Dana", "in shop fix the header and then deploy it", "In shop, make the checkout button green tomorrow", "don't add a button to shop", "tell Marco to add a button to shop", "move the header from billing to shop",
    "add a button to shop and billing", "change the locks on the shop", "put the new stock in shop", "shop: open PRs", "fix it in shop", "shop should open at 9 on Sundays", "add shop to my daily brief", "remove billing from the brief", "stop the daily brief on shop",
    "In shop, make the checkout button green once Ana approves", "In shop, make the checkout button green. Actually no.", "did you make the checkout button green in shop?", "how do I make the checkout button green in shop?", "if I made the button green in shop, would it sell more?"])
def test_a_change_that_says_more_or_is_not_about_code_does_not_start(ctx, words):
    proposal = ask(words, ctx)
    assert proposal["status"] != "PROPOSED" or proposal["origin"] == "template:engineering-brief", proposal


# -- through the planner: ordinary words, every one accounted for --------------------------------------------------------------------

@pytest.mark.parametrize("words, means", [
    ("is {a} 800 words or less? yes or no", 800), ("word limit is 650 on {a}, does it fit", 650), ("Did {a} go over 1200 words?", 1200), ("Would you mind telling me if {a} stays within 2,000 words?", 2000), ("has {a} got fewer than a thousand words", 999), ("{a} is 150 words tops, right?", 150),
    ("is \"quiet hours\" anywhere in {a}", (["quiet hours"], {True})), ("any \"no pets\" in {a}?", (["no pets"], {True})), ("look for \"24 hours notice\" in {a}, is it there", (["24 hours notice"], {True})), ("Are \"x y\" and \"z w\" both in {a}, word for word?", (["x y", "z w"], {True})),
    ("I'm after three exact phrases in {a}: \"quiet hours\", \"subletting\" and \"first of the month\". Are they all there?", (["first of the month", "quiet hours", "subletting"], {True})), ("Does {a} say anything about \"pets\"?", (["pets"], {True})),
    ("is \"lorem ipsum\" gone from {a}?", (["lorem ipsum"], {False})), ("I hope \"painless\" isn't in {a}, can you look?", (["painless"], {False})), ("Just making sure: {a} has neither \"free of charge\" nor \"unlimited\" in it, correct?", (["free of charge", "unlimited"], {False}))])
def test_ordinary_words_for_a_limit_or_a_search_start_that_mission(ctx, words, means):
    proposal = ask(words, ctx)
    assert proposal["status"] == "PROPOSED" and said(proposal) == means, proposal


@pytest.mark.parametrize("words", [
    "get {a} down to 800 words or less", "is {a} 800 words or less? if not, trim it", "{a}: 800 words or less by friday please, start a draft", "Does {a} have at least 800 words", "put \"no smoking\" in {a}", "take \"late fee\" out of {a}", "is \"x y\" in {a} more than twice",
    "is \"x y\" or \"z w\" in {a}", "is \"x y\" in {a} and in the other contract", "why is \"x y\" in {a}", "is \"x y\" in the second half of {a}", "I'm after two phrases in {a}: \"quiet hours\", \"subletting\" and \"rent\""])
def test_what_the_mission_would_not_do_is_asked_and_never_one_tap_away(ctx, words):
    proposal = ask(words, ctx)
    assert proposal["status"] != "PROPOSED" and "reading" not in proposal, proposal


def test_a_route_that_already_knew_the_words_is_not_changed(ctx):
    for words, origin in (("Is {a} under 500 words?", "template:word-limit"), ("Confirm {a} mentions \"no pets\".", "template:file-search"), ("Make a note that says \"call Ana\".", "template:workspace-note"), ("Fix shop: the login page is slow", "template:code-change")):
        proposal = ask(words, ctx)
        assert proposal["status"] == "PROPOSED" and proposal["origin"] == origin and not any(n.startswith("read as") for n in proposal["notes"]), proposal
