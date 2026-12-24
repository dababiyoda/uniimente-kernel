#!/usr/bin/env python3
"""Validate Work Order YAML contracts and enforce collision-free S2..S6 file locks.

Supports both repository-wide validation (--verify-all) and PR-diff coverage
verification (--base-ref REF or --changed-files PATH [...], optionally scoped
by --branch BRANCH and --repo OWNER/REPO).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path, PurePosixPath
import posixpath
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


INVISIBLE_FILLER_CHARS = frozenset({
    "\u034f",  # COMBINING GRAPHEME JOINER (Mn)
    "\u115f",  # HANGUL CHOSEONG FILLER (Lo)
    "\u1160",  # HANGUL JUNGSEONG FILLER (Lo)
    "\u17b4",  # KHMER VOWEL INHERENT AQ (Mn)
    "\u17b5",  # KHMER VOWEL INHERENT AA (Mn)
    "\u180e",  # MONGOLIAN VOWEL SEPARATOR (Cf)
    "\u2800",  # BRAILLE PATTERN BLANK (So)
    "\u3164",  # HANGUL FILLER (Lo)
    "\uffa0",  # HALFWIDTH HANGUL FILLER (Lo)
})


def _norm(path: str) -> str:
    """Normalize a repo-relative POSIX path cleanly without prefix ambiguity."""
    raw = str(path or "").strip().replace("\\", "/")
    stripped = raw.strip("/")
    if not stripped:
        return ""
    cleaned = [part for part in PurePosixPath(stripped).parts if part not in ("", ".")]
    return "/".join(cleaned)


def is_invalid_repo_path(path: str) -> bool:
    """True iff `path` is empty, '.', '/', contains NUL, or contains '..' traversal segments."""
    raw = str(path or "")
    if "\0" in raw:
        return True
    np = _norm(raw)
    if not np:
        return True
    return ".." in PurePosixPath(np).parts


def _norm_repo(value: Any) -> str:
    """Normalize a repository slug (OWNER/REPO) for case-insensitive comparison."""
    return str(value or "").strip().casefold()


def _norm_session(value: Any) -> str:
    """Normalize a self-declared session ID (NFKC, strip Cc/Cf/fillers, strip, casefold).

    Self-declared strings cannot cryptographically prove independent identity or
    defeat all Unicode homoglyphs; normalization collapses case, whitespace,
    compatibility/width variants, NFC/NFD, invisible format/control characters,
    and known invisible blank/filler code points (U+034F, U+115F, U+1160,
    U+17B4, U+17B5, U+180E, U+2800, U+3164, U+FFA0).
    """
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = "".join(
        ch for ch in text
        if unicodedata.category(ch) not in ("Cc", "Cf") and ch not in INVISIBLE_FILLER_CHARS
    )
    return text.strip().casefold()


def _norm_wo_id(value: Any) -> str:
    """Normalize a Work Order ID for case/whitespace/invisible-character collision checks."""
    return _norm_session(value)


def resolve_repo_path_escape_and_target(repo_root: Path, rel_path: str) -> tuple[str | None, bool]:
    """Resolve symlinks for `rel_path` relative to `repo_root`.

    Returns `(resolved_repo_rel_or_none, escapes_root)`.
    Walks existing symlink segments (even dangling ones) so aliases like
    `my_pol -> policy` and `greg/link.py -> ../policy/consequence_gate.py`
    resolve to their target path. Symlinks escaping `repo_root` or raising
    OSError return `(None, True)`.
    """
    raw = str(rel_path or "")
    if not raw or "\0" in raw:
        return None, True
    try:
        root_real = Path(os.path.realpath(repo_root))
        real = Path(os.path.realpath(repo_root / raw, strict=False))
    except OSError:
        return None, True
    try:
        rel = real.relative_to(root_real).as_posix()
    except ValueError:
        return None, True
    return rel, False


def check_symlink_escape(repo_root: Path, rel_path: str) -> str | None:
    """Return an error message if `rel_path` resolves outside `repo_root`, else None."""
    _, escapes = resolve_repo_path_escape_and_target(repo_root, rel_path)
    if escapes:
        return f"SYMLINK ESCAPE REFUSED: '{rel_path}' resolves outside repository root"
    return None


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


def matched_founder_only_paths(path: str, *, repo_root: Path | None = None) -> list[str]:
    """Return founder-only paths equal to, inside, or enclosed by `path`.

    Applies Unicode `.casefold()` so mixed-case aliases (e.g., `Policy/Consequence_Gate.py`)
    are caught on all platforms, normalizes internal `..` segments via `posixpath.normpath`,
    treats repo-root selectors (`.`, `/`) as enclosing every founder-only path, and resolves
    symlinks when `repo_root` is provided.
    """
    raw = str(path or "")
    raw_stripped = raw.strip()
    if not raw_stripped or "\0" in raw:
        return []
    np = _norm(raw)
    if not np:
        # Non-empty raw path normalizing to "" means ".", "/", "./", etc. (encloses repo root).
        return list(FOUNDER_ONLY_PATHS)

    hit_set: set[str] = set()
    np_cf = np.casefold()
    np_collapsed = posixpath.normpath(np)
    np_collapsed_cf = np_collapsed.casefold()
    if np_collapsed_cf == ".":
        hit_set.update(FOUNDER_ONLY_PATHS)
    else:
        for fp in FOUNDER_ONLY_PATHS:
            fp_cf = fp.casefold()
            if paths_overlap(np_cf, fp_cf) or paths_overlap(np_collapsed_cf, fp_cf):
                hit_set.add(fp)

    if repo_root is not None:
        candidate = raw if (raw and not raw.startswith("/") and ".." not in PurePosixPath(np).parts) else np_collapsed
        if candidate and not candidate.startswith(("/", "../")) and candidate != "..":
            resolved_rel, escapes = resolve_repo_path_escape_and_target(repo_root, candidate)
            if not escapes and resolved_rel is not None:
                if resolved_rel == ".":
                    hit_set.update(FOUNDER_ONLY_PATHS)
                else:
                    res_cf = resolved_rel.casefold()
                    for fp in FOUNDER_ONLY_PATHS:
                        if paths_overlap(res_cf, fp.casefold()):
                            hit_set.add(fp)

    return [fp for fp in FOUNDER_ONLY_PATHS if fp in hit_set]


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
        if p.is_symlink():
            raise ValueError(f"{p.name}: symlinked Work Order file refused")
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{p.name}: expected YAML mapping")
        items.append((p, data))
    return items


def load_work_orders_from_git_ref(repo_root: Path, base_ref: str) -> dict[str, dict[str, Any]]:
    """Load pre-existing direct `work_orders/WO-*.yaml` mappings from `<base_ref>`."""
    proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "-C",
            str(repo_root),
            "ls-tree",
            "-z",
            base_ref,
            "--",
            "work_orders/",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"git ls-tree -z {base_ref} -- work_orders/ failed (exit {proc.returncode}): {stderr}"
        )
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    if not raw:
        return {}
    base_orders: dict[str, dict[str, Any]] = {}
    for entry in raw.split("\0"):
        if not entry:
            continue
        if "\t" not in entry:
            raise RuntimeError(f"unexpected git ls-tree entry for {base_ref}: {entry!r}")
        meta, raw_path = entry.split("\t", 1)
        if not is_work_order_yaml_path(raw_path):
            continue
        mode = meta.split()[0] if meta.split() else ""
        if mode == "120000":
            raise RuntimeError(f"{base_ref}:{raw_path}: symlinked Work Order file refused")
        show = subprocess.run(
            ["git", "-c", "core.quotepath=false", "-C", str(repo_root), "show", f"{base_ref}:{raw_path}"],
            capture_output=True,
            check=False,
        )
        if show.returncode != 0:
            stderr = show.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"git show {base_ref}:{raw_path} failed (exit {show.returncode}): {stderr}")
        try:
            data = yaml.safe_load(show.stdout.decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(f"{base_ref}:{raw_path}: failed to parse YAML: {exc}") from None
        if not isinstance(data, dict):
            raise RuntimeError(f"{base_ref}:{raw_path}: expected YAML mapping")
        base_orders[_norm(raw_path)] = data
    return base_orders


def get_changed_file_statuses_raw_from_git(repo_root: Path, base_ref: str) -> list[tuple[str, str]]:
    """Return (status, raw_path) pairs from `git diff --name-status --no-renames -z <base_ref>...HEAD`.

    Preserves exact POSIX filename bytes (leading/trailing whitespace and literal backslashes)
    without calling `_norm()`.
    """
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
        path = tokens[i + 1]
        if path != "":
            pairs.append((status, path))
    return pairs


def get_changed_file_statuses_from_git(repo_root: Path, base_ref: str) -> list[tuple[str, str]]:
    """Return (status, normalized_path) pairs from `git diff --name-status --no-renames -z <base_ref>...HEAD`."""
    pairs: list[tuple[str, str]] = []
    for status, raw_path in get_changed_file_statuses_raw_from_git(repo_root, base_ref):
        path = _norm(raw_path)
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
    *,
    repo_root: Path | None = None,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) across all Work Order YAML files."""
    now = now or datetime.now(timezone.utc)
    effective_root = repo_root if repo_root is not None else (wo_dir.parent if wo_dir.name == "work_orders" else None)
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
        wid_raw = str(wo["id"])
        wid_norm = _norm_wo_id(wid_raw)
        wid_display = wid_raw.strip() or name
        if not wid_norm:
            errors.append(f"{name}: empty or invisible-only id {wid_raw!r}")
        elif wid_norm in seen_ids:
            errors.append(f"{name}: duplicate id {wid_raw} (also in {seen_ids[wid_norm]})")
        else:
            seen_ids[wid_norm] = name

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

        bad_paths = [op for op in wo["owned_paths"] if is_invalid_repo_path(op)]
        if bad_paths:
            errors.append(
                f"{name}: {wo['station']} Work Order has invalid owned_paths entries: {bad_paths!r}"
            )
        if effective_root is not None:
            for op in wo["owned_paths"]:
                if not is_invalid_repo_path(op):
                    esc = check_symlink_escape(effective_root, op)
                    if esc:
                        errors.append(f"{name}: {esc}")
        if wo["authority_tier"] != "Constitutional":
            for op in wo["owned_paths"]:
                fo_hits = matched_founder_only_paths(op, repo_root=effective_root)
                if fo_hits:
                    errors.append(
                        f"{name}: FOUNDER-ONLY PATH REFUSED: '{op}' touches or encloses protected path(s) "
                        f"{fo_hits}; requires authority_tier: Constitutional"
                    )
        if wo["station"] in ACTIVE_LOCK_STATIONS:
            if not wo["owned_paths"]:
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
                    active_locks.append((wid_display, _norm_repo(wo["repo"]), wo["owned_paths"]))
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
                active_locks.append((wid_display, _norm_repo(wo["repo"]), wo["owned_paths"]))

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


