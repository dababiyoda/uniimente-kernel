"""GREG's keyword routes start a mission only when every word of the request is accounted for; anything else is read back. No model."""
from __future__ import annotations

import json
from pathlib import Path
import random
import re
import subprocess

import pytest

from acceptance.closure_trial import generate
from greg import planner, wordgate

SHA = "ab" * 32
FILES = ("a.txt", "b.exe", "SHA256SUMS")


@pytest.fixture
def ctx(tmp_path):
    for name in ("shop", "billing"):
        (tmp_path / name).mkdir()
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
    for name in FILES:
        (tmp_path / name).write_text("words\n")
    return planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws")


def ask(words: str, ctx) -> dict:
    root = ctx.read_roots[0]
    return planner.propose(words.replace("{a}", f"{root}/a.txt").replace("{b}", f"{root}/b.exe").replace("{s}", f"{root}/SHA256SUMS").replace("{SHA}", SHA), ctx)


# -- what must not start -----------------------------------------------------------------------------------------------------

DROPS = [
    # a brief: something left out, ended, refused, timed, added, unknown, or not about code at all
    "Give me a brief on every repo except billing", "brief me on everything but billing please", "stop the daily brief", "don't send me the morning brief any more",
    "Every Friday give me an engineering brief on shop", "Give me an engineering brief on shop every morning at 7", "brief me on PR 12 in shop", "brief me on shop until the launch", "give me an engineering brief on shop unless nothing changed",
    "Give me a brief on shop and then fix whatever tests are failing", "are there any open pull requests on billing older than two weeks? if so close them", "brief on the warehouse repo please", "brief me on the coffee-shop PRs",
    "give me a brief on shop but leave out anything Jen did", "Can you get me a brief on how shop compares with what our competitors are doing", "Write a brief thank-you to the electrician, he fixed the shop lights on a Sunday",
    "Need a brief for tomorrow's meeting with the insurance adjuster, the main thing is the water damage in the back room", "check with Ana whether the shop keys were returned",
    "no brief today", "I fixed the failing checks on shop", "The failing checks on shop are fixed now", "Open a PR in shop", "merge the open PRs in shop", "please review and merge the PRs on shop", "brief on shop and email it to Dana",
    "Brief me on shop. Dana wants a copy too.", "Give me an engineering brief on shop. In Spanish.", "Every morning brief me on shop. Weekends excluded.", "Every morning brief me on shop. Not on Sundays.", "Every day this week give me a brief on shop",
    "Every morning for the next two weeks brief me on shop", "is the brief on shop ready?", "what is a PR", "everything, no billing: brief", "not a daily brief, just once: shop", "Every morning I drink coffee. Any failing checks on shop?",
    "Why did I not get the daily brief?", "brief me on shop and don't touch billing", "Give me a brief on shop and billing, not billing actually", "Brief me on shop tomorrow", "brief me on shop when the build is done",
    "Open the failing PRs on shop", "Pass the failing checks on shop", "Decide on the stale PRs in shop", "Let me know if any checks fail on shop", "Did the morning brief fail?", "brief me on one of my repos", "Every morning brief me on shop. We stopped that.",
    "Every morning brief me on shop. Cancel that.", "turn off the daily brief", "kill the daily brief on shop", "mute the daily brief on shop", "zap the daily brief on shop",
    # one file against its digest: the opposite, another act, an open case, another day
    "Check {b} is {SHA} and archive it", "Verify and archive {b} {SHA}", "Can you download {b} and check it against {SHA}", "Verify {b} against {SHA} and copy it here", "Correct {b} to match {SHA}",
    "Verify {b} is {SHA}, and if it is, install it on the front desk machine", "The old installer was {SHA}. Make sure {b} is NOT that one", "Make sure {b} isn't {SHA}", "{b} must not match {SHA}", "{b} should be anything except {SHA}",
    "Rule out that {b} is {SHA}", "Verify {b}. Not against {SHA}, that's for the mac version", "{b} should no longer be {SHA}, they told me they replaced it. Did they?", "every friday check {b} still matches {SHA}",
    "Can you check {b} against {SHA} and let Priya know by email either way?", "I can't remember if {SHA} is for the installer or the release file. Is {b} ok to open?", "Don't verify {b} against {SHA} yet", "I verified {b} against {SHA} already",
    "Every morning verify {b} against {SHA}", "Download {b} from the vendor, the sha256 is {SHA}", "copy {b} and verify it, {SHA}", "Is {SHA} listed in {s}?",
    # one file and a number of words
    "summarise {a} in under 200 words please", "Each paragraph of {a} should be under 100 words. Can you check?", "is {a} under 500 words not counting the footnotes", "{a} must not be under 500 words", "is {a} at most 500 words and spelled right?",
    "Check {a} is under 500 words and document it", "fit {a} in under 100 words", "explain {a} in under 100 words", "Is {a} under 500 words? what should i cut", "{a} is too long, get it to at most 500 words by tonight", "Every morning check {a} is under 500 words", "Is {a} under 500 words? If so email it to the board.",
    # one file and a phrase
    "does {a} contain \"30 days\" or \"60 days\"?", "see if {a} mentions \"earthquake\" more than once", "Make sure {a} contains \"no pets\" - if its missing please add it at the end", "Does {a} mention \"subletting\"? If it does tell me what the penalty is",
    "make sure {a} avoids mentioning \"cheap\"", "{a} fails to mention \"deposit\"", "{a} contains \"rent\". It should be \"fee\".", "{a} mentions \"rent\" and it should say \"fee\"", "Include \"deposit\" in {a}",
    "Can you include \"deposit\" in {a}?", "Could you please mention \"deposit\" in {a}", "Does {a} mention \"rent\" and text it to me", "delete every mention of \"x\" from {a}",
    # coding work
    "update shop: the awning is ripped again", "Fix billing: Mrs. Alvarez was charged twice", "Update billing: Mrs. Alvarez wants her invoices by mail from now on", "change shop: actually no, don't change anything", "Fix shop: the login page. Scrap that.", "Fix shop: why is the login page slow?",
    "Fix shop: the login page is slow, and tell Marco when it's done", "Fix shop: the login page is slow. Then deploy it.", "Fix shop: the checkout form and do the same in billing", "Fix shop: the login page. Also fix billing: the totals.",
    "Fix shop: the login page tomorrow, not today", "Fix shop: Marco is already fixing the login page", "Fix shop: the login page by Friday", "Improve the shop repo: tests. On second thought leave it.",
    # notes
    "don't write down \"the milk is off\"", "delete the note that says \"old gate code\"", "Remember when we talked about \"the big account\"?", "Make a note \"order filters\" and remind me on Friday", "Make a note for the plumber: \"gate code 4411\"",
    "Note \"call Dana\" and text it to Marcus", "Remember that Dana's birthday is \"June 3\"",
    "Take down the note \"old gate code\"", "Which note says \"old gate code\"?", "Text me a note \"call Dana\"", "Make a note and text me \"call Dana\"", "undo the note that says \"x\""]


