#!/usr/bin/env python3
"""Required check 3 — exactly one source of authority.

One authority, many governed capabilities (UNIIMENTE_FINAL_BUILD_ORDER §3).
This check enforces the authority half only. It does NOT restrict multiple
capability implementations, which the build order explicitly preserves.

A second plane need not reuse a file name, so three things are read:

1. the governed files by name (``SINGLETONS``);
2. law and registries by content: any other ``.ucl`` file, and any YAML with the top-level keys of a governed registry;
3. authority acts in code: building, rebinding, subclassing or passing on a class that decides or attests (``PLANE``;
   an ``isinstance`` check or a call of its static helper is not an act), a ledger append of a record that
   authorizes or attests an effect (``AUTHORITY_RECORDS``), and a function named as granting authority (``GRANTING``).
   Each act is listed in ``tests/security/authority-acts.json`` with its file, function, count, role and reason. An
   unlisted, stale or miscounted act fails, and so does a second owner of an act only one place may perform.

Listing an act authorizes nothing; it is a review-time inventory. ``tests/`` and ``docs/`` are not read. What this
cannot see: a plane written with its own class names, its own record names and other function names. Such code can
still not act unnoticed from the scanned trees, where ``tests/unit/test_effect_call_allowlist.py`` lists every effect
call.
"""
import ast
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP = {".git", "__pycache__", "node_modules", ".venv", "venv", "archive"}

# name -> (glob, expected count, what a duplicate would mean)
SINGLETONS = {
    "Constitution": ("**/constitution.ucl", 1, "a second body of supreme law"),
    "Consequence Gate": ("**/consequence_gate.py", 1, "a second path to external effect"),
    "Authority matrix": ("**/authority-matrix.yaml", 1, "a second authority source"),
    "Legal principals": ("**/legal-principals.yaml", 1, "a second legal-actor registry"),
    "Organ registry": ("**/organ-registry.yaml", 1, "a second identity registry"),
    "Agent registry": ("**/agent-registry.yaml", 1, "a second identity registry"),
}


def find(pattern, root=None):
    root = root or ROOT
    return sorted(
        p for p in root.glob(pattern)
        if not any(part in SKIP for part in p.relative_to(root).parts) and p.is_file()
    )


# The classes that decide, grant, sign or budget an effect.
PLANE = frozenset({"ConsequenceGate", "GrantIssuer", "WitnessSigner", "CommitWitness", "BudgetOffice",
                   "AuthorityOffice", "FounderVerifier"})
AUTHORITY_RECORDS = frozenset({"grant", "grant_dispatch", "witness", "receipt", "outcome", "approval"})
# Not ``admit`` or ``approve``: on 2026-12-23 eight functions had such a name and none created authority.
GRANTING = re.compile(r"^_?(authori[sz]e|grant|issue|mint|empower|delegate)(_|$)")
ACTS = "tests/security/authority-acts.json"
NOT_READ = {"tests", "docs"}
ROLES = {"canonical": "the one place that performs this act for GREG",
         "canonical_part": "inside that path, or a check it makes; it decides nothing on its own",
         "separate_history": "an older or sandboxed runtime with its own ledger; no GREG Body calls it",
         "exercise": "a self-check or demonstration on a throwaway ledger",
         "not_authority": "named like a grant, but it creates none"}


def _registry_keys(text):
    return frozenset(re.findall(r"^([A-Za-z_][\w-]*):", text, re.M))


def content_problems(root):
    """Law or a governed registry kept under another name."""
    problems = []
    for path in find("**/*.ucl", root):
        if path.parent != root / "constitution":
            problems.append(f"{path.relative_to(root)}: law outside constitution/")
    governed = {name: files[0] for name, (pattern, _, _) in SINGLETONS.items()
                if pattern.endswith(".yaml") and (files := find(pattern, root))}
    keys = {name: _registry_keys(path.read_text(encoding="utf-8")) for name, path in governed.items()}
    for pattern in ("**/*.yaml", "**/*.yml"):
        for path in find(pattern, root):
            if path in governed.values() or path.relative_to(root).parts[0] in NOT_READ:
                continue
            found = _registry_keys(path.read_text(encoding="utf-8"))
            problems += [f"{path.relative_to(root)}: has the shape of the {name} ({', '.join(sorted(want))})"
                         for name, want in keys.items() if want and want <= found]
    return problems


def _string_constants(trees):
    """name -> every string a module or class binds it to, so ``self.GRANT_RECORD`` can be read."""
    known = {}
    for tree in trees:
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant) \
                    and isinstance(node.value.value, str):
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    name = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
                    if name:
                        known.setdefault(name, set()).add(node.value.value)
    return known


