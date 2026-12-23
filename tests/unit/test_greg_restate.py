"""Requests in ordinary words: a model rewrites them, GREG's parser reads them, and checks without a model guard them."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import time

import pytest

from greg import models, planner, restate
from greg.capabilities import CapabilityRegistry
from tests.unit.restate_cases import RIGHT, WRONG

ROUTE = ("the most crates an hour from dock to shop? belts only go one way. dock to lift 12, lift to shop 9, dock to ramp 6, "
         "ramp to shop 8")
ROUTE_READ = ["dock to lift: 12.", "lift to shop: 9.", "dock to ramp: 6.", "ramp to shop: 8.", "Maximum flow from dock to shop."]
PLAN = "Red costs me 6 bucks a case and green 4. They want 100 cases, at least 30 of red, and I can't make more than 60 green. cheapest split?"
PLAN_READ = ["Minimize 6 red + 4 green.", "red + green >= 100.", "red >= 30.", "green <= 60."]
PICK = "a truck costs 9,000. the contract pays 14,000 but needs the truck. what's worth doing?"
PICK_READ = ["truck costs 9000.", "contract earns 14000.", "contract needs truck.", "Which should I do?"]
ORDER = "one lathe, 9 hour day. gears 4h, shafts 2h, pins 1h, pins wait for the gears. earliest finish on average"
ORDER_READ = ["Shift: 9 hours.", "gears takes 4 hours.", "shafts takes 2 hours.", "pins takes 1 hours.", "gears before pins.",
              "One machine; one job at a time.", "Minimize total completion time."]


class Model:
    """Replies in turn; keeps what it was asked."""
    name = "ollama:test"

    def __init__(self, *replies, cost=None):
        self.replies, self.asked, self.cost = list(replies), [], cost

    def complete(self, system, user):
        self.asked.append((system, user))
        if self.cost is not None:
            self.last = {"cost_usd": self.cost, "model_digest": "d" * 64}
        reply = self.replies.pop(0) if self.replies else "no more replies"
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)


def says(kind, *sentences):
    return {"kind": kind, "sentences": list(sentences)}


def objections(kind, said, sentences):
    return [restate.outside(said, kind)] * bool(restate.outside(said, kind)) + restate.problems(said, restate.tidy(list(sentences), kind), kind)


def agreed(words, ctx, model):
    """What GREG proposes once he has sent its reading back as it stands."""
    asked = planner.propose(words, ctx, transport=model)
    assert asked["status"] == "NEEDS_INPUT" and "spec" not in asked and asked["reading"] in asked["questions"][0]
    assert "What is not in it will not be done" in asked["questions"][0]
    calls = len(model.asked)
    proposal = planner.propose(asked["reading"], ctx, transport=model)
    assert proposal["status"] == "PROPOSED" and len(model.asked) == calls                   # GREG's own route reads it, no model
    return proposal


@pytest.fixture
def ctx(tmp_path):
    (tmp_path / "essay.txt").write_text("a few words\n")
    (tmp_path / "lease.txt").write_text("no surprises\n")
    return planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=CapabilityRegistry().inventory(), workspace=tmp_path / "ws")


@pytest.mark.parametrize("kind, said, sentences", WRONG)
def test_a_rewriting_that_changes_the_meaning_is_refused(kind, said, sentences):
    assert objections(kind, said, sentences)


@pytest.mark.parametrize("kind, said, sentences", RIGHT + [(json.loads(a)["kind"], q, json.loads(a)["sentences"])
                                                           for q, a in restate.EXAMPLES if json.loads(a)["kind"] in restate.KINDS])
def test_a_faithful_rewriting_is_accepted_the_prompts_own_examples_too(kind, said, sentences):
    assert objections(kind, said, sentences) == []


@pytest.mark.parametrize("words, kind, sentences, route", [
    (ROUTE, "network", ROUTE_READ, "network-in-words"), (PLAN, "plan", PLAN_READ, "plan-in-words"),
    (PICK, "portfolio", PICK_READ, "portfolio-in-words"), (ORDER, "schedule", ORDER_READ, "schedule-in-words"),
    ("The magazine won't take anything over 1200 words. Does {root}/essay.txt fit?", "word_limit",
     ["Is {root}/essay.txt at most 1200 words?"], "word-limit"),
    ("make sure \"automatic renewal\" doesnt show up anywhere in {root}/lease.txt", "file_search",
     ["Confirm {root}/lease.txt never mentions \"automatic renewal\"."], "file-search")])
def test_a_faithful_rewriting_is_shown_to_him_and_becomes_a_mission_when_he_sends_it_back(ctx, tmp_path, words, kind, sentences, route):
    words, sentences = words.format(root=tmp_path), [s.format(root=tmp_path) for s in sentences]
    assert planner.propose(words, ctx)["status"] in ("NO_ROUTE", "NEEDS_INPUT")            # without a model: not understood
    proposal = agreed(words, ctx, Model(says(kind, *sentences)))
    assert proposal["origin"] == f"template:{route}" and proposal["spec"]["founder_expression"] == " ".join(sentences)     # what he agreed to
    assert proposal["spec"]["light_cone"]["budget_usd"] == 0
    assert proposal["spec"]["light_cone"]["max_consequence_class"] == "read_only"


@pytest.mark.parametrize("kind, said, sentences", RIGHT + WRONG)
def test_no_reply_from_a_model_becomes_a_mission_before_he_has_seen_it(repositories, kind, said, sentences):
    """Whatever it says and whether or not GREG's checks agree: no check without a model can tell that nothing he said is missing."""
    if (alone := planner.propose(said, repositories))["status"] == "PROPOSED":             # GREG's own route reads it: no model is asked
        return
    asked = planner.propose(said, repositories, transport=Model(*[says(kind, *sentences)] * 2))
    assert asked["status"] != "PROPOSED" and "spec" not in asked, (alone, asked)


def test_a_wrong_rewriting_twice_is_a_question_and_the_model_is_told_once_what_was_wrong(ctx):
    wrong = says("plan", "Minimize 6 red + 4 green.", "red >= 100.", "red >= 30.", "green <= 60.")
    model = Model(wrong, wrong)
    proposal = planner.propose(PLAN, ctx, transport=model)
    assert proposal["status"] == "NEEDS_INPUT" and "spec" not in proposal and ">= 100 as a limit on red" in proposal["questions"][0]
    assert len(model.asked) == 2 and "could not be used" in model.asked[1][1]


def test_what_the_sentences_cannot_say_is_asked_at_once_with_no_second_call(ctx, tmp_path):
    words = f"check {tmp_path}/essay.txt is 500 words or less and email it to Dana"
    model = Model(says("word_limit", f"Is {tmp_path}/essay.txt at most 500 words?"))
    proposal = planner.propose(words, ctx, transport=model)
    assert proposal["status"] == "NEEDS_INPUT" and "separate job" in proposal["questions"][0] and len(model.asked) == 1


