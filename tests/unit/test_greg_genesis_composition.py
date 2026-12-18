"""Capability Genesis reconfigures or composes what the body already has before it acquires or builds (acceptance C.G4).

Doctrine rung 2 (docs/FOUNDER_EFFECT_COMPILER.md, resourcefulness ladder): "Reconfigure or compose existing
capabilities." For a function with a founder-signed contract, Genesis now queries the body's registry inventory and
its GenomeRegistry by signature, keeps the ATTACHED read-only readers the mission's signed cone admits, and tries one
reader's output field, then two-reader chains, against the contract's public examples and held-out vectors. The
first that answers them is qualified through the adapter it serves with, registered with its steps pinned, and
attached under the usual rules. Before this, the route went straight from verified_detached to installed software.
"""
import dataclasses
import hashlib

import pytest

from greg import builders, genesis as genesis_mod
from greg.body import Body
from greg.capabilities import CapabilityError, CapabilityManifest, InvocationContext
from tests.greg_fixtures import Clock, drop, make_body, mission, signed

DROP_BLANK = {
    "function": "text.drop_blank_lines", "description": "The text with every blank or whitespace-only line removed.",
    "returns": "a string", "output_field": "text",
    "examples": [{"input_text": "a\n\nb\n", "expected": "a\nb\n"}, {"input_text": "\n \nx", "expected": "x"}],
    "held_out": [{"input_text": "", "expected": ""}, {"input_text": "one\n\t\ntwo\n\n", "expected": "one\ntwo\n"},
                 {"input_text": "kept\n", "expected": "kept\n"}],
    "build_budget_usd": 1.0}
DROP_BLANK_SOURCE = "def run(text):\n    return ''.join(l for l in text.splitlines(True) if l.strip())\n"
NEWLINES = {
    "function": "text.newline_count", "description": "The number of newline characters in the text.",
    "returns": "an integer", "output_field": "lines",
    "examples": [{"input_text": "a\n\nb\n", "expected": 3}, {"input_text": "x", "expected": 0}],
    "held_out": [{"input_text": "", "expected": 0}, {"input_text": "\n\n", "expected": 2},
                 {"input_text": "a\nb", "expected": 1}],
    "build_budget_usd": 1.0}
NEWLINES_SOURCE = "def run(text):\n    return text.count('\\n')\n"
NONBLANK = {
    "function": "text.nonblank_line_count",
    "description": "The number of newline-terminated lines that are not blank or whitespace-only.",
    "returns": "an integer", "output_field": "lines",
    # the public examples have no blank line, so text.newline_count alone answers them; the held-out vectors decide
    "examples": [{"input_text": "a\nb\n", "expected": 2}, {"input_text": "x\n", "expected": 1}],
    "held_out": [{"input_text": "a\n\nb\n", "expected": 2}, {"input_text": "a\n \nb\n", "expected": 2},
                 {"input_text": "no newline", "expected": 0}, {"input_text": "x\n\t\n\ny\nz\n", "expected": 3}],
    "build_budget_usd": 1.0}
NONBLANK_SOURCE = ("def run(text):\n    return sum(1 for l in text.splitlines(True) if l.strip() and "
                   "l.endswith('\\n'))\n")


def _digest_contract():
    texts = ["alpha\n", "", "ñandú egregore", "a\r\nb\n", "  \n\n"]
    vec = [{"input_text": t, "expected": hashlib.sha256(t.encode()).hexdigest()} for t in texts]
    return {"function": "file.content_sha256", "description": "The SHA-256 of the file's bytes, lowercase hex.",
            "returns": "a hex string", "output_field": "digest", "examples": vec[:2], "held_out": vec[2:],
            "build_budget_usd": 1.0}


def _spec(mission_id, data, contract, capabilities, *, value, auto_attach=True, name="doc.txt", text="x\n"):
    doc = data / name
    doc.write_text(text)
    check = {"check_id": mission_id.split(":")[1] + "-check", "description": "the file has the expected value",
             "sensor": {"function": contract["function"], "params": {"path": str(doc)}, "target": f"fs:{name}"},
             "predicate": {"op": "equals", "field": contract["output_field"], "value": value}}
    spec = mission(mission_id, checks=[check], strategies=[], ceiling="read_only", budget=1.0,
                   capabilities=capabilities, auto_attach=auto_attach)
    spec["capability_specs"] = [dict(contract)]
    return spec


