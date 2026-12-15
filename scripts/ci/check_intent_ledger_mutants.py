"""Each way of weakening the intent ledger or its continuity guard must fail tests/unit/test_intent_ledger.py
(directive S11.A1, S6.A3, S54.A2, S8.A2).

Every mutant runs in a scratch copy of the repository, with bytecode off, so a stale compiled module can never
stand in for the mutated source. A mutant whose anchor text is not found exactly once is STALE and fails the gate.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TEST = "tests/unit/test_intent_ledger.py"
SRC = "greg/intent_ledger.py"
MUTANTS = [
    ("an undeclared dialect key is accepted", SRC,
     "    if unknown:\n        raise LedgerError(",
     "    if False:\n        raise LedgerError("),
    ("an unresolved field is filled with an empty value", SRC,
     "        if chosen is None:\n            unresolved.append(field)\n            continue\n",
     "        if chosen is None:\n            chosen = (field, \"ledger-15\", \"\")\n"),
    ("the ledger's column tables are not read", SRC,
     "            elif head[:1] == [\"required_field\"] and len(head) >= 2:",
     "            elif False:"),
    ("a deleted id is never reported lost", SRC,
     "            lost.append({\"kind\": kind, \"id\": ident})\n",
     "            pass\n"),
    ("any mention releases a lost id", SRC,
     "    supersedes_text = \" \".join(json.dumps(r[\"fields\"].get(\"supersedes\", \"\")) for r in report[\"intents\"].values())\n",
     "    supersedes_text = \" \".join(json.dumps(r[\"fields\"]) for r in report[\"intents\"].values())\n"),
    ("a base record no adapter parses is not counted", SRC,
     "    return {\"intents\": set(report[\"intents\"]) | raw_ids,",
     "    return {\"intents\": set(report[\"intents\"]),"),
    ("horizons are not compared across commits", SRC,
     "    for kind in (\"intents\", \"horizons\", \"frontier_backcasts\"):\n        for ident",
     "    for kind in (\"intents\",):\n        for ident"),
    ("CI passes when the base cannot be read", SRC,
     "        out[\"continuity\"] = {\"unavailable\": str(exc), \"ok\": not ci}",
     "        out[\"continuity\"] = {\"unavailable\": str(exc), \"ok\": True}"),
    ("frontier backcasts are not consulted for horizon fields", SRC,
     "            if any(not _empty(b.get(k)) for b in backcasts.get(horizon[\"id\"], []) for k in derived):",
     "            if False:"),
    ("buildable horizons are checked as well", SRC,
     "        if horizon.get(\"feasibility\") == \"CURRENTLY_BUILDABLE\":\n            continue\n",
     ""),
    ("the CLI exits zero on a lost intent", SRC,
     "    return 0 if result[\"ok\"] else 1\n",
     "    return 0\n"),
]


def main() -> int:
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-intent-ledger-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"}
        env.pop("CI", None)
        base = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST],
                              cwd=repo, env=env, capture_output=True, text=True, timeout=300)
        if base.returncode != 0:
            print("UNMUTATED FAIL\n" + base.stdout[-2000:])
            return 1
        print("UNMUTATED PASS")
        for name, rel, old, new in MUTANTS:
            path = repo / rel
            original = path.read_text()
            if original.count(old) != 1:
                print("STALE", name)
                invalid += 1
                continue
            path.write_text(original.replace(old, new))
            try:
                run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", TEST],
                                     cwd=repo, env=env, capture_output=True, text=True, timeout=300)
            finally:
                path.write_text(original)
            caught = run.returncode == 1 and f"FAILED {TEST}::" in run.stdout and "ERROR collecting" not in run.stdout
            print("CAUGHT" if caught else "SURVIVED_OR_INVALID", name)
            invalid += not caught
    print(f"{len(MUTANTS) - invalid}/{len(MUTANTS)} mutants caught")
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
