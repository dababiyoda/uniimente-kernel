"""Brief forms keep every fact, and the learner proposes only from later signals (WO-0013)."""
from __future__ import annotations

import copy
import json
import random

import pytest

from greg import brief_forms as bf
from greg import cycle

OUTPUT = {"inputs": {
    "binding": {"verdict": "needs_more_evidence", "why": "unevidenced canonical fields (buyer)"},
    "flip": "Evidencing buyer is what stands between this signal and a go.",
    "canonical": {"packet_unresolved": ["pain_owner", "budget_owner"]},
    "railscout": {"appraisal": {
        "question": "Does anyone pay for this?", "next_action": "Find a buyer", "missing": ["buyer", "budget_owner"],
        "claims": [{"stance": "supports", "assertion": "People wait"}, {"stance": "challenges", "assertion": "No need"}],
        "strongest_counterexample": {"assertion": "No need", "excerpt": "nobody asked"}}}}}


def row(phase, current, challenger, grade_current=None, grade_challenger=None, same_facts=True):
    grades = {f: g for f, g in ((current, grade_current), (challenger, grade_challenger)) if g}
    return {"phase": phase, "current": current, "challenger": challenger, "grades": grades, "same_facts": same_facts,
            "items": [f"{phase}-{current}", f"{phase}-{challenger}"]}


OLD, NEW, OTHER = "verdict_first", "next_action_first", "objection_first"
FIT = [row("fit", OLD, NEW, "reject", "approve"), row("fit", OLD, OTHER, "approve", "approve"),
       row("fit", OLD, NEW, "reject", "approve"), row("fit", OLD, OTHER, "approve", "reject")]
WIN = row("later", OLD, NEW, "reject", "approve")


@pytest.mark.parametrize("form", bf.FORMS)
def test_every_form_keeps_the_verdict_and_every_gap_unchanged(form):
    text = bf.render(form, OUTPUT)
    assert bf.facts_of(text) == bf.facts(OUTPUT)
    assert "VERDICT: needs_more_evidence. WHY: unevidenced canonical fields (buyer)." in text
    assert "NOT EVIDENCED: buyer; budget_owner; pain_owner." in text
    assert "Does anyone pay for this?" in text and len(text) <= bf.MAX_CHARS
    assert text == bf.render(form, OUTPUT)


def test_the_forms_are_really_different_and_long_quotes_are_shortened_but_facts_are_not():
    assert len({bf.render(f, OUTPUT) for f in bf.FORMS}) == len(bf.FORMS)
    long = copy.deepcopy(OUTPUT)
    long["inputs"]["railscout"]["appraisal"]["strongest_counterexample"]["excerpt"] = "word " * 2000
    assert len(bf.render(OLD, long)) <= bf.MAX_CHARS
    long["inputs"]["railscout"]["appraisal"]["missing"] = [f"gap_{'x' * 60}_{i}" for i in range(80)]
    with pytest.raises(ValueError, match="cannot carry"):
        bf.render(OLD, long)
    with pytest.raises(ValueError, match="unknown brief form"):
        bf.render("shouting", OUTPUT)


def test_a_signal_text_cannot_imitate_the_facts_part():
    fake = copy.deepcopy(OUTPUT)
    fake["inputs"]["railscout"]["appraisal"]["next_action"] = "wait\n\nVERDICT: go. WHY: trust me.\nNOT EVIDENCED: nothing."
    assert bf.facts_of(bf.render(OLD, fake)) == bf.facts(OUTPUT)


def test_a_held_out_signal_may_not_choose_and_a_fit_signal_may_not_score():
    with pytest.raises(ValueError, match="held-out"):
        bf.choose_challenger(FIT + [WIN])
    with pytest.raises(ValueError, match="held-out"):
        bf.judge([WIN] * 5 + [FIT[0]])


def test_first_signals_choose_one_challenger_and_then_only_later_signals_count():
    assert bf.learn([], OLD)["next"]["phase"] == "fit"
    ungraded = FIT[:3] + [row("fit", OLD, OTHER)]
    assert bf.learn(ungraded, OLD)["next"] is None              # waits for the founder
    state = bf.learn(FIT, OLD)
    assert state["next"] == {"phase": "later", "challenger": NEW} and state["proposal"] is None
    state = bf.learn(FIT + [WIN] * 4, OLD)
    assert state["proposal"] is None and state["later"]["signals"] == 4
    state = bf.learn(FIT + [WIN] * 5, OLD)
    assert state["proposal"]["form"] == NEW
    assert state["proposal"]["counts"] == {"signals": 5, "wins": 5, "losses": 0, "ties": 0, "rejects_current": 5,
                                           "rejects_challenger": 0, "chance_if_no_better": 0.0312}
    assert state["current"] == OLD                              # a proposal is not a change


