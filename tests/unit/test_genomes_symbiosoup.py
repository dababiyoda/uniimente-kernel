"""The self-modifying program soup on GREG's one cognition path: it finds rules nobody wrote for it, its answer is
re-run by a separate interpreter, it says so when it finds nothing, and it stays withheld until the founder attaches it.
"""
from __future__ import annotations

import copy

import numpy as np
import pytest

from developmental.symbiosoup import spec, vector
from greg.cognition import catalog
from greg.cognition.genomes import library
from greg.cognition.genomes import symbiosoup as ss
from greg.cognition.genomes.contract import GenomeError

ITEM = ss.INTELLIGENCES[0]
CAPABILITY = "cognition.develop_symbiosoup"
BUDGET = {"latency_s": 60.0}


@pytest.fixture(scope="module")
def solved():
    data, truth = ITEM.instance(0)
    return data, truth, ITEM.solve(data, BUDGET)


@pytest.mark.parametrize("steps", [1, 7, 256, 2048])
def test_the_portable_interpreter_matches_the_reference_byte_for_byte(steps):
    rng = np.random.default_rng(steps)
    dense = np.frombuffer(vector.OPS + b"\0" + bytes([7, 200]), np.uint8)
    before = rng.choice(dense, (150, 128)).astype(np.uint8)
    after = vector.run(before.copy(), steps)
    for start, end in zip(before, after):
        slow = bytearray(start.tobytes())
        spec.evaluate(slow, steps)
        assert bytes(slow) == end.tobytes()


def test_it_finds_a_rule_nobody_wrote_and_it_holds_on_unseen_inputs(solved):
    data, truth, out = solved
    assert out["status"] == "ANSWER" and all(ITEM.verify(data, out["output"], out["certificate"]).values())
    assert ITEM.score(data, truth, out["output"]) == {"quality": 1.0, "category": "correct"}
    assert ITEM.solve(data, BUDGET) == out                                   # same problem, same organism


def test_an_earlier_organism_is_raw_material_for_the_next_problem(solved):
    data, _, out = solved
    again = ITEM.solve({**data, "tape_culture": [out["output"]["organism"]]}, BUDGET)
    assert again["certificate"]["generations"] == 0 and again["output"] == out["output"]


def test_a_tampered_answer_is_refused(solved):
    data, _, out = solved
    wrong = copy.deepcopy(out["output"])
    wrong["predictions"][0][0] ^= 1
    assert not ITEM.verify(data, wrong, {})["predictions_recomputed"]
    assert not ITEM.verify(data, {**out["output"], "organism": "00" * 64}, {})["every_example_reproduced"]
    for bad in ({}, {"organism": "zz", "predictions": []}, {"organism": 3, "predictions": []}):
        assert not any(ITEM.verify(data, bad, {}).values())


def test_contradictory_examples_get_no_answer(monkeypatch):
    monkeypatch.setattr(ss, "GENERATIONS", 5)
    data = {"tape_examples": [{"in": [200], "out": [201]}, {"in": [200], "out": [202]}], "tape_queries": [[210]]}
    out = ITEM.solve(data, BUDGET)
    assert out["status"] == "UNKNOWN" and out["output"] is None and out["missing"]


@pytest.mark.parametrize("bad", [
    "text", {}, {"tape_examples": [], "tape_queries": [[1]]},
    {"tape_examples": [{"in": [1], "out": [1]}] * 2, "tape_queries": [[1, 2]]},
    {"tape_examples": [{"in": [1], "out": [256]}] * 2, "tape_queries": [[1]]},
    {"tape_examples": [{"in": [1], "out": [1]}] * 2, "tape_queries": [[1]], "tape_culture": ["ab"]},
    {"tape_examples": [{"in": [1], "out": [1]}] * 2, "tape_queries": [[1]], "run": "rm"}])
def test_a_malformed_request_is_refused(bad):
    with pytest.raises(GenomeError):
        ITEM.solve(bad, BUDGET)


def test_greg_reaches_it_only_after_an_attach_and_it_creates_no_authority(solved):
    from greg.cognition.cortex import reason, registry_view
    data, truth, _ = solved
    assert library.executables()["develop_symbiosoup"] is ITEM and catalog.initial_state(CAPABILITY) == "VERIFIED"
    request = {"problem_id": "soup", "operation": "symbiosoup_learn", "data": data, "geometry": {"latency_limit": 30}}
    registry = registry_view()
    assert reason(request, registry=registry)["abstention_state"] == "CAPABILITY_DEFICIT"
    registry.set_state(CAPABILITY, "ATTACHED")                                # in memory only: no body, no founder pin
    receipt = reason(request, registry=registry)
    assert receipt["abstention_state"] == "NONE" and receipt["authority_created"] is False
    assert receipt["evaluator_result"]["verdict"] == "STRUCTURALLY_VERIFIED"
    assert ITEM.score(data, truth, receipt["output"])["category"] == "correct"


def test_the_compiler_finds_it_from_the_inputs_alone(tmp_path, monkeypatch):
    data, _ = ITEM.instance(7)          # solved in under a second: this is about being found, not about the time limit
    from greg.cognition import compiler
    from greg.cognition.cortex import reason, registry_view
    monkeypatch.setattr(compiler, "EVIDENCE_INDEX", tmp_path / "index.json")
    registry = registry_view()
    registry.set_state(CAPABILITY, "ATTACHED")
    receipt = reason({"problem_id": "soup-compile", "compile": {"geometry": {"geometry": "prediction"},
                                                                "data": data}}, registry=registry)
    assert receipt["state"] == "ANSWERED" and receipt["method_or_composition_selected"] == CAPABILITY
