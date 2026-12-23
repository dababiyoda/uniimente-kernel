"""A rejected build must be reused or taught from, and never leak or bypass a verdict: each mutant here breaks one of
those, and tests/unit/test_greg_genesis_earlier_builds.py must fail for it. Exit 1 if any survives or is stale.
"""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

G = "greg/genesis.py"
TESTS = "tests/unit/test_greg_genesis_earlier_builds.py"
MUTANTS = [
    (G, "the builder is not told what earlier builds failed", "(feedback or []) + taught or None", "feedback"),
    (G, "an earlier build that passes is not used", "        if reused is not None:\n", "        if False:\n"),
    (G, "a reused build is booked at its old price again", '"cost_usd": 0.0, "reused_from"', '"reused_from"'),
    (G, "the record does not say the build was reused", 'if built.get("reused_from") else {})}', "if False else {})}"),
    (G, "builds of any function are tried", 'if e.payload["function"] == function}\n        registered',
     "if True}\n        registered"),
    (G, "a build the founder may have detached comes back", "digest in seen or digest in registered", "digest in seen"),
    (G, "every build ever rejected is run", "if len(seen) == EARLIER_BUILDS:", "if False:"),
    (G, "the oldest builds are run first", 'reversed(list(self.journal.replay("genesis.built")))',
     'list(self.journal.replay("genesis.built"))'),
    (G, "a screened-out build teaches nothing", '.get("screen") or []', '.get("none") or []'),
    (G, "the hidden cases are not run before reuse",
     'builders.verify(path, contract["examples"] + contract["held_out"])[0]:', "True:"),
    (G, "a kept breaking input no longer binds", "broke = self._run_corpus_built(path, corpus)\n                if not",
     "broke = []\n                if not"),
    (G, "a build this deficit already rejected is judged again",
     'if not broke and (deficit_id, f"built:{digest}") not in rejected:', "if not broke:"),
    (G, "a builder is told a hidden input", 'or ["fails hidden acceptance cases; "',
     'or [contract["held_out"][1]["input_text"] + "; "'),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="earlier-builds-mutants-"))