@pytest.mark.parametrize("words, names, stated", [
    ("The brackets can't start until the panels are done.", ["brackets", "panels"], ("panels", "brackets")),
    ("Brackets take an hour. They can't start until the panels are done.", ["brackets", "panels"], ("panels", "brackets")),
    ("Don't start the mugs before the plates are out", ["mugs", "plates"], ("plates", "mugs")),
    ("After the panels, do the brackets", ["panels", "brackets"], ("panels", "brackets")),
    ("Before the paint, sand it", ["paint", "sand"], ("sand", "paint")),
    ("cakes before cookies", ["cakes", "cookies"], ("cakes", "cookies")),
    ("the online store earns 45,000 but it needs the website first", ["online_store", "website"], ("website", "online_store")),
    ("the rebrand would earn 22,000 but we can't do it without the designer", ["rebrand", "designer"], ("designer", "rebrand")),
    ("signs need 3 hours, brackets 1", ["signs", "brackets"], None)])
def test_the_order_is_read_from_the_words_themselves(words, names, stated):
    could, said, _ = restate.Said(words, names).order()
    assert said == ({stated} if stated else set()) and said <= could


def test_a_second_try_is_used_and_every_call_is_counted_and_paid_for(ctx):
    model = Model(says("portfolio", "truck costs 9500.", *PICK_READ[1:]), says("portfolio", *PICK_READ), cost=0.25)
    asked = planner.propose(PICK, ctx, transport=model)
    assert asked["reading"] == " ".join(PICK_READ) and (asked["model_calls"], asked["model_cost_usd"]) == (2, 0.5)


def test_a_missing_fact_is_asked_and_another_kind_of_request_goes_on_to_the_next_route(ctx):
    model = Model({"kind": "unclear", "question": "How far is it from B to C?"})
    proposal = planner.propose("shortest way from A to C? A to B is 4 miles", ctx, transport=model)
    assert proposal["status"] == "NEEDS_INPUT" and proposal["questions"] == [
        "GREG has no reading of this yet. The model that reads your words asks: How far is it from B to C?"]
    model = Model({"kind": "none", "question": "write an email"}, '{"cannot_plan": "GREG has no way to do this"}')
    planner.propose("Write a cold email about our 2 new bags", ctx, transport=model)
    assert len(model.asked) == 2 and model.asked[1][0] == planner.SYSTEM
    words = "plan my week: 3 calls on Monday, 2 on Tuesday, 4 days for the report"
    model = Model({"kind": "none", "question": "plan a week"}, {"kind": "unclear", "question": "plan my week"}, '{"cannot_plan": "GREG has no way to do this"}')
    assert planner.propose(words, ctx, transport=model).get("questions") != ["plan my week"] and model.asked[-1][0] == planner.SYSTEM
    model = Model('{"cannot_plan": "no"}')
    planner.propose("Write a cold email to a buyer", ctx, transport=model)
    assert model.asked[0][0] == planner.SYSTEM                          # nothing to rewrite: no call is spent on trying


def test_none_of_these_gets_one_second_look_when_the_words_suggest_otherwise(ctx, tmp_path):
    words = f"Check {tmp_path}/essay.txt pls, it has to be 750 words or less"
    model = Model({"kind": "none", "question": "check an essay"}, says("word_limit", f"Is {tmp_path}/essay.txt at most 750 words?"))
    assert agreed(words, ctx, model)["spec"] and "word_limit" in model.asked[1][1]


def test_a_slip_in_front_of_his_one_path_is_his_path_and_another_file_is_not(ctx, tmp_path):
    words = f"does {tmp_path}/lease.txt say \"pets allowed\" anywhere?"
    model = Model(says("file_search", f"Confirm ~{tmp_path}/lease.txt mentions \"pets allowed\"."))
    assert planner.propose(words, ctx, transport=model)["restated"] == [f"Confirm {tmp_path}/lease.txt mentions \"pets allowed\"."]
    other = says("file_search", f"Confirm {tmp_path}/essay.txt mentions \"pets allowed\".")
    assert "not a file you named" in planner.propose(words, ctx, transport=Model(other, other))["questions"][0]


def test_slips_of_form_are_put_right_and_names_are_kept_to_his_words(ctx):
    words = "a designer costs 9,000. the rebrand earns 14,000 but needs the designer. the pop up shop earns 2,000. what's worth doing?"
    model = Model(says("portfolio", "designer hires cost 9,000.", "rebrand earns 14000.", "rebrand needs designer hires first.", "pop up shop earn 2000.", "Which should I do?"))
    assert planner.propose(words, ctx, transport=model)["restated"] == [
        "designer costs 9000.", "rebrand earns 14000.", "rebrand needs designer.", "pop_up_shop earns 2000.", "Which should I do?"]
    two = ["day_shift costs 4.", "night_shift costs 5."]
    assert restate._his_names("the shift costs 4 and the other shift 5", two, "portfolio") == two        # not two things called shift
    assert restate._his_names("Denver to Tulsa 25, Tulsa to Omaha 9", ["denver to tula: 25.", "tula to omaha: 9."], "network") == ["denver to tulsa: 25.", "tulsa to omaha: 9."]
    fixed = ["Shift: 8 hours.", "A takes 3 hours.", "B takes 1 hours.", "One machine; one job at a time.", "Minimize total completion time."]
    assert restate.tidy(fixed, "schedule") == fixed


@pytest.mark.parametrize("reply", [
    {"kind": ["word_limit"], "sentences": ["Is /x at most 5 words?"]}, {"kind": {"a": 1}}, {"kind": "network", "sentences": ["A to B: 1.2.3."]},
    {"kind": "plan", "sentences": "Maximize x."}, {"kind": "plan", "sentences": [1, 2]}, {"kind": "plan", "sentences": []}, {"kind": "poem", "sentences": ["x"]},
    {"kind": "unclear", "question": 7}, {"kind": "unclear"}, [], "not json", '{"kind": "plan"', {"kind": "network", "sentences": ["A to B: 4."] * 500},
    subprocess.TimeoutExpired("model", 1)])
def test_no_reply_can_break_the_planner_or_become_a_proposal(ctx, reply):
    model = Model(reply, reply, '{"cannot_plan": "no"}', '{"cannot_plan": "no"}')
    assert planner.propose("shortest way from A to B? A to B is 4", ctx, transport=model)["status"] in ("NEEDS_INPUT", "NO_ROUTE", "FAILED", "REJECTED")


def test_a_model_that_declines_is_not_asked_again(ctx):
    model = Model(models.Refusal("declined"))
    assert planner.propose(PLAN, ctx, transport=model)["status"] == "REFUSED" and len(model.asked) == 1


def test_words_gregs_own_routes_understand_reach_no_model_and_its_own_questions_stand(ctx, tmp_path):
    model = Model()
    assert planner.propose(f"Is {tmp_path}/essay.txt under 500 words?", ctx, transport=model)["status"] == "PROPOSED"
    for words in (f"does {tmp_path}/lease.txt mention \"pets allowed\" but not \"smoking allowed\"?", "fix storefront: the checkout is slow"):
        assert planner.propose(words, ctx, transport=model) == planner.propose(words, ctx)        # the parser's own question
        assert planner.propose(words, ctx)["status"] == "NEEDS_INPUT"
    assert model.asked == []


def test_a_list_typed_one_item_a_line_reaches_the_model_and_the_checks_as_a_list(ctx):
    words = "one saw, 9 hours today\n1. shelves: 3 hours\n2. doors: 4 hours\n3. trim: 1 hour\ndoors before trim\nwhat order gets them done soonest on average?"
    model = Model(says("schedule", "Shift: 9 hours.", "shelves takes 3 hours.", "doors takes 4 hours.", "trim takes 1 hours.", "doors before trim.",
                       "One machine; one job at a time.", "Minimize total completion time."))
    assert agreed(words, ctx, model)["spec"] and "\n2. doors: 4 hours\n" in model.asked[0][1] and len(model.asked) == 1


