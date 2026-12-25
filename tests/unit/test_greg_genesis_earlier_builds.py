"""Before a builder is paid, Genesis runs the function's earlier rejected builds on this mission's own contract.

Directive of 2026-12-23, section 15: validated discoveries improve capability development. The builder is deterministic
(StaticBuilder), so these tests show what a builder is told and what is paid, not how well a model uses it."""
import json

import pytest

from greg import builders
from greg.body import Body
from greg.genesis import EARLIER_BUILDS
from tests.greg_fixtures import Clock, drop, make_body, signed
from tests.unit.test_greg_genesis_builder import CONTRACT, FUNCTION, GOOD, OVERFIT, WRONG, _mission

ESCAPE = "import os\n\ndef run(text):\n    return len(os.listdir('/'))\n"
STRICT = GOOD.replace("    return", "    if 'boom' in text:\n        raise ValueError('boom')\n    return")


class Paid(builders.StaticBuilder):
    def build(self, request, feedback=None):
        return {**super().build(request, feedback), "cost_usd": 0.3}


def _spec(data, mid, *, contract=CONTRACT, budget=1.0):
    spec = _mission(data, contract=contract, budget=budget)
    spec["mission_id"] = mid
    return spec


def _ticks(home, clock, *sources, n=4):
    builder = Paid(*sources, identity="static-test")
    with Body(home, clock=clock, builder=builder) as body:
        body.boot()
        for _ in range(n):
            clock.advance(30)
            states = {m["mission_id"]: m["state"] for m in body.tick()["missions"]}
        rows = {k: [e.payload for e in body.journal.replay(k)]
                for k in ("genesis.built", "genesis.verified", "genesis.build_started", "deficit.opened",
                          "capability.registered")}
        achieved = {e.payload["mission_id"] for e in body.journal.replay("mission.achieved")}
    return builder, rows, achieved, states


def _two(tmp_path, first, second, *, contract=CONTRACT, later=CONTRACT):
    """One mission whose two builds fail, then another that needs the same function."""
    home, key, body_id, data = make_body(tmp_path)
    clock = Clock()
    drop(home, signed(key, body_id, "MISSION", _spec(data, "m:first", contract=contract)))
    _, rows, achieved, _ = _ticks(home, clock, *first)
    assert len(rows["genesis.built"]) == len(first) and not achieved
    drop(home, signed(key, body_id, "MISSION", _spec(data, "m:second", contract=later)))
    return _ticks(home, clock, *second)


def test_the_first_paid_call_of_another_mission_already_knows_what_failed(tmp_path):
    builder, rows, achieved, _ = _two(tmp_path, [WRONG, OVERFIT], [GOOD])
    told = builder.calls[0]["feedback"]
    assert len(builder.calls) == 1 and "m:second" in achieved          # paid once; before, told nothing
    assert any("expected 1 but got 2" in line for line in told)        # WRONG on this mission's public example
    assert any("hidden acceptance cases" in line for line in told)     # OVERFIT passes those, fails the hidden ones
    assert not any(v["input_text"] and v["input_text"] in line for v in CONTRACT["held_out"] for line in told)


def test_a_build_rejected_by_a_wrong_contract_serves_the_corrected_one_for_nothing(tmp_path):
    mistaken = dict(CONTRACT, held_out=[*CONTRACT["held_out"], {"input_text": "- [ ] z", "expected": 9}])
    builder, rows, achieved, _ = _two(tmp_path, [GOOD, WRONG], [], contract=mistaken)
    assert builder.calls == [] and "m:second" in achieved
    second = next(d["deficit_id"] for d in rows["deficit.opened"] if d["mission_id"] == "m:second")
    assert not [b for b in rows["genesis.build_started"] if b["deficit_id"] == second]
    manifest = rows["capability.registered"][-1]["manifest"]
    assert manifest["provenance"]["cost_usd"] == 0.0 and manifest["provenance"]["deficit_id"] == second
    assert manifest["provenance"]["verification"]["reused_from"] == rows["genesis.built"][0]["deficit_id"]


def test_another_missions_examples_are_not_repeated_to_the_builder(tmp_path):
    private = dict(CONTRACT, examples=[{"input_text": "- [ ] client Acme owes 40", "expected": 1}])
    builder, *_ = _two(tmp_path, [WRONG, OVERFIT], [GOOD], contract=private)
    assert builder.calls[0]["feedback"] and "Acme" not in json.dumps(builder.calls[0])


