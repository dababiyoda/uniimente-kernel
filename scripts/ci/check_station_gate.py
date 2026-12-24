#!/usr/bin/env python3
"""Enforce cross-session independence across the 6-Station Production Line.

Standard and Constitutional Work Orders reaching S4, S5, S6, or DONE must record
distinct, non-empty session identifiers for S2 (author_session), S3
(red_team_session), and S4 (verifier_session). Lightweight maintenance changes
reaching S4, S5, S6, or DONE must record author_session plus at least one distinct
reviewer session (red_team_session or verifier_session).

NOTE: Session IDs are self-declared text strings in Work Order YAML files.
Comparisons apply NFKC normalization, strip Unicode control/format characters
(`Cc`/`Cf`), trim surrounding whitespace, and apply Unicode case-folding
(`.strip().casefold()`), so case, whitespace, width, NFC/NFD, and invisible
character variants collide. This gate records declared independence and catches
accidental or trivial reuse; it does NOT cryptographically prove independent
identity or defeat all Unicode homoglyphs (e.g., Cyrillic `і` U+0456).
"""
from __future__ import annotations

import argparse
from pathlib import Path, PurePosixPath
import sys
from typing import Any

from datetime import datetime, timezone

from check_work_order_locks import (
    ACTIVE_LOCK_STATIONS,
    FOUNDER_ONLY_PATHS,  # noqa: F401 - re-exported shared constant
    ROOT,
    STATION_RANK,
    _norm,
    _norm_repo,  # noqa: F401 - re-exported shared helper
    _norm_session,
    check_founder_only_diff,
    find_covering_work_orders,
    get_changed_file_statuses_from_git,
    get_changed_files_from_git,  # noqa: F401 - re-exported shared helper
    is_work_order_yaml_path,
    load_work_orders,
    matched_founder_only_paths,
    validate_new_work_order_self_cover,
)

REVIEWED_STATIONS = {"S4", "S5", "S6", "DONE"}
INDEPENDENT_TIERS = {"Standard", "Constitutional"}
DIFF_COVERING_STATIONS = ACTIVE_LOCK_STATIONS


def validate_single_work_order(path: Path, wo: dict[str, Any]) -> list[str]:
    """Validate station independence rules for a single Work Order mapping."""
    errors: list[str] = []
    name = path.name
    station = str(wo.get("station", "")).strip()
    tier = str(wo.get("authority_tier", "")).strip()

    author_raw = str(wo.get("author_session") or "").strip()
    red_team_raw = str(wo.get("red_team_session") or "").strip()
    verifier_raw = str(wo.get("verifier_session") or "").strip()

    author = _norm_session(author_raw)
    red_team = _norm_session(red_team_raw)
    verifier = _norm_session(verifier_raw)

    owned = wo.get("owned_paths")
    if tier != "Constitutional" and isinstance(owned, list):
        for op in owned:
            if isinstance(op, str):
                fo_hits = matched_founder_only_paths(op)
                if fo_hits:
                    errors.append(
                        f"{name}: FOUNDER-ONLY PATH REFUSED: '{op}' touches or encloses protected path(s) "
                        f"{fo_hits}; requires authority_tier: Constitutional"
                    )

    if station == "S3" and red_team and author and red_team == author:
        errors.append(
            f"{name}: self-red-team forbidden (author_session == red_team_session == '{author_raw}' / '{red_team_raw}')"
        )

    if station in REVIEWED_STATIONS and tier in INDEPENDENT_TIERS:
        if not author:
            errors.append(f"{name}: {station} requires author_session")
        if not red_team:
            errors.append(f"{name}: {station} ({tier}) requires red_team_session")
        if not verifier:
            errors.append(f"{name}: {station} ({tier}) requires verifier_session")
        if author and red_team and author == red_team:
            errors.append(f"{name}: self-red-team forbidden ('{author_raw}' == '{red_team_raw}')")
        if author and verifier and author == verifier:
            errors.append(
                f"{name}: self-verification forbidden (author_session == verifier_session: '{author_raw}' == '{verifier_raw}')"
            )
        if red_team and verifier and red_team == verifier:
            errors.append(f"{name}: S3 and S4 must be distinct sessions ('{red_team_raw}' == '{verifier_raw}')")
    elif station in REVIEWED_STATIONS and tier == "Lightweight":
        if not author:
            errors.append(f"{name}: {station} (Lightweight) requires author_session")
        if not red_team and not verifier:
            errors.append(
                f"{name}: {station} (Lightweight) requires at least one distinct reviewer session "
                "(red_team_session or verifier_session)"
            )
        if author and red_team and author == red_team:
            errors.append(f"{name}: self-red-team forbidden ('{author_raw}' == '{red_team_raw}')")
        if author and verifier and author == verifier:
            errors.append(
                f"{name}: self-verification forbidden (author_session == verifier_session: '{author_raw}' == '{verifier_raw}')"
            )
    return errors


def validate_station_gates(wo_dir: Path) -> list[str]:
    errors: list[str] = []
    try:
        orders = load_work_orders(wo_dir)
    except Exception as exc:
        return [f"parse error: {exc}"]

    for path, wo in orders:
        errors.extend(validate_single_work_order(path, wo))
    return errors