@pytest.mark.parametrize("words", DROPS)
def test_no_mission_starts_with_a_part_of_the_request_dropped(ctx, words):
    proposal = ask(words, ctx)
    assert "spec" not in proposal, proposal
    if proposal.get("reading"):                         # what he can send back is a plain sentence that starts, and the question shows it
        again = planner.propose(proposal["reading"], ctx)
        assert again["status"] == "PROPOSED" and proposal["reading"] in proposal["questions"][0], again


def test_the_unread_words_are_quoted_back(ctx):
    for words, named in (("brief on shop and email it to Dana", "email it to Dana"), ("Is {a} under 500 words? what should i cut", "what should i cut"), ("Make a note \"order filters\" and remind me on Friday", "remind me on Friday"),
                         ("Every morning brief me on shop. Not on Sundays.", "Not on Sundays"), ("Is {a} under 500 words? It\u2019s for the school paper.", "It\u2019s for the school paper")):
        assert named in ask(words, ctx)["questions"][0], ask(words, ctx)


# -- what must still start ---------------------------------------------------------------------------------------------------

STARTS = [
    "Give me an engineering brief on shop.", "Every morning tell me what needs my attention", "Brief me on shop, please and thank you", "Good morning GREG, brief please", "Give me a brief on my repos", "brief on shop, thanks!",
    "Could you give me a quick engineering brief on shop when you get a chance?", "Give me today's brief", "Any PRs waiting on me?", "Are any checks failing on billing right now?", "Is CI green on shop?", "Give me a daily brief",
    "Every morning, brief me on shop and billing", "Nightly brief on shop please", "Brief me on shop's pull requests", "brief me on the shop repo and the billing repo", "What's going on with shop's open PRs?", "Did anything break overnight? Check CI.",
    "check my repos", "Can you brief me on both?", "Tell me which checks are failing", "Let me know if CI is broken", "shop brief", "ci status", "Every morning tell me which of my pull requests are failing checks and what is stale.",
    "No rush, brief me on shop when you can", "Just brief me on shop", "brief on shop and also billing", "brief on all of them", "brief on my two repositories", "Dana cancelled so I have time, brief me on shop", "Which tests are failing on shop?",
    "Is {a} under 500 words?", "Please check that {a} is under 500 words", "Is {a} under 500 words or not?", "Tell me if {a} is under 400 words", "{a} has to be under 2000 words, can you check?", "My son's essay {a} has to be under 500 words, is it?",
    "Confirm {a} has at most 900 words and file a record.", "Confirm {a} has at most 900 words. File a record.", "Is `{a}` under 500 words?", "Count {a}: at most 500 words?", "Is {a} under 500 words yet?",
    "Verify {b} against SHA-256 {SHA}", "Does {SHA} match {b}?", "{SHA}  {b}", "Please verify {b} (sha256: {SHA})", "SHA256 ({b}) = {SHA}", "sha256sum of {b} should be {SHA}", "The last download was corrupt. Is {b} fine now? {SHA}",
    "Verify {b} against SHA-256 {SHA} and file a verification record.", "Does {b} really have checksum {SHA}? Record it if so.", "Check that {b} matches the published sha256 {SHA}.", "Verify {b} against {s}, which says {SHA}", "Check {b} is {SHA}, I got it from https://example.com/b.exe",
    "Does {a} mention \"no pets\"?", "Does {a} contain the words \"early termination\" and \"penalty\"?", "Check that {a} never mentions \"FATAL\" or \"ledger corrupt\"", "Make sure {a} doesn't mention \"exclusive\"", "Is \"ERROR\" included in {a}",
    "Does {a} mention \"arbitration\"? The old version did.", "{a} should not contain \"password\"",
    "Improve shop: the checkout button does nothing on phones", "Grab me a brief on shop", "fix shop: hero image too big", "Change shop code: the awning text", "fix shop: null pointer on startup", "fix shop: users can't upload photos", "fix shop: the css is broken on Safari. Don't touch anything else.",
    "fix shop: tests fail when the user has not yet logged in", "fix shop: the login page says \"never mind\" instead of \"cancel\"", "fix shop: webhook fires twice", "fix the shop repo: discount applied twice", "fix shop: rename Basket to Cart in the docs",
    "Improve shop code: when a file is missing the planner crashes", "fix shop code: should not crash on a missing file", "Improve shop code: does not recover after a torn ledger write", "Improve shop code: can not parse dates written as 3 March", "Improve shop code: retry the appraisal and wait for the lock",
    "Improve shop code: let the console pause and cancel missions", "Improve shop code: the reminder due tomorrow is shown as late", "Improve the shop repo: add merge and release commands to the cli",
    "Make a note that says \"the milk is off\"", "Can you note \"gate code 4411\"?", "Note to self: \"order filters\"", "Please remember \"the wifi password is on the fridge\"", "make a note, \"call the bank\", thanks", "Take this note: \"call the bank\"", "take down this note: \"call the bank\"", "Note \"don't call Marcus before noon\""]


