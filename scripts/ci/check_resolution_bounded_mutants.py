"""The resolution ask carries the compiler's bounded answer, and its successor can run (Mind item 1, 2026-11-22).

Each mutant removes one part of the change in a scratch copy of the tree; a behavioral test must then fail. Bytecode
is never written and every __pycache__ is purged before each run, so no mutant is judged against a stale module.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_resolution_bounded.py"
PARTLY = f"{TESTS}::test_a_partly_supplied_request_asks_for_the_input_the_compiler_named"
STABLE = f"{TESTS}::test_a_range_the_answer_does_not_depend_on_is_said_and_the_signed_successor_answers"
DEPENDS = f"{TESTS}::test_a_range_the_answer_depends_on_names_what_would_overturn_it"
PRODUCER = f"{TESTS}::test_the_producer_prefers_the_bounded_unknown_and_leaves_an_empty_request_to_the_cortex_part"
BOTH = f"{TESTS}::test_two_missing_inputs_are_both_asked_for_and_the_signed_successor_answers"
PARTS = f"{TESTS}::test_cortex_parts_are_alternatives_and_one_place_is_offered"
NOTHING = f"{TESTS}::test_a_range_nothing_was_computed_in_is_never_said_to_give_one_answer"
QUOTED = f"{TESTS}::test_the_question_quotes_what_the_founder_already_signed_and_fills_in_nothing"
SAME = f"{TESTS}::test_two_missions_that_lack_the_same_input_name_each_other_and_the_second_sees_the_first_answer"
A = "greg/asks.py"
DISAGREE = f"{TESTS}::test_values_that_disagree_are_all_quoted"
SHAPE = f"{TESTS}::test_nothing_on_record_leaves_the_question_as_it_was"
SIGNED = f"{TESTS}::test_a_mission_without_a_standing_signature_is_not_quoted"
WORDS = f"{TESTS}::test_words_and_long_values_are_pointed_at_not_quoted"
MANY = f"{TESTS}::test_many_values_show_the_latest_and_count_the_rest"
R, M = "greg/cognition/resolution.py", "greg/missions.py"
MUTANTS = [
    ("a partly supplied request is asked for the cortex part again (the question before this change)", R,
     "        if partly:\n", "        if False:\n", PARTLY),
    ("the resolution drops the bounded answer", R,
     '**({"bounded": bounded} if bounded else {})', "**{}", STABLE),
    ("the bounded unknown is not preferred among the lacking inputs", R,
     'lacking.sort(key=lambda m: m["missing_inputs"] != [bounded["unknown"]])', "lacking.sort(key=lambda m: 0)",
     PRODUCER),
    ("the answer always reads as not depending on the value", R,
     '"answer_depends": bool(changes) or finding.get("decisive_fact") is not None', '"answer_depends": False', NOTHING),
    ("a range with no change point is agreement even when nothing answered in it", R,
     ' or finding.get("decisive_fact") is not None', "", NOTHING),
    ("only the first missing input gets a place (#404 before this fix)", M,
     'parts = r["inputs"] if r.get("needs_all") else r["inputs"][:1]', 'parts = r["inputs"][:1]', BOTH),
    ("the producer does not say that one method needs every input", R,
     'inputs=list(partly[0]["missing_inputs"]), needs_all=True,', 'inputs=list(partly[0]["missing_inputs"]),', BOTH),
    ("alternative cortex parts are all demanded", M,
     'parts = r["inputs"] if r.get("needs_all") else r["inputs"][:1]', 'parts = r["inputs"]', PARTS),
    ("the ask's recommendation ignores the bounded answer", M,
     "            if bounded:\n                # the compiler's bounded answer",
     "            if False:\n                # the compiler's bounded answer", DEPENDS),
    ("the successor keeps the bound on the value the founder supplies (the signed step then fails)", M,
     '                    target.pop("bounds")\n', "                    pass\n", STABLE),
    # what the founder's signed missions already state (directive of 2026-12-23, section 7)
    ("no surface looks at what the founder already signed", A,
     '**({"on_record": lines} if lines else {})', "**{}", QUOTED),
    ("the console does not show what is on record", "greg/console.py", '    if r.get("on_record"):\n', "    if False:\n", QUOTED),
    ("the morning report does not show what is on record", "greg/tribunal.py",
     "asks.surfaces(open_requests, journal, book)", "[asks.surface(r) for r in open_requests]", QUOTED),
    ("two asks for the same input do not name each other", R,
     "                also.setdefault(name, set())", "                {}.setdefault(name, set())", SAME),
    ("the phone does not show what is on record", "greg/phone/app.js", "of r.on_record || []", "of []",
     "tests/unit/test_greg_ask_terms_surfaces.py::test_the_phone_shows_what_is_already_on_record"),
    ("status, and so the phone, does not show what is on record", "greg/body.py",
     "asks.surfaces(requests, journal, book)", "[asks.surface(r) for r in requests]", QUOTED),
    ("an ask names itself as also waiting", R, 'other.get("request_id") != request.get("request_id")', "True", SAME),
    ("only one of several recorded values is shown", R, "[:RECORDED_SHOWN]}", "[:1]}", DISAGREE),
    ("a value from another kind of question is quoted", R,
     'if declared != resolution.get("epistemic_class"):', "if False:", SHAPE),
    ("a value signed by a revoked key is quoted", R, ' or signed.get("founder_key_id") in revoked', "", SIGNED),
    ("a mission with no acceptance on record is quoted", R, "        if signed is None or", "        signed = signed or {}\n        if", SIGNED),
    ("free text from another mission is quoted", R, " and not _has_text(stated[name])", "", WORDS),
    ("a long value is quoted", R, "len(text) <= RECORDED_CHARS and ", "", WORDS),
    ("the oldest value is shown first", R, 'r["mission_id"]), reverse=True)', 'r["mission_id"]))', MANY),
    ("values left out are not counted", R, 'if found["distinct"] > len(found["latest"]) else ""', 'if False else ""', MANY),
]


def purge(repo: Path):
    for cache in repo.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def pytest(repo: Path, node: str):
    purge(repo)
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", node],
                          cwd=repo, env={**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"},
                          capture_output=True, text=True, timeout=600)


def main():
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-resolution-bounded-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        baseline = pytest(repo, TESTS)
        if baseline.returncode != 0:
            print("BASELINE_FAILS", baseline.stdout[-2000:])
            return 1
        print("BASELINE_PASSES")
        for name, relative, old, new, node in MUTANTS:
            path = repo / relative
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name); invalid += 1; continue
            path.write_text(original.replace(old, new))
            try:
                run = pytest(repo, node)
            finally:
                path.write_text(original)
            caught = (run.returncode == 1 and f"FAILED {node.split('::')[0]}::" in run.stdout
                      and "ERROR collecting" not in run.stdout)
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
