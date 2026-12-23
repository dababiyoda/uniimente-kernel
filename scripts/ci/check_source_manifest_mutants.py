"""Each safeguard of the source-manifest validator (directive ask S10.A1) must fail its tests when removed.

    python scripts/ci/check_source_manifest_mutants.py

Mutants are applied to acceptance/sources.py and acceptance/__main__.py in a scratch copy of the repository, never to
the working tree. A mutant is caught only when tests/unit/test_source_manifests.py reports a FAILED test. Exit status
1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
S = "acceptance/sources.py"
CLI = "acceptance/__main__.py"
TESTS = "tests/unit/test_source_manifests.py"
MUTANTS = [
    (S, "a missing field is not a problem",
     "                missing.setdefault((file, field), []).append(name)\n", "                pass\n"),
    (S, "a blank or null field is an answer",
     "        return value is not None and not (isinstance(value, str) and not value.strip())\n",
     "        return value != 'absent'\n"),
    (S, "an exception covers records added later",
     "if len(found.get(key, [])) == sizes.get(key[0]) == entry[\"count\"] else None", "if True else None"),
    (S, "an exception stays after its record is repaired",
     "sorted(names) != sorted(found.get(key, []))", "not set(found.get(key, [])) <= set(names)"),
    (S, "any inspection status is accepted",
     "            if status not in allowed:\n", "            if False:\n"),
    (S, "an inaccessible source may be claimed read",
     'if NOT_READ.search(str(r.get(field) or "")):', "if False:"),
    (S, "a source recorded unavailable elsewhere may be claimed read",
     "            if elsewhere and not digest:\n", "            if False:\n"),
    (S, "a digest is not compared with the file",
     "    if record.get(\"sha256\") and hashlib", "    if False and hashlib"),
    (S, "a size is not compared with the file",
     "    if size is not None and size != len(data):\n", "    if False:\n"),
    (S, "a named file that is gone is not a problem",
     '        return [f"{where}: {name} is not in this tree"]\n', "        return []\n"),
    (S, "the name a source was exported under is not followed to its file",
     "target = r.get(\"path\") or exported.get(name)", "target = r.get(\"path\")"),
    (S, "an exported file is not compared with its manifest",
     '            if shape == "snapshot":\n                out +=', '            if False:\n                out +='),
    (S, "a malformed digest is accepted",
     'if digest is not None and not re.fullmatch', 'if False and not re.fullmatch'),
    (S, "a source may be recorded twice",
     "            if identity in seen:\n", "            if False:\n"),
    (S, "complete inspection may be claimed over unread sources",
     'if document.get("complete_project_inspection") and whole != len(records):', "if False:"),
    (S, "a partial inspection counts as a whole one",
     'WHOLE = {"inspected", "READ"}', 'WHOLE = {"inspected", "READ", "partially_inspected"}'),
    (S, "the count of sources read is not checked",
     'if "sources_read" in document and document["sources_read"] != whole:', "if False:"),
    (S, "the count of sources covered is not checked",
     'if document.get("pack_manifest_source_count", len(records)) != len(records):', "if False:"),
    (S, "the census numbering is not checked",
     'if [r["n"] for r in records] != list(range(1, len(records) + 1)):', "if False:"),
    (S, "the census total is not checked", 'if document["declared"] != len(records):', "if False:"),
    (S, "the census families are not checked", 'if document["families"] != counted:', "if False:"),
    (S, "a manifest of an unknown shape is passed over",
     "        if relative not in found and any(", "        if False and any("),
    (CLI, "`check` does not read the source manifests",
     "        found = sources.problems()\n", "        found = []\n"),
]


def main() -> int:
    return run(MUTANTS, TESTS, prefix="source-manifest-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