def _run(home, builder, mission_id, ticks=4):
    clock = Clock()
    body = Body(home, clock=clock, builder=builder).open()
    body.boot()
    states = []
    for _ in range(ticks):
        clock.advance(30)
        states += [m["state"] for m in body.tick()["missions"] if m["mission_id"] == mission_id]
    return body, states


def _deficit(body, function):
    return next(e.payload["deficit_id"] for e in body.journal.replay("deficit.opened")
                if e.payload["function"] == function)


def _routes(body, deficit_id):
    return [(e.payload["route"], e.payload["result"]) for e in body.journal.replay("genesis.route")
            if e.payload["deficit_id"] == deficit_id]


def _built_pair(tmp_path, monkeypatch):
    """Two capabilities formed by Genesis on this body (built, verified, auto-attached): the substrate."""
    monkeypatch.setattr(genesis_mod, "DISCOVERY_TEMPLATES", ())      # make both build, whatever is installed
    home, key, body_id, data = make_body(tmp_path)
    ids = []
    for n, (contract, source, value) in enumerate(((DROP_BLANK, DROP_BLANK_SOURCE, "x\n"),
                                                   (NEWLINES, NEWLINES_SOURCE, 1))):
        mid = f"m:setup{n}"
        drop(home, signed(key, body_id, "MISSION", _spec(mid, data, contract, [f"built.{contract['function']}.*"],
                                                         value=value, name=f"setup{n}.txt")))
        body, states = _run(home, builders.StaticBuilder(source, identity=f"setup-builder-{n}"), mid)
        assert "ACHIEVED" in states
        ids.append(next(cid for cid, st in body.registry.state.items()
                        if cid.startswith(f"built.{contract['function']}.") and st == "ATTACHED"))
        body.close()
    monkeypatch.undo()
    return home, key, body_id, data, ids


def test_a_contract_is_served_by_composing_two_attached_capabilities_and_nothing_is_acquired_or_built(
        tmp_path, monkeypatch):
    home, key, body_id, data, (drop_id, count_id) = _built_pair(tmp_path, monkeypatch)
    cone = ["fs.read", "built.text.drop_blank_lines.*", "built.text.newline_count.*",
            "composed.text.nonblank_line_count.*", "acquired.text.nonblank_line_count.*",
            "built.text.nonblank_line_count.*"]
    drop(home, signed(key, body_id, "MISSION", _spec("m:nonblank", data, NONBLANK, cone, value=3,
                                                     text="alpha\n\n  \nbeta\ngamma\n\n")))
    builder = builders.StaticBuilder(NONBLANK_SOURCE, identity="would-build")
    body, states = _run(home, builder, "m:nonblank")
    j = body.journal
    deficit = _deficit(body, "text.nonblank_line_count")
    assert "ACHIEVED" in states                                      # the original mission closes
    assert builder.calls == []                                       # composed, never built
    routes = _routes(body, deficit)
    assert [r for r, _ in routes] == ["verified_detached", "composition"]     # no installed_* and no builder route
    assert routes[1][1].startswith(f"composed and verified: {drop_id}[text] -> {count_id}[lines]")
    assert drop_id in routes[1][1] and "fs.read" in routes[1][1]     # names the real entries it examined
    record = [e.payload for e in j.replay("genesis.composition") if e.payload["deficit_id"] == deficit][-1]
    examined = {e["capability_id"]: e for e in record["examined"]}
    assert examined[drop_id]["eligible"] and examined[count_id]["eligible"] and examined["fs.read"]["eligible"]
    assert examined["fs.list"]["why_not"] == "outside the mission's signed light cone"
    assert record["genome_matches"] == len(record["examined"]) >= 4 and record["readers"] == ["fs.read", drop_id,
                                                                                               count_id]
    tried = {t["chain"]: t["result"] for t in record["tried"]}
    assert tried[f"{count_id}[lines]"] == "answered the public examples, missed a held-out vector"
    cid = record["selected"]
    assert cid.startswith("composed.text.nonblank_line_count.")
    verified = [e.payload for e in j.replay("genesis.verified") if e.payload["capability_id"] == cid]
    assert len(verified) == 1 and verified[0]["passed"] and verified[0]["report"]["cases"] == 6
    manifest = next(e.payload["manifest"] for e in j.replay("capability.registered")
                    if e.payload["manifest"]["capability_id"] == cid)
    assert manifest["consequence_class"] == "read_only" and manifest["provenance"]["mode"] == "COMPOSE"
    assert [s["capability_id"] for s in manifest["provenance"]["steps"]] == [drop_id, count_id]
    attached = [e.payload for e in j.replay("capability.state") if e.payload["capability_id"] == cid]
    assert attached[-1]["state"] == "ATTACHED" and attached[-1]["by"] == genesis_mod.AUTO_ATTACH
    assert next(e.payload for e in j.replay("deficit.resolved")
                if e.payload["deficit_id"] == deficit)["resume"] == "original mission"
    receipts = [e.payload for e in j.replay("mission.observed")
                if e.payload.get("passed") and e.payload["check_id"] == "nonblank-check"]
    assert receipts                                                  # observed through the composed capability
    assert not [e for e in j.replay("genesis.discovery") if e.payload["deficit_id"] == deficit]
    opened = next(e.payload for e in j.replay("deficit.opened") if e.payload["deficit_id"] == deficit)
    assert opened["search_order"] == ["attached", "verified_detached", "composition", "installed_software",
                                      "builder", "founder"]
    body.close()

    with Body(home, clock=Clock()) as reopened:                      # the composition survives a restart
        registry = reopened.registry
        assert registry.state[cid] == "ATTACHED" and registry.usable(cid)[0]
        sample = data / "sample.txt"
        sample.write_text("a\n\n b\n")
        ctx = InvocationContext(workspace=tmp_path / "ws", read_roots=(data,), secrets=None,
                                manifest=registry.manifests[cid])
        assert registry.adapters[cid]({"path": str(sample)}, ctx)["lines"] == 2
        # a step that is no longer the capability it was qualified with is refused, never silently used
        registry.manifests[drop_id] = dataclasses.replace(registry.manifests[drop_id], description="changed")
        with pytest.raises(CapabilityError, match="changed since qualification"):
            registry.adapters[cid]({"path": str(sample)}, ctx)
        assert not list((tmp_path / "ws").glob(".composed-*"))     # the hand-off file is removed


