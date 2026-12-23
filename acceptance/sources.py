"""Source coverage manifests: what each source record must say, and what it may not claim to have read.

Directive section 10 (2026-10-28): "Create or update a SOURCE COVERAGE MANIFEST", with ten fields per source, and
"Never claim complete inspection if access was incomplete." The repository keeps such records in four shapes
(``SHAPES``). They stay as they are; ``FIELDS`` says under which name each shape answers each of the ten.

``problems`` refuses

* a record that does not carry a field. An empty list is an answer ("none found"); a missing, null or blank value is
  not. Records older than a field are listed in ``source-exceptions.json``, never filled in afterwards. That list
  only shrinks: an entry that no longer describes the tree fails;
* an inspection status outside the shape's closed set;
* a source claimed read that is recorded as unavailable, in the same record or in another of any manifest, unless the
  record that claims it names the digest of what was read;
* a source claimed read whose digest or size is not that of the file it names in this tree (by path, or by the name
  under which a snapshot manifest exported it);
* a claim of complete inspection, or a count of sources read, that the records do not bear out;
* a duplicate or miscounted record;
* a JSON file that records an inspection status and is not one of the manifests checked here.

It reads the records. Whether a reader understood a source, or a summary is right, is a reviewer's question.
``tests/unit/test_mind_lineage_manifest.py`` keeps the lineage manifest, which records commits, not reading.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = Path(__file__).resolve().parent / "source-exceptions.json"

INSPECTION_STATUSES = ("inspected", "partially_inspected", "unavailable")
READ_STATUSES = ("READ", "PARTIALLY_READ", "UNAVAILABLE")
CLAIMS_READING = {"inspected", "partially_inspected", "READ", "PARTIALLY_READ"}
WHOLE = {"inspected", "READ"}
UNAVAILABLE = {"unavailable", "UNAVAILABLE"}

# Directive section 10's list, and the names each shape answers it under (the first that is present counts).
FIELDS = {
    "coverage": {"reference": ("stable_reference",), "version": ("date_or_version",),
                 "inspection status": ("inspection_status",), "relevance": ("relevance",),
                 "intent": ("founder_intent",), "claims": ("implementation_claims",),
                 "contradictions": ("contradictions",), "tier": ("evidence_tier",),
                 "open questions": ("unresolved_questions",)},
    "ledger": {"reference": ("source",), "version": ("sha256",), "inspection status": ("read_status",),
               "relevance": ("manifest_topic",), "intent": ("intent_candidates", "founder_quotes"),
               "claims": ("implementation_claims",), "contradictions": ("contradictions",),
               "tier": ("reliability_tier",), "open questions": ("gaps",)},
}
# An export or an inventory names sources and says nothing about reading them, so it owes only these.
FIELDS["snapshot"] = {"reference": ("path",), "version": ("sha256",)}
FIELDS["census"] = {"reference": ("file_id",)}
SHAPES = {                                          # shape -> (glob, the list of records, the source's name)
    "coverage": ("docs/**/SOURCE-COVERAGE-*.json", "sources", "source"),
    "ledger": ("docs/**/SOURCE_COVERAGE_LEDGER*.json", "records", "source"),
    "snapshot": ("docs/intent/sources/*/manifest.json", "files", "uploaded_name"),
    "census": ("docs/PROJECT_SOURCE_CENSUS_*.md", "rows", "filename"),
}
STATUS_NAMES = ("inspection_status", "read_status")
NOT_READ = re.compile(r"\b(?:inaccessible|unavailable|not (?:accessible|available|read|inspected|opened)|no access|"
                      r"could not be (?:read|opened|accessed)|access denied)\b", re.I)
ACCESS_FIELDS = ("access", "access_status", "availability")
_ROW = re.compile(r"^\| *(\d+) *\| *(.+?) *\| *`(file_[0-9a-f]+)` *\| *(\w+) *\|$", re.M)
_FAMILY = re.compile(r"^\| *([^|`]+?) *\| *(\d+) *\|$", re.M)


def _census(text: str) -> dict:
    head = re.search(r"files visible[^\n]*?\*\*(\d+)\*\*", text)
    return {"rows": [{"n": int(n), "filename": name, "file_id": fid} for n, name, fid, _p in _ROW.findall(text)],
            "families": {name: int(n) for name, n in _FAMILY.findall(text)}, "declared": int(head[1]) if head else None}


def manifests(root: Path = ROOT) -> dict:
    """{relative path: (shape, document)} for every source manifest in the tree."""
    out = {}
    for shape, (glob, _records, _name) in SHAPES.items():
        for path in sorted(root.glob(glob)):
            text = path.read_text(encoding="utf-8")
            out[path.relative_to(root).as_posix()] = (shape, _census(text) if shape == "census" else json.loads(text))
    return out


def _records(shape: str, document: dict) -> list[dict]:
    return document.get(SHAPES[shape][1]) or []


def _name(shape: str, record: dict) -> str:
    return str(record.get(SHAPES[shape][2]) or "").strip()


def _status(shape: str, record: dict):
    names = FIELDS[shape].get("inspection status", ())
    return next((record[n] for n in names if n in record), None)


def missing_fields(shape: str, record: dict) -> list[str]:
    """The section-10 fields the record does not answer."""
    def answered(value) -> bool:
        return value is not None and not (isinstance(value, str) and not value.strip())
    return [field for field, names in FIELDS[shape].items() if not any(answered(record.get(n)) for n in names)]


def exceptions(path: Path = EXCEPTIONS) -> list[dict]:
    return json.loads(path.read_text())["exceptions"]


def _legacy_problems(found: dict, sizes: dict, kept: list) -> list[str]:
    """``found``: {(manifest, field): [names of records without it]}. Each must be listed, exactly, and nothing else."""
    out, listed = [], {}
    for entry in kept:
        key = (entry["manifest"], entry["field"])
        if entry["records"] == "all":               # every record of a manifest of exactly this many
            names = found.get(key, []) if len(found.get(key, [])) == sizes.get(key[0]) == entry["count"] else None
        else:
            names = entry["records"]
        if names is None or not names or sorted(names) != sorted(found.get(key, [])):
            out.append(f"stale or widened exception {key[0]} '{key[1]}': the records without it are "
                       f"{len(found.get(key, []))} now; {EXCEPTIONS.name} may only shrink to match, never grow")
        listed[key] = True
    return out + [f"{manifest}: {name!r} has no {field}" for (manifest, field), names in sorted(found.items())
                  if (manifest, field) not in listed for name in names]


def _file_problems(where: str, record: dict, path: Path, name: str) -> list[str]:
    """The record's digest and size against the file it names."""
    if not path.is_file():
        return [f"{where}: {name} is not in this tree"]
    data, out = path.read_bytes(), []
    if record.get("sha256") and hashlib.sha256(data).hexdigest() != record["sha256"]:
        out.append(f"{where}: its sha256 is not that of {name}")
    size = record.get("bytes", record.get("size_bytes"))
    if size is not None and size != len(data):
        out.append(f"{where}: {size} bytes recorded, {name} has {len(data)}")
    return out


