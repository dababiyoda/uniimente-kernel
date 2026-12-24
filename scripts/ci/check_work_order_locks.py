#!/usr/bin/env python3
"""Validate Work Order YAML contracts and enforce collision-free S2..S6 file locks.

Supports both repository-wide validation (--verify-all) and PR-diff coverage
verification (--base-ref REF or --changed-files PATH [...], optionally scoped
by --branch BRANCH and --repo OWNER/REPO).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from typing import Any
import unicodedata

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
STATION_RANK = {
    "S1": 1,
    "S2": 2,
    "S3": 3,
    "S4": 4,
    "S5": 5,
    "S6": 6,
    "DONE": 7,
}
VALID_STATIONS = set(STATION_RANK.keys())
ACTIVE_LOCK_STATIONS = {"S2", "S3", "S4", "S5", "S6"}
VALID_TIERS = {"Lightweight", "Standard", "Constitutional"}
FOUNDER_ONLY_PATHS = (
    "constitution",
    "authority",
    "identity",
    "policy/consequence_gate.py",
    "governance/integrity/manifest.json",
    "governance/integrity/founder-keys.json",
    ".github/CODEOWNERS",
)
FOUNDER_ONLY_REVIEWED_STATIONS = {"S5", "S6", "DONE"}


def _norm(path: str) -> str:
    """Normalize a repo-relative POSIX path cleanly without prefix ambiguity."""
    raw = str(path or "").strip().replace("\\", "/")
    stripped = raw.strip("/")
    if not stripped:
        return ""
    cleaned = [part for part in PurePosixPath(stripped).parts if part not in ("", ".")]
    return "/".join(cleaned)


def _norm_repo(value: Any) -> str:
    """Normalize a repository slug (OWNER/REPO) for case-insensitive comparison."""
    return str(value or "").strip().casefold()


def _norm_session(value: Any) -> str:
    """Normalize a self-declared session ID (NFKC, strip Cc/Cf, strip, casefold).

    Self-declared strings cannot cryptographically prove independent identity or
    defeat all Unicode homoglyphs; normalization collapses case, whitespace,
    compatibility/width variants, NFC/NFD, and invisible format/control characters.
    """
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cc", "Cf"))
    return text.strip().casefold()


def path_covered_by(changed_path: str, owned_path: str) -> bool:
    """True iff changed_path equals owned_path or lies under owned_path as a path segment.

    Uses PurePosixPath segment comparison so 'greg/stop' never matches 'greg/stopping.py'.
    Refuses paths containing '..' traversal segments.
    """
    nc = _norm(changed_path)
    no = _norm(owned_path)
    if not nc or not no:
        return False
    c_parts = PurePosixPath(nc).parts
    o_parts = PurePosixPath(no).parts
    if ".." in c_parts or ".." in o_parts:
        return False
    return len(c_parts) >= len(o_parts) and c_parts[: len(o_parts)] == o_parts


def paths_overlap(a: str, b: str) -> bool:
    """True if two repo-relative paths are equal or one is a directory ancestor of the other."""
    return path_covered_by(a, b) or path_covered_by(b, a)


def matched_founder_only_paths(path: str) -> list[str]:
    """Return founder-only paths equal to, inside, or enclosed by `path`."""
    return [fp for fp in FOUNDER_ONLY_PATHS if paths_overlap(path, fp)]


def is_work_order_yaml_path(rel: str) -> bool:
    """True iff `rel` is a direct `work_orders/WO-*.yaml` file."""
    p = PurePosixPath(_norm(rel))
    return len(p.parts) == 2 and p.parts[0] == "work_orders" and p.name.startswith("WO-") and p.suffix == ".yaml"


def has_distinct_three_sessions(wo: dict[str, Any]) -> bool:
    """True iff author, red-team, and verifier sessions are all non-empty and pairwise distinct."""
    a = _norm_session(wo.get("author_session"))
    r = _norm_session(wo.get("red_team_session"))
    v = _norm_session(wo.get("verifier_session"))
    return bool(a and r and v) and len({a, r, v}) == 3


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


def get_changed_file_statuses_from_git(repo_root: Path, base_ref: str) -> list[tuple[str, str]]:
    """Return (status, normalized_path) pairs from `git diff --name-status --no-renames -z <base_ref>...HEAD`."""
    proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "-C",
            str(repo_root),
            "diff",
            "--name-status",
            "--no-renames",
            "-z",
            f"{base_ref}...HEAD",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"git diff --name-status --no-renames -z {base_ref}...HEAD failed "
            f"(exit {proc.returncode}): {stderr}"
        )
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    if not raw:
        return []
    tokens = raw.split("\0")
    if tokens and tokens[-1] == "":
        tokens.pop()
    if len(tokens) % 2 != 0:
        raise RuntimeError(
            f"unexpected odd token count ({len(tokens)}) from git diff --name-status --no-renames -z {base_ref}...HEAD"
        )
    pairs: list[tuple[str, str]] = []
    for i in range(0, len(tokens), 2):
        status = tokens[i].strip()
        path = _norm(tokens[i + 1])
        if path:
            pairs.append((status, path))
    return pairs


def get_changed_files_from_git(repo_root: Path, base_ref: str) -> list[str]:
    """Return normalized changed file paths from `git diff --name-only --no-renames -z <base_ref>...HEAD`."""
    return [path for _, path in get_changed_file_statuses_from_git(repo_root, base_ref)]


def find_covering_work_orders(
    orders: list[tuple[Path, dict[str, Any]]],
    changed_path: str,
    *,
    allowed_stations: set[str],
    repo: str | None = None,
) -> list[tuple[Path, dict[str, Any]]]:
    """Return Work Orders in allowed_stations whose owned_paths cover changed_path."""
    matches: list[tuple[Path, dict[str, Any]]] = []
    for path, wo in orders:
        station = str(wo.get("station", "")).strip()
        if station not in allowed_stations:
            continue
        if repo is not None and _norm_repo(wo.get("repo")) != _norm_repo(repo):
            continue
        owned = wo.get("owned_paths")
        if not isinstance(owned, list) or not owned:
            continue
        if any(isinstance(op, str) and path_covered_by(changed_path, op) for op in owned):
            matches.append((path, wo))
    return matches


def validate_work_orders(
    wo_dir: Path,
    now: datetime | None = None,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) across all Work Order YAML files."""
    now = now or datetime.now(timezone.utc)
    errors: list[str] = []
    warnings: list[str] = []
    seen_ids: dict[str, str] = {}
    active_locks: list[tuple[str, str, list[str]]] = []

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
        if wo["authority_tier"] != "Constitutional":
            for op in wo["owned_paths"]:
                fo_hits = matched_founder_only_paths(op)
                if fo_hits:
                    errors.append(
                        f"{name}: FOUNDER-ONLY PATH REFUSED: '{op}' touches or encloses protected path(s) "
                        f"{fo_hits}; requires authority_tier: Constitutional"
                    )
        if wo["station"] in ACTIVE_LOCK_STATIONS:
            bad_paths = [
                op for op in wo["owned_paths"]
                if not _norm(op) or ".." in PurePosixPath(_norm(op)).parts
            ]
            if not wo["owned_paths"] or bad_paths:
                errors.append(
                    f"{name}: active {wo['station']} Work Order must declare valid non-empty "
                    f"owned_paths (invalid: {bad_paths!r})"
                )
            if not _norm_session(wo["author_session"]):
                errors.append(f"{name}: active {wo['station']} Work Order must declare author_session")
            exp = parse_utc(str(wo["expires_utc"] or ""))
            if wo["station"] == "S2":
                if exp is None:
                    errors.append(f"{name}: active S2 Work Order has invalid expires_utc '{wo['expires_utc']}'")
                elif exp < now:
                    warnings.append(f"{name}: S2 lock EXPIRED at {wo['expires_utc']} (branch preserved; eligible for release)")
                else:
                    active_locks.append((wid, _norm_repo(wo["repo"]), wo["owned_paths"]))
            else:
                # S3..S6 remain locked regardless of expires_utc so unmerged PRs cannot lose locks in review/merge.
                if exp is None:
                    errors.append(
                        f"{name}: active {wo['station']} Work Order has invalid expires_utc '{wo['expires_utc']}'"
                    )
                elif exp < now:
                    warnings.append(
                        f"{name}: {wo['station']} lock past expires_utc ({wo['expires_utc']}); lock retained while unmerged"
                    )
                active_locks.append((wid, _norm_repo(wo["repo"]), wo["owned_paths"]))

    # Pairwise overlap check among active S2..S6 locks per normalized repository
    for i in range(len(active_locks)):
        id_a, repo_a, paths_a = active_locks[i]
        for j in range(i + 1, len(active_locks)):
            id_b, repo_b, paths_b = active_locks[j]
            if repo_a != repo_b:
                continue
            for pa in paths_a:
                for pb in paths_b:
                    if paths_overlap(pa, pb):
                        errors.append(
                            f"LOCK COLLISION in {repo_a}: {id_a} ('{pa}') overlaps {id_b} ('{pb}')"
                        )
    return errors, warnings