class _Acts(ast.NodeVisitor):
    def __init__(self, module, constants):
        self.module, self.constants, self.scope, self.found, self.names = module, constants, [], Counter(), {}

    def _add(self, act):
        self.found[(self.module, ".".join(self.scope) or "<module>", act)] += 1

    def visit_ImportFrom(self, node):
        for alias in node.names:
            if alias.name in PLANE:
                self.names[alias.asname or alias.name] = alias.name

    def _define(self, node):
        for part in (*getattr(node, "decorator_list", ()), *getattr(node, "bases", ())):
            self.visit(part)
        self.scope.append(node.name)
        if not isinstance(node, ast.ClassDef) and GRANTING.match(node.name):
            self._add("defines:grant")
        if isinstance(node, ast.ClassDef) and node.name in PLANE:
            self._add("defines:" + node.name)
        args = getattr(node, "args", None)              # annotations name a type; they do not use it
        for default in [*args.defaults, *filter(None, args.kw_defaults)] if args else ():
            self.visit(default)
        for child in node.body:
            self.visit(child)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _define

    def visit_AnnAssign(self, node):
        if node.value is not None:
            self.visit(node.value)

    def _plane(self, node):
        name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else None
        return self.names.get(name, name) if name in PLANE or (isinstance(node, ast.Name) and name in self.names) \
            else None

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load) and self._plane(node):
            self._add("builds:" + self._plane(node))

    def visit_Attribute(self, node):
        if isinstance(node.ctx, ast.Load) and self._plane(node):
            self._add("builds:" + self._plane(node))
        elif not self._plane(node.value) or node.attr.startswith("__"):     # AuthorityOffice.scope_digest(...)
            self.visit(node.value)

    def visit_Constant(self, node):
        if node.value in PLANE if isinstance(node.value, str) else False:
            self._add("names:" + node.value)            # getattr(module, "ConsequenceGate")

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id in {"isinstance", "issubclass"}:
            return
        keyed = next((k.value for k in node.keywords if k.arg == "record_type"), None)
        if isinstance(node.func, ast.Attribute) and node.func.attr == "append" \
                and getattr(node.func.value, "id", None) not in {"np", "numpy"} \
                and (keyed is not None or len(node.args) + len(node.keywords) >= 2):
            kind = keyed if keyed is not None else node.args[0]
            name = kind.id if isinstance(kind, ast.Name) else getattr(kind, "attr", None)
            values = {kind.value} if isinstance(kind, ast.Constant) else self.constants.get(name, {None})
            for value in sorted(map(str, values & (AUTHORITY_RECORDS | {None}))):
                self._add("records:" + ("unread" if value == "None" else value))
        self.generic_visit(node)


def authority_acts(root):
    """Every authority act in the repository's own code: (file, function, act) -> count."""
    trees = {}
    for path in find("**/*.py", root):
        relative = path.relative_to(root)
        if relative.parts[0] not in NOT_READ and path != Path(__file__).resolve():
            trees[relative.as_posix()] = ast.parse(path.read_text(encoding="utf-8"), str(relative))
    constants, found = _string_constants(trees.values()), Counter()
    for module, tree in trees.items():
        visitor = _Acts(module, constants)
        visitor.visit(tree)
        found.update(visitor.found)
    return found


def act_problems(root, listed):
    """Acts nobody listed, entries that no longer hold, and a second owner of a canonical act."""
    problems, entries, owners = [], {}, {}
    for e in listed:
        key = (e["module"], e["function"], e["act"])
        where = " ".join(key)
        if key in entries:
            problems.append(f"{where}: listed twice")
        if e.get("role") not in ROLES or not str(e.get("why", "")).strip():
            problems.append(f"{where}: needs a role ({', '.join(ROLES)}) and a reason")
        if e["module"].split("/")[0] in {"greg", "policy", "provenance"} and not e["act"].startswith("defines:grant") \
                and e.get("role") not in {"canonical", "canonical_part"}:
            problems.append(f"{where}: on GREG's own path this can only be canonical or part of it")
        entries[key] = e["count"]
        if e.get("role") == "canonical":
            owners.setdefault(e["act"], set()).add(e["module"])
    found = authority_acts(root)
    for key in sorted(found.keys() | entries.keys()):
        if found[key] != entries.get(key, 0):
            problems.append(f"{' '.join(key)}: {found[key]} in the code, {entries.get(key, 0)} listed in {ACTS}")
    problems += [f"{act}: more than one canonical owner: {sorted(modules)}"
                 for act, modules in sorted(owners.items()) if act != "defines:grant" and len(modules) > 1]
    return problems


def main():
    failures = []
    print(f"{'artifact':<20} {'found':<6} paths")
    for name, (pattern, expected, meaning) in SINGLETONS.items():
        hits = find(pattern)
        rel = [str(p.relative_to(ROOT)) for p in hits]
        print(f"{name:<20} {len(hits):<6} {', '.join(rel) if rel else '(none)'}")
        if len(hits) > expected:
            failures.append(f"{name}: {len(hits)} found (expected {expected}) — {meaning}: {rel}")
        elif len(hits) < expected:
            failures.append(f"{name}: MISSING (expected {expected})")
    failures += content_problems(ROOT)
    listed = json.loads((ROOT / ACTS).read_text(encoding="utf-8"))["acts"]
    failures += act_problems(ROOT, listed)
    print(f"{'authority acts':<20} {len(listed):<6} listed in {ACTS}")

    print()
    for failure in failures:
        print(f"FAIL {failure}")
    if failures:
        print(f"\n{len(failures)} authority-duplication failure(s)")
        return 1
    print("exactly one source of authority for each governed artifact, and no unlisted authority act")
    return 0


if __name__ == "__main__":
    sys.exit(main())