@pytest.mark.parametrize("words", STARTS)
def test_an_ordinary_request_still_starts_at_once(ctx, words):
    proposal = ask(words, ctx)
    assert proposal["status"] == "PROPOSED", proposal


def test_every_sentence_the_closure_trial_uses_still_starts(tmp_path):
    """The controlled sentences the whole-mission trial types, for the scored seed and two more. A reader found that two of the three checksum
    sentences, one of them GREG's own, were asked about after the gate was added: 13 of the 78 worded requests of the scored seed."""
    asked, tried = [], 0
    for seed in ("143c31729e36176d34be5dccb60066a28da38fe8", "1", "2"):
        source = tmp_path / seed
        source.mkdir()
        here = planner.PlannerContext(read_roots=(str(source),), capabilities=[], workspace=tmp_path / "ws")
        for item in (i for block in generate.draw(seed) for i in block["items"] if i["family"] in ("verify", "words", "search")):
            for name, how in item["files"].items():
                (source / name).write_bytes(random.Random(how["random"]).randbytes(how["size"]) if "random" in how else how["text"].encode())
            tried += 1
            proposal = planner.propose(item["words"].replace("{SRC}", str(source)), here)
            asked += [] if proposal["status"] == "PROPOSED" else [proposal]
    assert tried > 90 and not asked, (tried, len(asked), asked[:2])


@pytest.mark.parametrize("words, noted", [
    ("Verify {b} against SHA-256 {SHA}. Dana sent it over last night.", "Dana sent it over last night"), ("My laptop died. Is {a} at most 500 words?", "My laptop died"), ("Brief me on shop.", "")])
def test_a_sentence_that_tells_what_happened_does_not_stop_it_and_is_named(ctx, words, noted):
    proposal = ask(words, ctx)
    notes = " ".join(proposal.get("notes", []))
    assert proposal["status"] == "PROPOSED" and noted in notes and ("not part of this mission" in notes) is bool(noted), proposal


