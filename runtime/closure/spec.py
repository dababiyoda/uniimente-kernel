"""The PUBLIC behavior spec — everything a candidate provider is allowed to know.

Providers receive this and nothing else. In particular they never receive the
held-out cases or their answers (``runtime/evaluator/heldout/``), and a test
fails the build if any module under ``runtime/closure/`` names that path.
"""
from __future__ import annotations

BEHAVIOR = "institutional.cross_organ_edge_resolution"

SIGNATURE = "resolve_edges(organs: list[dict], schemas: list[str]) -> list[list[str]]"

CONTRACT = """\
organs:  [{"organ_id": str, "produces": [str], "consumes": [str]}, ...]
schemas: contract names that have a schema file on disk
return:  every [producer_id, contract, consumer_id] such that the producer
         declares it produces the contract, a DIFFERENT organ declares it
         consumes it, and the contract has a schema. Order is irrelevant.
Plain Python 3 standard library only. No I/O, no network, no imports beyond
the standard library.
"""

PUBLIC_EXAMPLES = (
    {"organs": [{"organ_id": "a", "produces": ["x"], "consumes": []},
                {"organ_id": "b", "produces": [], "consumes": ["x"]}],
     "schemas": ["x"],
     "expected": [["a", "x", "b"]]},
    {"organs": [{"organ_id": "a", "produces": ["y"], "consumes": []},
                {"organ_id": "b", "produces": [], "consumes": ["y"]}],
     "schemas": [],
     "expected": []},
)
