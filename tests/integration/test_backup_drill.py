"""Backup, restore and drill over a real institution directory (#46)."""
import json
import os

import pytest

from alpha.institution import AlphaInstitution
from capabilities.genome import GenomeRegistry
from loader import ModuleManifest
from provenance.backup import BackupRefused, create, drill, main, read_manifest, restore
from runtime import BootRefused, InstitutionalRuntime


@pytest.fixture
def paths(tmp_path):
    return str(tmp_path / "state"), str(tmp_path / "backup"), str(tmp_path / "restored")


def test_a_backup_restores_and_boots(paths):
    state, backup, restored = paths
    live = InstitutionalRuntime.boot(state)
    live.modules.install(ModuleManifest(
        "mod.x", "1.0", (), (), (), (), (), "mod.x", (), 0.0, 1.0, "read_only", "ok", "stop"),
        operator="op")
    taken = create(state, backup)                 # while `live` holds the lock
    live.ledger.append("event", {"type": "after.backup"})
    result = drill(backup)
    assert result["booted"] and result["head"] == taken["head"]

    restore(backup, restored, expected_head=taken["head"])
    again = InstitutionalRuntime.boot(restored, expected_head=taken["head"])
    assert again.modules.state_of("mod.x") == "INSTALLED"
    assert isinstance(again.genomes, GenomeRegistry)


def test_a_half_written_record_is_left_out(paths):
    state, backup, _ = paths
    InstitutionalRuntime.boot(state).close()
    with open(os.path.join(state, "ledger.jsonl"), "a") as fh:
        fh.write('{"seq": 2, "rec')
    create(state, backup)
    assert drill(backup)["booted"]


def test_damage_a_wrong_head_and_an_occupied_target_are_refused(paths):
    state, backup, restored = paths
    InstitutionalRuntime.boot(state).close()
    head = create(state, backup)["head"]
    with pytest.raises(BackupRefused, match="never overwritten"):
        create(state, backup)
    with pytest.raises(BackupRefused, match="already holds"):
        restore(backup, state, expected_head=head)
    with pytest.raises(BackupRefused, match="not sha256:0"):
        restore(backup, restored, expected_head="sha256:0")
    path = os.path.join(backup, "ledger.jsonl")
    with open(path) as fh:
        text = fh.read()
    with open(path, "w") as fh:
        fh.write(text.replace("runtime.booted", "runtime.b00ted"))
    with pytest.raises(BackupRefused, match="do not match"):
        restore(backup, restored, expected_head=head)
    assert not os.path.exists(restored)
    assert main(["drill", backup]) == 1


def test_a_corrupt_source_is_not_backed_up(paths):
    state, backup, _ = paths
    InstitutionalRuntime.boot(state).close()
    path = os.path.join(state, "ledger.jsonl")
    with open(path) as fh:
        lines = fh.read().splitlines()
    record = json.loads(lines[1])
    record["payload"]["resumed"] = True
    lines[1] = json.dumps(record)
    with open(path, "w") as fh:
        fh.write("\n".join(lines) + "\n")
    with pytest.raises(BackupRefused, match="does not verify"):
        create(state, backup)
    assert os.listdir(backup) == []


def test_a_kill_survives_backup_and_restore(paths):
    state, backup, restored = paths
    with AlphaInstitution(state) as inst:
        inst.kill(by="op", reason="stop")
    create(state, backup)
    drill(backup)                                  # inspects; does not resume
    restore(backup, restored, expected_head=read_manifest(backup)["head"])
    with pytest.raises(BootRefused, match="was killed"):
        InstitutionalRuntime.boot(restored)
