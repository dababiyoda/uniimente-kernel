"""Acceptance B.G9: every recorded genome-admission status is re-derived from the evidence beside it.

Mission B: "Compare against a competent simpler baseline." Each admission run under
docs/evidence/greg-genome-admission retains its 30 held-out rows per genome, but the status it records was decided
by ``decide`` from those rows *and* from four parameters of the genome's library entry (its quality tolerance,
whether it makes a standalone decision, whether its competitor is deployable, whether it reports subregions), then
demoted by the canonical-path smoke in ``main``. None of those inputs was recorded and the smoke demotion had no
callable form, so no recorded status could be re-derived from the record, and an edited status, row or rule input
would have passed.

Frozen runs are never rewritten. Runs v1-v10 and v13 predate the recorded inputs, so they are re-derived with today's library
parameters under the rule text each run recorded; every one of the 109 statuses and its detail must match. A run from
now on records ``decision_inputs`` and is re-derived from its own record, with no library at all.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from greg.cognition.genomes import admission, library

EVIDENCE = Path(admission.EVIDENCE)
RUNS = sorted(p.parent for p in EVIDENCE.glob("*/results.json") if "genomes" in json.loads(p.read_text()))
PREDATE_RECORDED_INPUTS = {
    "2026-10-13-v1", "2026-10-14-v2", "2026-10-15-v3", "2026-10-16-v4", "2026-10-21-v5", "2026-10-21-v6",
    "2026-10-21-v7", "2026-10-22-v8", "2026-10-22-v9", "2026-11-05-v10", "2026-12-15-v13"}
DETAIL = ("arms", "vs_baseline", "vs_competitor", "subregions")


def test_every_frozen_genome_admission_status_recomputes_from_its_retained_rows():
    assert [p.name for p in RUNS][:2] == ["2026-10-13-v1", "2026-10-14-v2"] and len(RUNS) >= 10
    checked = 0
    for run in RUNS:
        report = admission.recompute_run(run)
        assert report["mismatches"] == [], (run.name, report["mismatches"])
        recorded = json.loads((run / "results.json").read_text())["genomes"]
        assert set(report["genomes"]) == set(recorded)
        for family, got in report["genomes"].items():
            assert got["status"] == recorded[family]["status"]
            # the listed runs predate recorded inputs; every other run is re-derived from its own record
            assert got["inputs_source"] == ("library_today" if run.name in PREDATE_RECORDED_INPUTS else "recorded")
            checked += 1
    assert checked >= 109


def test_the_recorded_rule_text_and_the_smoke_gate_decide_two_frozen_statuses():
    v1 = json.loads((EVIDENCE / "2026-10-13-v1" / "results.json").read_text())
    market = v1["genomes"]["collective_market"]
    item = library.executables()["collective_market"]
    # Under the rule v1 recorded (no non-deployable clause), its oracle competitor supersedes it ...
    assert admission.recompute_entry(market, v1["rule"], item)[0] == market["status"] == "SUPERSEDED"
    # ... under today's rule the same rows would admit it: the run's own rule text is an input, not decoration.
    assert admission.recompute_entry(market, admission.RULE, item)[0] == "DEFAULT_FOR_GEOMETRY"

    v8 = json.loads((EVIDENCE / "2026-10-22-v8" / "results.json").read_text())
    qp = v8["genomes"]["convex_qp_dual"]
    inputs = admission.decision_inputs(library.executables()["convex_qp_dual"])
    assert admission.decide_rows(qp["heldout"], inputs)[0] == "DEFAULT_FOR_GEOMETRY"
    assert qp["canonical_path"]["state"] == "SMOKE_FAILED"
    assert admission.smoke_gate("DEFAULT_FOR_GEOMETRY", qp["canonical_path"]) == qp["status"] == "NICHE_CAPABILITY"


def _new_entry():
    item = library.executables()["basal_bandit"]
    rows = admission.evaluate(item, admission.DEV_SEEDS[:4])
    status, detail = admission.decide(item, rows)
    canonical = {"verifier": "STRUCTURALLY_VERIFIED"}
    entry = admission.genome_entry(item, rows, admission.smoke_gate(status, canonical), detail, canonical)
    return json.loads(json.dumps(entry)), status, detail


def test_a_new_run_records_its_decision_inputs_and_recomputes_without_the_library(monkeypatch):
    entry, status, detail = _new_entry()
    assert entry["decision_inputs"] == {"tolerance": entry["decision_inputs"]["tolerance"], "standalone_decision": True,
                                        "competitor_deployable": True, "subregioned": True}
    monkeypatch.setattr(library, "executables", lambda: pytest.fail("a recorded entry must not need the library"))
    got_status, got_detail, source = admission.recompute_entry(entry, admission.RULE)
    assert (got_status, source) == (entry["status"], "recorded")
    for key in DETAIL:
        assert got_detail[key] == json.loads(json.dumps(detail))[key]


def test_an_edited_record_no_longer_recomputes():
    entry, _, _ = _new_entry()
    edited = copy.deepcopy(entry)
    edited["status"] = "REJECTED" if entry["status"] != "REJECTED" else "DEFAULT_FOR_GEOMETRY"
    assert admission.recompute_entry(edited, admission.RULE)[0] != edited["status"]
    assert admission.mismatch(edited, *admission.recompute_entry(edited, admission.RULE)[:2])

    edited = copy.deepcopy(entry)
    edited["vs_baseline"]["wins"] += 1
    assert admission.mismatch(edited, *admission.recompute_entry(edited, admission.RULE)[:2])

    edited = copy.deepcopy(entry)
    for row in edited["heldout"]:
        row["arms"]["candidate"]["quality"] = row["arms"]["baseline"]["quality"] - 1.0
    assert admission.mismatch(edited, *admission.recompute_entry(edited, admission.RULE)[:2])

    edited = copy.deepcopy(entry)
    edited["decision_inputs"]["standalone_decision"] = False
    assert admission.recompute_entry(edited, admission.RULE)[0] == "COMPOSITION_ONLY" != entry["status"]


def test_an_entry_without_recorded_inputs_or_a_library_entry_is_refused():
    entry, _, _ = _new_entry()
    del entry["decision_inputs"]
    with pytest.raises(ValueError, match="decision_inputs"):
        admission.recompute_entry(entry, admission.RULE)


def test_the_recompute_command_reports_every_frozen_run(capsys):
    assert admission.main(["--recompute", "2026-10-21-v7"]) is None
    out = json.loads(capsys.readouterr().out)
    assert out["mismatches"] == [] and len(out["genomes"]) == 9


def test_the_recompute_command_fails_on_an_edited_copy(tmp_path, monkeypatch, capsys):
    d = json.loads((EVIDENCE / "2026-10-21-v6" / "results.json").read_text())
    family = sorted(d["genomes"])[0]
    d["genomes"][family]["status"] = "SUPERSEDED" if d["genomes"][family]["status"] != "SUPERSEDED" else "REJECTED"
    (tmp_path / "edited").mkdir()
    (tmp_path / "edited" / "results.json").write_text(json.dumps(d))
    monkeypatch.setattr(admission, "EVIDENCE", tmp_path)
    with pytest.raises(SystemExit, match="RECOMPUTE_MISMATCH"):
        admission.main(["--recompute", "edited"])
    out = json.loads(capsys.readouterr().out)
    assert [m["family"] for m in out["mismatches"]] == [family]
