#!/usr/bin/env python3
"""Validate Work Order YAML contracts and enforce collision-free S2 file locks."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = (
    "id",
    "title",
    "milestone",
    "lane",
    "station",
    "repo",
    "base_ref",
    "branch",
    "owned_paths",
    "alchemy_checked",
    "authority_tier",
    "author_session",
    "red_team_session",
    "verifier_session",
    "product_delta",
    "acceptance_commands",
    "updated_utc",
    "expires_utc",
)
VALID_LANES = {"core", "organs", "tools", "mind", "app", "factory"}
VALID_STATIONS = {"S1", "S2", "S3", "S4", "S5", "S6", "DONE"}
VALID_TIERS = {"Lightweight", "Standard", "Constitutional"}


def _norm(path: str) -> str:
    return path.strip().strip("/").replace("\\", "/")


def paths_overlap(a: str, b: str) -> bool:
    """True if two repo-relative paths are equal or one is a directory prefix of the other."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    return na == nb or na.startswith(nb + "/") or nb.startswith(na + "/")


def parse_utc(ts: str) -> datetime | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def load_work_orders(wo_dir: Path) -> list[tuple[Path, dict[str, Any]]]:
    items: list[tuple[Path, dict[str, Any]]] = []
    if not wo_dir.is_dir():
        return items
    for p in sorted(wo_dir.glob("WO-*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{p.name}: expected YAML mapping")
        items.append((p, data))
    return items


def validate_work_orders(
    wo_dir: Path,
    now: datetime | None = None,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) across all Work Order YAML files."""
    now = now or datetime.now(timezone.utc)
    errors: list[str] = []
    warnings: list[str] = []
    seen_ids: dict[str, str] = {}
    active_s2: list[tuple[str, str, list[str]]] = []

    try:
        orders = load_work_orders(wo_dir)
    except Exception as exc:
        return [f"parse error: {exc}"], []

    for path, wo in orders:
        name = path.name
        missing = [k for k in REQUIRED if k not in wo]
        if missing:
            errors.append(f"{name}: missing required fields: {', '.join(missing)}")
            continue
        wid = str(wo["id"])
        if wid in seen_ids:
            errors.append(f"{name}: duplicate id {wid} (also in {seen_ids[wid]})")
        seen_ids[wid] = name

        if wo["lane"] not in VALID_LANES:
            errors.append(f"{name}: invalid lane '{wo['lane']}'")
        if wo["station"] not in VALID_STATIONS:
            errors.append(f"{name}: invalid station '{wo['station']}'")
        if wo["authority_tier"] not in VALID_TIERS:
            errors.append(f"{name}: invalid authority_tier '{wo['authority_tier']}'")
        if not isinstance(wo["owned_paths"], list) or not all(isinstance(x, str) for x in wo["owned_paths"]):
            errors.append(f"{name}: owned_paths must be a list of strings")
            continue
        if not isinstance(wo["alchemy_checked"], list):
            errors.append(f"{name}: alchemy_checked must be a list")
        if wo["station"] == "S2":
            if not wo["owned_paths"]:
                errors.append(f"{name}: active S2 Work Order must declare non-empty owned_paths")
            if not str(wo["author_session"] or "").strip():
                errors.append(f"{name}: active S2 Work Order must declare author_session")
            exp = parse_utc(str(wo["expires_utc"] or ""))
            if exp is None:
                errors.append(f"{name}: active S2 Work Order has invalid expires_utc '{wo['expires_utc']}'")
            elif exp < now:
                warnings.append(f"{name}: S2 lock EXPIRED at {wo['expires_utc']} (branch preserved; eligible for release)")
            else:
                active_s2.append((wid, str(wo["repo"]), wo["owned_paths"]))

    # Pairwise overlap check among live (non-expired) S2 locks per repository
    for i in range(len(active_s2)):
        id_a, repo_a, paths_a = active_s2[i]
        for j in range(i + 1, len(active_s2)):
            id_b, repo_b, paths_b = active_s2[j]
            if repo_a != repo_b:
                continue
            for pa in paths_a:
                for pb in paths_b:
                    if paths_overlap(pa, pb):
                        errors.append(
                            f"LOCK COLLISION in {repo_a}: {id_a} ('{pa}') overlaps {id_b} ('{pb}')"
                        )
    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT / "work_orders")
    parser.add_argument("--verify-all", action="store_true")
    args = parser.parse_args(argv)
    errors, warnings = validate_work_orders(args.dir)
    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    if not errors:
        orders = load_work_orders(args.dir)
        print(f"OK: {len(orders)} work orders validated, 0 active S2 lock collisions ({len(warnings)} warnings)")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
