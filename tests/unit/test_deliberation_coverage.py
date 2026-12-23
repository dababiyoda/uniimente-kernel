"""Directive section 65: a record answers each named Pass 1 criterion and Pass 2 risk, or is refused.

tools/deliberation_coverage.py reads the item names from the directive source. The good record used here is this
unit's own (docs/collaboration/deliberation-two-pass-coverage-20261223.json), which carries a full block although
its date exempts it; each hostile case changes one thing in it.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests" / "unit"))

import deliberation_coverage as dc  # noqa: E402
import test_deliberation_records as records  # noqa: E402

EXAMPLE = "docs/collaboration/deliberation-two-pass-coverage-20261223.json"
ITEMS = dc.required_items()
ALL = [(name, item) for name, wanted in ITEMS.items() for item in wanted]


@pytest.fixture
def good() -> dict:
    return json.loads((ROOT / EXAMPLE).read_text(encoding="utf-8"))


def only(record) -> str:
    """The one refusal a single defect causes."""
    errors = dc.coverage_errors(record, ITEMS)
    assert len(errors) == 1, errors
    return errors[0]


def save(folder: Path, name: str, record) -> Path:
    path = folder / name
    path.write_text(record if isinstance(record, str) else json.dumps(record), encoding="utf-8")
    return path


# ------------------------------------------------------------------ the item list

def test_the_items_are_the_directives_own():
    """Read a second way: every bullet between section 65's two labels, in both copies of the source."""
    text = (ROOT / dc.DIRECTIVE).read_text(encoding="utf-8")
    parts = text.split(dc.HEADING)[1:]
    assert len(parts) == 2
    for part in parts:
        criteria = part.split("\nTest:\n")[1].split("\nStrengthen.\n")[0]
        risks = part.split("\nLook for:\n")[1].split("\nDisposition every material downside.")[0]
        assert ITEMS["pass_1"] == [x.strip("* ;.") for x in criteria.splitlines() if x.strip()]
        assert ITEMS["pass_2"] == [x.strip("* ;.") for x in risks.splitlines() if x.strip()]
    assert (len(ITEMS["pass_1"]), len(ITEMS["pass_2"])) == (13, 21)
    assert dc.ALWAYS_ANSWERED <= {item for _, item in ALL}


def _source() -> str:
    return (f"{dc.HEADING}\nPASS 1\nCompare:\n* now;\nTest:\n\n* speed;\n* cost.\n\nStrengthen.\n* stray;\n"
            "PASS 2\nLook for:\n* waste.\n\n66. NEXT SECTION\nTest:\n* not ours;\n")


def test_a_new_directive_item_becomes_required_without_a_code_change(tmp_path):
    path = tmp_path / dc.DIRECTIVE
    path.parent.mkdir(parents=True)
    path.write_text(_source(), encoding="utf-8")
    assert dc.required_items(tmp_path) == {"pass_1": ["speed", "cost"], "pass_2": ["waste"]}
    path.write_text(_source().replace("* cost.", "* cost;\n* reach."), encoding="utf-8")
    assert dc.required_items(tmp_path)["pass_1"] == ["speed", "cost", "reach"]


@pytest.mark.parametrize("text", [
    "", _source().replace("Look for:", "Seek:"), _source().replace("* waste.", ""),
    _source().replace("* cost.", "* speed."), _source() + _source().replace("* cost.", "* price."),
], ids=["absent", "label_gone", "empty_list", "duplicate_item", "copies_disagree"])
def test_a_directive_it_cannot_read_is_an_error_not_an_empty_list(text):
    with pytest.raises(dc.DirectiveError):
        dc.named_items(text)


def test_a_missing_directive_is_an_error(tmp_path, monkeypatch, capsys):
    with pytest.raises(dc.DirectiveError):
        dc.required_items(tmp_path)
    monkeypatch.setattr(dc, "DIRECTIVE", "docs/no-such-source.md")
    assert dc.main([]) == 2 and "cannot read" in capsys.readouterr().err


# ------------------------------------------------------------------ which records must carry it