def problems(root: Path = ROOT, *, kept: list | None = None) -> list[str]:
    """Everything that makes the source manifests unsound. Empty means sound (not: that every source was read)."""
    root = Path(root)
    found, out, missing, sizes = manifests(root), [], {}, {}
    exported = {_name(shape, r): (Path(file).parent / str(r.get("path"))).as_posix()
                for file, (shape, document) in found.items() if shape == "snapshot" for r in _records(shape, document)}
    refused = {}                                    # a source some record calls unavailable -> where
    for file, (shape, document) in found.items():
        for r in _records(shape, document):
            if _status(shape, r) in UNAVAILABLE:
                for name in {_name(shape, r), str(r.get("stable_reference") or "").strip()} - {""}:
                    refused.setdefault(name, file)

    for file, (shape, document) in found.items():
        records = _records(shape, document)
        sizes[file] = len(records)
        if not records:
            out.append(f"{file}: no source records")
        seen = set()
        for r in records:
            name = _name(shape, r) or "(unnamed source)"
            where = f"{file} {name!r}"
            identity = r.get("file_id") or r.get("source_file_id") or (name, r.get("sha256"), r.get("date_or_version"))
            if identity in seen:
                out.append(f"{where}: recorded twice")
            seen.add(identity)
            for field in missing_fields(shape, r):
                missing.setdefault((file, field), []).append(name)
            digest = r.get("sha256")
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
                out.append(f"{where}: sha256 is not 64 hex digits")
            if shape == "snapshot":
                out += _file_problems(where, r, (root / file).parent / str(r.get("path")), str(r.get("path")))
            if "inspection status" not in FIELDS[shape]:
                continue
            status = _status(shape, r)
            allowed = INSPECTION_STATUSES if shape == "coverage" else READ_STATUSES
            if status not in allowed:
                out.append(f"{where}: inspection status {status!r} is not one of {', '.join(allowed)}")
            if status not in CLAIMS_READING:
                continue
            for field in ACCESS_FIELDS:
                if NOT_READ.search(str(r.get(field) or "")):
                    out.append(f"{where}: claims {status} and records {field} {r[field]!r}")
            elsewhere = refused.get(name) or refused.get(str(r.get("stable_reference") or "").strip())
            if elsewhere and not digest:
                out.append(f"{where}: claims {status}, but {elsewhere} records the source as unavailable; a later "
                           "reading names the digest of what was read")
            target = r.get("path") or exported.get(name)
            if target and shape != "snapshot":
                out += _file_problems(where, r, root / target, target)
        out += _count_problems(file, shape, document, records)
    out += _legacy_problems(missing, sizes, exceptions() if kept is None else kept)
    for path in sorted((root / "docs").rglob("*.json")):
        relative = path.relative_to(root).as_posix()
        if relative not in found and any(f'"{n}"' in path.read_text(encoding="utf-8", errors="replace")
                                         for n in STATUS_NAMES):
            out.append(f"{relative}: records an inspection status and is not a manifest acceptance/sources.py checks; "
                       "name it like one of SHAPES or add its shape")
    return out


