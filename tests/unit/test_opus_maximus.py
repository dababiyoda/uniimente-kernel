"""The blueprint compiler must be able to demote, and its headline claims must hold.

A maturity map that can only ever promote is advocacy. These tests inject
features whose evidence is missing, skipped or unexercised and require the
level to fall, and they pin the document's two load-bearing claims to facts the
repository can check.
"""
from __future__ import annotations

import glob
import os

import yaml

from tools import opus_maximus as om

IMPL = "capabilities/deficit.py"
TEST = "tests/unit/test_capability_deficit.py"


def _one(feature: dict, tests=None, exercised=frozenset()) -> str:
    data = {"entrypoints": [], "layers": [{"name": "t", "features": [feature]}]}
    return om.compile_blueprint(data, tests, set(exercised))[0]["level"]


def _f(**kw):
    return {"id": "x", "effect": "e", **kw}


def test_no_implementation_is_blueprint():
    assert _one(_f(impl=[])) == "BLUEPRINT"
    assert _one(_f(impl=["does/not/exist.py"])) == "BLUEPRINT"


def test_implementation_without_evidence_is_only_seeded():
    assert _one(_f(impl=[IMPL])) == "SEEDED"


def test_a_skipped_evidence_test_is_not_evidence():
    assert _one(_f(impl=[IMPL], tests=[TEST]), tests={TEST: "skipped"}) == "SEEDED"
    assert _one(_f(impl=[IMPL], tests=[TEST]), tests={TEST: "passed"}) == "WORKING"


def test_exercise_must_be_measured_not_imported():
    assert _one(_f(impl=[IMPL], tests=[TEST]), tests={TEST: "passed"}) == "WORKING"
    assert _one(_f(impl=[IMPL], tests=[TEST]), tests={TEST: "passed"},
                exercised={IMPL}) == "EXERCISED"


def test_hardened_needs_passing_negative_controls():
    f = _f(impl=[IMPL], tests=[TEST], negative_controls=[TEST])
    assert _one(f, tests={TEST: "passed"}, exercised={IMPL}) == "HARDENED"
    assert _one(f, tests={TEST: "failed"}, exercised={IMPL}) == "SEEDED"


def test_function_body_lines_exclude_module_level_code():
    lines = om._function_body_lines(IMPL)
    source = open(os.path.join(om.ROOT, IMPL)).read().splitlines()
    first_def = next(i for i, l in enumerate(source, 1) if l.startswith("def "))
    assert lines and min(lines) > first_def, "module-level lines would count as execution"


def test_every_listed_implementation_path_exists():
    """A stale table would silently understate a feature as BLUEPRINT."""
    missing = [(f["id"], p) for layer in om.load()["layers"] for f in layer["features"]
               for p in (f.get("impl") or []) + (f.get("tests") or [])
               + (f.get("negative_controls") or [])
               if not os.path.exists(os.path.join(om.ROOT, p))]
    assert not missing, missing


def test_standing_operation_zero_is_still_true():
    """The document says nothing runs on a schedule. The day a workflow gains a
    schedule trigger, this fails until the blueprint is regenerated and the claim
    revisited."""
    scheduled = []
    for wf in glob.glob(os.path.join(om.ROOT, ".github", "workflows", "*.yml")):
        on = yaml.safe_load(open(wf)).get(True) or yaml.safe_load(open(wf)).get("on") or {}
        if isinstance(on, dict) and "schedule" in on:
            scheduled.append(os.path.basename(wf))
    assert not scheduled, f"scheduled workflows now exist: {scheduled}"


#: Every numbered architectural section of the Final Build Order. Written out
#: in full after an earlier version of this test held a garbled expression that
#: silently dropped 5.7 -- and fixing it showed the blueprint had no row at all
#: for 4.6, 4.12, 5.7 or 8.
BUILD_ORDER_SECTIONS = ("4.1", "4.2", "4.3", "4.4", "4.5", "4.6", "4.7", "4.8", "4.9",
                        "4.10", "4.11", "4.12", "4.13", "4.14", "4.15", "5.1", "5.2",
                        "5.3", "5.4", "5.5", "5.6", "5.7", "6", "8", "10", "11")


def test_the_complete_blueprint_covers_every_build_order_section():
    import re

    cited = set()
    for layer in om.load()["layers"]:
        for f in layer["features"]:
            for ref in re.findall(r"Final Build Order ([0-9.,\s]+)", f.get("source", "")):
                cited |= {r.strip() for r in ref.split(",") if r.strip()}
    missing = [s for s in BUILD_ORDER_SECTIONS if s not in cited]
    assert not missing, f"no blueprint row cites Final Build Order {missing}"
