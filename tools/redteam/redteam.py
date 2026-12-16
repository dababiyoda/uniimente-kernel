"""Red-team reviewer package: check the threat model, and run every attack scenario it names with one command.

    python tools/redteam/redteam.py check
    python tools/redteam/redteam.py run --out DIR [--class ID ...] [-n N]

``check`` refuses a threat model that names a test this tree does not have, an attack class with no test, or a Mission I
requirement it leaves out (gap I.G3). ``run`` runs the named tests with pytest, reads each outcome from pytest's JUnit
report (never its console text), and writes ``DIR/report.json``: the revision and whether the tree was clean, the
environment and which isolation facilities it had, the digest of the threat model and of every test file run, and one
outcome per test and per attack class. A test that is skipped is reported SKIPPED, never as passed.

Rules of engagement are in tools/redteam/README.md. The report is the defenders' own evidence: these tests were written
by the agents that built the machine. It is what an external red team starts from, not a substitute for one.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
MODEL = Path(__file__).resolve().parent / "threat_model.json"
sys.path.insert(0, str(ROOT))

import acceptance  # noqa: E402  (the repository's acceptance harness: node_problem, minimal_nodes, the manifest)

OUTCOMES = ("FAILED", "ERROR", "NOT_COLLECTED", "SKIPPED", "PASSED")       # worst first
INDEPENDENCE = ("self-test: these scenarios were written by the agents that built the machine; an independent external "
                "red team has not attacked it (gap I.G3)")


def load(path: Path = MODEL) -> dict:
    return json.loads(path.read_text())


def requirement_nodes(model: dict, manifest: dict | None = None) -> dict[str, list[str]]:
    """Each listed requirement's tests, read from the acceptance manifest (never copied into the threat model)."""
    manifest = manifest or acceptance.load()
    spec = model["mission_requirements"]
    mission = next(m for m in manifest["missions"] if m["id"] == spec["mission"])
    return {r["id"]: list(r.get("tests", [])) for r in mission["requirements"] if r["id"] in spec["requirements"]}


def problems(model: dict, root: Path = ROOT, manifest: dict | None = None) -> list[str]:
    """Why this threat model cannot be handed to a reviewer, or nothing."""
    found = []
    ids = [c.get("id") for c in model.get("attack_classes", [])]
    if not ids:
        found.append("the threat model names no attack class")
    if len(set(ids)) != len(ids):
        found.append("attack class ids repeat")
    for cls in model.get("attack_classes", []):
        if not cls.get("nodes"):
            found.append(f"attack class {cls.get('id')!r} names no test")
        for node in cls.get("nodes", []):
            why = acceptance.node_problem(node, root)
            if why:
                found.append(f"attack class {cls.get('id')!r}: {why}")
    for key in ("assets", "trust_boundaries", "out_of_scope"):
        if not model.get(key):
            found.append(f"the threat model states no {key.replace('_', ' ')}")
    manifest = manifest or acceptance.load(root / "acceptance" / "missions.json")
    spec = model.get("mission_requirements") or {}
    mission = next((m for m in manifest["missions"] if m["id"] == spec.get("mission")), None)
    if mission is None:
        return found + [f"mission {spec.get('mission')!r} is not in the acceptance manifest"]
    listed = set(spec.get("requirements", []))
    for req in mission["requirements"]:
        if req["id"] not in listed:
            found.append(f"Mission {mission['id']} requirement {req['id']} is not in the threat model")
        elif not req.get("tests"):
            found.append(f"Mission {mission['id']} requirement {req['id']} has no test to run")
    for rid in sorted(listed - {r["id"] for r in mission["requirements"]}):
        found.append(f"the threat model lists {rid}, which Mission {mission['id']} does not have")
    return found


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(*args: str) -> str:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def facilities() -> dict:
    bwrap = shutil.which("bwrap")
    usable = False
    if bwrap:
        usable = subprocess.run([bwrap, "--unshare-user", "--unshare-net", "--die-with-parent", "--ro-bind", "/", "/",
                                 "--", "/usr/bin/true"], capture_output=True).returncode == 0
    return {"bubblewrap_namespaces": usable, "supervisord": shutil.which("supervisord") is not None}