def test_a_restart_between_two_attempts_keeps_what_the_first_one_taught(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    clock = Clock()
    drop(home, signed(key, body_id, "MISSION", _spec(data, "m:first")))

    class Dies(builders.StaticBuilder):
        max_budget_usd = 0.2            # what the interrupted call keeps reserved

        def build(self, request, feedback=None):
            if self.calls:
                raise KeyboardInterrupt
            return super().build(request, feedback)

    body = Body(home, clock=clock, builder=Dies(WRONG, identity="static-test")).open()
    body.boot()
    with pytest.raises(KeyboardInterrupt):
        body.tick()
    body.close()
    builder, rows, achieved, _ = _ticks(home, clock, GOOD)
    assert any("expected 1 but got 2" in line for line in builder.calls[0]["feedback"]) and "m:first" in achieved


def test_a_screened_out_source_teaches_its_rule_and_is_never_run(tmp_path):
    builder, rows, achieved, _ = _two(tmp_path, [ESCAPE, WRONG], [GOOD])
    assert "import of 'os' is not allowed" in builder.calls[0]["feedback"] and "m:second" in achieved


def test_only_the_newest_rejected_builds_are_run_and_a_registered_one_never_is(tmp_path, monkeypatch):
    home, key, body_id, data = make_body(tmp_path)
    with Body(home, clock=Clock()) as body:
        body.boot()
        genesis, journal = body.engine.genesis, body.journal
        for i in range(EARLIER_BUILDS + 2):
            source = GOOD + f"# {i}\n"
            address, _ = genesis.objects.put(source.encode())
            digest, did = address.removeprefix("sha256:"), f"deficit-{i}"
            journal.record("deficit.opened", {"deficit_id": did, "mission_id": f"m:{i}", "function": FUNCTION})
            journal.record("genesis.built", {"deficit_id": did, "source_sha256": digest, "builder": "static-test"})
            journal.record("genesis.verified", {"deficit_id": did, "capability_id": f"built:{digest}",
                                                "passed": False, "report": {}})
        ran = []
        monkeypatch.setattr(builders, "verify", lambda path, vectors, **_: (ran.append(path) or False, {}))
        assert genesis._earlier_builds(FUNCTION, "deficit-new", CONTRACT, [])[0] is None
        assert len(ran) == EARLIER_BUILDS and ran[0].stem == digest            # newest first
        journal.record("capability.registered", {"manifest": {"provenance": {"source_sha256": digest}}})
        ran.clear()
        genesis._earlier_builds(FUNCTION, "deficit-new", CONTRACT, [])
        assert digest not in {p.stem for p in ran}
        ran.clear()
        assert genesis._earlier_builds("other.function", "deficit-new", CONTRACT, []) == (None, []) and not ran


def test_a_kept_breaking_input_still_binds_and_is_not_shown(tmp_path):
    home, key, body_id, data = make_body(tmp_path)
    with Body(home, clock=Clock()) as body:
        body.boot()
        genesis, journal = body.engine.genesis, body.journal
        address, _ = genesis.objects.put(STRICT.encode())
        digest = address.removeprefix("sha256:")
        journal.record("deficit.opened", {"deficit_id": "d", "mission_id": "m:x", "function": FUNCTION})
        journal.record("genesis.built", {"deficit_id": "d", "source_sha256": digest, "builder": "static-test"})
        journal.record("genesis.verified", {"deficit_id": "d", "capability_id": f"built:{digest}", "passed": False,
                                            "report": {}})
        kept = [{"input": "sha256:0", "capability_id": "c", "incident": "i", "text": "secret boom", "data": b""}]
        assert genesis._earlier_builds(FUNCTION, "new", CONTRACT, [])[0]["reused_from"] == "d"
        reused, lessons = genesis._earlier_builds(FUNCTION, "new", CONTRACT, kept)
        assert reused is None and "raised on real input (ValueError)" in lessons[0] and "secret" not in lessons[0]
        assert genesis._earlier_builds(FUNCTION, "d", CONTRACT, []) == (None, [])     # this deficit's verdict stands