def test_a_mission_that_repeats_says_so_and_one_that_does_not_is_not_daily(ctx):
    daily = ask("Every morning brief me on shop", ctx)
    assert any("repeats every day until you end it" in n for n in daily["notes"]) and daily["spec"]["closure"]["kind"] != "bounded"
    for words in ("What's failing in the nightly checks on shop", "Brief me on shop"):
        assert ask(words, ctx)["spec"]["closure"]["kind"] == "bounded"


# -- what he can send back ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("words, reading", [
    ("Every morning give me a brief on all my repos except billing", "Every morning give me an engineering brief on shop."), ("Brief me on shop, not billing", "Give me an engineering brief on shop."),
    *[(words, "Give me an engineering brief on shop.") for words in ("brief on my repos, exclude billing", "Give me an engineering brief. Drop billing from it.", "brief on my repos, remove billing", "brief on my repos, omit billing", "brief on my repos, never billing",
                                                                     "brief on my repos save for billing", "brief on my repos minus billing")],
    ("Billing can wait, brief me on shop", "Give me an engineering brief on shop."),
    ("brief on shop, then billing", "Give me an engineering brief on shop and billing."),
    ("Is {a} at most 500 words? It's for the school paper.", "Is {a} at most 500 words?"), ("I want to be sure {b} is really {SHA} before I open it", "Verify {b} against SHA-256 {SHA}."),
    ("Does {a} mention \"no pets\"? We have a dog.", "Confirm {a} mentions \"no pets\"."), ("Make a note for the plumber: \"gate code 4411\"", "Make a note that says \"for the plumber: gate code 4411\"."),
    ("Remember that Dana's birthday is \"June 3\"", "Make a note that says \"Dana's birthday is June 3\"."), ("update shop: the awning is ripped", 'Change shop code: "the awning is ripped"'),
    ("{SHA} - thats the checksum they emailed me for {b}. does the file ive got match it or not", "Verify {b} against SHA-256 {SHA}."), ("Never mind yesterday, brief me on shop", "Give me an engineering brief on shop."),
    ("Watch shop for failing checks", "Give me an engineering brief on shop."), ("Have a note ready: \"call Dana at 5\"", "Make a note that says \"call Dana at 5\".")])
def test_the_plain_sentence_offered_is_what_he_asked_and_starts(ctx, words, reading):
    root = ctx.read_roots[0]
    reading = reading.replace("{a}", f"{root}/a.txt").replace("{b}", f"{root}/b.exe").replace("{SHA}", SHA)
    assert ask(words, ctx).get("reading") == reading and planner.propose(reading, ctx)["status"] == "PROPOSED"


@pytest.mark.parametrize("words", [
    "Make sure {b} isn't {SHA}", "{b} should be anything except {SHA}", "summarise {a} in under 200 words please", "{a} must not be under 500 words", "stop the daily brief", "{a} fails to mention \"deposit\"", "does {a} contain \"30 days\" or \"60 days\"?",
    "turn off the daily brief", "kill the daily brief on shop", "zap the daily brief on shop", "Every morning brief me on shop. Cancel that.", "delete every mention of \"x\" from {a}", "undo the note that says \"x\"", "take the note \"x\" down",
    "brief on the warehouse repo please", "Don't verify {b} against {SHA} yet", "merge the open prs on shop", "brief me on shop, on second thought skip it", "change shop: actually no, don't change anything", "tell me if {a} is under 300 words, but only once ive finished it"])
def test_a_request_that_may_mean_the_opposite_is_not_given_a_reading_to_accept(ctx, words):
    proposal = ask(words, ctx)
    assert proposal["status"] == "NEEDS_INPUT" and "reading" not in proposal and proposal["questions"][0], proposal


# -- requests other agents wrote as things that need a question ----------------------------------------------------------------

