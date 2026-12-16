"""A gap labelled "cannot be built now" carries a per-gap dependency analysis (founder directive 2026-12-15, XII).

The founder refused "a collective designation of 23 items as founder-blocked without a precise dependency analysis".
Each open gap that ``acceptance/missions.json`` marks ``buildable_now: false`` therefore carries
``dependency_analysis``: the line revision it was reconciled against, the reconciliation with open work, and its
components, each in exactly one of eleven classes and each marked buildable now or not. The rules held here:

- engineering work (implementation, integration, test infrastructure) is never a blocker;
- a gap that cannot be built now has at least one component that cannot be built now;
- a gap that can be built now has no such component;
- the gap's declared dependency is justified by a blocking component of a matching class;
- the 23 gaps of the 2026-12-15 reassessment keep an analysis whatever their later state.

The analysis is a record of what was found; it closes nothing and raises no tier.
"""
from __future__ import annotations

import copy

import pytest

import acceptance as a

REASSESSED_20261215 = ("A.G5 A.G6 B.G1 B.G7 B.G8 C.G2 C.G13 D.G9 D.G10 E.G8 F.G4 F.G5 G.G6 G.G7 H.G8 H.G9 "
                       "I.G1 I.G3 I.G4 J.G9 J.G11 K.G3 L.G2").split()


@pytest.fixture(scope="module")
def manifest():
    return a.load(a.MANIFEST)


def _gap(doc, ref):
    mission, gap = ref.split(".")
    m = next(m for m in doc["missions"] if m["id"] == mission)
    return next(g for g in m["gaps"] if g["id"] == gap)


def _problems_about(doc, ref):
    return [p for p in a.problems(doc) if p.startswith(ref + ":")]


def test_every_gap_that_cannot_be_built_now_carries_its_dependency_analysis(manifest):
    assert not a.problems(manifest)
    blocked = [f"{m['id']}.{g['id']}" for m in manifest["missions"] for g in m["gaps"]
               if g["state"] == "OPEN" and not g["buildable_now"]]
    assert blocked, "the manifest still has gaps building cannot close"
    for ref in blocked:
        analysis = _gap(manifest, ref).get("dependency_analysis")
        assert analysis and analysis["components"], ref
        assert any(not c["buildable_now"] for c in analysis["components"]), ref


def test_the_23_reassessed_gaps_keep_their_analysis(manifest):
    for ref in REASSESSED_20261215:
        analysis = _gap(manifest, ref).get("dependency_analysis")
        assert analysis, ref
        assert len(analysis["reconciled_against"]) == 40
        assert {c["class"] for c in analysis["components"]} <= set(a.GAP_COMPONENT_CLASSES)


def test_a_blocked_gap_without_an_analysis_is_unsound(manifest):
    doc = copy.deepcopy(manifest)
    del _gap(doc, "K.G3")["dependency_analysis"]
    assert any("dependency analysis" in p for p in _problems_about(doc, "K.G3"))


def test_engineering_work_is_never_a_blocker(manifest):
    for cls in ("missing_implementation", "missing_integration", "missing_test_infrastructure"):
        doc = copy.deepcopy(manifest)
        component = _gap(doc, "I.G3")["dependency_analysis"]["components"][0]
        component.update({"class": cls, "buildable_now": False})
        assert any("never a blocker" in p for p in _problems_about(doc, "I.G3")), cls


def test_a_gap_labelled_blocked_needs_a_component_that_is(manifest):
    doc = copy.deepcopy(manifest)
    for component in _gap(doc, "F.G4")["dependency_analysis"]["components"]:
        component["buildable_now"] = True
    assert any("no component that cannot be built now" in p for p in _problems_about(doc, "F.G4"))


def test_a_gap_labelled_buildable_has_no_blocking_component(manifest):
    doc = copy.deepcopy(manifest)
    gap = _gap(doc, "D.G10")
    assert gap["buildable_now"], "D.G10 was reclassified buildable by the 2026-12-15 analysis"
    gap["state"] = "OPEN"           # the rule binds an open gap; D.G10 itself was closed by building it (2026-12-16)
    gap["dependency_analysis"]["components"].append(
        {"component": "x", "class": "missing_founder_authority", "buildable_now": False, "detail": "x"})
    assert any("labelled buildable now" in p for p in _problems_about(doc, "D.G10"))


def test_the_declared_dependency_matches_a_blocking_component(manifest):
    doc = copy.deepcopy(manifest)
    gap = _gap(doc, "D.G9")
    assert gap["dependency"] == "credential"
    gap["dependency"] = "technical"           # its blockers are a credential and a founder signature, not technology
    assert any("do not justify" in p for p in _problems_about(doc, "D.G9"))


def test_an_unknown_class_is_refused_by_the_schema(manifest):
    doc = copy.deepcopy(manifest)
    _gap(doc, "B.G1")["dependency_analysis"]["components"][0]["class"] = "founder_blocked"
    assert any("missions.schema.json" in p for p in a.problems(doc))
