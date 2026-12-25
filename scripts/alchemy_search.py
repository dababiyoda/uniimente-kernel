#!/usr/bin/env python3
"""Search the zero-deletion Mechanism Alchemy Catalog before designing or writing new code."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json"


def search_catalog(catalog_path: Path, query: str, *, limit: int = 20) -> list[dict]:
    if not catalog_path.is_file():
        return []
    data = json.loads(catalog_path.read_text(encoding="utf-8"))
    tokens = [t.lower() for t in query.split() if t.strip()]
    if not tokens:
        return data.get("entries", [])[:limit]
    scored = []
    for entry in data.get("entries", []):
        blob = json.dumps(entry).lower()
        score = sum(1 for tok in tokens if tok in blob)
        if score > 0:
            scored.append((score, entry))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id", ""))))
    return [e for _, e in scored[:limit]]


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
