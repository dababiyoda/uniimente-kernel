"""Layer 3 formal intelligence: type-level guarantees by Hindley-Milner inference with checkable certificates.

The 2026-10-21 coverage record (``docs/collaboration/MIND-COVERAGE-2026-10-21.json``, item ``L3.formal.type_level``)
lists type-level guarantees as INVENTORIED: "strict typed contracts guard inputs; no type-level proof family"
(``greg/cognition/contracts.py`` validates request shapes; nothing decides a type-level property of a program).
Effect, not metaphor: given a small functional program and the types of the primitives it uses, decide whether the
program is well typed, and return a certificate a third party can check without trusting the method: either a typing
derivation for the most general (principal) type, or a refutation that names the smallest ill-typed part.

Native geometry (a *mathematical instance*: the program is the whole problem and the truth is computed from it by an
independent algorithm): terms of the lambda calculus with let-polymorphism (Damas and Milner 1982), recursive lets,
integer and boolean literals and conditionals, over a declared environment of polymorphic constants (integer
arithmetic, equality, lists, pairs, map, compose). Wire forms (flat, because the cognition path keeps requests to 16
levels of nesting and receipts to 1,000-element lists and 16 KiB strings):

  term   a node table, children before parents and the root last; a node is ["var", x] | ["int", n] | ["bool", b]
         | ["lam", x, body] | ["app", f, a] | ["let", x, e1, e2] | ["letrec", f, e1, e2] | ["if", c, t, e], where
         body, f, a, e1, e2, c, t, e are indices of earlier nodes and every node but the root is used exactly once
  type   text: ``'a`` a variable, ``int`` a nullary constructor, ``list 'a`` / ``pair int 'b`` a constructor applied
         to atoms, ``->`` right-associative and loosest (``('a -> 'b) -> list 'a -> list 'b``)
  scheme {"forall": [variables], "type": text}       (constants must be closed: free variables are all quantified)

A subterm is named by its node index; internally it is a *path* (the child positions from the root). The principal
type is returned in one canonical text (variables 't0, 't1, ... in order of first occurrence, minimal parentheses).
The typing derivation is a shared type table plus one record per node, aligned with the node table.

* ``formal_type_infer`` (``infer_principal_type``). Mechanism:

  1. principal type inference by union-find unification with levels (Remy 1992; the generalisation scheme of OCaml's
     type checker, described by Kiselyov 2013): a type variable carries the let-nesting level at which it was
     created, unification adjusts levels, and a let generalises exactly the variables above its own level, with an
     occurs check;
  2. if the program is well typed: the principal type in canonical form (variables renamed t0, t1, ... in order of
     first occurrence) and, as certificate, a complete typing derivation: every subterm's type, every lambda's binder
     type, every let's type scheme and every variable occurrence's instantiation;
  3. if it is ill typed: the *minimal ill-typed subterm*, found by a leftmost descent. Each subterm is typed in its
     path context (the constants; a lambda-bound variable as a fresh type variable; a let-bound variable as the
     generalised type of its definition, itself typed in its own path context; a recursive binding as a fresh
     monotype inside its definition). An ill-typed subterm in its path context makes the whole program ill typed
     (the context is at least as general as any context the subterm is typed in when the whole program is typed).
     From the root, the descent moves to the first child that is ill typed in its own context, and stops at a node
     whose children are all well typed: that node is ill typed on its own and every part of it is not. The
     certificate gives the path, the kind of failure (constructor clash, occurs check, unbound variable) and the
     types of its children in their contexts.

Why the descent matters: a compiler reports the node at which unification happened to fail. Unification order makes
that blame arbitrary (the left-to-right bias of algorithm W: Wand 1986, Heeren 2005): in ``fun x -> pair (x + 1)
(if x then 1 else 2)`` the conflict is the pair, yet W fails inside ``if x ...``, a subterm that is well typed on its
own. The minimal ill-typed subterm is a blame with a meaning that any checker can confirm.

Arms (declared before any development run):
* baseline: monomorphic inference (the same union-find engine with generalisation switched off: a let is typed like
  a lambda application), the simplest sound-for-monotypes checker; it rejects every program that uses a let-bound
  function at two types and reports the node where unification failed;
* competitor: the industrial algorithm as compilers deploy it: the same level-based union-find inference (the
  strongest practical principal-type algorithm; there is no ML compiler in this container to call), returning the
  principal type or, for an ill-typed program, the node at which unification failed, as a compiler's error message
  does. It shares the candidate's engine, so the comparison isolates the mechanism (certificates and the minimal
  ill-typed subterm), as ecology bidding's competitor shares its planner.

Verification (independent of every solver code path: a separate substitution-based algorithm W over immutable types,
Damas and Milner 1982): the decision is re-derived; a claimed principal type must equal W's principal type in
canonical form; the typing derivation is checked rule by rule with structural equality only (no unification); for a
refutation, W must find the whole program ill typed, the blamed subterm ill typed in its path context, each of its
children well typed in theirs, and the blame equal to W's own leftmost descent.

Score (``formal_type_score``), from the truth an independent W computed at generation: well typed - 1.0 for the
principal type, 0.5 for a sound but less general type (an instance of the principal type), -1.0 otherwise (a claim
of ill typing included); ill typed - 1.0 when the blame is a minimal ill-typed subterm in its path context, 0.5 when
the decision is right but the blame is not minimal (a subterm well typed on its own, or one with an ill-typed part),
-1.0 for a claimed type; an abstention is 0.0.

Everything is read-only computation: no files, network, subprocesses or environment access, and no output of any
method here creates authority. Development seeds 0-9 only.
"""
from __future__ import annotations

import json
import random
import re
import time

from .contract import Executable, GenomeError, IntelligenceGenome, answer

LINEAGE = ("INTENT-20261007-POLYINTELLIGENCE-MIND-CONTINUATION", "INTENT-20261007-VERIFIED-POLYINTELLIGENCE-LIFT",
           "INTENT-20261021-MIND-MAXIMUM-CONTINUATION section 4 (restore the full five-layer scope)",
           "MIND-COVERAGE-2026-10-21: L3.formal.type_level INVENTORIED ('strict typed contracts guard inputs; no "
           "type-level proof family'; greg/cognition/contracts.py)",
           "v11 coverage-gap wave, lane A (board claim on issue #96)")
TI_MAX_NODES = 3000          # term nodes
TI_MAX_DEPTH = 300           # term nesting
TI_MAX_TYPE = 4000           # nodes of any emitted type
TI_MAX_CONSTANTS = 64
TI_MAX_TEXT = 16000          # characters of any type on the wire (receipts retain strings up to 16 KiB)
TI_MAX_ANSWER = 200 * 1024   # bytes of a whole answer (the cognition worker refuses output above 256 KiB)
TI_CHUNK = 500               # certificate tables in chunks (receipts retain lists up to 1,000 elements)
KINDS = ("clash", "occurs", "unbound")
_DEV = "seeds 0-9 dev, held-out seeds fixed by the admission freeze"
_ARITY = {"var": 2, "int": 2, "bool": 2, "lam": 3, "app": 3, "let": 4, "letrec": 4, "if": 4}
_CHILDREN = {"var": (), "int": (), "bool": (), "lam": (2,), "app": (1, 2), "let": (2, 3), "letrec": (2, 3),
             "if": (1, 2, 3)}


# ------------------------------------------------------------------ the wire format (flat: the cognition path keeps
# requests to 16 levels of nesting and receipts to 1,000-element lists and 16 KiB strings)
_TOKEN = re.compile(r"\s*(?:(->)|(\()|(\))|'([A-Za-z_][A-Za-z0-9_]*)|([A-Za-z_][A-Za-z0-9_]*))")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


class _deep:
    """Algorithm W, the parser and the renderer recurse over terms and types; allow them room."""

    def __enter__(self):
        import sys
        self.old = sys.getrecursionlimit()
        sys.setrecursionlimit(max(self.old, 20000))

    def __exit__(self, *exc):
        import sys
        sys.setrecursionlimit(self.old)
        return False


