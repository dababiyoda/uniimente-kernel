from __future__ import annotations

import argparse
import json
import os
import sys

from observability import logs, prometheus, traces


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m observability")
    ap.add_argument("state_dir")
    ap.add_argument("view", nargs="?", default="metrics", choices=["metrics", "traces", "logs"])
    args = ap.parse_args(argv)
    path = os.path.join(args.state_dir, "ledger.jsonl")
    from provenance.ledger import EvidenceLedger
    try:
        with open(path, encoding="utf-8") as fh:
            anchor = json.loads(fh.readline())["payload"]["constitution_hash"]
        ledger = EvidenceLedger(anchor, path=path, read_only=True)
    except (OSError, ValueError, KeyError) as exc:
        print(f"cannot read {path}: {exc}", file=sys.stderr)
        return 1
    if args.view == "metrics":
        print(prometheus(ledger), end="")
    else:
        for row in (traces if args.view == "traces" else logs)(ledger):
            print(json.dumps(row))
    return 0


if __name__ == "__main__":
    sys.exit(main())
