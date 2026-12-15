"""Worker evidence strength: a worker's own tests cannot certify its own change.

The default code-change mission (``templates.code_change``) accepts a WorkOrder when the tests the
worker itself added pass in an independent clone. Rehearsed on #168: a worker that wrote a wrong
``sub()`` (it adds) together with ``assert True``, or with ``assert sub(0, 0) == 0``, was ACCEPTED,
the mission closed and the review handoff was written. The appraiser re-ran the worker's evidence
faithfully; nothing asked whether that evidence could tell a right change from a wrong one.

Recombined from three mechanisms already on the GREG path (INTENT-20261019-UPWARD-ASCENT), each
changed in role:

* genesis.py held-out oracle (the builder never controls its judge) -> SEALED ORACLE. Files the
  founder named in ``acceptance.tests`` are judged as they were at the base commit. A patch that
  edits or deletes one is refused, and the founder's version, not the worker's, is what runs.
* workers.appraise fresh-clone re-run -> DISCRIMINATION. The worker's changed test files also run
  on the base commit with only their own hunks applied. Tests that already pass without the change
  certify nothing about it.
* foundry/systems/repair.py AST mutation operators, built to search for a fix -> ADVERSARY. The
  same operators, plus a few more, now mutate the worker's own added lines. Tests that kill none of
  those mutants, or fewer than ``MIN_KILL_RATIO`` of them, cannot tell the change from a corrupted
  version of it.

Thresholds were fixed before measurement. Limits, stated: mutation testing samples at most
``MAX_MUTANTS`` sites. Equivalent mutants count as survivors. Python sources only. Only the
worker-authored tests are scored; a founder-named oracle is trusted as the founder's judgment.
A change the primary operators cannot reach (a string, an alias) is mutated by ``_Fallback``; Python
source that even those cannot reach is certified only by a founder-named acceptance test. A change
with no Python source (a data deliverable) is not mutated at all ("applicable": False): its worker
tests still certify it, as before this mechanism existed. Compiled modules
in a patch are refused (``compiled_modules``). A test that checks only that its subject is callable
still kills the fallback's ``-> None`` mutant: that residual is closed by a founder oracle, not here.
"""
from __future__ import annotations

import ast
import copy
from fnmatch import fnmatchcase
from pathlib import Path
import re

from foundry.systems import repair

MAX_MUTANTS = 12
MIN_KILLED = 1
MIN_KILL_RATIO = 0.5
TEST_SIDE = "tests/*"
WORKER_TESTS = "tests/*test_*.py"
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


# -- sealed oracle --------------------------------------------------------------------------

def sealed_paths(acceptance: dict, base_files: set[str]) -> set[str]:
    """Base-commit files the founder named as the judge: test paths or directories in ``acceptance.tests``."""
    sealed = set()
    for argv in acceptance.get("tests", []):
        for arg in argv:
            path = arg.split("::", 1)[0].rstrip("/")
            if not path or path.startswith("-"):
                continue
            if path in base_files:
                sealed.add(path)
            else:
                sealed.update(f for f in base_files if f.startswith(path + "/"))
    return sealed


# -- held-out acceptance (acceptance I.G8) ----------------------------------------------------
#
# A founder oracle the worker can read can be satisfied case by case: ``sub`` that returns 3 passes
# ``assert sub(5, 2) == 3``. Held-out cases are files the worker never sees. The founder-signed order fixes
# them by digest (``acceptance.held_out``: a directory under the body's read roots and outside the
# repository, a {relative path: sha256} map and the argv lists that run them). The worker's clone, prompt
# and collection never contain them; only the appraisal reads them, checks each digest, places them in its
# own fresh clone and runs them. A case whose bytes differ from the signed digest is not run, and the work
# is not accepted on it. The existence of held-out cases is told to the worker; their content is not.

HELD_OUT_DIGEST = re.compile(r"^[0-9a-f]{64}$")


def _relative_ok(rel: str) -> bool:
    parts = Path(rel).parts
    return bool(rel) and not Path(rel).is_absolute() and ".." not in parts and "\\" not in rel and parts[0] != ".git"