def parse_type(text):
    """Type text -> internal type: ``'a`` is a variable, ``int`` a nullary constructor, ``list 'a`` and
    ``pair int 'b`` constructor applications to atoms, ``->`` right-associative and binding loosest."""
    if not isinstance(text, str) or not text.strip() or len(text) > TI_MAX_TEXT:
        raise GenomeError(f"type: non-empty text of at most {TI_MAX_TEXT} characters")
    tokens, pos, body = [], 0, text.rstrip()
    while pos < len(body):
        m = _TOKEN.match(body, pos)
        if not m or m.end() == pos:
            raise GenomeError(f"type: unreadable text at character {pos}")
        pos = m.end()
        arrow, lp, rp, var, con = m.groups()
        tokens.append(("->", None) if arrow else ("(", None) if lp else (")", None) if rp
                      else ("var", var) if var else ("con", con))

    def typ(i):
        left, i = app(i)
        if i < len(tokens) and tokens[i][0] == "->":
            right, i = typ(i + 1)
            return ["->", left, right], i
        return left, i

    def app(i):
        if i < len(tokens) and tokens[i][0] == "con":
            name, i, args = tokens[i][1], i + 1, []
            while i < len(tokens) and tokens[i][0] in ("var", "con", "("):
                a, i = atom(i)
                args.append(a)
            return [name] + args, i
        return atom(i)

    def atom(i):
        if i >= len(tokens):
            raise GenomeError("type: text ends early")
        kind, value = tokens[i]
        if kind == "var":
            return value, i + 1
        if kind == "con":
            return [value], i + 1
        if kind != "(":
            raise GenomeError("type: a variable, constructor or '(' expected")
        t, i = typ(i + 1)
        if i >= len(tokens) or tokens[i][0] != ")":
            raise GenomeError("type: ')' expected")
        return t, i + 1

    with _deep():
        try:
            t, i = typ(0)
        except RecursionError:
            raise GenomeError("type: nesting too deep") from None
    if i != len(tokens):
        raise GenomeError("type: trailing text")
    return t


def render_type(t):
    """Internal type -> the one canonical text parse_type reads back (minimal parentheses, single spaces)."""
    def go(x, ctx):          # ctx 0: top or right of an arrow; 1: left of an arrow; 2: constructor argument
        if isinstance(x, str):
            return "'" + x
        if x[0] == "->":
            out = go(x[1], 1) + " -> " + go(x[2], 0)
            return f"({out})" if ctx else out
        if len(x) == 1:
            return x[0]
        out = x[0] + " " + " ".join(go(a, 2) for a in x[1:])
        return f"({out})" if ctx == 2 else out
    with _deep():
        return go(t, 0)


def _check_type(t, depth=0):
    """Shape check of an internal type (certificate tables decode to these)."""
    if depth > TI_MAX_TYPE:
        raise GenomeError("type nesting too deep")
    if isinstance(t, str):
        if not _IDENT.match(t):
            raise GenomeError("type variable: an identifier")
        return
    if not isinstance(t, list) or not t or not isinstance(t[0], str) or not (
            (t[0] == "->" and len(t) == 3) or (t[0] != "->" and _IDENT.match(t[0]))):
        raise GenomeError("type: a variable name or [constructor, args...] ('->' takes two)")
    for a in t[1:]:
        _check_type(a, depth + 1)


def _ftv(t, out=None):
    out = set() if out is None else out
    stack = [t]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            out.add(x)
        else:
            stack.extend(x[1:])
    return out


def wire_term(term):
    """Nested term -> the wire node table: children before parents, the root last, child positions holding the
    child's index (post-order, left to right)."""
    nodes = []

    def go(x):
        out = list(x)
        for pos in _CHILDREN[x[0]]:
            out[pos] = go(x[pos])
        nodes.append(out)
        return len(nodes) - 1
    with _deep():
        go(term)
    return nodes


class _Req:
    """A validated request: the nested term, the internal constants, and the node index <-> path maps."""

    def __init__(self, term, constants, nodes, paths):
        self.term, self.constants, self.nodes, self.paths = term, constants, nodes, paths
        self.index = {tuple(p): k for k, p in enumerate(paths)}


def _decode_term(nodes):
    if not isinstance(nodes, list) or not nodes:
        raise GenomeError("term: a non-empty list of nodes, the root last")
    if len(nodes) > TI_MAX_NODES:
        raise GenomeError(f"term: at most {TI_MAX_NODES} nodes")
    used = [False] * len(nodes)
    for k, node in enumerate(nodes):
        if not isinstance(node, list) or not node or node[0] not in _ARITY or len(node) != _ARITY[node[0]]:
            raise GenomeError("term: each node a tagged list (var, int, bool, lam, app, let, letrec, if)")
        tag = node[0]
        if tag in ("var", "lam", "let", "letrec") and (not isinstance(node[1], str) or not node[1]
                                                       or len(node[1]) > 64):
            raise GenomeError(f"{tag}: a variable name")
        if tag == "int" and (type(node[1]) is not int or abs(node[1]) > 10 ** 12):
            raise GenomeError("int: an integer literal")
        if tag == "bool" and type(node[1]) is not bool:
            raise GenomeError("bool: a boolean literal")
        for pos in _CHILDREN[tag]:
            c = node[pos]
            if type(c) is not int or not 0 <= c < k or used[c]:
                raise GenomeError("term: a child is an earlier node, and no node is a child twice")
            used[c] = True
    if not all(used[:-1]):
        raise GenomeError("term: every node but the root is a child of exactly one later node")
    built = []
    for node in nodes:
        x = list(node)
        for pos in _CHILDREN[node[0]]:
            x[pos] = built[node[pos]]
        built.append(x)
    paths = [None] * len(nodes)
    paths[-1] = []
    for k in range(len(nodes) - 1, -1, -1):
        if len(paths[k]) > TI_MAX_DEPTH:
            raise GenomeError(f"term: nesting at most {TI_MAX_DEPTH}")
        for pos in _CHILDREN[nodes[k][0]]:
            paths[nodes[k][pos]] = paths[k] + [pos]
    return built[-1], paths


def _inputs(data):
    if not isinstance(data, dict) or set(data) - {"term", "constants"} or "term" not in data:
        raise GenomeError("data: {'term', 'constants'}")
    wire = data.get("constants", {})
    if not isinstance(wire, dict) or len(wire) > TI_MAX_CONSTANTS:
        raise GenomeError(f"constants: an object of at most {TI_MAX_CONSTANTS} schemes")
    constants = {}
    for name, scheme in wire.items():
        if (not isinstance(scheme, dict) or set(scheme) != {"forall", "type"} or not isinstance(scheme["forall"], list)
                or not all(isinstance(v, str) and _IDENT.match(v) for v in scheme["forall"])
                or len(set(scheme["forall"])) != len(scheme["forall"])):
            raise GenomeError(f"constant {name!r}: {{'forall': [names], 'type': text}}")
        t = parse_type(scheme["type"])
        if not _ftv(t) <= set(scheme["forall"]):
            raise GenomeError(f"constant {name!r}: every type variable must be quantified")
        constants[name] = {"forall": list(scheme["forall"]), "type": t}
    term, paths = _decode_term(data["term"])
    return _Req(term, constants, data["term"], paths)


def _text(t):
    """Canonical type text, or None above the wire limits (the caller abstains)."""
    if _type_size(t) > TI_MAX_TYPE:
        return None
    out = render_type(t)
    return out if len(out) <= TI_MAX_TEXT else None


def canonical(t):
    """Rename type variables t0, t1, ... in order of first occurrence (pre-order, left to right)."""
    names = {}

    def go(x):
        if isinstance(x, str):
            if x not in names:
                names[x] = f"t{len(names)}"
            return names[x]
        return [x[0]] + [go(a) for a in x[1:]]
    return go(t)


def _type_size(t):
    n, stack = 0, [t]
    while stack:
        x = stack.pop()
        n += 1
        if not isinstance(x, str):
            stack.extend(x[1:])
    return n


# ------------------------------------------------------------------ engine: level-based union-find (Remy 1992)
GENERIC = 1 << 30


class _TV:
    __slots__ = ("ref", "level", "id")

    def __init__(self, level, ident):
        self.ref, self.level, self.id = None, level, ident


class _Fail(Exception):
    def __init__(self, kind, path):
        super().__init__(kind)
        self.kind, self.path = kind, list(path)


