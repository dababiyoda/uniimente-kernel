"""Does a deliberation record answer every item directive section 65 names for its two passes?

The founder's validator (tools/collaboration_protocol, bytes pinned) checks that a record has two passes. It does not
check that Pass 1 tested the thirteen named criteria or that Pass 2 looked for the twenty-one named risks. This does.
The item names are read from the directive source on every run; there is no second copy of the list to drift.

    python tools/deliberation_coverage.py --template        # an empty block to paste into pass_1 and pass_2
    python tools/deliberation_coverage.py RECORD.json ...   # check these records
    python tools/deliberation_coverage.py                   # check every record in the tree

The block is ``pass_1.coverage`` and ``pass_2.coverage`` (the validator refuses an unknown top-level field). Each item is
``{"finding": <sentence>, "reference": <entry>}`` or ``{"not_applicable": <reason>}``. An entry is written ``pass_1.D1``,
``pass_2.W1`` (an advantage, disadvantage or weakness id), ``pass_1.comparisons.baseline``,
``pass_2.residual_risks[0]``, ``evidence[0]`` or ``counterevidence[0]``.

It is required of a record whose file name is dated 2027-01-05 or later, or holds no valid date. A record that carries
a block anyway is checked in full. Exit 0: all pass; 1: a record is refused; 2: the directive cannot be read as expected.
It reads files only. It cannot tell a true finding from a false one: that is for the reviewer.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIRECTIVE = "docs/intent/sources/OPUS-MAXIMUS-MASTER-BUILD-DIRECTIVE-2026-10-28-source.md"
HEADING = "65. EXACTLY TWO CONSTITUTIONAL STRENGTHENING PASSES"
REQUIRED_FROM = date(2027, 1, 5)
# Records with no date in their file name that were tracked before this rule. A new undated record is not on this list,
# so it must carry the block. The list only shrinks (tests/unit/test_deliberation_coverage.py pins it).
UNDATED_BEFORE_THE_RULE = frozenset({
    "docs/collaboration/deliberation-goal-chase-attention.json",
    "docs/collaboration/deliberation-goal-chase-v0.json",
    "docs/decisions/SR001-COMPAT-01.json",
    "docs/evidence/greg-transfer/2026-10-28/deliberation.json",
    "docs/evidence/greg-whole-output-judgment/2026-10-28/deliberation.json",
    "docs/evidence/organ-staffing-figures-2026-10-28/deliberation.json",
    "docs/evidence/pending-construction-realization-2026-10-23/deliberation.json",
})
# "Not applicable" is no answer to these: every decision has an intent, evidence, an authority effect and a way back.
ALWAYS_ANSWERED = frozenset({"founder-intent fidelity", "evidence quality", "hidden authority", "inability to reverse"})
MIN_OWN_WORDS = 5
# Words that say an item was looked at without saying what was found.
STOCK = frozenset("""
a an all also and any are as at be been by can checked complete completed concern concerns considered decision design
does done during evaluated examined fine for found from good has have here identified in is issue issues it item its
looked low material minimal n na no none not nothing of ok okay on or our pass passes problem problems record relevant
review reviewed risk risks satisfactory see seen significant so tbd tested that the there this to todo todos under was
we were will with acceptable addressed adequate applicable applies apply assessed criterion
about anything appear appears area aspect carefully correct correctly entirely everything excellent expected fully
generally great looks meets normal nothing overall particular perfectly properly quite robust satisfied solid
something sound stand stands standard strong sufficient sufficiently team thoroughly totally usual very well whatsoever
""".split())
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
VALIDATOR_SCHEMA = "tools/collaboration_protocol/references/deliberation-schema.json"


class DirectiveError(ValueError):
    """The directive source does not hold section 65 in the shape this reads."""


def named_items(text: str) -> dict[str, list[str]]:
    """The bullets under "Compare:", "Test:" and "Look for:" in section 65. Every copy in the source must agree."""
    copies = []
    lines = [line.strip() for line in text.splitlines()]
    for start in (i for i, line in enumerate(lines) if line == HEADING):
        lists: dict[str, list[str]] = {}
        label = None
        for line in lines[start + 1:]:
            if re.match(r"\d+\. [A-Z]{2}", line):   # the next section's heading
                break
            if line.startswith("* ") and label:
                lists.setdefault(label, []).append(line[2:].rstrip(";.").strip())
            elif line:
                label = line[:-1] if line in ("Compare:", "Test:", "Look for:") else None
        copies.append(lists)
    if not copies or any(copy != copies[0] for copy in copies):
        raise DirectiveError(f"section 65 is missing from {DIRECTIVE}, or its copies disagree")
    for label in ("Compare", "Test", "Look for"):
        items = copies[0].get(label, [])
        if not items or len(set(items)) != len(items):
            raise DirectiveError(f"section 65 has no usable {label!r} list in {DIRECTIVE}")
    return copies[0]


def required_items(root: Path = ROOT) -> dict[str, list[str]]:
    try:
        found = named_items((root / DIRECTIVE).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        raise DirectiveError(f"cannot read {DIRECTIVE}: {exc}") from exc
    return {"pass_1": found["Test"], "pass_2": found["Look for"]}


def is_required(rel: str) -> bool:
    """Whether a record at this path must carry the block. The latest valid date in the file name decides."""
    if rel in UNDATED_BEFORE_THE_RULE:
        return False
    dates = []
    for y, m, d in re.findall(r"(?<!\d)(20\d\d)-?(\d\d)-?(\d\d)(?!\d)", Path(rel).name):
        try:
            dates.append(date(int(y), int(m), int(d)))
        except ValueError:
            continue
    return not dates or max(dates) >= REQUIRED_FROM


def _as_dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _as_list(value) -> list:
    return value if isinstance(value, list) else []


def references(record: dict) -> set[str]:
    """Every entry a finding may point at. The coverage block itself is not one."""
    out = set()
    for name, lists in (("pass_1", ("advantages", "disadvantages")), ("pass_2", ("new_weaknesses",))):
        for entry in (e for key in lists for e in _as_list(_as_dict(record.get(name)).get(key))):
            if isinstance(_as_dict(entry).get("id"), str):
                out.add(f"{name}.{entry['id']}")
    for key, value in _as_dict(_as_dict(record.get("pass_1")).get("comparisons")).items():
        if isinstance(value, str) and value.strip():
            out.add(f"pass_1.comparisons.{key}")
    for prefix, entries in (("pass_2.residual_risks", _as_dict(record.get("pass_2")).get("residual_risks")),
                            ("evidence", record.get("evidence")), ("counterevidence", record.get("counterevidence"))):
        out.update(f"{prefix}[{i}]" for i, entry in enumerate(_as_list(entries)) if entry)
    return out


def own_words(text: str, item: str) -> frozenset[str]:
    """The words of a finding that are neither the item's own name nor stock phrases."""
    def words(value: str) -> set[str]:
        shown = "".join(c for c in unicodedata.normalize("NFKC", value) if unicodedata.category(c) != "Cf")
        return set(re.findall(r"[^\W\d_]+", shown.casefold()))       # an invisible character does not split a word
    return frozenset(words(text) - words(item) - STOCK)


