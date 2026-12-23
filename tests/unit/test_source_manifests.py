"""Directive ask S10.A1: every source record says what section 10 asks, and none claims a reading it cannot show.

``acceptance/sources.py`` checks the source manifests of this repository. The first tests run it here. The rest change
a copy of the real manifests, one defect each, and require the refusal
(``scripts/ci/check_source_manifest_mutants.py`` removes each safeguard and expects these to fail).
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from acceptance import __main__ as cli
from acceptance import sources

ROOT = Path(__file__).resolve().parents[2]
LEGACY = 45                 # records times fields in acceptance/source-exceptions.json. Shrink-only: never raise it
COVERAGE = "docs/collaboration/SOURCE-COVERAGE-20260930-PROOF-INTEGRITY.json"
LEDGER = "docs/opus-maximus/SOURCE_COVERAGE_LEDGER.json"
SNAPSHOT = "docs/intent/sources/project-context-2026-11-12/manifest.json"
CENSUS = "docs/PROJECT_SOURCE_CENSUS_2026-09-26.md"


@pytest.fixture
def tree(tmp_path):
    for name in (COVERAGE, LEDGER, CENSUS):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, tmp_path / name)
    shutil.copytree((ROOT / SNAPSHOT).parent, (tmp_path / SNAPSHOT).parent)
    return tmp_path


def change(root: Path, name: str, edit) -> list[str]:
    """The refusals after ``edit`` changed the manifest (a dict in place, or text returned)."""
    path = root / name
    if name.endswith(".md"):
        path.write_text(edit(path.read_text()))
    else:
        document = json.loads(path.read_text())
        edit(document)
        path.write_text(json.dumps(document))
    return sources.problems(root)


# -- this repository ----------------------------------------------------------------------------------------------------

def test_the_source_manifests_of_this_repository_are_sound():
    assert sources.problems() == []
    assert set(sources.manifests()) >= {COVERAGE, LEDGER, SNAPSHOT, CENSUS}


def test_the_copy_the_other_tests_change_starts_sound(tree):
    assert sources.problems(tree) == []


def test_records_older_than_a_field_are_listed_and_the_list_only_shrinks():
    kept = sources.exceptions()
    assert sum(e["count"] if e["records"] == "all" else len(e["records"]) for e in kept) <= LEGACY
    assert all(len(e["reason"]) > 40 for e in kept)
    assert not any(e["manifest"] == COVERAGE for e in kept), "the section-10 manifest itself carries every field"
    assert len(sources.problems(kept=[])) == LEGACY, "nothing but the listed records lacks a field"


# -- the fields ------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("field,name", [(f, names[0]) for f, names in sources.FIELDS["coverage"].items()])
@pytest.mark.parametrize("how", ["absent", "blank", "null"])
def test_a_source_record_without_a_section_ten_field_is_refused(tree, field, name, how):
    def edit(d):
        d["sources"][3].pop(name) if how == "absent" else d["sources"][3].update({name: " " if how == "blank" else None})
    assert any(f"has no {field}" in p for p in change(tree, COVERAGE, edit))


def test_an_empty_list_is_an_answer(tree):
    assert change(tree, COVERAGE, lambda d: d["sources"][3].update(contradictions=[], unresolved_questions=[])) == []


def test_a_new_ledger_record_without_the_older_fields_is_refused(tree):
    new = {"source": "New.txt", "sha256": "a" * 64, "bytes": 1, "manifest_topic": "t", "read_status": "READ",
           "intent_candidates": [], "contradictions": [], "reliability_tier": "x", "gaps": []}

    def edit(d):
        d["records"].append(new)
        d.update(sources_read=46, pack_manifest_source_count=46)
    assert any("widened exception" in p and "'claims'" in p for p in change(tree, LEDGER, edit))


def test_an_exception_that_no_longer_describes_the_tree_is_refused(tree):
    def edit(d):
        d["records"][0]["implementation_claims"] = ["now recorded"]
    assert any("stale or widened exception" in p and "'claims'" in p for p in change(tree, LEDGER, edit))


def test_an_exception_naming_a_record_that_is_repaired_is_refused(tree):
    """No named exception is left in this repository; one listed later is held to exactly the records it names."""
    def edit(d):
        d["records"][0].pop("gaps"), d["records"][1].pop("gaps")
    document = json.loads((tree / LEDGER).read_text())
    names = [r["source"] for r in document["records"][:2]]
    entry = {"manifest": LEDGER, "field": "open questions", "records": names, "reason": "a test"}
    kept = [*sources.exceptions(), entry]
    change(tree, LEDGER, edit)
    assert sources.problems(tree, kept=kept) == []
    change(tree, LEDGER, lambda d: d["records"][0].update(gaps=[]))
    assert any("stale or widened exception" in p and "'open questions'" in p for p in sources.problems(tree, kept=kept))


# -- what may be claimed read --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name,records,field,value", [
    (COVERAGE, "sources", "inspection_status", "partially inspected"), (LEDGER, "records", "read_status", "SKIMMED"),
])
def test_an_inspection_status_outside_the_closed_set_is_refused(tree, name, records, field, value):
    [problem] = change(tree, name, lambda d: d[records][1].update({field: value}) or d.pop("sources_read", None))
    assert "is not one of" in problem


@pytest.mark.parametrize("access", ["inaccessible", "not accessible from this session", "Unavailable", "access denied"])
def test_a_source_recorded_as_inaccessible_cannot_be_claimed_read(tree, access):
    assert any("claims inspected and records access" in p
               for p in change(tree, COVERAGE, lambda d: d["sources"][0].update(access=access)))


def test_a_source_another_record_calls_unavailable_is_claimed_read_only_with_a_digest(tree):
    def edit(d):
        gone = next(s for s in d["sources"] if s["inspection_status"] == "unavailable")
        d["sources"].append({**gone, "inspection_status": "inspected", "date_or_version": "later"})
    assert any("records the source as unavailable" in p for p in change(tree, COVERAGE, edit))
    assert change(tree, COVERAGE, lambda d: d["sources"][-1].update(sha256="b" * 64)) == []


@pytest.mark.parametrize("field,value,said", [("sha256", "c" * 64, "sha256 is not that of"), ("bytes", 7, "bytes recorded")])
def test_a_read_claim_must_match_the_file_the_tree_holds(tree, field, value, said):
    def edit(d):
        next(r for r in d["records"] if r["source"] == "DOCTRINE.txt")[field] = value
    [problem] = change(tree, LEDGER, edit)
    assert said in problem and "01-DOCTRINE.txt" in problem


def test_a_read_claim_that_names_a_path_must_find_it_there(tree):
    edit = lambda d: d["sources"][0].update(path="docs/gone.txt", sha256="d" * 64)  # noqa: E731
    assert any("docs/gone.txt is not in this tree" in p for p in change(tree, COVERAGE, edit))


def test_a_malformed_digest_is_refused(tree):
    assert any("not 64 hex digits" in p for p in change(tree, LEDGER, lambda d: d["records"][0].update(sha256="abc")))


def test_an_exported_file_that_changed_is_refused(tree):
    path = (tree / SNAPSHOT).parent / "01-DOCTRINE.txt"
    path.write_text(path.read_text() + "one more line\n")
    said = sources.problems(tree)
    assert any(p.startswith(SNAPSHOT) and "sha256" in p for p in said) and any(p.startswith(LEDGER) for p in said)


# -- counts and coverage --------------------------------------------------------------------------------------------------------

def test_complete_inspection_cannot_be_claimed_over_sources_not_wholly_read(tree):
    [problem] = change(tree, COVERAGE, lambda d: d.update(complete_project_inspection=True))
    assert "claims complete inspection; 18 of its 22" in problem


def test_the_number_of_sources_read_is_the_number_the_records_claim(tree):
    [problem] = change(tree, LEDGER, lambda d: d["records"][0].update(read_status="UNAVAILABLE"))
    assert "says 45 sources were read; its records say 44" in problem


def test_a_dropped_or_repeated_ledger_record_is_refused(tree):
    dropped = change(tree, LEDGER, lambda d: d["records"].pop(0) and d.update(sources_read=44))
    assert any("says it covers 45 sources and records 44" in p for p in dropped)


def test_a_source_recorded_twice_is_refused(tree):
    assert any("recorded twice" in p for p in change(tree, COVERAGE, lambda d: d["sources"].append(d["sources"][0])))


@pytest.mark.parametrize("old,new,said", [
    ("census time: **93**", "census time: **94**", "declares 94 files and lists 93"),
    ("| DOCTRINE.txt | 1 |", "| DOCTRINE.txt | 2 |", "copies per source family"),
    ("| 2 | Branch", "| 3 | Branch", "not numbered 1 to 93"),
    ("file_00000000de7881f5a63e54cd05cf6c40", "file_0000000016b8722f8b3e797496f7b544", "recorded twice"),
])
def test_the_census_adds_up(tree, old, new, said):
    assert any(said in p for p in change(tree, CENSUS, lambda text: text.replace(old, new, 1)))


def test_a_manifest_of_another_shape_is_refused_until_it_is_checked(tree):
    (tree / "docs/more.json").write_text(json.dumps({"items": [{"inspection_status": "inspected"}]}))
    assert sources.problems(tree) == ["docs/more.json: records an inspection status and is not a manifest "
                                      "acceptance/sources.py checks; name it like one of SHAPES or add its shape"]


def test_a_new_manifest_under_a_known_name_is_checked_without_being_listed(tree):
    (tree / "docs/collaboration/SOURCE-COVERAGE-20270101-X.json").write_text(
        json.dumps({"sources": [{"source": "s", "inspection_status": "inspected"}]}))
    assert sum("SOURCE-COVERAGE-20270101-X.json" in p for p in sources.problems(tree)) == 8


def test_check_fails_when_a_source_manifest_is_unsound(monkeypatch, capsys):
    monkeypatch.setattr(sources, "problems", lambda *a, **k: ["m.json 's': its sha256 is not that of s.txt"])
    assert cli.main(["check"]) == 2
    assert "source manifests are unsound" in capsys.readouterr().out