class _Overflow(Exception):
    pass


def _repr(t):
    root = t
    while isinstance(root, _TV) and root.ref is not None:
        root = root.ref
    while isinstance(t, _TV) and t.ref is not None and t.ref is not root:     # path compression
        t.ref, t = root, t.ref
    return root


class _Engine:
    """Principal-type inference with levels. ``polymorphic=False`` is the monomorphic baseline."""

    def __init__(self, constants, *, polymorphic=True, annotate=False):
        self.polymorphic, self.annotate, self.counter = polymorphic, annotate, 0
        self.declared, self.constants = {}, {}
        for name, s in constants.items():
            names = {v: self._generic() for v in s["forall"]}
            self.declared.update({tv: v for v, tv in names.items()})
            self.constants[name] = self._from_json(s["type"], names, 0)

    def _generic(self):
        self.counter += 1
        return _TV(GENERIC, self.counter)

    def fresh(self, level):
        self.counter += 1
        return _TV(level, self.counter)

    def _from_json(self, t, names, level):
        if isinstance(t, str):
            if t not in names:
                names[t] = self.fresh(level)
            return names[t]
        return (t[0], tuple(self._from_json(a, names, level) for a in t[1:]))

    def unify(self, a, b, path):
        stack = [(a, b)]
        while stack:
            x, y = stack.pop()
            x, y = _repr(x), _repr(y)
            if x is y:
                continue
            if isinstance(y, _TV) and not isinstance(x, _TV):
                x, y = y, x
            if isinstance(x, _TV):
                self._occurs_adjust(x, y, path)
                x.ref = y
                continue
            if x[0] != y[0] or len(x[1]) != len(y[1]):
                raise _Fail("clash", path)
            stack.extend(zip(x[1], y[1]))

    def _occurs_adjust(self, v, t, path):
        stack = [t]
        while stack:
            x = _repr(stack.pop())
            if isinstance(x, _TV):
                if x is v:
                    raise _Fail("occurs", path)
                if x.level > v.level:
                    x.level = v.level
            else:
                stack.extend(x[1])

    def generalize(self, t, level):
        if not self.polymorphic:
            return
        stack = [t]
        while stack:
            x = _repr(stack.pop())
            if isinstance(x, _TV):
                if level < x.level < GENERIC:
                    x.level = GENERIC
            else:
                stack.extend(x[1])

    def instantiate(self, t, level, inst=None):
        memo = {} if inst is None else inst

        def go(x):
            x = _repr(x)
            if isinstance(x, _TV):
                if x.level != GENERIC:
                    return x
                if x not in memo:
                    memo[x] = self.fresh(level)
                return memo[x]
            return (x[0], tuple(go(a) for a in x[1]))
        return go(t)

    def infer(self, term, env, level, path):
        """Type of ``term``; env maps names to engine types (GENERIC variables are quantified). With ``annotate``,
        returns (type, annotation)."""
        tag = term[0]
        note = None
        if tag == "var":
            name = term[1]
            if name not in env:
                raise _Fail("unbound", path)
            inst = {}
            t = self.instantiate(env[name], level, inst)
            note = {"k": [], "i": inst} if self.annotate else None
        elif tag == "int":
            t = ("int", ())
        elif tag == "bool":
            t = ("bool", ())
        elif tag == "lam":
            arg = self.fresh(level)
            body, n_body = self._sub(term[2], {**env, term[1]: arg}, level, path, 2)
            t = ("->", (arg, body))
            note = {"k": [n_body], "b": arg} if self.annotate else None
        elif tag == "app":
            f, n_f = self._sub(term[1], env, level, path, 1)
            a, n_a = self._sub(term[2], env, level, path, 2)
            t = self.fresh(level)
            self.unify(f, ("->", (a, t)), path)
            note = {"k": [n_f, n_a]} if self.annotate else None
        elif tag in ("let", "letrec"):
            if tag == "letrec":
                rec = self.fresh(level + 1)
                e1, n_1 = self._sub(term[2], {**env, term[1]: rec}, level + 1, path, 2)
                self.unify(rec, e1, path)
            else:
                e1, n_1 = self._sub(term[2], env, level + 1, path, 2)
            self.generalize(e1, level)
            t, n_2 = self._sub(term[3], {**env, term[1]: e1}, level, path, 3)
            note = {"k": [n_1, n_2], "s": e1} if self.annotate else None
        else:  # if
            c, n_c = self._sub(term[1], env, level, path, 1)
            self.unify(c, ("bool", ()), path)
            a, n_a = self._sub(term[2], env, level, path, 2)
            b, n_b = self._sub(term[3], env, level, path, 3)
            self.unify(a, b, path)
            t = a
            note = {"k": [n_c, n_a, n_b]} if self.annotate else None
        if self.annotate:
            note = note or {"k": []}
            note["t"] = t
            return t, note
        return t, None

    def _sub(self, term, env, level, path, index):
        path.append(index)
        try:
            return self.infer(term, env, level, path)
        finally:
            path.pop()


def _engine_type(engine, term):
    """(type, annotation) of a closed term in the constants environment; raises _Fail."""
    return engine.infer(term, dict(engine.constants), 0, [])


class _Namer:
    """Engine types -> JSON with one naming of variables across a whole certificate. A constant's quantified
    variables keep their declared names, so an instantiation is keyed as the request's scheme is."""

    def __init__(self, declared=None):
        self.names, self.used, self.next = dict(declared or {}), set((declared or {}).values()), 0

    def name(self, v):
        if v not in self.names:
            while f"v{self.next}" in self.used:
                self.next += 1
            self.names[v] = f"v{self.next}"
            self.used.add(self.names[v])
        return self.names[v]

    def json(self, t):
        budget = [TI_MAX_TYPE]

        def go(x):
            budget[0] -= 1
            if budget[0] < 0:
                raise _Overflow()
            x = _repr(x)
            if isinstance(x, _TV):
                return self.name(x)
            return [x[0]] + [go(a) for a in x[1]]
        return go(t)

    def quantified(self, t):
        out, stack, seen = [], [t], set()
        while stack:
            x = _repr(stack.pop())
            if isinstance(x, _TV):
                if x.level == GENERIC and x not in seen:
                    seen.add(x)
                    out.append(self.name(x))
            else:
                stack.extend(reversed(x[1]))
        return out


def _derivation(namer, note):
    """The annotation tree -> the JSON typing derivation (types under the final substitution)."""
    out = {"t": namer.json(note["t"]), "k": [_derivation(namer, k) for k in note["k"]]}
    if "b" in note:
        out["b"] = namer.json(note["b"])
    if "s" in note:
        out["s"] = {"forall": namer.quantified(note["s"]), "type": namer.json(note["s"])}
    if "i" in note:
        out["i"] = {namer.name(g): namer.json(v) for g, v in note["i"].items()}
    return out


# ------------------------------------------------------------------ the minimal ill-typed subterm (path contexts)
def _context_ok(engine_factory, term, path):
    """Whether the subterm at ``path`` is well typed in its path context, by fresh inference with the engine."""
    engine = engine_factory()
    env, level, node = dict(engine.constants), 0, term
    for index in path:
        tag = node[0]
        if tag == "lam":
            env = {**env, node[1]: engine.fresh(level)}
        elif tag == "let" and index == 3:
            try:
                e1, _ = engine.infer(node[2], env, level + 1, [])
            except _Fail:
                return None                      # not reached by a leftmost descent
            engine.generalize(e1, level)
            env = {**env, node[1]: e1}
        elif tag == "letrec":
            rec = engine.fresh(level + 1)
            if index == 2:
                env, level = {**env, node[1]: rec}, level + 1
            else:
                try:
                    e1, _ = engine.infer(node[2], {**env, node[1]: rec}, level + 1, [])
                    engine.unify(rec, e1, [])
                except _Fail:
                    return None
                engine.generalize(e1, level)
                env = {**env, node[1]: e1}
        elif tag == "let":
            level += 1
        node = node[index]
    try:
        engine.infer(node, env, level, [])
        return True
    except _Fail:
        return False


def _subterm(term, path):
    for index in path:
        term = term[index]
    return term