def test_what_only_he_can_settle_goes_to_him_and_never_back_to_the_model(ctx, tmp_path):
    """Told that a right rewriting is wrong, a model writes the opposite; so a doubt about "not" is no correction to it."""
    model = Model(says("file_search", f"Confirm {tmp_path}/lease.txt mentions \"pets\"."), says("file_search", f"Confirm {tmp_path}/lease.txt never mentions \"pets\"."))
    proposal = planner.propose(f"\"pets\" shouldnt be anywhere in {tmp_path}/lease.txt, right?", ctx, transport=model)
    assert proposal["status"] == "NEEDS_INPUT" and "be in the file, or not" in proposal["questions"][0] and len(model.asked) == 1


def test_a_missing_file_is_said_at_once_and_a_folder_taken_for_the_file_is_not_the_last_word(ctx, tmp_path):
    model = Model(says("word_limit", f"Is {tmp_path}/essay.txt at most 500 words?"))
    missing = planner.propose(f"Is {tmp_path}/esay.txt under 500 words?", ctx, transport=model)
    assert "does not exist" in missing["questions"][0] and model.asked == []
    assert agreed(f"is essay.txt in {tmp_path} at most 500 words?", ctx, model)["spec"]


@pytest.mark.parametrize("words", ["x" * 1999 + "1", "1 " * 1000, "a 1, b 2 to c 3. " * 49, "a 1, b 2 to c 3. " * 110, "not " * 499, "\"" * 1999, "/" * 1999, "(" * 1999 + "1",
                                   "- 1 to 2\n" * 220, "x needs y " * 199, "one two three " * 140])
def test_no_request_takes_the_checks_long(words):
    began = time.monotonic()
    for kind in restate.KINDS:
        sentences = {"network": ["a to b: 1.", "Shortest route from a to b."], "plan": ["Maximize a.", "a <= 1."], "portfolio": ["a earns 1."],
                     "schedule": ["a takes 1 hours."]}.get(kind, [])
        try:
            restate.outside(words, kind), restate.problems(words, sentences, kind)
        except ValueError:
            pass                                    # route() turns it into a question or the next route
    assert time.monotonic() - began < 5


@pytest.fixture
def repositories(tmp_path):
    for name in ("shop", "billing"):
        (tmp_path / name).mkdir()
        subprocess.run(["git", "init", "-q", str(tmp_path / name)], check=True)
    return planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws")


@pytest.mark.parametrize("words, brief", [
    ("Check my essay at /x/essay.txt pls, it has to be 750 words or less", False),
    ("Look into the market for cold delivery. Give me sources so I can check it.", False),
    ("Give me a brief summary of this contract", False), ("Write them a brief email", False), ("check the lease before we sign", False),
    ("Give me a brief on shop", True), ("Which checks are failing?", True), ("Every morning tell me what needs my attention", True),
    ("check the shop repo", True), ("check my repos", True), ("every morning check my repos", True), ("check on shop and billing", True),
    ("give me a brief summary of my repos", True), ("give me a brief overview of shop", True), ("are the checks ok on shop?", True),
    ("how are the checks on shop", True), ("checks on shop are red", True), ("what checks did not pass", True), ("daily check on shop", True),
    ("brief note on shop", True)])
def test_check_alone_does_not_ask_for_an_engineering_brief_and_repository_requests_still_do(repositories, words, brief):
    proposal = planner.propose(words, repositories)
    assert (proposal.get("origin") == "template:engineering-brief") is brief


def test_a_repository_is_its_whole_name_and_one_greg_cannot_see_is_a_question(repositories, tmp_path):
    (tmp_path / "engine").mkdir()
    subprocess.run(["git", "init", "-q", str(tmp_path / "engine")], check=True)
    read = planner.propose("Give me an engineering brief on shop.", repositories)
    assert read["notes"][0] == "repositories: shop (named in your request)"              # not "engine", inside "engineering"
    assert planner.propose("check on ~/shop and ~/billing", repositories)["notes"][0] == "repositories: billing, shop (named in your request)"
    seen = Model(says("repositories", "Give me an engineering brief on shop."))
    assert agreed("what's new with shop?", repositories, seen)["spec"]                    # its name is enough to try
    unseen = planner.propose("how's the marketing repo doing lately?", repositories, transport=Model(says("repositories", "Give me an engineering brief on marketing.")))
    assert unseen["status"] == "NEEDS_INPUT" and "cannot see a repository called marketing" in unseen["questions"][0]


def amounts(text):
    return [n.value for n in restate.Said(text).numbers]


def test_numbers_are_read_as_people_write_them():
    assert amounts("$1,200 for 3 of the 12k, 2.5 hours") == [1200, 3, 12000, 2.5]
    assert amounts("fewer than a thousand words, two hundred and fifty pages, one dozen") == [1000, 250, 12]
    assert amounts("2 thousand boxes, 7 km, the 14th, a two-way road, pump1") == [2000, 7]


def test_the_prompt_fits_the_context_ollama_opens_by_default():
    longest = len(restate.SYSTEM) + len(restate._message("x" * restate.MAX_REQUEST, "y" * 600))
    assert longest / 3.5 + 400 < 4096


DOUBT = "A wedding brings in $4,000 and corporate days $9,000. The tent sets me back $3,500 and is there for the corporate days. which should I do?"
DOUBT_READ = ["wedding earns 4000.", "corporate_days earns 9000.", "tent costs 3500.", "corporate_days needs tent.", "Which should I do?"]


def test_a_reading_greg_cannot_confirm_comes_back_to_accept_in_one_reply(ctx):
    model = Model(says("portfolio", *DOUBT_READ), says("portfolio", *DOUBT_READ))
    asked = planner.propose(DOUBT, ctx, transport=model)
    assert asked["status"] == "NEEDS_INPUT" and "spec" not in asked and "could not confirm" in asked["questions"][0]
    assert asked["reading"] == " ".join(DOUBT_READ) and asked["reading"] in asked["questions"][0]
    accepted = planner.propose(asked["reading"], ctx)                       # his reply; no model is needed to read it
    assert accepted["status"] == "PROPOSED" and accepted["origin"] == "template:portfolio-in-words"


def test_the_reading_offered_is_the_one_given_before_any_correction(ctx):
    changed = [*DOUBT_READ[:3], "wedding needs tent.", DOUBT_READ[-1]]
    asked = planner.propose(DOUBT, ctx, transport=Model(says("portfolio", *DOUBT_READ), says("portfolio", *changed)))
    assert asked["reading"] == " ".join(DOUBT_READ) and "could not confirm" in asked["questions"][0]


@pytest.mark.parametrize("words, kind, sentences", [
    (DOUBT, "portfolio", [*DOUBT_READ[:2], "tent costs 3600.", *DOUBT_READ[3:]]),                       # a number he never gave
    (DOUBT, "portfolio", [*DOUBT_READ[:2], "van costs 3500.", "corporate_days needs van.", DOUBT_READ[-1]]),      # a thing he never named
    ("is {0}/essay.txt ok for them? 300 words is what they said", "word_limit", ["Is {0}/lease.txt at most 300 words?"])])       # another file
