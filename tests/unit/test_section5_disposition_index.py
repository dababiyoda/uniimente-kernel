"""Directive section 5 (S5.A1): every material path carries exactly one current disposition.

The repository metabolism record, the inheritance placements and the tree each held dispositions in
their own vocabulary; `greg.path.disposition_index` checks the one index that translates them into the
section-5 vocabulary and resolves every tracked file of the kernel to one of its terms.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from greg import path as gpath
from greg.path import PathError

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/intent/sources/OPUS-MAXIMUS-MASTER-BUILD-DIRECTIVE-2026-10-28-source.md"


@pytest.fixture(scope="module")
def records():
    metabolism = json.loads(gpath.METABOLISM_FILE.read_text())
    placements = json.loads(gpath.INHERITANCE_FILE.read_text())
    return metabolism, placements, gpath.tracked_files(ROOT)


def _rows(record):
    return record["section5_index"]["rows"]


def _row(record, repo, path):
    return next(r for r in _rows(record) if r["repo"] == repo and r["path"] == path)


def _refused(record, placements, tracked, fragment):
    with pytest.raises(PathError) as err:
        gpath.disposition_index(record, placements, tracked)
    assert fragment in str(err.value), str(err.value)


def test_every_material_path_has_exactly_one_current_section5_disposition(records):
    metabolism, placements, tracked = records
    index = gpath.disposition_index(metabolism, placements, tracked)
    # The vocabulary is the directive's own list of dispositions, not a new one.
    source = SOURCE.read_text()
    section = source[source.index("5. NOTHING MATERIAL IS DISCONNECTED"):source.index("Nothing disappears epistemically.")]
    for term in gpath.SECTION5:
        assert term.replace("_", " ") in section, term
    assert index["vocabulary"] == list(gpath.SECTION5)
    # Every tracked file resolves to one term; nothing is left over and nothing resolves twice.
    assert set(index["tree"]) == set(tracked) and len(tracked) > 1000
    assert set(index["tree"].values()) <= set(gpath.SECTION5)
    # Every path the metabolism or an archive names has its row, so organs and archived paths count too.
    for entry in metabolism["entries"]:
        for path in gpath.metabolism_paths(entry):
            assert f"{entry['repo']}:{path}" in index["named"], (entry["repo"], path)
    archived = {path for p in placements["placements"] if p.get("archived") for path in p["archived"]["paths"]}
    assert archived and all(index["named"][f"uniimente-kernel:{p}"] == "ARCHIVE" for p in archived)
    assert not any("DELETE" in r["disposition"].upper() for r in _rows(metabolism))


def test_the_current_disposition_is_the_latest_record_not_the_first(records):
    metabolism, placements, tracked = records
    index = gpath.disposition_index(metabolism, placements, tracked)
    # egregore/runtime.py was a BENCHMARK, then converged canonical: the later entry is current.
    assert index["tree"]["egregore/runtime.py"] == "PRODUCTIZE"
    assert index["tree"]["egregore/leverage.py"] == "RETAIN_AS_ALTERNATIVE"
    # egregore/local_console.py was extracted, then archived by placement kernel.local_console: lineage stays.
    assert index["named"]["uniimente-kernel:egregore/local_console.py"] == "ARCHIVE"
    assert "egregore/local_console.py" not in index["tree"]
    # A file under a directory row with a narrower row takes the narrower one.
    assert index["tree"]["evolution/repair/__init__.py"] == "EXTRACT"
    assert index["tree"]["evolution/loop.py"] == "EVIDENCE"


def test_a_material_path_without_a_disposition_is_refused(records):
    metabolism, placements, tracked = records
    record = copy.deepcopy(metabolism)
    record["section5_index"]["rows"] = [r for r in _rows(record) if r["path"] != "cortex/"]
    _refused(record, placements, tracked, "uniimente-kernel:cortex/routing.py: material path without")
    # A new top-level package nobody placed fails the same way.
    _refused(metabolism, placements, [*tracked, "newpkg/thing.py"], "uniimente-kernel:newpkg/thing.py")
    # So does an organ path the metabolism names but the index forgot.
    record = copy.deepcopy(metabolism)
    record["section5_index"]["rows"] = [r for r in _rows(record) if r["path"] != "services/bandit.py"]
    _refused(record, placements, tracked, "DALEOBANKS:services/bandit.py: named by a record but has no")


def test_two_current_dispositions_for_one_path_are_refused(records):
    metabolism, placements, tracked = records
    record = copy.deepcopy(metabolism)
    _rows(record).append({**_row(record, "uniimente-kernel", "greg/"), "disposition": "EVIDENCE"})
    _refused(record, placements, tracked, "uniimente-kernel:greg/: two rows")
    record = copy.deepcopy(metabolism)
    _rows(record).append({"repo": "uniimente-kernel", "path": "egregore/goal_*.py", "disposition": "EVIDENCE",
                          "source": "index", "reason": "overlapping glob"})
    _refused(record, placements, tracked, "matched by several rows")
    # A broad glob may not silently replace the dispositions of the directory rows it overlaps (twins/ is LAB,
    # so EVIDENCE; a '*.py' row must not turn its files into PRODUCTIZE).
    record = copy.deepcopy(metabolism)
    _rows(record).append({"repo": "uniimente-kernel", "path": "[a-df-z]*.py", "disposition": "PRODUCTIZE",
                          "source": "index", "reason": "a glob over every directory"})
    _refused(record, placements, tracked, "uniimente-kernel:twins/__init__.py: matched by several rows")


def test_a_stale_or_mistranslated_disposition_is_refused(records):
    metabolism, placements, tracked = records
    record = copy.deepcopy(metabolism)
    entry = next(e for e in record["entries"] if e["path"] == "twins/")
    entry["disposition"] = "RETAIN_CANONICAL (promoted)"        # the metabolism moves; the index did not
    _refused(record, placements, tracked, "uniimente-kernel:twins/: stale")
    record = copy.deepcopy(metabolism)
    _row(record, "uniimente-kernel", "twins/")["disposition"] = "PRODUCTIZE"   # LAB is EVIDENCE
    _refused(record, placements, tracked, "translates to EVIDENCE, not PRODUCTIZE")
    record = copy.deepcopy(metabolism)
    _row(record, "uniimente-kernel", "twins/")["disposition"] = "KEEP"
    _refused(record, placements, tracked, "'KEEP' is not a section-5 disposition")
    record = copy.deepcopy(metabolism)
    _row(record, "RAILSCOUT", ".").pop("reason")                 # a judgement translation must say why
    _refused(record, placements, tracked, "has no fixed translation; give the reason")
    record = copy.deepcopy(metabolism)
    _row(record, "uniimente-kernel", "docs/").pop("reason")
    _refused(record, placements, tracked, "an index-only row says why")
    record = copy.deepcopy(metabolism)
    record["section5_index"]["vocabulary"] = [*gpath.SECTION5, "DELETE"]
    _refused(record, placements, tracked, "vocabulary must be exactly")


def test_archive_is_only_an_archived_placement_and_never_silent(records):
    metabolism, placements, tracked = records
    record = copy.deepcopy(metabolism)
    record["section5_index"]["rows"] = [r for r in _rows(record) if r["path"] != "tests/greg_acceptance_driver.py"]
    _refused(record, placements, tracked, "uniimente-kernel:tests/greg_acceptance_driver.py: named by a record")
    record = copy.deepcopy(metabolism)
    _row(record, "uniimente-kernel", "egregore/development_session.py")["disposition"] = "EVIDENCE"
    _refused(record, placements, tracked, "archived by placement kernel.local_console")
    record = copy.deepcopy(metabolism)
    _row(record, "uniimente-kernel", "morphogenesis/").update(disposition="ARCHIVE", source="index", reason="x")
    _refused(record, placements, tracked, "ARCHIVE in the tree needs an inheritance placement")
    # A path that leaves the tree without an archive leaves a row that governs nothing.
    _refused(metabolism, placements, [f for f in tracked if not f.startswith("twins/")],
             "uniimente-kernel:twins/: governs no tracked file")


def test_no_blanket_row_can_account_for_everything(records):
    metabolism, placements, tracked = records
    record = copy.deepcopy(metabolism)
    _rows(record).append({"repo": "uniimente-kernel", "path": ".", "disposition": "EVIDENCE", "source": "index",
                          "reason": "everything"})
    _refused(record, placements, tracked, "no blanket row may cover the whole tree")
