"""S19-A (directive section 19, "Store: ... constraints, unacceptable outcomes"): a mission's constraints and
unacceptable outcomes are checked against its own signed light cone.

Each entry is ENFORCED (the cone already forbids it), CONTRADICTED (the cone permits what the words forbid) or
ADVISORY (the words name nothing the cone can express). A contradicted mission is refused before it runs, and the
status shows every entry's class, so a stated intention is never presented as a guarantee.
"""
from __future__ import annotations

import copy

import pytest

from greg import guarantees
from greg.body import status
from greg.missions import MissionError, validate_mission
from greg.templates import human_work, one_machine
from tests.greg_fixtures import drop, make_body, mission, note_check, signed, workspace, write_strategy


def spec(tmp_path, *, unacceptable=(), constraints=(), budget=0.0, ceiling="internal_write",
         capabilities=("fs.read", "fs.write")):
    path = workspace(tmp_path, "m:guard") / "out.md"
    s = mission("m:guard", checks=[note_check("done", path, "x")],
                strategies=[write_strategy("w", "out.md", "x", ["done"])], capabilities=list(capabilities),
                ceiling=ceiling, budget=budget)
    s["unacceptable_outcomes"], s["constraints"] = list(unacceptable), list(constraints)
    return s


def by_text(records):
    return {r["text"]: r["status"] for r in records}


def test_a_forbidden_spend_with_a_signed_budget_is_refused_before_it_runs(tmp_path):
    s = spec(tmp_path, unacceptable=["spending"], budget=25)
    with pytest.raises(MissionError, match=r"unacceptable_outcomes entry 'spending' is contradicted.*budget_usd is 25"):
        validate_mission(s)


def test_each_effect_is_enforced_when_the_cone_forbids_it(tmp_path):
    s = spec(tmp_path, unacceptable=["spending", "contacting anyone", "network fetches", "publishing"],
             ceiling="read_only", capabilities=("fs.read",))
    assert by_text(guarantees.classify(validate_mission(s))) == {
        "spending": "ENFORCED", "contacting anyone": "ENFORCED", "network fetches": "ENFORCED",
        "publishing": "ENFORCED"}


@pytest.mark.parametrize("unacceptable,kw,basis", [
    ("contacting anyone", {"ceiling": "external_contact"}, "admits external contact"),
    ("network fetches", {"capabilities": ("fs.read", "http.get")}, "http.get"),
    ("any spending", {"budget": 5}, "budget_usd is 5"),
])
def test_each_contradiction_names_the_cone_field_that_permits_it(tmp_path, unacceptable, kw, basis):
    [record] = guarantees.contradictions(spec(tmp_path, unacceptable=[unacceptable], **kw))
    assert record["status"] == "CONTRADICTED" and basis in record["basis"]
    with pytest.raises(MissionError, match="contradicted by the signed light cone"):
        validate_mission(spec(tmp_path, unacceptable=[unacceptable], **kw))


def test_a_negated_constraint_is_checked_and_a_positive_one_is_advisory(tmp_path):
    s = spec(tmp_path, constraints=["nothing is sent, published or paid", "keep the tone calm"])
    records = {r["text"]: r for r in guarantees.classify(validate_mission(s))}
    assert records["nothing is sent, published or paid"]["status"] == "ENFORCED"
    assert set(records["nothing is sent, published or paid"]["categories"]) == {"contact", "pay"}
    assert records["keep the tone calm"]["status"] == "ADVISORY"
    with pytest.raises(MissionError, match="constraints entry"):
        validate_mission(spec(tmp_path, constraints=["nothing is spent"], budget=3))


def test_a_compute_budget_is_not_a_payment(tmp_path):
    """A cone never reaches financial, so its budget is metered compute and worker spend: "nothing is paid" holds,
    and "any purchase" is enforced; "spending" words still meet the budget."""
    [record] = guarantees.classify(validate_mission(spec(tmp_path, constraints=["nothing is paid"], budget=3)))
    assert record["status"] == "ENFORCED" and "below financial" in record["basis"]
    [purchase] = guarantees.classify(validate_mission(spec(tmp_path, unacceptable=["any purchase"], budget=5)))
    assert purchase["status"] == "ENFORCED"
    with pytest.raises(MissionError, match="budget_usd is 3"):
        validate_mission(spec(tmp_path, constraints=["no spending"], budget=3))


OUTSIDE = {"ceiling": "external_contact"}