def _descend(factory, term, deadline):
    path = []
    while True:
        if time.perf_counter() > deadline:
            return None
        node = _subterm(term, path)
        for index in _CHILDREN[node[0]]:
            if _context_ok(factory, term, path + [index]) is False:
                path.append(index)
                break
        else:
            return path


# ------------------------------------------------------------------ certificates on the wire
def _chunks(items):
    return [items[i:i + TI_CHUNK] for i in range(0, len(items), TI_CHUNK)]


def _flat(chunks):
    if not isinstance(chunks, list) or not all(isinstance(c, list) and len(c) <= TI_CHUNK for c in chunks):
        return None
    return [x for c in chunks for x in c]


def _encode_derivation(req, d):
    """Nested derivation -> {"types": a shared type table, "nodes": one record per term node, aligned with the
    request's node table}. A table entry is a variable name or [constructor, earlier entry...]; a record holds table
    indices: "t" the node's type, "b" a lambda's binder type, "s" a let's scheme, "i" a variable's instantiation."""
    table, memo = [], {}

    def intern(t):
        key = t if isinstance(t, str) else (t[0],) + tuple(intern(x) for x in t[1:])
        if key not in memo:
            memo[key] = len(table)
            table.append(key if isinstance(key, str) else [key[0], *key[1:]])
        return memo[key]

    records = [None] * len(req.nodes)
    stack = [(req.term, d, ())]
    with _deep():
        while stack:
            node, dd, path = stack.pop()
            rec = {"t": intern(dd["t"])}
            if "b" in dd:
                rec["b"] = intern(dd["b"])
            if "s" in dd:
                rec["s"] = {"forall": dd["s"]["forall"], "type": intern(dd["s"]["type"])}
            if "i" in dd:
                rec["i"] = {g: intern(v) for g, v in dd["i"].items()}
            records[req.index[path]] = rec
            for n, pos in enumerate(_CHILDREN[node[0]]):
                stack.append((node[pos], dd["k"][n], path + (pos,)))
    return {"types": _chunks(table), "nodes": _chunks(records)}


class _Bad(Exception):
    pass


def _decode_derivation(req, cert):
    """The wire certificate -> a nested derivation for the rule checker, or None when malformed. Table entries
    expand to shared trees; an entry above the type-size cap is refused, so a crafted table cannot blow up."""
    types, recs = _flat(cert.get("types")), _flat(cert.get("nodes"))
    if types is None or recs is None or len(recs) != len(req.nodes):
        return None
    expanded, sizes = [], []
    for k, e in enumerate(types):
        if isinstance(e, str) and _IDENT.match(e):
            expanded.append(e)
            sizes.append(1)
        elif (isinstance(e, list) and e and isinstance(e[0], str)
              and all(type(i) is int and 0 <= i < k for i in e[1:])):
            size = 1 + sum(sizes[i] for i in e[1:])
            if size > TI_MAX_TYPE:
                return None
            expanded.append([e[0]] + [expanded[i] for i in e[1:]])
            sizes.append(size)
        else:
            return None

    def ref(i):
        if type(i) is not int or not 0 <= i < len(expanded):
            raise _Bad()
        return expanded[i]

    out = []
    try:
        for rec in recs:
            if not isinstance(rec, dict) or "t" not in rec or set(rec) - {"t", "b", "s", "i"}:
                return None
            d = {"t": ref(rec["t"]), "k": []}
            if "b" in rec:
                d["b"] = ref(rec["b"])
            if "s" in rec:
                sch = rec["s"]
                if not isinstance(sch, dict) or set(sch) != {"forall", "type"} or not isinstance(sch["forall"], list):
                    return None
                d["s"] = {"forall": sch["forall"], "type": ref(sch["type"])}
            if "i" in rec:
                if not isinstance(rec["i"], dict):
                    return None
                d["i"] = {g: ref(v) for g, v in rec["i"].items()}
            out.append(d)
    except _Bad:
        return None
    for k, node in enumerate(req.nodes):
        out[k]["k"] = [out[node[pos]] for pos in _CHILDREN[node[0]]]
    return out[-1]


# ------------------------------------------------------------------ the candidate
def _too_big(output, certificate):
    return len(json.dumps({"output": output, "certificate": certificate}, separators=(",", ":"))) > TI_MAX_ANSWER


def _unknown(reason, missing):
    return answer(None, {"reason": reason}, status="UNKNOWN", missing=[missing])


def formal_type_solve(data, budget):
    req = _inputs(data)
    term, constants = req.term, req.constants
    deadline = time.perf_counter() + float(budget.get("latency_s", 5.0))
    engine = _Engine(constants, annotate=True)
    try:
        t, note = _engine_type(engine, term)
    except _Fail as fail:
        factory = lambda: _Engine(constants)                    # noqa: E731
        path = _descend(factory, term, deadline)
        if path is None:
            return _unknown("latency budget exhausted during the descent", "latency budget")
        kind = _blame_kind(constants, term, path)
        children = []
        node = _subterm(term, path)
        for index in _CHILDREN[node[0]]:
            ctx = _context_type(constants, term, path + [index])
            children.append({"node": req.index[tuple(path + [index])],
                             "type": None if ctx is None else _text(ctx)})
        output = {"typable": False, "blame": req.index[tuple(path)]}
        certificate = {"refutation": {"node": output["blame"], "kind": kind, "children": children,
                                      "first_unification_failure": req.index.get(tuple(fail.path))},
                       "method": "level-based union-find inference; leftmost descent to the minimal ill-typed "
                                 "subterm in path contexts"}
        if _too_big(output, certificate):
            return _unknown("the refutation exceeds the answer size limit", "answer size")
        return answer(output, certificate)
    try:
        namer = _Namer(engine.declared)
        derivation = _derivation(namer, note)
        principal = _text(canonical(namer.json(t)))
    except _Overflow:
        principal = None
    if principal is None:
        return _unknown(f"a type exceeds {TI_MAX_TYPE} nodes or {TI_MAX_TEXT} characters", "type size")
    if time.perf_counter() > deadline:
        return _unknown("latency budget exhausted", "latency budget")
    output = {"typable": True, "type": principal}
    certificate = {"derivation": _encode_derivation(req, derivation),
                   "method": "level-based union-find inference (Remy levels)"}
    if _too_big(output, certificate):
        return _unknown("the typing derivation exceeds the answer size limit", "answer size")
    return answer(output, certificate)


def _context_engine_at(constants, term, path):
    """Engine and environment of the path context of ``path`` (every prefix well typed), for reporting."""
    engine = _Engine(constants)
    env, level, node = dict(engine.constants), 0, term
    for index in path:
        tag = node[0]
        if tag == "lam":
            env = {**env, node[1]: engine.fresh(level)}
        elif tag == "let" and index == 3:
            e1, _ = engine.infer(node[2], env, level + 1, [])
            engine.generalize(e1, level)
            env = {**env, node[1]: e1}
        elif tag == "letrec":
            rec = engine.fresh(level + 1)
            if index == 2:
                env, level = {**env, node[1]: rec}, level + 1
            else:
                e1, _ = engine.infer(node[2], {**env, node[1]: rec}, level + 1, [])
                engine.unify(rec, e1, [])
                engine.generalize(e1, level)
                env = {**env, node[1]: e1}
        elif tag == "let":
            level += 1
        node = node[index]
    return engine, env, level, node


def _context_type(constants, term, path):
    engine, env, level, node = _context_engine_at(constants, term, path)
    t, _ = engine.infer(node, env, level, [])
    try:
        return canonical(_Namer().json(t))
    except _Overflow:
        return None


def _blame_kind(constants, term, path):
    engine, env, level, node = _context_engine_at(constants, term, path)
    try:
        engine.infer(node, env, level, [])
    except _Fail as fail:
        return fail.kind
    return "clash"                                              # unreachable for a blamed node


# ------------------------------------------------------------------ competitor and baseline
def _compiler(data, polymorphic):
    req = _inputs(data)
    engine = _Engine(req.constants, polymorphic=polymorphic)
    try:
        t, _ = _engine_type(engine, req.term)
    except _Fail as fail:
        return {"typable": False, "blame": req.index[tuple(fail.path)]}
    try:
        text = _text(canonical(_Namer().json(t)))
    except _Overflow:
        return None
    return None if text is None else {"typable": True, "type": text}