def validate_diff_station_gates(
    wo_dir: Path,
    changed_files: list[str],
    *,
    branch: str | None = None,
    repo: str | None = None,
    min_station: str | None = None,
    added_files: set[str] | None = None,
) -> list[str]:
    """Validate that every changed file maps to valid Work Order(s) at station >= S2.

    Every covering Work Order must pass session-independence checks. When
    `branch` is provided, covering Work Orders must match that branch. When
    `min_station` is provided, every covering Work Order must satisfy
    STATION_RANK[station] >= STATION_RANK[min_station]. Newly added (`A`)
    schema-valid, non-colliding `work_orders/WO-*.yaml` files are self-covering
    when `added_files` is provided. Founder-only paths require an explicit
    Constitutional Work Order at S5/S6/DONE with 3 distinct normalized sessions.
    """
    errors: list[str] = []
    norm_files = sorted({_norm(f) for f in changed_files if _norm(f)})
    if not norm_files:
        return errors

    if min_station is not None and min_station not in STATION_RANK:
        return [f"invalid --min-station '{min_station}' (expected one of {', '.join(STATION_RANK)})"]

    try:
        orders = load_work_orders(wo_dir)
    except Exception as exc:
        return [f"parse error: {exc}"]

    branch_clean = (branch.strip() or None) if branch is not None else None
    added_norm = {_norm(f) for f in added_files} if added_files is not None else set()
    validated_paths: set[Path] = set()
    min_rank = STATION_RANK[min_station] if min_station is not None else STATION_RANK["S2"]
    now = datetime.now(timezone.utc)

    for rel in norm_files:
        if matched_founder_only_paths(rel):
            errors.extend(
                check_founder_only_diff(orders, rel, branch_clean=branch_clean, repo=repo)
            )
            continue

        if rel in added_norm and is_work_order_yaml_path(rel):
            sc_errs, _, match = validate_new_work_order_self_cover(
                wo_dir, orders, rel, branch_clean=branch_clean, repo=repo, now=now
            )
            errors.extend(sc_errs)
            if match is not None:
                m_path, m_wo = match
                if m_path not in validated_paths:
                    errors.extend(validate_single_work_order(m_path, m_wo))
                    validated_paths.add(m_path)
                m_station = str(m_wo.get("station") or "").strip()
                if m_station in ACTIVE_LOCK_STATIONS and STATION_RANK.get(m_station, 0) < min_rank:
                    errors.append(
                        f"STATION TOO LOW: '{rel}' is covered by {m_wo.get('id', m_path.name)} at station '{m_station}', "
                        f"which is below required minimum '{min_station or 'S2'}'"
                    )
            continue

        covering = find_covering_work_orders(
            orders, rel, allowed_stations=DIFF_COVERING_STATIONS, repo=repo
        )
        if branch_clean is not None:
            covering = [
                (p, wo) for p, wo in covering if str(wo.get("branch") or "").strip() == branch_clean
            ]
        if not covering:
            branch_note = f" on branch '{branch_clean}'" if branch_clean else ""
            errors.append(
                f"UNCOVERED DIFF FILE: '{rel}' has no covering active Work Order (S2..S6){branch_note}"
            )
            continue

        for path, wo in covering:
            if path not in validated_paths:
                errors.extend(validate_single_work_order(path, wo))
                validated_paths.add(path)
            wid = str(wo.get("id") or path.name)
            station = str(wo.get("station") or "").strip()
            rank = STATION_RANK.get(station, 0)
            if rank < min_rank:
                errors.append(
                    f"STATION TOO LOW: '{rel}' is covered by {wid} at station '{station}', "
                    f"which is below required minimum '{min_station or 'S2'}'"
                )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT / "work_orders")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--verify-all", action="store_true")
    parser.add_argument("--base-ref", default=None, help="Compare git diff --name-only <REF>...HEAD against Work Orders")
    parser.add_argument(
        "--changed-files",
        nargs="*",
        default=None,
        help="Explicit repo-relative changed file paths (overrides --base-ref)",
    )
    parser.add_argument("--branch", default=None, help="PR head branch name for covering Work Orders")
    parser.add_argument("--repo", default=None, help="Optional OWNER/REPO filter for Work Orders")
    parser.add_argument(
        "--min-station",
        choices=list(STATION_RANK.keys()),
        default=None,
        help="Require every covering Work Order for changed files to be at or above this station",
    )
    args = parser.parse_args(argv)

    diff_mode = args.base_ref is not None or args.changed_files is not None
    if args.min_station is not None and not diff_mode:
        print("ERROR: --min-station requires --base-ref or --changed-files")
        return 2

    run_verify_all = args.verify_all or not diff_mode
    errors: list[str] = []

    if run_verify_all:
        errors.extend(validate_station_gates(args.dir))

    changed_count: int | None = None
    if diff_mode:
        added_files: set[str] | None = None
        if args.changed_files is not None:
            bad_changed = [
                f for f in args.changed_files
                if not _norm(f) or ".." in PurePosixPath(_norm(f)).parts
            ]
            if bad_changed:
                for f in bad_changed:
                    print(f"ERROR: invalid --changed-files entry: {f!r}")
                return 1
            changed = [_norm(f) for f in args.changed_files]
        else:
            try:
                statuses = get_changed_file_statuses_from_git(args.repo_root, args.base_ref)
            except RuntimeError as exc:
                print(f"ERROR: {exc}")
                return 1
            changed = [path for _, path in statuses]
            added_files = {path for st, path in statuses if st == "A"}
        changed_count = len(changed)
        if not changed:
            print("NOTE: empty diff (0 changed files); diff station gate check satisfied")
        else:
            errors.extend(
                validate_diff_station_gates(
                    args.dir,
                    changed,
                    branch=args.branch,
                    repo=args.repo,
                    min_station=args.min_station,
                    added_files=added_files,
                )
            )

    for e in errors:
        print(f"ERROR: {e}")
    if not errors:
        orders = load_work_orders(args.dir)
        parts = []
        if run_verify_all:
            parts.append(f"{len(orders)} work orders pass station independence gates")
        if changed_count is not None:
            floor = f" >= {args.min_station}" if args.min_station else " >= S2"
            parts.append(f"{changed_count} changed file(s) pass station gate (station{floor})")
        print(f"OK: {'; '.join(parts)}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
