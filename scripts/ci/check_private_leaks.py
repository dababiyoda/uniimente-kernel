#!/usr/bin/env python3
"""Guard canonical public factory and product files against secret or private-context leaks.

Scans only canonical factory/entry/new-product surfaces (never modifying or failing on
preserved historical archives/intent records).
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]

SECRET_PATTERNS = (
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("openai_or_anthropic_key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_-]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
)

# Encoded as regex fragments so this scanner file never triggers itself.
PRIVATE_SCOPE_TERMS = (
    ("excluded_personal_venture", re.compile(r"\bIV" + r"IO(?:-NEMT)?\b", re.IGNORECASE)),
    ("excluded_personal_venture", re.compile(r"\bOB" + r"IV" + r"IO\b", re.IGNORECASE)),
    ("excluded_personal_venture", re.compile(r"\bClean" + r"Draw\b", re.IGNORECASE)),
    ("excluded_personal_venture", re.compile(r"\bClear" + r"Vendor\b", re.IGNORECASE)),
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
)


def scan_paths(root: Path, targets: list[str], *, check_private_terms: bool = True) -> list[str]:
    findings: list[str] = []
    files: list[Path] = []
    for t in targets:
        p = root / t
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            files.extend(sorted(x for x in p.rglob("*") if x.is_file() and "__pycache__" not in x.parts))

    for f in files:
        if f.suffix.lower() in {".png", ".jpg", ".pdf", ".zip", ".whl", ".tar", ".gz"}:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        rel = f.relative_to(root).as_posix()
        for label, rx in SECRET_PATTERNS:
            if rx.search(text):
                findings.append(f"{rel}: matched secret pattern '{label}'")
        if check_private_terms:
            for label, rx in PRIVATE_SCOPE_TERMS:
                if rx.search(text):
                    findings.append(f"{rel}: matched private/excluded scope term '{label}'")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--paths", nargs="*", default=list(DEFAULT_SCOPES))
    args = parser.parse_args(argv)
    findings = scan_paths(args.root, args.paths)
    for item in findings:
        print(f"ERROR: {item}")
    if findings:
        return 1
    print(f"OK: scanned {len(args.paths)} canonical scope entries, 0 secret or private-context leaks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