def _node_of(classname: str, name: str, root: Path) -> str:
    """The pytest node id of one JUnit testcase: the longest dotted prefix that is a file, then the rest."""
    parts = classname.split(".")
    for cut in range(len(parts), 0, -1):
        path = "/".join(parts[:cut]) + ".py"
        if (root / path).is_file():
            return "::".join([path, *parts[cut:], name])
    return f"{classname}::{name}"


def outcomes(report: Path, root: Path = ROOT) -> dict[str, str]:
    """PASSED, FAILED, ERROR or SKIPPED for every testcase in a JUnit report, keyed by node id."""
    found = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        node = _node_of(case.get("classname", ""), case.get("name", ""), root)
        if case.find("failure") is not None:
            found[node] = "FAILED"
        elif case.find("error") is not None:
            found[node] = "ERROR"
        elif case.find("skipped") is not None:
            found[node] = "SKIPPED"
        else:
            found[node] = "PASSED"
    return found


def rollup(node: str, cases: dict[str, str]) -> str:
    """One cited node's outcome over every testcase it covers (parametrised cases included): the worst of them."""
    mine = [o for n, o in cases.items() if acceptance.covers(node, n)]
    return min(mine, key=OUTCOMES.index) if mine else "NOT_COLLECTED"


def run(model: dict, out: Path, only: list[str] | None = None, workers: int = 0, root: Path = ROOT) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    classes = [c for c in model["attack_classes"] if not only or c["id"] in only]
    reqs = {} if only else requirement_nodes(model, acceptance.load(root / "acceptance" / "missions.json"))
    named = [n for c in classes for n in c["nodes"]] + [n for ns in reqs.values() for n in ns]
    # pytest aborts the whole run on one node it cannot find, so a node this tree lacks is left out of the run and
    # reported NOT_COLLECTED, and the rest still run
    nodes = acceptance.minimal_nodes([n for n in named if acceptance.node_problem(n, root) is None])
    junit = out / "junit.xml"
    argv = [sys.executable, "-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider", f"--junitxml={junit}", *nodes]
    if workers:
        argv[4:4] = ["-n", str(workers)]
    with tempfile.TemporaryDirectory(prefix="greg-redteam-") as scratch:
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": scratch}
        done = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True)
    (out / "pytest.log").write_text(done.stdout + done.stderr)
    cases = outcomes(junit, root) if junit.is_file() else {}
    per_node = {n: rollup(n, cases) for n in sorted({n for c in classes for n in c["nodes"]}
                                                    | {n for ns in reqs.values() for n in ns})}
    worst = lambda ns: min((per_node[n] for n in ns), key=OUTCOMES.index) if ns else "NOT_COLLECTED"
    report = {
        "independence": INDEPENDENCE,
        "head": _git("rev-parse", "HEAD"), "clean_tree": _git("status", "--porcelain") == "",
        "environment": {"python": platform.python_version(), "platform": platform.platform(),
                        "facilities": facilities()},
        "threat_model_sha256": _sha256(MODEL) if MODEL.is_file() else None,
        "test_files": {p: _sha256(root / p) for p in sorted({n.split("::")[0] for n in per_node})},
        "pytest_exit": done.returncode,
        "attack_classes": [{"id": c["id"], "name": c["name"], "outcome": worst(c["nodes"]),
                            "nodes": {n: per_node[n] for n in c["nodes"]}} for c in classes],
        "requirements": {rid: {"outcome": worst(ns), "nodes": {n: per_node[n] for n in ns}}
                         for rid, ns in reqs.items()},
        "counts": {o: sum(1 for v in per_node.values() if v == o) for o in OUTCOMES},
    }
    (out / "report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    go = sub.add_parser("run")
    go.add_argument("--out", type=Path, required=True)
    go.add_argument("--class", dest="only", action="append")
    go.add_argument("-n", dest="workers", type=int, default=0)
    args = parser.parse_args(argv)
    model = load()
    found = problems(model)
    if found:
        print("\n".join(found))
        return 1
    if args.command == "check":
        print(f"threat model sound: {len(model['attack_classes'])} attack classes, "
              f"{len(model['mission_requirements']['requirements'])} Mission I requirements")
        return 0
    report = run(model, args.out, args.only, args.workers)
    print(json.dumps(report["counts"]))
    print(f"report: {args.out / 'report.json'}")
    return 0 if report["counts"]["FAILED"] == report["counts"]["ERROR"] == report["counts"]["NOT_COLLECTED"] == 0 \
        else 1


if __name__ == "__main__":
    raise SystemExit(main())
