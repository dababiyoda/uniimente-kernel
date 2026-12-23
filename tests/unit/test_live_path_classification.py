"""Nothing outside greg/ loads with the body unseen, and a retired alternate cannot load through a second package.

Directive 2026-10-28, section 66: "preserved historical evidence must not silently remain live production
architecture"; section 52: "Preserving history does not require preserving active ambiguity." Work unit MU-H.

tests/unit/test_canonical_owner_guard.py refuses a direct reference, in a file under greg/, to an alternate the owner
registry marks HISTORICAL or RETIRED. Two ways stayed open: a module no registry record names was not looked at, and
an alternate reached through another package (greg -> foundry -> business) was not followed. Here:

1. the live set is computed, never listed by hand. Statically: every module under greg/ is a starting point (the
   body, the CLI and each child process greg starts with ``-m`` are among them), and imports are followed through every
   repository package with that guard's resolver, ``Reach``, plus each implementation foundry.systems registers and
   constant ``-m <module>`` arguments. At run time: a fresh interpreter imports greg.body and greg.cli and lists what
   it loaded from this repository;
2. every live module outside greg/ has exactly one row in live_path_classification.yaml, which quotes the existing
   record it follows. A row's class must agree with the owner registry, with foundry.systems.ALTERNATES and with the
   repository-metabolism disposition, or name the later record that replaces the disposition;
3. the rows no record settles (NEEDS_FOUNDER_DECISION) and the overridden dispositions are pinned below. Both lists
   only shrink. A class that is not an active owner also pins who imports it;
4. no live module in any package reaches a HISTORICAL or RETIRED alternate of the owner registry.

Limits. greg/ itself is one owner record (OWN-0008): a module inside greg/ is only checked against the registry and for
a docstring whose paragraph opens by declaring it historical. A ``path`` row covers what is added to that package
later. A dynamic import whose name is computed fails, unless ALLOWED_DYNAMIC here (outside greg/) or in that guard
(greg/) lists it, and so does a computed ``-m`` module, unless ALLOWED_STARTED lists it; a module executed from a file
path, or code in a string, is not followed. The run-time half sees what importing the two entry points loads, not what
a mission loads later. The test reads code and data; it attaches, activates and
retires nothing.
"""
from __future__ import annotations

import ast
from collections import deque
import fnmatch
from functools import lru_cache
import json
from pathlib import Path
import re
import subprocess
import sys

import yaml

from tests.unit import test_canonical_owner_guard as guard

ROOT = Path(__file__).resolve().parents[2]
ROWS = Path(__file__).with_name("live_path_classification.yaml")
METABOLISM = ROOT / "docs/collaboration/REPOSITORY-METABOLISM-2026-09-25.json"
ENTRY_POINTS = ("greg.body", "greg.cli")
SOURCE_ROOTS = ("", "tools")          # greg/capabilities.py puts tools/ on sys.path for offline_test

OWNERS = ("CANONICAL", "MECHANISM")
KEPT = ("ALTERNATE", "CANDIDATE", "RESEARCH", "EVIDENCE_READER", "NEEDS_FOUNDER_DECISION")     # these pin importers
NOT_LIVE = ("HISTORICAL", "RETIRED")
# Shrink-only. A row leaves the first when a founder ruling or a code change settles it; adding one is a reviewed
# change to this test. The second is every row that sets a repository-metabolism disposition aside.
UNSETTLED = frozenset({"morphogenesis"})
OVERRIDDEN = frozenset({"foundry", "business", "business.commercial_loop", "capital", "embassy"})
# What a row may say about a path whose latest repository-metabolism bucket is one of these.
BUCKET_CLASSES = {"C": ("ALTERNATE", "CANDIDATE", "NEEDS_FOUNDER_DECISION"),
                  "E": ("RESEARCH", "MECHANISM", "ALTERNATE", "CANDIDATE", "NEEDS_FOUNDER_DECISION"),
                  "F": ("NEEDS_FOUNDER_DECISION",)}