def _wo_has_valid_constitutional_schema(wo: dict[str, Any]) -> bool:
    """True iff `wo` satisfies required schema fields for a Constitutional diff cover."""
    if any(k not in wo for k in REQUIRED):
        return False
    if not _norm_wo_id(wo.get("id")):
        return False
    if wo.get("lane") not in VALID_LANES:
        return False
    if wo.get("station") not in VALID_STATIONS:
        return False
    if str(wo.get("authority_tier") or "").strip() != "Constitutional":
        return False
    owned = wo.get("owned_paths")
    if not isinstance(owned, list) or not owned or not all(isinstance(x, str) for x in owned):
        return False
    if any(is_invalid_repo_path(op) for op in owned):
        return False
    if not isinstance(wo.get("alchemy_checked"), list):
        return False
    if parse_utc(str(wo.get("expires_utc") or "")) is None:
        return False
    if parse_utc(str(wo.get("updated_utc") or "")) is None:
        return False
    return has_distinct_three_sessions(wo)


def check_base_work_order_protection(
    base_orders: dict[str, dict[str, Any]] | None,
    rel: str,
    *,
    branch_clean: str | None,
    repo: str | None,
    now: datetime,
) -> list[str]:
    """Refuse modifying, deleting, or evicting an active pre-existing Work Order from another branch."""
    if not base_orders or rel not in base_orders:
        return []
    base_wo = base_orders[rel]
    if repo is not None and _norm_repo(base_wo.get("repo")) != _norm_repo(repo):
        return []
    base_station = str(base_wo.get("station") or "").strip()
    if base_station not in ACTIVE_LOCK_STATIONS:
        return []
    base_branch = str(base_wo.get("branch") or "").strip()
    base_id = str(base_wo.get("id") or PurePosixPath(rel).name)
    if branch_clean is None or base_branch == branch_clean:
        return []
    if base_station == "S2":
        exp = parse_utc(str(base_wo.get("expires_utc") or ""))
        if exp is not None and exp < now:
            return []
    return [
        f"BASE WORK ORDER LOCK COLLISION: '{rel}' belonged to active {base_station} {base_id} "
        f"on branch '{base_branch or '<empty>'}' in base ref (PR branch is '{branch_clean}'); "
        "cannot modify, delete, or reassign it from another branch"
    ]


