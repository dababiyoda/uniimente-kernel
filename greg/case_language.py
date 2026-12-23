"""Rulebook language 2 for a request-led case (greg/cases.py): rules over many items, needing only what decides them.

A rulebook opts in with ``"language": 2``. One without it is read by greg/cases.py exactly as before. Language 1 reads
one value per literal key, so the second case's rulebook had to be written out per schedule line, per draw and per
combination of approvals (docs/evidence/operational-slice/2026-11-12/RESULT-case-2.md). Language 2 adds:

* **Tables.** ``"tables": {"trip": {"document": "invoice", "id": "T-\\\\d+", "columns": {"miles": {"key": "miles",
  "type": "number"}}}}`` reads every ``<item id> <key>: <value>`` line of one document. ``id_type`` "number" makes the
  ids numbers, ``prefix`` is a word before every id (``draw 3 status``), and a column whose key is "" is the item's own
  line (``T-3: <value>``). A document that was read but lists no item is unknown, never an empty table, unless the rulebook says
  ``"may_be_empty": true``.
* **Iteration and lookup.** ``all(t.miles <= log[t.id].miles + 1 for t in trip if t.miles > 0)``; ``any``, ``sum``,
  ``count``, ``min`` and ``max`` read an iteration the same way; ``table[key].column`` looks a row up by value and
  ``key in table`` asks whether the document lists it.
* ``a if condition else b``; ``round(x, places)``, halves away from zero; ``date - date`` in days and ``date + days``;
  ``given(value, default)``: the default only where the document was read and is silent (an absent or unreadable
  document stays unknown); ``unknown("what is missing")``: the rulebook's own word that nothing on file settles it.
* **Named values.** ``"values": [{"name": "gross", "value": "sum(...)"}]``: computed once and shown in the packet.

* **Lists.** A fact of type ``list`` is ids separated by commas (``none`` is an empty one): ``for t in trips`` reads
  each, and ``trip[t].miles`` its row.
* ``sum_known(...)`` is ``sum`` over what is known alone: a lower bound where no item can be negative, so a limit that
  the known part already breaks is broken whatever is missing. It never stands in for the sum.
* **Contests.** ``"contested": {"ids": "contests", "table": "contest", "fact": "about", "positions": ["provider",
  "payer"], "settle": "payer"}``: a document that records which facts are contested, by their key as printed, and each
  party's position. The printed value is set aside, every rule is read once for each combination of positions, and one
  that is met on some and not on others is **disputed**. Every contest over one fact adds its positions. While the
  record itself cannot be read, no rule is decided. What the mission signed and what the body's own ledger counts are
  not a document's to contest.

**Unknowns** follow strong three-valued logic: ``x and y`` is false once either is known false, whatever is unknown
beside it, and is unknown (never true) while an unknown could still make it false. A condition therefore waits on
exactly the facts its outcome depends on, and no rule lists its needs. What a condition read is kept with it; where one
item decided it, only that item is.

A rulebook is checked whole when it is signed: every name, table, column and comparison of two kinds of value. It is
data; nothing here calls into Python beyond the functions listed.
"""
from __future__ import annotations

import ast
from datetime import date, timedelta
import decimal
from decimal import Decimal
from functools import lru_cache
import itertools
import re

from greg.capabilities import CapabilityError

FOLDS = ("all", "any", "sum", "count", "min", "max", "sum_known")     # read a list or an iteration
FUNCTIONS = FOLDS + ("abs", "date", "round", "given", "unknown")
MAX_CONDITION = 1200
MAX_POSITIONS = 64           # combinations of contested positions one condition is read under
TOO_LARGE = "the case is too large for the rulebook to be evaluated"
MAX_STEPS = 6_000_000        # evaluation steps of one assessment (Case): no document makes a rulebook run away
PRECISION = 64               # digits: every amount GREG reads (parse_amount) is summed and multiplied exactly
ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.BinOp, ast.Add, ast.Sub,
           ast.Mult, ast.Div, ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn,
           ast.Name, ast.Load, ast.Store, ast.Constant, ast.Call, ast.Tuple, ast.List, ast.IfExp, ast.Attribute,
           ast.Subscript, ast.GeneratorExp, ast.comprehension)


class Unknown:
    """A value the evidence does not settle, with everything it waits on. Never true, never false, never zero."""

    __slots__ = ("missing", "conflicts", "reasons", "silent")

    def __init__(self, missing=(), conflicts=(), reasons=(), silent=False):
        self.missing, self.conflicts, self.reasons = list(missing), list(conflicts), list(reasons)
        self.silent = silent        # every gap is a readable document that says nothing (given() may answer)


class Row:
    __slots__ = ("table", "key", "shown", "cells")

    def __init__(self, table, key, shown, cells):
        self.table, self.key, self.shown, self.cells = table, key, shown, cells


def _merge(unknowns) -> Unknown:
    missing, conflicts, reasons = {}, {}, {}
    for u in unknowns:
        missing.update({(m["fact"], m["document"], m["reason"]): m for m in u.missing})
        conflicts.update(dict.fromkeys(u.conflicts))
        reasons.update(dict.fromkeys(u.reasons))
    return Unknown(missing.values(), conflicts, reasons, all(u.silent for u in unknowns))


def _undecidable(reason: str) -> Unknown:
    return Unknown(reasons=[reason])


# -- signing: a rulebook is checked whole before any case is read ------------------------------------------------------

