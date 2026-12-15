"""Opus Maximus blueprint compiler: build levels COMPUTED from the repository.

The founder's first method directive for this programme: do not write a
planning library; build the compiler the library falls out of. This is that,
for the whole system. ``docs/blueprint/opus_maximus.features.yaml`` names every
feature as an effect; this module decides how built each one is, from evidence
it checks itself, and renders ``docs/OPUS_MAXIMUS_BLUEPRINT.md``.

Levels, each requiring the one before:

    BLUEPRINT  specified; no implementation path exists
    SEEDED     implementation exists; no passing evidence test   ("slightly built")
    WORKING    evidence tests exist and pass (with --verify; skips do NOT count)
    EXERCISED  a line INSIDE A FUNCTION BODY of its implementation actually ran
               during a successful run of a process that performs a function
               (measured with coverage.py across subprocesses; ``--exercise``)
    HARDENED   exercised, and its negative controls exist and pass

An earlier version of this compiler used static import reachability for
EXERCISED and overclaimed at once: modules a process merely IMPORTS showed as
exercised. Being imported is not being run, so execution is measured instead.

Two exclusions carry the programme's hardest-won lesson. ``closure/*registry*``
modules are health probes, and a process whose purpose is to verify a module
does not depend on it (Route A, P3), so they are cut from the import graph and
verification entrypoints confer nothing. And no feature is in STANDING
operation: nothing in the kernel runs on a schedule today. EXERCISED is the
ceiling the repository can currently prove, and the rendered document says so.
"""
from __future__ import annotations

import argparse
import ast
import os
import re
import subprocess
import sys

import json
import tempfile

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEATURES = os.path.join(ROOT, "docs", "blueprint", "opus_maximus.features.yaml")
DOC = os.path.join(ROOT, "docs", "OPUS_MAXIMUS_BLUEPRINT.md")
EXERCISED_JSON = os.path.join(ROOT, "docs", "blueprint", "exercised.json")
LEVELS = ("BLUEPRINT", "SEEDED", "WORKING", "EXERCISED", "HARDENED")
PERFORMING = {"episode", "ci_experiment"}
SKIP_DIRS = {"tests", "__pycache__", ".git", ".track-a-organs", "sdk-python", "sdk-typescript"}
PROBE = re.compile(r"^closure/.*registry.*\.py$")


def load(path: str = FEATURES) -> dict:
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


# --- import graph -------------------------------------------------------------

def _modules(root: str = ROOT) -> dict[str, str]:
    out = {}
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in files:
            if f.endswith(".py"):
                rel = os.path.relpath(os.path.join(dirpath, f), root)
                mod = rel[:-3].replace(os.sep, ".")
                out[mod[:-9] if mod.endswith(".__init__") else mod] = rel
    return out


def _edges(rel: str, mod: str, modules: dict[str, str], root: str) -> set[str]:
    try:
        tree = ast.parse(open(os.path.join(root, rel), encoding="utf-8").read())
    except (SyntaxError, UnicodeDecodeError):
        return set()
    pkg = mod if rel.endswith("__init__.py") else mod.rpartition(".")[0]
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = pkg.split(".")
                base = ".".join(parts[:len(parts) - node.level + 1] + ([base] if base else []))
            names = [base] + [f"{base}.{a.name}" for a in node.names]
        else:
            continue
        for n in names:
            while n and n not in modules:
                n = n.rpartition(".")[0]
            if n:
                found.add(n)
    return found


def reachable(entry_paths: list[str], root: str = ROOT) -> set[str]:
    """Files reachable from the entrypoints, never passing through a health probe."""
    modules = _modules(root)
    by_rel = {rel: mod for mod, rel in modules.items()}
    seen, stack = set(), [by_rel[p] for p in entry_paths if p in by_rel]
    while stack:
        mod = stack.pop()
        rel = modules[mod]
        if mod in seen or PROBE.match(rel):
            continue
        seen.add(mod)
        stack.extend(_edges(rel, mod, modules, root) - seen)
    return {modules[m] for m in seen}


# --- measured execution ----------------------------------------------------------

