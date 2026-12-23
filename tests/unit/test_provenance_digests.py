"""provenance.digests reproduces every rule the private copies used, byte for byte.

The copies were not interchangeable (ASCII escaping, NaN, ``default=str``,
spaced separators), so each migrated module is checked against the exact
expression it carried before the migration. A changed byte here would change
digests that persisted records already carry.
"""
from __future__ import annotations

import ast
import hashlib
import importlib
import json
import math
import re
import warnings
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

import pytest

from egregore.contracts import canonical_json
from provenance import digests
from tests.unit import test_canonical_owner_guard as owner_guard

ROOT = Path(__file__).resolve().parents[2]
VALUES = [
    {"b": 1, "a": [1, 2.5, None, True], "z": {"y": "x"}},
    {"name": "Café ☕ 東京", "n": -0.0},
    [],
    "plain",
]


def _old_ascii(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":")).encode()


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


# module -> (helper name, the expression the module carried before migration)
MIGRATED = {
    "foundry.systems.agent_commerce": ("_canon", _old_ascii),
    "foundry.systems.containers": ("_canon", _old_ascii),
    "foundry.systems.discovery": ("_canon", _old_ascii),
    "foundry.systems.embassy_wire": ("_sha", lambda v: _sha(_old_ascii(v))),
    "foundry.systems.marketplace": ("_canon", _old_ascii),
    "foundry.systems.shell": ("_canon", _old_ascii),
    "foundry.systems.webserver": ("_canon", _old_ascii),
    "foundry.systems.commissioning": ("_sha", lambda v: _sha(_old_ascii(v))),
    "foundry.systems.commons": ("_sha", lambda v: _sha(_old_ascii(v))),
    "foundry.systems.federation": ("_canon", _old_ascii),
    "foundry.systems.promotion": ("_canon", _old_ascii),
    "foundry.systems.repair": ("_digest", lambda v: _sha(json.dumps(
        v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())),
    "foundry.systems.accounting": ("_hash", lambda v: _sha(json.dumps(v, sort_keys=True).encode())),
    "foundry.completion": ("_hash", lambda v: _sha(json.dumps(v, sort_keys=True, default=str).encode())),
    "greg.institution": ("_canon", lambda v: json.dumps(
        v, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()),
    "greg.licensing": ("_digest", lambda v: _sha(json.dumps(
        v, sort_keys=True, separators=(",", ":"), default=str).encode())),
    "capabilities.router": ("_digest", lambda v: _sha(json.dumps(
        v, sort_keys=True, separators=(",", ":"), default=str).encode())),
    "provenance.ledger": ("sha256_json", lambda v: _sha(json.dumps(
        v, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8"))),
}


@pytest.mark.parametrize("module", sorted(MIGRATED))
@pytest.mark.parametrize("value", VALUES, ids=range(len(VALUES)))
def test_each_migrated_helper_keeps_its_original_bytes(module, value):
    name, original = MIGRATED[module]
    helper = getattr(importlib.import_module(module), name)
    assert helper(value) == original(value)


@pytest.mark.parametrize("module", ["foundry.systems.containers", "foundry.systems.media_engine",
                                    "foundry.systems.repair", "greg.institution"])
def test_byte_digest_helpers_keep_their_bytes(module):
    name = {"foundry.systems.containers": "_digest", "foundry.systems.repair": "_sha256"}.get(module, "_sha")
    helper = getattr(importlib.import_module(module), name)
    assert helper(b"\x00abc\xff") == _sha(b"\x00abc\xff")


def test_the_rules_really_differ_so_none_may_be_swapped_for_another():
    value = {"name": "Café"}
    assert digests.compact_json_bytes(value) != digests.compact_json_bytes(value, ensure_ascii=False)
    assert digests.compact_json_bytes(value) != digests.compact_json_bytes(value, separators=None)
    assert digests.compact_json_bytes(float("nan")) == b"NaN"
    with pytest.raises(ValueError):
        digests.compact_json_bytes(math.nan, allow_nan=False)
    with pytest.raises(TypeError):
        digests.compact_json_bytes({1, 2})
    assert digests.compact_json_bytes({1}, default=str) == b'"{1}"'


def test_the_strict_rule_matches_the_canonical_contract():
    for value in VALUES:
        strict = digests.compact_json_bytes(value, ensure_ascii=False, allow_nan=False)
        assert strict == canonical_json(value).encode("utf-8")


def test_file_and_time_helpers(tmp_path):
    path = tmp_path / "blob"
    path.write_bytes(b"evidence")
    assert digests.sha256_file(path) == _sha(b"evidence")
    stamp = digests.utc_now_z()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", stamp)
    assert digests.utc_now().tzinfo is timezone.utc
    assert abs(datetime.fromisoformat(stamp.replace("Z", "+00:00")) - digests.utc_now()).total_seconds() < 5


@pytest.mark.parametrize("module, name, shared", [
    ("greg.backup", "_now", digests.utc_now),
    ("provenance.ledger", "_now", digests.utc_now_z),
])
def test_timestamp_helpers_are_the_shared_one(module, name, shared):
    assert getattr(importlib.import_module(module), name) is shared


def test_default_str_rule_still_stringifies_unknown_objects():
    from provenance.ledger import sha256_json
    assert sha256_json({"at": {1}}) == _sha(b'{"at":"{1}"}')


HELPER_NAMES = {"_canon", "_canonical_json", "_digest", "_hash", "_json_digest", "_now", "_sha", "_sha256"}
HELPER_BODY = re.compile(r"hashlib|json\.dumps|datetime\.now")
# Frozen evaluation runners are pinned by their freezes and are out of scope; tests may hash as they like.
SKIP = ("tests/", "cortex/evaluation/", "docs/collaboration/lineage-archive/")

PINNED = "source hash pinned by a freeze, spec or evidence record; adopt at its next deliberate re-freeze"
SEALED = "runs or is loaded inside a sealed evolution sandbox that may import no other kernel package"
SCRIPT = "standalone script run without the repository on sys.path"
# Every private digest or timestamp helper still defined outside provenance.digests, and why it stays.
# The list may only shrink: a new copy fails, and so does an entry whose copy is gone.
KEPT = {
    "adapters/daleobanks_opportunity.py::_sha256": PINNED,
    "business/commercial_loop.py::_now": PINNED,
    "business/genome.py::_now": PINNED,
    "compiler/ucl_compiler.py::_canon": PINNED + " (and a doctrine-block rule, not JSON)",
    "events/spine.py::_now": PINNED,
    "evolution/capsule.py::_now": SEALED,
    "evolution/migration/engines.py::_now": SEALED,
    "evolution/repair/detector.py::_now": SEALED,
    "evolution/repair/disable.py::_now": SEALED,
    "foundry/systems/federation.py::_digest": "a different format: the HTTP Digest header, base64 'SHA-256='",
    "foundry/territory.py::_now": PINNED,
    "greg/cognition/evolution.py::_sha": PINNED,
    "greg/cognition/evolution_room.py::_sha": PINNED,
    "greg/cognition/genomes/admission.py::_sha": PINNED,
    "greg/cognition/genomes/search.py::_digest": PINNED,
    "greg/cognition/genomes/solvers_d.py::_digest": PINNED,
    "greg/workers.py::_sha": "protected surface: changes need founder or authorized review",
    "identity/machine_passport.py::_now": PINNED,
    "loom/ratify.py::_now": PINNED,
    "memory/affect.py::_now": SEALED,
    "policy/consequence_gate.py::_now": "integrity-protected artifact: changes need INTEGRITY_AUTHORIZE",
    "provenance/commit_witness.py::_now": PINNED,
    "provenance/commit_witness.py::_canon": PINNED,
    "scripts/build_mind_evidence_index.py::_sha": SCRIPT,
    "scripts/check_release_exclusions.py::_digest": SCRIPT,
    "scripts/data_exposure_ledger.py::_canon": SCRIPT,
    "scripts/mind_status.py::_sha": SCRIPT,
    "twins/tribunal.py::_now": SEALED,
}


def _private_helpers():
    found = set()
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(SKIP) or "/." in "/" + rel:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in tree.body:
            if (isinstance(node, ast.FunctionDef) and node.name in HELPER_NAMES
                    and HELPER_BODY.search(ast.unparse(node))):
                found.add(f"{rel}::{node.name}")
    return found


def test_no_new_private_digest_or_timestamp_rules():
    """A new module imports provenance.digests instead of defining its own look-alike rule."""
    new = sorted(_private_helpers() - set(KEPT))
    assert not new, "use provenance.digests (or record why not in KEPT): " + ", ".join(new)


def test_kept_list_only_shrinks():
    gone = sorted(set(KEPT) - _private_helpers())
    assert not gone, "these copies are gone; delete them from KEPT: " + ", ".join(gone)


# -- sha256_json's default rule written again, under any name (MW-C remainder, 2026-12-01) -----------------------
# provenance.digests.sha256_json(value) is "sha256:" + sha256(json.dumps(value, sort_keys=True,
# separators=(",", ":")).encode()).hexdigest(). The ratchet above reads module-level helpers by NAME, so a method, a
# renamed helper and an inline expression that hash the same bytes all pass it (OrganManifest.digest, the three
# inputs_digest functions and more: docs/evidence/canonical-owner-guard-2026-11-21/README.md, 2026-12-01). This one
# reads the EXPRESSION, and counts it per scope: in any scope (a function or method at any depth, a class body, the
# module itself, a lambda counting as part of the scope that writes it), each sha256 object the scope feeds
# json.dumps(x, sort_keys=True, separators=(",", ":")) encoded and takes the hex digest of. Fed: the text or its bytes
# given to the constructor, directly or through local names (chained and tuple assignments too), with no .update()
# on it; or given to the one .update() of a name bound to a constructor called with no data. Hex digest: .hexdigest()
# or .digest().hex() on that same object (the constructor call, or a name bound to it). Since the round-3 review
# (2026-12-01) it also reads: dumps and sha256 under another name (``from json import dumps as d``, ``from hashlib
# import sha256 as s``, ``H = hashlib.sha256``); a keyword value or a ``**`` dict written as a name bound exactly once
# to a literal (in its scope, an enclosing function or the module) or as provenance.digests.COMPACT; sort_keys as
# json.dumps reads it (any true value); .encode() and bytes(text, ...) only with an encoding that writes ASCII as ASCII
# (the text is ASCII: ensure_ascii). Its scope is its own (DEFAULT_RULE_SKIP): cortex/evaluation/ is read, as guard 4
# reads it (GREG imports from it), except the frozen instruments guard 4 skips (``sealed_files``); the owner itself is
# excluded. Stated limits, missed: the text, the bytes or the hash object passed through a parameter, an attribute, a
# container, a helper or another scope; a name bound more than once, or to anything but a literal; a ``**`` built by
# a call (``dict(...)``); json.JSONEncoder(...).encode; one name bound to two hash objects in one scope.
OWNER = "provenance/digests.py"
DEFAULT_RULE_SKIP = ("tests/", "docs/collaboration/lineage-archive/")
DUMPS_DEFAULTS = {"ensure_ascii": True, "allow_nan": True, "check_circular": True, "skipkeys": False,
                  "indent": None, "default": None, "cls": None}
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
PRINTABLE_ASCII = "".join(map(chr, range(0x20, 0x7F)))   # what json.dumps writes with ensure_ascii (control escaped)
D1 = ("unmigrated: byte-identical to sha256_json, but completed docs/evidence/greg-genome-admission freezes record "
      "this file's current hash (the PINNED convention); whether such a freeze blocks a byte-identical refactor is "
      "founder/integrator decision D-1")
NO_PIN = ("unmigrated: byte-identical to sha256_json and recorded by no freeze; moving it is a runtime change outside "
          "the test-only MW-C remainder claim of 2026-12-01")
# Every scope that still hashes the default rule itself: (how many sha256 objects it feeds the rule, why it stays).
# Exact both ways: a new site, or one more in a kept scope, fails, and so does an entry whose scope has fewer or none
# (test_default_rule_kept_list_only_shrinks).
DEFAULT_RULE_KEPT = {
    "autonomy/levels.py::AutonomyAuthority._verified_grant": (1, (
        "unmigrated: inline, bare hex (no 'sha256:' prefix) kept as envelope_sha256 in the autonomy ledger, in a "
        "candidate class of the undecided OWN-FN-AUTONOMY-LEVELS that guard 4 compares whole; outside this claim")),
    "cortex/evaluation/natural_ops/extract.py::digest": (1, PINNED + (
        " (docs/evidence/greg-natural-ops-2026-10-21/freeze.json records this file's current hash); bare hex, no "
        "'sha256:' prefix")),
    "cortex/evaluation/resolution/harness.py::_digest": (1, PINNED + (
        " (docs/evidence/greg-abstention-resolution/2026-11-13/freeze.json records this file's current hash)")),
    "cortex/evaluation/resolution/suite.py::digest": (1, PINNED + (
        " (docs/evidence/greg-abstention-resolution/2026-11-13/freeze.json records this file's current hash)")),
    "developmental/cdpe.py::DevelopmentalProgramExecutor.run": (1, PINNED + (
        " (developmental_sweep/freeze-v1.json, whose runner refuses FROZEN_INPUT_CHANGED); and an id, 'benchmark:' "
        "+ 24 hex, not a digest")),
    "foundry/advantage.py::AdvantageArchitecture.digest": (1, D1),
    "foundry/advantage.py::AdvantageFoundry.compile_architecture": (1, D1 + " (inline branch_digest)"),
    "foundry/advantage.py::OpportunitySpec.digest": (1, D1),
    "foundry/pipeline.py::_outcome_hash": (1, D1),
    "foundry/systems/compiler.py::compile_source": (1, NO_PIN + " (inline 'hash' of the compiled object)"),
    "greg/briefs.py::inputs_digest": (1, D1),
    "greg/cognition/genomes/search.py::_digest": (1, PINNED),
    "greg/cognition/genomes/solvers_d.py::_digest": (1, PINNED),
    "greg/organ_exchange.py::inputs_digest": (1, D1),
    "greg/templates.py::venture_assessment": (1, (
        "unmigrated: byte-identical to sha256_json; the completed docs/evidence/greg-genome-admission/2026-11-05-v10 "
        "freeze records an earlier hash of this file (sha256:29c20c68...), and no freeze records its current hash; "
        "moving it is a runtime change outside the test-only MW-C remainder claim of 2026-12-01 (inline "
        "economics_sha256)")),
    "greg/ventures.py::inputs_digest": (1, D1),
    "loom/pattern.py::WorkflowPattern.hash": (1, NO_PIN),
    "omnimorph/engine.py::OrganManifest.digest": (1, D1 + (
        "; and decision D-2: the class is a registered RESEARCH alternate (OWN-FN-TEMPORARY-TEAMS) that guard 4 "
        "compares whole, and adopting sha256_json removes 26 of its 48 erased nodes (48 to 22), below "
        "MIN_COPY_NODES, so it leaves COMPARED")),
    "scripts/check_release_exclusions.py::_canonical": (1, SCRIPT + (
        "; and a 'json:'-prefixed comparison key, not a digest")),
}


class _Unread(Exception):
    """A value the scan cannot read from the source: not a literal, nor a name bound once to one."""


_DIGESTS, _PROVENANCE = object(), object()          # the module provenance.digests, and its package, bound to a name


def _pairs(target, value):
    """(name, value node or None) for each name an assignment target binds: a tuple or list target is paired element
    by element with a tuple or list value of the same length and no starred element; any other name gets None."""
    if isinstance(target, ast.Name):
        yield target, value
    elif isinstance(target, (ast.Tuple, ast.List)):
        paired = (isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts)
                  and not any(isinstance(e, ast.Starred) for e in (*target.elts, *value.elts)))
        for i, element in enumerate(target.elts):
            yield from _pairs(element.value if isinstance(element, ast.Starred) else element,
                              value.elts[i] if paired else None)


def _bindings(scope) -> dict[str, list]:
    """Name -> what each of its bindings among the scope's own nodes binds: a value node (an assignment or a walrus,
    every target of a chained one), a known value (COMPACT, provenance.digests or its package imported), or None
    (anything else that binds it: a parameter, an import, a def or class, a loop, with or except target, an augmented
    assignment, ``del``, ``global``, ``nonlocal``, a match capture)."""
    out: dict[str, list] = {}
    paired = set()
    nodes = list(_own_nodes(scope))
    for node in nodes:
        targets = (node.targets if isinstance(node, ast.Assign) else [node.target]
                   if isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None else [])
        for target in targets:
            for name, value in _pairs(target, node.value):
                paired.add(id(name))
                out.setdefault(name.id, []).append(value)
    for node in nodes:
        bound: list[tuple[str, object]] = []
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)) and id(node) not in paired:
            bound = [(node.id, None)]
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                known = None
                if not node.level and node.module == "provenance.digests" and alias.name == "COMPACT":
                    known = (",", ":")
                elif not node.level and node.module == "provenance" and alias.name == "digests":
                    known = _DIGESTS
                bound.append((alias.asname or alias.name, known))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    bound.append((alias.asname, _DIGESTS if alias.name == "provenance.digests" else None))
                else:
                    head = alias.name.split(".")[0]
                    bound.append((head, _PROVENANCE if head == "provenance" else None))
        elif isinstance(node, ast.arg):
            bound = [(node.arg, None)]
        elif isinstance(node, SCOPES):
            bound = [(node.name, None)]
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound = [(name, None) for name in node.names]
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            bound = [(node.name, None)]
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound = [(node.rest, None)]
        for name, value in bound:
            out.setdefault(name, []).append(value)
    return out


def _value(node, chain: list[dict], depth: int = 0):
    """What an expression is, read from the source alone: a literal; a name bound exactly once, to a literal or a
    known value, in the first scope of ``chain`` (innermost first, the module last) that binds it; or COMPACT read
    as an attribute of provenance.digests. Anything else is _Unread."""
    if depth > 8:
        raise _Unread
    if isinstance(node, ast.Name):
        for i, bindings in enumerate(chain):
            if node.id in bindings:
                values = bindings[node.id]
                if len(values) != 1 or values[0] is None:
                    raise _Unread
                if isinstance(values[0], ast.AST):
                    return _value(values[0], chain[i:], depth + 1)
                return values[0]
        raise _Unread
    if isinstance(node, ast.Attribute):
        base = _value(node.value, chain, depth + 1)
        if base is _PROVENANCE and node.attr == "digests":
            return _DIGESTS
        if base is _DIGESTS and node.attr == "COMPACT":
            return (",", ":")
        raise _Unread
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        raise _Unread from None


@lru_cache(maxsize=None)
def _writes_ascii_as_ascii(encoding: str) -> bool:
    try:
        return PRINTABLE_ASCII.encode(encoding) == PRINTABLE_ASCII.encode("ascii")
    except (LookupError, UnicodeError, TypeError, ValueError):
        return False


def _ascii_encoding(args: list, keywords: list, chain: list[dict], required: bool) -> bool:
    """The encoding str.encode(...) or bytes(text, ...) is given writes the default rule's ASCII text as ASCII
    (str.encode's own default, UTF-8, does)."""
    given = [*args[:1], *(k.value for k in keywords if k.arg == "encoding")]
    if len(args) > 2 or len(given) > 1 or any(k.arg not in ("encoding", "errors") for k in keywords):
        return False
    if not given:
        return not required
    try:
        encoding = _value(given[0], chain)
    except _Unread:
        return False
    return isinstance(encoding, str) and _writes_ascii_as_ascii(encoding)


def _is_default_dumps(node, chain: list[dict], dumps: frozenset[str]) -> bool:
    """json.dumps(x, sort_keys=<true>, separators=(",", ":")), ``dumps`` called under any name the file binds it to,
    every keyword (a ``**`` dict too) read by ``_value``, any other keyword only at json.dumps's own default: the text
    sha256_json hashes by default."""
    func = getattr(node, "func", None)
    if not (isinstance(node, ast.Call) and len(node.args) == 1 and not isinstance(node.args[0], ast.Starred)
            and (isinstance(func, ast.Attribute) and func.attr == "dumps"
                 or isinstance(func, ast.Name) and func.id in dumps)):
        return False
    kw = {}
    try:
        for keyword in node.keywords:
            value = _value(keyword.value, chain)
            if keyword.arg is not None:
                kw[keyword.arg] = value
            elif isinstance(value, dict) and all(isinstance(key, str) for key in value):
                kw.update(value)
            else:
                return False
    except _Unread:
        return False
    separators = kw.pop("separators", None)
    return (bool(kw.pop("sort_keys", False)) and isinstance(separators, (tuple, list))
            and tuple(separators) == (",", ":")
            and all(k in DUMPS_DEFAULTS and v == DUMPS_DEFAULTS[k] for k, v in kw.items()))


def _own_nodes(scope):
    """Every node of a module, class or function, nested defs and classes excluded (each is a scope of its own)."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _scopes(tree: ast.Module):
    """(qualname, node, lookup): the module, then every class and every function or method at any depth. ``lookup``
    is where a name read in the scope is looked up, innermost first and the module last; a function does not see
    the body of the class it is defined in."""
    found, stack = [("<module>", tree, (tree,))], [(tree, "", (tree,))]
    while stack:
        parent, prefix, lookup = stack.pop()
        for node in _own_nodes(parent):
            if isinstance(node, SCOPES):
                here = (node, *(lookup[1:] if isinstance(parent, ast.ClassDef) else lookup))
                found.append((prefix + node.name, node, here))
                stack.append((node, prefix + node.name + ".", here))
    return found


def _aliases(tree: ast.Module) -> tuple[frozenset[str], frozenset[str]]:
    """The names a file calls json.dumps and hashlib.sha256 by: their own, ``from json import dumps as d``, ``from
    hashlib import sha256 as s``, and a name assigned either function (``H = hashlib.sha256``, ``H2 = H``)."""
    dumps, sha256 = {"dumps"}, {"sha256"}
    assigned = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                if (node.module, alias.name) == ("json", "dumps"):
                    dumps.add(alias.asname or alias.name)
                elif (node.module, alias.name) == ("hashlib", "sha256"):
                    sha256.add(alias.asname or alias.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                assigned += [(name.id, value) for name, value in _pairs(target, node.value) if value is not None]
    while True:
        before = len(dumps) + len(sha256)
        for name, value in assigned:
            for names, function in ((dumps, "dumps"), (sha256, "sha256")):
                if (isinstance(value, ast.Attribute) and value.attr == function
                        or isinstance(value, ast.Name) and value.id in names):
                    names.add(name)
        if len(dumps) + len(sha256) == before:
            return frozenset(dumps), frozenset(sha256)


def _sha256_call(node, sha256: frozenset[str]) -> tuple[bool, ast.AST | None]:
    """(is it a sha256 constructor, its data argument): hashlib.sha256(d), sha256(d) under any name the file binds
    it to, hashlib.new("sha256", d) with the algorithm in any case."""
    if not isinstance(node, ast.Call):
        return False, None
    func = node.func
    data = [k.value for k in node.keywords if k.arg in ("data", "string")]
    if isinstance(func, ast.Attribute) and func.attr == "sha256" or isinstance(func, ast.Name) and func.id in sha256:
        return True, (node.args[0] if node.args else (data or [None])[0])
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
    algorithm = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "name"), None)
    if (name == "new" and isinstance(algorithm, ast.Constant)
            and str(algorithm.value).lower() == "sha256"):
        return True, (node.args[1] if len(node.args) > 1 else (data or [None])[0])
    return False, None


def _default_rule_hashes(scope, lookup, bindings: dict, dumps: frozenset[str], sha256: frozenset[str]) -> int:
    """How many sha256 objects the scope's own code feeds the default rule's bytes and takes the hex digest of."""
    chain = [bindings[id(s)] for s in lookup]
    bound = [(name, value) for name, values in chain[0].items() for value in values if isinstance(value, ast.AST)]
    text, data = set(), set()           # local names bound to the default-rule text and to its encoded bytes

    def is_text(e) -> bool:
        return _is_default_dumps(e, chain, dumps) or isinstance(e, ast.Name) and e.id in text

    def is_data(e) -> bool:
        if isinstance(e, ast.Name):
            return e.id in data
        if not isinstance(e, ast.Call):
            return False
        if isinstance(e.func, ast.Attribute) and e.func.attr == "encode":
            return is_text(e.func.value) and _ascii_encoding(e.args, e.keywords, chain, required=False)
        return (isinstance(e.func, ast.Name) and e.func.id == "bytes" and bool(e.args) and is_text(e.args[0])
                and _ascii_encoding(e.args[1:], e.keywords, chain, required=True))

    while True:                         # to a fixpoint, so the order of the bindings does not matter
        before = len(text) + len(data)
        for name, value in bound:
            if is_text(value):
                text.add(name)
            if is_data(value):
                data.add(name)
        if len(text) + len(data) == before:
            break
    calls = [n for n in _own_nodes(scope) if isinstance(n, ast.Call)]
    count = 0
    for constructor, given in ((c, arg) for c in calls for is_sha, arg in [_sha256_call(c, sha256)] if is_sha):
        names: set[str] = set()         # the names bound to this one hash object, aliases of them included
        while True:
            more = {name for name, value in bound if value is constructor
                    or isinstance(value, ast.Name) and value.id in names} - names
            if not more:
                break
            names |= more

        def this(e, constructor=constructor, names=names) -> bool:
            return e is constructor or isinstance(e, ast.Name) and e.id in names

        updates = [c for c in calls if isinstance(c.func, ast.Attribute) and c.func.attr == "update"
                   and this(c.func.value)]
        fed = (given is not None and not updates and is_data(given)) or (
            given is None and len(updates) == 1 and len(updates[0].args) == 1 and not updates[0].keywords
            and is_data(updates[0].args[0]))
        hexed = any(isinstance(c.func, ast.Attribute) and not c.args and not c.keywords and (
            c.func.attr == "hexdigest" and this(c.func.value)
            or c.func.attr == "hex" and isinstance(c.func.value, ast.Call) and not c.func.value.args
            and isinstance(c.func.value.func, ast.Attribute) and c.func.value.func.attr == "digest"
            and this(c.func.value.func.value)) for c in calls)
        count += fed and hexed
    return count


def _default_rule_sites_in(source: str, rel: str) -> dict[str, int]:
    """``rel::qualname`` -> how many sha256 objects that scope feeds the default rule and hex-digests (none: absent)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(source)
    dumps, sha256 = _aliases(tree)
    scopes = _scopes(tree)
    bindings = {id(node): _bindings(node) for _, node, _ in scopes}
    found: dict[str, int] = {}
    for qual, scope, lookup in scopes:
        n = _default_rule_hashes(scope, lookup, bindings, dumps, sha256)
        if n:
            found[f"{rel}::{qual}"] = found.get(f"{rel}::{qual}", 0) + n
    return found


@lru_cache(maxsize=None)
def _default_rule_sites(root: Path = ROOT, sealed: tuple = tuple(owner_guard.SEALED.items())) -> MappingProxyType:
    """Every site under ``root`` with its count: DEFAULT_RULE_SKIP, dot directories, the owner and the files guard 4
    treats as sealed (``sealed`` pinned, their bytes recorded by a cortex/evaluation freeze manifest) excluded."""
    frozen = owner_guard.sealed_files(root, dict(sealed))
    found: dict[str, int] = {}
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith(DEFAULT_RULE_SKIP) or "/." in "/" + rel or rel == OWNER or rel in frozen:
            continue
        try:
            found.update(_default_rule_sites_in(path.read_text(encoding="utf-8"), rel))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
    return MappingProxyType(found)


def _default_rule_drift(sites, kept: dict) -> tuple[list[str], list[str]]:
    """(new, gone): a scope that hashes the rule more often than ``kept`` records (one not kept: zero), and a kept
    scope that hashes it less often (or not at all)."""
    new = sorted(f"{site} ({n} found, {kept.get(site, (0, ''))[0]} kept)" for site, n in sites.items()
                 if n > kept.get(site, (0, ""))[0])
    gone = sorted(f"{site} ({sites.get(site, 0)} found, {n} kept)" for site, (n, _) in kept.items()
                  if sites.get(site, 0) < n)
    return new, gone


def test_no_scope_hashes_sha256_jsons_default_rule_itself():
    """A new site imports provenance.digests.sha256_json instead of writing its rule again under another name."""
    new, _ = _default_rule_drift(_default_rule_sites(), DEFAULT_RULE_KEPT)
    assert not new, ("use provenance.digests.sha256_json (or record why not in DEFAULT_RULE_KEPT, with the count): "
                     + ", ".join(new))


def test_default_rule_kept_list_only_shrinks():
    _, gone = _default_rule_drift(_default_rule_sites(), DEFAULT_RULE_KEPT)
    assert not gone, ("these scopes hash the default rule less often or not at all; lower or delete them in "
                      "DEFAULT_RULE_KEPT: " + ", ".join(gone))
    assert all(type(n) is int and n >= 1 and isinstance(reason, str) and reason.strip()
               for n, reason in DEFAULT_RULE_KEPT.values())


DEFAULT_RULE_FORMS = '''
import hashlib, json
from hashlib import sha256
from json import dumps

def renamed(v):
    return "sha256:" + hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

class Card:
    def digest(self):
        payload = json.dumps(self.__dict__, separators=(",", ":"), sort_keys=True)
        return "sha256:" + sha256(payload.encode("utf-8")).hexdigest()

def outer(rows):
    def inner(row):
        blob = dumps(row, sort_keys=True, separators=[",", ":"], ensure_ascii=True).encode()
        h = hashlib.sha256()
        h.update(blob)
        return h.hexdigest()[:16]
    return [inner(r) for r in rows]

def long_function(a, b):
    x = a + b
    y = x * 2
    z = [x, y]
    h = hashlib.new("sha256", bytes(json.dumps(z, sort_keys=True, separators=(",", ":")), "utf-8"))
    return "run:" + h.hexdigest()

one_liner = lambda v: hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
'''
OTHER_RULES = '''
import hashlib, json
from provenance.digests import sha256_json

def with_default_str(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()

def strict(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()

def spaced(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()

def unsorted(v):
    return hashlib.sha256(json.dumps(v, separators=(",", ":")).encode()).hexdigest()

def raw_digest(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).digest()

def other_bytes(v):
    text = json.dumps(v, sort_keys=True, separators=(",", ":"))
    return text, hashlib.sha256(b"other").hexdigest()

def other_hash(v):
    return hashlib.sha1(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def the_owner(v):
    return sha256_json(v)
'''


def test_the_default_rule_scan_reads_the_expression_not_the_name():
    # Each form below hashes the default rule's bytes; none is a module-level helper named in HELPER_NAMES, so the
    # name ratchet above passes every one of them.
    assert _default_rule_sites_in(DEFAULT_RULE_FORMS, "m.py") == {
        "m.py::renamed": 1, "m.py::Card.digest": 1, "m.py::outer.inner": 1, "m.py::long_function": 1,
        "m.py::<module>": 1}
    assert _default_rule_sites_in(OTHER_RULES, "m.py") == {}
    # not vacuous on the tree: the 17 sites of 2026-12-01 (16 before cortex/evaluation/ was read), one sha256 object
    # each, two of them already in KEPT by name; plus #404's two, in a tree a completed measurement pins
    assert dict(_default_rule_sites()) == {site: n for site, (n, _) in DEFAULT_RULE_KEPT.items()}
    assert len(DEFAULT_RULE_KEPT) == 19 and {n for n, _ in DEFAULT_RULE_KEPT.values()} == {1}
    assert {"greg/cognition/genomes/search.py::_digest", "greg/cognition/genomes/solvers_d.py::_digest"} <= set(KEPT)


# Round-3 review of the remainder (2026-12-01): each top-level function here returns exactly the hex digest
# sha256_json writes, so each is a copy of the rule that the first scan missed (aliases, names, dicts, chained and
# tuple assignment, .digest().hex(), another ASCII encoding). The test runs them to prove it.
SAME_BYTES = '''
import hashlib, json
from hashlib import sha256 as _sha
from json import dumps as _dumps
from provenance import digests
from provenance.digests import COMPACT
from provenance.digests import COMPACT as _C

H = hashlib.sha256
H2 = H
SEP = (",", ":")
CANON = {"sort_keys": True, "separators": (",", ":")}

def sha256_alias(v):
    return _sha(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def dumps_alias(v):
    return hashlib.sha256(_dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def sha256_bound(v):
    return H2(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def digest_hex(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).digest().hex()

def module_constant(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=SEP).encode()).hexdigest()

def local_constant(v):
    sep = (",", ":")
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=sep).encode()).hexdigest()

def owner_constant(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=COMPACT).encode()).hexdigest()

def owner_constant_alias(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=_C).encode()).hexdigest()

def owner_attribute(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=digests.COMPACT).encode()).hexdigest()

def enclosing_constant(v):
    sep = (",", ":")
    def inner():
        return hashlib.sha256(json.dumps(v, sort_keys=True, separators=sep).encode()).hexdigest()
    return inner()

def truthy_sort(v):
    return hashlib.sha256(json.dumps(v, sort_keys=1, separators=(",", ":")).encode()).hexdigest()

def keyword_dict(v):
    return hashlib.sha256(json.dumps(v, **CANON).encode()).hexdigest()

def keyword_display(v):
    return hashlib.sha256(json.dumps(v, **{"sort_keys": True}, separators=(",", ":")).encode()).hexdigest()

def chained(v):
    text = keep = json.dumps(v, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()

def unpacked(v):
    text, n = json.dumps(v, sort_keys=True, separators=(",", ":")), 0
    return hashlib.sha256(text.encode()).hexdigest()

def aliased_object(v):
    h = hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    out = h
    return out.hexdigest()

def other_ascii_encoding(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode("Latin-1")).hexdigest()
'''
# Each top-level function here hashes the rule's text somewhere but does NOT return sha256_json's digest: a
# domain-separated hash, a raw digest fed to an HMAC, an update on an md5 object beside a sha256 of other data, a
# non-ASCII encoding (twice), a second update (after the text, and before it), an update after fed bytes, separators
# bound twice (at module level, and in a branch), a method reading a name its class body binds (Python reads the
# module's), and an md5 fed the text beside a sha256 fed nothing. Both orders matter: the scan reads a scope's nodes
# last first, so a rule that read one of two bindings or updates would pass one order and fail the other.
OTHER_BYTES = '''
import hashlib, hmac, json

SEP = (",", ":")
SEP = (", ", ": ")
SPACED = (", ", ": ")

class Spaced:
    SPACED = (",", ":")

    def digest(self, v):
        return hashlib.sha256(json.dumps(v, sort_keys=True, separators=SPACED).encode()).hexdigest()

def tagged(v):
    h = hashlib.sha256(b"uniimente/v1\\x00")
    h.update(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    return h.hexdigest()

def signed(v, key=b"k"):
    raw = hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).digest()
    return hmac.new(key, raw, "sha256").hexdigest()

def etag_and_file(v, data=b"file"):
    m = hashlib.md5()
    m.update(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    return m.hexdigest() + "/" + hashlib.sha256(data).hexdigest()

def utf16(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode("utf-16")).hexdigest()

def bytes_utf16(v):
    return hashlib.sha256(bytes(json.dumps(v, sort_keys=True, separators=(",", ":")), "utf-16")).hexdigest()

def two_updates(v):
    h = hashlib.sha256()
    h.update(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    h.update(b"salt")
    return h.hexdigest()

def salt_then_text(v):
    h = hashlib.sha256()
    h.update(b"salt")
    h.update(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    return h.hexdigest()

def fed_then_updated(v):
    h = hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    h.update(b"salt")
    return h.hexdigest()

def rebound_separators(v):
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=SEP).encode()).hexdigest()

def branch_separators(v, compact=False):
    sep = (", ", ": ")
    if compact:
        sep = (",", ":")
    return hashlib.sha256(json.dumps(v, sort_keys=True, separators=sep).encode()).hexdigest()

def class_name_unseen(v):
    return Spaced().digest(v)

def md5_beside_empty_sha256(v):
    m = hashlib.md5()
    m.update(json.dumps(v, sort_keys=True, separators=(",", ":")).encode())
    h = hashlib.sha256()
    return m.hexdigest() + h.hexdigest()
'''


def _run(source: str) -> dict:
    """The functions a fixture defines at its top level, by name, defined by running it."""
    namespace: dict = {}
    exec(compile(source, "<fixture>", "exec"), namespace)
    return {name: fn for name, fn in namespace.items()
            if getattr(getattr(fn, "__code__", None), "co_filename", None) == "<fixture>"}


def test_the_default_rule_scan_reads_aliases_constants_keyword_dicts_and_every_assignment():
    same, other = _run(SAME_BYTES), _run(OTHER_BYTES)
    want = [digests.sha256_json(value).removeprefix("sha256:") for value in VALUES]
    assert {name: [fn(v) for v in VALUES] == want for name, fn in same.items()} == dict.fromkeys(same, True)
    assert {name: any(fn(v) != w for v, w in zip(VALUES, want)) for name, fn in other.items()} == dict.fromkeys(
        other, True)
    assert len(same) == 17 and len(other) == 12
    where = {name: "enclosing_constant.inner" if name == "enclosing_constant" else name for name in same}
    assert _default_rule_sites_in(SAME_BYTES, "m.py") == {f"m.py::{where[name]}": 1 for name in same}
    assert _default_rule_sites_in(OTHER_BYTES, "m.py") == {}


def test_the_default_rule_scan_reads_chains_class_bodies_annotations_walrus_and_explicit_defaults():
    # Each form exercises one branch of the scan that the forms above leave unread: a two-step chain read through
    # the fixpoint, a class body as its own scope, an annotated binding with every json.dumps default written out
    # and hashlib.new's algorithm in upper case with a data= keyword, and a walrus with a string= keyword.
    forms = '''
import hashlib, json

def two_step(v):
    text = json.dumps(v, sort_keys=True, separators=(",", ":"))
    data = text.encode()
    return hashlib.sha256(data).hexdigest()

class Table:
    KEY = hashlib.sha256(json.dumps([1], sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def annotated(v):
    text: str = json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=True, check_circular=True,
                           skipkeys=False, indent=None, default=None, cls=None)
    return hashlib.new("SHA256", data=text.encode()).hexdigest()

def walrus(v):
    return (t := json.dumps(v, sort_keys=True, separators=(",", ":"))) and hashlib.sha256(string=t.encode()).hexdigest()
'''
    assert _default_rule_sites_in(forms, "m.py") == {
        "m.py::two_step": 1, "m.py::Table": 1, "m.py::annotated": 1, "m.py::walrus": 1}


def test_the_default_rule_ratchet_counts_each_copy_in_a_kept_scope():
    # A second copy written inside a scope DEFAULT_RULE_KEPT already holds is a new copy, a lambda in it too.
    twice = '''
import hashlib, json

def kept(a, b):
    first = "sha256:" + hashlib.sha256(json.dumps(a, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    second = "sha256:" + hashlib.sha256(json.dumps(b, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    third = lambda v: hashlib.sha256(json.dumps(v, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return first, second, third
'''
    sites = _default_rule_sites_in(twice, "m.py")
    assert sites == {"m.py::kept": 3}
    reason = "r"
    assert _default_rule_drift(sites, {"m.py::kept": (3, reason)}) == ([], [])
    assert _default_rule_drift(sites, {"m.py::kept": (1, reason)}) == (["m.py::kept (3 found, 1 kept)"], [])
    assert _default_rule_drift(sites, {"m.py::kept": (4, reason)}) == ([], ["m.py::kept (3 found, 4 kept)"])
    assert _default_rule_drift(sites, {}) == (["m.py::kept (3 found, 0 kept)"], [])
    assert _default_rule_drift({}, {"m.py::kept": (1, reason)}) == ([], ["m.py::kept (0 found, 1 kept)"])


def test_the_default_rule_scan_reads_cortex_evaluation_except_the_files_guard_4_treats_as_sealed(tmp_path):
    copy = ('import hashlib, json\n\ndef digest(obj):\n    return hashlib.sha256(json.dumps(obj, sort_keys=True, '
            'separators=(",", ":")).encode()).hexdigest()\n')
    pinned = "sha256:" + hashlib.sha256(copy.encode()).hexdigest()
    for tree, frozen in (("a", copy), ("b", copy + "\n")):      # in b the frozen file was edited after its freeze
        for rel in ("cortex/evaluation/new_probe.py", "scripts/tool.py", "tests/unit/test_x.py",
                    "docs/collaboration/lineage-archive/old.py", "provenance/digests.py", "pkg/.hidden/mod.py"):
            Path(tmp_path, tree, rel).parent.mkdir(parents=True, exist_ok=True)
            Path(tmp_path, tree, rel).write_text(copy)
        Path(tmp_path, tree, "cortex/evaluation/frozen.py").write_text(frozen)
        Path(tmp_path, tree, "cortex/evaluation/freeze-v1.json").write_text(
            json.dumps({"inputs": {"code": {"cortex/evaluation/frozen.py": pinned}}}))
    read = {"cortex/evaluation/new_probe.py::digest": 1, "scripts/tool.py::digest": 1}
    sealed = (("cortex/evaluation/frozen.py", pinned),)
    assert dict(_default_rule_sites(tmp_path / "a", sealed)) == read
    # a sealed entry seals only the bytes a manifest records: no entry, or other bytes, and the file is read
    assert dict(_default_rule_sites(tmp_path / "a", ())) == {**read, "cortex/evaluation/frozen.py::digest": 1}
    assert dict(_default_rule_sites(tmp_path / "b", sealed)) == {**read, "cortex/evaluation/frozen.py::digest": 1}
    # and on the tree: the natural-ops extractor (GREG imports cortex.evaluation.closure; the first scan skipped the
    # whole directory) is read, and none of guard 4's sealed instruments is
    assert _default_rule_sites().get("cortex/evaluation/natural_ops/extract.py::digest") == 1
    sealed_here = owner_guard.sealed_files()
    assert sealed_here and not {site.split("::")[0] for site in _default_rule_sites()} & sealed_here
