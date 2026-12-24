"""Each safeguard of the status crosswalk (directive asks S1.A2 and S56.A1) must fail its tests when removed.

    python scripts/ci/check_status_register_mutants.py

Mutants are applied to acceptance/registers.py and acceptance/__main__.py in a scratch copy of the repository, never
to the working tree. A mutant is caught only when tests/unit/test_status_registers.py reports a FAILED test. Exit
status 1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
R = "acceptance/registers.py"
CLI = "acceptance/__main__.py"
TESTS = "tests/unit/test_status_registers.py"
MUTANTS = [
    (R, "a claim above its evidence is not a finding",
     "                if rank(level) > rank(ceiling):\n", "                if False:\n"),
    (R, "a claim that cites nothing establishes what it states",
     'UNCITED = "DESIGNED"', 'UNCITED = "BODY_VERIFIED"'),
    (R, "a level beyond tests needs no record where the register cites none",
     "if register.cites is not None or rank(level) > rank(TEST_TIERS[-1]):", "if register.cites is not None:"),
    (R, "prose establishes what code does",
     '        return "INTEGRATED" if parts[0] != "docs" else "DESIGNED"\n    return "DESIGNED"\n',
     '        return "INTEGRATED" if parts[0] != "docs" else "DESIGNED"\n    return "INTEGRATED"\n'),
    (R, "any test establishes BODY_VERIFIED",
     "        if registry and real_process_nodes([reference], registry, root, cache):\n", "        if True:\n"),
    (R, "code establishes what a test does",
     '        return "INTEGRATED" if parts[0] != "docs"', '        return "SANDBOX_VERIFIED" if parts[0] != "docs"'),
    (R, "a file in another repository establishes a test",
     '        return "IMPLEMENTED"\n    path = _split', '        return "SANDBOX_VERIFIED"\n    path = _split'),
    (R, "a cited reference that is not there is not a finding",
     "                if problems_of[reference]:\n", "                if False:\n"),
    (R, "a missing test node resolves",
     "        return node_problem(reference, root)\n", "        return None\n"),
    (R, "a missing pointer, heading or name resolves",
     "            resolve(root, reference)\n", "            pass\n"),
    (R, "a line past the end of the file resolves",
     "        if (root / path).is_file() and last > ", "        if False and last > "),
    (R, "a glob that matches nothing resolves",
     "return None if any(root.glob(path)) else", "return None if True else"),
    (R, "a mission reference is worth nothing it does not say",
     "        return cited or [reference]\n    contract", "        return cited\n    contract"),
    (R, "a value outside the vocabulary is not a finding",
     "            if not mapped and not vocabulary.prose:\n", "            if False:\n"),
    (R, "prose that names no level is not a finding",
     "            if not mapped and register.vocabulary != NOTE:\n", "            if False:\n"),
    (R, "a status field no register covers is not a finding",
     "            if register is None:\n                finding(", "            if register is None:\n                str("),
    (R, "a file nothing can read is passed over",
     "a status file nothing can read is a finding, never a pass\n", "\n            continue\n"),
    (R, "a field the register names is not read when its name is no status word",
     "(key in named or STATUS_FIELD", "(STATUS_FIELD"),
    (R, "a negated label counts as the level stated",
     "claims.asserted(value) if rung", "[(l, r) for l, r, p in claims.PATTERNS if p.search(value)] if rung"),
    (R, "a value an enumeration gained is not reported",
     "                    for value in sorted(known - set(vocabulary.values))]",
     "                    for value in []]"),
    (R, "a rung the ladder does not have is accepted",
     "if rung is not None and rung not in LADDER]", "if False]"),
    (R, "an exception excuses any wording at its place",
     'return row["file"], row["pointer"], row["kind"], row["value"]',
     'return row["file"], row["pointer"], row["kind"], ""'),
    (R, "a stale exception stays",
     "for file, pointer, kind, value in sorted(known - seen)]", "for file, pointer, kind, value in []]"),
    (CLI, "`check` does not hold status claims",
     '        if found:\n            print("status claims are unsound:", *found, sep="\\n  ")\n            return 2\n',
     ""),
    (CLI, "`claims` exits 0 on a finding",
     "        return int(bool(found))\n", "        return 0\n"),
]


def main() -> int:
    return run(MUTANTS, TESTS, prefix="status-register-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