def test_no_request_that_needs_a_question_becomes_a_mission_and_what_is_offered_means_what_its_author_wrote(tmp_path):
    """The 352 practice requests of ``wordgate_pool.json`` (written by other AI agents, not by people), through GREG's keyword routes, no model.
    96 of them should get a question; on the line before this gate, 25 of those started a mission and so did 15 of the others with another
    meaning. The price is here too: 63 of the 256 clear ones used to start at once, each a request inside a story. Now none does; 43 of the 63
    are offered back in one sentence, exactly right, and 20 have to be asked again."""
    pool = json.loads(Path(__file__).with_name("wordgate_pool.json").read_text())
    offered = 0
    for case in pool:
        words, right = case["words"], " ".join(case.get("right") or [])
        for path in sorted({p.rstrip(".:") for p in wordgate.A_PATH.findall(words)}, key=len, reverse=True):
            name = path.rpartition("/")[2]
            if "." in name:
                (tmp_path / name).write_text("words\n")
                words, right = words.replace(path, str(tmp_path / name)), right.replace(path, str(tmp_path / name))
        named = re.match(r"(?:Every morning give|Give) me an engineering brief on (.+)\.$", right)
        names = [n.rstrip("/").rpartition("/")[2] for n in re.split(r",\s*(?:and\s+)?|\s+and\s+", named[1])] if named else ["shop", "billing"]
        here = planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws", repositories={n: {"path": str(tmp_path), "github": None} for n in names})
        proposal = planner.propose(words, here)
        if proposal["origin"] not in {*wordgate.KINDS, "template:code-change"}:
            continue
        if "spec" in proposal or right and proposal.get("reading"):
            assert right, (case["id"], proposal["origin"], words)
            meant = planner.propose(right, here)["spec"]["success_checks"]
            assert (proposal.get("spec") or planner.propose(proposal["reading"], here)["spec"])["success_checks"] == meant, (case["id"], words)
            offered += 1
    assert len(pool) == 352 and sum("ask" in case for case in pool) == 96 and offered >= 35, offered


def short_requests(home: Path) -> list[tuple[str, dict]]:
    """The 342 short practice requests of ``wordgate_short.json`` (written by another AI agent), each with what GREG answers, no model."""
    (home / "docs").mkdir(parents=True)
    for name in ("server.log", "tool.tar.gz", "essay.txt", "report-old.md", "tool.tar.gz.sha256", "memo.txt", "plan.md", "notes.txt", "SHA256SUMS", "report.md", "draft.md", "lease.txt", "draft-v1.md"):
        (home / "docs" / name).write_text("some plain words\n")
    github = {"src/kernel": "dababiyoda/kernel", "src/DALEOBANKS": "dababiyoda/DALEOBANKS", "src/WealthMachineIntelligence": "dababiyoda/WealthMachineIntelligence", "work/shop": "acme/shop", "work/billing": "acme/billing"}
    for place in github:
        (home / place).mkdir(parents=True)
    (home / "src/kernel/greg").mkdir()
    (home / "src/kernel/greg/body.py").write_text("")
    sees = {"organs": [p for p in github if p.startswith("src")], "shop": [p for p in github if p.startswith("work")], "one": ["src/kernel"], "none": []}
    known = {kind: planner.PlannerContext(read_roots=(*(str(home / p) for p in places), str(home / "docs")), capabilities=[], workspace=home / "ws",
                                          repositories={p.partition("/")[2]: {"path": str(home / p), "github": github[p]} for p in places}) for kind, places in sees.items()}
    return [(case["words"], planner.propose(case["words"], known[case["sees"]])) for case in json.loads(Path(__file__).with_name("wordgate_short.json").read_text())]