def _function_body_lines(rel: str) -> set[int]:
    try:
        tree = ast.parse(open(os.path.join(ROOT, rel), encoding="utf-8").read())
    except (SyntaxError, UnicodeDecodeError, FileNotFoundError):
        return set()
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            lines |= set(range(node.body[0].lineno, (node.end_lineno or node.body[0].lineno) + 1))
    return lines


def measure_exercise(entries: list[dict]) -> dict:
    """Run each performing entrypoint under coverage; record what really executed."""
    organs = os.path.dirname(ROOT)
    fmt = {"root": ROOT,
           "daleobanks": os.environ.get("TRACK_A_DALEOBANKS_DIR", os.path.join(organs, "DALEOBANKS")),
           "wealthmachine": os.environ.get("TRACK_A_WMI_DIR",
                                           os.path.join(organs, "WealthMachineIntelligence"))}
    results, exercised = {}, set()
    for e in entries:
        if e["kind"] not in PERFORMING:
            continue
        if not e.get("run"):
            results[e["path"]] = {"status": "not_run", "why": e.get("why_not_run", "")}
            continue
        with tempfile.TemporaryDirectory() as tmp:
            rc_file = os.path.join(tmp, "rc")
            open(rc_file, "w").write(
                f"[run]\nparallel = True\ndata_file = {tmp}/.cov\nsource = {ROOT}\n"
                "patch = subprocess\n")
            args = [a.format(scratch=tmp, **fmt) for a in e["run"]]
            proc = subprocess.run([sys.executable, "-m", "coverage", "run", f"--rcfile={rc_file}",
                                   *args], cwd=ROOT, capture_output=True, text=True,
                                  env=dict(os.environ, COVERAGE_RCFILE=rc_file), timeout=1800)
            subprocess.run([sys.executable, "-m", "coverage", "combine", f"--rcfile={rc_file}"],
                           cwd=ROOT, capture_output=True, text=True,
                           env=dict(os.environ, COVERAGE_RCFILE=rc_file))
            ran = set()
            try:
                import coverage
                data = coverage.CoverageData(basename=f"{tmp}/.cov")
                data.read()
                for f in data.measured_files():
                    rel = os.path.relpath(f, ROOT)
                    if rel.startswith("..") or PROBE.match(rel):
                        continue
                    if set(data.lines(f) or ()) & _function_body_lines(rel):
                        ran.add(rel)
            except Exception as exc:               # pragma: no cover
                results[e["path"]] = {"status": "measure_failed", "why": str(exc)[:200]}
                continue
        ok = proc.returncode == 0
        results[e["path"]] = {"status": "ran_ok" if ok else f"failed_rc_{proc.returncode}",
                              "files_with_executed_function_bodies": len(ran),
                              "stderr_tail": "" if ok else proc.stderr[-300:]}
        if ok:
            exercised |= ran
    commit = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    return {"measured_at_commit": commit, "entrypoints": results,
            "exercised_files": sorted(exercised)}


def load_exercised() -> set[str]:
    if not os.path.exists(EXERCISED_JSON):
        return set()                     # never measured: nothing may claim EXERCISED
    with open(EXERCISED_JSON, encoding="utf-8") as fh:
        return set(json.load(fh)["exercised_files"])


# --- evidence -----------------------------------------------------------------

def verify_tests(paths: list[str]) -> dict[str, str]:
    """Run the declared evidence tests once; a file is 'passed' only if nothing in it
    failed, errored or skipped. A skipped evidence test is not evidence."""
    paths = sorted({p for p in paths if os.path.exists(os.path.join(ROOT, p))})
    if not paths:
        return {}
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:randomly",
                           "--tb=no", "-rfEs", *paths], cwd=ROOT, capture_output=True,
                          text=True, check=False)
    status = {p: "passed" for p in paths}
    for line in proc.stdout.splitlines():
        m = re.match(r"(FAILED|ERROR|SKIPPED)\s+(?:\[\d+\]\s+)?(tests/[^:\s]+)", line)
        if m and m.group(2) in status:
            status[m.group(2)] = "failed" if m.group(1) != "SKIPPED" or status[m.group(2)] == "failed" else "skipped"
    if proc.returncode not in (0, 1):            # collection errors etc.: nothing is evidence
        return {p: "not_run" for p in paths}
    return status


