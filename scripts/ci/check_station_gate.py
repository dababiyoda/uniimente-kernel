#!/usr/bin/env python3
"""Enforce cross-session independence across the 6-Station Production Line.

Standard and Constitutional Work Orders reaching S4, S5, or DONE must record distinct,
non-empty session identifiers for S2 (author_session), S3 (red_team_session), and
S4 (verifier_session). Lightweight maintenance changes require at least author_session.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from check_work_order_locks import ROOT, load_work_orders

REVIEWED_STATIONS = {"S4", "S5", "DONE"}
INDEPENDENT_TIERS = {"Standard", "Constitutional"}


def validate_station_gates(wo_dir: Path) -> list[str]:
    errors: list[str] = []
    try:
        orders = load_work_orders(wo_dir)
    except Exception as exc:
        return [f"parse error: {exc}"]

    for path, wo in orders:
        name = path.name
        station = str(wo.get("station", ""))
        tier = str(wo.get("authority_tier", ""))
        author = str(wo.get("author_session") or "").strip()
        red_team = str(wo.get("red_team_session") or "").strip()
        verifier = str(wo.get("verifier_session") or "").strip()

        if station == "S3" and tier in INDEPENDENT_TIERS and red_team and red_team == author:
            errors.append(f"{name}: self-red-team forbidden (author_session == red_team_session == '{author}')")

        if station in REVIEWED_STATIONS and tier in INDEPENDENT_TIERS:
            if not author:
                errors.append(f"{name}: {station} requires author_session")
            if not red_team:
                errors.append(f"{name}: {station} ({tier}) requires red_team_session")
            if not verifier:
                errors.append(f"{name}: {station} ({tier}) requires verifier_session")
            if author and red_team and author == red_team:
                errors.append(f"{name}: self-red-team forbidden ({author})")
            if author and verifier and author == verifier:
                errors.append(f"{name}: self-verification forbidden (author_session == verifier_session == '{author}')")
            if red_team and verifier and red_team == verifier:
                errors.append(f"{name}: S3 and S4 must be distinct sessions ({verifier})")
        elif station in {"S4", "S5", "DONE"} and tier == "Lightweight" and not author:
            errors.append(f"{name}: {station} requires author_session")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT / "work_orders")
    parser.add_argument("--verify-all", action="store_true")
    args = parser.parse_args(argv)
    errors = validate_station_gates(args.dir)
    for e in errors:
        print(f"ERROR: {e}")
    if not errors:
        orders = load_work_orders(args.dir)
        print(f"OK: {len(orders)} work orders pass station independence gates")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
