"""S14-A (directive section 14, "Every node must make at least one future node easier"): succession edges.

Every node on greg/path.json names the durable assets it leaves and at least one later node (or, for the last
node, a horizon placed on it) that one of those assets makes easier, and how. The loader refuses a node without
an asset, without a forward edge, with an edge pointing backwards, or with an edge naming an asset it does not
leave. The edges are a declared plan checked for shape and direction, not evidence that the later node got easier.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from greg import path

ROOT = Path(__file__).resolve().parents[2]
DATA = json.loads((ROOT / "greg" / "path.json").read_text())


def test_every_node_leaves_an_asset_and_eases_a_later_node():
    order = [n["id"] for n in DATA["nodes"]]
    horizons = {h["id"]: h["node"] for h in DATA["horizons"]}
    for node in DATA["nodes"]:
        assert node.get("durable_assets"), node["id"]
        assert node.get("eases"), node["id"]
        for edge in node["eases"]:
            assert edge["asset"] in node["durable_assets"] and edge["how"].strip()
            target = edge["to"]
            if target in order:
                assert order.index(target) > order.index(node["id"])
            else:
                assert target.startswith("horizon:") and horizons[target.split(":", 1)[1]] == node["id"]
    path.validate(DATA)


def test_succession_lists_every_edge_in_path_order():
    edges = path.succession(DATA)
    assert {e["from"] for e in edges} == {n["id"] for n in DATA["nodes"]}
    assert ("N1", "N2") in {(e["from"], e["to"]) for e in edges}


@pytest.mark.parametrize("breakage,message", [
    (lambda d: d["nodes"][3].pop("durable_assets"), "durable asset"),
    (lambda d: d["nodes"][3].pop("eases"), "eases no later node"),
    (lambda d: d["nodes"][3]["eases"].__setitem__(0, {**d["nodes"][3]["eases"][0], "to": "N1"}), "backwards"),
    (lambda d: d["nodes"][3]["eases"].__setitem__(0, {**d["nodes"][3]["eases"][0], "asset": "nothing real"}),
     "does not leave"),
    (lambda d: d["nodes"][-1]["eases"].__setitem__(0, {**d["nodes"][-1]["eases"][0], "to": "horizon:nonesuch"}),
     "unknown"),
])
def test_the_loader_refuses_a_broken_succession(breakage, message):
    broken = copy.deepcopy(DATA)
    breakage(broken)
    with pytest.raises(path.PathError, match=message):
        path.validate(broken)