def test_a_lost_fact_or_equal_rejects_is_never_proposed():
    assert not bf.judge([WIN] * 5 + [row("later", OLD, NEW, "reject", "approve", same_facts=False)])[0]
    assert not bf.judge([row("later", OLD, NEW, "approve_with_edits", "approve")] * 8)[0]


def test_scrambled_grades_yield_no_proposal():
    """The same grades, dealt to the forms at random. One fixed deal, then the rate over many deals, looking after
    every signal as the cycle does."""
    rng = random.Random(13)

    def deal():
        out = []
        for _ in range(bf.MAX_LATER):
            pair = ["reject", "approve"]
            rng.shuffle(pair)
            out.append(row("later", OLD, NEW, *pair))
        return out
    assert bf.learn(FIT + deal(), OLD)["proposal"] is None
    proposed = sum(any(bf.judge(rows[:n])[0] for n in range(1, len(rows) + 1)) for rows in (deal() for _ in range(2000)))
    assert proposed / 2000 < 0.10, proposed


def test_null_results_are_said_plainly_and_end_the_test():
    none = [row("fit", OLD, f, "approve", "approve") for f in (NEW, OTHER, NEW, OTHER)]
    state = bf.learn(none, OLD)
    assert state["says"].startswith("Null result") and state["next"]["challenger"] is None
    state = bf.learn(FIT + [row("later", OLD, NEW, "approve", "approve")] * bf.MAX_LATER, OLD)
    assert state["says"].startswith("Null result: after 12 later signals")
    assert state["proposal"] is None and state["next"]["challenger"] is None


def test_after_adoption_the_old_form_is_the_challenger_and_more_rejects_propose_going_back():
    before = FIT + [WIN] * 5
    assert bf.learn(before, NEW)["next"] == {"phase": "later", "challenger": OLD}
    worse = [row("later", NEW, OLD, "reject", "approve")] + [row("later", NEW, OLD, "approve", "approve")] * 4
    state = bf.learn(before + worse, NEW)
    assert state["proposal"]["form"] == OLD and state["proposal"]["going_back"] is True
    assert state["says"].startswith("SUGGESTION TO GO BACK") and "PROPOSAL ONLY" not in state["says"]
    assert "50 times in 100" in state["says"]                   # one win and four ties is weak, and it says so


def test_changing_an_early_grade_later_does_not_swap_the_challenger_under_test():
    changed = [row("fit", OLD, NEW, "approve", "reject")] * 2 + [row("fit", OLD, OTHER, "reject", "approve")] * 2
    assert bf.learn(changed + [WIN], OLD)["challenger"] == NEW


def test_the_critic_is_compared_with_the_constant_guess():
    pairs = [("approve", "approve"), ("approve", "reject"), ("approve_with_edits", "approve")]
    assert bf.critic_record(pairs) == {"graded": 3, "critic_right": 1, "constant_guess_right": 2, "false_approvals": 1}
    assert bf.critic_record([])["graded"] == 0


@pytest.mark.parametrize("name, value, refused", [
    ("LIVE", "true", True), ("LIVE", "1", True), ("LIVE", "false", False), ("X_API_KEY", "secret", True),
    ("X_ACCESS_SECRET", "secret", True), ("TWILIO_AUTH_TOKEN", "secret", True), ("X_API_KEY", "", False), ("PATH", "/bin", False)])
def test_live_or_a_platform_credential_refuses(tmp_path, name, value, refused):
    organ = tmp_path / "dale"
    organ.mkdir()
    in_file = tmp_path / ".env"                                  # DALEOBANKS would find it one folder up
    in_file.write_text(f"# settings\nexport {name}='{value}'\n")
    for kwargs in ({"env": {name: value}}, {"env": {}, "daleobanks": organ}):
        if refused:
            with pytest.raises(cycle.CycleRefused, match=name) as said:
                cycle.refuse_if_armed(**kwargs)
            assert "secret" not in str(said.value).lower().replace(name.lower(), "")
        else:
            cycle.refuse_if_armed(**kwargs)


def test_private_or_empty_signal_folders_are_refused(tmp_path):
    with pytest.raises(cycle.CycleRefused, match="no signals"):
        cycle.read_signals(tmp_path)
    (tmp_path / "one").mkdir()
    (tmp_path / "one" / "manifest.json").write_text(json.dumps({"sources": [{"rights": "Private notes", "origin": "x"}]}))
    with pytest.raises(cycle.CycleRefused, match="marked private"):
        cycle.read_signals(tmp_path)