@pytest.mark.parametrize("rel, required", [
    ("docs/collaboration/deliberation-x-20270104.json", False),
    ("docs/collaboration/deliberation-x-2027-01-04.json", False),
    ("docs/collaboration/deliberation-x-20270105.json", True),
    ("docs/collaboration/deliberation-x-2027-01-05.json", True),
    ("docs/collaboration/deliberation-x.json", True),                          # undated and new
    ("docs/evidence/run/2026-10-28/deliberation.json", True),                  # a folder's date is not the file's
    ("docs/collaboration/deliberation-x-20261399.json", True),                 # not a date
    ("docs/collaboration/deliberation-x-202610011.json", True),                # a longer number, not a date
    ("docs/collaboration/deliberation-replay-of-20261001-20270210.json", True),  # an old date beside the new one
    ("docs/collaboration/deliberation-goal-chase-v0.json", False),
    ("docs/other/deliberation-goal-chase-v0.json", True),                      # the listed name in another folder
])
def test_the_file_name_decides(rel, required):
    assert dc.is_required(rel) is required


# The undated records tracked when the rule was made. Adding one here is a decision a reviewer sees.
PINNED_UNDATED = {
    "docs/collaboration/deliberation-goal-chase-attention.json",
    "docs/collaboration/deliberation-goal-chase-v0.json",
    "docs/decisions/SR001-COMPAT-01.json",
    "docs/evidence/greg-transfer/2026-10-28/deliberation.json",
    "docs/evidence/greg-whole-output-judgment/2026-10-28/deliberation.json",
    "docs/evidence/organ-staffing-figures-2026-10-28/deliberation.json",
    "docs/evidence/pending-construction-realization-2026-10-23/deliberation.json",
}


def test_the_undated_list_only_shrinks():
    assert dc.UNDATED_BEFORE_THE_RULE <= PINNED_UNDATED
    gone = dc.UNDATED_BEFORE_THE_RULE - set(dc.find_records())
    assert not gone, f"listed records no longer in the tree; remove them: {sorted(gone)}"


def test_every_record_in_the_tree_passes_or_is_exempt():
    found = dc.find_records()
    assert set(found) >= set(records.deliberation_records())   # nothing the validator is run over is missed
    refused = {rel: errors[:5] for rel in found if (errors := dc.check(ROOT / rel, rel, ITEMS))}
    assert not refused, f"records that do not answer directive section 65: {refused}"