def formal_type_compiler(data):
    """Competitor: the industrial level-based inference; ill typed -> the node where unification failed."""
    return _compiler(data, True)


def formal_type_monomorphic(data):
    """Baseline: monomorphic inference (no let-generalisation)."""
    return _compiler(data, False)


# ------------------------------------------------------------------ independent algorithm W (verifier and truth)
# Immutable types: a variable is ("V", n) with n an int; a constructor is ("C", name, args tuple). Substitutions are
# dicts applied explicitly; nothing is shared with the engine above.
class _WFail(Exception):
    pass


class _W:
    def __init__(self, constants):
        self.n = 0
        self.constants = {}
        for name, s in constants.items():
            names = {v: self._new() for v in s["forall"]}
            self.constants[name] = (frozenset(v[1] for v in names.values()), self._read(s["type"], names))

    def _new(self):
        self.n += 1
        return ("V", self.n)

    def _read(self, t, names):
        if isinstance(t, str):
            if t not in names:
                names[t] = self._new()
            return names[t]
        return ("C", t[0], tuple(self._read(a, names) for a in t[1:]))

    @staticmethod
    def apply(s, t):
        if not s:
            return t
        if t[0] == "V":
            u = s.get(t[1])
            return t if u is None else _W.apply(s, u)
        return ("C", t[1], tuple(_W.apply(s, a) for a in t[2]))

    @staticmethod
    def ftv(t, out=None):
        out = set() if out is None else out
        stack = [t]
        while stack:
            x = stack.pop()
            if x[0] == "V":
                out.add(x[1])
            else:
                stack.extend(x[2])
        return out

    def mgu(self, a, b, s):
        """Extend substitution ``s`` (idempotent on lookup via apply) to unify a and b."""
        a, b = self.apply(s, a), self.apply(s, b)
        if a == b:
            return s
        if a[0] == "V":
            if a[1] in self.ftv(b):
                raise _WFail("occurs")
            return {**s, a[1]: b}
        if b[0] == "V":
            return self.mgu(b, a, s)
        if a[1] != b[1] or len(a[2]) != len(b[2]):
            raise _WFail("clash")
        for x, y in zip(a[2], b[2]):
            s = self.mgu(x, y, s)
        return s

    def env_ftv(self, env, s):
        out = set()
        for quantified, t in env.values():
            out |= self.ftv(self.apply(s, t)) - quantified
        return out

    def gen(self, env, t, s):
        t = self.apply(s, t)
        return (frozenset(self.ftv(t) - self.env_ftv(env, s)), t)

    def inst(self, scheme):
        quantified, t = scheme
        return self.apply({v: self._new() for v in quantified}, t)

    def w(self, term, env, s):
        tag = term[0]
        if tag == "var":
            if term[1] not in env:
                raise _WFail("unbound")
            return self.inst(env[term[1]]), s
        if tag == "int":
            return ("C", "int", ()), s
        if tag == "bool":
            return ("C", "bool", ()), s
        if tag == "lam":
            a = self._new()
            body, s = self.w(term[2], {**env, term[1]: (frozenset(), a)}, s)
            return ("C", "->", (a, body)), s
        if tag == "app":
            f, s = self.w(term[1], env, s)
            a, s = self.w(term[2], env, s)
            r = self._new()
            s = self.mgu(f, ("C", "->", (a, r)), s)
            return r, s
        if tag == "let":
            e1, s = self.w(term[2], env, s)
            return self.w(term[3], {**env, term[1]: self.gen(env, e1, s)}, s)
        if tag == "letrec":
            r = self._new()
            e1, s = self.w(term[2], {**env, term[1]: (frozenset(), r)}, s)
            s = self.mgu(r, e1, s)
            return self.w(term[3], {**env, term[1]: self.gen(env, e1, s)}, s)
        c, s = self.w(term[1], env, s)
        s = self.mgu(c, ("C", "bool", ()), s)
        a, s = self.w(term[2], env, s)
        b, s = self.w(term[3], env, s)
        s = self.mgu(a, b, s)
        return a, s

    def context(self, term, path):
        """(env, substitution, node) of the path context of ``path``, or None if a let definition on the way is ill
        typed (the descent never reaches such a path)."""
        env, s, node = dict(self.constants), {}, term
        try:
            for index in path:
                tag = node[0]
                if tag == "lam":
                    env = {**env, node[1]: (frozenset(), self._new())}
                elif tag == "let" and index == 3:
                    e1, s = self.w(node[2], env, s)
                    env = {**env, node[1]: self.gen(env, e1, s)}
                elif tag == "letrec":
                    r = self._new()
                    if index == 2:
                        env = {**env, node[1]: (frozenset(), r)}
                    else:
                        e1, s = self.w(node[2], {**env, node[1]: (frozenset(), r)}, s)
                        s = self.mgu(r, e1, s)
                        env = {**env, node[1]: self.gen(env, e1, s)}
                node = node[index]
        except _WFail:
            return None
        return env, s, node


def _w_json(t, names):
    if t[0] == "V":
        if t[1] not in names:
            names[t[1]] = f"w{len(names)}"
        return names[t[1]]
    return [t[1]] + [_w_json(a, names) for a in t[2]]


def _w_principal(req):
    w = _W(req.constants)
    with _deep():
        try:
            t, sub = w.w(req.term, dict(w.constants), {})
            return canonical(_w_json(w.apply(sub, t), {}))
        except _WFail:
            return None


def w_principal(data):
    """Independent principal type (canonical text) of the request's term, or None when ill typed."""
    t = _w_principal(_inputs(data))
    return None if t is None else render_type(t)


def w_context_ok(constants, term, path):
    """Independent: is the subterm at ``path`` well typed in its path context? None if the context is not defined."""
    w = _W(constants)
    with _deep():
        ctx = w.context(term, path)
        if ctx is None:
            return None
        env, s, node = ctx
        try:
            w.w(node, env, s)
            return True
        except _WFail:
            return False


def w_descent(constants, term):
    path = []
    while True:
        node = _subterm(term, path)
        for index in _CHILDREN[node[0]]:
            if w_context_ok(constants, term, path + [index]) is False:
                path.append(index)
                break
        else:
            return path


def w_minimal(constants, term, path):
    """Independent: the subterm at ``path`` is ill typed in its path context and each child is well typed in its own."""
    if not _valid_path(term, path) or w_context_ok(constants, term, path) is not False:
        return False
    node = _subterm(term, path)
    return all(w_context_ok(constants, term, path + [i]) is True for i in _CHILDREN[node[0]])


def _valid_path(term, path):
    if not isinstance(path, list):
        return False
    node = term
    for index in path:
        if type(index) is not int or index not in _CHILDREN[node[0]]:
            return False
        node = node[index]
    return True


# ------------------------------------------------------------------ derivation checker (structural equality only)
def _subst(t, m):
    if isinstance(t, str):
        return m.get(t, t)
    return [t[0]] + [_subst(a, m) for a in t[1:]]


def _env_ftv(env):
    out = set()
    for kind, forall, t in env.values():
        out |= _ftv(t) - set(forall)
    return out