def _exists(rel: str) -> bool:
    return os.path.exists(os.path.join(ROOT, rel))


def _impl_files(impl: list[str]) -> set[str]:
    out = set()
    for p in impl:
        full = os.path.join(ROOT, p)
        if os.path.isdir(full):
            for d, dirs, fs in os.walk(full):
                dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
                out |= {os.path.relpath(os.path.join(d, f), ROOT) for f in fs if f.endswith(".py")}
        elif p.endswith(".py"):
            out.add(p)
    return out


def compile_blueprint(data: dict, tests: dict[str, str] | None = None,
                      exercised: set[str] | None = None) -> list[dict]:
    """Assign every feature a level. ``tests`` is the --verify result, or None
    (structural mode), in which case WORKING needs only that tests exist."""
    entries = data["entrypoints"]
    exercised = load_exercised() if exercised is None else exercised
    verified_only = reachable([e["path"] for e in entries if e["kind"] == "verification"])
    rows = []
    for layer in data["layers"]:
        for f in layer["features"]:
            impl = f.get("impl") or []
            ev = f.get("tests") or []
            nc = f.get("negative_controls") or []
            impl_ok = bool(impl) and all(_exists(p) for p in impl)
            ok = lambda ps: bool(ps) and all(_exists(p) and (tests is None or tests.get(p) == "passed")
                                             for p in ps)
            files = _impl_files(impl)
            level = "BLUEPRINT"
            if impl_ok:
                level = "SEEDED"
                if ok(ev):
                    level = "WORKING"
                    if files & exercised:
                        level = "EXERCISED"
                        if ok(nc):
                            level = "HARDENED"
            rows.append({
                "layer": layer["name"], "id": f["id"], "effect": f["effect"],
                "founder_expression": f.get("founder_expression", ""),
                "source": f.get("source", ""), "level": level,
                "missing_impl": [p for p in impl if not _exists(p)],
                "evidence": {p: (tests or {}).get(p, "exists" if _exists(p) else "missing") for p in ev},
                "exercised": bool(files & exercised),
                "verified_by_ci_only": bool(files & verified_only) and not (files & exercised),
                "next": f.get("next", ""), "blocker": f.get("blocker", "none"),
            })
    return rows


# --- projection ---------------------------------------------------------------