# Computed imports in live modules outside greg/, by (file, scope). That guard's own test covers those in greg/.
ALLOWED_DYNAMIC = {
    ("foundry/systems/__init__.py", "module"):
        "imports a name of SYSTEMS or ALTERNATES; every one of them is followed",
    ("foundry/completion.py", "run"):
        "imports a registered implementation of a numbered system; every one of them is followed",
}
# Lists that start ``-m`` with a computed module name, in any live module, by (file, scope).
ALLOWED_STARTED = {
    ("foundry/systems/mcp_gateway.py", "_params"):
        "starts the module an MCP provider record names; inside a body's worker only foundry.mcp.foundry_server passes",
}
DECLARES_ITSELF = re.compile(      # the first words of a paragraph
    r"(?i)(?:\A|\n\s*\n)[\s*`]*(?:status\W+)?(?:historical|retired|superseded|archived|obsolete)\b\W*(?:[.:;]|by\b|\Z)")


# -- the live set ------------------------------------------------------------------------------------------------

def source_file(module: str, root: Path) -> Path | None:
    return next((p for top in SOURCE_ROOTS if (p := guard.module_file(module, Path(root, top)))), None)


def owner_module(reference: str, root: Path) -> str | None:
    """The repository module a dotted reference lies in (``a.b.name`` -> ``a.b``)."""
    while reference:
        if source_file(reference, root):
            return reference
        reference = reference.rpartition(".")[0]
    return None


def started_modules(tree: ast.AST) -> tuple[set[str], list[tuple[int, str]]]:
    """Modules passed as ``-m`` in an argument list: the constant names, and (line, scope) of each computed one.
    ``git commit -m <message>`` is not a module."""
    names, computed = set(), []
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            words = [guard._str(e) for e in node.elts]
            for n, word in enumerate(words[:-1]):
                if word == "-m" and "commit" not in words[:n]:
                    if words[n + 1] is not None:
                        names.add(words[n + 1])
                    else:
                        line = node.elts[n + 1].lineno
                        inside = [s for s in guard._scopes(tree) if s[0] <= line <= s[1]]
                        computed.append((line, max(inside)[2] if inside else "module"))
    return names, computed


def registered_systems(root: Path) -> tuple[set[str], set[str]]:
    """(canonical, alternate only) module names foundry/systems/__init__.py can import by number."""
    path = source_file("foundry.systems", root)
    tables = {"SYSTEMS": {}, "ALTERNATES": {}}
    for node in guard.parse(path).body if path else ():
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") in tables:
            tables[node.targets[0].id] = ast.literal_eval(node.value)
    first = {f"foundry.systems.{n}" for n in tables["SYSTEMS"].values()}
    return first, {f"foundry.systems.{n}" for names in tables["ALTERNATES"].values() for n in names} - first


class Live:
    def __init__(self, root: Path = ROOT):
        self.root = root
        self.imports: dict[str, set[str]] = {}           # live module -> repository modules it names
        self.refs: dict[str, list[tuple[int, str]]] = {}
        self.unresolved: list[tuple[str, int, str]] = []
        self.started: list[tuple[str, int, str]] = []    # -m with a computed module name
        queue = deque(guard.module_name(p, root) for p in guard.python_files(root, "greg"))
        while queue:
            module = queue.popleft()
            if module in self.imports:
                continue
            path = source_file(module, root)
            tree = guard.parse(path)
            reach = guard.Reach(tree, module, path.name == "__init__.py")
            self.refs[module] = reach.refs
            relative = path.relative_to(root).as_posix()
            self.unresolved += [(relative, line, scope) for line, scope in reach.unresolved_scopes()]
            started, computed = started_modules(tree)
            self.started += [(relative, line, scope) for line, scope in computed]
            named = {owner_module(ref, root) for ref in {r for _, r in reach.refs} | started}
            if module == "foundry.systems":
                named |= {m for group in registered_systems(root) for m in group if source_file(m, root)}
            self.imports[module] = named - {None, module}
            packages = {module.rsplit(".", n)[0] for n in range(1, module.count(".") + 1)}      # importing a.b runs a
            # a directory without __init__.py (scripts/, verifier/) runs nothing: only its modules are live
            queue.extend(self.imports[module] | {p for p in packages if source_file(p, root)})

    @property
    def outside(self) -> set[str]:
        return {m for m in self.imports if m.split(".")[0] != "greg"}

    def importers(self, modules: set[str]) -> set[str]:
        return {m for m, named in self.imports.items() if named & modules and m not in modules}


@lru_cache(maxsize=1)
def live() -> Live:
    return Live()