def _check_derivation(term, d, env):
    """Rule-by-rule check of a typing derivation; env: name -> (kind, forall, type). Iterative over an explicit
    stack so deep terms cannot exhaust Python's recursion."""
    stack = [(term, d, env)]
    while stack:
        term, d, env = stack.pop()
        if not isinstance(d, dict) or not isinstance(d.get("k"), list) or "t" not in d:
            return False
        tag, t = term[0], d["t"]
        try:
            _check_type(t)
        except GenomeError:
            return False
        kids = d["k"]
        if len(kids) != len(_CHILDREN[tag]):
            return False
        if tag == "var":
            entry = env.get(term[1])
            if entry is None:
                return False
            kind, forall, scheme = entry
            inst = d.get("i")
            if not isinstance(inst, dict) or set(inst) != set(forall):
                return False
            for v in inst.values():
                try:
                    _check_type(v)
                except GenomeError:
                    return False
            if _subst(scheme, inst) != t:
                return False
        elif tag == "int":
            if t != ["int"]:
                return False
        elif tag == "bool":
            if t != ["bool"]:
                return False
        elif tag == "lam":
            b = d.get("b")
            if b is None or t != ["->", b, kids[0].get("t") if isinstance(kids[0], dict) else None]:
                return False
            stack.append((term[2], kids[0], {**env, term[1]: ("mono", [], b)}))
        elif tag == "app":
            if not all(isinstance(k, dict) and "t" in k for k in kids) or kids[0]["t"] != ["->", kids[1]["t"], t]:
                return False
            stack.append((term[1], kids[0], env))
            stack.append((term[2], kids[1], env))
        elif tag in ("let", "letrec"):
            s = d.get("s")
            if (not all(isinstance(k, dict) and "t" in k for k in kids) or not isinstance(s, dict)
                    or set(s) != {"forall", "type"} or not isinstance(s["forall"], list)
                    or s["type"] != kids[0]["t"] or kids[1]["t"] != t):
                return False
            if set(s["forall"]) != _ftv(s["type"]) - _env_ftv(env) or len(set(s["forall"])) != len(s["forall"]):
                return False
            inner = {**env, term[1]: ("mono", [], kids[0]["t"])} if tag == "letrec" else env
            stack.append((term[2], kids[0], inner))
            stack.append((term[3], kids[1], {**env, term[1]: ("scheme", s["forall"], s["type"])}))
        else:  # if
            if (not all(isinstance(k, dict) and "t" in k for k in kids) or kids[0]["t"] != ["bool"]
                    or kids[1]["t"] != t or kids[2]["t"] != t):
                return False
            stack.extend((term[i], kids[n], env) for n, i in enumerate((1, 2, 3)))
    return True


def formal_type_verify(data, output, certificate):
    req = _inputs(data)
    term, constants = req.term, req.constants
    cert = certificate if isinstance(certificate, dict) else {}
    if not isinstance(output, dict) or "typable" not in output or type(output["typable"]) is not bool:
        return {"well_formed": False}
    principal = _w_principal(req)
    if output["typable"]:
        if set(output) != {"typable", "type"} or not isinstance(output["type"], str):
            return {"well_formed": False}
        env = {name: ("scheme", sc["forall"], sc["type"]) for name, sc in constants.items()}
        dcert = cert.get("derivation")
        derivation = _decode_derivation(req, dcert) if isinstance(dcert, dict) else None
        try:
            with _deep():
                checks = derivation is not None and _check_derivation(term, derivation, env)
                concludes = derivation is not None and render_type(canonical(derivation["t"])) == output["type"]
        except (GenomeError, TypeError, RecursionError):
            checks = concludes = False
        return {"well_formed": True,
                "decision_matches_independent_inference": principal is not None,
                "principal_type": principal is not None and output["type"] == render_type(principal),
                "derivation_checks": checks,
                "derivation_concludes_the_type": concludes}
    if set(output) != {"typable", "blame"}:
        return {"well_formed": False}
    blame = output["blame"]
    refutation = cert.get("refutation") if isinstance(cert.get("refutation"), dict) else {}
    valid = type(blame) is int and 0 <= blame < len(req.nodes)
    path = req.paths[blame] if valid else None
    return {"well_formed": valid,
            "decision_matches_independent_inference": principal is None,
            "blame_ill_typed_and_minimal": valid and w_minimal(constants, term, path),
            "blame_is_the_leftmost_descent": valid and principal is None and w_descent(constants, term) == path,
            "refutation_record": (type(refutation.get("node")) is int and refutation.get("node") == blame
                                  and refutation.get("kind") in KINDS)}


def formal_type_score(data, truth, output):
    if output is None:
        return {"quality": 0.0, "category": "abstain"}
    if not isinstance(output, dict) or type(output.get("typable")) is not bool:
        return {"quality": -1.0, "category": "wrong"}
    req = _inputs(data)
    if truth["typable"]:
        if not output["typable"] or not isinstance(output.get("type"), str):
            return {"quality": -1.0, "category": "wrong"}
        if output["type"] == truth["principal"]:
            return {"quality": 1.0, "category": "correct"}
        try:
            claimed = parse_type(output["type"])
        except GenomeError:
            return {"quality": -1.0, "category": "wrong"}
        if _instance_of(parse_type(truth["principal"]), claimed):
            return {"quality": 0.5, "category": "correct"}
        return {"quality": -1.0, "category": "wrong"}
    if output["typable"]:
        return {"quality": -1.0, "category": "wrong"}
    blame = output.get("blame")
    minimal = (type(blame) is int and 0 <= blame < len(req.nodes)
               and w_minimal(req.constants, req.term, req.paths[blame]))
    return {"quality": 1.0 if minimal else 0.5, "category": "correct"}


def _instance_of(general, specific):
    """Whether ``specific`` is a substitution instance of ``general`` (one-sided matching)."""
    m = {}
    stack = [(general, specific)]
    while stack:
        g, x = stack.pop()
        if isinstance(g, str):
            if g in m and m[g] != x:
                return False
            m[g] = x
            continue
        if isinstance(x, str) or g[0] != x[0] or len(g) != len(x):
            return False
        stack.extend(zip(g[1:], x[1:]))
    return True


# ------------------------------------------------------------------ the native benchmark
def _s(forall, t):
    return {"forall": list(forall), "type": t}


def _a(x, y):
    return ["->", x, y]


INT, BOOL = ["int"], ["bool"]
CONSTANTS_NESTED = {
    "plus": _s([], _a(INT, _a(INT, INT))),
    "less": _s([], _a(INT, _a(INT, BOOL))),
    "eq": _s(["a"], _a("a", _a("a", BOOL))),
    "not": _s([], _a(BOOL, BOOL)),
    "nil": _s(["a"], ["list", "a"]),
    "cons": _s(["a"], _a("a", _a(["list", "a"], ["list", "a"]))),
    "head": _s(["a"], _a(["list", "a"], "a")),
    "tail": _s(["a"], _a(["list", "a"], ["list", "a"])),
    "null": _s(["a"], _a(["list", "a"], BOOL)),
    "pair": _s(["a", "b"], _a("a", _a("b", ["pair", "a", "b"]))),
    "fst": _s(["a", "b"], _a(["pair", "a", "b"], "a")),
    "snd": _s(["a", "b"], _a(["pair", "a", "b"], "b")),
    "map": _s(["a", "b"], _a(_a("a", "b"), _a(["list", "a"], ["list", "b"]))),
    "compose": _s(["a", "b", "c"], _a(_a("b", "c"), _a(_a("a", "b"), _a("a", "c")))),
}
CONSTANTS = {name: {"forall": sc["forall"], "type": render_type(sc["type"])}       # the wire form
             for name, sc in CONSTANTS_NESTED.items()}
# polymorphic definitions a let can bind: (term builder taking fresh names, its scheme)
POLY = (
    (lambda n: ["lam", n[0], ["var", n[0]]], _s(["a"], _a("a", "a"))),
    (lambda n: ["lam", n[0], ["app", ["app", ["var", "pair"], ["var", n[0]]], ["var", n[0]]]],
     _s(["a"], _a("a", ["pair", "a", "a"]))),
    (lambda n: ["lam", n[0], ["app", ["app", ["var", "cons"], ["var", n[0]]], ["var", "nil"]]],
     _s(["a"], _a("a", ["list", "a"]))),
    (lambda n: ["lam", n[0], ["lam", n[1], ["var", n[0]]]], _s(["a", "b"], _a("a", _a("b", "a")))),
    (lambda n: ["lam", n[0], ["app", ["app", ["var", "pair"], ["app", ["var", "snd"], ["var", n[0]]]],
                              ["app", ["var", "fst"], ["var", n[0]]]]],
     _s(["a", "b"], _a(["pair", "a", "b"], ["pair", "b", "a"]))),
    (lambda n: ["lam", n[0], ["lam", n[1], ["app", ["var", n[0]], ["app", ["var", n[0]], ["var", n[1]]]]]],
     _s(["a"], _a(_a("a", "a"), _a("a", "a")))),
)
REGIMES = ("polymorphic", "local_clash", "nonlocal_conflict", "stress")