@lru_cache(maxsize=1024)
def _parse(source, where: str):
    if not isinstance(source, str) or not source.strip() or len(source) > MAX_CONDITION:
        raise CapabilityError(f"{where} is a nonblank expression of at most {MAX_CONDITION} characters")
    try:
        return ast.parse(source.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise CapabilityError(f"{where} does not parse: {exc}") from None


class _Checker:
    """The kind of value each expression yields, or CapabilityError. None: not fixed by the rulebook."""

    def __init__(self, book: dict):
        from greg.cases import KINDS
        self.kinds, self.facts, self.tables = KINDS, book["facts"], book.get("tables") or {}
        self.values: dict[str, str | None] = {}     # named values declared so far
        self.used: set[str] = set()                 # facts the rulebook reads

    def check(self, source, where: str, wants: str | None = None):
        self.where = where
        node = _parse(source, where)
        for part in ast.walk(node):
            if not isinstance(part, ALLOWED):
                self.refuse(f"uses {type(part).__name__}, outside the rulebook language")
        kind = self.kind(node, {})
        if wants and kind not in (None, wants):
            self.refuse(f"yields a {kind}, not a {wants}")
        return kind

    def refuse(self, why: str):
        raise CapabilityError(f"{self.where} {why}")

    def _row_table(self, node, scope):
        if isinstance(node, ast.Name) and str(scope.get(node.id, "")).startswith("row "):
            return scope[node.id][4:]
        if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id in self.tables:
            table = node.value.id
            self._same(self.kind(node.slice, scope), self.tables[table].get("id_type", "text"),
                       f"looks {table} up by")
            return table
        return None

    def _same(self, a, b, how: str):
        if a is not None and b is not None and a != b:
            self.refuse(f"{how} a {a} where a {b} is held")

    def _vocabulary(self, node, scope):
        from greg.cases import _key
        spec = None
        if isinstance(node, ast.Name) and node.id not in scope:
            spec = self.facts.get(node.id)
        elif isinstance(node, ast.Attribute) and node.attr != "id":
            table = self._row_table(node.value, scope)
            spec = self.tables[table]["columns"].get(node.attr) if table else None
        return {_key(v) for v in spec["values"]} if spec and "values" in spec else None

    def kind(self, node, scope):
        if isinstance(node, ast.Constant):
            if not isinstance(node.value, (str, int, float, bool, type(None))):
                self.refuse("holds a literal of an unsupported type")
            return None if node.value is None else "truth value" if isinstance(node.value, bool) else \
                "text" if isinstance(node.value, str) else "number"
        if isinstance(node, ast.Name):
            if node.id in scope:
                if str(scope[node.id]).startswith("row "):
                    self.refuse(f"uses the item {node.id!r} itself; name one of its columns")
                return scope[node.id]
            if node.id in self.values:
                return self.values[node.id]
            if node.id not in self.facts:
                self.refuse(f"reads {node.id!r}, which the rulebook does not declare")
            self.used.add(node.id)
            spec = self.facts[node.id]
            return "list" if spec.get("many") else self.kinds[spec["type"]]
        if isinstance(node, ast.Attribute):
            table = self._row_table(node.value, scope)
            if table is None:
                self.refuse(f"reads .{node.attr} of something that is not a table's item")
            if node.attr == "id":
                return self.tables[table].get("id_type", "text")
            if node.attr not in self.tables[table]["columns"]:
                self.refuse(f"reads {table}.{node.attr}, a column the rulebook does not declare")
            return self.kinds[self.tables[table]["columns"][node.attr]["type"]]
        if isinstance(node, ast.Subscript):
            self.refuse("looks up something that is not a declared table, or names no column of the row it finds")
        if isinstance(node, (ast.List, ast.Tuple)):
            for element in node.elts:
                self.kind(element, scope)
            return "list"
        if isinstance(node, ast.BoolOp):
            for value in node.values:
                self._same(self.kind(value, scope), "truth value", "combines with and/or")
            return "truth value"
        if isinstance(node, ast.UnaryOp):
            wanted = "truth value" if isinstance(node.op, ast.Not) else "number"
            self._same(self.kind(node.operand, scope), wanted, "applies 'not' or '-' to")
            return wanted
        if isinstance(node, ast.IfExp):
            self._same(self.kind(node.test, scope), "truth value", "chooses by")
            a, b = self.kind(node.body, scope), self.kind(node.orelse, scope)
            self._same(a, b, "chooses between")
            return a if a is not None else b
        if isinstance(node, ast.BinOp):
            a, b = self.kind(node.left, scope), self.kind(node.right, scope)
            if isinstance(node.op, ast.Sub) and a == b == "date":
                return "number"
            if isinstance(node.op, (ast.Add, ast.Sub)) and a == "date":
                self._same(b, "number", "moves a date by")
                return "date"
            self._same(a, "number", "computes with")
            self._same(b, "number", "computes with")
            return "number"
        if isinstance(node, ast.Compare):
            return self._comparison(node, scope)
        if isinstance(node, ast.Call):
            return self._call(node, scope)
        return self.refuse(f"uses {type(node).__name__} outside all, any, sum, count, min or max")

    def _comparison(self, node, scope):
        from greg.cases import _key
        left = node.left
        for op, right in zip(node.ops, node.comparators):
            for fact, other in ((left, right), (right, left)):
                vocabulary = self._vocabulary(fact, scope)
                for literal in (other.elts if isinstance(other, (ast.List, ast.Tuple)) else [other]) \
                        if vocabulary is not None else []:
                    if isinstance(literal, ast.Constant) and isinstance(literal.value, str) \
                            and _key(literal.value) not in vocabulary:
                        self.refuse(f"compares with {literal.value!r}, which is not one of the values it declares")
            a = self.kind(left, scope)
            if isinstance(op, (ast.In, ast.NotIn)):
                if isinstance(right, ast.Name) and right.id in self.tables and right.id not in scope:
                    self._same(a, self.tables[right.id].get("id_type", "text"), f"looks in {right.id} for")
                else:
                    self._same(self.kind(right, scope), "list", "looks in")
                    for element in right.elts if isinstance(right, (ast.List, ast.Tuple)) else []:
                        self._same(a, self.kind(element, scope), "looks for")
            else:
                b = self.kind(right, scope)
                self._same(a, b, "compares")
                if not isinstance(op, (ast.Eq, ast.NotEq)) and (a or b) in ("text", "truth value", "list"):
                    self.refuse(f"orders a {a or b}; only numbers and dates have an order")
            left = right
        return "truth value"

    def _call(self, node, scope):
        if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS or node.keywords:
            self.refuse(f"calls something other than {', '.join(FUNCTIONS)}")
        name, args = node.func.id, node.args
        if len(args) != (2 if name in ("round", "given") else 1) or any(isinstance(a, ast.Starred) for a in args):
            self.refuse(f"gives {name}() the wrong number of values")
        if name in FOLDS:
            kind = self._fold_kind(name, args[0], scope)
            if name in ("all", "any"):
                self._same(kind, "truth value", f"gives {name}()")
                return "truth value"
            if name == "count":
                return "number"
            if name in ("sum", "sum_known"):
                self._same(kind, "number", "sums")
                return "number"
            if kind in ("text", "truth value"):
                self.refuse(f"orders a {kind}; only numbers and dates have an order")
            return kind
        if name == "unknown":
            if not isinstance(args[0], ast.Constant) or not isinstance(args[0].value, str) or not args[0].value.strip():
                self.refuse("names what is missing with something other than a literal text")
            return None
        if name == "date":
            self._same(self.kind(args[0], scope), "text", "reads as a date")
            return "date"
        if name == "abs":
            self._same(self.kind(args[0], scope), "number", "takes the size of")
            return "number"
        if name == "round":
            self._same(self.kind(args[0], scope), "number", "rounds")
            if not isinstance(args[1], ast.Constant) or type(args[1].value) is not int or not 0 <= args[1].value <= 9:
                self.refuse("rounds to a number of places that is not a literal from 0 to 9")
            return "number"
        a, b = self.kind(args[0], scope), self.kind(args[1], scope)
        self._same(a, b, "gives as a default")
        return a if a is not None else b

    def _element(self, node):
        spec = self.facts.get(node.id) if isinstance(node, ast.Name) else None
        return None if spec is None else "text" if spec["type"] == "list" else self.kinds[spec["type"]]

    def _fold_kind(self, name, node, scope):
        if not isinstance(node, ast.GeneratorExp):
            if isinstance(node, ast.Name) and node.id in self.tables and node.id not in scope:
                if name != "count":
                    self.refuse(f"gives {name}() a whole table; only count() takes one")
                return None
            self._same(self.kind(node, scope), "list", f"gives {name}()")
            return self._element(node)
        if len(node.generators) != 1 or node.generators[0].is_async:
            self.refuse("iterates over more than one list at once; nest all, any, sum or count instead")
        loop = node.generators[0]
        if not isinstance(loop.target, ast.Name):
            self.refuse("names more than one variable per item")
        variable = loop.target.id
        if variable in scope or variable in self.facts or variable in self.tables or variable in self.values:
            self.refuse(f"reuses the name {variable!r} for an item")
        if isinstance(loop.iter, ast.Name) and loop.iter.id in self.tables and loop.iter.id not in scope:
            inner = {**scope, variable: "row " + loop.iter.id}
        else:
            self._same(self.kind(loop.iter, scope), "list", "iterates over")
            inner = {**scope, variable: self._element(loop.iter)}
        for condition in loop.ifs:
            self._same(self.kind(condition, inner), "truth value", "keeps items by")
        if name == "count" and isinstance(node.elt, ast.Name) and node.elt.id == variable:
            return None
        return self.kind(node.elt, inner)


def check_book(book: dict) -> set[str]:
    """Check a language-2 rulebook's tables, named values and conditions; the facts its conditions read."""
    from greg.cases import NAME, TYPES, _key
    tables = book.get("tables") or {}
    if not isinstance(tables, dict):
        raise CapabilityError("the rulebook's tables are an object")
    for name, spec in tables.items():
        where = f"table {name!r}"
        if not NAME.fullmatch(name) or name in book["facts"] or name in FUNCTIONS or not isinstance(spec, dict):
            raise CapabilityError(f"{where} has a short lowercase name that no fact or function has")
        if spec.get("document") not in book["documents"]:
            raise CapabilityError(f"{where} names one of the rulebook's documents")
        if spec.get("id_type", "text") not in ("text", "number"):
            raise CapabilityError(f"{where}: id_type is text or number")
        try:
            groups = re.compile(spec["id"]).groups
        except (KeyError, TypeError, re.error):
            raise CapabilityError(f"{where} says which item ids it lists (id: a regular expression)") from None
        if groups:
            raise CapabilityError(f"{where}: its id pattern has no groups")
        if not isinstance(spec.get("prefix", ""), str):
            raise CapabilityError(f"{where}: its prefix is a text")
        columns = spec.get("columns")
        if not isinstance(columns, dict) or not columns:
            raise CapabilityError(f"{where} declares its columns")
        keys = [_key(col["key"]) for col in columns.values() if isinstance(col, dict) and isinstance(col.get("key"), str)]
        if len(set(keys)) != len(keys):
            raise CapabilityError(f"{where}: two columns read the same key")
        for column, col in columns.items():
            if not NAME.fullmatch(column) or column == "id" or not isinstance(col, dict) \
                    or col.get("type") not in TYPES or not isinstance(col.get("key"), str):
                raise CapabilityError(f"{where}: column {column!r} has a short lowercase name, a key and a type in "
                                      f"{TYPES}")
            check_shape(f"{where} column {column!r}", col)
    checker = _Checker(book)
    for fact in book["facts"]:
        if fact in FUNCTIONS:
            raise CapabilityError(f"fact {fact!r} has the name of a function")
    named = book.get("values") or []
    if not isinstance(named, list):
        raise CapabilityError("the rulebook's values are a list, each read after the ones before it")
    for item in named:
        name = (item or {}).get("name")
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in book["facts"] or name in tables \
                or name in checker.values or name in FUNCTIONS:
            raise CapabilityError("every named value has its own short lowercase name")
        kind = checker.check(item.get("value"), f"value {name}")
        if kind == "list":
            raise CapabilityError(f"value {name} yields a list; name a single value")
        checker.values[name] = kind
    rules = {r["id"] for r in book["rules"]}
    for group, where in ((book["rules"], "rule"), (book.get("disputes") or [], "dispute")):
        for item in group:
            if "needs" in item:
                raise CapabilityError(f"{where} {item['id']} lists needs; language 2 reads them from its condition")
            checker.check(item.get("condition"), f"{where} {item['id']}", "truth value")
            if where == "dispute" and "rule" in item and item["rule"] not in rules:
                raise CapabilityError(f"dispute {item['id']} names a rule the rulebook does not have")
    for field in ("acceptance", "duplicate"):
        if field in book:
            if not isinstance(book[field], dict) or "needs" in book[field]:
                raise CapabilityError(f"the rulebook's {field} is an object with a condition and no needs")
            checker.check(book[field].get("condition"), field, "truth value")
    if "contested" in book:
        spec = book["contested"]
        columns = (tables.get((spec if isinstance(spec, dict) else {}).get("table")) or {}).get("columns") or {}
        if not columns or book["facts"].get(spec.get("ids"), {}).get("type") != "list" or spec.get("fact") not in columns \
                or not isinstance(spec.get("positions"), list) or len(spec["positions"]) < 2 \
                or not set(spec["positions"]) <= set(columns) or spec.get("settle") not in spec["positions"] \
                or any(columns[c]["type"] != "text" for c in [spec["fact"], *spec["positions"]]):
            raise CapabilityError("contested names a list fact (ids), a table, its text columns for the fact and for at "
                                  "least two positions, and the position a settlement reads (settle)")
        checker.used.add(spec["ids"])
    return checker.used


def check_shape(where: str, spec: dict) -> None:
    """The optional pattern and values of a fact or a column."""
    if "pattern" in spec:
        try:
            re.compile(spec["pattern"])
        except (re.error, TypeError):
            raise CapabilityError(f"{where}: pattern is not a regular expression") from None
    if "values" in spec and (spec["type"] != "text" or not isinstance(spec["values"], list) or not spec["values"]
                             or not all(isinstance(v, str) and v.strip() for v in spec["values"])):
        raise CapabilityError(f"{where}: values is a nonempty list of the texts a text value may take")


# -- reading tables ----------------------------------------------------------------------------------------------------

def _item(spec: dict) -> re.Pattern:
    """A table's line key: prefix, item id, column key."""
    prefix = "".join(re.escape(word) + r"\s+" for word in spec.get("prefix", "").split())
    return re.compile(rf"{prefix}(?P<id>{spec['id']})(?:\s+(?P<key>.+))?", re.IGNORECASE)


def read_tables(book: dict, docs: dict) -> dict:
    """Every declared table as its document gives it: rows by id, each cell a value or unknown, with its line."""
    from greg.cases import _key, _parse as parse_value, _same_key, key_line
    out = {}
    for name, spec in (book.get("tables") or {}).items():
        doc = docs[spec["document"]]
        table = {"document": spec["document"], "file": doc["file"], "rows": {}}
        out[name] = table
        if doc["state"] == "absent":
            table.update({"state": "absent"} if not doc["required"] else
                         {"state": "unknown", "reason": f"{doc['file']} is not on file"})
            continue
        if doc["state"] != "read":
            table.update(state="unknown", reason=f"{doc['file']}: {doc['reason']}")
            continue
        table["state"] = "read"
        item = _item(spec)
        keys = {_key(col["key"]): column for column, col in spec["columns"].items()}
        for number, line in enumerate(doc["text"].splitlines(), 1):
            found = key_line(line, longest=len(line))      # a long id is still an item of the list
            named = item.fullmatch(" ".join(found[0].split())) if found else None
            column = keys.get(_key(named.group("key") or "")) if named else None
            if column is None:
                continue
            identity, why = parse_value({"type": spec.get("id_type", "text")}, named.group("id"))
            if why:
                continue        # an id pattern that lets a non-number through where ids are numbers
            row = table["rows"].setdefault(_same_key(identity), {"id": identity, "cells": {}})
            value, why = parse_value(spec["columns"][column], found[1])
            cell = {"state": "unknown", "line": number, "text": found[1][:60],
                    "reason": f"{doc['file']} line {number}: {why}"} if why else \
                {"state": "value", "value": value, "line": number}
            before = row["cells"].get(column)
            if before is not None and not (before["state"] == cell["state"] == "value"
                                           and _same_key(before["value"]) == _same_key(value)):
                cell = {"state": "unknown", "line": number, "reason": f"{doc['file']} states it more than once and not "
                        f"the same way (lines {before['line']} and {number})"}
            row["cells"][column] = cell
        if not table["rows"] and not spec.get("may_be_empty"):
            table.update(state="unknown", reason=f"{doc['file']} lists no item of {name}")
    return out


def shown_tables(tables: dict) -> dict:
    """The tables as an assessment records them: plain JSON values."""
    from greg.cases import _shown
    return {name: {**{k: v for k, v in t.items() if k != "rows"},
                   "rows": {str(_shown(r["id"])): {c: ({**cell, "value": _shown(cell["value"])} if cell["state"] == "value"
                                                      else cell) for c, cell in r["cells"].items()}
                            for r in t["rows"].values()}} for name, t in tables.items()}


# -- evaluation --------------------------------------------------------------------------------------------------------

class Reading:
    """One case read against one language-2 rulebook. Every evaluation returns (value or Unknown, what it read)."""

    def __init__(self, book: dict, facts: dict, tables: dict, fixed: dict | None = None):
        self.book, self.facts, self.tables, self.fixed = book, facts, tables, fixed or {}
        self.named = {v["name"]: _parse(v["value"], v["name"]) for v in book.get("values") or []}
        self.cache: dict = {}
        self.rows: dict = {}
        self.steps, self.limit = 0, MAX_STEPS
        self.contested: set = set()         # every place a contest can fix
        self.touched: set = set()           # those this reading's last evaluation looked at

    def evaluate(self, condition: str) -> dict:
        """A condition as greg/cases.py reports one: met, not_met, or unknown with exactly what it waits on."""
        with decimal.localcontext(prec=PRECISION):
            value, reads = self._ev(_parse(condition, "condition"), {})
        if self.steps > self.limit:         # a fold cut short is not an answer, whatever it came to
            value = _undecidable(TOO_LARGE)
        if not isinstance(value, (bool, Unknown)):
            value = _undecidable("the condition does not yield true or false")
        if isinstance(value, Unknown):
            out = {"state": "unknown", "facts_used": reads, "missing": value.missing, "conflicts": value.conflicts}
            return {**out, "reason": ("the condition cannot be decided on these facts: "
                                      + "; ".join(value.reasons))[:300]} if value.reasons else out
        absent = [{"fact": f, "documents": sorted(self.facts[f]["sources"])} for f, seen in reads.items()
                  if seen is None and f in self.facts]
        return {"state": "met" if value else "not_met", "facts_used": reads, **({"absent": absent} if absent else {})}

    def values(self) -> list:
        """The rulebook's named values, for the packet: what each came to, or what it waits on."""
        from greg.cases import _shown
        out = []
        for item in self.book.get("values") or []:
            value, _ = self._named(item["name"])
            out.append({"name": item["name"], "description": item.get("description", ""),
                        **({"state": "unknown", "reason": "; ".join(
                            [f"{m['fact']} from {m['document']}: {m['reason']}" for m in value.missing]
                            + [f"{c}: documents disagree" for c in value.conflicts] + value.reasons)[:600]}
                           if isinstance(value, Unknown) else {"state": "known", "value": _shown(value)})})
        return out

    def _named(self, name):
        if name not in self.cache:
            before, self.touched = self.touched, set()
            with decimal.localcontext(prec=PRECISION):
                value = self._ev(self.named[name], {})
            touched, self.touched = self.touched, self.touched | before
            if self.steps > self.limit:     # out of steps, not an answer: the next condition reads it again
                return _undecidable(TOO_LARGE), value[1]
            self.cache[name] = (*value, touched)
        value, reads, touched = self.cache[name]
        self.touched = self.touched | touched
        return value, reads

    def _fact(self, name):
        from greg.cases import _shown
        if name in self.contested:
            self.touched.add(name)
        if name in self.fixed:
            value = self.fixed[name]
            return value, {} if isinstance(value, Unknown) else {name: _shown(value)}
        record = self.facts[name]
        if record["state"] == "conflict":
            return Unknown(conflicts=[name]), {}
        if record["state"] == "unknown" or record.get("unknown"):
            silent = all(record["sources"][k]["state"] == "silent" for k in record["unknown"])
            return Unknown([{"fact": name, "document": k, "reason": why} for k, why in record["unknown"].items()],
                           silent=silent), {}
        values = [v["value"] for s in record["sources"].values() if s["state"] == "value" for v in s["values"]]
        if record["many"]:
            self.steps += len(values)       # a list is copied and shown whole each time it is read
            return values, {name: [_shown(v) for v in values]}
        value = values[0] if values else None
        self.steps += len(value) if isinstance(value, list) else 0
        return value, {name: _shown(value)}

    def _rows(self, name):
        """The table's rows by key, or Unknown when its document cannot say. An optional document not on file lists none."""
        table = self.tables[name]
        if table["state"] == "unknown":
            return Unknown([{"fact": name, "document": table["document"], "reason": table["reason"]}])
        if name not in self.rows:
            self.rows[name] = {key: Row(name, key, r["id"], r["cells"]) for key, r in table["rows"].items()}
        return self.rows[name]

    def _row(self, node, scope):
        """(Row or Unknown, reads) for ``item`` or ``table[key]``."""
        if isinstance(node, ast.Name):
            return scope[node.id], {}
        from greg.cases import _same_key, _shown
        name = node.value.id
        key, reads = self._ev(node.slice, scope)
        rows = self._rows(name)
        if isinstance(key, Unknown) or isinstance(rows, Unknown):
            return self._merge([u for u in (key, rows) if isinstance(u, Unknown)]), reads
        return rows.get(_same_key(key)) or Row(name, None, _shown(key), {}), reads

    def _column(self, node, scope):
        from greg.cases import _shown
        row, reads = self._row(node.value, scope)
        if isinstance(row, Unknown):
            return row, reads
        table = self.tables[row.table]
        if node.attr == "id":
            return (row.shown, reads) if row.key is not None else \
                (Unknown([{"fact": f"{row.table}[{_shown(row.shown)}]", "document": table["document"],
                           "reason": f"{table['file']} does not list it"}], silent=table["state"] == "read"), reads)
        label = f"{row.table}[{_shown(row.shown)}].{node.attr}"
        if (at := (row.table, row.key, node.attr)) in self.contested:
            self.touched.add(at)
        if at in self.fixed:
            value = self.fixed[at]
            return value, reads if isinstance(value, Unknown) else {**reads, label: _shown(value)}
        cell = row.cells.get(node.attr)
        if cell is None:
            key = self.book["tables"][row.table]["columns"][node.attr]["key"]
            why = "is not on file" if table["state"] == "absent" else f"has no '{_shown(row.shown)} {key}' line"
            return Unknown([{"fact": label, "document": table["document"], "reason": f"{table['file']} {why}"}],
                           silent=table["state"] == "read"), reads
        if cell["state"] == "unknown":
            return Unknown([{"fact": label, "document": table["document"], "reason": cell["reason"]}]), reads
        return cell["value"], {**reads, label: _shown(cell["value"])}

    def _merge(self, unknowns) -> Unknown:
        """Everything several unknowns wait on. Its length is charged as steps: merging it again for every item of a
        long document is work the document chose."""
        self.steps += sum(len(u.missing) + len(u.conflicts) + len(u.reasons) for u in unknowns)
        return _merge(unknowns)

    def _ev(self, node, scope):
        self.steps += 1
        if self.steps > self.limit:
            return _undecidable(TOO_LARGE), {}
        try:
            return getattr(self, "_" + type(node).__name__.lower())(node, scope)
        except (ArithmeticError, decimal.DecimalException, ValueError, TypeError) as exc:
            return _undecidable(f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__), {}

    def _strict(self, nodes, scope):
        """(values, reads) of operands that are all needed, or (Unknown, reads) with everything they wait on."""
        seen = [self._ev(n, scope) for n in nodes]
        reads = {k: v for _, r in seen for k, v in r.items()}
        unknown = [v for v, _ in seen if isinstance(v, Unknown)]
        return (self._merge(unknown) if unknown else [v for v, _ in seen]), reads

    def _constant(self, node, scope):
        value = node.value
        return (Decimal(str(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else value), {}

    def _name(self, node, scope):
        if node.id in scope:
            return scope[node.id], {}
        if node.id in self.named:
            from greg.cases import _shown
            value, _ = self._named(node.id)
            return value, {} if isinstance(value, Unknown) else {node.id: _shown(value)}
        return self._fact(node.id)

    def _attribute(self, node, scope):
        return self._column(node, scope)

    def _list(self, node, scope):
        return self._strict(node.elts, scope)

    _tuple = _list

    def _junction(self, seen, dominant: bool):
        """and/all (dominant False) and or/any (dominant True) over (value, reads) pairs, three-valued. What decided
        it is what it read: the items that settle it alone, not every item that agreed."""
        settled = [r for v, r in seen if v is dominant]
        if settled:
            return dominant, {k: v for r in settled for k, v in r.items()}
        reads = {k: v for _, r in seen for k, v in r.items()}
        unknown = [v if isinstance(v, Unknown) else _undecidable("'and', 'or' and 'not' need truth values")
                   for v, _ in seen if not isinstance(v, bool)]
        return (self._merge(unknown) if unknown else not dominant), reads

    def _boolop(self, node, scope):
        dominant, seen = isinstance(node.op, ast.Or), []
        for value in node.values:           # the first operand that settles it is what it read
            seen.append(self._ev(value, scope))
            if seen[-1][0] is dominant:
                break
        return self._junction(seen, dominant)

    def _unaryop(self, node, scope):
        from greg.cases import _number
        value, reads = self._ev(node.operand, scope)
        if isinstance(value, Unknown):
            return value, reads
        if isinstance(node.op, ast.Not):
            return (not value) if isinstance(value, bool) else _undecidable("'not' needs a truth value"), reads
        return self._guard(lambda: -_number(value)), reads

    @staticmethod
    def _guard(compute):
        """A computation two kinds of value cannot carry out is undecidable, never false."""
        from greg.cases import _Undecidable
        try:
            return compute()
        except _Undecidable as exc:
            return _undecidable(str(exc))

    def _ifexp(self, node, scope):
        test, reads = self._ev(node.test, scope)
        if not isinstance(test, bool):
            return (test if isinstance(test, Unknown) else _undecidable("'if' needs a truth value")), reads
        value, more = self._ev(node.body if test else node.orelse, scope)
        return value, {**reads, **more}

    def _binop(self, node, scope):
        from greg.cases import _number
        values, reads = self._strict([node.left, node.right], scope)
        if isinstance(values, Unknown):
            return values, reads
        a, b = values
        if isinstance(a, date) and isinstance(b, date) and isinstance(node.op, ast.Sub):
            return Decimal((a - b).days), reads
        if isinstance(a, date) and isinstance(node.op, (ast.Add, ast.Sub)) and isinstance(b, Decimal):
            if b != b.to_integral_value():
                return _undecidable("a date moves by whole days"), reads
            return a + timedelta(days=int(b) if isinstance(node.op, ast.Add) else -int(b)), reads
        compute = {ast.Add: lambda x, y: x + y, ast.Sub: lambda x, y: x - y, ast.Mult: lambda x, y: x * y,
                   ast.Div: lambda x, y: x / y}[type(node.op)]
        return self._guard(lambda: compute(_number(a), _number(b))), reads

    def _compare(self, node, scope):
        from greg.cases import _compare, _same_key
        pairs, left = [], node.left
        for op, right in zip(node.ops, node.comparators):
            if isinstance(op, (ast.In, ast.NotIn)) and isinstance(right, ast.Name) and right.id in self.tables \
                    and right.id not in scope:
                key, reads = self._ev(left, scope)
                rows = self._rows(right.id)
                unknown = [u for u in (key, rows) if isinstance(u, Unknown)]
                if unknown:
                    pairs.append((self._merge(unknown), reads))
                else:
                    held = _same_key(key) in rows
                    pairs.append((held is isinstance(op, ast.In), {**reads, f"{right.id} lists it": held}))
            else:
                values, reads = self._strict([left, right], scope)
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(values, list) and isinstance(values[1], list):
                    self.steps += len(values[1])        # membership compares with every item
                pairs.append((values if isinstance(values, Unknown) else
                              self._guard(lambda o=op, v=values: _compare(o, v[0], v[1])), reads))
            left = right
        return self._junction(pairs, False)

    def _call(self, node, scope):
        from greg.cases import _number
        name, args = node.func.id, node.args
        if name in FOLDS:
            return self._fold(name, args[0], scope)
        value, reads = self._ev(args[0], scope)
        if name == "unknown":
            return Unknown([{"fact": value, "document": "the case", "reason": "nothing on file is it"}]), {}
        if name == "given":
            if isinstance(value, Unknown) and value.silent and not value.conflicts and not value.reasons:
                default, more = self._ev(args[1], scope)
                return default, {**reads, **more}
            return value, reads
        if isinstance(value, Unknown):
            return value, reads
        if name == "date":
            return date.fromisoformat(value), reads
        if name == "abs":
            return self._guard(lambda: abs(_number(value))), reads
        return self._guard(lambda: _number(value).quantize(Decimal(1).scaleb(-args[1].value),
                                                            rounding=decimal.ROUND_HALF_UP)), reads

    def _fold(self, name, node, scope):
        """all, any, sum, count, min or max over a list, a table or an iteration. An item whose filter is unknown
        leaves sum, count, min and max unknown; all and any still decide where the item cannot matter."""
        from greg.cases import _number
        if isinstance(node, ast.GeneratorExp):
            loop = node.generators[0]
            source, over = loop.iter, loop.target.id
        else:
            source, loop, over = node, None, None
        if isinstance(source, ast.Name) and source.id in self.tables and source.id not in scope:
            items, reads = self._rows(source.id), {}
            items = items if isinstance(items, Unknown) else list(items.values())
        elif name == "sum_known" and isinstance(source, (ast.List, ast.Tuple)):
            items, reads = [], {}
            for element in source.elts:
                value, why = self._ev(element, scope)
                if not isinstance(value, Unknown):
                    items.append(value)
                    reads.update(why)
        else:
            items, reads = self._ev(source, scope)
        if isinstance(items, Unknown):
            return (Decimal(0), {}) if name == "sum_known" else (items, reads)
        if not isinstance(items, list):
            return _undecidable(f"{name}() takes a list"), reads
        self.steps += len(items)
        seen = []
        for item in items:
            if loop is None:
                seen.append((True, {}, (item, {})))
                continue
            inner = {**scope, over: item}
            kept, why = self._junction([self._ev(c, inner) for c in loop.ifs], False) if loop.ifs else (True, {})
            if kept is False and name not in ("all", "any"):
                reads.update(why)
                continue
            counted = name == "count" and isinstance(node.elt, ast.Name) and node.elt.id == over
            seen.append((kept, why, (True, {}) if counted or kept is False else self._ev(node.elt, inner)))
        if name in ("all", "any"):
            dominant = name == "any"
            pairs = [(not dominant, why) if kept is False else
                     # kept and body (any), or not kept or body (all): an unknown filter matters only where the body
                     # would settle it
                     self._junction([(kept, why), body] if dominant else
                                    [(not kept if isinstance(kept, bool) else kept, why), body], not dominant)
                     for kept, why, body in seen]
            value, used = self._junction(pairs, dominant)
            return value, {**reads, **used}
        if name == "sum_known":
            seen = [s for s in seen if not isinstance(s[0], Unknown) and not isinstance(s[2][0], Unknown)]
        for _, why, (_, used) in seen:
            reads.update({**why, **used})
        unknown = [k for k, _, _ in seen if isinstance(k, Unknown)] + \
            ([] if name == "count" else [b for _, _, (b, _) in seen if isinstance(b, Unknown)])
        if unknown:
            return self._merge(unknown), reads
        if name == "count":
            return Decimal(len(seen)), reads
        values = [b for _, _, (b, _) in seen]
        if name in ("sum", "sum_known"):
            return self._guard(lambda: sum((_number(v) for v in values), Decimal(0))), reads
        if not values:
            return _undecidable(f"{name}() of an empty list"), reads
        if not all(isinstance(v, date) for v in values):
            return self._guard(lambda: (min if name == "min" else max)([_number(v) for v in values])), reads
        return (min if name == "min" else max)(values), reads


class Case:
    """The case under every recorded position of its contested facts. Each condition is read once for each combination
    of the contests its outcome can turn on, and no more. Every condition is guaranteed an equal share of one budget of
    steps, and may use what the conditions before it left."""

    def __init__(self, book: dict, facts: dict, tables: dict):
        self.book, self.facts, self.tables = book, facts, tables
        self.contested, self.blocked, self.sides = [], None, []
        self.settled: dict = {}             # the position a settlement reads, by place
        base = Reading(book, facts, tables)
        if "contested" in book:
            self.sides = self._contests(base)
        self.places = {at: n for n, side in enumerate(self.sides) for at in side[0]}
        self.readings: dict = {}
        conditions = len(book["rules"]) + len(book.get("disputes") or []) + len(book.get("values") or []) + 2
        self.spent, self.waiting, self.share = 0, conditions, max(MAX_STEPS // conditions, 1)
        self.final = self._reading(self.settled)

    def _reading(self, fixed: dict) -> Reading:
        reading = Reading(self.book, self.facts, self.tables, fixed)
        reading.contested, reading.limit = set(self.places), self.share
        return reading

    def _contests(self, base: Reading) -> list:
        """The contested facts with every position recorded for each, parsed as the fact it is about. An entry that
        names nothing the rulebook reads is kept as disregarded; one whose subject cannot be read blocks every rule."""
        from greg.cases import _key, _parse as parse_value, _same_key, _shown
        spec, contests = self.book["contested"], []
        table, places = self.tables[spec["table"]], self._places()
        ids, _ = base._fact(spec["ids"])
        if isinstance(ids, Unknown):
            self.blocked = ids
            return []
        for identity in dict.fromkeys(ids or []):
            row = base._rows(spec["table"])
            row = row if isinstance(row, Unknown) else row.get(_same_key(identity))
            cells = {c: self._cell(table, spec["table"], identity, row, c) for c in [spec["fact"], *spec["positions"]]}
            about = cells[spec["fact"]]
            if isinstance(about, Unknown):
                self.blocked = about
                return []
            named = places.get(_key(about), []) + self._cells(about)
            found = [(at, d) for at, d in named if d["type"] != "list" and not d.get("many")]
            entry = {"id": identity, "fact": about, "positions": {
                c: "not known" if isinstance(cells[c], Unknown) else _shown(cells[c]) for c in spec["positions"]} if found else {}}
            self.contested.append(entry if found else {**entry, "disregarded": "disregarded: a list cannot be contested, "
                              "only a fact with one value" if named else "disregarded: it names nothing on file that the "
                              "rulebook reads from a document"})
            if not found:
                continue
            contest = []
            for column in spec["positions"]:
                option = {}
                for at, declared in found:
                    value = cells[column]
                    if not isinstance(value, Unknown):
                        parsed, why = parse_value(declared, value)
                        value = parsed if why is None else Unknown([{
                            "fact": f"{spec['table']}[{identity}].{column}", "document": table["document"], "reason": why}])
                    option[at] = value
                    if column == spec["settle"]:
                        before = self.settled.get(at, value)
                        self.settled[at] = before if isinstance(before, Unknown) else value if isinstance(value, Unknown) \
                            or _same_key(before) == _same_key(value) else _undecidable(
                                f"two contests over '{about}' settle on different values")
                contest.append(option)
            contests.append(contest)
        return self._pooled(contests)

    @staticmethod
    def _pooled(contests: list) -> list:
        """The sides to read every combination of, each a list of options {place: position}. Contests over exactly the
        same places are one side. Where contests share some places and not others, each place is a side of its own with
        every position recorded for it: every combination of recorded positions is then read, and none that holds a
        printed value a contest set aside."""
        groups: dict = {}
        for contest in contests:
            groups.setdefault(frozenset(contest[0]), []).extend(contest)
        apart = [set(places) for places in groups if any(places != other and places & other for other in groups)]
        apart = set().union(*apart)
        sides = [options for places, options in groups.items() if not places & apart]
        for at in sorted(apart, key=str):
            sides.append([{at: option[at]} for options in groups.values() for option in options if at in option])
        return sides

    @staticmethod
    def _cell(table: dict, name: str, identity: str, row, column: str):
        if isinstance(row, Unknown):
            return row
        cell = row.cells.get(column) if row is not None else None
        if cell is not None and cell["state"] == "value":
            return cell["value"]
        return Unknown([{"fact": f"{name}[{identity}].{column}", "document": table["document"],
                         "reason": cell["reason"] if cell else f"{table['file']} does not give it"}])

    def _places(self) -> dict:
        """Each fact a document can contest, by its key as printed. What the mission signed
        and what the body's own ledger counts are not a document's to contest."""
        from greg.cases import BUILTIN, _key
        out: dict = {}
        for name, spec in self.book["facts"].items():
            if not set(spec["from"]) & set(BUILTIN):
                for key in {_key(k) for k in spec["from"].values()}:
                    out.setdefault(key, []).append((name, spec))
        return out

    def _cells(self, about: str) -> list:
        """The table cells a printed line key names, its id read as the table reads ids ("draw 03" is draw 3)."""
        from greg.cases import _key, _parse as parse_value, _same_key
        out = []
        for name, spec in self.book["tables"].items():
            named = _item(spec).fullmatch(" ".join(about.split()))
            column = named and next((c for c, d in spec["columns"].items()
                                     if _key(d["key"]) == _key(named.group("key") or "")), None)
            if column:
                identity, why = parse_value({"type": spec.get("id_type", "text")}, named.group("id"))
                if why is None and _same_key(identity) in self.tables[name]["rows"]:
                    out.append(((name, _same_key(identity), column), spec["columns"][column]))
        return out

    def evaluate(self, condition: str) -> dict:
        if self.blocked is not None:
            b = self.blocked
            return {"state": "unknown", "facts_used": {}, "missing": b.missing, "conflicts": b.conflicts,
                    **({"reason": "; ".join(b.reasons)[:300]} if b.reasons else {})}
        self.waiting = max(self.waiting - 1, 0)
        allowed = max(MAX_STEPS - self.spent - self.share * self.waiting, self.share)
        turns_on: list[int] = []            # the contests this condition looked at so far
        spent = 0
        while True:
            seen, touched = [], set(turns_on)
            combinations = 1
            for n in turns_on:
                combinations *= len(self.sides[n])
            if combinations > MAX_POSITIONS:
                self.spent += spent
                return self._too_many(f"it turns on {len(turns_on)} contests, too many to read every combination of positions")
            for picked in itertools.product(*[range(len(self.sides[n])) for n in turns_on]):
                chosen = dict(zip(turns_on, picked))
                name = tuple(chosen.get(n, 0) for n in range(len(self.sides)))
                if name not in self.readings:
                    self.readings[name] = self._reading({at: value for side, k in zip(self.sides, name)
                                                         for at, value in side[k].items()})
                reading = self.readings[name]
                reading.steps, reading.limit, reading.touched = 0, allowed - spent, set()
                seen.append(reading.evaluate(condition))
                spent += reading.steps
                touched |= {self.places[at] for at in reading.touched}
            if touched == set(turns_on):
                self.spent += spent
                return self._agree(seen)
            turns_on = sorted(touched)

    @staticmethod
    def _too_many(why: str) -> dict:
        return {"state": "unknown", "facts_used": {}, "missing": [], "conflicts": [],
                "reason": f"the condition cannot be decided on these facts: {why}"}

    @staticmethod
    def _agree(seen: list) -> dict:
        by = {s["state"]: s for s in reversed(seen)}
        if len(by) == 1 and "unknown" not in by:
            return seen[0]
        if "met" in by and "not_met" in by:
            return {**by["not_met"], "state": "disputed"}
        merged = _merge([Unknown(s["missing"], s["conflicts"], [s["reason"]] if "reason" in s else [])
                         for s in seen if s["state"] == "unknown"])
        return {**by["unknown"], "missing": merged.missing, "conflicts": merged.conflicts}

    def values(self) -> list:
        """Named values on the position a settlement reads."""
        self.final.steps, self.final.limit = 0, MAX_STEPS
        return self.final.values()

    def settled_facts(self) -> dict:
        """The facts with each contested one at the position a settlement reads."""
        out = dict(self.facts)
        for at, value in self.settled.items():
            if isinstance(at, str):
                kind = next(iter(self.facts[at]["sources"]))
                source = {"state": "unknown", "reason": "the position a settlement reads is not known"} \
                    if isinstance(value, Unknown) else {"state": "value", "values": [{"value": value, "document": kind}]}
                out[at] = {**self.facts[at], "state": "unknown" if isinstance(value, Unknown) else "known",
                           "sources": {k: source for k in self.facts[at]["sources"]}}
        return out
