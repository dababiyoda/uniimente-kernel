#!/usr/bin/env python3
"""Search the zero-deletion Mechanism Alchemy Catalog before designing or writing new code."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from greg.alchemy_catalog import DEFAULT_CATALOG_PATH as CATALOG, search_catalog  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="*", help="Keywords to search across archived mechanisms and PRs")
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    q = " ".join(args.query).strip()
    results = search_catalog(args.catalog, q, limit=args.limit)
    if args.json:
        print(json.dumps(results, indent=2))
        return 0
    if not results:
        print(f"No matches in {args.catalog.name} for '{q}'.")
        return 0
    for r in results:
        print(f"- {r.get('id')} | {r.get('repo')}#{r.get('pr_number')} [{r.get('disposition')}] {r.get('title')}")
        if r.get("archive_tag"):
            print(f"    tag={r['archive_tag']} sha={str(r.get('commit_sha',''))[:12]} tags={r.get('recombination_tags', [])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