def _count_problems(file: str, shape: str, document: dict, records: list) -> list[str]:
    out, statuses = [], [_status(shape, r) for r in records]
    whole = sum(s in WHOLE for s in statuses)
    if document.get("complete_project_inspection") and whole != len(records):
        out.append(f"{file}: claims complete inspection; {len(records) - whole} of its {len(records)} sources were not "
                   "wholly inspected")
    if "sources_read" in document and document["sources_read"] != whole:
        out.append(f"{file}: says {document['sources_read']} sources were read; its records say {whole}")
    if document.get("pack_manifest_source_count", len(records)) != len(records):
        out.append(f"{file}: says it covers {document['pack_manifest_source_count']} sources and records {len(records)}")
    if shape == "census":
        counted = {}
        for r in records:
            counted[r["filename"]] = counted.get(r["filename"], 0) + 1
        if [r["n"] for r in records] != list(range(1, len(records) + 1)):
            out.append(f"{file}: its rows are not numbered 1 to {len(records)}")
        if document["declared"] != len(records):
            out.append(f"{file}: declares {document['declared']} files and lists {len(records)}")
        if document["families"] != counted:
            out.append(f"{file}: the copies per source family do not match the listed files")
    return out


def summary(root: Path = ROOT) -> str:
    found = manifests(root)
    statuses = [_status(shape, r) for shape, d in found.values() for r in _records(shape, d)]
    return (f"{len(found)} source manifests sound: {sum(s in WHOLE for s in statuses)} sources claimed read whole, "
            f"{sum(s in CLAIMS_READING - WHOLE for s in statuses)} in part, {sum(s in UNAVAILABLE for s in statuses)} "
            "unavailable; older records without a section-10 field are listed in " + EXCEPTIONS.name)