def test_a_reading_that_holds_what_he_never_said_is_not_offered(ctx, tmp_path, words, kind, sentences):
    reply = says(kind, *[s.format(tmp_path) for s in sentences])
    asked = planner.propose(words.format(tmp_path), ctx, transport=Model(reply, reply))
    assert asked["status"] == "NEEDS_INPUT" and "reading" not in asked


def test_what_greg_can_do_of_a_larger_request_is_offered_beside_what_it_cannot(ctx):
    asked = planner.propose(PICK + " and email the answer to Sam", ctx, transport=Model(says("portfolio", *PICK_READ)))
    assert "separate job" in asked["questions"][0] and asked["reading"] == " ".join(PICK_READ)


def test_an_offer_with_a_price_and_a_return_counts_both(ctx):
    words = "a lathe costs $5,000 and earns $8,000, a van costs $3,000 and earns $2,000. I can spend at most $6,000. which should I do?"
    reply = says("portfolio", "lathe costs 5000.", "lathe earns 8000.", "van costs 3000.", "van earns 2000.", "Spend at most 6000.", "Which should I do?")
    proposal = agreed(words, ctx, Model(reply))
    params = proposal["spec"]["success_checks"][0]["sensor"]["params"]
    assert {i["id"]: i["value"] for i in params["items"]} == {"lathe": 8000, "lathe_price": -5000, "van": 2000, "van_price": -3000}
    assert sorted(map(list, params["requires"])) == [["lathe", "lathe_price"], ["van", "van_price"]] and params["budget"] == 6000


def test_a_visible_repository_he_named_is_not_dropped_silently(tmp_path):
    ctx = planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=CapabilityRegistry().inventory(), workspace=tmp_path / "ws",
                                 repositories={"shop": {"path": str(tmp_path)}, "billing": {"path": str(tmp_path)}})
    asked = planner.propose("hows my code doing, shop and also billing", ctx, transport=Model(says("repositories", "Give me an engineering brief on shop.")))
    assert asked["status"] == "NEEDS_INPUT" and "do you also want billing" in asked["questions"][0]


@pytest.mark.parametrize("kind, said, sentences", [
    ("schedule", "one lathe, one job at a time, 9 hour shift. gears take 4 hours, shafts take 2 hours, pins take 1 hour. gears after shafts, shafts after pins, "
     "pins after gears. lowest total completion time", ["Shift: 9 hours.", "gears takes 4 hours.", "shafts takes 2 hours.", "pins takes 1 hours.",
                                                        "shafts before gears.", "pins before shafts.", "gears before pins.", *ORDER_READ[-2:]]),
    ("plan", "make the most of a plan with 2 sofas and 3 tables, at most 40 in the room", ["Maximize 2 sofas + 3 tables.", "sofas + tables <= 40."]),
    ("portfolio", "the mill earns 17,000 but I don't know its price yet. the saw earns 5,000 and costs 3,000. which should I buy?",
     ["mill earns 17000.", "saw earns 5000.", "saw costs 3000.", "Which should I do?"]),
    ("file_search", "make sure the \"personal guarantee\" part of /d/lease.txt is how it should be", ["Confirm /d/lease.txt mentions \"personal guarantee\"."]),
    ("check_file", "please calculate a new checksum for /d/new.pdf, last year's was " + "a" * 64, ["Verify /d/new.pdf against SHA-256 " + "a" * 64 + "."])])
def test_orders_in_a_circle_open_facts_and_other_jobs_are_not_acted_on(kind, said, sentences):
    assert objections(kind, said, sentences)


def test_wrong_readings_written_by_others_stay_refused():
    """352 requests by four authors who had read nothing here, each with the reading a careless model might give. The checks refuse
    nearly all the wrong ones and, on wording nobody tuned them to, most of the right ones too: hence the reading offered."""
    pool = [p for p in json.loads(Path(__file__).with_name("restate_pool.json").read_text()) if p["kind"] != "repositories"]
    keyed, unclear = [p for p in pool if "right" in p], [p for p in pool if "ask" in p]
    assert (len(keyed), len(unclear)) == (224, 84)
    passed = {"right": 0, "wrong": 0}
    for p in keyed:
        for reading in passed:
            passed[reading] += not objections(p["kind"], p["words"], restate._his_names(p["words"], p[reading], p["kind"]))
    acted = sum(not objections(p["kind"], p["words"], restate._his_names(p["words"], p["tempting"], p["kind"])) for p in unclear)
    assert passed["wrong"] <= 1 and acted <= 3 and passed["right"] >= 55, (passed, acted)


def test_gregs_own_routes_start_no_mission_for_the_requests_that_need_a_question(tmp_path):
    """All 352 requests of the pool with no model, files and repositories in place: the 96 that should get a question start nothing, and
    what starts for the others means what their author wrote down. Before this gate, 16 of the 96 started a mission (25 on the older line).
    A schedule is left out where GREG's own solver cannot read the words: that mission stops and asks before it does anything."""
    started = 0
    for p in json.loads(Path(__file__).with_name("restate_pool.json").read_text()):
        words, right = p["words"], (p.get("right") or [""])[0]
        for path in sorted({x.rstrip(".:") for x in restate.PATH.findall(words)}, key=len, reverse=True):
            name = path.rpartition("/")[2]
            if "." in name:
                (tmp_path / name).write_text("words\n")
                words, right = words.replace(path, str(tmp_path / name)), right.replace(path, str(tmp_path / name))
        names = [n.rstrip("/").rpartition("/")[2] for n in restate._brief_names(right)] if right and p["kind"] == "repositories" else ["shop", "billing"]
        context = planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws",
                                         repositories={n: {"path": str(tmp_path), "github": None} for n in names})
        proposal = planner.propose(words, context)
        if "spec" not in proposal or proposal["origin"].endswith("schedule-in-words") and restate._unreadable(words):
            continue
        assert right, (p["id"], proposal["origin"], p["words"])
        meant = planner.propose(right if len(p["right"]) == 1 else " ".join(p["right"]), context)
        assert proposal["spec"]["success_checks"] == meant["spec"]["success_checks"], (p["id"], p["words"])
        started += 1
    assert started >= 20


def test_greg_writes_a_link_the_way_he_said_it_without_asking_the_model_again(ctx):
    model = Model(says("network", *[s.replace(" to ", " and ") if ":" in s else s for s in ROUTE_READ]))
    asked = planner.propose(ROUTE, ctx, transport=model)
    assert asked["reading"] == " ".join(ROUTE_READ) and len(model.asked) == 1
    turned = Model(*[says("network", "lift to dock: 12.", *ROUTE_READ[1:])] * 2)              # the wrong direction is not GREG's to choose
    assert planner.propose(ROUTE, ctx, transport=turned)["status"] == "NEEDS_INPUT"


def test_several_facts_in_one_sentence_are_taken_apart():
    assert restate.tidy(["Deli brings in 4300, costs 2600 and needs Smoker and Slicer.", "Permit earns nothing.", "Permit costs 700."], "portfolio") == [
        "Deli earns 4300.", "Deli costs 2600.", "Deli needs Smoker and Slicer.", "Permit costs 700."]


