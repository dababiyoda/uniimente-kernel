"""SG-B28: mental models as transformation operators that falsify claimed answers."""
from __future__ import annotations

import random

import pytest

pytest.importorskip("z3")
pytest.importorskip("ortools")

from greg.cognition import challenge as ch  # noqa: E402
from greg.cognition import family_bench as fb  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402
from greg.cognition.transforms import falsify  # noqa: E402

REG = registry_view()
EXPECTED = {"optimization": {"inversion", "tightening"}, "graph": {"relabeling"}, "search": {"relabeling"},
            "estimation": {"scaling"}, "exact": {"equivalent_rewriting"}}


def _cases(family, n=10):
    rng = random.Random(f"transforms:{family}")
    for i in range(n):
        op, data, expected = fb.FAMILIES[family][0](rng, i)
        req = {"problem_id": f"tr:{family}:{i}", "operation": op, "data": data}
        yield req, reason(req, registry=REG), expected


@pytest.mark.parametrize("family", sorted(EXPECTED))
def test_true_answers_are_never_refuted_and_each_operator_is_exercised(family):
    seen = set()
    for req, receipt, _ in _cases(family):
        out = falsify(req, receipt, registry=REG)
        assert out["state"] != "REFUTED", (req, receipt["output"], out)
        seen |= set(out["operators"])
    assert seen == EXPECTED[family]


def _forge(family, output):
    out = dict(output)
    if family == "optimization":
        out["objective_value"] = out["objective_value"] - 1 if "objective_value" in out else None
    elif family in ("graph", "search"):
        out["cost"] = out["cost"] + 1
    elif family == "estimation":
        out["central"] = out["central"] * 1.01 + 1     # within 1e-9 relative the operator cannot see it
    elif family == "exact":
        out["exact"] = str(eval(out["exact"].replace("/", "*1.0/")) + 1) if "/" in out["exact"] else str(int(out["exact"]) + 1)
    return out


@pytest.mark.parametrize("family", sorted(EXPECTED))
def test_a_forged_answer_is_refuted_by_a_transformation(family):
    refuted = 0
    for req, receipt, _ in _cases(family):
        out = receipt["output"] or {}
        if receipt["abstention_state"] != "NONE" or (family == "optimization" and out.get("solver_status") != "OPTIMAL") \
                or (family in ("graph", "search") and not out.get("reachable")) or (family == "exact" and "exact" not in out):
            continue
        result = falsify(req, {**receipt, "output": _forge(family, out)}, registry=REG)
        assert result["state"] == "REFUTED", (family, req, out)
        refuted += 1
    assert refuted >= 3


def test_tightening_does_not_refute_on_a_fractional_relaxation():
    # The first version took real-valued SAT as a refutation; this optimum is true over the integers.
    data = {"variables": {"x": [0, 3], "y": [0, 6], "z": [0, 3]},
            "constraints": [{"coefficients": {"x": 3, "y": -3, "z": -3}, "op": ">=", "rhs": 4}],
            "objective": {"coefficients": {"x": -1, "y": 3, "z": -4}, "sense": "min"}}
    req = {"problem_id": "tr:fractional", "operation": "optimize", "data": data}
    receipt = reason(req, registry=REG)
    assert receipt["output"]["objective_value"] == -7
    assert falsify(req, receipt, registry=REG)["operators"]["tightening"] == "CONFIRMED"


def test_a_challenge_carries_the_transformations_and_fails_a_forged_answer():
    req, receipt, _ = next((r, rc, e) for r, rc, e in _cases("graph") if rc["output"].get("reachable"))
    assert ch.challenge(receipt, req)["transforms"] == {"relabeling": "CONFIRMED"}
    forged = {**receipt, "output": _forge("graph", receipt["output"])}
    assert ch.challenge(forged, req)["verdict"] == "REFUTED"


def test_inversion_alone_catches_an_optimum_reported_with_the_wrong_sign():
    flipped = 0
    for req, receipt, _ in _cases("optimization", 25):
        out = receipt["output"] or {}
        if out.get("solver_status") == "OPTIMAL" and out["objective_value"] != 0:
            result = falsify(req, {**receipt, "output": {**out, "objective_value": -out["objective_value"]}}, registry=REG)
            assert result["operators"]["inversion"] == "REFUTED"
            flipped += 1
    assert flipped >= 3