def check_founder_only_diff(
    orders: list[tuple[Path, dict[str, Any]]],
    rel: str,
    *,
    branch_clean: str | None,
    repo: str | None,
    min_station: str | None = None,
    required_paths: list[str] | None = None,
) -> list[str]:
    """Require a schema-valid Constitutional WO at >= max(S5, min_station) with 3 distinct normalized sessions."""
    if min_station is not None and min_station not in STATION_RANK:
        return [f"invalid --min-station '{min_station}' (expected one of {', '.join(STATION_RANK)})"]
    min_rank = STATION_RANK[min_station] if min_station is not None else STATION_RANK["S5"]
    floor_rank = max(STATION_RANK["S5"], min_rank)
    allowed_stations = {st for st in FOUNDER_ONLY_REVIEWED_STATIONS if STATION_RANK[st] >= floor_rank}
    floor_label = "/".join(st for st in ("S5", "S6", "DONE") if st in allowed_stations)

    targets = list(dict.fromkeys([rel, *(required_paths or [])]))
    for target in targets:
        candidates = find_covering_work_orders(
            orders, target, allowed_stations=allowed_stations, repo=repo
        )
        valid_const: list[tuple[Path, dict[str, Any]]] = []
        for p, wo in candidates:
            if branch_clean is not None and str(wo.get("branch") or "").strip() != branch_clean:
                continue
            if not _wo_has_valid_constitutional_schema(wo):
                continue
            valid_const.append((p, wo))
        if not valid_const:
            return [
                f"FOUNDER-ONLY PATH REFUSED: '{rel}' requires a schema-valid Constitutional Work Order "
                f"at {floor_label} with 3 distinct normalized sessions covering '{target}'"
                + (f" on branch '{branch_clean}'" if branch_clean else "")
            ]
    return []