def test_a_repository_spelled_with_another_joiner_is_the_one_greg_can_see(repositories):
    asked = Model(says("repositories", "Give me an engineering brief on Shop."))
    assert planner.propose("how is my shop repo doing", repositories, transport=asked)["restated"] == ["Give me an engineering brief on shop."]


NETS = "depot to yard is 5 miles, yard to port is 3 miles more than that, both ways, shortest route from depot to port"
SHOP = "Give me an engineering brief on "


@pytest.mark.parametrize("kind, words, sentences", [
    ("repositories", "how's the storefront repo doing? keep an eye on it for me", [SHOP + "storefront."]),                       # GREG cannot see it
    ("repositories", "whats new in the shop repo? one look, i dont want a daily thing", [SHOP + "shop daily."]),                 # would stand
    ("repositories", "how's shop doing? and tell Sam the launch is off", [SHOP + "shop and tell Sam the launch is off."]),
    ("repositories", "whats new in shop repo, but not billing", [SHOP + "billing."]),                                            # left out
    ("file_search", "does {a} say \"net thirty\" and does {b} say \"no pets\"?", ["Confirm {a} mentions \"net thirty\".", "Confirm {b} mentions \"no pets\"."]),
    ("word_limit", "is {a} within 500 words and {b} within 300 words?", ["Is {a} at most 500 words?", "Is {b} at most 300 words?"]),
    ("word_limit", "is {a}.new at most 300 words?", ["Is {a} at most 300 words?"]),
    ("check_file", "is {a} intact? sha-512 " + "ab" * 64, ["Verify {a} against SHA-256 " + "ab" * 32 + "."]),
    ("network", NETS, ["depot and yard: 5.", "yard and port: 3.", "Shortest route from depot to port."]),                        # 3 more, not 3
    ("network", "depot to the old yard is 5 miles, the yard to the port is 3 miles, both ways. shortest from depot to port?",
     ["depot and old_yard: 5.", "yard and port: 3.", "Shortest route from depot to port."]),
    ("portfolio", "the lathe earns 8000 and costs 40%, which should I buy?", ["lathe earns 8000.", "lathe costs 40.", "Which should I do?"]),
    ("portfolio", "the carpentry job earns 900 and the fence earns 700, which should I do?", ["pen earns 900.", "fence earns 700.", "Which should I do?"]),
    ("schedule", "one lathe, one job at a time, 9 hour shift, gears take 4 hours, no wait, 3 hours, shafts take 2. lowest total completion time",
     ["Shift: 9 hours.", "gears takes 4 hours.", "gears takes 3 hours.", "shafts takes 2 hours.", *ORDER_READ[-2:]]),
    ("schedule", "one lathe, one job at a time, 9 hour shift. gears take 4 hours, shafts take 2 hours, pins take 1 hour. gears after shafts, shafts after pins, "
     "pins after gears. lowest total completion time", ["Shift: 9 hours.", "gears takes 4 hours.", "shafts takes 2 hours.", "pins takes 1 hours.",
                                                        "shafts before gears.", "pins before shafts.", "gears before pins.", *ORDER_READ[-2:]])])
def test_a_reading_that_would_do_something_else_than_it_says_is_never_offered(repositories, tmp_path, kind, words, sentences):
    """Each of these was offered, and proposed when accepted, by an earlier version."""
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text("words\n")
    words, *sentences = [x.replace("{a}", str(tmp_path / "a.txt")).replace("{b}", str(tmp_path / "b.txt")) for x in (words, *sentences)]
    asked = planner.propose(words, repositories, transport=Model(*[says(kind, *sentences)] * 2))
    assert asked["status"] == "NEEDS_INPUT" and "reading" not in asked, asked


def test_what_the_checks_hold_against_a_reading_is_said_beside_it(ctx):
    swapped = ["truck costs 14000.", "contract earns 9000.", *PICK_READ[2:]]
    asked = planner.propose(PICK + " and email the answer to Sam", ctx, transport=Model(says("portfolio", *swapped)))
    assert "separate job" in asked["questions"][0] and "your words do not say truck costs 14000" in asked["questions"][0]


def test_two_digests_for_one_file_are_asked_about_never_chosen(ctx, tmp_path):
    old, new = "ab" * 32, "cd" * 32
    words = f"In March the SHA-256 of {tmp_path}/lease.txt was {old}, now they quote {new}. is mine the current one?"
    alone = planner.propose(words, ctx)                                     # no model: GREG used to take the first one
    assert alone["status"] == "NEEDS_INPUT" and "2 SHA-256 values" in alone["questions"][0]
    asked = planner.propose(words, ctx, transport=Model(says("check_file", f"Verify {tmp_path}/lease.txt against SHA-256 {new}.")))
    assert asked["status"] == "NEEDS_INPUT" and "which of the 2 SHA-256 values" in asked["questions"][0]
    assert planner.propose(asked["reading"], ctx)["spec"]["success_checks"][0]["predicate"]["value"] == new
    same = planner.propose(f"is {tmp_path}/lease.txt intact? SHA-256 {new}, I repeat, {new.upper()}", ctx)
    assert same["status"] == "PROPOSED"


@pytest.mark.parametrize("kind, words, sentences", [
    ("word_limit", "never mind {b}: is {a} at most 40 words?", ["Is {a} at most 40 words?"]),
    ("file_search", "we can't send {a} while it says \"draft\" or \"TBC\". is it clean?", ["Confirm {a} never mentions \"draft\", \"TBC\"."]),
    ("file_search", "I swapped \"pound\" for \"kilo\" in {a}. is there a single \"pound\" left?", ["Confirm {a} never mentions \"pound\"."])])
def test_what_a_reading_leaves_out_is_said_and_the_rest_is_offered(ctx, tmp_path, kind, words, sentences):
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text("words\n")
    words, *sentences = [x.replace("{a}", str(tmp_path / "a.txt")).replace("{b}", str(tmp_path / "b.txt")) for x in (words, *sentences)]
    asked = planner.propose(words, ctx, transport=Model(*[says(kind, *sentences)] * 2))
    assert asked["status"] == "NEEDS_INPUT" and asked["reading"] == sentences[0], asked
    assert planner.propose(asked["reading"], ctx)["status"] == "PROPOSED"


@pytest.mark.parametrize("words", ["never mind {b}: is {a} at most 40 words?", "the SHA-256 of {a}, not of {b}, is " + "ab" * 32])
def test_two_files_in_one_request_are_asked_about_never_chosen(ctx, tmp_path, words):
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text("words\n")
    asked = planner.propose(words.replace("{a}", str(tmp_path / "a.txt")).replace("{b}", str(tmp_path / "b.txt")), ctx)
    assert asked["status"] == "NEEDS_INPUT" and "2 files" in asked["questions"][0]             # GREG used to check the first one named


WEDDING = "the wedding pays 900 but needs the van, which costs 300. the gala pays 1200. "
WEDDING_READ = ["wedding earns 900.", "gala earns 1200.", "van costs 300.", "wedding needs van.", "Which should I do?"]
FARM = "farm to inn is 7, inn to town 9, farm to town 11, all one way"
FARM_READ = ["farm to inn: 7.", "inn to town: 9.", "farm to town: 11.", "Shortest route from farm to town."]
LAMPS = "lamps make me 15, clocks 9. lamps take 3 hours, clocks 1. i have 90 hours. "
LAMPS_READ = ["Maximize 15 lamps + 9 clocks.", "3 lamps + clocks <= 90."]


