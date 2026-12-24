"""Each way of letting data reach the authority plane must fail the ingress conformance test (directive S34.A2).

Every mutant runs in a scratch copy of the repository, with bytecode off, so a stale compiled module can never
stand in for the mutated source. A mutant whose anchor text is not found exactly once is STALE and fails the gate.
"""
from pathlib import Path
import os, shutil, subprocess, sys, tempfile

ROOT = Path(__file__).resolve().parents[2]
TEST = "tests/unit/test_ingress_plane_conformance.py"
MUTANTS = [
    ("live intake applies an envelope it reads", "greg/body.py",
     "                _move(path, self.layout.intake_done)\n                continue\n",
     "                try:\n                    self.apply(json.loads(item[\"content\"]), channel=\"intake\")\n"
     "                except Exception:\n                    pass\n"
     "                _move(path, self.layout.intake_done)\n                continue\n"),
    ("the phone's /api/command skips pre-verification", "greg/remote.py",
     "                reader.verifier.verify(envelope, now=now)\n"
     "                principal = reader.verifier.principal(envelope, now=now)\n",
     "                principal = str(envelope[\"kind\"])\n"),
    ("an unregistered data-plane ingest", "greg/organ_bridge.py",
     "    passed = all(reproduced.values()) and all(invariants.values())\n",
     "    dataplane.ingest(journal, source=\"appraiser\", content=str(appraiser), channel=\"appraisal\")\n"
     "    passed = all(reproduced.values()) and all(invariants.values())\n"),
    ("a second command.accepted writer", "greg/body.py",
     "        return dataplane.ingest(body.journal, source=source, content=content, channel=channel)\n",
     "        body.journal.record(\"command.accepted\", {\"kind\": \"INTAKE\"}, key=source)\n"
     "        return dataplane.ingest(body.journal, source=source, content=content, channel=channel)\n"),
    ("intake items written into the inbox", "greg/body.py",
     "    target = layout.intake / f\"{iso(utcnow())",
     "    target = layout.inbox / f\"{iso(utcnow())"),
]


def main() -> int:
    invalid = 0
    with tempfile.TemporaryDirectory(prefix="greg-ingress-mutants-") as temp:
        repo = Path(temp) / "repo"
        shutil.copytree(ROOT, repo, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
        env = {**os.environ, "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1"}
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
