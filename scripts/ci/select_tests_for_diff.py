#!/usr/bin/env python3
"""Select existing pytest files relevant to a PR diff.

Maps changed files to:
1. Directly changed test files (`tests/**/test_*.py` that exist).
2. Factory OS scripts (`scripts/ci/check_work_order_locks.py`,
   `scripts/ci/check_station_gate.py`, `scripts/ci/check_private_leaks.py`,
   `scripts/ci/select_tests_for_diff.py`, `scripts/alchemy_*.py`,
   `scripts/factory_*.py`, `scripts/sync_fleet_contracts.py`,
   `scripts/github_alignment_engine.py`) -> `tests/unit/test_factory_os.py`.
3. Non-test Python source files -> matching `tests/**/test_*.py` files by
   qualified module name (e.g. `greg/stopping.py` -> `greg_stopping`) and
   stem segment boundary (e.g. `test_*_stopping*.py`).

Prints deterministic sorted relative test paths (one per line) to stdout and
writes honest notices to stderr for any existing non-test `.py` file with no
discovered matching test.
"""
from __future__ import annotations

import argparse
from pathlib import Path, PurePosixPath
import re
import sys

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.append(_SCRIPT_DIR)

from check_work_order_locks import GATE_CLOSURE_PATHS, ROOT, _norm, get_changed_files_from_git

GENERIC_STEMS = {"__init__", "main", "utils", "helpers", "common", "cli", "app", "api", "core"}
FACTORY_OS_EXACT = {
    "scripts/ci/check_work_order_locks.py",
    "scripts/ci/check_station_gate.py",
    "scripts/ci/check_private_leaks.py",
    "scripts/ci/select_tests_for_diff.py",
    "scripts/sync_fleet_contracts.py",
    "scripts/github_alignment_engine.py",
}
FACTORY_OS_PREFIXES = (
    "scripts/alchemy_",
    "scripts/factory_",
)
CRITICAL_PATH_TESTS: dict[str, tuple[str, ...]] = {
    "greg/body.py": ("tests/unit/test_greg_stopping.py",),
    "greg/workers.py": ("tests/unit/test_greg_stopping.py",),
    "policy/engine.py": ("tests/unit/test_consequence_gate.py",),
}


def _is_test_file(rel: str) -> bool:
    p = PurePosixPath(rel)
    return bool(p.parts) and p.parts[0] == "tests" and p.name.startswith("test_") and p.suffix == ".py"


def _is_factory_os_script(rel: str) -> bool:
    return rel in FACTORY_OS_EXACT or any(rel.startswith(prefix) for prefix in FACTORY_OS_PREFIXES)


def _candidate_tokens(rel: str) -> list[str]:
    """Return lowercase filename tokens used to match `tests/**/test_*.py`."""
    p = PurePosixPath(rel)
    stem = p.stem.lower()
    tokens: list[str] = []

    if stem == "__init__":
        if len(p.parts) >= 2:
            parent = p.parts[-2].lower()
            if len(parent) >= 4 and parent not in GENERIC_STEMS:
                tokens.append(parent)
        return tokens

    # Qualified module prefix, e.g. greg/stopping.py -> greg_stopping
    parent_parts = [part.lower() for part in p.parts[:-1] if part.lower() not in {"scripts", "src", "lib"}]
    if parent_parts:
        qualified = "_".join(parent_parts[-2:] + [stem])
        tokens.append(qualified)
        tokens.append(f"{parent_parts[-1]}_{stem}")

    if len(stem) >= 4 and stem not in GENERIC_STEMS:
        tokens.append(stem)

    # Deduplicate while preserving specificity order
    seen: set[str] = set()
    unique: list[str] = []
    for tok in tokens:
        if tok not in seen:
            seen.add(tok)
            unique.append(tok)
    return unique


def _token_matches_test(token: str, test_rel: str) -> bool:
    test_stem = PurePosixPath(test_rel).stem.lower()
    if test_stem.startswith("test_"):
        test_stem = test_stem[5:]
    pattern = re.compile(rf"(?:^|_){re.escape(token)}(?:_|$)")
    return pattern.search(test_stem) is not None


def select_tests(repo_root: Path, changed_files: list[str]) -> tuple[list[str], list[str]]:
    """Return (sorted_test_paths, unmatched_existing_source_py_files)."""
    norm_files = sorted({_norm(f) for f in changed_files if _norm(f)})
    tests_dir = repo_root / "tests"
    all_tests: list[str] = []
    if tests_dir.is_dir():
        all_tests = sorted(
            p.relative_to(repo_root).as_posix()
            for p in tests_dir.rglob("test_*.py")
            if p.is_file() and "__pycache__" not in p.parts
        )
    all_tests_set = set(all_tests)

    selected: set[str] = set()
    unmatched_sources: list[str] = []

    for rel in norm_files:
        full = repo_root / rel
        if _is_test_file(rel):
            if rel in all_tests_set:
                selected.add(rel)
            continue

        if not rel.endswith(".py"):
            continue

        matched_for_file: set[str] = set()

        if _is_factory_os_script(rel) and "tests/unit/test_factory_os.py" in all_tests_set:
            matched_for_file.add("tests/unit/test_factory_os.py")

        for crit_test in CRITICAL_PATH_TESTS.get(rel, ()):
            if crit_test in all_tests_set:
                matched_for_file.add(crit_test)

        if (
            (rel.startswith("policy/") and rel.endswith(".py")) or rel in GATE_CLOSURE_PATHS
        ) and "tests/unit/test_consequence_gate.py" in all_tests_set:
            matched_for_file.add("tests/unit/test_consequence_gate.py")

        tokens = _candidate_tokens(rel)
        for tok in tokens:
            for test_rel in all_tests:
                if _token_matches_test(tok, test_rel):
                    matched_for_file.add(test_rel)

        if matched_for_file:
            selected.update(matched_for_file)
        elif full.is_file():
            unmatched_sources.append(rel)

    return sorted(selected), sorted(unmatched_sources)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--base-ref", default=None, help="Read changed files from `git diff --name-only <REF>...HEAD`")
    parser.add_argument(
        "--changed-files",
        nargs="*",
        default=None,
        help="Explicit repo-relative changed file paths (overrides --base-ref)",
    )
    parser.add_argument(
        "--require-coverage",
        action="store_true",
        help="Exit non-zero if any existing changed non-test Python source file has no discovered matching test",
    )
    args = parser.parse_args(argv)

    if args.changed_files is not None:
        changed = [_norm(f) for f in args.changed_files if _norm(f)]
    elif args.base_ref is not None:
        try:
            changed = get_changed_files_from_git(args.repo_root, args.base_ref)
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    else:
        parser.error("either --base-ref or --changed-files is required")

    selected, unmatched = select_tests(args.repo_root, changed)
    for test_path in selected:
        print(test_path)

    for src_path in unmatched:
        print(
            f"NOTE: no matching test file discovered for changed source file: {src_path}",
            file=sys.stderr,
        )

    if unmatched and args.require_coverage:
        print(
            f"ERROR: {len(unmatched)} changed Python source file(s) had no discovered matching test",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