def check_founder_only_diff(
    orders: list[tuple[Path, dict[str, Any]]],
    rel: str,
    *,
    branch_clean: str | None,
    repo: str | None,
) -> list[str]:
    """Require an explicit Constitutional WO at S5/S6/DONE with 3 distinct normalized sessions."""
    candidates = find_covering_work_orders(
        orders, rel, allowed_stations=FOUNDER_ONLY_REVIEWED_STATIONS, repo=repo
    )
    valid_const: list[tuple[Path, dict[str, Any]]] = []
    for p, wo in candidates:
        if str(wo.get("authority_tier") or "").strip() != "Constitutional":
            continue
        if branch_clean is not None and str(wo.get("branch") or "").strip() != branch_clean:
            continue
        if not has_distinct_three_sessions(wo):
            continue
        valid_const.append((p, wo))
    if valid_const:
        return []
    return [
        f"FOUNDER-ONLY PATH REFUSED: '{rel}' requires an explicit Constitutional Work Order "
        f"at S5/S6/DONE with 3 distinct normalized sessions"
        + (f" on branch '{branch_clean}'" if branch_clean else "")
    ]


def validate_new_work_order_self_cover(
    wo_dir: Path,
    orders: list[tuple[Path, dict[str, Any]]],
    rel: str,
    *,
    branch_clean: str | None,
    repo: str | None,
    now: datetime,
) -> tuple[list[str], list[str], tuple[Path, dict[str, Any]] | None]:
    """Validate a newly added (`A`) `work_orders/WO-*.yaml` as self-covering."""
    name = PurePosixPath(rel).name
    target = wo_dir / name
    if not target.is_file():
        return [f"UNOWNED DIFF FILE: newly added '{rel}' not found under {wo_dir}"], [], None
    errs, warns = validate_work_orders(wo_dir, now=now)
    # Match errors attributable to this WO file or its ID collision/lock collision.
    match = next(((p, wo) for p, wo in orders if p.name == name), None)
    if match is None:
        return errs or [f"parse error: failed to load newly added '{rel}'"], warns, None
    _, wo = match
    wid = str(wo.get("id") or name)
    wid_rx = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(wid)}(?![A-Za-z0-9_-])")
    relevant_errs = [
        e for e in errs
        if e.startswith(f"{name}:") or wid_rx.search(e) is not None or e.startswith("parse error:")
    ]
    relevant_warns = [w for w in warns if w.startswith(f"{name}:") or wid_rx.search(w) is not None]
    if repo is not None and _norm_repo(wo.get("repo")) != _norm_repo(repo):
        # Allow multi-repo backlog stubs only at S1; active S2..S6 locks must match --repo.
        if str(wo.get("station") or "").strip() in ACTIVE_LOCK_STATIONS:
            relevant_errs.append(
                f"{name}: newly added active Work Order repo '{wo.get('repo')}' does not match '{repo}'"
            )
    if branch_clean is not None and str(wo.get("station") or "").strip() in ACTIVE_LOCK_STATIONS:
        wo_branch = str(wo.get("branch") or "").strip()
        if wo_branch != branch_clean:
            relevant_errs.append(
                f"{name}: newly added active Work Order branch '{wo_branch or '<empty>'}' "
                f"does not match PR branch '{branch_clean}'"
            )
    # Ensure no *other* branch already actively locks this exact file path.
    covering = find_covering_work_orders(
        [(p, o) for p, o in orders if p.name != name],
        rel,
        allowed_stations=ACTIVE_LOCK_STATIONS,
        repo=repo,
    )
    for p, o in covering:
        o_branch = str(o.get("branch") or "").strip()
        o_station = str(o.get("station") or "").strip()
        o_id = str(o.get("id") or p.name)
        if branch_clean is not None and o_branch != branch_clean:
            if o_station in {"S3", "S4", "S5", "S6"}:
                relevant_errs.append(
                    f"BRANCH LOCK COLLISION: '{rel}' is actively locked at {o_station} by {o_id} "
                    f"on branch '{o_branch or '<empty>'}' (PR branch is '{branch_clean}')"
                )
            elif o_station == "S2":
                exp = parse_utc(str(o.get("expires_utc") or ""))
                if exp is not None and exp >= now:
                    relevant_errs.append(
                        f"BRANCH LOCK COLLISION: '{rel}' is actively locked at S2 by {o_id} "
                        f"on branch '{o_branch or '<empty>'}' (PR branch is '{branch_clean}')"
                    )
    return relevant_errs, relevant_warns, match


