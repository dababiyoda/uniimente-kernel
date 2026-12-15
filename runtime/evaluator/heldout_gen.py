"""Held-out cases for `institutional.cross_organ_edge_resolution`. Evaluator-side only.

Built and frozen BEFORE any candidate exists (closure condition 3). The
expected answer for every case is computed by the reference implementation —
the real ``InstitutionalLinker`` — so the evaluator never carries a second,
hand-written notion of correctness that candidates could be tuned against.

Cases are deliberately adversarial in the ways the behavior can go wrong:
contracts with no schema (never an edge), organs that produce and consume the
same contract (never a self-edge), duplicated declarations, organs with no
contracts, several producers and consumers for one contract.

Comparison is by SET of (producer, contract, consumer). Decided before any
candidate existed, and for a reason found while writing this: the reference
linker emits the same Edge twice when a manifest declares a contract twice.
"An edge exists" is a set fact, so the duplicate is the linker's artefact, not
behavior a replacement must copy. Recorded as a finding, not fixed here —
reimplementing the linker is a contract violation.
"""
from __future__ import annotations

import json
import os
import random
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HELDOUT_DIR = os.path.join(HERE, "heldout")
CASES_PATH = os.path.join(HELDOUT_DIR, "cases.json")
SEED = 20261215
N_RANDOM = 40


def _oracle(organs: list[dict], schemas: list[str]) -> list[list[str]]:
    """Expected edges, from the real InstitutionalLinker."""
    from linker.linker import InstitutionalLinker
    from linker.manifest import OrganManifest

    manifests = [
        OrganManifest(organ_id=o["organ_id"], name=o["organ_id"], role="heldout",
                      repository=None, capabilities=[], consumes=list(o["consumes"]),
                      produces=list(o["produces"]), prohibited_actions=[], authority={},
                      health={}, status="active")
        for o in organs
    ]
    with tempfile.TemporaryDirectory() as contracts:
        for name in schemas:
            open(os.path.join(contracts, f"{name}.schema.json"), "w").close()
        edges = InstitutionalLinker(manifests, contracts).link().edges
    return sorted({(e.producer, e.contract, e.consumer) for e in edges})


def _random_case(rng: random.Random, index: int) -> dict:
    vocab = [f"c{j}" for j in range(rng.randint(3, 8))]
    schemas = sorted(rng.sample(vocab, rng.randint(1, len(vocab))))
    organs = []
    for i in range(rng.randint(2, 7)):
        produces = rng.sample(vocab, rng.randint(0, 3))
        consumes = rng.sample(vocab, rng.randint(0, 3))
        if rng.random() < 0.25 and produces:          # duplicated declaration
            produces.append(produces[0])
        if rng.random() < 0.25 and produces:          # self-consumption bait
            consumes.append(produces[0])
        organs.append({"organ_id": f"org{index}_{i}", "produces": produces,
                       "consumes": consumes})
    return {"organs": organs, "schemas": schemas}


def _named_adversarial() -> list[dict]:
    return [
        {"organs": [{"organ_id": "a", "produces": ["x"], "consumes": []},
                    {"organ_id": "b", "produces": [], "consumes": ["x"]}],
         "schemas": []},                                           # untyped only
        {"organs": [{"organ_id": "solo", "produces": ["x"], "consumes": ["x"]},
                    {"organ_id": "idle", "produces": [], "consumes": []}],
         "schemas": ["x"]},                                        # self-loop only
        {"organs": [{"organ_id": "p1", "produces": ["x", "x"], "consumes": []},
                    {"organ_id": "p2", "produces": ["x"], "consumes": ["x"]},
                    {"organ_id": "q", "produces": [], "consumes": ["x", "x"]}],
         "schemas": ["x"]},                                        # duplicates + fan
    ]


def build_cases() -> list[dict]:
    rng = random.Random(SEED)
    raw = _named_adversarial() + [_random_case(rng, i) for i in range(N_RANDOM)]
    return [{"case_id": f"h{n:03d}", "input": case,
             "expected": _oracle(case["organs"], case["schemas"])}
            for n, case in enumerate(raw)]


def write_cases() -> str:
    os.makedirs(HELDOUT_DIR, exist_ok=True)
    with open(CASES_PATH, "w", encoding="utf-8") as fh:
        json.dump(build_cases(), fh, indent=1, sort_keys=True)
        fh.write("\n")
    return CASES_PATH


if __name__ == "__main__":       # pragma: no cover - manual invocation
    print(write_cases())