def coverage_errors(record, items: dict[str, list[str]]) -> list[str]:
    if not isinstance(record, dict):
        return ["the record is not a JSON object"]
    errors = []
    if not _as_list(record.get("evidence")):
        errors.append("evidence: empty, so no finding on evidence quality can rest on anything")
    known = references(record)
    seen: dict[frozenset, str] = {}
    for name, wanted in items.items():
        block = _as_dict(record.get(name)).get("coverage")
        if not isinstance(block, dict):
            errors.append(f"{name}.coverage: missing or not an object "
                          "(python tools/deliberation_coverage.py --template prints one)")
            continue
        errors += [f"{name}.coverage: {item!r} is missing" for item in wanted if item not in block]
        errors += [f"{name}.coverage: {key[:80]!r} is not an item section 65 names" for key in block if key not in wanted]
        answers = {item: block[item] for item in wanted if item in block}
        for item, answer in answers.items():
            where = f"{name}.coverage[{item!r}]"
            keys = set(answer) if isinstance(answer, dict) else set()
            if keys not in ({"finding", "reference"}, {"not_applicable"}):
                errors.append(f"{where}: needs exactly finding and reference, or exactly not_applicable")
                continue
            if "not_applicable" in keys and item in ALWAYS_ANSWERED:
                errors.append(f"{where}: always needs a finding; not_applicable is refused")
            text = answer.get("finding", answer.get("not_applicable"))
            own = own_words(text, item) if isinstance(text, str) else frozenset()
            if len(own) < MIN_OWN_WORDS:
                errors.append(f"{where}: empty or boilerplate; say what is true of this decision")
            elif own in seen:
                errors.append(f"{where}: the same text as {seen[own]}")
            else:
                seen[own] = where
            if "reference" in keys and not (isinstance(answer["reference"], str) and answer["reference"] in known):
                errors.append(f"{where}: reference {str(answer['reference'])[:80]!r} names no entry in this record")
        if answers and all("not_applicable" in _as_dict(answer) for answer in answers.values()):
            errors.append(f"{name}.coverage: every item is not_applicable, so the pass examined nothing")
    return errors


