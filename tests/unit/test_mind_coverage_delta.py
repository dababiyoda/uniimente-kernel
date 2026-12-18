"""The 2026-12-18 coverage record is rebuilt, not typed, and cannot claim more than the evidence index holds."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build_mind_coverage_delta.py"
FROZEN_SHA = "d6509b8846ea74ecf3494c0cb3ee62b5afe799a98236d17bf430112765f6413c"


def _module():
    spec = importlib.util.spec_from_file_location("build_mind_coverage_delta", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def mod():
    return _module()


@pytest.fixture(scope="module")
def record(mod):
    return mod.build()


def test_committed_files_are_the_rebuild(mod, record):
    assert mod.OUT.with_suffix(".json").read_text(encoding="utf-8") == json.dumps(record, indent=1) + "\n"
    assert mod.OUT.with_suffix(".md").read_text(encoding="utf-8") == mod.markdown(record)


def test_the_frozen_october_record_is_untouched(mod):
    assert hashlib.sha256(mod.PRIOR.read_bytes()).hexdigest() == FROZEN_SHA


def test_every_mapped_genome_exists_and_was_built_for_the_october_gaps(mod):
    from greg.cognition.genomes import library
    executables = library.executables()
    prior = json.loads(mod.PRIOR.read_text(encoding="utf-8"))
    ids = {i["id"] for L in prior["layers"].values() for i in L["items"]}
    named = set(mod.GENOME_ITEMS) | {g for gs in mod.CONDITION_1_FAMILIES.values() for g in gs}
    for name in named:
        assert name in executables, name
        assert any("MIND-COVERAGE-2026-10-21" in str(x) for x in executables[name].genome.lineage), name
    for name, (items, _) in mod.GENOME_ITEMS.items():
        assert items and set(items) <= ids, (name, items)


def test_no_status_falls_and_nothing_reaches_attached(mod, record):
    for L in record["layers"].values():
        for r in L["items"]:
            assert mod.RANK[r["status"]] >= mod.RANK[r["status_2026_10_21"]], r["id"]
            if r["status"] != r["status_2026_10_21"]:
                assert mod.RANK[r["status"]] <= mod.RANK["ADMITTED"], r["id"]


def test_every_raised_item_cites_an_admission_row_at_the_current_version(mod, record):
    index = json.loads(mod.INDEX.read_text(encoding="utf-8"))["genomes"]
    for r in record["changes"]:
        if r["status"] == "INTEGRATED":
            assert r.get("integrated_by"), r["id"]
            continue
        backing = [m for m in r.get("mechanisms_since", [])
                   if m.get("rung") == r["status"] and not m["facet"].startswith("PARTIAL")]
        assert backing, r["id"]
        for m in backing:
            row = index[m["genome"]]
            assert row["status"] == m["verdict"] and row.get("evidence")
            if r["status"] == "ADMITTED":
                assert m["verdict"] in mod.ADMITTED and row["version"] == m["current_version"]


def test_a_partial_facet_never_raises_its_item(mod, monkeypatch):
    items = {k: v for k, v in mod.GENOME_ITEMS.items() if k != "collective_ecology_dynamics"}
    monkeypatch.setattr(mod, "GENOME_ITEMS", items)
    eco = next(r for r in mod.build()["layers"]["2"]["items"] if r["id"] == "L2.ecological")
    assert eco["status"] == eco["status_2026_10_21"] == "INTEGRATED"
    assert {m["genome"] for m in eco["mechanisms_since"]} == {"collective_ecology_bidding", "collective_auction"}


def test_ecology_is_raised_by_the_dynamics_genome_alone(record):
    eco = next(r for r in record["layers"]["2"]["items"] if r["id"] == "L2.ecological")
    raising = [m["genome"] for m in eco["mechanisms_since"] if m.get("rung") == eco["status"]
               and not m["facet"].startswith("PARTIAL")]
    assert eco["status"] == "ADMITTED" and raising == ["collective_ecology_dynamics"]


def test_every_consumer_is_defined_and_exercised(mod):
    prior = json.loads(mod.PRIOR.read_text(encoding="utf-8"))
    ids = {i["id"] for L in prior["layers"].values() for i in L["items"]}
    for item, (path, symbol, test, change) in mod.CONSUMERS.items():
        assert item in ids and change, item
        assert symbol in (ROOT / path).read_text(encoding="utf-8"), (item, path, symbol)
        name = symbol.removeprefix("def ").rstrip("(")
        assert name in (ROOT / test).read_text(encoding="utf-8"), (item, test, name)


def test_a_mental_model_is_integrated_only_when_its_operator_runs(mod, record):
    from greg.cognition import compiler
    present = {o.operator_id for o in compiler.OPERATORS}
    rows = [r for L in record["layers"].values() for r in L["items"] if r["id"].startswith("MM.")]
    assert rows
    for r in rows:
        op = r["id"].removeprefix("MM.")
        if r["status_2026_10_21"] == "IMPLEMENTED":
            assert (r["status"] == "INTEGRATED") == (op in present), r["id"]
    monkeypatch_free = mod.operator_items()
    assert all(v in present for v in monkeypatch_free.values())


def test_nothing_is_left_below_integrated(record):
    low = [r["id"] for L in record["layers"].values() for r in L["items"]
           if mod_rank(r["status"]) < mod_rank("INTEGRATED")]
    assert low == []


def mod_rank(status):
    return ["ABSENT", "INVENTORIED", "IMPLEMENTED", "INTEGRATED", "BENCHMARKED", "ADMITTED", "ATTACHED",
            "EXERCISED"].index(status)


def test_a_stale_admission_counts_only_as_benchmarked(mod, monkeypatch):
    index = json.loads(mod.INDEX.read_text(encoding="utf-8"))
    stale = copy.deepcopy(index)
    stale["genomes"]["search_beam"]["version"] = "0.0.1"
    real_loads = json.loads

    def fake_loads(text, *a, **k):
        data = real_loads(text, *a, **k)
        return stale if isinstance(data, dict) and "genomes" in data and data == index else data

    monkeypatch.setattr(mod.json, "loads", fake_loads)
    rec = mod.build()
    beam = next(r for r in rec["layers"]["3"]["items"] if r["id"] == "L3.search.beam")
    assert beam["status"] == "BENCHMARKED"


def test_section_31_verdicts_are_carried_unchanged(mod, record):
    prior = json.loads(mod.PRIOR.read_text(encoding="utf-8"))
    assert record["section_31_carried"] == [{"n": c["n"], "verdict": c["verdict"]} for c in prior["section_31"]]
