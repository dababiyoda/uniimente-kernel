"""Integrity must not become fragility: normal, restricted, recovery and hard containment in a real body.

The tree under test is a copy of this checkout's protected files with a per-test founder key enrolled, so every
verdict is ``governance.integrity``'s own. The external capability is a test double that contacts nobody.
"""
import json
from pathlib import Path
import shutil

import pytest

from governance import integrity
from greg import containment, kill_conditions
from greg.asks import surface
from greg.body import status
from tests.integration.test_greg_informed_authorization import World, contact, rejected
from tests.greg_fixtures import drop, mission, note_check, signed, workspace, write_strategy

GATE = "policy/consequence_gate.py"
LAW = "constitution/sovereignty.ucl"
_READ = containment.read
pytestmark = pytest.mark.live_integrity


class Tree:
    """The protected files, as authorized: each baseline is the copied file's own digest."""

    def __init__(self, root: Path):
        self.root, source = root, Path(integrity.KERNEL_ROOT)
        manifest = json.loads((source / integrity.MANIFEST).read_text())
        paths = {a["path"] for a in manifest["artifacts"]} | set(integrity.RECORD_FILES)
        for tree, suffixes in integrity.WATCHED_TREES.items():
            paths |= {f"{tree}/{p.name}" for p in (source / tree).iterdir() if p.name.endswith(suffixes)}
        for relative in paths:
            (root / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(source / relative, root / relative)
        for artifact in [a for a in manifest["artifacts"] if "baseline_sha256" in a]:
            artifact["baseline_sha256"] = integrity._sha256_of(str(root), artifact["path"])
        (root / integrity.MANIFEST).write_text(json.dumps(manifest))
        self.original = {p: (root / p).read_bytes() for p in paths}

    def tamper(self, relative):
        with (self.root / relative).open("a") as f:
            f.write("\n// changed by nobody the founder knows\n")

    def put_back(self, relative):
        (self.root / relative).write_bytes(self.original[relative])


@pytest.fixture
def tree(tmp_path, monkeypatch):
    t = Tree(tmp_path / "tree")
    marks = containment.fingerprint
    monkeypatch.setattr(containment, "read", lambda root=None: _READ(str(t.root)))
    monkeypatch.setattr(containment, "fingerprint", lambda root=None: marks(str(t.root)))
    assert containment.read().severity == containment.NORMAL
    return t


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def add_note_mission(world):
    note = workspace(world.home, "m:note") / "note.txt"
    world.sign("MISSION", mission("m:note", checks=[note_check("n", note, "kept")], capabilities=["fs.read", "fs.write"],
                                  strategies=[write_strategy("write", "note.txt", "kept", ["n"])]))
    return note


def asked(body):
    return [r for r in body.engine.book.open_requests() if r["kind"] == containment.CONTAINMENT_ASK]


def restore(world, episode, key=None, **kw):
    drop(world.home, signed(key or world.key, world.body_id, "BODY_RESUME", {"restore": episode}, now=world.clock(), **kw))


def test_a_changed_gate_disables_external_acts_and_leaves_safe_work_running(world, tree):
    note = add_note_mission(world)
    tree.tamper(GATE)
    body = world.open(contact("A draft is queued.", "reversible"))
    try:
        world.tick(body, 5)
        assert body.integrity_mode().mode == containment.RESTRICTED
        assert not world.sent and note.read_text() == "kept"             # reversible work still finishes
        assert body.engine.book.missions["m:note"].status == "ACHIEVED"
        m = body.engine.book.missions["m:send-once"]
        assert m.blocker["type"] == "containment" and not m.failed       # it waits; its strategy did not fail
        [ask] = asked(body)
        assert GATE in ask["why_now"] and surface(ask)["answerable"] is False

        tree.put_back(GATE)
        world.tick(body, 3)
        assert not world.sent                                            # right again is not restored
        restore(world, ask["evidence"]["episode"])
        world.tick(body, 4)
        assert not asked(body) and not world.sent                        # restored, and that approved no act:
        world.accept(world.ask(body))                                    # only its builder calls it reversible
        world.tick(body, 4)
        assert len(world.sent) == 1
        assert body.integrity_mode().mode == containment.NORMAL
    finally:
        body.close()


def test_a_changed_constitution_stops_everything_then_allows_inspection_until_the_founder_restores(world, tree):
    note = add_note_mission(world)
    tree.tamper(LAW)
    body = world.open(contact("A draft is queued.", "reversible"))
    try:
        out = body.tick()
        assert out["contained"]["mode"] == containment.HARD and out["contained"]["ladder"] == "quarantined"
        world.tick(body, 3)
        assert not world.sent and not note.exists()
        assert not body.ledger.by_type("grant_dispatch") and body.ledger.verify_chain()[0]
        assert status(world.home)["security"]["integrity"]["mode"] == containment.HARD      # still inspectable
        [ask] = asked(body)

        tree.put_back(LAW)
        world.tick(body, 4)
        assert body.integrity_mode().mode == containment.RECOVERY
        assert not world.sent and not note.exists()                      # observation only
        restore(world, ask["evidence"]["episode"])
        world.tick(body, 5)
        assert note.read_text() == "kept" and not world.sent             # restored, and that approved no act
        world.accept(world.ask(body))
        world.tick(body, 4)
        assert len(world.sent) == 1
        # The constitution's self-authorization watch finds nothing in the restoration, the acceptance or the act. Its
        # one finding is this test's own shortcut: ``World.open`` attaches the test double without recording it.
        assert [f["why"] for f in kill_conditions.evaluate(body.journal)["findings"]] == [
            "test.contact served it with no capability.registered before the receipt"]
    finally:
        body.close()


def test_a_restoration_is_not_a_way_around_the_integrity_check(world, tree, tmp_path):
    from greg.founder import generate_founder_key, load_founder_key
    tree.tamper(GATE)
    body = world.open(contact("A draft is queued.", "reversible"))
    try:
        world.tick(body, 2)
        episode = asked(body)[0]["evidence"]["episode"]
        restore(world, episode)                                          # the bytes are still unauthorized
        world.sign("BODY_RESUME", {})                                    # an ordinary resume restores nothing
        world.sign("DECISION", {"request_id": asked(body)[0]["request_id"], "answer": "approve"})
        world.tick(body, 2)
        assert "still not what you authorized" in " ".join(rejected(body))
        tree.put_back(GATE)
        restore(world, "0" * 16)                                         # another episode
        generate_founder_key(tmp_path / "other.pem", None)
        restore(world, episode, key=load_founder_key(tmp_path / "other.pem", None))   # somebody else's key
        world.tick(body, 3)
        assert not world.sent and body.integrity_mode().mode == containment.RESTRICTED
    finally:
        body.close()


def test_only_the_founder_key_restores_not_a_device_or_an_agent(world, tree):
    tree.tamper(GATE)
    body = world.open()
    try:
        world.tick(body)
        episode = asked(body)[0]["evidence"]["episode"]
        tree.put_back(GATE)
        for principal in ("device:phone", "agent", "greg"):
            with pytest.raises(ValueError, match="only the founder key"):
                containment.restore(body.journal, containment.read(), episode, principal=principal,
                                    command_digest="sha256:x", at=iso_now(world))
    finally:
        body.close()


def iso_now(world):
    return world.clock().isoformat()


def test_a_change_made_between_ticks_is_seen_before_the_next_external_act(world, tree):
    """The act reads the files itself: an approval already given does not carry over a later change."""
    body = world.open()
    try:
        world.tick(body)
        world.accept(world.ask(body))
        body.ingest_inbox()
        tree.tamper(GATE)
        m = body.engine.book.missions["m:send-once"]
        manifest = body.registry.manifests["test.contact"]
        out = body.office.act(
            mission_id=m.mission_id, cone=m.cone, command_digest=m.command_digest, manifest=manifest,
            adapter=body.registry.adapters["test.contact"], ctx=body.engine._context(m, manifest), params={"to": "reader"},
            target="test-contact:reader", cost_usd=0.0, expected_outcome="x", evidence_refs=["sha256:" + "a" * 64],
            attempt=0, spent_usd=0.0, approved_scopes=m.approved_scopes)
        assert out.status == "REFUSED" and "integrity" in out.reasons[0] and not world.sent
    finally:
        body.close()


def test_an_episode_survives_a_restart_and_keeps_its_worst_severity(world, tree):
    tree.tamper(LAW)
    body = world.open()
    world.tick(body)
    body.close()
    tree.put_back(LAW)
    tree.tamper(GATE)
    body = world.open()
    try:
        world.tick(body)
        assert body.integrity_mode().mode == containment.RECOVERY        # a lesser finding does not lift a hard one
        assert len(asked(body)) == 1
    finally:
        body.close()


@pytest.mark.parametrize("damage,mode", [
    (lambda t: (t.root / GATE).unlink(), containment.HARD),
    (lambda t: (t.root / integrity.MANIFEST).write_text("{"), containment.HARD),
    (lambda t: (t.root / integrity.AUTHORIZATIONS).unlink(), containment.HARD),
    (lambda t: (t.root / "constitution" / "exception.ucl").write_text("x"), containment.HARD),
    (lambda t: t.tamper("identity/agent-registry.yaml"), containment.RESTRICTED),
    (lambda t: [t.tamper(GATE), t.tamper(LAW)], containment.HARD)])
def test_what_cannot_be_judged_is_contained_hard(tree, damage, mode):
    damage(tree)
    assert containment.read().severity == mode


def test_a_founder_signature_over_the_new_bytes_is_the_other_way_back(tree, tmp_path):
    from greg.founder import generate_founder_key, load_founder_key
    generate_founder_key(tmp_path / "f.pem", None)
    key = load_founder_key(tmp_path / "f.pem", None)
    public = integrity.public_hex_of(key)
    keys = json.loads((tree.root / integrity.FOUNDER_KEYS).read_text())
    keys["genesis"] = [{"public_key": public, "label": "test"}]
    tree.tamper(GATE)
    assert containment.read().severity == containment.RESTRICTED
    (tree.root / integrity.FOUNDER_KEYS).write_text(json.dumps(keys))
    body = integrity.authorization_body(str(tree.root), GATE, integrity._sha256_of(str(tree.root), GATE), "reviewed")
    record = json.loads((tree.root / integrity.AUTHORIZATIONS).read_text())
    record["authorizations"] = [integrity.sign_envelope(key, "INTEGRITY_AUTHORIZE", body)]
    (tree.root / integrity.AUTHORIZATIONS).write_text(json.dumps(record))
    assert containment.read().severity == containment.NORMAL


def test_no_setting_turns_containment_off():
    """The module reads nothing but the protected files and the ledger."""
    import ast
    names = {n.attr if isinstance(n, ast.Attribute) else n.id for n in ast.walk(ast.parse(
        Path(containment.__file__).read_text())) if isinstance(n, (ast.Attribute, ast.Name))}
    assert not names & {"environ", "getenv", "config", "argv"}