def validate_diff_coverage(
    wo_dir: Path,
    changed_files: list[str],
    *,
    branch: str | None = None,
    repo: str | None = None,
    now: datetime | None = None,
    added_files: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Verify every changed file is owned by an active/claimed Work Order (S2..S6).

    S1 Work Orders and empty owned_paths never cover code diffs. Newly added (`A`)
    schema-valid, non-colliding `work_orders/WO-*.yaml` files are self-covering when
    `added_files` is provided. Founder-only paths require an explicit Constitutional
    Work Order at S5/S6/DONE with 3 distinct normalized sessions.
    """
    now = now or datetime.now(timezone.utc)
    errors: list[str] = []
    warnings: list[str] = []
    norm_files = sorted({_norm(f) for f in changed_files if _norm(f)})
    if not norm_files:
        return errors, warnings

    try:
        orders = load_work_orders(wo_dir)
    except Exception as exc:
        return [f"parse error: {exc}"], []

    branch_clean = (branch.strip() or None) if branch is not None else None
    added_norm = {_norm(f) for f in added_files} if added_files is not None else set()

    for rel in norm_files:
        if matched_founder_only_paths(rel):
            errors.extend(
                check_founder_only_diff(orders, rel, branch_clean=branch_clean, repo=repo)
            )
            continue

        if rel in added_norm and is_work_order_yaml_path(rel):
            sc_errs, sc_warns, _ = validate_new_work_order_self_cover(
                wo_dir, orders, rel, branch_clean=branch_clean, repo=repo, now=now
            )
            errors.extend(sc_errs)
            warnings.extend(sc_warns)
            continue

        covering = find_covering_work_orders(
            orders, rel, allowed_stations=ACTIVE_LOCK_STATIONS, repo=repo
        )
        if not covering:
            errors.append(
                f"UNOWNED DIFF FILE: '{rel}' is not covered by owned_paths of any active/claimed Work Order (S2..S6)"
            )
            continue

        if branch_clean:
            matching_branch: list[str] = []
            other_branches: list[str] = []
            for path, wo in covering:
                wid = str(wo.get("id") or path.name)
                wo_branch = str(wo.get("branch") or "").strip()
                station = str(wo.get("station") or "").strip()
                if wo_branch == branch_clean:
                    matching_branch.append(wid)
                    continue
                other_branches.append(f"{wid}({wo_branch or '<empty>'})")
                if station in {"S3", "S4", "S5", "S6"}:
                    errors.append(
                        f"BRANCH LOCK COLLISION: '{rel}' is actively locked at {station} by {wid} "
                        f"on branch '{wo_branch or '<empty>'}' (PR branch is '{branch_clean}')"
                    )
                elif station == "S2":
                    exp = parse_utc(str(wo.get("expires_utc") or ""))
                    if exp is not None and exp >= now:
                        errors.append(
                            f"BRANCH LOCK COLLISION: '{rel}' is actively locked at S2 by {wid} "
                            f"on branch '{wo_branch or '<empty>'}' (PR branch is '{branch_clean}')"
                        )
            if not matching_branch:
                errors.append(
                    f"WRONG BRANCH CLAIM: '{rel}' is only claimed by {', '.join(other_branches)}, "
                    f"not PR branch '{branch_clean}'"
                )

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT / "work_orders")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--verify-all", action="store_true")
    parser.add_argument("--base-ref", default=None, help="Compare git diff --name-only <REF>...HEAD against active Work Orders")
    parser.add_argument(
        "--changed-files",
        nargs="*",
        default=None,
        help="Explicit repo-relative changed file paths (overrides --base-ref)",
    )
    parser.add_argument("--branch", default=None, help="PR head branch name for ownership/collision verification")
    parser.add_argument("--repo", default=None, help="Optional OWNER/REPO filter for Work Orders")
    args = parser.parse_args(argv)

    diff_mode = args.base_ref is not None or args.changed_files is not None
    run_verify_all = args.verify_all or not diff_mode

    errors: list[str] = []
    warnings: list[str] = []

    if run_verify_all:
        ve, vw = validate_work_orders(args.dir)
        errors.extend(ve)
        warnings.extend(vw)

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
            print("NOTE: empty diff (0 changed files); diff lock coverage check satisfied")
        else:
            de, dw = validate_diff_coverage(
                args.dir,
                changed,
                branch=args.branch,
                repo=args.repo,
                added_files=added_files,
            )
            errors.extend(de)
            warnings.extend(dw)

    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    if not errors:
        orders = load_work_orders(args.dir)
        parts = []
        if run_verify_all:
            parts.append(f"{len(orders)} work orders validated, 0 active S2..S6 lock collisions")
        if changed_count is not None:
            parts.append(f"{changed_count} changed file(s) covered by active Work Orders")
        print(f"OK: {'; '.join(parts)} ({len(warnings)} warnings)")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