def render(rows: list[dict], verified: bool) -> str:
    counts = {lv: sum(r["level"] == lv for r in rows) for lv in LEVELS}
    blockers = {b: sum(r["blocker"] == b for r in rows) for b in ("none", "founder", "external", "technology")}
    out = [
        "# Opus Maximus — the complete blueprint, with computed build levels",
        "",
        "> **Generated by `tools/opus_maximus.py` from "
        "`docs/blueprint/opus_maximus.features.yaml`. Do not edit by hand.** "
        "Levels are computed from the repository, not written: a feature is promoted "
        "only by changing what the repository can prove.",
        "",
        f"Evidence tests were {'RUN (`--verify`); a skipped test counts as no evidence' if verified else 'checked for existence only (structural mode)'}.",
        "",
        "## Where the organism stands",
        "",
        "| Level | Meaning | Features |", "|---|---|---|",
        f"| HARDENED | exercised, negative controls exist and pass | {counts['HARDENED']} |",
        f"| EXERCISED | a function in it actually executed during a successful run of a process that performs it (measured) | {counts['EXERCISED']} |",
        f"| WORKING | evidence tests pass, but nothing running depends on it | {counts['WORKING']} |",
        f"| SEEDED | implementation exists, no passing evidence (\"slightly built\") | {counts['SEEDED']} |",
        f"| BLUEPRINT | specified, no implementation | {counts['BLUEPRINT']} |",
        "",
        "**Standing operation: 0 features.** Nothing in the kernel runs on a schedule. Every "
        "process that runs is a CI job, a manually dispatched workflow, or an experiment "
        "episode. EXERCISED is therefore the ceiling the repository can currently prove, and "
        "HARDENED means *hardened as an experiment*, not hardened in production.",
        "",
        "**Health probes are not consumers.** `closure/*registry*` modules import most of the "
        "kernel in order to assert that it works. They are excluded from measurement, and "
        "verification entrypoints are never counted, because a process whose purpose is to check a "
        "module does not depend on it (the Route A finding, applied to the whole system). Being "
        "imported is not being run either: an earlier static-reachability version of this compiler "
        "marked import-only modules EXERCISED, and was replaced by measured execution.",
        "",
        f"Blockers on the next level: {blockers['none']} none, {blockers['founder']} founder "
        f"decision, {blockers['external']} external event, {blockers['technology']} technology.",
        "",
    ]
    layer = None
    for r in rows:
        if r["layer"] != layer:
            layer = r["layer"]
            out += ["", f"## {layer}", "",
                    "| Feature | Effect | Level | Next level needs | Blocker |",
                    "|---|---|---|---|---|"]
        tag = " *(CI-verified only)*" if r["verified_by_ci_only"] else ""
        expr = f" — *\"{r['founder_expression']}\"*" if r["founder_expression"] else ""
        gaps = [f"`{os.path.basename(p)}` {st}" for p, st in r["evidence"].items()
                if st not in ("passed", "exists")]
        gap = f" **Evidence not passing here:** {', '.join(gaps)}." if gaps else ""
        out.append(f"| `{r['id']}`{expr} | {r['effect']} | **{r['level']}**{tag} | "
                   f"{r['next']}{gap} | {r['blocker']} |")
    if os.path.exists(EXERCISED_JSON):
        m = json.load(open(EXERCISED_JSON, encoding="utf-8"))
        out += ["", "## What actually ran (measured)", "",
                f"Measured at commit `{m['measured_at_commit']}` with coverage.py across subprocesses. "
                "A file counts only if a line inside one of its function bodies executed during a "
                "successful run.", "",
                "| Entrypoint | Result | Files with executed function bodies |", "|---|---|---|"]
        for path, res in sorted(m["entrypoints"].items()):
            note = res.get("why") or ""
            out.append(f"| `{path}` | {res['status']}{(' — ' + note) if note else ''} | "
                       f"{res.get('files_with_executed_function_bodies', '—')} |")
    out += ["", "## How to read and grow this", "",
            "- **Every row is an effect** (INTENT-0030). The founder's expression is kept beside it as "
            "lineage, never as an implementation mandate.",
            "- **To promote a feature, change the repository**, then regenerate: "
            "`python -m tools.opus_maximus --exercise --verify --write` (as root, with the organ "
            "checkouts present). Editing the YAML cannot raise a level.",
            "- **BLUEPRINT rows are the build list.** Under the resourcefulness ladder each should "
            "first try an existing capability, then commodity or open-source infrastructure, before "
            "new architecture.",
            "- **Founder-blocked rows** wait on a decision only Alfonso can make; external-blocked "
            "rows wait on the world (a buyer, a verifier, a credential).", ""]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify", action="store_true", help="run evidence tests; skips count as none")
    ap.add_argument("--write", action="store_true", help="write docs/OPUS_MAXIMUS_BLUEPRINT.md")
    ap.add_argument("--exercise", action="store_true",
                    help="re-measure what really executes (runs every performing entrypoint)")
    args = ap.parse_args(argv)
    data = load()
    if args.exercise:
        measured = measure_exercise(data["entrypoints"])
        with open(EXERCISED_JSON, "w", encoding="utf-8") as fh:
            json.dump(measured, fh, indent=1, sort_keys=True)
            fh.write("\n")
        for path, r in measured["entrypoints"].items():
            print(f"  {r['status']:16} {path}")
    tests = None
    if args.verify:
        allp = [p for layer in data["layers"] for f in layer["features"]
                for p in (f.get("tests") or []) + (f.get("negative_controls") or [])]
        tests = verify_tests(allp)
    rows = compile_blueprint(data, tests)
    text = render(rows, verified=args.verify)
    if args.write:
        open(DOC, "w", encoding="utf-8").write(text + "\n")
    for lv in LEVELS:
        print(f"{lv:10} {sum(r['level'] == lv for r in rows)}")
    return 0


if __name__ == "__main__":       # pragma: no cover
    sys.exit(main())
