"""Kill after a package qualifies, before it is registered: restart acquires it, never the builder.

Capability Genesis records ``genesis.verified`` (passed) and then ``capability.registered`` as two
journal writes. A body killed between them restarts with a recorded qualification and no registered
capability. The package route reuses recorded qualifications instead of re-running them, so the
restarted search must register the qualified package from its record, not skip it and fall through
to the builder: acquire before building (directive section 21, ask S21.A2).
"""
from __future__ import annotations

import pytest

pytest.importorskip("networkx")
pytest.importorskip("scipy")

from greg import mechanisms  # noqa: E402
from greg.body import Body  # noqa: E402
from greg.journal import Journal  # noqa: E402
from greg.templates import network_in_words, word_limit  # noqa: E402
from tests.greg_fixtures import Clock, drop, make_body, signed  # noqa: E402

ROUTE = "Warehouse to Hub: 4 miles. Hub to Store: 3. Warehouse to Store: 9. Shortest route from Warehouse to Store."
CID = "acquired.graph.shortest_path.networkx"


class Killed(BaseException):
    """The process dies: nothing after this point runs."""


def _kill_before_package_registration(monkeypatch, origin_key="kind", origin_value="package"):
    real = Journal.record

    def record(self, kind, payload, *a, **kw):
        if kind == "capability.registered" and (payload.get("origin") or {}).get(origin_key) == origin_value:
            raise Killed()
        return real(self, kind, payload, *a, **kw)

    monkeypatch.setattr(Journal, "record", record)
    return real


def _routes(body):
    return [(e.payload["route"], e.payload["result"], e.payload.get("capability_id"))
            for e in body.journal.replay("genesis.route")]


@pytest.mark.parametrize("auto_attach", [True, False])
def test_a_qualification_recorded_before_a_kill_is_acquired_on_restart_not_skipped_to_the_builder(
        tmp_path, monkeypatch, auto_attach):
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", network_in_words(text=ROUTE, auto_attach=auto_attach)))
    clock = Clock()
    real = _kill_before_package_registration(monkeypatch)
    with pytest.raises(Killed):
        with Body(home, clock=clock) as body:
            body.boot()
            body.tick()
    monkeypatch.setattr(Journal, "record", real)

    with Body(home, clock=clock) as body:
        body.boot()
        [passed] = [e.payload for e in body.journal.replay("genesis.verified")
                    if e.payload["capability_id"] == CID]          # the kill came after this write
        assert passed["passed"] is True
        assert not body.journal.replay("capability.registered") or CID not in {
            e.payload["manifest"]["capability_id"] for e in body.journal.replay("capability.registered")}
        states = []
        for _ in range(3):
            states.append(body.tick()["missions"][0]["state"])
            clock.advance(31)
        routes = _routes(body)
        assert not [r for r in routes if r[0] == "builder"], routes                  # never the builder
        assert ("installed_package", "acquired", CID) in routes, routes
        assert body.registry.state.get(CID) in ("VERIFIED", "ATTACHED")
        verified = [e.payload for e in body.journal.replay("genesis.verified") if e.payload["capability_id"] == CID]
        assert len(verified) == 1                                                     # reused, not re-run
        if auto_attach:
            assert body.registry.state[CID] == "ATTACHED" and "ACHIEVED" in states, states
        else:
            [ask] = [e.payload for e in body.journal.replay("decision.requested")
                     if e.payload["kind"] == "CAPABILITY_ATTACH"][-1:]
            assert CID in {c["capability_id"] for c in ask["evidence"]["registered"]
                           if c["state"] == "VERIFIED"}


def test_with_one_engine_installed_the_restart_registers_it_and_never_reaches_the_builder(tmp_path, monkeypatch):
    """The reused skip left nothing else to try: the search fell through to the builder (or a founder escalation)
    with a qualified package already on the journal."""
    real_installed = mechanisms.installed
    monkeypatch.setattr(mechanisms, "installed", lambda name: None if name == "scipy" else real_installed(name))
    home, key, body_id, _ = make_body(tmp_path)
    drop(home, signed(key, body_id, "MISSION", network_in_words(text=ROUTE, auto_attach=True)))
    clock = Clock()
    real = _kill_before_package_registration(monkeypatch)
    with pytest.raises(Killed):
        with Body(home, clock=clock) as body:
            body.boot()
            body.tick()
    monkeypatch.setattr(Journal, "record", real)
    with Body(home, clock=clock) as body:
        body.boot()
        states = []
        for _ in range(3):
            states.append(body.tick()["missions"][0]["state"])
            clock.advance(31)
        routes = _routes(body)
        assert not [r for r in routes if r[0] in ("builder", "founder")], routes
        assert body.registry.state[CID] == "ATTACHED" and "ACHIEVED" in states, (states, routes)