def _rand_type(r, depth):
    if depth <= 0 or r.random() < 0.45:
        return list(r.choice((INT, BOOL)))
    k = r.random()
    if k < 0.35:
        return ["list", _rand_type(r, depth - 1)]
    if k < 0.65:
        return ["pair", _rand_type(r, depth - 1), _rand_type(r, depth - 1)]
    return _a(_rand_type(r, depth - 1), _rand_type(r, depth - 1))


def _match(pattern, t, m):
    stack = [(pattern, t)]
    while stack:
        p, x = stack.pop()
        if isinstance(p, str):
            if p in m and m[p] != x:
                return False
            m[p] = x
            continue
        if isinstance(x, str) or p[0] != x[0] or len(p) != len(x):
            return False
        stack.extend(zip(p[1:], x[1:]))
    return True


class _Gen:
    def __init__(self, r):
        self.r, self.count = r, 0

    def name(self, prefix):
        self.count += 1
        return f"{prefix}{self.count}"

    def _applications(self, schemes, target):
        """(head name, argument types) for every scheme whose result after 0-3 arguments matches ``target``."""
        out = []
        for name, (forall, t) in schemes:
            args, res = [], t
            for _ in range(4):
                m = {}
                if _match(res, target, m):
                    filled = {v: m.get(v) or _rand_type(self.r, 1) for v in forall}
                    out.append((name, [_subst(a, filled) for a in args]))
                if isinstance(res, list) and res[0] == "->":
                    args.append(res[1])
                    res = res[2]
                else:
                    break
        return out

    def term(self, t, env, depth):
        """A well-typed term of ground type ``t``; env: name -> (forall, type)."""
        r = self.r
        heads = self._applications(list(env.items()), t)
        if depth <= 0:
            direct = [h for h in heads if not h[1]]
            if direct and r.random() < 0.6:
                return ["var", r.choice(direct)[0]]
            return self._structural(t, env, 0)
        roll = r.random()
        if roll < 0.12 and t in (INT, BOOL):
            return ["int", r.randint(0, 9)] if t == INT else ["bool", r.random() < 0.5]
        if roll < 0.22 and depth >= 2:
            return ["if", self.term(BOOL, env, depth - 1), self.term(t, env, depth - 1),
                    self.term(t, env, depth - 1)]
        if roll < 0.32 and depth >= 2:
            maker, scheme = r.choice(POLY)
            f = self.name("f")
            body = self.term(t, {**env, f: (scheme["forall"], scheme["type"])}, depth - 1)
            return ["let", f, maker([self.name("x"), self.name("y")]), body]
        if roll < 0.42 and depth >= 2:
            x = self.name("x")
            at = _rand_type(r, 1)
            return ["app", ["lam", x, self.term(t, {**env, x: ([], at)}, depth - 1)], self.term(at, env, depth - 1)]
        if heads and roll < 0.85:
            name, args = r.choice(heads)
            node = ["var", name]
            for a in args:
                node = ["app", node, self.term(a, env, depth - 1)]
            return node
        return self._structural(t, env, depth)

    def _structural(self, t, env, depth):
        r = self.r
        if t == INT:
            return ["int", r.randint(0, 9)]
        if t == BOOL:
            return ["bool", r.random() < 0.5]
        if t[0] == "->":
            x = self.name("x")
            return ["lam", x, self.term(t[2], {**env, x: ([], t[1])}, depth - 1)]
        if t[0] == "list":
            if depth <= 0 or r.random() < 0.4:
                return ["var", "nil"]
            return ["app", ["app", ["var", "cons"], self.term(t[1], env, depth - 1)], self.term(t, env, depth - 1)]
        return ["app", ["app", ["var", "pair"], self.term(t[1], env, depth - 1)], self.term(t[2], env, depth - 1)]


def _base_env():
    return {name: (s["forall"], s["type"]) for name, s in CONSTANTS_NESTED.items()}


def _polymorphic_term(g, depth):
    """A let-bound polymorphic function used at two different types (monomorphic inference must reject it)."""
    r = g.r
    maker, scheme = r.choice(POLY)
    f = g.name("f")
    env = {**_base_env(), f: (scheme["forall"], scheme["type"])}
    uses = []
    for t in (INT, BOOL):
        forall, st = scheme["forall"], scheme["type"]
        filled = {v: (t if i == 0 else _rand_type(r, 1)) for i, v in enumerate(forall)}
        arg = _subst(st, filled)[1]
        uses.append(["app", ["var", f], g.term(arg, env, depth - 1)])
    body = ["app", ["app", ["var", "pair"], uses[0]], ["app", ["app", ["var", "pair"], uses[1]],
                                                        g.term(_rand_type(r, 2), env, depth)]]
    return ["let", f, maker([g.name("x"), g.name("y")]), body]


def _literals(term, path=()):
    if term[0] in ("int", "bool"):
        yield list(path)
    for i in _CHILDREN[term[0]]:
        yield from _literals(term[i], path + (i,))


def _replace(term, path, new):
    if not path:
        return new
    out = list(term)
    out[path[0]] = _replace(term[path[0]], path[1:], new)
    return out


CONFLICTS = (   # (use of x at one type, use of x at another): each well typed alone, jointly ill typed
    (lambda x: ["app", ["app", ["var", "plus"], ["var", x]], ["int", 1]],
     lambda x, g: ["if", ["var", x], ["int", 2], ["int", 3]]),
    (lambda x: ["app", ["var", "head"], ["var", x]],
     lambda x, g: ["app", ["app", ["var", "plus"], ["var", x]], ["int", 4]]),
    (lambda x: ["app", ["var", "not"], ["var", x]],
     lambda x, g: ["app", ["var", x], ["int", 5]]),
    (lambda x: ["app", ["var", "fst"], ["var", x]],
     lambda x, g: ["app", ["var", "null"], ["var", x]]),
)


def formal_type_instance(seed):
    r = random.Random(f"genome:formal_type_infer:{seed}")
    regime = REGIMES[seed % 4]
    for attempt in range(200):
        g = _Gen(random.Random(f"{r.random()}:{attempt}"))
        depth = g.r.randint(3, 5)
        if regime == "polymorphic":
            term = _polymorphic_term(g, depth)
        elif regime == "local_clash":
            base = g.term(_rand_type(g.r, 2), _base_env(), depth)
            spots = list(_literals(base))
            if not spots:
                continue
            spot = g.r.choice(spots)
            old = _subterm(base, spot)
            new = (["bool", True] if old[0] == "int" else ["int", 7]) if g.r.random() < 0.7 else ["var", "nil"]
            term = _replace(base, spot, new)
        elif regime == "nonlocal_conflict":
            x = g.name("x")
            use1, use2 = g.r.choice(CONFLICTS)
            filler = lambda: g.term(_rand_type(g.r, 1), _base_env(), depth - 2)      # noqa: E731
            left = ["app", ["app", ["var", "pair"], use1(x)], filler()]
            right = ["app", ["app", ["var", "pair"], filler()], use2(x, g)]
            if g.r.random() < 0.5:
                left, right = right, left
            conflict = ["lam", x, ["app", ["app", ["var", "pair"], left], right]]
            term = ["let", g.name("g"), g.term(_rand_type(g.r, 2), _base_env(), depth - 1),
                    ["let", g.name("h"), conflict, g.term(_rand_type(g.r, 2), _base_env(), depth)]]
        else:
            if seed % 8 == 3:        # typable: a let chain whose types double at each level
                f0, x0 = g.name("f"), g.name("x")
                term_def = ["lam", x0, ["app", ["app", ["var", "pair"], ["var", x0]], ["var", x0]]]
                names = [f0]
                chain = []
                for _ in range(g.r.randint(2, 3)):
                    f, y = g.name("f"), g.name("x")
                    prev = names[-1]
                    chain.append((f, ["lam", y, ["app", ["var", prev], ["app", ["var", prev], ["var", y]]]]))
                    names.append(f)
                body = ["app", ["app", ["var", "pair"], ["app", ["var", names[-1]], ["int", 1]]],
                        ["app", ["var", names[-2]], ["bool", False]]]
                for f, d in reversed(chain):
                    body = ["let", f, d, body]
                term = ["let", f0, term_def, body]
            else:                    # ill typed: a self-application under an occurs check, inside a typable context
                x = g.name("x")
                selfapp = g.r.choice((["app", ["var", x], ["var", x]],
                                      ["app", ["var", x], ["lam", g.name("y"), ["app", ["var", x], ["int", 0]]]]))
                term = ["let", g.name("g"), g.term(_rand_type(g.r, 2), _base_env(), depth),
                        ["app", ["lam", x, ["app", ["app", ["var", "pair"], selfapp], ["int", 1]]],
                         ["lam", g.name("z"), ["var", "nil"]]]]
        data = {"term": wire_term(term), "constants": CONSTANTS}
        nodes = len(data["term"])
        if not 12 <= nodes <= 900:
            continue
        req = _inputs(data)
        principal = _w_principal(req)
        typable = principal is not None
        if typable != (regime == "polymorphic" or (regime == "stress" and seed % 8 == 3)):
            continue
        if regime == "polymorphic" and formal_type_monomorphic(data)["typable"]:
            continue
        truth = {"typable": typable, "principal": None if principal is None else render_type(principal),
                 "regime": regime, "nodes": nodes}
        if not typable:
            truth["leftmost_minimal_blame"] = req.index[tuple(w_descent(req.constants, req.term))]
        return data, truth
    raise GenomeError(f"no instance for seed {seed}")


