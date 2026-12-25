#!/usr/bin/env python3
"""Enforce cross-session independence across the 6-Station Production Line.

Standard and Constitutional Work Orders reaching S4, S5, S6, or DONE must record
distinct, non-empty session identifiers for S2 (author_session), S3
(red_team_session), and S4 (verifier_session). Lightweight maintenance changes
reaching S4, S5, S6, or DONE must record author_session plus at least one distinct
reviewer session (red_team_session or verifier_session).

NOTE: Session IDs are self-declared text strings in Work Order YAML files.
Strict printable ASCII canonical allowlists reject non-ASCII, whitespace,
control/format (`Cc`/`Cf`), combining/variation-selector (`Mn`), and known
invisible filler code points outright; collision comparisons additionally apply
NFKC normalization, strip `Cc`/`Cf`/`Mn`/`Zs` and invisible filler code points
(incl. `U+034F`, `U+115F`, `U+1160`, `U+17B4`, `U+17B5`, `U+180B`–`U+180F`,
`U+2800`, `U+3164`, `U+FE00`–`U+FE0F`, `U+FFA0`, `U+E0100`–`U+E01EF`), trim,
and Unicode case-fold. This gate records declared independence and catches
accidental or trivial reuse; it does NOT cryptographically prove independent
identity (two distinct ASCII strings can still be declared by one operator).
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

from datetime import datetime, timezone

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.append(_SCRIPT_DIR)

from check_work_order_locks import (
    ACTIVE_LOCK_STATIONS,
    FOUNDER_ONLY_PATHS,  # noqa: F401 - re-exported shared constant
    ROOT,
    STATION_RANK,
    _inspect_diff_path_security,
    _norm,  # noqa: F401 - re-exported shared helper
    _norm_repo,  # noqa: F401 - re-exported shared helper
    _norm_session,
    _s2_lock_expiry_issue,
    check_base_work_order_protection,
    check_duplicate_work_order_ids,
    check_founder_only_diff,
    collect_work_order_founder_paths,
    find_covering_work_orders,
    founder_authorized_paths,
    get_changed_file_statuses_raw_from_git,
    get_changed_file_statuses_from_git,  # noqa: F401 - re-exported shared helper
    get_changed_files_from_git,  # noqa: F401 - re-exported shared helper
    is_canonical_work_order_yaml_path,
    is_invalid_repo_path,
    is_own_release,
    is_valid_repo_slug,
    is_work_order_yaml_path,
    load_work_orders,
    load_work_orders_from_git_ref,
    validate_new_work_order_self_cover,
    validate_wo_schema,
)

REVIEWED_STATIONS = {"S4", "S5", "S6", "DONE"}
INDEPENDENT_TIERS = {"Standard", "Constitutional"}
DIFF_COVERING_STATIONS = ACTIVE_LOCK_STATIONS
PLACEHOLDER_SESSIONS = frozenset({
    "none", "tbd", "n/a", "na", "unknown", "pending", "-", "todo", "null", "self",
})


def validate_single_work_order(
    path: Path,
    wo: dict[str, Any],
    *,
    repo_root: Path | None = None,
    founder_authorized: set[str] | None = None,
) -> list[str]:
    """Validate schema, path-boundary rules, and station independence for a single Work Order mapping."""
    errors: list[str] = []
    name = path.name
    errors.extend(validate_wo_schema(name, wo, repo_root=repo_root, founder_authorized=founder_authorized))

    station_raw = wo.get("station")
    tier_raw = wo.get("authority_tier")
    station = station_raw if isinstance(station_raw, str) else ""
    tier = tier_raw if isinstance(tier_raw, str) else ""

    author_raw = wo.get("author_session")
    red_team_raw = wo.get("red_team_session")
    verifier_raw = wo.get("verifier_session")

    author_disp = (author_raw.strip() if isinstance(author_raw, str) else str(author_raw or ""))
    red_team_disp = (red_team_raw.strip() if isinstance(red_team_raw, str) else str(red_team_raw or ""))
    verifier_disp = (verifier_raw.strip() if isinstance(verifier_raw, str) else str(verifier_raw or ""))

    author = _norm_session(author_raw)
    red_team = _norm_session(red_team_raw)
    verifier = _norm_session(verifier_raw)

    for label, norm_val, disp_val in (
        ("author_session", author, author_disp),
        ("red_team_session", red_team, red_team_disp),
        ("verifier_session", verifier, verifier_disp),
    ):
        if norm_val and norm_val in PLACEHOLDER_SESSIONS:
            errors.append(
                f"{name}: placeholder {label} '{disp_val}' refused (must be a real distinct session identifier)"
            )

    if author in PLACEHOLDER_SESSIONS:
        author = ""
    if red_team in PLACEHOLDER_SESSIONS:
        red_team = ""
    if verifier in PLACEHOLDER_SESSIONS:
        verifier = ""

    if station == "S3" and red_team and author and red_team == author:
        errors.append(
            f"{name}: self-red-team forbidden (author_session == red_team_session == '{author_disp}' / '{red_team_disp}')"
        )

    if station in REVIEWED_STATIONS and tier in INDEPENDENT_TIERS:
        if not author:
            errors.append(f"{name}: {station} requires author_session")
        if not red_team:
            errors.append(f"{name}: {station} ({tier}) requires red_team_session")
        if not verifier:
            errors.append(f"{name}: {station} ({tier}) requires verifier_session")
        if author and red_team and author == red_team:
            errors.append(f"{name}: self-red-team forbidden ('{author_disp}' == '{red_team_disp}')")
        if author and verifier and author == verifier:
            errors.append(
                f"{name}: self-verification forbidden (author_session == verifier_session: '{author_disp}' == '{verifier_disp}')"
            )
        if red_team and verifier and red_team == verifier:
            errors.append(f"{name}: S3 and S4 must be distinct sessions ('{red_team_disp}' == '{verifier_disp}')")
    elif station in REVIEWED_STATIONS and tier == "Lightweight":
        if not author:
            errors.append(f"{name}: {station} (Lightweight) requires author_session")
        if not red_team and not verifier:
            errors.append(
                f"{name}: {station} (Lightweight) requires at least one distinct reviewer session "
                "(red_team_session or verifier_session)"
            )
        if author and red_team and author == red_team:
            errors.append(f"{name}: self-red-team forbidden ('{author_disp}' == '{red_team_disp}')")
        if author and verifier and author == verifier:
            errors.append(
                f"{name}: self-verification forbidden (author_session == verifier_session: '{author_disp}' == '{verifier_disp}')"
            )
    elif station in REVIEWED_STATIONS:
        # Invalid authority_tier is already reported by validate_wo_schema; never skip reviewer checks silently.
        errors.append(
            f"{name}: {station} cannot skip review checks due to invalid authority_tier {tier_raw!r}"
        )
    return errors


def validate_station_gates(wo_dir: Path, *, repo_root: Path | None = None, founder_authorized: set[str] | None = None) -> list[str]:
    effective_root = repo_root if repo_root is not None else (wo_dir.parent if wo_dir.name == "work_orders" else None)
    errors: list[str] = []
    try:
        orders = load_work_orders(wo_dir, repo_root=effective_root)
    except Exception as exc:
        return [f"parse error: {exc}"]

    errors.extend(check_duplicate_work_order_ids(orders))
    for path, wo in orders:
        errors.extend(validate_single_work_order(path, wo, repo_root=effective_root, founder_authorized=founder_authorized))
    return errors


def validate_diff_station_gates(
    wo_dir: Path,
    changed_files: list[str],
    *,
    branch: str | None = None,
    repo: str | None = None,
    min_station: str | None = None,
    added_files: set[str] | None = None,
    repo_root: Path | None = None,
    base_orders: dict[str, dict[str, Any]] | None = None,
    typechanged_files: set[str] | None = None,
    raw_paths_by_norm: dict[str, list[str]] | None = None,
    founder_authorized: set[str] | None = None,
) -> list[str]:
    """Validate that every changed file maps to valid Work Order(s) at station >= S2.

    Every covering Work Order must pass session-independence checks. When
    `branch` is provided, covering Work Orders must match that branch. When
    `min_station` is provided, every covering Work Order must satisfy
    STATION_RANK[station] >= STATION_RANK[min_station]. Newly added (`A`)
    schema-valid, non-colliding regular-file `work_orders/WO-*.yaml` files are
    self-covering when `added_files` is provided. Pre-existing active Work Orders
    from `base_ref` (`base_orders`) cannot be modified, deleted, or evicted from
    another branch; the owning branch may release its own. Founder-only paths
    (case-insensitive, symlink-resolved, and anything that shadows the Gate) are
    refused unless they are in `founder_authorized`.
    """
    errors: list[str] = []
    effective_root = repo_root if repo_root is not None else (wo_dir.parent if wo_dir.name == "work_orders" else None)
    raw_files = sorted(set(changed_files))
    if not raw_files:
        return errors

    if min_station is not None and min_station not in STATION_RANK:
        return [f"invalid --min-station '{min_station}' (expected one of {', '.join(STATION_RANK)})"]

    try:
        orders = load_work_orders(wo_dir, repo_root=effective_root)
    except Exception as exc:
        return [f"parse error: {exc}"]

    errors.extend(check_duplicate_work_order_ids(orders))

    branch_clean = (branch.strip() or None) if branch is not None else None
    added_raw = set(added_files) if added_files is not None else set()
    tc_raw = set(typechanged_files) if typechanged_files is not None else set()
    validated_paths: set[Path] = set()
    min_rank = STATION_RANK[min_station] if min_station is not None else STATION_RANK["S2"]
    now = datetime.now(timezone.utc)

    for rel in raw_files:
        raw_candidates = raw_paths_by_norm.get(rel, [rel]) if raw_paths_by_norm else [rel]
        sec_errs, fo_hits = _inspect_diff_path_security(effective_root, rel, raw_candidates, tc_raw)
        if sec_errs:
            errors.extend(sec_errs)
            continue

        if fo_hits:
            for target in dict.fromkeys([rel, *fo_hits]):
                for path, wo in find_covering_work_orders(
                    orders, target, allowed_stations=ACTIVE_LOCK_STATIONS | {"DONE"}, repo=repo
                ):
                    if path not in validated_paths:
                        errors.extend(
                            validate_single_work_order(
                                path, wo, repo_root=effective_root, founder_authorized=founder_authorized
                            )
                        )
                        validated_paths.add(path)
            fo_errs = check_founder_only_diff(rel, fo_hits, founder_authorized)
            if fo_errs:
                errors.extend(fo_errs)
                continue

        base_errs = check_base_work_order_protection(
            base_orders, rel, branch_clean=branch_clean, deleted=not (wo_dir / rel.split("/")[-1]).is_file()
        )
        if base_errs:
            errors.extend(base_errs)
            continue

        rel_parts = rel.split("/")
        if rel_parts and rel_parts[0].casefold() == "work_orders" and rel_parts[0] != "work_orders":
            errors.append(
                f"NON-CANONICAL WORK ORDERS PATH: '{rel}' must use canonical 'work_orders/' directory casing"
            )
            continue

        if rel in added_raw and is_work_order_yaml_path(rel):
            sc_errs, _, match = validate_new_work_order_self_cover(
                wo_dir, orders, rel, branch_clean=branch_clean, repo=repo, now=now, repo_root=effective_root, founder_authorized=founder_authorized
            )
            errors.extend(sc_errs)
            if match is not None:
                m_path, m_wo = match
                if m_path not in validated_paths:
                    errors.extend(validate_single_work_order(m_path, m_wo, repo_root=effective_root, founder_authorized=founder_authorized))
                    validated_paths.add(m_path)
                m_station = str(m_wo.get("station") or "").strip()
                if m_station in ACTIVE_LOCK_STATIONS and STATION_RANK.get(m_station, 0) < min_rank:
                    errors.append(
                        f"STATION TOO LOW: '{rel}' is covered by {m_wo.get('id', m_path.name)} at station '{m_station}', "
                        f"which is below required minimum '{min_station or 'S2'}'"
                    )
            continue

        own_path, own = next(((p, wo) for p, wo in orders if f"work_orders/{p.name}" == rel), (None, None))
        if is_own_release(base_orders, own, rel, branch_clean=branch_clean):
            errors.extend(validate_single_work_order(own_path, own, repo_root=effective_root, founder_authorized=founder_authorized))
            continue

        if is_work_order_yaml_path(rel) and not is_canonical_work_order_yaml_path(rel):
            errors.append(
                f"NON-CANONICAL WORK ORDER PATH: '{rel}' must use canonical 'work_orders/WO-*.yaml' casing"
            )
            continue

        covering = find_covering_work_orders(
            orders, rel, allowed_stations=DIFF_COVERING_STATIONS, repo=repo
        )
        if branch_clean is not None:
            covering = [
                (p, wo) for p, wo in covering if (wo.get("branch") if isinstance(wo.get("branch"), str) else "") == branch_clean
            ]
        if not covering:
            branch_note = f" on branch '{branch_clean}'" if branch_clean else ""
            errors.append(
                f"UNCOVERED DIFF FILE: '{rel}' has no covering active Work Order (S2..S6){branch_note}"
            )
            continue

        for path, wo in covering:
            if path not in validated_paths:
                errors.extend(validate_single_work_order(path, wo, repo_root=effective_root, founder_authorized=founder_authorized))
                validated_paths.add(path)
            wid = str(wo.get("id") or path.name)
            exp_issue = _s2_lock_expiry_issue(wo, now)
            if exp_issue:
                errors.append(
                    f"EXPIRED S2 WORK ORDER: '{rel}' cannot be covered by {wid} "
                    f"({exp_issue}; renew expires_utc or release lock)"
                )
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
    parser.add_argument("--base-ref", default=None, help="Compare git diff --name-status --no-renames -z <REF>...HEAD against Work Orders")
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

    if args.repo is not None and not is_valid_repo_slug(args.repo):
        print(f"ERROR: invalid --repo slug: {args.repo!r}")
        return 1

    wo_fo_paths: list[str] = []
    if run_verify_all:
        _pre_auth: set[str] = set()
        if args.base_ref is not None:
            wo_fo_paths = collect_work_order_founder_paths(args.dir, args.repo_root)
            try:
                _pre_changed = [
                    raw_p
                    for _st, raw_p in get_changed_file_statuses_raw_from_git(args.repo_root, args.base_ref)
                ] if args.changed_files is None else list(args.changed_files)
                _pre_auth = founder_authorized_paths(
                    args.repo_root, args.base_ref, _pre_changed, extra_paths=wo_fo_paths
                )
            except RuntimeError:
                _pre_auth = set()
        errors.extend(validate_station_gates(args.dir, repo_root=args.repo_root, founder_authorized=_pre_auth))

    changed_count: int | None = None
    if diff_mode:
        added_files: set[str] | None = None
        typechanged_files: set[str] = set()
        raw_paths_by_norm: dict[str, list[str]] = {}
        base_orders: dict[str, dict[str, Any]] | None = None
        if args.base_ref is not None:
            try:
                base_orders = load_work_orders_from_git_ref(args.repo_root, args.base_ref)
            except RuntimeError as exc:
                print(f"ERROR: {exc}")
                return 1
        if args.changed_files is not None:
            bad_changed = [f for f in args.changed_files if is_invalid_repo_path(f)]
            if bad_changed:
                for f in bad_changed:
                    print(f"ERROR: invalid --changed-files entry: {f!r}")
                return 1
            changed = list(args.changed_files)
            for f in args.changed_files:
                raw_paths_by_norm.setdefault(f, []).append(f)
        else:
            try:
                raw_statuses = get_changed_file_statuses_raw_from_git(args.repo_root, args.base_ref)
            except RuntimeError as exc:
                print(f"ERROR: {exc}")
                return 1
            changed = []
            added_files = set()
            for st, raw_path in raw_statuses:
                if is_invalid_repo_path(raw_path):
                    print(f"ERROR: invalid git diff path: {raw_path!r}")
                    return 1
                changed.append(raw_path)
                raw_paths_by_norm.setdefault(raw_path, []).append(raw_path)
                if st == "A":
                    added_files.add(raw_path)
                elif st == "T":
                    typechanged_files.add(raw_path)
        changed_count = len(changed)
        founder_authorized = (
            founder_authorized_paths(args.repo_root, args.base_ref, changed, extra_paths=wo_fo_paths)
            if args.base_ref is not None
            else set()
        )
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
                    repo_root=args.repo_root,
                    base_orders=base_orders,
                    typechanged_files=typechanged_files,
                    raw_paths_by_norm=raw_paths_by_norm,
                    founder_authorized=founder_authorized,
                )
            )

    for e in errors:
        print(f"ERROR: {e}")
    if not errors:
        try:
            orders = load_work_orders(args.dir, repo_root=args.repo_root)
        except Exception as exc:
            print(f"ERROR: parse error: {exc}")
            return 1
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