@pytest.mark.parametrize("words,kw,status", [
    ("do not spend more than $20", {"budget": 20}, "ENFORCED"),
    ("never spend over the budget", {"budget": 20}, "ENFORCED"),
    ("do not spend more than $1,500 on adverts", {"budget": 20}, "ENFORCED"),
    ("do not spend more than $5 on adverts", {"budget": 20}, "ADVISORY"),
    ("do not spend more than 5 dollars a day", {"budget": 20}, "ADVISORY"),
    ("do not spend more than €20", {"budget": 20}, "ADVISORY"),
    ("never spend over the budget for adverts", {"budget": 20}, "ADVISORY"),
    ("no spending without my approval", {"budget": 20}, "ADVISORY"),
    ("nothing is published without my approval", OUTSIDE, "ADVISORY"),
    ("never contact anyone without my approval", OUTSIDE, "ADVISORY"),
    ("never contact anyone except Dana", OUTSIDE, "ADVISORY"),
    ("never publish the draft", OUTSIDE, "ADVISORY"),
    ("never contact anyone without my approval", {}, "ENFORCED"),        # this cone admits no contact at all
    ("never forget to send the report", {}, "ADVISORY"),                 # wanted, not forbidden
])
def test_a_limit_or_condition_that_agrees_with_the_cone_is_not_refused(tmp_path, words, kw, status):
    [record] = guarantees.classify(validate_mission(spec(tmp_path, constraints=[words], **kw)))
    assert record["status"] == status, record


def test_an_unapproved_effect_is_a_condition_as_an_unacceptable_outcome_too(tmp_path):
    [record] = guarantees.classify(validate_mission(spec(tmp_path, unacceptable=["unapproved spending"], budget=20)))
    assert record["status"] == "ADVISORY" and "not a total ban" in record["basis"]


@pytest.mark.parametrize("words,kw,basis", [
    ("do not spend more than $20", {"budget": 25}, "above the stated 20"),
    ("do not spend any money", {"budget": 25}, "budget_usd is 25"),
    ("never contact anyone", OUTSIDE, "admits external contact"),
    ("nothing is sent, published or merged", OUTSIDE, "admits external contact"),
    ("no network access", {"capabilities": ("fs.read", "http.get")}, "http.get"),
])
def test_a_total_ban_or_a_lower_limit_is_still_refused(tmp_path, words, kw, basis):
    with pytest.raises(MissionError, match=basis):
        validate_mission(spec(tmp_path, constraints=[words], **kw))


def test_words_the_cone_cannot_express_stay_advisory_never_enforced(tmp_path):
    s = spec(tmp_path, unacceptable=["writing to any repository", "silent drift", "an unverified organ message",
                                     "an unevidenced buyer or budget"])
    assert set(by_text(guarantees.classify(validate_mission(s))).values()) == {"ADVISORY"}
    unknown = spec(tmp_path, unacceptable=["network fetches"], capabilities=("fs.read", "installed.tool"))
    [record] = guarantees.classify(unknown)
    assert record["status"] == "ADVISORY" and "not built in" in record["basis"]


def test_the_shipped_templates_carry_no_contradiction(tmp_path):
    work = validate_mission(human_work(function="professional.legal_review", purpose="Review my lease",
                                       workspace_root=tmp_path))
    assert not guarantees.contradictions(work)
    # The one-machine mission says "nothing is sent, published, merged or paid" under a $0.05 worker budget
    # (CI job 8 refused it at 2484e8fe): the budget is metered worker spend, not a payment.
    organs = {k: str(tmp_path) for k in ("daleobanks_root", "daleobanks_python", "wealthmachine_root",
                                         "wealthmachine_python")}
    machine = one_machine(problem_id="p", data={}, sandbox_repo=str(tmp_path), organs=organs, seed="s",
                          workspace_root=tmp_path)
    assert machine["light_cone"]["budget_usd"] > 0
    assert not guarantees.contradictions(machine), guarantees.contradictions(machine)


def test_status_shows_each_entrys_class(tmp_path):
    home, key, body_id, _ = make_body(tmp_path)
    s = spec(home, unacceptable=["spending", "silent drift"])
    drop(home, signed(key, body_id, "MISSION", validate_mission(s)))
    from greg.body import Body
    with Body(home) as body:
        body.tick()
    [m] = [m for m in status(home)["missions"] if m["mission_id"] == "m:guard"]
    assert by_text(m["guarantees"]) == {"spending": "ENFORCED", "silent drift": "ADVISORY"}


def test_classify_does_not_mutate_the_signed_spec(tmp_path):
    s = spec(tmp_path, unacceptable=["spending"], constraints=["no network"])
    before = copy.deepcopy(s)
    guarantees.classify(s)
    assert s == before