def validate_held_out(spec, *, repo: Path, read_roots) -> dict:
    """The signed ``acceptance.held_out`` checked at the order: a bounded, digest-pinned, worker-invisible set."""
    if not isinstance(spec, dict) or set(spec) - {"dir", "files", "tests"}:
        raise ValueError("acceptance.held_out must be {dir, files, tests}")
    files, tests = spec.get("files"), spec.get("tests")
    if not isinstance(files, dict) or not files or len(files) > 64:
        raise ValueError("acceptance.held_out.files must map 1..64 relative paths to sha256 digests")
    for rel, digest in files.items():
        if not isinstance(rel, str) or not _relative_ok(rel):
            raise ValueError(f"acceptance.held_out.files names an unsafe path {rel!r}")
        if not isinstance(digest, str) or not HELD_OUT_DIGEST.match(digest):
            raise ValueError(f"acceptance.held_out.files[{rel!r}] must be a lowercase sha256 hex digest")
    if not isinstance(tests, list) or not tests or not all(
            isinstance(t, list) and t and all(isinstance(a, str) for a in t) for t in tests):
        raise ValueError("acceptance.held_out.tests must be a non-empty list of argv lists")
    root = Path(str(spec.get("dir", ""))).expanduser()
    if not root.is_absolute():
        raise ValueError("acceptance.held_out.dir must be an absolute path")
    resolved = root.resolve()
    if not any(resolved == Path(r).resolve() or Path(r).resolve() in resolved.parents for r in read_roots):
        raise ValueError("acceptance.held_out.dir must be inside the body's read roots")
    repo = Path(repo).resolve()
    if resolved == repo or repo in resolved.parents or resolved in repo.parents:
        raise ValueError("acceptance.held_out.dir must be outside the repository the worker receives")
    return {"dir": str(resolved), "files": dict(files), "tests": [list(t) for t in tests]}


def seal_held_out(directory, tests: list[list[str]]) -> dict:
    """Founder-side helper: digest every file under ``directory`` into an ``acceptance.held_out`` spec."""
    import hashlib
    root = Path(directory).expanduser().resolve()
    files = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(root.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}
    return {"dir": str(root), "files": files, "tests": [list(t) for t in tests]}


def load_held_out(spec: dict, read_roots) -> tuple[dict[str, bytes], list[str]]:
    """The held-out bytes, or the findings that refuse them: outside the roots, missing, or not the signed digest."""
    import hashlib
    root = Path(spec["dir"]).resolve()
    if not any(root == Path(r).resolve() or Path(r).resolve() in root.parents for r in read_roots):
        return {}, ["the held-out acceptance directory is outside the body's read roots"]
    found, problems = {}, []
    for rel, digest in sorted(spec["files"].items()):
        path = (root / rel).resolve()
        if root not in path.parents or not path.is_file():
            problems.append(f"held-out case {rel} is missing")
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            problems.append(f"held-out case {rel} does not match its signed digest; it was not run")
            continue
        found[rel] = data
    return found, problems


# -- compiled modules -------------------------------------------------------------------------

# Python imports a native extension before the source beside it, and an unchecked-hash .pyc in __pycache__
# without ever reading the source. A worker that ships either has acceptance run code the founder never
# sees: probed on this path, a patch whose source says ``sub = add`` and whose planted .pyc subtracts was
# ACCEPTED and closed its mission.
COMPILED_SUFFIXES = (".pyc", ".pyo", ".so", ".pyd")


def compiled_modules(names: list[str]) -> list[str]:
    """Changed paths that Python could import in place of source: bytecode, __pycache__ and native extensions."""
    return sorted(n for n in names if "__pycache__" in n.split("/") or n.endswith(COMPILED_SUFFIXES))


# -- adversary --------------------------------------------------------------------------------