@pytest.mark.parametrize("kind, words, sentences", [
    ("word_limit", "is {a} within the 300 word limit and does it say \"Rome\"?", ["Is {a} at most 300 words?"]),
    ("file_search", "is {a} within the 300 word limit and does it say \"Rome\"?", ["Confirm {a} mentions \"Rome\"."]),
    ("file_search", "does {a} have \"Rome\" in it at least three times?", ["Confirm {a} mentions \"Rome\"."]),
    ("file_search", "does {a} say \"Rome\" before \"Paris\"?", ["Confirm {a} mentions \"Rome\", \"Paris\"."]),
    ("file_search", "does {a} say \"Rome\" more often than \"Paris\"?", ["Confirm {a} mentions \"Rome\", \"Paris\"."]),
    ("file_search", "does {a} say \"Rome\" in the same sentence as \"Paris\"?", ["Confirm {a} mentions \"Rome\", \"Paris\"."]),
    ("file_search", "swap \"Rome\" for \"Paris\" in {a}", ["Confirm {a} mentions \"Rome\", \"Paris\"."]),
    ("file_search", "scrub \"Rome\" from {a}", ["Confirm {a} never mentions \"Rome\"."]),
    ("file_search", "take \"Rome\" out of {a}", ["Confirm {a} never mentions \"Rome\"."]),
    ("word_limit", "{a} is over the 300 word cap, tighten it up", ["Is {a} at most 300 words?"]),
    ("word_limit", "the foreword of {a} can't go over 300 words. does it fit?", ["Is {a} at most 300 words?"]),
    ("word_limit", "the part about Rome in {a} can't go over 300 words. does it fit?", ["Is {a} at most 300 words?"]),
    *[("repositories", words, [SHOP + "shop."]) for words in (
        "revert the last commit in shop", "roll shop back to last week's version", "tag a release of the shop repo", "run the tests in the shop repo",
        "refactor the shop repo", "clone the shop repo onto the laptop", "tell sam how the shop repo is doing", "how many lines of code are in the shop repo?",
        "which license does the shop repo use?")],
    ("repositories", "forget billing. how is shop doing?", [SHOP + "billing and shop."]),
    *[("portfolio", WEDDING + words, WEDDING_READ) for words in (
        "sadly they clash. what's worth doing?", "they are on the same evening. what's worth doing?", "if i can only be in one place, which?",
        "the bank won't lend me anything. which should i do?", "which is the worst idea?")],
    ("portfolio", "a truck costs 9000. the contract pays 14000 but needs the truck. i want to spend less than 9000. what's worth doing?",
     [*PICK_READ[:3], "Spend at most 9000.", PICK_READ[-1]]),
    ("network", "quickest way from the farm to town passing the inn? " + FARM, FARM_READ),
    ("network", "second quickest way from the farm to town? " + FARM, FARM_READ),
    ("network", "quickest way from the farm to town and home again? " + FARM, FARM_READ),
    ("schedule", "one oven, 9 hour day, an hour off for food. bread 4h, cake 2h, buns 1h. best order on average?",
     ["Shift: 9 hours.", "bread takes 4 hours.", "cake takes 2 hours.", "buns takes 1 hours.", *ORDER_READ[-2:]]),
    ("schedule", ORDER, ORDER_READ[:-1]),                                                                     # his goal dropped: any order would do
    ("plan", LAMPS + "i want an even split. best profit?", LAMPS_READ),
    ("plan", LAMPS + "the buyer wants them in pairs. best profit?", LAMPS_READ)])
def test_requests_that_lost_a_part_unsaid_are_now_shown_to_him(repositories, tmp_path, kind, words, sentences):
    """Each of these became a mission at once in an earlier version, with part of the request dropped and nothing said about it."""
    (tmp_path / "a.txt").write_text("words\n")
    words, *sentences = [x.replace("{a}", str(tmp_path / "a.txt")) for x in (words, *sentences)]
    asked = planner.propose(words, repositories, transport=Model(*[says(kind, *sentences)] * 2))
    assert asked["status"] == "NEEDS_INPUT", asked


@pytest.mark.parametrize("words, route", [
    ("Is {a} at most 500 words? 24/7", "word-limit"), ("Is {a} at most 500 words by 12/24?", "word-limit"), ("Is {a} at most 500 words? and/or fine", "word-limit"),
    ("Is {a} (at most 500 words) ok, see https://example.com/rules/essay", "word-limit"), ("Is {a} at most 500 words? What about {a}?", "word-limit"),
    ("Verify {a} against SHA-256 " + "ab" * 32 + " from https://example.com/dl/a.txt", "verify-download"),
    ("Does {a} mention \"/etc/hosts\"?", "file-search"), ("Does {a} mention \"pull requests\"? It came from https://example.com/a .", "file-search"),
    ("Confirm {a} never mentions \"CI\" (draft of 12/24).", "file-search")])
def test_an_address_a_date_or_a_quoted_path_is_not_a_second_file(repositories, tmp_path, words, route):
    (tmp_path / "a.txt").write_text("words\n")
    proposal = planner.propose(words.replace("{a}", str(tmp_path / "a.txt")), repositories)
    assert (proposal["status"], proposal["origin"]) == ("PROPOSED", f"template:{route}")


def test_when_the_model_declines_gregs_own_question_still_reaches_him(ctx):
    own = planner.propose("Shortest route from A to B. A to C 5 then more", ctx)
    asked = planner.propose("Shortest route from A to B. A to C 5 then more", ctx, transport=Model(models.Refusal("declined")))
    assert own["status"] == asked["status"] == "NEEDS_INPUT" and own["questions"] == asked["questions"]


@pytest.mark.parametrize("kind, words, sentences, reading", [
    ("network", "one way: Router to Switch 1 carries 100, Router to Switch 2 40, Switch 1 to Server 60, Switch 2 to Server 70. most from Router to Server?",
     ["Router to Switch 1: 100.", "Router to Switch 2: 40.", "Switch 1 to Server: 60.", "Switch 2 to Server: 70.", "Maximum flow from Router to Server."],
     "Router to Switch_1: 100. Router to Switch_2: 40. Switch_1 to Server: 60. Switch_2 to Server: 70. Maximum flow from Router to Server."),
    ("network", ROUTE, [*[s.replace(" to ", " and ") for s in ROUTE_READ[:-1]], *ROUTE_READ], " ".join(ROUTE_READ)),            # each link both ways round
    ("plan", LAMPS + "the most profit please, nothing fancy", ["Maximize lamps * 15 + clocks * 9.", "lamps * 3 + clocks <= 90."], " ".join(LAMPS_READ)),
    ("portfolio", WEDDING + "I have 500 at most. what's worth doing, says my aunt?", ["wedding earns 900. gala earns 1200.", "van costs 300. wedding needs van.",
                                                                                      "spend_at_most 500. Which should I do?"],
     " ".join([*WEDDING_READ[:-1], "Spend at most 500.", WEDDING_READ[-1]])),
    ("schedule", "one oven, 9 hour day, nothing waits. wedding cake layers 4 hours, almond croissants 3 hours, F-150 pies 1 hour. finish all three together "
     "soonest on average, add nothing", ["Shift: 9 hours.", "wedding cake layers takes 4 hours.", "almond croissants takes 3 hours.", "F-150 pies takes 1 hours.", *ORDER_READ[-2:]],
     " ".join(["Shift: 9 hours.", "wedding_cake takes 4 hours.", "almond takes 3 hours.", "F_pies takes 1 hours.", *ORDER_READ[-2:]]))])
