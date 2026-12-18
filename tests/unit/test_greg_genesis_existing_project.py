"""Genesis examines this body's own registered capabilities before installed packages (acceptance C.G4).

Before, the existing_project route replayed prose from the catalog ("cognition.graph: PR #140 op: ..."): the
same words whatever this body held, even with the named capability absent. Now the route reads the registry.
It records every capability the catalog names, plus every registered capability whose cognitive profile
declares the function's operation, with its real state, operations, proof class and outputs, and why it does or
does not provide the function. The catalog's explanation stays, labelled as the catalog's note.
"""
from __future__ import annotations

import dataclasses

import pytest

pytest.importorskip("networkx")
pytest.importorskip("scipy")

from greg import genesis as genesis_mod  # noqa: E402
from greg.body import Body  # noqa: E402
from greg.templates import network_in_words  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, signed  # noqa: E402

ROUTE = "Warehouse to Hub: 4 miles. Hub to Store: 3. Warehouse to Store: 9. Shortest route from Warehouse to Store."


def _run(tmp_path, prepare=None, ticks=2):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", network_in_words(text=ROUTE, auto_attach=True)))
    clock = Clock()
    body = Body(home, clock=clock).open()
    body.boot()
    if prepare:
        prepare(body)
    for _ in range(ticks):
        body.tick()
        clock.advance(31)
    return body


def _examined(body):
    [record] = [e.payload for e in body.journal.replay("genesis.existing_project")][:1]
    return {e["capability_id"]: e for e in record["examined"]}, record


def test_the_named_project_capability_is_reported_from_the_registry_with_its_real_state(tmp_path):
    body = _run(tmp_path)
    try:
        examined, record = _examined(body)
        graph = examined["cognition.graph"]
        manifest = body.registry.manifests["cognition.graph"]
        assert record["function"] == "graph.shortest_path" and record["operation"] == "shortest_path"
        assert graph["registered"] is True and graph["state"] == body.registry.state["cognition.graph"]
        assert graph["function"] == manifest.function and graph["operations"] == ["shortest_path"]
        assert graph["proof_class"] == "search_trace" and graph["serves"] is False
        assert "lacks output 'certified'" in graph["why"]            # derived from the manifest, not prose
        assert graph["catalog_note"].startswith("PR #140 op")      # the catalog's words, labelled
        routes = [e.payload for e in body.journal.replay("genesis.route") if e.payload["route"] == "existing_project"]
        assert routes and routes[0]["result"] == f"cognition.graph ({graph['state']}): {graph['catalog_note']}"
        acquired = [e.payload for e in body.journal.replay("genesis.route")
                    if e.payload["route"] == "installed_package" and e.payload["result"] == "acquired"]
        assert acquired                                            # the package route still follows
    finally:
        body.close()


def test_a_named_capability_this_body_does_not_hold_is_reported_absent_not_described(tmp_path):
    body = _run(tmp_path, prepare=lambda b: b.registry.manifests.pop("cognition.graph"))
    try:
        examined, _ = _examined(body)
        assert examined["cognition.graph"] == {
            "capability_id": "cognition.graph", "registered": False, "serves": False,
            "why": "not registered on this body",
            "catalog_note": dict(genesis_mod.CATALOG["graph.shortest_path"]["project"])["cognition.graph"]}
    finally:
        body.close()


def test_a_registered_capability_declaring_the_operation_is_found_by_its_profile(tmp_path):
    """Not named by the catalog: found because its cognitive profile declares shortest_path."""
    def register_twin(body):
        graph = body.registry.manifests["cognition.graph"]
        twin = dataclasses.replace(graph, capability_id="cognition.route_planner", function="cognition.route_planner",
                                   outputs={**graph.outputs, "certified": "bool"})
        body.registry.register(twin, body.registry.adapters["cognition.graph"], state="VERIFIED")

    body = _run(tmp_path, prepare=register_twin)
    try:
        examined, _ = _examined(body)
        twin = examined["cognition.route_planner"]
        assert twin["registered"] and twin["state"] == "VERIFIED" and "catalog_note" not in twin
        assert twin["serves"] is False and "declares shortest_path and a 'certified' output" in twin["why"]
        assert "not invoked" in twin["why"]
    finally:
        body.close()