def validate_new_work_order_self_cover(
    wo_dir: Path,
    orders: list[tuple[Path, dict[str, Any]]],
    rel: str,
    *,
    branch_clean: str | None,
    repo: str | None,
    now: datetime,
    repo_root: Path | None = None,
) -> tuple[list[str], list[str], tuple[Path, dict[str, Any]] | None]:
    """Validate a newly added (`A`) `work_orders/WO-*.yaml` as self-covering."""
    name = PurePosixPath(rel).name
    target = wo_dir / name
    if target.is_symlink():
        return [f"{name}: SYMLINK WORK ORDER REFUSED: '{rel}' must be a regular file, not a symlink"], [], None
    if not target.is_file():
        return [f"UNOWNED DIFF FILE: newly added '{rel}' not found under {wo_dir}"], [], None
    errs, warns = validate_work_orders(wo_dir, now=now, repo_root=repo_root)
    # Match errors attributable to this WO file or its ID collision/lock collision.
    match = next(((p, wo) for p, wo in orders if p.name == name), None)
    if match is None:
        return errs or [f"parse error: failed to load newly added '{rel}'"], warns, None
    _, wo = match
    wid = str(wo.get("id") or name).strip() or name
    wid_rx = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(wid)}(?![A-Za-z0-9_-])", re.IGNORECASE)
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


def _inspect_diff_path_security(
    effective_root: Path | None,
    rel: str,
    raw_candidates: list[str],
    typechanged_files: set[str],
) -> tuple[list[str], list[str]]:
    """Return (security_errors, founder_only_hits) for a changed path and its raw git names."""
    if is_invalid_repo_path(rel):
        return [f"INVALID DIFF PATH: {rel!r}"], []

    errors: list[str] = []
    fo_hits_set: set[str] = set()
    candidates = raw_candidates or [rel]
    symlink_fo_hit = False

    for raw_rel in candidates:
        is_sym = False
        if effective_root is not None:
            esc = check_symlink_escape(effective_root, raw_rel)
            if esc:
                errors.append(esc)
                continue
            try:
                is_sym = (effective_root / raw_rel).is_symlink()
            except OSError as exc:
                errors.append(f"UNREADABLE PATH: '{rel}' ({type(exc).__name__})")
                continue
        hits = matched_founder_only_paths(raw_rel, repo_root=effective_root)
        if hits:
            fo_hits_set.update(hits)
            if is_sym:
                symlink_fo_hit = True
        elif rel in typechanged_files and is_sym:
            # Check resolved target explicitly for typechange symlink replacements.
            resolved_rel, escapes = resolve_repo_path_escape_and_target(effective_root, raw_rel) if effective_root else (None, False)
            if escapes:
                errors.append(f"SYMLINK ESCAPE REFUSED: '{rel}' resolves outside repository root")
            elif resolved_rel is not None:
                res_hits = matched_founder_only_paths(resolved_rel, repo_root=effective_root)
                if res_hits:
                    fo_hits_set.update(res_hits)
                    symlink_fo_hit = True

    ordered_fo = [fp for fp in FOUNDER_ONLY_PATHS if fp in fo_hits_set]
    if symlink_fo_hit:
        errors.append(
            f"FOUNDER-ONLY PATH REFUSED: symlink '{rel}' targets or encloses protected path(s) {ordered_fo}"
        )
    return errors, ordered_fo