class _Adversary(repair._Mutator):
    """repair.py's operators (integer +-1, drop a constant term, swap +/-, flip <,<=,>,>=) plus
    equality and membership flips, and/or swap, dropped ``not`` and boolean flip.

    Negative evidence, kept: a ``return None`` operator was tried and removed. Any test that merely
    calls the function kills it, so it lifted ``assert sub(0, 0) == 0`` over the threshold for a
    ``sub`` that adds. An operator every test kills measures nothing about the test.
    """

    _FLIP = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Is: ast.IsNot, ast.IsNot: ast.Is,
             ast.In: ast.NotIn, ast.NotIn: ast.In}

    def _here(self, node) -> bool:
        return getattr(node, "lineno", None) in self.lines

    def visit_Compare(self, node):
        node = super().visit_Compare(node)
        if isinstance(node, ast.Compare) and self._here(node) and len(node.ops) == 1 \
                and type(node.ops[0]) in self._FLIP:
            flipped = self._FLIP[type(node.ops[0])]()
            node = self._site(node, f"line {node.lineno}: negate comparison",
                              lambda: ast.copy_location(ast.Compare(node.left, [flipped], node.comparators), node))
        return node

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        if self._here(node):
            other = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            node = self._site(node, f"line {node.lineno}: swap and/or",
                              lambda: ast.copy_location(ast.BoolOp(other, node.values), node))
        return node

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        if self._here(node) and isinstance(node.op, ast.Not):
            node = self._site(node, f"line {node.lineno}: drop 'not'", lambda: node.operand)
        return node

    def visit_Constant(self, node):
        if self._here(node) and isinstance(node.value, bool):
            return self._site(node, f"line {node.lineno}: {node.value} -> {not node.value}",
                              lambda: ast.copy_location(ast.Constant(not node.value), node))
        return super().visit_Constant(node)


def added_lines(diff_u0: str) -> set[int]:
    """Line numbers, in the new file, of the lines a ``git diff -U0`` adds."""
    lines = set()
    for raw in diff_u0.splitlines():
        match = _HUNK.match(raw)
        if match:
            start, count = int(match.group(1)), int(match.group(2) if match.group(2) is not None else 1)
            lines.update(range(start, start + count))
    return lines


class _Fallback(repair._Mutator):
    """Used only when ``_Adversary`` finds no site on the changed lines: a string-only edit (a label, a
    message) or a new binding (``sub = add``) would otherwise leave mutation unmeasured, and a test that only
    imports its subject would certify it. Empties an added string (bare string statements such as docstrings
    excluded) and replaces a newly assigned or returned value with ``None``."""

    def visit_Constant(self, node):
        if getattr(node, "lineno", None) in self.lines and isinstance(node.value, str) and node.value:
            return self._string(node, node.lineno)
        return node

    def visit_BinOp(self, node):
        self.generic_visit(node)
        return node

    def visit_Compare(self, node):
        self.generic_visit(node)
        return node

    def visit_Expr(self, node):
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            return node
        self.generic_visit(node)
        return node

    def visit_JoinedStr(self, node):
        return self._string(node, node.lineno) if getattr(node, "lineno", None) in self.lines else node

    def _string(self, node, lineno):
        return self._site(node, f"line {lineno}: string emptied",
                          lambda: ast.copy_location(ast.Constant(""), node))

    def visit_Assign(self, node):
        self.generic_visit(node)
        return self._none(node)

    visit_AnnAssign = visit_Return = visit_Assign

    def _none(self, node):
        value = getattr(node, "value", None)
        if node.lineno not in self.lines or value is None or (isinstance(value, ast.Constant) and value.value is None):
            return node

        def replace():
            changed = copy.copy(node)
            changed.value = ast.copy_location(ast.Constant(None), value)
            return changed
        return self._site(node, f"line {node.lineno}: {type(node).__name__.lower()} value -> None", replace)


