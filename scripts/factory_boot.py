#!/usr/bin/env python3
"""10-second boot CLI for any human or AI agent entering UNIIMENTE / GREG.

Usage:
    python3 scripts/factory_boot.py --status
    python3 scripts/factory_boot.py --next-task [--station S1] [--lane core]
    python3 scripts/factory_boot.py --check-locks
    python3 scripts/factory_boot.py --search-alchemy "witness quorum"
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json"
WO_DIR = ROOT / "work_orders"


def _load_orders(wo_dir: Path) -> list[dict]:
    out = []
    if not wo_dir.is_dir():
        return out
    for p in sorted(wo_dir.glob("WO-*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            out.append(data)
    return out


def cmd_status(wo_dir: Path, catalog_path: Path) -> int:
    orders = _load_orders(wo_dir)
    by_station = Counter(str(o.get("station", "?")) for o in orders)
    by_lane = Counter(str(o.get("lane", "?")) for o in orders)
    cat_count = 0
    if catalog_path.is_file():
        cat = json.loads(catalog_path.read_text(encoding="utf-8"))
        cat_count = len(cat.get("entries", []))

    print("=== UNIIMENTE / GREG — 6-STATION FACTORY STATUS ===")
    print("Canonical alignment: docs/FOUNDER_CANONICAL_ALIGNMENT.md (Dec 24, 2026)")
    print("SOP:                 docs/collaboration/PRODUCTION_LINE_SOP.md")
    print("Private context:     dababiyoda/uniimente-context (if authorized)")
    print(f"Alchemy catalog:     {cat_count} indexed lineages/mechanisms")
    print(f"Work orders:         {len(orders)} total | stations={dict(sorted(by_station.items()))} | lanes={dict(sorted(by_lane.items()))}")
    print("\n--- Active S2 File Locks ---")
    locks = [o for o in orders if o.get("station") == "S2"]
    if not locks:
        print("  (none)")
    for o in locks:
        print(f"  {o['id']} [{o['repo']}] owner={o.get('author_session') or 'UNASSIGNED'} paths={o.get('owned_paths', [])}")
    print("\n--- Ready Next Tasks (Top 10 non-DONE) ---")
    for o in [x for x in orders if x.get("station") != "DONE"][:10]:
        print(f"  {o['id']} | {o['station']} | {o['lane']:7} | {o['repo']} | {o['title']}")
    print("\nRules: Search alchemy before coding. Zero deletion. Never mix personal offline ventures.")
    return 0


def cmd_next_task(wo_dir: Path, station: str | None, lane: str | None) -> int:
    orders = _load_orders(wo_dir)
    for o in orders:
        if o.get("station") == "DONE":
            continue
        if station and o.get("station") != station:
            continue
        if lane and o.get("lane") != lane:
            continue
        if station == "S2" and str(o.get("author_session") or "").strip():
            continue
        print(json.dumps(o, indent=2))
        return 0
    print(f"No matching Work Order found (station={station}, lane={lane})")
    return 1


def cmd_search_alchemy(catalog_path: Path, query: str) -> int:
    if not catalog_path.is_file():
        print("Catalog missing:", catalog_path)
        return 1
    cat = json.loads(catalog_path.read_text(encoding="utf-8"))
    q = query.lower().split()
    hits = []
    for entry in cat.get("entries", []):
        blob = json.dumps(entry).lower()
        score = sum(1 for tok in q if tok in blob)
        if score > 0:
            hits.append((score, entry))
    hits.sort(key=lambda x: (-x[0], str(x[1].get("id", ""))))
    if not hits:
        print(f"No Alchemy entries matched '{query}'. Proceed to check upstream OSS & supply-chain forks before building.")
        return 0
    for score, e in hits[:15]:
        print(f"[{score}] {e.get('id')} | {e.get('repo')}#{e.get('pr_number')} | {e.get('disposition')} | {e.get('title')}")
        if e.get("archive_tag"):
            print(f"    tag: {e['archive_tag']} | sha: {e.get('commit_sha', '')[:12]}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wo-dir", type=Path, default=WO_DIR)
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--next-task", action="store_true")
    parser.add_argument("--station", type=str, default=None)
    parser.add_argument("--lane", type=str, default=None)
    parser.add_argument("--check-locks", action="store_true")
    parser.add_argument("--search-alchemy", type=str, default=None)
    args = parser.parse_args(argv)

    if args.check_locks:
        sys.path.insert(0, str(ROOT / "scripts/ci"))
        import check_work_order_locks
        return check_work_order_locks.main(["--dir", str(args.wo_dir), "--verify-all"])
    if args.search_alchemy:
        return cmd_search_alchemy(args.catalog, args.search_alchemy)
    if args.next_task:
        return cmd_next_task(args.wo_dir, args.station, args.lane)
    return cmd_status(args.wo_dir, args.catalog)


if __name__ == "__main__":
    sys.exit(main())