def validate_diff_coverage(
    wo_dir: Path,
    changed_files: list[str],
    *,
    branch: str | None = None,
    repo: str | None = None,
    now: datetime | None = None,
    added_files: set[str] | None = None,
    repo_root: Path | None = None,
    base_orders: dict[str, dict[str, Any]] | None = None,
    typechanged_files: set[str] | None = None,
    raw_paths_by_norm: dict[str, list[str]] | None = None,
) -> tuple[list[str], list[str]]:
    """Verify every changed file is owned by an active/claimed Work Order (S2..S6).

    S1 Work Orders and empty owned_paths never cover code diffs. Newly added (`A`)
    schema-valid, non-colliding regular-file `work_orders/WO-*.yaml` files are
    self-covering when `added_files` is provided. Pre-existing active Work Orders
    loaded from `base_ref` (`base_orders`) cannot be modified, deleted, or evicted
    from another branch. Founder-only paths (case-insensitive and symlink-resolved)
    require a schema-valid Constitutional Work Order at S5/S6/DONE with 3 distinct
    normalized sessions.
    """
    now = now or datetime.now(timezone.utc)
    effective_root = repo_root if repo_root is not None else (wo_dir.parent if wo_dir.name == "work_orders" else None)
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
    tc_norm = {_norm(f) for f in typechanged_files} if typechanged_files is not None else set()

    for rel in norm_files:
        raw_candidates = raw_paths_by_norm.get(rel, [rel]) if raw_paths_by_norm else [rel]
        sec_errs, fo_hits = _inspect_diff_path_security(effective_root, rel, raw_candidates, tc_norm)
        if sec_errs:
            errors.extend(sec_errs)
            continue

        if fo_hits:
            errors.extend(
                check_founder_only_diff(
                    orders, rel, branch_clean=branch_clean, repo=repo, required_paths=fo_hits
                )
            )
            continue

        base_errs = check_base_work_order_protection(
            base_orders, rel, branch_clean=branch_clean, repo=repo, now=now
        )
        if base_errs:
            errors.extend(base_errs)
            continue

        if rel in added_norm and is_work_order_yaml_path(rel):
            sc_errs, sc_warns, _ = validate_new_work_order_self_cover(
                wo_dir, orders, rel, branch_clean=branch_clean, repo=repo, now=now, repo_root=effective_root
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
    parser.add_argument("--base-ref", default=None, help="Compare git diff --name-status --no-renames -z <REF>...HEAD against active Work Orders")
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
        ve, vw = validate_work_orders(args.dir, repo_root=args.repo_root)
        errors.extend(ve)
        warnings.extend(vw)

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
            changed = [_norm(f) for f in args.changed_files]
            for f in args.changed_files:
                raw_paths_by_norm.setdefault(_norm(f), []).append(f)
        else:
            try:
                raw_statuses = get_changed_file_statuses_raw_from_git(args.repo_root, args.base_ref)
            except RuntimeError as exc:
                print(f"ERROR: {exc}")
                return 1
            changed = []
            added_files = set()
            for st, raw_path in raw_statuses:
                norm_path = _norm(raw_path)
                if not norm_path:
                    print(f"ERROR: invalid git diff path: {raw_path!r}")
                    return 1
                changed.append(norm_path)
                raw_paths_by_norm.setdefault(norm_path, []).append(raw_path)
                if st == "A":
                    added_files.add(norm_path)
                elif st == "T":
                    typechanged_files.add(norm_path)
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
                repo_root=args.repo_root,
                base_orders=base_orders,
                typechanged_files=typechanged_files,
                raw_paths_by_norm=raw_paths_by_norm,
            )
            errors.extend(de)
            warnings.extend(dw)

    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    if not errors:
        try:
            orders = load_work_orders(args.dir)
        except Exception as exc:
            print(f"ERROR: parse error: {exc}")
            return 1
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