def carries_block(record) -> bool:
    return any("coverage" in _as_dict(_as_dict(record).get(name)) for name in ("pass_1", "pass_2"))


def _no_duplicates(pairs: list) -> dict:
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a key appears twice in one object")
    return out


def check(path: Path, rel: str, items: dict[str, list[str]]) -> list[str] | None:
    """The refusals for one record; an empty list when it passes; None when it is exempt and carries no block."""
    applies = is_required(rel)
    try:
        text = path.read_text(encoding="utf-8")
        applies = applies or carries_block(json.loads(text))
        if not applies:
            return None
        record = json.loads(text, object_pairs_hook=_no_duplicates)
    except (OSError, ValueError, RecursionError) as exc:
        return [f"cannot be read as a record: {type(exc).__name__}: {exc}"] if applies else None
    return coverage_errors(record, items)


def find_records(root: Path = ROOT) -> list[str]:
    """Every record in the tree: a JSON file named deliberation*, or one whose top level has pass_1 and pass_2.

    The same rule as tests/unit/test_deliberation_records.py, which asserts what the validator accepts."""
    found = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(set(dirs) - SKIP_DIRS)
        for name in sorted(files):
            path = Path(folder, name)
            rel = path.relative_to(root).as_posix()
            if path.suffix.lower() != ".json" or rel == VALIDATOR_SCHEMA:
                continue
            if name.lower().startswith("deliberation"):
                found.append(rel)
                continue
            try:
                text = path.read_text(encoding="utf-8")
                if '"pass_1"' in text and '"pass_2"' in text and {"pass_1", "pass_2"} <= set(_as_dict(json.loads(text))):
                    found.append(rel)
            except (OSError, ValueError, RecursionError):
                continue
    return sorted(found)


def template(items: dict[str, list[str]]) -> dict:
    return {name: {"coverage": {item: {"finding": "", "reference": ""} for item in wanted}}
            for name, wanted in items.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that deliberation records answer every item of directive section 65.")
    parser.add_argument("records", nargs="*", help="records to check (default: every record in the tree)")
    parser.add_argument("--template", action="store_true", help="print an empty coverage block and exit")
    args = parser.parse_args(argv)
    try:
        items = required_items()
    except DirectiveError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.template:
        print(json.dumps(template(items), indent=1))
        return 0
    counts = {"PASS": 0, "EXEMPT": 0, "REFUSED": 0}
    for given in args.records or find_records():
        # Not resolve(): a new record that is a link to an old one is judged by its own name.
        path = Path(os.path.abspath(given if args.records else ROOT / given))
        rel = path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name
        errors = check(path, rel, items)
        verdict = "EXEMPT" if errors is None else "REFUSED" if errors else "PASS"
        counts[verdict] += 1
        if args.records or verdict != "EXEMPT":
            print(f"{verdict} {rel}")
        for error in errors or []:
            print(f"  - {error}")
    print(", ".join(f"{n} {verdict.lower()}" for verdict, n in counts.items()))
    return int(bool(counts["REFUSED"]))


if __name__ == "__main__":
    raise SystemExit(main())