def mutants(source: str, lines: set[int], limit: int = MAX_MUTANTS, tier: str = "primary") -> list[tuple[str, str]]:
    """Deterministic, evenly spread sample of single-site mutants of ``lines``; no-op mutants dropped.

    ``tier="fallback"`` uses the string and binding operators, for a change the primary ones cannot reach."""
    try:
        original = ast.unparse(ast.parse(source)) + "\n"
    except SyntaxError:
        return []
    kind = _Adversary if tier == "primary" else _Fallback
    probe = kind(lines)
    probe.visit(ast.parse(source))
    total = len(probe.labels)
    if limit < 1:
        return []
    if total <= limit:
        picks = range(total)
    elif limit == 1:  # one site of budget left: take the middle one, never divide by limit - 1
        picks = [total // 2]
    else:
        picks = sorted({round(i * (total - 1) / (limit - 1)) for i in range(limit)})
    out = []
    for index in picks:
        tree = kind(lines, target=index).visit(ast.parse(source))
        text = ast.unparse(ast.fix_missing_locations(tree)) + "\n"
        if text != original:
            out.append((probe.labels[index], text))
    return out


# -- the appraisal step -----------------------------------------------------------------------

def test_side(names: list[str]) -> list[str]:
    return [n for n in names if fnmatchcase(n, TEST_SIDE)]


def worker_tests(names: list[str]) -> list[str]:
    return [n for n in names if fnmatchcase(n, WORKER_TESTS)]


def judge(*, fresh: Path, base_clone: Path, patch: Path, base: str, names: list[str], command: list[str],
          git, run_tests, timeout: int, oracle: bool = False) -> dict:
    """Score the worker-authored tests against the base and against mutants of the worker's change.

    ``fresh`` holds the patched tree; ``base_clone`` is a second clean clone at ``base``. ``git`` and
    ``run_tests`` are the appraiser's own scrubbed, no-network helpers. Returns findings; the caller
    turns any finding into REJECTED.
    """
    findings, report = [], {"command": command}
    tests_only = test_side(names)
    include = [arg for name in tests_only for arg in ("--include", name)]
    applied = git(base_clone, "apply", "--index", "--binary", *include, str(patch), check=False)
    if applied.returncode:
        findings.append("the worker's test changes do not apply to the base on their own")
        report["discrimination"] = {"established": False, "reason": "test hunks do not apply alone"}
        return {"findings": findings, **report}
    [on_base] = run_tests([command], base_clone, timeout=timeout)
    # pytest: 1 = a test failed, 2 = collection/import error (e.g. the new function does not exist
    # yet), -1 = timed out. 0 = everything passed without the change; 5 = nothing was collected.
    discriminates = on_base["returncode"] in (1, 2, -1)
    report["discrimination"] = {"established": discriminates, "returncode_on_base": on_base["returncode"],
                                "tail_on_base": on_base["tail"][-600:]}
    if not discriminates:
        findings.append("the worker's tests also pass on the base without its change; they certify nothing "
                        f"about it (pytest exit {on_base['returncode']} on the base)")

    sources = [n for n in names if n.endswith(".py") and not fnmatchcase(n, TEST_SIDE) and (fresh / n).is_file()]
    results, tier = [], "primary"
    for tier in ("primary", "fallback"):
        for name in sources:
            lines = added_lines(git(fresh, "diff", "--cached", "-U0", base, "--", name).stdout)
            path = fresh / name
            original = path.read_bytes()
            for label, text in mutants(original.decode("utf-8", "replace"), lines,
                                       max(0, MAX_MUTANTS - len(results)), tier=tier):
                try:
                    path.write_text(text)
                    [run] = run_tests([command], fresh, timeout=timeout)
                finally:
                    path.write_bytes(original)
                results.append({"file": name, "mutant": label, "killed": not run["passed"],
                                "returncode": run["returncode"]})
            if len(results) >= MAX_MUTANTS:
                break
        if results:
            break
    killed = sum(r["killed"] for r in results)
    ratio = killed / len(results) if results else None
    measured = bool(results)
    # Python source the operators cannot reach is no evidence (PIT's failWhenNoMutations defaults to true):
    # only the founder's named acceptance test, which already passed, can certify it. A change with no Python
    # source (a data deliverable such as plan.json) is outside what this adversary mutates: not applicable.
    applicable = bool(sources)
    adequate = (oracle or not applicable) if not measured else (killed >= MIN_KILLED and ratio >= MIN_KILL_RATIO)
    report["mutation"] = {"measured": measured, "applicable": applicable, "mutants": len(results), "killed": killed,
                          "kill_ratio": round(ratio, 3) if ratio is not None else None,
                          "thresholds": {"min_killed": MIN_KILLED, "min_kill_ratio": MIN_KILL_RATIO,
                                         "max_mutants": MAX_MUTANTS},
                          "survivors": [r["mutant"] for r in results if not r["killed"]][:MAX_MUTANTS],
                          "tier": tier if measured else None,
                          "operators": "foundry/systems/repair.py _Mutator + greg/evidence_strength.py _Adversary"
                                       + (" (fallback: _Fallback)" if measured and tier == "fallback" else "")}
    if not adequate and not measured:
        findings.append("the change gives the mutation adversary nothing to corrupt, so the worker's own tests "
                        "cannot be shown to tell it from a wrong version; name an acceptance test for this order")
    elif not adequate:
        findings.append(f"the worker's tests kill {killed} of {len(results)} mutants of its own change; "
                        "they cannot tell it from a corrupted version")
    return {"findings": findings, **report}
