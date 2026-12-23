"""Each directive guard must fail a unit test when it is removed (directive sections 3, 9, 20 and 51).

    python scripts/ci/check_directive_guard_mutants.py

Run in a scratch copy, never in the working tree: the event and evidence contracts in the authority singleton check,
the section 9 terms and meanings in the doctrine, the incentives and enforced invariants of a mechanism card (and the
refusal of a construction without them), and the one founder-facing name on every surface that shows it. An anchor
that no longer occurs exactly once fails the gate."""
from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

GUARDS = "tests/unit/test_directive_guards.py"
DOCTRINE_TESTS = "tests/unit/test_founder_effect_doctrine.py"
SINGLETON, RECOMBINE = "scripts/ci/check_authority_singleton.py", "greg/recombine.py"
GENESIS = "greg/genesis.py"
CONSOLE, CONTROL, ASKS = "greg/console.py", "greg/mission_control.py", "greg/asks.py"
CLI, TRIBUNAL, REMOTE, WORKERS = "greg/cli.py", "greg/tribunal.py", "greg/remote.py", "greg/workers.py"
PHONE_PAGE, PHONE_SCRIPT = "greg/phone/index.html", "greg/phone/app.js"
DOCTRINE = "docs/FOUNDER_EFFECT_COMPILER.md"

GUARD_MUTANTS = [
    (SINGLETON, "a second event contract passes",
     '    "Event contract": ("**/event.schema.json", 1, "a second meaning of what an event is"),\n', ""),
    (SINGLETON, "a second evidence contract passes",
     '    "Evidence contract": ("**/evidence.schema.json", 1, "a second meaning of what counts as evidence"),\n', ""),
    (RECOMBINE, "a card without incentives is accepted",
     "    if not isinstance(value, str) or not value.strip():\n        return \"the card states no incentives",
     "    if False:\n        return \"the card states no incentives"),
    (RECOMBINE, "\"none\" needs no reason", r'and not re.match(r"\s*none, because\s+\S+\s+\S+", value, re.I)',
     "and False"),
    (RECOMBINE, "a card without invariants is accepted", '        return ["the card states no invariant"]',
     "        return []"),
    (RECOMBINE, "an invariant may leave out its check", 'set(row) != {"invariant", "enforced_by"}',
     '"invariant" not in row'),
    (RECOMBINE, "one invariant may be stated twice", "        if stated in seen:", "        if False:"),
    (RECOMBINE, "an invariant's check is not resolved",
     '        if problem := check_problem(row["enforced_by"], root):', "        if problem := None:"),
    (RECOMBINE, "a check may be named through ..", 'if found is None or ".." in found["file"].split("/"):',
     "if found is None:"),
    (RECOMBINE, "a linked file outside the tree counts",
     "if not path.is_file() or root.resolve() not in path.resolve().parents:", "if not path.is_file():"),
    (RECOMBINE, "a function that is not there counts as a check",
     '        return f"{reference}: no such function"', "        return None"),
    (RECOMBINE, "a helper in a test file counts as a test",
     '        return f"{reference}: not a test pytest collects"', "        pass"),
    (RECOMBINE, "a skipped test counts as a check", "    if is_test and (skipped or _never_judges(check)):",
     "    if False:"),
    (RECOMBINE, "a test in a skipped class counts as a check", "(skipped or _never_judges(check))", "_never_judges(check)"),
    (RECOMBINE, "a stub counts as a check",
     'if not (isinstance(raised, ast.Name) and raised.id == "NotImplementedError"):', "if True:"),
    (RECOMBINE, "assert True counts as a check", "and not isinstance(node.test, ast.Constant):", "and True:"),
    (RECOMBINE, "one character states an incentive", "value)) < 3:", "value)) < 0:"),
    (RECOMBINE, "an installation without tests refuses every construction",
     'without_tests = not (root / "tests").is_dir()', "without_tests = False"),
    (RECOMBINE, "an installation without tests accepts a card no installed check stands behind",
     "    if not problems and not resolved:", "    if False:"),
    (GENESIS, "a card refusal is kept as a qualification and never judged again",
     "        if bare := recombine.path_card_problems(path):", "        if bare := None:"),
    (RECOMBINE, "a function that refuses nothing counts as a check",
     '        return f"{reference}: refuses nothing, so it enforces nothing"', "        return None"),
    (RECOMBINE, "an incomplete card is accepted", "for field in CARD_FIELDS[:-2] if not card.get(field)]",
     "for field in ()]"),
    (RECOMBINE, "a construction is qualified without reading its card",
     "    if refused := path_card_problems(path):", "    if refused := None:"),
    (RECOMBINE, "only the head's card is read",
     "for r in path for problem in card_problems(r.card, root)]",
     "for r in path[:1] for problem in card_problems(r.card, root)]"),
    (CONSOLE, "the console keeps its own name", 'f"<h1>{NAME}</h1><p', 'f"<h1>GREG</h1><p'),
    (CONSOLE, "the morning page keeps its own name", '_page(f"{NAME} morning"', '_page("GREG morning"'),
    (CONSOLE, "the proposal page keeps its own name", "What signing lets {NAME} do", "What signing lets GREG do"),
    (CONTROL, "Mission Control keeps its own name", "<h1>{NAME} Mission", "<h1>GREG Mission"),
    (CLI, "the CLI keeps its own name", 'description=f"{NAME}: persistent', 'description=f"GREG: persistent'),
    (TRIBUNAL, "the morning report does not say who reports", '        "reported_by": NAME,\n', ""),
    (REMOTE, "the phone files are served without the name", ".replace(NAME_SLOT, NAME)", ""),
    (PHONE_PAGE, "the phone page keeps its own name", "<h1>{{FOUNDER_FACING_NAME}}</h1>", "<h1>GREG</h1>"),
    (PHONE_SCRIPT, "the phone script keeps its own name", "Stop {{FOUNDER_FACING_NAME}}?", "Stop GREG?"),
    (ASKS, "an ask may introduce a second identity", '    ("another_identity", re.compile(',
     '    ("another_identity", re.compile("(?!)") if True else re.compile('),
    (ASKS, "a day or a state reads as a name", '(?!(?i:(?:mon|tues', '(?!(?i:(?:xmon|xtues'),
    (ASKS, "a quoted person's introduction is withheld as GREG's own",
     '            if rule == "another_identity" and path[0] == "evidence":', "            if False:"),
    (WORKERS, "a worker is not told who faces the founder",
     '        "the founder deals with: never introduce yourself to him under a name of your own.",\n', '        "",\n'),
]
DOCTRINE_MUTANTS = [
    (DOCTRINE, "evolution is not listed", "regeneration, evolution, nervous", "regeneration, nervous"),
    (DOCTRINE, "survival is not listed", "embodiment, survival, omniscience", "embodiment, omniscience"),
    (DOCTRINE, "a term listed before is dropped", "**egregore, organism,", "**organism,"),
    (DOCTRINE, "evolution is given another meaning", "Compile to evidence-driven variation, comparison,",
     "Compile to variation,"),
    (DOCTRINE, "survival is given another meaning", "Compile to continuity of legitimate mission,",
     "Compile to continuity of the process,"),
]

if __name__ == "__main__":
    raise SystemExit(run(GUARD_MUTANTS, GUARDS, "directive-guard-mutants-")
                     | run(DOCTRINE_MUTANTS, DOCTRINE_TESTS, "directive-doctrine-mutants-"))