def test_an_installed_binary_verified_before_a_kill_is_re_verified_and_registered_on_restart(tmp_path, monkeypatch):
    """The installed-software route had the same skip. Its record names no binary hash, so the restart runs the
    frozen oracle again before registering the binary; ``wc`` is the only candidate for ``text.wordcount``."""
    if mechanisms is None or __import__("shutil").which("wc") is None:
        pytest.skip("wc not installed")
    home, key, body_id, _ = make_body(tmp_path)
    draft = tmp_path / "draft.txt"
    draft.write_text("one two three four five\n")
    drop(home, signed(key, body_id, "MISSION", word_limit(file=draft, max_words=10, workspace_root=home / "work")))
    clock = Clock()
    real = _kill_before_package_registration(monkeypatch, "binary_name", "wc")
    with pytest.raises(Killed):
        with Body(home, clock=clock) as body:
            body.boot()
            body.tick()
    monkeypatch.setattr(Journal, "record", real)
    cid = "acquired.text.wordcount.wc"
    with Body(home, clock=clock) as body:
        body.boot()
        assert [e.payload["passed"] for e in body.journal.replay("genesis.verified")
                if e.payload["capability_id"] == cid] == [True]
        for _ in range(2):
            body.tick()
            clock.advance(31)
        routes = _routes(body)
        assert not [r for r in routes if r[0] in ("builder", "founder")], routes
        assert any(r[0] == "installed_software" and "re-verified: passed" in r[1] for r in routes), routes
        assert ("installed_software", "acquired", cid) in routes, routes
        assert body.registry.state[cid] == "ATTACHED"
        first, again = [e.payload for e in body.journal.replay("genesis.verified") if e.payload["capability_id"] == cid]
        sha = body.registry.manifests[cid].provenance["binary_sha256"]
        assert "binary_sha256" not in first                     # the record that names no binary
        assert again["passed"] is True and again["binary_sha256"] == sha and again["reverified_after"]


def test_a_failed_re_verification_supersedes_the_earlier_pass_and_is_not_re_run(tmp_path, monkeypatch):
    """A binary that no longer passes after the restart is recorded as failed for this exact file; the newest
    record decides, so later formations on the deficit skip it instead of running the oracle each time."""
    if __import__("shutil").which("wc") is None:
        pytest.skip("wc not installed")
    from greg import genesis as genesis_mod
    home, key, body_id, _ = make_body(tmp_path)
    draft = tmp_path / "draft.txt"
    draft.write_text("one two three\n")
    drop(home, signed(key, body_id, "MISSION", word_limit(file=draft, max_words=10, workspace_root=home / "work")))
    clock = Clock()
    real = _kill_before_package_registration(monkeypatch, "binary_name", "wc")
    with pytest.raises(Killed):
        with Body(home, clock=clock) as body:
            body.boot()
            body.tick()
    monkeypatch.setattr(Journal, "record", real)
    runs = []

    def failing(self, function, candidate, binary, seed, manifest, vectors=None, spec=None):
        runs.append(candidate.binary_name)
        return False, {"cases": 1, "failures": [{"case": "changed", "got": "0", "expected": "3"}]}

    monkeypatch.setattr(genesis_mod.Genesis, "_verify", failing)
    cid = "acquired.text.wordcount.wc"
    with Body(home, clock=clock) as body:
        body.boot()
        for _ in range(4):
            body.tick()
            clock.advance(31)
        records = [e.payload for e in body.journal.replay("genesis.verified") if e.payload["capability_id"] == cid]
        assert [r["passed"] for r in records] == [True, False] and records[-1]["binary_sha256"]
        assert runs == ["wc"]                                   # re-verified once, then the failed record stands
        assert cid not in body.registry.state