def test_one_attached_builtin_is_reconfigured_to_serve_a_contract(tmp_path):
    """Rung 2 with one step: fs.read's own sha256 field answers a digest contract; sha256sum is never tried."""
    home, key, body_id, data = make_body(tmp_path)
    contract = _digest_contract()
    text = "the notes\n"
    drop(home, signed(key, body_id, "MISSION", _spec(
        "m:digest", data, contract, ["fs.read", "composed.file.content_sha256.*", "acquired.file.content_sha256.*"],
        value=hashlib.sha256(text.encode()).hexdigest(), text=text)))
    builder = builders.StaticBuilder("def run(text):\n    return ''\n", identity="would-build")
    body, states = _run(home, builder, "m:digest")
    deficit = _deficit(body, "file.content_sha256")
    routes = _routes(body, deficit)
    assert "ACHIEVED" in states and builder.calls == []
    assert [r for r, _ in routes] == ["verified_detached", "composition"]
    assert routes[1][1].startswith("reconfigured and verified: fs.read[sha256]")
    manifest = next(e.payload["manifest"] for e in body.journal.replay("capability.registered")
                    if e.payload["manifest"]["function"] == "file.content_sha256")
    assert manifest["provenance"]["mode"] == "RECONFIGURE" and manifest["provider"] == "composed:pipeline:fs.read"
    body.close()