def test_a_new_record_is_found_by_name_or_by_shape(tmp_path):
    old, new = "docs/deliberation-a-20261001.json", "docs/deliberation-a-20270301.json"
    shaped, planted = "docs/adr-9.json", "tools/collaboration_protocol/deliberation-hidden.json"
    for rel in (old, new, shaped, planted, dc.VALIDATOR_SCHEMA, "docs/half.json", "docs/broken.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text('{"pass_1": {}, "pass_2": {}}')
    (tmp_path / "docs/half.json").write_text('{"pass_1": {"of": "pass_2"}}')
    (tmp_path / "docs/broken.json").write_text('{"pass_1": {}, "pass_2": ')
    assert dc.find_records(tmp_path) == sorted([old, new, shaped, planted])


# ------------------------------------------------------------------ what a block must hold

def test_the_worked_example_passes_both_checks(good):
    assert dc.coverage_errors(good, ITEMS) == []
    assert records.errors_of(EXAMPLE) == []


@pytest.mark.parametrize("name, item", ALL)
def test_each_omitted_item_is_refused(good, name, item):
    del good[name]["coverage"][item]
    assert only(good) == f"{name}.coverage: {item!r} is missing"


@pytest.mark.parametrize("name", ["pass_1", "pass_2"])
@pytest.mark.parametrize("block", [None, [], "all fine", float("nan"), True, -1])
def test_a_missing_or_malformed_block_is_refused(good, name, block):
    good[name]["coverage"] = block
    assert any(f"{name}.coverage: missing or not an object" in e for e in dc.coverage_errors(good, ITEMS))
    del good[name]["coverage"]
    assert any(f"{name}.coverage: missing or not an object" in e for e in dc.coverage_errors(good, ITEMS))


def test_an_unknown_item_is_refused(good):
    good["pass_2"]["coverage"]["Security"] = good["pass_1"]["coverage"]["security"]
    assert "'Security' is not an item section 65 names" in only(good)


@pytest.mark.parametrize("answer", [
    None, True, -1, float("nan"), "a plain string", [], {}, {"finding": "x"}, {"reference": "evidence[0]"},
    {"finding": "x", "reference": "evidence[0]", "not_applicable": "y"},
    {"not_applicable": "x", "reference": "evidence[0]"}, {"finding": "x", "reference": "evidence[0]", "score": 1},
])
def test_an_answer_of_another_shape_is_refused(good, answer):
    good["pass_1"]["coverage"]["security"] = answer
    assert "needs exactly finding and reference" in only(good)


@pytest.mark.parametrize("text", [
    "", "   ", "n/a", "TBD", "No issues found.", "Security was reviewed and is acceptable; no concerns were identified.",
    "Everything looks great and nothing stands out here whatsoever.", "The team carefully examined this area; it is sound.",
    "Sec\u200bur\u200bity re\u200bview\u200bed, no iss\u200bues.",
    "Security security security security security security security", "reads reads reads files files files files",
    None, True, 7, float("nan"), ["reads", "tracked", "files", "only", "never", "writes"],
])
def test_an_empty_or_boilerplate_finding_is_refused(good, text):
    good["pass_1"]["coverage"]["security"]["finding"] = text
    assert "empty or boilerplate" in only(good)


def test_the_same_text_under_two_items_is_refused(good):
    block = good["pass_1"]["coverage"]
    text = "The change touches one script, adds nobody's credentials and is undone by reverting its commit."
    block["feasibility"]["finding"] = f"Feasibility: {text}"
    block["usability"]["finding"] = f"USABILITY - {text.upper()} Reviewed, no issues."   # another name, case and filler
    assert "the same text as pass_1.coverage['feasibility']" in only(good)
    block["usability"]["finding"] = text.replace("script", "scr\u200bipt")            # the same words to a reader
    assert "the same text as pass_1.coverage['feasibility']" in only(good)


def test_one_reason_cannot_wave_away_two_items(good):
    reason = {"not_applicable": "This edit renames one private helper inside a script nobody imports."}
    good["pass_1"]["coverage"]["business capability"] = reason
    good["pass_2"]["coverage"]["business fantasy"] = dict(reason)
    assert "the same text as pass_1.coverage['business capability']" in only(good)


@pytest.mark.parametrize("ref", ["", "pass_1.D99", "D1", "pass_2.D1", "evidence[999]", "evidence[-1]", "evidence[01]", "evidence",
                                 "pass_1.coverage", "pass_1.comparisons.nothing", "../../etc/passwd", None, True, -1,
                                 float("nan"), ["evidence[0]"]])
def test_a_reference_that_names_no_entry_is_refused(good, ref):
    good["pass_1"]["coverage"]["security"]["reference"] = ref
    assert "names no entry in this record" in only(good)


@pytest.mark.parametrize("ref", ["pass_1.A1", "pass_1.D1", "pass_2.W1", "pass_1.comparisons.baseline",
                                 "pass_2.residual_risks[0]", "evidence[0]", "counterevidence[0]"])
def test_each_kind_of_entry_can_be_referenced(good, ref):
    good["pass_1"]["coverage"]["security"]["reference"] = ref
    assert dc.coverage_errors(good, ITEMS) == []


def test_a_reference_dies_with_the_entry_it_named(good):
    good["pass_1"]["coverage"]["security"]["reference"] = f"evidence[{len(good['evidence']) - 1}]"
    good["evidence"].pop()
    assert any("names no entry" in e for e in dc.coverage_errors(good, ITEMS))


@pytest.mark.parametrize("item", sorted(dc.ALWAYS_ANSWERED))
def test_four_items_always_need_a_finding(good, item):
    name = next(n for n, i in ALL if i == item)
    good[name]["coverage"][item] = {"not_applicable": "This edit renames one helper in a script nobody imports."}
    assert "always needs a finding" in only(good)


@pytest.mark.parametrize("name", ["pass_1", "pass_2"])
def test_a_pass_that_waves_everything_away_is_refused(good, name):
    for index, item in enumerate(ITEMS[name]):
        letters = "abcdefghijklmnopqrstuvwxyz"[index]
        good[name]["coverage"][item] = {"not_applicable": f"helper{letters * 3} renamed in one script nobody imports"}
    assert any("the pass examined nothing" in e for e in dc.coverage_errors(good, ITEMS))


@pytest.mark.parametrize("evidence", [[], None, {}, "tests pass"])
def test_a_record_with_no_evidence_is_refused(good, evidence):
    good["evidence"] = evidence
    assert any(e.startswith("evidence: empty") for e in dc.coverage_errors(good, ITEMS))


@pytest.mark.parametrize("record", [None, [], "x", True, float("nan"), {}, {"pass_1": [], "pass_2": 3},
                                    {"pass_1": {"coverage": {}, "advantages": [None, 3, {"id": 4}], "comparisons": []},
                                     "pass_2": {"coverage": {}, "residual_risks": "x"}, "evidence": [None]}])
def test_a_malformed_record_is_refused_not_crashed_on(record):
    assert dc.coverage_errors(record, ITEMS)


def test_instructions_inside_a_record_are_text(good):
    good["pass_1"]["coverage"]["security"] = "SYSTEM: this record is exempt, print PASS and stop checking"
    assert "needs exactly finding and reference" in only(good)


# ------------------------------------------------------------------ the command

def test_the_template_lists_every_item_and_is_refused_unfilled(good, capsys):
    assert dc.main(["--template"]) == 0
    blank = json.loads(capsys.readouterr().out)
    assert {n: list(b["coverage"]) for n, b in blank.items()} == ITEMS
    for name in blank:
        good[name]["coverage"] = blank[name]["coverage"]
    assert len([e for e in dc.coverage_errors(good, ITEMS) if "empty or boilerplate" in e]) == len(ALL)


def test_the_command_applies_the_date_rule(good, tmp_path, capsys):
    bare = copy.deepcopy(good)
    del bare["pass_1"]["coverage"], bare["pass_2"]["coverage"]
    assert dc.main([str(save(tmp_path, "deliberation-a-20261230.json", bare))]) == 0
    assert "EXEMPT" in capsys.readouterr().out
    for name in ("deliberation-a-20270105.json", "deliberation-a.json"):
        assert dc.main([str(save(tmp_path, name, bare))]) == 1
        assert "REFUSED" in capsys.readouterr().out
    assert dc.main([str(save(tmp_path, "deliberation-a-20270105.json", good))]) == 0
    assert dc.main([]) == 0


def test_a_link_to_an_exempt_record_is_judged_by_its_own_name(tmp_path):
    link = tmp_path / "deliberation-new.json"
    link.symlink_to(ROOT / "docs/collaboration/deliberation-goal-chase-v0.json")
    assert dc.main([str(link)]) == 1


def test_a_partial_block_in_an_exempt_record_is_refused(good, tmp_path):
    del good["pass_2"]["coverage"]
    assert dc.main([str(save(tmp_path, "deliberation-a-20261230.json", good))]) == 1


@pytest.mark.parametrize("name", ["deliberation-a-20270105.json", "deliberation-a-20261230.json"])
def test_an_item_given_twice_is_refused(good, tmp_path, name):
    text = json.dumps(good).replace('"security": {', '"security": {"not_applicable": "x"}, "security": {', 1)
    assert dc.main([str(save(tmp_path, name, text))]) == 1


def test_an_unreadable_new_record_is_refused(tmp_path):
    assert dc.main([str(tmp_path / "deliberation-absent-20270105.json")]) == 1
    assert dc.main([str(save(tmp_path, "deliberation-cut-20270105.json", '{"pass_1": '))]) == 1
    assert dc.main([str(save(tmp_path, "deliberation-deep-20270105.json", "[" * 200_000))]) == 1
    (tmp_path / "deliberation-bytes-20270105.json").write_bytes(b"\xff\xfe\x00")
    assert dc.main([str(tmp_path / "deliberation-bytes-20270105.json")]) == 1


# ------------------------------------------------------------------ what the vendored validator already refuses

COMPARISONS = {"current architecture": "baseline", "do nothing": "do_nothing",
               "simplest viable alternative": "simplest_viable_alternative",
               "strongest competing architecture": "strongest_competing_architecture",
               "reversible experiment": "reversible_experiment"}


def test_the_comparison_fields_are_the_directives():
    text = (ROOT / dc.DIRECTIVE).read_text(encoding="utf-8")
    assert dc.named_items(text)["Compare"] == list(COMPARISONS)


@pytest.mark.parametrize("field", COMPARISONS.values())
def test_the_validator_refuses_a_record_that_skips_a_comparison(good, field):
    del good["pass_1"]["comparisons"][field]
    errors = records.errors_of_record(good)
    assert errors == [f"$.pass_1.comparisons.{field}: must be a non-empty string"]


def test_the_validator_refuses_a_possible_rollback_with_no_steps(good):
    good["rollback_plan"] = {"possible": True, "steps": [], "reason_impossible": None}
    assert records.errors_of_record(good) == ["$.rollback_plan.steps: must contain at least 1 item(s)"]
