"""One machine-readable founder-intent ledger, and a guard that no intent or horizon silently disappears.

Directive sections 8, 11 and 54 (asks S11.A1, S6.A3, S54.A2, S8.A2):

* ``ledger(root)`` reads every intent record in ``docs/intent/`` (JSON and Markdown) and every record table or
  field list in ``docs/FOUNDER_INTENT_LEDGER.md``, and normalizes each one to the fifteen section-11 fields through
  explicit dialect adapters (``DIALECTS``). A key no adapter claims is an error: a new field dialect has to be
  declared here before a record may use it. A field the record does not carry stays ``unresolved``; nothing is
  filled in for it.
* ``continuity(root, base)`` compares the intent ids and the ``greg/path.json`` horizon and frontier ids at a base
  git revision with the working tree. An id present at the base must still exist, or a current record must name it
  in ``supersedes``. Read through ``git show``; in CI a base that cannot be read fails closed.
* ``horizon_gaps(root)`` lists, for every horizon that is not CURRENTLY_BUILDABLE, which of the section-8 fields
  (effect, dependency chain, precursor, enabling interfaces, evidence, feasible-when, falsified-by) it lacks. A
  field is taken from the horizon itself or, labelled as such, from a frontier backcast of that horizon.

Everything here reads. It writes no record, grants nothing and changes no founder word.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Iterable

ROOT = Path(__file__).resolve().parents[1]
INTENT_DIR = "docs/intent"
LEDGER_MD = "docs/FOUNDER_INTENT_LEDGER.md"
PATH_JSON = "greg/path.json"
CONTRACT = "contracts/intent-record.schema.json"

# docs/FOUNDER_INTENT_LEDGER.md, "Required Intent Record", in its order.
LEDGER_FIELDS = ("intent_id", "statement", "source_refs", "owner", "state", "binding_scope",
                 "constitutional_constraints", "success_evidence", "failure_evidence", "dependencies", "conflicts",
                 "next_review_trigger", "supersedes", "superseded_by", "implementation_refs")
# Fields where "none" is a complete answer (nothing superseded, no conflict); every other field needs content.
NONE_IS_AN_ANSWER = frozenset({"supersedes", "superseded_by", "conflicts", "dependencies"})
LIFECYCLE_STATES = ("active", "implemented", "deferred", "superseded", "prohibited", "exploratory")
_NONE_WORDS = frozenset({"", "-", "—", "–", "none", "n/a", "none recorded", "nothing"})

# Each dialect: where it comes from, which of its keys carry a section-11 field (key -> field), and which keys it
# carries that are not section-11 fields (kept with the record, never mapped). A key that no dialect lists makes
# the record an unknown dialect. Order matters: for one field, the first dialect whose key the record carries wins.
DIALECTS: dict[str, dict] = {
    "ledger-15": {
        "origin": "docs/FOUNDER_INTENT_LEDGER.md, Required Intent Record (the fifteen fields themselves)",
        "fields": {f: f for f in LEDGER_FIELDS},
        "extra": (),
    },
    "skill-intent-schema": {
        "origin": "install-recursive-founder-intent-collaboration-protocol intent schema (title/status/source...)",
        "fields": {"status": "state", "source_location": "source_refs", "source": "source_refs",
                   "evidence_refs": "success_evidence"},
        "extra": ("title", "source_date_or_version", "authority_level", "consequence_class", "intended_outcome",
                  "rationale", "affected_systems", "unresolved_questions", "created_at", "updated_at"),
    },
    "effect-record": {
        "origin": "full-machine / polyintelligence records (exact_source_excerpt, lifecycle_state, review_trigger...)",
        "fields": {"exact_source_excerpt": "statement", "canonical_owner": "owner", "lifecycle_state": "state",
                   "authority_scope": "binding_scope", "failure_condition": "failure_evidence",
                   "tests": "success_evidence", "review_trigger": "next_review_trigger"},
        "extra": ("source_date", "intended_effect", "interpretation", "executable_interpretation",
                  "implementation_state", "named_skill", "next_gate", "founder_quotations",
                  "not_established_by_rhetoric", "success_evidence_observed", "authority_delta",
                  "verbatim_quotations", "founder_quotation_lineage", "relation_to_prior", "changed_axis"),
    },
    "gate-record": {
        "origin": "INTENT-20260930-MASTER-BUILD-GATE (constraints, source_limit, horizon_owner...)",
        "fields": {"constraints": "constitutional_constraints"},
        "extra": ("source_limit", "controlling_excerpts_whitespace_normalized", "intended_observable_effect",
                  "horizon_owner", "permanent_effects", "correction_axes", "destination_change"),
    },
    "prose-header": {
        "origin": "Markdown records written as **Field:** lines (INTENT-20261019-UPWARD-ASCENT, ledger bullets)",
        "fields": {"scope": "binding_scope"},
        "extra": (),
    },
    "record-extensions": {
        "origin": "record-specific content kept beside the fields (no section-11 meaning)",
        "fields": {},
        "extra": ("extends", "governing_transaction", "product_selection_rule", "repository_metabolism",
                  "single_bottleneck_metric", "reality_status", "clauses", "hardware_correction_2026_09_26",
                  "classification"),
    },
    "decision-record": {
        "origin": "INTENT-20261215-OPUS-MAXIMUS-ABSOLUTUM (numbered decisions, where the source is kept) and "
                  "INTENT-20261223-OPERATIONAL-EMBODIMENT (the digest the record states for its source)",
        "fields": {},
        "extra": ("decisions", "source_session", "source_preservation", "source_sha256"),
    },
}
CONTAINER_KEY = "intents"     # INTENT-20261013-GOAL-GRAVITY.json holds {"intents": [record, ...]}


def _aliases() -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = {f: [] for f in LEDGER_FIELDS}
    for name, dialect in DIALECTS.items():
        for key, field in dialect["fields"].items():
            if (key, name) not in out[field] and all(k != key for k, _ in out[field]):
                out[field].append((key, name))
    return out


ALIASES = _aliases()
KNOWN_KEYS = {key: [n for n, d in DIALECTS.items() if key in d["fields"] or key in d["extra"]]
              for d in DIALECTS.values() for key in (*d["fields"], *d["extra"])}


class LedgerError(ValueError):
    pass


def _empty(value) -> bool:
    if value is None:
        return True
    if isinstance(value, (list, tuple, dict)):
        return not value
    return str(value).strip().strip("*`").strip().rstrip(".").lower() in _NONE_WORDS


def _key(raw: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", raw.strip().strip("`*").strip().lower()).strip("_")


def normalize(raw: dict, where: str) -> dict:
    """One record in any declared dialect -> the fifteen fields, the dialects used, and what stays unresolved."""
    if not isinstance(raw, dict):
        raise LedgerError(f"{where}: a record is an object")
    unknown = sorted(k for k in raw if k not in KNOWN_KEYS)
    if unknown:
        raise LedgerError(f"{where}: keys no dialect adapter declares {unknown}; declare the dialect in "
                          f"greg/intent_ledger.py DIALECTS before a record uses it")
    fields, provenance, unresolved = {}, {}, []
    for field in LEDGER_FIELDS:
        chosen = None
        for key, dialect in ALIASES[field]:
            if key not in raw:
                continue
            if not _empty(raw[key]):
                chosen = (key, dialect, raw[key])
                break
            if field in NONE_IS_AN_ANSWER and chosen is None:
                chosen = (key, dialect, [])     # an explicit "none" answers this field; keep looking for content
        if chosen is None:
            unresolved.append(field)
            continue
        key, dialect, value = chosen
        fields[field] = value
        provenance[field] = f"{where}#{key} ({dialect})"
    if "intent_id" not in fields:
        raise LedgerError(f"{where}: a record without an intent_id cannot be tracked")
    dialects = sorted({d for k in raw for d in KNOWN_KEYS[k]})
    return {"intent_id": str(fields["intent_id"]).strip().strip("`"), "fields": fields, "provenance": provenance,
            "unresolved": unresolved, "dialects": dialects, "where": where}


# -- record discovery: one reader, so the working tree and a git revision are read the same way ---------------------

Reader = Callable[[str], "str | None"]
Lister = Callable[[str], "list[str]"]


def _fs(root: Path) -> tuple[Reader, Lister]:
    def read(rel: str):
        p = root / rel
        return p.read_text(encoding="utf-8") if p.is_file() else None

    def listdir(rel: str):
        p = root / rel
        return sorted(x.name for x in p.iterdir() if x.is_file()) if p.is_dir() else []
    return read, listdir


def _read_only_git(root: Path, *args) -> subprocess.CompletedProcess:
    """git through greg.capabilities.read_only_git: no hook, fsmonitor or filter driver the repository's config names
    runs, no global or system config is read, and git is found on /usr/bin:/bin, not the ambient PATH."""
    import tempfile
    from greg.capabilities import read_only_git
    with tempfile.TemporaryDirectory(prefix="greg-intents-") as home:
        return read_only_git(root, *args, home=Path(home), timeout=60)


def _git(root: Path, rev: str) -> tuple[Reader, Lister]:
    def run(*args):
        return _read_only_git(root, *args)

    def read(rel: str):
        r = run("show", f"{rev}:{rel}")
        return r.stdout if r.returncode == 0 else None

    def listdir(rel: str):
        r = run("ls-tree", "--name-only", f"{rev}:{rel}")
        return sorted(r.stdout.split()) if r.returncode == 0 else []
    return read, listdir


_TABLE_ROW = re.compile(r"^\|(.+)\|\s*$")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in _TABLE_ROW.match(line).group(1).split("|")]


_BULLET = re.compile(r"^- (?:\*\*)?([A-Za-z_ ]+?)(?::\*\*|\*\*:|:)\s*(.*)$")


def _heading_above(lines: list[str], i: int) -> str | None:
    """The record id of a `## INTENT-...` heading directly above line i (only blank lines between)."""
    for back in range(i - 1, -1, -1):
        if not lines[back].strip():
            continue
        h = re.match(r"^#+ (INTENT-[A-Za-z0-9-]+)\s*$", lines[back])
        return h.group(1) if h else None
    return None


def _md_records(text: str, where: str) -> list[dict]:
    """Field tables, column tables, `- field:` lists and `**Field:**` lines, as raw key -> value records."""
    lines = text.splitlines()
    records: list[dict] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if _TABLE_ROW.match(line):
            block = []
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                block.append(_cells(lines[i]))
                i += 1
            head = [_key(c) for c in block[0]]
            rows = [r for r in block[1:] if not all(set(c) <= set("-: ") for c in r)]
            if head[:1] == ["field"] and len(head) == 2:                       # | `field` | value |
                rec = {_key(r[0]): r[1] for r in rows if len(r) >= 2}
                if "intent_id" in rec:
                    records.append(rec)
            elif head[:1] == ["required_field"] and len(head) >= 2:            # | Required field | ID | ID |
                for col, ident in enumerate(block[0][1:], start=1):
                    rec = {"intent_id": ident}
                    rec.update({_key(r[0]): r[col] for r in rows if len(r) > col})
                    records.append(rec)
            continue
        m = _BULLET.match(line)
        heading = _heading_above(lines, i) if m and line.startswith("- **") else None
        if m and (_key(m.group(1)) == "intent_id" or heading):
            rec = {} if _key(m.group(1)) == "intent_id" else {"intent_id": heading}
            key = None
            while i < len(lines):
                item = _BULLET.match(lines[i])
                if item:
                    key = _key(item.group(1))
                    rec[key] = item.group(2).strip()
                elif key and lines[i].startswith("  ") and lines[i].strip():
                    rec[key] += " " + lines[i].strip()
                else:
                    break
                i += 1
            if "intent_id" in rec:
                records.append(rec)
            continue
        i += 1
    if not records:                                                           # **Owner:** header lines
        head = re.match(r"^# (INTENT-[A-Za-z0-9-]+)", text)
        if head:
            rec = {"intent_id": head.group(1)}
            for m in re.finditer(r"^\*\*([A-Za-z ]+):\*\*\s*(.+?)\s*$", text, re.M):
                rec[_key(m.group(1))] = m.group(2)
            quote = re.search(r"## 1\. Founder statement, verbatim\s*\n\s*\n((?:> .*\n?)+)", text)
            if quote:
                rec["statement"] = " ".join(l[2:] for l in quote.group(1).splitlines())
            records.append(rec)
    return records


def _raw_records(read: Reader, listdir: Lister) -> list[tuple[str, int, dict]]:
    """(where, precedence, raw) for every record form: JSON records, then docs/intent Markdown, then the ledger."""
    out = []
    for name in listdir(INTENT_DIR):
        rel = f"{INTENT_DIR}/{name}"
        if name.endswith(".json"):
            try:
                data = json.loads(read(rel) or "")
            except ValueError as exc:
                raise LedgerError(f"{rel}: not JSON ({exc})") from None
            if isinstance(data, dict) and set(data) == {CONTAINER_KEY}:
                out += [(f"{rel}[{n}]", 0, r) for n, r in enumerate(data[CONTAINER_KEY])]
            else:
                out.append((rel, 0, data))
        elif name.endswith(".md") and name.startswith("INTENT-"):
            out += [(rel, 1, r) for r in _md_records(read(rel) or "", rel)]
    text = read(LEDGER_MD)
    if text:
        out += [(LEDGER_MD, 2, r) for r in _md_records(text, LEDGER_MD)]
    return out


def ledger(root: Path = ROOT, *, read: Reader | None = None, listdir: Lister | None = None) -> dict:
    """Every intent, one normalized record per id; forms of one intent merge field by field in precedence order."""
    if read is None:
        read, listdir = _fs(Path(root))
    forms: dict[str, list[dict]] = {}
    errors = []
    for where, rank, raw in _raw_records(read, listdir):
        try:
            rec = normalize(raw, where)
        except LedgerError as exc:
            errors.append(str(exc))
            continue
        rec["rank"] = rank
        if where.endswith(".json") and rec["intent_id"] != Path(where).stem:
            errors.append(f"{where}: intent_id {rec['intent_id']} differs from its file name")
        forms.setdefault(rec["intent_id"], []).append(rec)
    intents = {}
    for ident, recs in sorted(forms.items()):
        recs.sort(key=lambda r: r["rank"])
        fields, provenance = {}, {}
        for field in LEDGER_FIELDS:
            for r in recs:
                if field in r["fields"]:
                    fields[field], provenance[field] = r["fields"][field], r["provenance"][field]
                    break
        unresolved = [f for f in LEDGER_FIELDS if f not in fields]
        state = str(fields.get("state", "")).strip().strip("*`").lower()
        lifecycle = next((s for s in LIFECYCLE_STATES if state.startswith(s)), None)
        intents[ident] = {"intent_id": ident, "fields": fields, "provenance": provenance, "unresolved": unresolved,
                          "lifecycle_state": lifecycle,
                          "forms": [{"where": r["where"], "dialects": r["dialects"]} for r in recs]}
    return {"intents": intents, "errors": errors, "fields": list(LEDGER_FIELDS), "dialects": sorted(DIALECTS),
            "authority_created": False}


def contract_errors(report: dict, root: Path = ROOT) -> list[str]:
    """Every normalized record against contracts/intent-record.schema.json."""
    from jsonschema import Draft202012Validator
    contract = Path(root) / CONTRACT
    validator = Draft202012Validator(json.loads((contract if contract.is_file() else ROOT / CONTRACT).read_text()))
    return [f"{ident}: {err.message}" for ident, rec in report["intents"].items()
            for err in validator.iter_errors(rec)]


def unresolved_fields(report: dict) -> dict[str, list[str]]:
    return {i: r["unresolved"] for i, r in report["intents"].items() if r["unresolved"]}


# -- horizons (section 8) -------------------------------------------------------------------------------------------

HORIZON_FIELDS = ("effect", "dependency_chain", "precursor", "enabling_interfaces", "evidence", "feasible_when",
                  "falsified_by")
# section-8 field -> (keys on the horizon itself, keys on a frontier backcast of that horizon)
_HORIZON_SOURCES = {
    "effect": (("intended_effect",), ("destination",)),
    "dependency_chain": (("prerequisite", "dependencies"), ("dependencies",)),
    "precursor": (("nearest_precursor",), ("current_precursor",)),
    "enabling_interfaces": (("enabling_interfaces",), ()),
    "evidence": (("current_reality", "activation_evidence"), ("gate_crossing_evidence",)),
    "feasible_when": (("feasible_when", "prerequisite"), ("activation_condition",)),
    "falsified_by": (("falsified_by",), ("nearest_falsifiable_experiment",)),
}


def horizon_gaps(root: Path = ROOT, data: dict | None = None) -> dict[str, list[str]]:
    """For each horizon that is not CURRENTLY_BUILDABLE, the section-8 fields it lacks (horizon or its backcasts)."""
    if data is None:
        data = json.loads((Path(root) / PATH_JSON).read_text())
    backcasts: dict[str, list[dict]] = {}
    for item in data.get("frontier_backcasts") or []:
        backcasts.setdefault(item.get("horizon"), []).append(item)
    gaps = {}
    for horizon in data.get("horizons") or []:
        if horizon.get("feasibility") == "CURRENTLY_BUILDABLE":
            continue
        missing = []
        for field, (own, derived) in _HORIZON_SOURCES.items():
            if any(not _empty(horizon.get(k)) for k in own):
                continue
            if any(not _empty(b.get(k)) for b in backcasts.get(horizon["id"], []) for k in derived):
                continue
            missing.append(field)
        if missing:
            gaps[horizon["id"]] = missing
    return gaps


# -- continuity (sections 6 and 54) ---------------------------------------------------------------------------------

def _path_ids(read: Reader) -> dict[str, set]:
    text = read(PATH_JSON)
    if not text:
        return {"horizons": set(), "frontier_backcasts": set(), "supersedes": set()}
    data = json.loads(text)
    named = set()
    for item in (*(data.get("horizons") or []), *(data.get("frontier_backcasts") or [])):
        sup = item.get("supersedes") or []
        named |= set([sup] if isinstance(sup, str) else sup)
    return {"horizons": {h["id"] for h in data.get("horizons") or []},
            "frontier_backcasts": {f["id"] for f in data.get("frontier_backcasts") or []},
            "supersedes": named}


def snapshot(read: Reader, listdir: Lister) -> dict:
    """Ids present at one point in history. Records a broken base cannot parse are reported, not guessed."""
    report = ledger(read=read, listdir=listdir)
    paths = _path_ids(read)
    supersedes_text = " ".join(json.dumps(r["fields"].get("supersedes", "")) for r in report["intents"].values())
    # Ids are read from the raw records too, so a record an adapter cannot parse still counts as present.
    raw_ids = {str(raw.get("intent_id")).strip().strip("`") for _, _, raw in _raw_records(read, listdir)
               if isinstance(raw, dict) and raw.get("intent_id")}
    return {"intents": set(report["intents"]) | raw_ids, "horizons": paths["horizons"],
            "frontier_backcasts": paths["frontier_backcasts"], "supersedes_text": supersedes_text,
            "path_supersedes": paths["supersedes"], "errors": report["errors"]}


class ContinuityUnavailable(RuntimeError):
    pass


def resolve_base(root: Path, base: str | None = None, *, ci: bool = False) -> str:
    """Base revision: explicit > GREG_CONTINUITY_BASE > (CI) merge-base with GITHUB_BASE_REF or HEAD~1 > HEAD."""
    base = base or os.environ.get("GREG_CONTINUITY_BASE") or None

    def git(*args):
        return _read_only_git(root, *args)
    if base is None and ci:
        target = os.environ.get("GITHUB_BASE_REF")
        if target:
            r = git("merge-base", "HEAD", f"origin/{target}")
            if r.returncode != 0:
                raise ContinuityUnavailable(f"no merge-base with origin/{target}; fetch the history (fetch-depth: 0)")
            base = r.stdout.strip()
        else:
            base = "HEAD~1"
    base = base or "HEAD"
    r = git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
    if r.returncode != 0:
        shallow = git("rev-parse", "--is-shallow-repository").stdout.strip() == "true"
        raise ContinuityUnavailable(f"base revision {base!r} is not readable"
                                    + (" (shallow clone; fetch the history)" if shallow else ""))
    return r.stdout.strip()


def continuity(root: Path = ROOT, base: str = "HEAD") -> dict:
    """Ids at ``base`` that are gone from the working tree with no current record superseding them."""
    root = Path(root)
    before = snapshot(*_git(root, base))
    now = snapshot(*_fs(root))
    lost = []
    for kind in ("intents", "horizons", "frontier_backcasts"):
        for ident in sorted(before[kind] - now[kind]):
            if ident in now["path_supersedes"] or re.search(rf"(?<![A-Za-z0-9-]){re.escape(ident)}(?![A-Za-z0-9-])",
                                                             now["supersedes_text"]):
                continue
            lost.append({"kind": kind, "id": ident})
    return {"base": base, "lost": lost, "counts": {k: [len(before[k]), len(now[k])]
                                                  for k in ("intents", "horizons", "frontier_backcasts")},
            "errors": now["errors"], "ok": not lost and not now["errors"]}


# -- one entry point ------------------------------------------------------------------------------------------------

def check(root: Path = ROOT, *, base: str | None = None, ci: bool = False) -> dict:
    root = Path(root)
    report = ledger(root)
    out = {"intents": len(report["intents"]), "errors": report["errors"] + contract_errors(report, root),
           "unresolved_fields": unresolved_fields(report), "horizon_gaps": horizon_gaps(root),
           "authority_created": False}
    try:
        out["continuity"] = continuity(root, resolve_base(root, base, ci=ci))
    except ContinuityUnavailable as exc:
        out["continuity"] = {"unavailable": str(exc), "ok": not ci}
    out["ok"] = not out["errors"] and out["continuity"]["ok"]
    return out


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m greg.intent_ledger", description=__doc__.splitlines()[0])
    parser.add_argument("--base", help="git revision to compare with (default GREG_CONTINUITY_BASE, CI merge-base, HEAD)")
    parser.add_argument("--ci", action="store_true", default=os.environ.get("CI") == "true",
                        help="fail closed when the base revision cannot be read")
    parser.add_argument("--root", default=str(ROOT))
    args = parser.parse_args(list(argv) if argv is not None else None)
    result = check(Path(args.root), base=args.base, ci=args.ci)
    print(json.dumps(result, indent=1, default=sorted))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