@lru_cache(maxsize=1)
def loaded() -> frozenset[str]:
    """Repository modules in ``sys.modules`` after a fresh interpreter imports the entry points."""
    probe = ("import importlib, json, sys\n"
             f"for name in {ENTRY_POINTS!r}: importlib.import_module(name)\n"
             "print(json.dumps({n: getattr(m, '__file__', None) for n, m in list(sys.modules.items())}))\n")
    done = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    files = json.loads(done.stdout.splitlines()[-1])
    return frozenset(n for n, f in files.items() if f and n != "__main__" and Path(f).resolve().is_relative_to(ROOT)
                     and "site-packages" not in f)


# -- the rows ----------------------------------------------------------------------------------------------------

def load_rows(path: Path = ROWS) -> list[dict]:
    return yaml.safe_load(path.read_text())["rows"]


def row_of(module: str, rows: list[dict]) -> dict | None:
    """The row that names the module, else the row of the nearest package a ``path`` row covers. A package whose
    modules are listed one by one stops the search: its other modules belong to no row."""
    named = next((r for r in rows if module in r.get("modules", ())), None)
    package = module
    while named is None and package:
        named = next((r for r in rows if r.get("path") == package), None)
        if named is None and any(package in r.get("modules", ()) for r in rows) and package != module:
            return None
        package = package.rpartition(".")[0]
    return named


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def shape_problems(rows: list[dict], root: Path = ROOT, unsettled=UNSETTLED, overridden=OVERRIDDEN) -> list[str]:
    out = []
    names = [n for r in rows for n in r.get("modules", [r.get("path")])]
    out += [f"{n}: named by more than one row" for n in sorted({n for n in names if names.count(n) > 1})]
    for r in rows:
        rid, cls = r["id"], r.get("class")
        if cls not in OWNERS + KEPT + NOT_LIVE:
            out.append(f"{rid}: unknown class {cls!r}")
        if ("path" in r) == ("modules" in r) or not str(r.get("why") or "").strip():
            out.append(f"{rid}: a row names a path or modules, not both, and says why")
        if "path" in r and cls not in OWNERS:
            out.append(f"{rid}: only an active owner covers a whole package; list the modules of a {cls}")
        if cls in KEPT and not r.get("importers"):
            out.append(f"{rid}: a {cls} names who imports it")
        for source in [r] + ([r["against"]] if "against" in r else []):
            file = root / str(source.get("record"))
            quote = _norm(str(source.get("quote") or ""))
            if not file.is_file() or not quote.strip() or quote not in _norm(file.read_text(encoding="utf-8")):
                out.append(f"{rid}: {source.get('record')} does not hold the quoted text")
        if cls == "NEEDS_FOUNDER_DECISION" and not (r.get("against") and r.get("decision_needed")):
            out.append(f"{rid}: an unsettled row quotes the record on each side and says what is to be decided")
    undecided = {r["id"] for r in rows if r.get("class") == "NEEDS_FOUNDER_DECISION"}
    for what, have, pin in (("unsettled", undecided, unsettled),
                            ("overridden", {r["id"] for r in rows if r.get("overrides")}, overridden)):
        out += [f"{i}: {what}, and not in the pinned list; the list only shrinks" for i in sorted(have - pin)]
        out += [f"{i}: pinned as {what} and no longer so: remove it from the pin" for i in sorted(pin - have)]
    return out


def unseen(modules, rows: list[dict]) -> list[str]:
    """Live modules no row names, or that a row says may not load."""
    out = []
    for module in sorted(modules):
        row = row_of(module, rows)
        if row is None:
            out.append(f"{module} loads with the body and no row of {ROWS.name} says what it is: quote the record that "
                       f"does, or stop importing it")
        elif row.get("class") in NOT_LIVE:
            out.append(f"{module} loads with the body and is {row['class']} ({row['id']})")
    return out


def importer_problems(graph: Live, rows: list[dict]) -> list[str]:
    out = []
    for r in rows:
        if r.get("class") in KEPT:
            have, pinned = graph.importers(set(r["modules"])), set(r.get("importers") or ())
            out += [f"{r['id']} ({r['class']}) gained the importer {m}" for m in sorted(have - pinned)]
            out += [f"{r['id']}: {m} no longer imports it: remove it from importers" for m in sorted(pinned - have)]
        out += [f"{r['id']}: {m} is not live any more: remove it"
                for m in r.get("modules", ()) if m not in graph.imports]
        if "path" in r and r["path"] not in graph.imports:
            out.append(f"{r['id']}: nothing live is under {r['path']}: remove the row")
    return out


