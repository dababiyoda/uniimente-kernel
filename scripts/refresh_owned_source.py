"""Refresh foundry/owned-source.json deliberately: the git-tracked files the packaging build owns.

The inventory is the confined Foundry worker's read allowance and the packaging build's file list, so it
must equal what the committed tree contains (CI scans a checkout): tracked files only, never local
scratch. Run after staging new owned runtime sources; review the diff like any other permission change.

    python scripts/refresh_owned_source.py            # rewrite the inventory
    python scripts/refresh_owned_source.py --check    # change nothing; exit 1 when a staged source is unregistered

``--check`` takes about a second: run it before committing, instead of learning it from the full suite.
"""
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))      # runs from any directory, without PYTHONPATH

from foundry.systems import build

ROOT = build.ROOT
INVENTORY = ROOT / "foundry" / "owned-source.json"


def main(argv=()) -> int:
    tracked = set(subprocess.check_output(["git", "ls-files", "--cached"], cwd=ROOT, text=True).split("\n"))
    files = [p.relative_to(ROOT).as_posix() for p in build._files(ROOT)]
    record = json.loads(INVENTORY.read_text())
    before = set(record["files"])
    record["files"] = sorted(f for f in files if f in tracked)
    after = set(record["files"])
    if "--check" not in argv:
        INVENTORY.write_text(json.dumps(record, indent=2) + "\n")
    print(json.dumps({"added": sorted(after - before), "removed": sorted(before - after)}, indent=1))
    return 1 if "--check" in argv and after != before else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
