"""Backup, restore and restore drill for an institution directory (#46).

    python -m provenance.backup create  STATE_DIR BACKUP_DIR
    python -m provenance.backup restore BACKUP_DIR NEW_STATE_DIR --expected-head HASH
    python -m provenance.backup drill   BACKUP_DIR

A backup is the ledger plus a manifest naming its head. It is safe to take while
the institution runs. Copy BACKUP_DIR to another machine yourself; this module
opens no socket, and a copy on the same disk protects against little.

**A restore can lose a kill.** Restoring a backup taken before `alpha kill`
yields a chain that verifies and is not killed. `restore` therefore requires the
head the operator expects, and prints when the backup was taken. It cannot know
what happened afterwards.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timezone

LEDGER = "ledger.jsonl"
MANIFEST = "backup.json"


class BackupRefused(ValueError):
    """The backup or the target is not fit to use. Nothing was written."""


def _write(path: str, data: bytes) -> None:
    with open(path, "xb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def _verified_head(path: str) -> tuple[str, int]:
    """Verify a ledger file under the constitution it names. Whether that is the
    live constitution is `runtime.boot`'s check, and the drill runs it."""
    from provenance.ledger import EvidenceLedger

    with open(path, encoding="utf-8") as fh:
        anchor = json.loads(fh.readline())["payload"]["constitution_hash"]
    ledger = EvidenceLedger(anchor, path=path, read_only=True)
    try:
        return ledger.head, len(ledger.records)
    finally:
        ledger.close()


def create(state_dir: str, backup_dir: str) -> dict:
    with open(os.path.join(state_dir, LEDGER), "rb") as fh:
        data = fh.read()
    # A writer may be mid-append; the last whole line is the last whole record.
    data = data[:data.rfind(b"\n") + 1]
    if not data:
        raise BackupRefused("the ledger holds no complete record")
    os.makedirs(backup_dir, exist_ok=True)
    if os.listdir(backup_dir):
        raise BackupRefused(f"{backup_dir} is not empty; a backup is never overwritten")
    target = os.path.join(backup_dir, LEDGER)
    _write(target, data)
    try:
        head, records = _verified_head(target)
    except (ValueError, KeyError) as exc:
        os.unlink(target)
        raise BackupRefused(f"the source ledger does not verify: {exc}") from exc
    manifest = {"format": 1, "head": head, "records": records,
                "sha256": hashlib.sha256(data).hexdigest(),
                "taken_at": datetime.now(timezone.utc).isoformat()}
    _write(os.path.join(backup_dir, MANIFEST),
           json.dumps(manifest, indent=2).encode() + b"\n")
    return manifest


def read_manifest(backup_dir: str) -> dict:
    with open(os.path.join(backup_dir, MANIFEST), encoding="utf-8") as fh:
        return json.load(fh)


def restore(backup_dir: str, state_dir: str, *, expected_head: str) -> dict:
    manifest = read_manifest(backup_dir)
    if manifest["head"] != expected_head:
        raise BackupRefused(f"backup head is {manifest['head']}, not {expected_head}")
    if os.path.exists(os.path.join(state_dir, LEDGER)):
        raise BackupRefused(f"{state_dir} already holds a ledger; restore elsewhere")
    source = os.path.join(backup_dir, LEDGER)
    with open(source, "rb") as fh:
        data = fh.read()
    if hashlib.sha256(data).hexdigest() != manifest["sha256"]:
        raise BackupRefused("the backup's bytes do not match its manifest")
    try:
        head, _ = _verified_head(source)
    except (ValueError, KeyError) as exc:
        raise BackupRefused(f"the backup does not verify: {exc}") from exc
    if head != expected_head:
        raise BackupRefused("the backup's chain does not end at its stated head")
    os.makedirs(state_dir, exist_ok=True)
    _write(os.path.join(state_dir, LEDGER), data)
    return manifest


def drill(backup_dir: str) -> dict:
    """Restore into a scratch directory and boot it. The backup is untouched."""
    from runtime import InstitutionalRuntime

    scratch = tempfile.mkdtemp(prefix="uniimente-drill-")
    try:
        state = os.path.join(scratch, "state")
        manifest = restore(backup_dir, state,
                           expected_head=read_manifest(backup_dir)["head"])
        runtime = InstitutionalRuntime.boot(state, expected_head=manifest["head"],
                                            inspect_killed=True)
        try:
            return {"head": manifest["head"], "records": manifest["records"],
                    "taken_at": manifest["taken_at"], "booted": runtime.report.resumed,
                    "events_replayed": runtime.report.events_replayed}
        finally:
            runtime.close()
    finally:
        shutil.rmtree(scratch)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m provenance.backup")
    sub = ap.add_subparsers(dest="command", required=True)
    for name, args in (("create", ("state_dir", "backup_dir")),
                       ("restore", ("backup_dir", "state_dir")),
                       ("drill", ("backup_dir",))):
        p = sub.add_parser(name)
        for arg in args:
            p.add_argument(arg)
        if name == "restore":
            p.add_argument("--expected-head", required=True)
    a = ap.parse_args(argv)
    try:
        out = (create(a.state_dir, a.backup_dir) if a.command == "create" else
               restore(a.backup_dir, a.state_dir, expected_head=a.expected_head)
               if a.command == "restore" else drill(a.backup_dir))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