# -- agreement with the existing records -------------------------------------------------------------------------

def registry_problems(modules, rows: list[dict], records: list[dict]) -> list[str]:
    """A row says what the owner registry says, where the registry names the module."""
    out = []
    for record in records:
        for role, entry in guard.entries(record):
            module = entry["module"]
            if module not in modules or role == "distinct":
                continue
            says = {"canonical": "CANONICAL", "candidate": "CANDIDATE"}.get(role) or entry["status"]
            if says in NOT_LIVE and entry.get("qualnames"):
                continue                                     # part of a module: retired_references reads the names
            row = row_of(module, rows)
            if row is not None and row["class"] != says:
                out.append(f"{module} is {says} in {record['record_id']} and {row['class']} in row {row['id']}")
    return out


def entry_paths(entry: dict) -> list[str]:
    """The paths an entry of the repository metabolism names, without its parenthesised remarks."""
    return [p.strip() for p in re.sub(r"\(.*?\)", "", entry["path"]).split(" + ") if p.strip()]


def bucket(module: str, entries: list[dict], root: Path = ROOT) -> tuple[str, str] | None:
    """(bucket, disposition) of the most specific kernel entry for a module's file; the later one on a tie."""
    path, best = source_file(module, root).relative_to(root).as_posix(), None
    for entry in entries:
        for named in entry_paths(entry) if entry["repo"] == "uniimente-kernel" else ():
            if path == named or fnmatch.fnmatch(path, named) or named.endswith("/") and path.startswith(named):
                if best is None or len(named) >= best[0]:
                    best = len(named), entry["bucket"], entry["disposition"]
    return best and best[1:]


def metabolism_problems(modules, rows: list[dict], entries: list[dict], root: Path = ROOT) -> list[str]:
    out = []
    for module in sorted(modules):
        row, found = row_of(module, rows), bucket(module, entries, root)
        if row is None or found is None or row.get("overrides"):
            continue
        if row["class"] not in BUCKET_CLASSES.get(found[0], (row["class"],)):
            out.append(f"{module} is {found[1]!r} (bucket {found[0]}) in {METABOLISM.name} and {row['class']} in row "
                       f"{row['id']}: name the later record that replaces it (overrides), or change the class")
    return out


def retired_references(graph: Live, records: list[dict]) -> list[str]:
    """guard.retired_imports for every live module of every package, not only the files under greg/."""
    banned = [(r["record_id"], e) for r in records for e in r.get("alternates") or [] if e.get("status") in NOT_LIVE]
    return sorted({f"{module}:{line} reaches {ref}, a {e['status']} alternate of {rid}"
                   for rid, e in banned for module, refs in graph.refs.items() if module != e["module"]
                   for line, ref in refs if guard._hits(ref, e["module"], e.get("qualnames") or [])})


def self_declared(graph: Live) -> list[str]:
    """Live modules, greg/ included, whose docstring opens a paragraph by calling the module historical or retired."""
    return sorted(m for m in graph.imports if DECLARES_ITSELF.search(
        ast.get_docstring(guard.parse(source_file(m, graph.root))) or ""))


def function_records() -> list[dict]:
    return guard.load()["function_owner_records"]


# -- the repository ----------------------------------------------------------------------------------------------

def test_every_row_quotes_a_record_and_the_open_lists_only_shrink():
    assert shape_problems(load_rows()) == []


def test_every_module_the_body_can_import_outside_greg_is_classified():
    graph = live()
    assert len(graph.outside) > 100 and {"policy.consequence_gate", "foundry.systems.portal"} <= graph.outside
    assert unseen(graph.outside, load_rows()) == []


def test_every_module_a_real_interpreter_loads_with_the_body_is_classified_and_was_seen_statically():
    outside = {m for m in loaded() if m.split(".")[0] != "greg"}
    assert {"policy.consequence_gate", "offline_test"} <= outside
    assert unseen(outside, load_rows()) == []
    assert sorted(loaded() - set(live().imports)) == []


def test_kept_code_has_no_importer_its_row_does_not_name():
    assert importer_problems(live(), load_rows()) == []


