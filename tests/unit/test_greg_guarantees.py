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
from greg.templates import human_work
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
    ("any purchase", {"budget": 5}, "budget_usd is 5"),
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
    assert set(records["nothing is sent, published or paid"]["categories"]) == {"contact", "spend"}
    assert records["keep the tone calm"]["status"] == "ADVISORY"
    with pytest.raises(MissionError, match="constraints entry"):
        validate_mission(spec(tmp_path, constraints=["nothing is paid"], budget=3))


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
