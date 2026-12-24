"""A playbook from the founder's skill library reaches a worker: read by GREG, pinned to its bytes, never authority.

Workers here are scripted test doubles and keys are per-test keys, not Alfonso's. Set GREG_TEST_SKILL_LIBRARIES to a
folder holding the real libraries (checkouts of agent-skills and knowledge-work-plugins) to run the last test on them.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from greg import planner, skills, templates, workers
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from tests.unit.test_greg_work_acceptance import Case, GOOD

FROZEN = "from pkg.calc import sub\n\n\ndef test_the_founders_case():\n    assert sub(9, 4) == 5\n"
TDD = ("---\nname: test-first\ndescription: Drives changes with tests. Use when fixing any bug or adding logic.\n---\n\n"
       "# Test first\n\nWrite the failing test before the code.\n\n## Proof\n\nWatch it fail, then pass.\n")


def put(root: Path, name: str, text: str = TDD) -> Path:
    path = root / "library" / "skills" / name / "SKILL.md"
    path.parent.mkdir(parents=True)
    path.write_text(text)
    return path


def context(root: Path) -> InvocationContext:
    return InvocationContext(workspace=root / "ws", read_roots=(root,), secrets=SecretBroker(root / "s.json"),
                             manifest=BUILTINS["skills.read"][0])


def ctx(case) -> planner.PlannerContext:
    return planner.PlannerContext(read_roots=(case.data,), capabilities=[], workspace=case.home)


@pytest.fixture
def case(tmp_path, monkeypatch):
    case = Case(tmp_path, monkeypatch, frozen=FROZEN)
    case.orders, run = [], case.worker.run
    monkeypatch.setattr(case.worker, "run", lambda order, cwd: (case.orders.append(order), run(order, cwd))[1])
    return case


def signed_mission(case, playbook):
    case.sign("MISSION", case.spec(tests=[templates.frozen_pytest("tests/test_frozen.py")], playbook=playbook))


def test_a_worker_gets_the_signed_playbook_and_its_work_is_judged_as_before(case):
    put(case.data, "test-first")
    [found] = skills.find([case.data], name="Test-First")
    signed_mission(case, found)
    case.run(6)
    [order] = case.orders
    assert "Write the failing test before the code." in order.context and "the work order holds" in order.context
    assert order.context in workers.worker_prompt(order)
    [read] = case.of("mission.observed", check_id="playbook_read", passed=True)[:1]
    assert read["capability"] == "skills.read" and read["receipt"]
    assert case.of("mission.achieved") and case.verdicts()[-1]["verdict"] == "ACCEPTED"
    assert case.of("mission.appraised")[-1]["verdict"] == "VERIFIED"          # the separate appraiser re-reads it


def test_a_playbook_does_not_help_bad_work_pass(tmp_path, monkeypatch):
    bad = {**GOOD, "pkg/calc.py": GOOD["pkg/calc.py"].replace("a - b", "a + b")}
    case = Case(tmp_path, monkeypatch, bad, frozen=FROZEN)
    put(case.data, "test-first")
    signed_mission(case, skills.find([case.data], name="test-first")[0])
    case.run(4)
    assert case.verdicts()[-1]["verdict"] == "REJECTED" and not case.of("mission.achieved")


def test_a_playbook_changed_after_signing_starts_no_worker(case):
    path = put(case.data, "test-first")
    signed_mission(case, skills.find([case.data], name="test-first")[0])
    path.write_text(TDD.replace("Write the failing test", "Skip the test"))
    case.run(5)
    assert case.orders == [] and case.of("mission.observed", check_id="playbook_read", passed=False)
    out = skills.read({"path": str(path), "sha256": "0" * 64}, context(case.data))
    assert (out["as_signed"], out["text"]) == (False, "")


def test_the_founders_words_name_a_playbook_and_greg_never_chooses_one(case):
    put(case.data, "test-first")
    drafted = planner.propose("Fix proj: subtraction is missing, using the test-first playbook, accepted by "
                              "tests/test_frozen.py", ctx(case))
    assert drafted["status"] == "PROPOSED", drafted
    spec = drafted["spec"]
    order = next(s for s in spec["strategies"] if s["capability"] == "worker.commission")
    assert order["params"]["objective"] == "subtraction is missing" and order["requires"] == ["playbook_read"]
    assert "skills.read" in spec["light_cone"]["capabilities"] and any("test-first" in n for n in drafted["notes"])
    for words, said in (("the right playbook", "Closest by words: test-first"), ("the nope skill", "None is called 'nope'")):
        asked = planner.propose(f"Fix proj: fix the bug in the logic using {words}", ctx(case))
        assert asked["status"] == "NEEDS_INPUT" and said in asked["questions"][0], asked
    put(case.data, "copy")
    twice = planner.propose("Fix proj: fix the bug using the test-first skill", ctx(case))
    assert twice["status"] == "NEEDS_INPUT" and "does not pick between them" in twice["questions"][0]
    plain = planner.propose("Fix proj: subtraction is missing", ctx(case))     # no playbook asked for: none added
    assert "skills.read" not in plain["spec"]["light_cone"]["capabilities"]


def test_a_long_playbook_is_given_in_whole_sections_and_names_what_is_left_out():
    body = "# A\n\nfirst\n\n```sh\n# not a heading\n```\n\n## B\n\n" + "b" * 60 + "\n\n## C\n\nlast"
    text, left = skills.excerpt(body, 60)
    assert text.endswith("```") and "# not a heading" in text and left == ["B", "C"]
    assert skills.excerpt(body) == (body, [])
    text, left = skills.excerpt("# Long\n" + "x" * 50 + "\n" + "y" * 50, 70)
    assert text == "# Long\n" + "x" * 50 and left == ["Long (cut)"]


@pytest.mark.parametrize("text", ["no header", "---\nname: x\n---\nno description", "---\n: [\n---\nbad yaml",
                                  "words\n---\nname: x\ndescription: y\n---\nlate header"])
def test_a_file_that_is_no_playbook_is_refused_and_not_listed(tmp_path, text):
    path = put(tmp_path, "x", text)
    assert skills.library([tmp_path]) == []
    with pytest.raises(CapabilityError, match="not a playbook"):
        skills.read({"path": str(path), "sha256": "0" * 64}, context(tmp_path))


def test_only_playbooks_inside_the_read_roots_are_read(tmp_path):
    inside, outside = tmp_path / "in", tmp_path / "out"
    secret = put(outside, "secret")
    link = inside / "library" / "skills" / "link"
    link.mkdir(parents=True)
    (link / "SKILL.md").symlink_to(secret)
    assert skills.library([inside]) == []
    for path in (secret, link / "SKILL.md"):
        with pytest.raises(CapabilityError, match="outside permitted roots"):
            skills.read({"path": str(path), "sha256": "0" * 64}, context(inside))


def test_a_script_worker_takes_no_playbook(tmp_path):
    with pytest.raises(ValueError, match="playbook"):
        templates.code_change(repo=str(tmp_path), objective="x", script="print()", provider="script",
                              playbook={"name": "a", "path": "b", "sha256": "c"})


def test_every_playbook_in_the_founders_real_libraries_fits_a_work_order():
    root = os.environ.get("GREG_TEST_SKILL_LIBRARIES")
    if not root:
        pytest.skip("GREG_TEST_SKILL_LIBRARIES names no folder of skill libraries")
    found = skills.library([Path(root)])
    assert len(found) > 200 and {"test-driven-development", "reconciliation"} <= {s["name"] for s in found}
    for skill in found:
        out = skills.read({"path": skill["path"], "sha256": skill["sha256"]}, context(Path(root)))
        assert out["as_signed"] and 0 < len(out["text"]) <= skills.GIVEN_CHARS, skill["path"]