def test_readers_outside_the_signed_cone_are_never_composed_and_the_ladder_goes_on(tmp_path, monkeypatch):
    """No authority expansion: the same pair, absent from the cone, is examined and refused, and the ladder proceeds
    to installed software and the builder exactly as before."""
    home, key, body_id, data, (drop_id, count_id) = _built_pair(tmp_path, monkeypatch)
    monkeypatch.setattr(genesis_mod, "DISCOVERY_TEMPLATES", ())
    drop(home, signed(key, body_id, "MISSION", _spec(
        "m:nonblank", data, NONBLANK, ["fs.read", "built.text.nonblank_line_count.*"], value=3,
        text="alpha\n\n  \nbeta\ngamma\n\n")))
    builder = builders.StaticBuilder(NONBLANK_SOURCE, identity="b")
    body, states = _run(home, builder, "m:nonblank")
    deficit = _deficit(body, "text.nonblank_line_count")
    routes = _routes(body, deficit)
    assert [r for r, _ in routes] == ["verified_detached", "composition", "installed_software", "builder"]
    assert routes[1][1].startswith("no composition of the 1 in-cone attached readers (fs.read)")
    record = [e.payload for e in body.journal.replay("genesis.composition") if e.payload["deficit_id"] == deficit][-1]
    examined = {e["capability_id"]: e for e in record["examined"]}
    assert examined[drop_id]["why_not"] == examined[count_id]["why_not"] == "outside the mission's signed light cone"
    assert record["selected"] is None
    assert routes[3][1] == "built and verified" and len(builder.calls) == 1 and "ACHIEVED" in states
    assert not any(e.payload["manifest"]["capability_id"].startswith("composed.")
                   for e in body.journal.replay("capability.registered"))
    body.close()


def test_a_composition_without_signed_auto_attach_waits_for_the_founder(tmp_path, monkeypatch):
    """Built, verified and registered are not attached: without the mission's read-only auto_attach the composition
    waits for the founder's CAPABILITY_ATTACH, and nothing is built in its place."""
    home, key, body_id, data, _ = _built_pair(tmp_path, monkeypatch)
    cone = ["fs.read", "built.text.drop_blank_lines.*", "built.text.newline_count.*",
            "composed.text.nonblank_line_count.*"]
    drop(home, signed(key, body_id, "MISSION", _spec("m:nonblank", data, NONBLANK, cone, value=3, auto_attach=False,
                                                     text="alpha\n\n  \nbeta\ngamma\n\n")))
    builder = builders.StaticBuilder(NONBLANK_SOURCE, identity="would-build")
    body, states = _run(home, builder, "m:nonblank")
    deficit = _deficit(body, "text.nonblank_line_count")
    cid = [e.payload for e in body.journal.replay("genesis.composition") if e.payload["deficit_id"] == deficit][-1][
        "selected"]
    assert cid and body.registry.state[cid] == "VERIFIED" and "ACHIEVED" not in states and builder.calls == []
    waiting = [e.payload for e in body.journal.replay("deficit.awaiting_attach") if e.payload["deficit_id"] == deficit]
    assert waiting and waiting[-1]["capability_id"] == cid
    body.close()


def test_a_catalogued_package_function_names_the_real_registry_entries_it_examined(tmp_path):
    """The existing_project rung of a catalogued package function reads the body's registry: each catalogued
    note carries the live registry state of the capability it names, and any registered capability reading the same
    inputs is named with what it serves. Before this, the rung only replayed the catalog's hand-written strings."""
    home, _, _, _ = make_body(tmp_path)
    with Body(home, clock=Clock()) as body:
        other = CapabilityManifest(
            capability_id="planning.toy_lp", version="1.0.0", provider="greg-builtin", function="planning.toy",
            description="a registered reader of linear programs", route="internal", consequence_class="read_only",
            inputs={"variables": "list", "objective": "dict", "constraints": "list", "note": "str?"},
            outputs={"plan": "dict"}, target_prefix="cognition:", strengthens=("proof",))
        body.registry.register(other, lambda params, ctx: {"plan": {}}, state="VERIFIED")
        spec = dict(genesis_mod.CATALOG["lp.optimize"], candidates=(), same_engine=())
        assert body.genesis._package_route(None, "lp.optimize", spec, "deficit-lp", 0, None, None) is False
        routes = [(e.payload["result"], e.payload["capability_id"]) for e in body.journal.replay("genesis.route")
                  if e.payload["route"] == "existing_project"]
        assert ("cognition.optimization (ATTACHED): PR #140 op: integer CP-SAT models; no continuous optimum and no "
                "dual certificate", "cognition.optimization") in routes
        [(found, cid)] = [r for r in routes if r[1] == "planning.toy_lp"]
        assert found.startswith("planning.toy_lp (VERIFIED): registered with this function's inputs "
                                "['constraints', 'objective', 'variables'] but serves planning.toy")