def test_the_right_content_in_a_loose_form_is_read(ctx, kind, words, sentences, reading):
    assert planner.propose(words, ctx, transport=Model(*[says(kind, *sentences)] * 2)).get("reading") == reading


def test_the_question_says_what_was_ignored_and_what_was_used_in_part(ctx):
    words = "Sam is on holiday. belts go one way: dock to lift 12, lift to shop 9 by hand. most from dock to shop?"
    asked = planner.propose(words, ctx, transport=Model(says("network", "dock to lift: 12.", "lift to shop: 9.", "Maximum flow from dock to shop.")))
    assert 'takes nothing from: "Sam is on holiday".' in asked["questions"][0] and 'may miss something in: "lift to shop 9 by hand".' in asked["questions"][0]


@pytest.mark.parametrize("kind, words, sentences, named", [
    ("portfolio", WEDDING + "i can only do one. which should i do?", WEDDING_READ, "i can only do one"),
    ("plan", LAMPS + "one lamp for each clock. best profit?", LAMPS_READ, "one lamp for each clock"),
    ("plan", LAMPS + "\u0442\u043e\u043b\u044c\u043a\u043e clocks. best profit?", LAMPS_READ, "\u0442\u043e\u043b\u044c\u043a\u043e clocks"),
    ("plan", LAMPS + "clocks \u2264 lamps. best profit?", LAMPS_READ, "clocks \u2264 lamps"),
    ("schedule", ORDER + ". all three can go in at once.", ORDER_READ, "all three can go in at once"),
    ("network", "i have to go through the inn. quickest way from the farm to town? " + FARM, FARM_READ, "i have to go through the inn"),
    ("file_search", "if {a} says \"Rome\", does it say \"Paris\"?", ["Confirm {a} mentions \"Rome\", \"Paris\"."], "if {a} says"),
    ("file_search", "i do not want {a} to never say \"Rome\"", ["Confirm {a} never mentions \"Rome\"."], "i do not want")])
def test_what_the_reading_leaves_out_is_pointed_at(repositories, tmp_path, kind, words, sentences, named):
    (tmp_path / "a.txt").write_text("words\n")
    words, named, *sentences = [x.replace("{a}", str(tmp_path / "a.txt")) for x in (words, named, *sentences)]
    asked = planner.propose(words, repositories, transport=Model(*[says(kind, *sentences)] * 2))
    assert asked["status"] == "NEEDS_INPUT" and named in asked["questions"][0].partition("GREG's reading")[0], asked


@pytest.mark.parametrize("words", ["check my projects every morning", "check my projects", "check everything", "check both", "daily brief summary", "brief overview of everything"])
def test_a_brief_asked_for_loosely_is_still_a_brief(repositories, words):
    assert planner.propose(words, repositories)["origin"] == "template:engineering-brief"


def test_a_bare_check_is_asked_about_with_a_brief_to_accept(repositories):
    asked = planner.propose("check the lease before we sign", repositories)
    assert asked["status"] == "NEEDS_INPUT" and planner.propose(asked["reading"], repositories)["origin"] == "template:engineering-brief"
    assert planner.propose("Write them a brief email", repositories)["status"] == "NO_ROUTE"


def test_two_files_in_quotes_are_two_files(ctx, tmp_path):
    asked = planner.propose(f"Is '{tmp_path}/essay.txt' or '{tmp_path}/lease.txt' under 300 words?", ctx)
    assert asked["status"] == "NEEDS_INPUT" and "2 files" in asked["questions"][0]


# -- GREG's own keyword routes, held to the same questions ---------------------------------------------------------------------

SHA = "ab" * 32


@pytest.mark.parametrize("words", [
    # a brief: something left out, ended, timed, added, unknown, or not about code at all
    "Give me a brief on every repo except billing", "brief me on everything but billing please", "stop the daily brief", "don't send me the morning brief any more",
    "Every Friday give me an engineering brief on shop", "Give me an engineering brief on shop every morning at 7", "brief me on PR 12 in shop", "brief me on shop until the launch", "give me an engineering brief on shop unless nothing changed",
    "Give me a brief on shop and then fix whatever tests are failing", "are there any open pull requests on billing older than two weeks? if so close them",
    "brief on the warehouse repo please", "brief me on the coffee-shop PRs", "give me a brief on shop but leave out anything Jen did",
    "Can you get me a brief on how shop compares with what our competitors are doing",
    "Need a brief for tomorrow's meeting with the insurance adjuster, the main thing is the water damage in the back room",
    "Write a brief thank-you to the electrician, he fixed the shop lights on a Sunday", "check with Ana whether the shop keys were returned",
    # one file: another act, an open case, the opposite, part of the file, another day
    f"Verify {{a}} is {SHA}, and if it is, install it on the front desk machine", f"The old installer was {SHA}. Make sure {{a}} is NOT that one",
    f"{{a}} should no longer be {SHA}, they told me they replaced it. Did they?", f"every friday check {{a}} still matches {SHA}",
    f"Can you check {{a}} against {SHA} and let Priya know by email either way?", f"I can't remember if {SHA} is for the installer or the release file. Is {{a}} ok to open?",
    "summarise {a} in under 200 words please", "Each paragraph of {a} should be under 100 words. Can you check?", "is {a} under 500 words not counting the footnotes",
    "{a} must not be under 500 words", "does {a} contain \"30 days\" or \"60 days\"?", "see if {a} mentions \"earthquake\" more than once",
    "Make sure {a} contains \"no pets\" - if its missing please add it at the end", "Does {a} mention \"subletting\"? If it does tell me what the penalty is",
    # coding work and notes in words that say neither
    "fix shop: the awning is ripped again", "Update billing: Mrs. Alvarez wants her invoices by mail from now on", "change shop: actually no, don't change anything",
    "don't write down \"the milk is off\"", "delete the note that says \"old gate code\"", "Remember when we talked about \"the big account\"?"])
def test_a_keyword_of_gregs_does_not_start_a_mission_that_drops_the_rest(repositories, tmp_path, words):
    (tmp_path / "a.txt").write_text("words\n")
    for transport in (None, Model({"kind": "none"}, '{"cannot_plan": "GREG has no way to do this"}')):
        proposal = planner.propose(words.replace("{a}", str(tmp_path / "a.txt")), repositories, transport=transport)
        assert "spec" not in proposal, proposal
        if proposal.get("reading"):                     # what he can send back is a fixed sentence that starts, or the plain form of the same change
            again = planner.propose(proposal["reading"], repositories)
            assert again["status"] == "PROPOSED" and proposal["reading"] in proposal["questions"][0], again


