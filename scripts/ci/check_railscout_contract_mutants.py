"""Each clause of GREG's consumer contract with RailScout and WealthMachine must fail its unit tests when removed (gaps G.G6, L.G2).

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
     'return manifest, _contracted(_organ(_RAILSCOUT, manifest,',
     'return manifest, (lambda receipt, _: receipt)(_organ(_RAILSCOUT, manifest,'),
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
    (VENTURES, "a market field may be of another type",
     '                     if f in market and not isinstance(market[f], k)]', '                     if False]'),
    (VENTURES, "a missing-evidence name may be of another type",
     'if isinstance(appraisal.get("missing"), list) and not isinstance(item, str)]', 'if False]'),
    (VENTURES, "a counterexample may lack its excerpt",
     '    if counter and not (isinstance(counter, dict)', '    if False and not (isinstance(counter, dict)'),
    (VENTURES, "the engine's answer is taken without the contract",
     '    problems = wealthmachine_assessment_problems(assessment, packet)\n    if problems:',
     '    problems = []\n    if problems:'),
    (VENTURES, "the appraiser takes a stored assessment without the contract",
     '        problems = wealthmachine_assessment_problems(inputs["assessment"], inputs["packet"])\n        if problems:',
     '        problems = []\n        if problems:'),
    (VENTURES, "an assessment field may be missing",
     """            problems.append(f"{field} is missing or not a {getattr(kind, '__name__', 'number')}")""", '            pass'),
    (VENTURES, "a bool counts as a score",
     '        if not isinstance(value, kind) or (isinstance(value, bool) and kind is not bool):',
     '        if not isinstance(value, kind):'),
    (VENTURES, "an adversarial case may lack a field",
     '                     if not isinstance(case, dict) or not isinstance(case.get(f), str)]',
     '                     if False]'),
    (VENTURES, "an assessment of another packet passes",
     '            and assessment["opportunity_packet_id"] != packet.get("id"):', '            and False:'),
    (VENTURES, "a stored receipt the memo cannot be rendered from raises",
     '    except (KeyError, TypeError, ValueError, AttributeError) as exc:', '    except ZeroDivisionError as exc:'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="greg-railscout-contract-mutants-"))