def test_most_short_requests_still_start_at_once(tmp_path, monkeypatch):
    """On the line before the gate (a219c612) 318 of these 342 started, some of them with a part dropped."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    got = [proposal["status"] for _, proposal in short_requests(tmp_path / "home")]
    assert (len(got), got.count("PROPOSED"), got.count("NEEDS_INPUT")) == (342, 233, 100)


# -- which words name a brief, a file, a repository ----------------------------------------------------------------------------

@pytest.mark.parametrize("words, brief", [
    ("Check my essay at /x/essay.txt pls, it has to be 750 words or less", False), ("Look into the market for cold delivery. Give me sources so I can check it.", False),
    ("Give me a brief summary of this contract", False), ("Write them a brief email", False), ("check the lease before we sign", False),
    ("Give me a brief on shop", True), ("Which checks are failing?", True), ("Every morning tell me what needs my attention", True),
    ("check the shop repo", True), ("check my repos", True), ("every morning check my repos", True), ("check on shop and billing", True), ("give me a brief summary of my repos", True), ("give me a brief overview of shop", True),
    ("are the checks ok on shop?", True), ("how are the checks on shop", True), ("checks on shop are red", True), ("what checks did not pass", True), ("daily check on shop", True), ("brief note on shop", True),
    ("check my projects every morning", True), ("check everything", True), ("check both", True), ("daily brief summary", True), ("brief overview of everything", True), ("Any failing unit tests on shop?", True), ("Give me an engineering brief for the team on shop", True)])
def test_check_alone_does_not_ask_for_an_engineering_brief_and_repository_requests_do(ctx, words, brief):
    assert (planner.propose(words, ctx).get("origin") == "template:engineering-brief") is brief


def test_a_bare_check_is_a_guess_that_says_so_and_is_not_one_tap_away(ctx):
    asked = planner.propose("check the lease before we sign", ctx)
    assert asked["status"] == "NEEDS_INPUT" and "reading" not in asked and "Nothing else you wrote would be done" in asked["questions"][0]
    assert planner.propose(asked["questions"][0].rpartition("send: ")[2], ctx)["origin"] == "template:engineering-brief"
    assert planner.propose("Check the numbers for shop", ctx)["reading"] == "Give me an engineering brief on shop."          # he named it
    assert planner.propose("Write them a brief email", ctx)["status"] == "NO_ROUTE"


@pytest.mark.parametrize("words, names", [
    ("brief me on github.com/acme/shop", "shop"), ("brief me on https://github.com/acme/shop/pulls", "shop"), ("engineering brief on shop#12", "shop"), ("engineering brief on shop\u2019s PRs", "shop"), ("brief on shop/billing", "shop, billing"),
    ("engineering brief on acme-web", "billing"), ("Give me an engineering brief on shop.", "shop")])
def test_a_repository_is_its_whole_name_a_link_or_its_name_on_github(tmp_path, words, names):
    known = planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws", repositories={
        "shop": {"path": str(tmp_path / "shop"), "github": "acme/shop"}, "billing": {"path": str(tmp_path / "billing"), "github": "acme/acme-web"}, "engine": {"path": str(tmp_path / "engine"), "github": None}})
    assert planner.propose(words, known)["notes"][0] == f"repositories: {names} (named in your request)"


def test_two_files_are_a_question_and_a_file_of_checksums_is_not_a_second_file(ctx):
    root = ctx.read_roots[0]
    for words in ("Is '{a}' or '{b}' under 300 words?", "never mind {a}: is {b} under 300 words?", "Do {a} and {b} mention \"deposit\"?"):
        assert ask(words, ctx)["status"] == "NEEDS_INPUT" and "2 files" in ask(words, ctx)["questions"][0]
    asked = planner.propose(f"Is {root}/a.txt under 500 words, and shorter than {root}/gone.txt?", ctx)
    assert asked["status"] == "NEEDS_INPUT" and f"cannot read {root}/gone.txt" in asked["questions"][0]


def test_a_path_too_long_to_exist_is_a_question_and_not_a_crash(ctx):
    for path in ("/srv/" + "a" * 300 + ".txt", ctx.read_roots[0] + "/" + "a" * 300 + ".txt"):
        for words in (f"Is {path} under 500 words?", f"Verify {path} against SHA-256 {SHA}", f"Does {path} mention \"x\"?"):
            assert planner.propose(words, ctx)["status"] in ("NEEDS_INPUT", "NO_ROUTE")


def test_a_pdf_is_held_to_the_same_account_as_a_text_file(ctx):
    pdf = Path(ctx.read_roots[0]) / "c.pdf"
    pdf.write_bytes(b"%PDF-1.4\n1 0 obj\n<</Type/Catalog>>\nendobj\nstartxref\n0\n%%EOF\n")
    assert planner.propose(f'Does {pdf} mention "no pets"?', ctx)["origin"] == "template:document-phrase"
    assert planner.propose(f'Does {pdf} mention "no pets"?', ctx)["status"] == planner.propose(f'Confirm {pdf} never mentions "a" or "b".', ctx)["status"] == "PROPOSED"
    for words in ('Does {c} mention "no pets" and email the answer to Dana', 'Every morning check {c} mentions "rent"', '{c} fails to mention "deposit"'):
        asked = planner.propose(words.replace("{c}", str(pdf)), ctx)
        assert asked["status"] == "NEEDS_INPUT" and "spec" not in asked, asked


def test_two_digests_are_a_question(ctx):
    asked = ask("Verify {b}. Old value {SHA}, new value " + "cd" * 32, ctx)
    assert asked["status"] == "NEEDS_INPUT" and "You gave 2 SHA-256 values" in asked["questions"][0]


def test_a_portfolio_question_with_a_rule_in_it_is_not_passed_over(ctx):
    asked = planner.propose("Offer1 earns 9000. Platform costs 4000. Offer1 needs Platform. Which should I build if I can only spend 3000?", ctx)
    assert asked["status"] == "NEEDS_INPUT" and "only spend 3000" in " ".join(asked["questions"])


def test_a_request_the_gate_cannot_check_is_asked_about_and_never_started(ctx, monkeypatch):
    monkeypatch.setattr(wordgate, "_judged", lambda *a, **k: (_ for _ in ()).throw(ValueError("x")))
    asked = ask("Is {a} under 500 words?", ctx)
    assert asked["status"] == "NEEDS_INPUT" and "could not check" in asked["questions"][0] and "spec" not in asked


# -- what a reader found in 1,218 requests of their own, after four sealed sets had not (2026-12-23) -----------------------------

@pytest.mark.parametrize("words", [
    "the daily brief on shop is broken", "what's wrong with the daily brief on shop", "how's the daily brief on shop doing", "give the daily brief on shop a break", "pass on the daily brief on shop", "what is a daily brief on shop",
    "who's on the daily brief on shop", "the daily brief on shop can go", "i'm done with the daily brief on shop", "hold off on the daily brief on shop", "put the daily brief on shop on hold", "drop shop from the daily brief",
    "why am i getting a daily brief on shop", "is the daily brief on shop still running", "make the daily brief on shop shorter", "check everything except shop", "stop the daily check on shop", "don't check shop", "no brief summary of shop please"])
def test_words_about_the_brief_he_has_neither_start_one_nor_offer_one(ctx, words):
    asked = ask(words, ctx)
    assert asked["status"] == "NEEDS_INPUT" and "spec" not in asked and "reading" not in asked, asked


@pytest.mark.parametrize("words", [
    "When it's finished, see if {a} is under 500 words", "once the download is done, check {b} is {SHA}", "see if {a} is under 500 words tomorrow", "every monday at 7am check {a} is under 500 words", "Verify {b} against {SHA} at 3pm", "Make a note \"x y\" tomorrow",
    "brief me on shop when the build is done", "Does {a} mention \"no pets\"? What does that mean for us?",
    "i want a brief on billing but the card payments work has to be merged first", "how long would it take you to check something the size of {a} against {SHA}?",
    "What does it actually prove if {b} has the checksum {SHA}?"])
def test_another_time_or_a_question_after_it_is_shown_and_not_one_tap_away(ctx, words):
    asked = ask(words, ctx)
    assert asked["status"] == "NEEDS_INPUT" and "reading" not in asked and "GREG's reading: " in asked["questions"][0], asked


@pytest.mark.parametrize("words", [
    "I have a meeting at 3pm. Is {a} under 500 words?", "It's due on Friday. Is {a} under 500 words?", "I need to submit it tonight, is {a} under 500 words", "Before my call at 10, does {a} mention \"no pets\"?",
    "Does {a} mention \"no pets\"? Our landlord, who is 78 and lovely, says so."])
def test_a_time_or_a_person_in_the_story_leaves_the_plain_sentence_one_tap_away(ctx, words):
    asked = ask(words, ctx)
    assert asked["status"] == "NEEDS_INPUT" and ask(asked["reading"], ctx)["status"] == "PROPOSED", asked


@pytest.mark.parametrize("words", ["daily brief on shop, stop", "brief me on shop, nvm", "brief me on shop. wrong chat", "daily brief on shop? no thanks", "brief on shop: pass", "brief me on shop. not yet"])
def test_a_few_words_after_the_request_may_take_it_back_so_the_sentence_is_shown_and_not_one_tap_away(ctx, words):
    asked = ask(words, ctx)
    assert asked["status"] == "NEEDS_INPUT" and "reading" not in asked and "me an engineering brief on shop." in asked["questions"][0], asked


@pytest.mark.parametrize("words", [
    "brief me on shop in the morning", "failing checks on shop in the last week", "prs on shop since yesterday", "brief me on billing, pass on shop", "shop is fine, brief me on billing", "brief me on billing. shop is fine", "brief me on just one repo",
    "brief me on the other repo", "daily brief on shop, one brief on billing", "brief me on shop if any check is failing", "check the client signed {a} and it mentions \"net 30\"", "confirm the vendor signed {b} matches {SHA}",
    "does {b} match {SHA} and is it from the vendor", "check the lawyer read {a} and it's under 500 words", "does {a} mention any of \"acme\", \"globex\"", "which of \"acme\", \"globex\" does {a} mention", "have {a} under 500 words",
    "confirm {b} has changed from {SHA}", "check {a} mentions \"acme\" and replace it with \"globex\""])
def test_a_time_a_condition_a_choice_or_a_second_question_is_not_passed_over(ctx, words):
    assert ask(words, ctx)["status"] == "NEEDS_INPUT"


TAKEN_BACK = ["actually don't", "nvm", "ignore that", "scratch that", "not now", "skip it", "forget i asked", "stop", "wrong repo", "dana has it", "dana is on it", "i'll do it", "i got it", "on hold", "don't start yet", "let's talk first", "check with me first",
              "just an idea", "plan only", "just give me a plan", "cancel", "cancel that", "hold on", "ask me first"]
BESIDE = [", and deploy to production", " and let dana know", " and ping dana", " and slack the team", " tomorrow morning", " by 5pm", " by end of day", " next week", " this weekend", " on monday", " tonight at 9", " in an hour", " later today", " after the demo",
          " once billing is done", " when dana approves", " if it's still failing", " every night", " and the same in billing", " and billing too", ", spend under 5 dollars", ", max 1 hour", ", and restart the server", " and go live", " and refund the customer",
          " and invoice acme", " and delete the old server", " and roll it out", " and book a call with dana", ", and tell Marco when it's done"]


@pytest.mark.parametrize("after", [*(". " + words for words in TAKEN_BACK), ", no need", ", but don't change any code", *BESIDE])
def test_a_fix_with_something_beside_it_is_asked_about_and_never_offered_cut_short(ctx, after):
    asked = ask("fix shop: the login test" + after, ctx)
    assert asked["status"] == "NEEDS_INPUT" and "reading" not in asked, asked
    if "put" in asked["questions"][0]:
        whole = asked["questions"][0].rpartition("send: ")[2]          # his own words, whole, as one change
        made = ask(whole, ctx)
        assert made["status"] == "PROPOSED" and ("the login test" + after).replace('"', "'") in json.dumps(made["spec"]), whole


@pytest.mark.parametrize("change", [
    "when payment fails, tell the customer why on the checkout page", "the login page, cancel button does nothing", "if the api times out, notify the customer with a popup", "checkout is slow, wait time is over 5s", "export crashes; cancel button too",
    "customers can't check out; hold the cart for 10 minutes on timeout", "the form, then ask the customer for the cvv", "the header overlaps the logo", "search returns no results", "the timer shows midnight as 12pm", "orders placed on sunday are missing from the csv",
    "do not send duplicate emails, it's a bug in the api", "login fails, but don't change anything in the database", "the css is broken on Safari. Don't touch anything else.", "\"ship tomorrow\" shows on every order", "\"nvm\""])
def test_an_ordinary_fix_goes_to_the_worker_whole(ctx, change):
    made = ask(f"fix shop: {change}", ctx)
    assert made["status"] == "PROPOSED" and any("messages nobody, deploys nothing, and waits for no other day" in note for note in made["notes"]), made


@pytest.mark.parametrize("words", ["fix shop: .", "fix shop: nothing", "fix shop: later", 'note " "', 'note "   "', 'does {a} mention " "', "is /tmp/\x00a.txt under 500 words"])
def test_an_empty_change_note_or_phrase_and_a_null_byte_are_questions(ctx, words):
    assert ask(words, ctx)["status"] in ("NEEDS_INPUT", "NO_ROUTE")


@pytest.mark.parametrize("words", [
    "brief me on shop, thx", "brief me on shop real quick", "do a quick brief on shop", "let me have a brief on shop", "write me a brief on shop", "set up a daily brief on shop", "does shop have open prs", "how many prs are open on shop", "open prs or failing checks on shop?",
    "double check {b} against {SHA}", "compare {b} to {SHA}", "i just downloaded {b}, check it against {SHA}", "double check {a} is under 500 words", "is {a} really under 500 words", "does {a} actually mention \"acme\"", "look in {a} and tell me if it mentions \"acme\"",
    "search {a} for mentions of \"acme\"", "create a note \"call the bank\"", "i need a note: \"call the bank\"", "are the checks passing on billing"])
def test_everyday_ways_to_ask_start_without_a_question(ctx, words):
    assert ask(words, ctx)["status"] == "PROPOSED"


NOTES = {"server": "https://notes.example/mcp", "kind": "registered token", "renews_at": None, "handle": "mcp:notes", "tools": [{"name": "add_note", "description": "Add a note.", "needs": ["text"], "claims_read_only": None}]}


def test_a_call_that_changes_something_accounts_for_every_word_too(tmp_path):
    known = planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws", hosted={"notes": NOTES})
    asks = "the notes service to add 'ship the wedge'; check https://notes.example/board"
    assert planner.propose("Use " + asks, known)["status"] == "PROPOSED"
    for words in ("Do not use " + asks, "Use " + asks + " tomorrow", "Use " + asks + " and email Dana", "Stop using " + asks):
        asked = planner.propose(words, known)
        assert asked["status"] == "NEEDS_INPUT" and "spec" not in asked and "reading" not in asked, asked


def test_the_first_mission_is_not_started_by_a_request_to_stop_it():
    kernel = planner.PlannerContext(read_roots=(str(Path(planner.__file__).parents[1]),), capabilities=[], workspace=Path("/nonexistent"))
    assert planner.propose("Run my first mission", kernel)["origin"] == "template:first-mission"
    for words in ("Stop the first mission", "Don't run the first mission", "Run my first mission tomorrow", "What should you do next if the build is broken?"):
        asked = planner.propose(words, kernel)
        assert asked["status"] == "NEEDS_INPUT" and "spec" not in asked, asked
    told = planner.propose("Run my first mission with a view to the clinic", kernel)
    assert told["status"] == "PROPOSED" and any("not used, from your words" in note and "clinic" in note for note in told["notes"])