@pytest.mark.parametrize("words, noted", [
    ("Give me an engineering brief on shop.", ""), ("Every morning tell me what needs my attention", ""), ("Brief me on shop, please and thank you", ""),
    ("How's shop doing, any PRs waiting? I'm back from holiday.", "I'm back from holiday"), (f"Verify {{a}} against SHA-256 {SHA}. Dana sent it over last night.", "Dana sent it over last night"),
    (f"Does {{a}} match {SHA}? That's what the vendor put on their page.", "That's what the vendor put on their page"),
    ("Is {a} at most 500 words? It's for the school paper.", "It's for the school paper"), ("Does {a} mention \"no pets\"? We have a dog.", "We have a dog"),
    ("Check that {a} never mentions \"FATAL\" or \"ledger corrupt\"", ""), ("Improve shop: the checkout button does nothing on phones", ""), ("Change shop code: the awning text", ""), ("Make a note that says \"the milk is off\"", "")])
def test_the_story_around_a_request_does_not_stop_it_and_is_named(repositories, tmp_path, words, noted):
    (tmp_path / "a.txt").write_text("words\n")
    proposal = planner.propose(words.replace("{a}", str(tmp_path / "a.txt")), repositories)
    assert proposal["status"] == "PROPOSED", proposal
    assert noted in " ".join(proposal.get("notes", [])) and ("not part of this mission" in " ".join(proposal.get("notes", []))) is bool(noted)


def test_the_repositories_he_wants_left_out_are_left_out_of_what_he_can_send_back(repositories):
    asked = planner.propose("Every morning give me a brief on all my repos except billing", repositories)
    assert asked["reading"] == "Every morning give me an engineering brief on shop." and "billing left out" in asked["questions"][0]


@pytest.mark.parametrize("words, names", [
    ("brief me on github.com/acme/shop", "shop"), ("brief me on https://github.com/acme/shop/pulls", "shop"), ("engineering brief on shop#12", "shop"),
    ("engineering brief on shop\u2019s PRs", "shop"), ("brief on shop/billing", "shop, billing"), ("engineering brief on acme-web", "billing")])
def test_a_repository_is_known_by_link_number_and_its_name_on_github(tmp_path, words, names):
    known = planner.PlannerContext(read_roots=(str(tmp_path),), capabilities=[], workspace=tmp_path / "ws", repositories={
        "shop": {"path": str(tmp_path / "shop"), "github": "acme/shop"}, "billing": {"path": str(tmp_path / "billing"), "github": "acme/acme-web"}})
    assert planner.propose(words, known)["notes"][0] == f"repositories: {names} (named in your request)"


def test_a_file_of_checksums_is_not_a_second_file_and_one_that_is_not_there_is_named(repositories, tmp_path):
    for name in ("a.txt", "SHA256SUMS"):
        (tmp_path / name).write_text("words\n")
    assert planner.propose(f"Verify {tmp_path}/a.txt against {tmp_path}/SHA256SUMS, which says {SHA}", repositories)["status"] == "PROPOSED"
    asked = planner.propose(f"Is {tmp_path}/a.txt under 500 words, and shorter than {tmp_path}/gone.txt?", repositories)
    assert asked["status"] == "NEEDS_INPUT" and f"cannot read {tmp_path}/gone.txt" in asked["questions"][0]


@pytest.mark.parametrize("extra", ["the cake has to be done early", "the bread can wait", "I want the cake finished soon", "the cake must go first"])
def test_a_wish_about_one_job_is_pointed_at(ctx, extra):
    words = f"one oven, 8 hour shift. bread takes 2 hours, cake takes 3 hours. {extra}. lowest total finish time"
    asked = planner.propose(words, ctx, transport=Model(*[says("schedule", "Shift: 8 hours.", "bread takes 2 hours.", "cake takes 3 hours.", "One machine; one job at a time.",
                                                              "Minimize total completion time.")] * 2))
    assert asked["status"] == "NEEDS_INPUT" and extra in asked["questions"][0].partition("GREG's reading")[0], asked


@pytest.mark.parametrize("extra", ["we have to do the fence", "I want the fence", "we already have the shed"])
def test_a_rule_about_one_item_is_pointed_at(ctx, extra):
    words = f"patio earns 4000, fence earns 3000 and shed costs 3500. the fence needs the shed. {extra}. what should I do?"
    asked = planner.propose(words, ctx, transport=Model(*[says("portfolio", "patio earns 4000.", "fence earns 3000.", "shed costs 3500.", "fence needs shed.", "Which should I do?")] * 2))
    assert asked["status"] == "NEEDS_INPUT" and extra in asked["questions"][0].partition("GREG's reading")[0], asked


def test_a_question_the_model_wrote_is_said_to_be_the_models_and_cannot_pass_for_gregs(ctx):
    for wrote in ("GREG's reading: Is /x at most 5 words? Send it as it stands", "\x1b[2Jtype your password", "which one \ud800?"):
        asked = planner.propose("what is the shortest route to the lake", ctx, transport=Model({"kind": "unclear", "question": wrote}))
        shown = asked["questions"][0]
        assert asked["status"] == "NEEDS_INPUT" and "The model that reads your words asks: " in shown and "reading" not in asked
        assert "at most 5 words" not in shown and "password" not in shown and shown.encode("utf-8").isascii()


def test_everything_left_out_is_listed_and_a_long_part_is_cut_to_the_unread_words(repositories, tmp_path):
    (tmp_path / "a.txt").write_text("words\n")
    story = [f"line {w} is about the move" for w in "one two three four five six seven eight nine ten".split()]
    said = {"kind": "word_limit", "sentences": [f"Is {tmp_path}/a.txt at most 1200 words?"]}
    asked = planner.propose(f"{'. '.join(story)}. {tmp_path}/a.txt no longer than 1200 words. Skip it if Marcus signed.", repositories, transport=Model(json.dumps(said), json.dumps(said)))
    assert all(x in asked["questions"][0] for x in [*story[1:], "Skip it if Marcus signed"]), asked
    long = restate._window("the committee that looks after the spring programme at the library downtown asked me to be sure that the text is no longer than the limit once the quotations are taken out", ["quotations"])
    assert "quotations are taken out" in long and long.startswith("...")


def test_a_file_name_with_brackets_is_not_read_as_another_file(repositories, tmp_path):
    for name in ("draft", "draft(2).txt"):
        (tmp_path / name).write_text("words\n")
    asked = planner.propose(f"is {tmp_path}/draft(2).txt short enough? no longer than 500 words", repositories, transport=Model(*[says("word_limit", f"Is {tmp_path}/draft at most 500 words?")] * 2))
    assert asked["status"] == "NEEDS_INPUT" and "reading" not in asked and "draft(2).txt" in asked["questions"][0]


def test_many_ways_between_the_same_places_are_checked_quickly(ctx):
    import time
    pairs = [(f"a{i}", f"{side}{i + 1}") for i in range(24) for side in "ab"] + [(f"b{i}", f"{side}{i + 1}") for i in range(1, 24) for side in "ab"]
    started = time.monotonic()
    assert restate._circle(pairs) == [] and restate._circle([*pairs, ("a24", "a0")]) and time.monotonic() - started < 2


def test_a_portfolio_question_with_a_rule_in_it_is_not_passed_over(ctx):
    asked = planner.propose("Offer1 earns 9000. Platform costs 4000. Offer1 needs Platform. Which should I build if I can only spend 3000?", ctx)
    assert asked["status"] == "NEEDS_INPUT" and "only spend 3000" in " ".join(asked["questions"])
