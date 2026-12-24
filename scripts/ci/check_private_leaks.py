#!/usr/bin/env python3
"""Guard canonical public factory and product files against secret or private-context leaks.

Scans only canonical factory/entry/new-product surfaces (never modifying or failing on
preserved historical archives/intent records). No private personal business names or
regex fragments are stored in this public script; external private denylist regexes
may be supplied at runtime via UNIIMENTE_PRIVATE_DENYLIST_FILE or --denylist-file PATH
(kept inside PRIVATE dababiyoda/uniimente-context).
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import sys

from check_work_order_locks import get_changed_file_statuses_raw_from_git

ROOT = Path(__file__).resolve().parents[2]
DENYLIST_ENV_VAR = "UNIIMENTE_PRIVATE_DENYLIST_FILE"

SECRET_PATTERNS = (
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai_or_anthropic_key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
)

DEFAULT_SCOPES = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "BOARD.md",
    "docs/FOUNDER_CANONICAL_ALIGNMENT.md",
    "docs/collaboration/PRODUCTION_LINE_SOP.md",
    "work_orders",
    "docs/alchemy",
    "docs/factory",
    ".github/workflows/tier1-fast-pr.yml",
    ".github/workflows/tier2-merge-gate.yml",
    ".github/workflows/factory-retro.yml",
    "scripts",
    "tests/unit/test_factory_os.py",
)

BINARY_SUFFIXES = {".png", ".jpg", ".pdf", ".zip", ".whl", ".tar", ".gz"}


def load_denylist(path: Path) -> list[tuple[str, re.Pattern[str]]]:
    """Load case-insensitive regex patterns from an external denylist file.

    Blank lines and lines starting with '#' are ignored. Raises FileNotFoundError
    if the path does not exist, and ValueError on invalid regex syntax without
    echoing the raw pattern text.
    """
    if not path.is_file():
        raise FileNotFoundError(f"external denylist file not found: {path}")
    patterns: list[tuple[str, re.Pattern[str]]] = []
    idx = 0
    for lineno, raw_line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        entry = raw_line.strip()
        if not entry or entry.startswith("#"):
            continue
        idx += 1
        try:
            compiled = re.compile(entry, re.IGNORECASE)
        except re.error:
            raise ValueError(
                f"invalid regex pattern in denylist file {path} on line {lineno} (term {idx})"
            ) from None
        patterns.append((f"external_denylist_term[{idx}]", compiled))
    return patterns


def scan_paths(
    root: Path,
    targets: list[str],
    *,
    check_private_terms: bool = True,
    denylist_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
    fail_on_missing: set[str] | None = None,
) -> list[str]:
    """Scan target files/directories for secret patterns and optional external denylist matches.

    Matched private terms are never echoed verbatim; findings report only path,
    line number, and rule label (e.g. external_denylist_term[1]).
    Uses `os.walk(..., onerror=..., followlinks=False)` so unreadable directories
    fail closed and escaping symlinks inside scanned directories are reported
    instead of silently traversed outside `root`.
    """
    findings: list[str] = []
    files: list[Path] = []
    seen_files: set[str] = set()
    root_abs = Path(os.path.abspath(root))
    root_real = Path(os.path.realpath(root_abs))

    def _add_file(cand: Path) -> None:
        key = os.path.abspath(cand)
        if key not in seen_files:
            seen_files.add(key)
            files.append(cand)

    def _format_rel(cand: Path | str, fallback: str) -> str:
        try:
            return Path(os.path.abspath(cand)).relative_to(root_abs).as_posix()
        except ValueError:
            return str(cand) if cand else fallback

    for t in targets:
        p_abs = Path(os.path.abspath(root_abs / t))
        try:
            rel_t = p_abs.relative_to(root_abs).as_posix()
        except ValueError:
            findings.append(f"{t}: ERROR: path escapes repository root")
            continue

        try:
            is_link = p_abs.is_symlink()
            exists = p_abs.exists()
        except OSError as exc:
            findings.append(f"{rel_t}: ERROR: unreadable path ({type(exc).__name__})")
            continue

        if is_link and not exists:
            findings.append(f"{rel_t}: ERROR: broken symlink")
            continue
        if not exists:
            if fail_on_missing is not None and t in fail_on_missing:
                findings.append(f"{rel_t}: ERROR: missing changed file (expected from --base-ref)")
            continue

        try:
            # Check symlink/parent-dir realpath confinement BEFORE p_abs.is_file()
            # so direct file symlinks (and chained symlinks) escaping root_real are refused.
            Path(os.path.realpath(p_abs)).relative_to(root_real)
        except ValueError:
            findings.append(f"{rel_t}: ERROR: path escapes repository root")
            continue
        except OSError as exc:
            findings.append(f"{rel_t}: ERROR: unreadable path ({type(exc).__name__})")
            continue

        try:
            if p_abs.is_file():
                _add_file(p_abs)
            elif p_abs.is_dir():

                def _on_walk_error(exc: OSError, _fallback: str = rel_t) -> None:
                    bad = exc.filename
                    bad_rel = _format_rel(bad, _fallback) if bad is not None else _fallback
                    findings.append(f"{bad_rel}: ERROR: unreadable path ({type(exc).__name__})")

                for dirpath, dirnames, filenames in os.walk(
                    p_abs,
                    topdown=True,
                    onerror=_on_walk_error,
                    followlinks=False,
                ):
                    dirnames[:] = sorted(d for d in dirnames if d != "__pycache__")
                    dp = Path(dirpath)
                    for d in dirnames:
                        d_path = dp / d
                        rel_d = _format_rel(d_path, rel_t)
                        try:
                            if d_path.is_symlink():
                                if not d_path.exists():
                                    findings.append(f"{rel_d}: ERROR: broken symlink")
                                else:
                                    try:
                                        Path(os.path.realpath(d_path)).relative_to(root_real)
                                    except ValueError:
                                        findings.append(f"{rel_d}: ERROR: path escapes repository root")
                        except OSError as exc:
                            findings.append(f"{rel_d}: ERROR: unreadable path ({type(exc).__name__})")

                    for fn in sorted(filenames):
                        x = dp / fn
                        rel_x = _format_rel(x, rel_t)
                        try:
                            if x.is_symlink():
                                if not x.exists():
                                    findings.append(f"{rel_x}: ERROR: broken symlink")
                                    continue
                                try:
                                    Path(os.path.realpath(x)).relative_to(root_real)
                                except ValueError:
                                    findings.append(f"{rel_x}: ERROR: path escapes repository root")
                                    continue
                            if x.is_file():
                                _add_file(x)
                        except OSError as exc:
                            findings.append(f"{rel_x}: ERROR: unreadable path ({type(exc).__name__})")
        except OSError as exc:
            findings.append(f"{rel_t}: ERROR: unreadable path ({type(exc).__name__})")

    active_denylist = denylist_patterns if (check_private_terms and denylist_patterns) else []

    for f in files:
        try:
            rel = Path(os.path.abspath(f)).relative_to(root_abs).as_posix()
        except ValueError:
            findings.append(f"{f}: ERROR: path escapes repository root")
            continue
        try:
            Path(os.path.realpath(f)).relative_to(root_real)
        except ValueError:
            findings.append(f"{rel}: ERROR: path escapes repository root")
            continue
        except OSError as exc:
            findings.append(f"{rel}: ERROR: unreadable file ({type(exc).__name__})")
            continue

        # Scan relative path and basename against secrets and external denylist
        # (including binary filenames and renamed targets) without echoing matched terms.
        path_candidates = [rel]
        basename = PurePosixPath(rel).name
        if basename and basename != rel:
            path_candidates.append(basename)
        path_digest = hashlib.sha256(rel.encode("utf-8", "surrogateescape")).hexdigest()[:12]
        matched_path_labels: set[str] = set()
        for cand in path_candidates:
            for label, rx in SECRET_PATTERNS:
                if label not in matched_path_labels and rx.search(cand):
                    matched_path_labels.add(label)
                    findings.append(f"<redacted-path:{path_digest}>:0: matched secret pattern '{label}' (path)")
            for label, rx in active_denylist:
                if label not in matched_path_labels and rx.search(cand):
                    matched_path_labels.add(label)
                    findings.append(
                        f"<redacted-path:{path_digest}>:0: matched private/excluded scope term '{label}' (path)"
                    )

        if f.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            text = f.read_text(encoding="utf-8-sig", errors="ignore")
        except OSError as exc:
            findings.append(f"{rel}: ERROR: unreadable file ({type(exc).__name__})")
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, rx in SECRET_PATTERNS:
                if rx.search(line):
                    findings.append(f"{rel}:{lineno}: matched secret pattern '{label}'")
            for label, rx in active_denylist:
                if rx.search(line):
                    findings.append(f"{rel}:{lineno}: matched private/excluded scope term '{label}'")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--paths", nargs="*", default=list(DEFAULT_SCOPES))
    parser.add_argument(
        "--base-ref",
        default=None,
        help="Also scan every non-deleted file in `git -c core.quotepath=false diff --name-status --no-renames -z <REF>...HEAD`",
    )
    parser.add_argument(
        "--denylist-file",
        type=Path,
        default=None,
        help=f"Optional path to external private regex denylist file (overrides {DENYLIST_ENV_VAR})",
    )
    args = parser.parse_args(argv)

    env_val = os.environ.get(DENYLIST_ENV_VAR, "").strip()
    denylist_path: Path | None = (
        args.denylist_file if args.denylist_file is not None else (Path(env_val) if env_val else None)
    )

    if denylist_path is not None:
        try:
            denylist_patterns = load_denylist(denylist_path)
        except (OSError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    else:
        denylist_patterns = []
        print(f"note: {DENYLIST_ENV_VAR} unset; secret patterns scanned, 0 external denylist terms loaded")

    targets = list(args.paths)
    fail_on_missing: set[str] = set()
    if args.base_ref is not None:
        try:
            statuses = get_changed_file_statuses_raw_from_git(args.root, args.base_ref)
        except RuntimeError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        seen_targets = set(targets)
        for st, raw_rel in statuses:
            if st == "D":
                continue
            fail_on_missing.add(raw_rel)
            if raw_rel not in seen_targets:
                seen_targets.add(raw_rel)
                targets.append(raw_rel)

    findings = scan_paths(
        args.root,
        targets,
        denylist_patterns=denylist_patterns,
        fail_on_missing=fail_on_missing,
    )
    for item in findings:
        print(f"ERROR: {item}")
    if findings:
        return 1
    print(
        f"OK: scanned {len(targets)} canonical scope entries, "
        f"0 secret or private-context leaks ({len(denylist_patterns)} external denylist terms loaded)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