def test_the_rows_agree_with_the_owner_registry_the_foundry_and_the_repository_metabolism():
    rows, outside = load_rows(), live().outside
    assert registry_problems(outside, rows, function_records()) == []
    assert metabolism_problems(outside, rows, json.loads(METABOLISM.read_text())["entries"]) == []
    canonical, alternates = registered_systems(ROOT)
    assert alternates and {row_of(m, rows)["class"] for m in alternates} == {"ALTERNATE"}
    assert {row_of(m, rows)["class"] for m in canonical} == {"CANONICAL"}


def test_no_live_module_of_any_package_reaches_a_retired_or_historical_alternate():
    assert retired_references(live(), function_records()) == []


def test_no_live_module_calls_itself_historical():
    assert self_declared(live()) == []


def test_every_computed_import_outside_greg_on_the_live_path_is_accounted_for():
    found = {(path, scope): line for path, line, scope in live().unresolved if not path.startswith("greg/")}
    assert {k: v for k, v in found.items() if k not in ALLOWED_DYNAMIC} == {}
    assert [k for k in ALLOWED_DYNAMIC if k not in found] == []


def test_every_child_process_started_by_a_computed_module_name_is_accounted_for():
    found = {(path, scope): line for path, line, scope in live().started}
    assert {k: v for k, v in found.items() if k not in ALLOWED_STARTED} == {}
    assert [k for k in ALLOWED_STARTED if k not in found] == []


# -- the guard itself, on planted code ---------------------------------------------------------------------------

def _tree(tmp_path: Path, extra: dict[str, str] | None = None) -> Path:
    files = {"greg/__init__.py": "", "greg/body.py": "import foundry\n", "foundry/__init__.py": "",
             "lab/__init__.py": "", "lab/old.py": "LADDER = ()\ndef keep(): pass\n", "lab/other.py": ""} | (extra or {})
    for relative, text in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


FOUNDRY = {"id": "foundry", "class": "CANONICAL", "path": "foundry", "why": "x"}


def test_an_unlisted_package_is_reported_however_it_is_reached(tmp_path):
    assert unseen(Live(_tree(tmp_path / "clean")).outside, [FOUNDRY]) == []
    for n, text in enumerate((
            "import lab.old\n", "from lab import old\n", "from lab.old import LADDER\n",
            "def f():\n    from lab import old\n    return old\n",
            "import importlib\nM = importlib.import_module('lab.old')\n", "M = __import__('lab.old')\n",
            "import sys\nARGV = [sys.executable, '-m', 'lab.old']\n")):
        graph = Live(_tree(tmp_path / str(n), {"foundry/__init__.py": text}))     # two hops: greg -> foundry -> lab
        assert "lab.old" in graph.outside, text
        assert {line.split()[0] for line in unseen(graph.outside, [FOUNDRY])} == {"lab", "lab.old"}, text


def test_a_module_of_a_directory_without_an_init_file_is_reported_by_name(tmp_path):
    graph = Live(_tree(tmp_path, {"foundry/__init__.py": "import bench.run\n", "bench/run.py": ""}))
    assert [line.split()[0] for line in unseen(graph.outside, [FOUNDRY])] == ["bench.run"]


def test_a_computed_child_module_is_reported_and_a_commit_message_is_not(tmp_path):
    graph = Live(_tree(tmp_path, {"foundry/__init__.py": (
        "import sys\ndef start(name):\n    return [sys.executable, '-m', name]\n"
        "def commit(text):\n    return ['git', 'commit', '-q', '-m', text]\n")}))
    assert graph.started == [("foundry/__init__.py", 3, "start")]


def test_a_registered_foundry_implementation_is_live_without_a_literal_import(tmp_path):
    graph = Live(_tree(tmp_path, {
        "greg/body.py": "import foundry.systems\n", "foundry/systems/second.py": "import lab.old\n",
        "foundry/systems/first.py": "",
        "foundry/systems/__init__.py": "import importlib\nSYSTEMS = {1: 'first'}\nALTERNATES = {1: ('second',)}\n"
                                       "def module(n):\n    return importlib.import_module(f'foundry.systems.{n}')\n"}))
    assert {"foundry.systems.first", "foundry.systems.second", "lab.old"} <= graph.outside
    assert [(p, s) for p, _, s in graph.unresolved] == [("foundry/systems/__init__.py", "module")]