def formal_type_subregion(data):
    """From the data alone: whether the program binds a let (let-polymorphism can matter) and its size."""
    nodes = data["term"]
    lets = any(node[0] in ("let", "letrec") for node in nodes)
    return f"{'let_bound' if lets else 'let_free'}/{'large' if len(nodes) > 150 else 'small'}"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="formal.type_level.hindley_milner", version="1.0.0", family="formal_type_infer",
            layer=3, operation="infer_principal_type", epistemic_class="deductive",
            subgeometry="decide whether a lambda-calculus program with let-polymorphism is well typed over declared "
                        "polymorphic constants, with its principal type and a typing derivation, or the minimal "
                        "ill-typed subterm as a refutation",
            source_provenance="Hindley (1969), Milner (1978), Damas and Milner (1982) principal types; Remy (1992) "
                              "and Kiselyov (2013) level-based generalisation as in OCaml; Wand (1986) and Heeren "
                              "(2005) on unification-order bias in type error blame",
            buildability="BUILDABLE_NOW",
            native_representation="term: a flat node table of tagged lists (var, int, bool, lam, app, let, letrec, "
                                  "if) whose children are indices of earlier nodes, root last; constants: {name: "
                                  "{forall, type}} with types as text ('a variables, prefix constructors, ->)",
            required_inputs=("term", "constants"),
            output_contract={"typable": "whether the program is well typed",
                             "type": "the principal type as canonical text, variables 't0, 't1, ... (when typable)",
                             "blame": "node index of the minimal ill-typed subterm, leftmost descent (when not)"},
            algorithm_or_runtime="union-find unification with levels and an occurs check; let generalises the "
                                 "variables above its level; typing derivation from the final substitution; on "
                                 "failure, a leftmost descent re-typing each child in its path context",
            parameters={"max_nodes": TI_MAX_NODES, "max_depth": TI_MAX_DEPTH, "max_type_nodes": TI_MAX_TYPE,
                        "max_type_text": TI_MAX_TEXT, "max_answer_bytes": TI_MAX_ANSWER, "table_chunk": TI_CHUNK},
            memory_model="stateless across calls; within a call, the union-find forest of type variables",
            learning_rule="none (the constants' types are declared)",
            composition_inputs=("a program in the lambda calculus with lets", "the types of its primitives"),
            composition_outputs=("a principal type with a checkable typing derivation",
                                 "a minimal ill-typed subterm with its children's types"),
            evidence_type="exact_calculation",
            verification_method="independent substitution-based algorithm W re-derives the decision and the "
                                "principal type; the derivation is checked rule by rule by structural equality; a "
                                "refutation is re-checked as ill typed in its path context, minimal and the leftmost "
                                "descent",
            confidence_semantics="exact relative to the declared constants' types: a derivation is a proof of the "
                                 "type, a refutation a proof of ill typing; nothing is said about the program's "
                                 "runtime behaviour beyond type safety",
            resource_profile="near-linear unification for typable programs (exponential type sizes exist for "
                             "adversarial let chains, refused above the type-size cap); the descent re-types up to "
                             "depth x size nodes",
            latency_profile="milliseconds at native size; the descent adds a factor of the blame's depth",
            known_strengths=("principal types under let-polymorphism with a derivation any checker can confirm "
                             "without unification",
                             "a blame with a meaning: the smallest subterm ill typed on its own, not the place "
                             "unification order happened to fail",
                             "decides typability exactly (no false acceptance or rejection) within its language"),
            known_failure_modes=(
                "the language is a core calculus: no type classes, records, subtyping, higher-rank or dependent "
                "types, and no type annotations; real programs must be translated to it first",
                "the minimal ill-typed subterm may be large when the conflict is between distant parts (it is the "
                "smallest subterm containing both), and a program can have several; the leftmost one is reported",
                "adversarial let chains have exponentially large principal types; above the type-size cap it "
                "abstains (UNKNOWN)",
                "the answer must fit the cognition worker's output limit: a typing derivation for a large program "
                "with large types can exceed it, and then the genome abstains although the program is well typed",
                "measured only on generated programs over a fixed set of 14 constants"),
            counterindications=("languages with features outside the core calculus (type classes, subtyping, "
                                "higher-rank types)",
                                "questions about runtime behaviour rather than types",
                                "programs whose constants' types are not declared"),
            abstention_conditions=(f"a type above {TI_MAX_TYPE} nodes or {TI_MAX_TEXT} characters (UNKNOWN)",
                                   f"an answer above {TI_MAX_ANSWER} bytes (UNKNOWN)",
                                   "latency budget exhausted during the descent (UNKNOWN)",
                                   f"malformed request or a term above {TI_MAX_NODES} nodes (GenomeError)"),
            benchmark_suite="generated programs (mathematical instances, synthetic) over 14 polymorphic constants "
                            "(arithmetic, equality, lists, pairs, map, compose); regimes by seed mod 4: polymorphic "
                            "(a let-bound function used at two types; well typed), local clash (a literal replaced "
                            "by one of another type), nonlocal conflict (a lambda-bound variable used at two types "
                            "in different subterms), stress (a doubling let chain, well typed, or a self-application "
                            "under the occurs check); 12-900 nodes; truth by an independent algorithm W; quality 1 "
                            "for the principal type or a minimal blame, 0.5 for a less general type or a non-minimal "
                            "blame, -1 for a wrong decision, 0 for abstaining; " + _DEV,
            baseline="monomorphic inference: the same engine without let-generalisation, blaming the node where "
                     "unification failed",
            competitor="the industrial level-based (Remy/OCaml) principal-type inference without certificates, "
                       "blaming the node where unification failed, as a compiler's error message does",
            lineage=LINEAGE),
        solve=formal_type_solve, verify=formal_type_verify, instance=formal_type_instance, score=formal_type_score,
        baseline=formal_type_monomorphic, competitor=formal_type_compiler, subregion=formal_type_subregion,
        tolerance=1e-9,
        notes={"competitor": "no ML or Haskell compiler exists in the container, and no maintained Python library "
                             "implements let-polymorphic principal types with occurs check; the competitor is the "
                             "algorithm production ML compilers use, sharing the candidate's engine so the "
                             "comparison isolates certificates and the minimal blame",
               "score": "the blame dimension is part of the declared score: a compiler's blame is the node where "
                        "unification failed; quality 1 needs a subterm ill typed in its own path context whose "
                        "children are all well typed",
               "verifier": "an independent substitution-based algorithm W (immutable types, explicit "
                           "substitutions) shares no code with the union-find engine; the wire decoder and the "
                           "type-text parser/renderer are shared input/output plumbing, not inference",
               "disclosure_wire_format": "after the development runs, the canonical-path smoke test failed: the "
                                         "cognition path refuses requests nested deeper than 16 levels, and the "
                                         "nested JSON terms, types and derivation were deeper. Terms became a flat "
                                         "node table, types text, blames node indices and the derivation a shared "
                                         "type table plus per-node records (chunked to 500). The language, the "
                                         "arms, the generator's terms and the score are unchanged; the dev "
                                         "outcomes were re-run and are the same per seed"}),
]
