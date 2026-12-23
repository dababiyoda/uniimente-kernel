"""Each clause of GREG's consumer contract with RailScout must fail its unit tests when removed (gaps G.G6, L.G2).

    python scripts/ci/check_railscout_contract_mutants.py

Mutants are applied to greg/ventures.py in a scratch copy of the repository, never to the working tree; a mutant is
caught only when tests/unit/test_greg_railscout_contract.py reports a FAILED test (an import or collection error does
not count). Exit status 1 if any mutant survives or no longer applies. Run by .github/workflows/railscout-consumer.yml.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

VENTURES = "greg/ventures.py"
TESTS = "tests/unit/test_greg_railscout_contract.py"
MUTANTS = [
    (VENTURES, "assess takes the organ's receipt without the contract",
     '    receipt = _contracted(_organ(_RAILSCOUT, manifest,', '    receipt = (_organ(_RAILSCOUT, manifest,'),
    (VENTURES, "the appraiser takes a stored receipt without the contract",
     '        problems = railscout_receipt_problems(inputs["railscout"], manifest)\n        if problems:',
     '        problems = []\n        if problems:'),
    (VENTURES, "a top-level appraisal field may be missing",
     '            problems.append(f"appraisal.{field} is missing or not a {kind.__name__}")', '            pass'),
    (VENTURES, "a failure or candidate subfield may be missing",
     '            problems.append(f"appraisal.{name}.{field} is missing or not a {kind.__name__}")', '            pass'),
    (VENTURES, "a claim field may be missing",
     '                     if not isinstance(claim.get(f), k) or isinstance(claim.get(f), bool)]',
     '                     if False]'),
    (VENTURES, "a bool counts as a byte offset",
     '                     if not isinstance(claim.get(f), k) or isinstance(claim.get(f), bool)]',
     '                     if not isinstance(claim.get(f), k)]'),
    (VENTURES, "a source field may be missing",
     '                     for f, k in _SOURCE_FIELDS.items() if not isinstance(source.get(f), k)]',
     '                     for f, k in _SOURCE_FIELDS.items() if False]'),
    (VENTURES, "a claim may cite a source the appraisal does not list",
     '        if isinstance(claim.get("source_id"), str) and claim["source_id"] not in source_ids:',
     '        if False:'),
    (VENTURES, "an empty source list passes",
     '    if isinstance(appraisal.get("sources"), list) and not sources:', '    if False:'),
    (VENTURES, "a versioned receipt need not carry its manifest",
     '        if "manifest" not in receipt:\n            problems.append',
     '        if False:\n            problems.append'),
    (VENTURES, "a receipt for another manifest passes",
     '        elif manifest is not None and receipt["manifest"] != manifest:', '        elif False:'),
    (VENTURES, "the digest need not cover the manifest and appraisal",
     '                != digest:\n            problems.append', '                == "never":\n            problems.append'),
    (VENTURES, "a malformed digest passes",
     '    if not (isinstance(digest, str) and len(digest) == 64', '    if not (True or isinstance(digest, str)'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="greg-railscout-contract-mutants-"))