def test_a_listed_package_does_not_cover_its_other_modules_and_a_historical_row_never_loads(tmp_path):
    graph = Live(_tree(tmp_path, {"foundry/__init__.py": "import lab.old, lab.other\n"}))
    listed = {"id": "lab", "class": "MECHANISM", "modules": ["lab", "lab.old"], "why": "x"}
    assert [line.split()[0] for line in unseen(graph.outside, [FOUNDRY, listed])] == ["lab.other"]
    for status in NOT_LIVE:
        row = {**listed, "class": status, "modules": ["lab", "lab.old", "lab.other"]}
        assert all(status in line for line in unseen(graph.outside, [FOUNDRY, row]))
        assert len(unseen(graph.outside, [FOUNDRY, row])) == 3


def test_a_new_importer_of_kept_code_and_a_stale_row_are_reported(tmp_path):
    graph = Live(_tree(tmp_path, {"foundry/__init__.py": "import lab.old\n", "greg/new.py": "import lab.old\n"}))
    row = {"id": "lab", "class": "RESEARCH", "modules": ["lab", "lab.old"], "importers": ["foundry"], "why": "x"}
    assert importer_problems(graph, [row]) == ["lab (RESEARCH) gained the importer greg.new"]
    row = {**row, "modules": ["lab", "lab.old", "lab.gone"], "importers": ["foundry", "greg.new", "greg.left"]}
    assert importer_problems(graph, [row]) == ["lab: greg.left no longer imports it: remove it from importers",
                                               "lab: lab.gone is not live any more: remove it"]


def test_a_retired_alternate_reached_through_a_second_package_is_refused(tmp_path):
    record = {"record_id": "OWN-FN-X", "alternates": [
        {"module": "lab.old", "qualnames": ["LADDER"], "status": "HISTORICAL"},
        {"module": "lab.other", "status": "RETIRED"}]}
    root = _tree(tmp_path, {"foundry/__init__.py": "from lab.old import LADDER\nimport lab.other\n"})
    assert guard.retired_imports([{**record, "function": "x"}], root) == []           # the per-file guard cannot see it
    found = retired_references(Live(root), [record])
    assert [f.split(",")[0] for f in found] == ["foundry:1 reaches lab.old.LADDER", "foundry:2 reaches lab.other"]
    fine = _tree(tmp_path / "fine", {"foundry/__init__.py": "from lab.old import keep\n"})
    assert retired_references(Live(fine), [record]) == []


def test_a_row_cannot_contradict_the_records_it_follows():
    rows, outside = load_rows(), live().outside
    entries = json.loads(METABOLISM.read_text())["entries"]

    def with_class(rid, cls, **more):
        return [{**r, "class": cls, **more} if r["id"] == rid else r for r in rows]

    # the finding this guard was written for: morphogenesis/ is recorded HISTORICAL and loads with the body
    assert {p.split()[0] for p in metabolism_problems(outside, with_class("morphogenesis", "CANONICAL"), entries)} == {
        "morphogenesis", "morphogenesis.contracts", "morphogenesis.engine"}
    assert "morphogenesis" in " ".join(shape_problems(with_class("morphogenesis", "CANONICAL")))
    assert any("not in the pinned list" in p for p in shape_problems(with_class("loom", "NEEDS_FOUNDER_DECISION")))
    escaped = shape_problems(with_class("morphogenesis", "CANONICAL", overrides="x"))
    assert any("not in the pinned list" in p for p in escaped)
    misquoted = shape_problems(with_class("loom", "MECHANISM", quote="no such words"))
    assert any("does not hold the quoted text" in p for p in misquoted)
    assert registry_problems(outside, with_class("omnimorph", "CANONICAL"), function_records()) != []
    assert registry_problems(outside, with_class("egregore.goal_gravity", "CANONICAL"), function_records()) != []


def test_a_docstring_that_declares_its_module_historical_is_reported(tmp_path):
    graph = Live(_tree(tmp_path, {"greg/a.py": '"""Status: HISTORICAL. Kept for replay."""\n',
                                  "greg/b.py": '"""Ledger.\n\nSuperseded by greg.body."""\n',
                                  "greg/c.py": '"""Reads historical records; superseded goals never wake."""\n'}))
    assert self_declared(graph) == ["greg.a", "greg.b"]
