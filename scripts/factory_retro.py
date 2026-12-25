#!/usr/bin/env python3
"""Recursive self-improvement retrospective analyzer for the 6-Station Factory.

Reads docs/factory/throughput_log.jsonl and emits bottleneck metrics plus concrete
S1 improvement Work Order proposals whenever thresholds regress.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LOG = ROOT / "docs/factory/throughput_log.jsonl"


def analyze_log(log_path: Path) -> dict:
    records = []
    if log_path.is_file():
        for line in log_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                records.append(json.loads(line))
    if not records:
        return {"count": 0, "proposals": [], "summary": "No throughput records yet."}

    ci_mins = [float(r.get("ci_minutes", 0.0)) for r in records]
    lead_hrs = [float(r.get("lead_hours", 0.0)) for r in records]
    collisions = sum(int(r.get("lock_collisions", 0)) for r in records)
    redteam_catches = sum(int(r.get("red_team_catches", 0)) for r in records)
    avg_ci = sum(ci_mins) / len(ci_mins)
    avg_lead = sum(lead_hrs) / len(lead_hrs)

    proposals = []
    if avg_ci > 5.0:
        proposals.append({
            "station": "S1",
            "lane": "factory",
            "title": "Reduce Tier 1 Fast PR CI below 5-minute ceiling",
            "evidence": f"average ci_minutes={avg_ci:.2f} across {len(records)} records",
        })
    if collisions > 0:
        proposals.append({
            "station": "S1",
            "lane": "factory",
            "title": "Split high-contention module to eliminate S2 file-lock collisions",
            "evidence": f"lock_collisions={collisions} across {len(records)} records",
        })
    if avg_lead > 48.0:
        proposals.append({
            "station": "S1",
            "lane": "factory",
            "title": "Break oversized Work Orders into smaller parallel slices (<48h lead time)",
            "evidence": f"average lead_hours={avg_lead:.2f} across {len(records)} records",
        })

    return {
        "count": len(records),
        "avg_ci_minutes": round(avg_ci, 2),
        "avg_lead_hours": round(avg_lead, 2),
        "total_lock_collisions": collisions,
        "total_red_team_catches": redteam_catches,
        "proposals": proposals,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, default=DEFAULT_LOG)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = analyze_log(args.log)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"Factory retro: {report['count']} records | avg_ci={report.get('avg_ci_minutes', 0)}m | "
              f"avg_lead={report.get('avg_lead_hours', 0)}h | collisions={report.get('total_lock_collisions', 0)} | "
              f"red_team_catches={report.get('total_red_team_catches', 0)}")
        for p in report["proposals"]:
            print(f"  PROPOSAL [{p['station']}/{p['lane']}]: {p['title']} ({p['evidence']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
