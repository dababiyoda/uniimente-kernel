"""The independent verifier already refutes what #143's transform operators (SG-B28) were built to refute.

#143's ``cognition/transforms.py`` attacked a claimed answer by solving a transformed problem with the same engine.
The line checks every answer in a separate verifier instead. These are that module's own forgeries, one per family,
with the proof rewritten to agree with the lie: each must be REFUTED while the honest answer stands. While this
passes, porting the operators would add a second check that catches nothing new; if it fails, that decision is wrong.
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("ortools")
pytest.importorskip("networkx")

from greg.cognition.catalog import FAMILIES  # noqa: E402
from greg.cognition.cortex import reason, registry_view  # noqa: E402
from greg.cognition.verification import verify  # noqa: E402

ROADS = {"edges": [["a", "b", 1], ["b", "c", 1], ["a", "c", 5], ["c", "d", 2]], "start": "a", "goal": "d"}
LONGER = {"cost": 7, "path": ["a", "c", "d"]}            # a real path, at its true cost, that is not the shortest
CASES = [
    ("optimization", "optimize", {"variables": {"x": [0, 3], "y": [0, 6]},
                                  "constraints": [{"coefficients": {"x": 1, "y": 1}, "op": "<=", "rhs": 5}],
                                  "objective": {"coefficients": {"x": 2, "y": 3}, "sense": "max"}},
     {"objective_value": 14}),
    ("graph", "shortest_path", ROADS, {"cost": 5}),
    ("graph", "shortest_path", ROADS, LONGER),
    ("search", "state_search", ROADS, {"cost": 5}),
    ("search", "state_search", ROADS, LONGER),
    ("estimation", "estimate", {"factors": [{"name": "f", "low": 2, "central": 5, "high": 9}]}, {"central": 6.05}),
    ("exact", "calculate", {"expression": "7/3 + 1"}, {"exact": "13/3", "numerator": 13, "denominator": 3}),
]


def _swap(value, old, new):
    if type(value) is type(old) and value == old:
        return new
    if isinstance(value, dict):
        return {k: _swap(v, old, new) for k, v in value.items()}
    return [_swap(v, old, new) for v in value] if isinstance(value, list) else value


@pytest.mark.parametrize("family, operation, data, lie", CASES)
def test_a_forged_answer_is_refuted_even_when_its_proof_agrees_with_the_lie(family, operation, data, lie):
    registry = registry_view()
    registry.state[f"cognition.{family}"] = "ATTACHED"        # this test's own registry, never a body's
    receipt = reason({"problem_id": f"forge:{family}", "operation": operation, "data": data}, registry=registry)
    assert receipt["abstention_state"] == "NONE", receipt["missing_information"]
    honest = {"output": receipt["output"], "proof": receipt["proof_artifact"], "status": "ANSWER",
              "formal_validity": receipt["formal_validity"], "missing_information": []}
    assert set(lie) <= set(honest["output"]) and any(honest["output"][k] != v for k, v in lie.items())
    proof = json.loads(json.dumps(honest["proof"]))
    for field, value in lie.items():
        proof = _swap(proof, honest["output"][field], value)
    forged = {**honest, "output": {**honest["output"], **lie}}
    kind = FAMILIES[family][3]
    assert verify(family, data, honest, kind)["verdict"] == "STRUCTURALLY_VERIFIED"
    assert verify(family, data, forged, kind)["verdict"] == "REFUTED"
    assert verify(family, data, {**forged, "proof": proof}, kind)["verdict"] == "REFUTED"
