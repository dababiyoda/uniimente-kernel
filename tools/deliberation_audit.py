"""Directive ask S65.A1: what the founder's two-pass validator cannot see in a deliberation record.

The validator under tools/collaboration_protocol/ is the founder-installed skill's own and stays byte-identical
(PROVENANCE.json). It checks one record's shape. It does not see a material decision that has no record, and of
manufactured consensus it sees only declared dissent whose entries were erased. This module checks those two things
and nothing else; it reads files and returns findings, and grants, attaches or activates nothing.
"""
from __future__ import annotations

import re
from pathlib import Path

DECISIONS_DIR = "docs/decisions"
# The protocol's own decision for "a human must rule": the roles' recommendations go to the founder; none is overruled.
FORWARDED = "NEEDS_FOUNDER_DECISION"
SEVERE = {"high", "critical"}
_RECORD_REF = re.compile(r"[A-Za-z0-9_./-]*deliberation[A-Za-z0-9_.-]*\.json", re.IGNORECASE)


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _resolve(ref: str, adr: Path, root: Path) -> list[str]:
    """The tree paths a reference in an ADR can name: relative to the ADR, to the root, or a bare record name."""
    out = []
    for candidate in (adr.parent / ref, root / ref.lstrip("/")):
        try:
            out.append(candidate.resolve().relative_to(root.resolve()).as_posix())
        except ValueError:
            continue
    if "/" not in ref:
        out.append(f"docs/collaboration/{ref}")
    return out


def decisions_without_record(root: Path, records: set[str]) -> dict[str, str]:
    """Each ADR under docs/decisions/ that cites no deliberation record in `records`, with the reason."""
    root = Path(root)
    missing = {}
    for adr in sorted((root / DECISIONS_DIR).glob("*.md")):
        rel = adr.relative_to(root).as_posix()
        refs = sorted(set(_RECORD_REF.findall(adr.read_text(encoding="utf-8"))))
        if not refs:
            missing[rel] = "cites no deliberation record"
        elif not any(path in records for ref in refs for path in _resolve(ref, adr, root)):
            missing[rel] = f"cites {refs}, none of which is a deliberation record in the tree"
    return missing


def consensus_findings(record) -> list[str]:
    """How a record's agreement is manufactured rather than reached; empty when none is seen."""
    if not isinstance(record, dict):
        return ["not a deliberation record"]
    roles = [role for role in record.get("roles") or [] if isinstance(role, dict)]
    findings = []
    decision = str(record.get("decision") or "").strip()
    dissent = record.get("dissent") if isinstance(record.get("dissent"), dict) else {}
    dissenting = {_norm(entry.get("role")) for entry in dissent.get("entries") or [] if isinstance(entry, dict)}
    if decision != FORWARDED:
        for role in roles:
            recommendation = str(role.get("recommendation") or "").strip()
            if recommendation and recommendation != decision and _norm(role.get("role")) not in dissenting:
                findings.append(f"unrecorded dissent: {role.get('role')} recommends {recommendation}, the decision is "
                                f"{decision}, and dissent has no entry for that role")
    first = {}
    for role in roles:
        position = _norm(role.get("position"))
        if position in first:
            findings.append(f"copied position: {role.get('role')} repeats {first[position]} word for word")
        else:
            first[position] = role.get("role")
    disadvantages = (record.get("pass_1") or {}).get("disadvantages") if isinstance(record.get("pass_1"), dict) else []
    severe = [d.get("id") for d in disadvantages or [] if isinstance(d, dict) and d.get("severity") in SEVERE]
    if severe and roles and not any(role.get("material_concerns") for role in roles):
        findings.append(f"no role names a concern, though pass 1 lists high or critical downsides {severe}")
    return findings
