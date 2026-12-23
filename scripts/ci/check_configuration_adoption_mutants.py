"""Each safeguard of founder configuration adoption (acceptance J.G9) must fail its tests when removed.

    python scripts/ci/check_configuration_adoption_mutants.py

Mutants are applied to greg/cognition/adoption.py, its seams and greg/founder.py in a scratch copy of the repository,
never to the working tree. A mutant is caught only when tests/unit/test_greg_configuration_adoption.py reports a
FAILED test. Exit status 1 if any mutant survives or no longer applies.
"""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
ADOPTION = "greg/cognition/adoption.py"
BODY = "greg/body.py"
CORTEX = "greg/cognition/cortex.py"
FOUNDER = "greg/founder.py"
TESTS = "tests/unit/test_greg_configuration_adoption.py"
MUTANTS = [
    (ADOPTION, "a rejected configuration can be adopted",
     '_need(r.get("decision") == "RETAIN",', '_need(True,'),
    (ADOPTION, "a record changed after the signature is honoured",
     "_need(sha256 is None or found == sha256,", "_need(True,"),
    (ADOPTION, "the signed configuration need not be the retained one",
     "_need(digest(candidate) == configuration,", "_need(True,"),
    (ADOPTION, "the record may be about another capability",
     '_need(capability_id == f"cognition.{family}",', '_need(True,'),
    (ADOPTION, "a record outside the evidence directory is read",
     "_need(root in path.parents and path.is_file(),", "_need(path.is_file() or not path.exists(),"),
    (ADOPTION, "a self-contradicting record is accepted",
     '_need(change["to"] == candidate and', '_need(True or'),
    (ADOPTION, "a stale incumbent is accepted",
     "_need(digest(incumbent) == pinned,", "_need(True,"),
    (ADOPTION, "the held-out numbers are not checked",
     "_need(all(type(v) is int and v >= 0 for v in (wins, losses, n)) and wins + losses <= n",
     "_need(True or wins + losses <= n"),
    (ADOPTION, "an unrecorded or authority-claiming cycle is accepted",
     '_need(r.get("authority_created") is False and r["execution"]["recorded"] is True,', '_need(True,'),
    (ADOPTION, "the freeze need not match",
     '_need(f["target"] == r["target"] and', '_need(True or'),
    (ADOPTION, "an unwatchable target is adopted",
     '_need(r["target"] in LATER_CASES,', '_need(True,'),
    (ADOPTION, "a second adoption stacks on the first",
     "    _need(not active, f", "    _need(True, f"),
    (ADOPTION, "a rolled-back configuration keeps answering",
     'adopted = a["state"] != "ROLLED_BACK"', 'adopted = True'),
    (ADOPTION, "a changed genome keeps the old adoption",
     '    return EVOLVABLE_CONFIG_PINS.get(a["target"]) != (a["family"], a["version"], a["incumbent"])',
     '    return False'),
    (ADOPTION, "the worker runs a configuration that is not its digest",
     '    if ran != configuration["digest"]:', '    if False:'),
    (ADOPTION, "the worker names the adopted configuration and runs the shipped one",
     'method(configuration["config"], data))', 'executables_shipped(data, budget))'
     '\n    executables_shipped = library._import(module).constraint_release_solve'),
    (ADOPTION, "the receipt does not name the configuration",
     '    answer["proof"]["configuration"] =', '    answer["proof"]["ignored"] ='),
    (ADOPTION, "a cycle item counts as a later case",
     '| set(a["cycle_items"]), 0', '| set(), 0'),
    (ADOPTION, "one case counts twice under another seed",
     '    return digest({"train": data["train"], "validation": data["validation"]})', '    return digest(data)'),
    (ADOPTION, "the withheld part is shown to the search",
     '{**data, "validation": data["validation"][:-held]}', 'data'),
    (ADOPTION, "a wrong adopted answer waits for the last pair",
     "    if any(math.isinf(adopted) for adopted, _ in loss):", "    if False:"),
    (ADOPTION, "a worse mean is kept",
     "harmed = adopted > incumbent + 1e-12 or ", "harmed = "),
    (ADOPTION, "significantly more losses are kept",
     ' or sign_test(losses, wins) < rule["harm_alpha"]', ''),
    (ADOPTION, "later pairs change a decided canary",
     '    pairs = pairs[:rule["pairs"]]\n', ''),
    (ADOPTION, "a failed canary changes nothing",
     '                _end(journal, a, now, by="canary rule", why=decided[1])\n', ''),
    (ADOPTION, "the founder is not told",
     "            _tell(journal, a, now)\n", "            pass\n"),
    (ADOPTION, "an unmeasured case counts as a pair",
     '["unmeasured" if p.get("unmeasured") else "pairs"]', '["pairs"]'),
    (BODY, "adopting a configuration also attaches the capability",
     'if "configuration" in body:', 'if "configuration" in body and self.registry.state[cid] == "ATTACHED":'),
    (BODY, "the canary never runs",
     "        adoption.settle(self.journal, self.ledger, now)", "        pass"),
    (CORTEX, "a composed request ignores the adoption",
     "@with_configurations\ndef compose(", "def compose("),
    (FOUNDER, "a delegated device may adopt",
     'DEVICE_KINDS = ("DECISION", "CRITIQUE", "LIFECYCLE", "BODY_PAUSE", "BODY_RESUME", "BODY_STOP", "GOAL_CONTROL")',
     'DEVICE_KINDS = ("DECISION", "CRITIQUE", "LIFECYCLE", "BODY_PAUSE", "BODY_RESUME", "BODY_STOP", "GOAL_CONTROL",'
     ' "CAPABILITY_ATTACH")'),
]


def main() -> int:
    return run(MUTANTS, TESTS, prefix="configuration-adoption-mutants-", root=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
