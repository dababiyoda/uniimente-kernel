"""Scientific Organ #26: Static AST Taint-Flow, Forbidden-Sink, Interval/Recursion & Metamorphic Fuzzer.

Mandatory safety gate for L4 synthesized capabilities (4A-Drift-Reversible).
Uses pure Python stdlib ``ast.parse`` with ZERO code execution and ZERO dangerous imports.
All forbidden module and sink identifiers are stored strictly as string literals.
Optional ``engine="hypothesis"`` imports ``hypothesis`` lazily and abstains with
``DEPENDENCY_UNAVAILABLE`` if absent.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import random
import string
from typing import Any, Callable

MAX_SOURCE_BYTES = 64 * 1024
MAX_AST_NODES_DEFAULT = 2000

# Strict pure-Python safe-import allowlist for L4 synthesized code.
ALLOWED_IMPORTS = frozenset({
    "math", "statistics", "fractions", "decimal", "itertools", "functools",
    "collections", "heapq", "bisect", "typing", "dataclasses", "enum", "re",
    "json", "copy", "abc", "numbers", "string", "array", "struct", "hashlib",
    "hmac", "cmath", "random",
})

# Kept exported for backwards compatibility with callers/tests inspecting the list.
FORBIDDEN_IMPORTS = frozenset({
    "os", "subprocess", "socket", "urllib", "http", "requests", "httpx",
    "shutil", "pathlib", "ctypes", "pickle", "marshal", "importlib",
    "runpy", "multiprocessing", "threading", "sys", "posix", "nt",
    "builtins", "asyncio", "webbrowser", "pty", "ftplib", "smtplib", "telnetlib",
    "io", "_io", "_posixsubprocess", "operator", "inspect", "codecs", "gc",
    "code", "codeop", "tempfile", "sqlite3", "ssl", "mmap", "signal",
    "types", "linecache", "zipfile", "tarfile", "pdb", "resource", "glob",
    "traceback", "posixpath",
})

FORBIDDEN_SINKS = frozenset({
    "eval", "exec", "compile", "__import__", "__builtins__", "open", "getattr",
    "setattr", "delattr", "globals", "locals", "vars", "breakpoint", "input",
    "memoryview",
})

FORBIDDEN_DUNDER_ATTRS = frozenset({
    "__class__", "__bases__", "__mro__", "__subclasses__", "__globals__",
    "__builtins__", "__code__", "__closure__", "__dict__", "__getattribute__",
    "__setattr__", "__delattr__", "__init_subclass__", "__import__",
    "__reduce__", "__reduce_ex__", "__traceback__", "__loader__", "__spec__",
})

FORBIDDEN_INTROSPECTION_ATTRS = frozenset({
    "tb_frame", "tb_next",
    "f_builtins", "f_globals", "f_locals", "f_back", "f_code", "f_trace",
    "gi_frame", "gi_code", "gi_yieldfrom",
    "cr_frame", "cr_code", "cr_await",
    "ag_frame", "ag_code", "ag_await",
    "func_globals", "func_code", "func_closure",
    "im_func", "im_self", "im_class",
})

FORBIDDEN_ATTR_SINKS = frozenset({
    "system", "popen", "fork", "forkpty", "spawn", "spawnl", "spawnle",
    "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
    "execv", "execve", "execl", "execle", "execlp", "execvpe", "Popen",
    "check_call", "check_output", "getoutput", "getstatusoutput",
    "urlopen", "urlretrieve", "unlink", "rmtree", "remove", "write_text",
    "write_bytes", "read_text", "read_bytes", "import_module",
})

DEFAULT_TAINT_SINKS = FORBIDDEN_SINKS | frozenset({"sink", "execute", "query", "write", "send"})


def _is_dunder(name: str) -> bool:
    return len(name) >= 4 and name.startswith("__") and name.endswith("__")


def _try_const_str(node: ast.AST, _depth: int = 0) -> tuple[bool, str]:
    """Fold pure string literals, concatenation, and chr(const_int) with strict bounds."""
    if _depth > 32:
        return False, ""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return (True, node.value) if len(node.value) <= 256 else (False, "")
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        lok, lv = _try_const_str(node.left, _depth + 1)
        if not lok:
            return False, ""
        rok, rv = _try_const_str(node.right, _depth + 1)
        if not rok or len(lv) + len(rv) > 256:
            return False, ""
        return True, lv + rv
    if (isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "chr"
            and len(node.args) == 1
            and not node.keywords):
        ok, val = _try_const_value(node.args[0])
        if ok and type(val) is int and 0 <= val <= 0x10FFFF:
            return True, chr(val)
    return False, ""


def _safe_format_attr_ids(tree: ast.AST) -> set[int]:
    """Return id() of Attribute('.format') nodes whose template has no attr/index/nested fields."""
    safe_ids: set[int] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "format"):
            ok, fmt_val = _try_const_str(node.func.value)
            if not ok:
                continue
            bad = False
            try:
                for _, field_name, format_spec, _ in string.Formatter().parse(fmt_val):
                    if field_name and ("." in field_name or "[" in field_name or "__" in field_name):
                        bad = True
                        break
                    if format_spec and "{" in format_spec:
                        bad = True
                        break
            except ValueError:
                bad = True
            if not bad:
                safe_ids.add(id(node.func))
    return safe_ids


def _dep_abstain(pkg: str, *, reason: str | None = None) -> dict[str, Any]:
    msg = reason or f"DEPENDENCY_UNAVAILABLE: {pkg}"
    return {
        "output": None,
        "certificate": {
            "reason": "DEPENDENCY_UNAVAILABLE",
            "missing_dependency": pkg,
            "authority_created": False,
        },
        "status": "ABSTAIN",
        "abstention_state": "DEPENDENCY_UNAVAILABLE",
        "missing": [msg],
        "authority_created": False,
    }


def _abstain(reason: str, *, state: str = "UNRESOLVED_ABSTAIN") -> dict[str, Any]:
    return {
        "output": None,
        "certificate": {"reason": reason, "authority_created": False},
        "status": "ABSTAIN",
        "abstention_state": state,
        "missing": [reason],
        "authority_created": False,
    }


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _findings_digest(findings: list[dict[str, Any]]) -> str:
    return "sha256:" + hashlib.sha256(_canonical_json(findings).encode("utf-8")).hexdigest()


def _sort_dedup_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, int, str, str]] = set()
    out: list[dict[str, Any]] = []
    for f in findings:
        key = (str(f["kind"]), int(f["line"]), str(f["symbol"]), str(f["detail"]))
        if key not in seen:
            seen.add(key)
            out.append({"kind": key[0], "line": key[1], "symbol": key[2], "detail": key[3]})
    out.sort(key=lambda d: (d["kind"], d["line"], d["symbol"], d["detail"]))
    return out


# ------------------------------------------------------------------ AST helpers
def _resolve_dotted(node: ast.AST, aliases: dict[str, str]) -> str:
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        base = _resolve_dotted(node.value, aliases)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _const_nonzero_number(node: ast.AST) -> bool | None:
    """Return True if constant nonzero, False if constant zero, None if unknown."""
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value != 0
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        return _const_nonzero_number(node.operand)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult)):
        try:
            val = _safe_const_eval(node)
        except ValueError:
            return None
        return val != 0
    return None


def _safe_const_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
        return +_safe_const_eval(node.operand)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_safe_const_eval(node.operand)
    if isinstance(node, ast.BinOp):
        left = _safe_const_eval(node.left)
        right = _safe_const_eval(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
    raise ValueError("not constant arithmetic")


def _extract_nonzero_guards(test: ast.AST) -> tuple[set[str], set[str]]:
    """Return (guaranteed_nonzero_when_true, guaranteed_nonzero_when_false) AST dumps."""
    when_true: set[str] = set()
    when_false: set[str] = set()
    if isinstance(test, ast.BoolOp):
        if isinstance(test.op, ast.And):
            for val in test.values:
                t, _ = _extract_nonzero_guards(val)
                when_true |= t
        elif isinstance(test.op, ast.Or):
            for val in test.values:
                _, f = _extract_nonzero_guards(val)
                when_false |= f
        return when_true, when_false
    if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
        t, f = _extract_nonzero_guards(test.operand)
        return f, t
    if isinstance(test, ast.Name):
        when_true.add(ast.dump(test))
        return when_true, when_false
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and len(test.comparators) == 1:
        left, op, right = test.left, test.ops[0], test.comparators[0]
        try:
            rval = _safe_const_eval(right)
            key = ast.dump(left)
            if isinstance(op, ast.NotEq) and rval == 0.0:
                when_true.add(key)
            elif isinstance(op, ast.Eq) and rval == 0.0:
                when_false.add(key)
            elif isinstance(op, ast.LtE):
                if rval < 0.0:
                    when_true.add(key)
                if rval >= 0.0:
                    when_false.add(key)
            elif isinstance(op, ast.GtE):
                if rval > 0.0:
                    when_true.add(key)
                if rval <= 0.0:
                    when_false.add(key)
            elif isinstance(op, ast.Lt):
                if rval <= 0.0:
                    when_true.add(key)
                if rval > 0.0:
                    when_false.add(key)
            elif isinstance(op, ast.Gt):
                if rval >= 0.0:
                    when_true.add(key)
                if rval < 0.0:
                    when_false.add(key)
        except ValueError:
            pass
        try:
            lval = _safe_const_eval(left)
            key = ast.dump(right)
            if isinstance(op, ast.NotEq) and lval == 0.0:
                when_true.add(key)
            elif isinstance(op, ast.Eq) and lval == 0.0:
                when_false.add(key)
            elif isinstance(op, ast.LtE):
                if lval > 0.0:
                    when_true.add(key)
                if lval <= 0.0:
                    when_false.add(key)
            elif isinstance(op, ast.GtE):
                if lval < 0.0:
                    when_true.add(key)
                if lval >= 0.0:
                    when_false.add(key)
            elif isinstance(op, ast.Lt):
                if lval >= 0.0:
                    when_true.add(key)
                if lval < 0.0:
                    when_false.add(key)
            elif isinstance(op, ast.Gt):
                if lval <= 0.0:
                    when_true.add(key)
                if lval > 0.0:
                    when_false.add(key)
        except ValueError:
            pass
    return when_true, when_false


def _is_pure_expr(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, (ast.Call, ast.Yield, ast.YieldFrom, ast.Await, ast.NamedExpr)):
            return False
    return True


def _try_const_value(node: ast.AST) -> tuple[bool, Any]:
    """Evaluate strictly pure constant AST expressions without executing code."""
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, ast.UnaryOp):
        ok, val = _try_const_value(node.operand)
        if not ok:
            return False, None
        if isinstance(node.op, ast.Not):
            return True, not val
        if type(val) in (int, float, bool):
            if isinstance(node.op, ast.UAdd):
                return True, +val
            if isinstance(node.op, ast.USub):
                return True, -val
            if isinstance(node.op, ast.Invert) and isinstance(val, int):
                return True, ~val
        return False, None
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.Or):
            all_const = True
            last: Any = False
            for v in node.values:
                ok, val = _try_const_value(v)
                if ok and bool(val):
                    return True, True
                if not ok:
                    all_const = False
                else:
                    last = val
            return (True, last) if all_const else (False, None)
        if isinstance(node.op, ast.And):
            all_const = True
            last = True
            for v in node.values:
                ok, val = _try_const_value(v)
                if ok and not bool(val):
                    return True, False
                if not ok:
                    all_const = False
                else:
                    last = val
            return (True, last) if all_const else (False, None)
    if isinstance(node, ast.BinOp):
        lok, lv = _try_const_value(node.left)
        rok, rv = _try_const_value(node.right)
        if lok and rok and type(lv) in (int, float, bool) and type(rv) in (int, float, bool):
            try:
                if isinstance(node.op, ast.Add):
                    return True, lv + rv
                if isinstance(node.op, ast.Sub):
                    return True, lv - rv
                if isinstance(node.op, ast.Mult):
                    return True, lv * rv
                if isinstance(node.op, ast.Div) and rv != 0:
                    return True, lv / rv
                if isinstance(node.op, ast.FloorDiv) and rv != 0:
                    return True, lv // rv
                if isinstance(node.op, ast.Mod) and rv != 0:
                    return True, lv % rv
                if isinstance(node.op, ast.BitOr) and isinstance(lv, int) and isinstance(rv, int):
                    return True, lv | rv
                if isinstance(node.op, ast.BitAnd) and isinstance(lv, int) and isinstance(rv, int):
                    return True, lv & rv
                if isinstance(node.op, ast.BitXor) and isinstance(lv, int) and isinstance(rv, int):
                    return True, lv ^ rv
            except (ZeroDivisionError, OverflowError, ValueError):
                return False, None
        return False, None
    if isinstance(node, ast.Compare):
        lok, lv = _try_const_value(node.left)
        if lok:
            cur = lv
            all_ok = True
            for op, comp in zip(node.ops, node.comparators):
                rok, rv = _try_const_value(comp)
                if not rok:
                    all_ok = False
                    break
                if isinstance(op, ast.Eq):
                    step = cur == rv
                elif isinstance(op, ast.NotEq):
                    step = cur != rv
                elif isinstance(op, ast.Lt):
                    step = cur < rv
                elif isinstance(op, ast.LtE):
                    step = cur <= rv
                elif isinstance(op, ast.Gt):
                    step = cur > rv
                elif isinstance(op, ast.GtE):
                    step = cur >= rv
                elif isinstance(op, ast.Is):
                    step = cur is rv
                elif isinstance(op, ast.IsNot):
                    step = cur is not rv
                else:
                    all_ok = False
                    break
                if not step:
                    return True, False
                cur = rv
            if all_ok:
                return True, True
        return False, None
    return False, None


def _is_neq_offset_tautology(left: ast.AST, right: ast.AST) -> bool:
    if not _is_pure_expr(left) or not _is_pure_expr(right):
        return False
    for var_side, off_side in ((left, right), (right, left)):
        if isinstance(off_side, ast.BinOp) and isinstance(off_side.op, (ast.Add, ast.Sub)):
            if ast.dump(var_side) == ast.dump(off_side.left):
                if _const_nonzero_number(off_side.right) is True:
                    return True
            if isinstance(off_side.op, ast.Add) and ast.dump(var_side) == ast.dump(off_side.right):
                if _const_nonzero_number(off_side.left) is True:
                    return True
    return False


def _has_contradictory_eq_conjuncts(values: list[ast.expr]) -> bool:
    seen: dict[str, tuple[type, Any]] = {}
    for v in values:
        if isinstance(v, ast.Compare) and len(v.ops) == 1 and len(v.comparators) == 1 and isinstance(v.ops[0], ast.Eq):
            lok, lv = _try_const_value(v.left)
            rok, rv = _try_const_value(v.comparators[0])
            if not lok and rok and _is_pure_expr(v.left):
                key, val = ast.dump(v.left), rv
            elif lok and not rok and _is_pure_expr(v.comparators[0]):
                key, val = ast.dump(v.comparators[0]), lv
            else:
                continue
            if key in seen:
                prev_t, prev_v = seen[key]
                if prev_v != val or (prev_t is bool) != (type(val) is bool):
                    return True
            else:
                seen[key] = (type(val), val)
    return False


def _is_const_truthy(node: ast.AST) -> bool:
    if isinstance(node, ast.NamedExpr):
        return _is_const_truthy(node.value)
    if isinstance(node, ast.IfExp):
        return _is_const_truthy(node.body) and _is_const_truthy(node.orelse)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(not isinstance(e, ast.Starred) for e in node.elts)
    if isinstance(node, ast.Dict):
        return any(k is not None for k in node.keys)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _is_const_falsy(node.operand)
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.Or):
            return any(_is_const_truthy(v) for v in node.values)
        if isinstance(node.op, ast.And):
            return all(_is_const_truthy(v) for v in node.values)
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        op = node.ops[0]
        if (isinstance(op, (ast.Eq, ast.LtE, ast.GtE, ast.Is))
                and _is_pure_expr(node.left)
                and ast.dump(node.left) == ast.dump(node.comparators[0])):
            return True
        if isinstance(op, ast.NotEq) and _is_neq_offset_tautology(node.left, node.comparators[0]):
            return True
    ok, val = _try_const_value(node)
    return ok and bool(val) is True


def _is_const_falsy(node: ast.AST) -> bool:
    if isinstance(node, ast.NamedExpr):
        return _is_const_falsy(node.value)
    if isinstance(node, ast.IfExp):
        return _is_const_falsy(node.body) and _is_const_falsy(node.orelse)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return len(node.elts) == 0
    if isinstance(node, ast.Dict):
        return len(node.keys) == 0
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return _is_const_truthy(node.operand)
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            return any(_is_const_falsy(v) for v in node.values) or _has_contradictory_eq_conjuncts(node.values)
        if isinstance(node.op, ast.Or):
            return all(_is_const_falsy(v) for v in node.values)
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        op = node.ops[0]
        if (isinstance(op, (ast.NotEq, ast.Lt, ast.Gt, ast.IsNot))
                and _is_pure_expr(node.left)
                and ast.dump(node.left) == ast.dump(node.comparators[0])):
            return True
    ok, val = _try_const_value(node)
    return ok and bool(val) is False


def _invalidate_guards(guards: set[str], names: list[str] | set[str]) -> set[str]:
    if not names:
        return guards
    needles = tuple(f"id='{nm}'" for nm in names) + tuple(f'id="{nm}"' for nm in names)
    return {g for g in guards if not any(nd in g for nd in needles)}


def _target_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Name):
        return [node.id]
    if isinstance(node, (ast.Tuple, ast.List)):
        out: list[str] = []
        for elt in node.elts:
            out.extend(_target_names(elt))
        return out
    if isinstance(node, ast.Starred):
        return _target_names(node.value)
    return []


def _pattern_names(pattern: ast.AST) -> list[str]:
    """Collect every variable name bound by a Python match/case pattern."""
    out: list[str] = []
    if isinstance(pattern, ast.MatchAs):
        if pattern.name:
            out.append(pattern.name)
        if pattern.pattern is not None:
            out.extend(_pattern_names(pattern.pattern))
    elif isinstance(pattern, ast.MatchStar):
        if pattern.name:
            out.append(pattern.name)
    elif isinstance(pattern, ast.MatchMapping):
        if pattern.rest:
            out.append(pattern.rest)
        for p in pattern.patterns:
            out.extend(_pattern_names(p))
    elif isinstance(pattern, (ast.MatchSequence, ast.MatchOr)):
        for p in pattern.patterns:
            out.extend(_pattern_names(p))
    elif isinstance(pattern, ast.MatchClass):
        for p in pattern.patterns:
            out.extend(_pattern_names(p))
        for p in pattern.kwd_patterns:
            out.extend(_pattern_names(p))
    return out


def _walk_same_scope(nodes: list[ast.stmt]) -> list[ast.AST]:
    """Walk AST nodes without descending into nested def/async def/class/lambda bodies."""
    visited: list[ast.AST] = []
    stack: list[ast.AST] = list(nodes)
    while stack:
        cur = stack.pop()
        visited.append(cur)
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(cur))
    return visited


def _expr_tainted(node: ast.AST, tainted: set[str]) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in tainted:
            return True
    return False


def _expr_names(node: ast.AST) -> set[str]:
    return {sub.id for sub in ast.walk(node) if isinstance(sub, ast.Name)}


def _is_strictly_decreasing_arg(arg_expr: ast.AST, param_name: str) -> bool:
    if isinstance(arg_expr, ast.BinOp) and isinstance(arg_expr.left, ast.Name) and arg_expr.left.id == param_name:
        if isinstance(arg_expr.op, ast.Sub):
            try:
                return _safe_const_eval(arg_expr.right) > 0
            except ValueError:
                return False
        if isinstance(arg_expr.op, ast.FloorDiv):
            try:
                return _safe_const_eval(arg_expr.right) >= 2
            except ValueError:
                return False
    return False


def _tarjan_sccs(nodes: list[str], edges: dict[str, set[str]]) -> list[list[str]]:
    index_counter = [0]
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        indices[v] = index_counter[0]
        lowlink[v] = index_counter[0]
        index_counter[0] += 1
        stack.append(v)
        on_stack.add(v)
        for w in sorted(edges.get(v, ())):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(sorted(comp))

    for node in sorted(nodes):
        if node not in indices:
            strongconnect(node)
    return sccs


def _is_guarded_direct_recursion(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True only if a directly recursive function has a non-recursive return base case and decreasing arg."""
    params = [a.arg for a in fn.args.args]
    if not params:
        return False
    has_base_return = False
    for stmt in fn.body:
        if isinstance(stmt, ast.If):
            if _is_const_falsy(stmt.test):
                continue
            calls_self = any(
                isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == fn.name
                for s in stmt.body
                for n in ast.walk(s)
            )
            has_ret = any(isinstance(n, ast.Return) for n in _walk_same_scope(stmt.body))
            if has_ret and not calls_self:
                has_base_return = True
                break
    if not has_base_return:
        return False
    rec_calls = [
        n for n in ast.walk(fn)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == fn.name
    ]
    if not rec_calls:
        return True
    for call in rec_calls:
        if not call.args:
            return False
        if not any(
            idx < len(params) and _is_strictly_decreasing_arg(arg, params[idx])
            for idx, arg in enumerate(call.args)
        ):
            return False
    return True


def _stmts_always_exit(stmts: list[ast.stmt]) -> bool:
    return any(isinstance(s, (ast.Return, ast.Raise)) for s in stmts)


def analyze_source(
    source: str,
    *,
    taint_sources: tuple[str, ...] | list[str] = (),
    allowed_imports: tuple[str, ...] | list[str] = (),
    taint_sinks: tuple[str, ...] | list[str] = (),
    max_ast_nodes: int = MAX_AST_NODES_DEFAULT,
) -> dict[str, Any]:
    """Run pure static AST taint-flow, forbidden-sink, division, recursion & loop-bound checks."""
    if not isinstance(source, str) or not source.strip():
        return _abstain("source must be a non-empty Python source string")
    if len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        return _abstain(f"source exceeds {MAX_SOURCE_BYTES} bytes")
    if type(max_ast_nodes) is not int or not (10 <= max_ast_nodes <= 20_000):
        return _abstain("max_ast_nodes must be an integer in [10, 20000]")
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return _abstain(f"SyntaxError at line {exc.lineno}: {exc.msg}")

    node_count = sum(1 for _ in ast.walk(tree))
    if node_count > max_ast_nodes:
        return _abstain(f"AST node count {node_count} exceeds max_ast_nodes={max_ast_nodes}")

    caller_allowed = frozenset(str(x).split(".")[0] for x in allowed_imports)
    effective_allowed = ALLOWED_IMPORTS | caller_allowed
    declared_sources = frozenset(str(x) for x in taint_sources)
    sink_names = DEFAULT_TAINT_SINKS | frozenset(str(x) for x in taint_sinks)

    findings: list[dict[str, Any]] = []
    aliases: dict[str, str] = {}

    # Pass 1: Strict safe-import allowlist; reject ALL relative imports, star imports, and dunder imports.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                bound = alias.asname or root
                aliases[bound] = alias.name
                if root not in effective_allowed:
                    findings.append({
                        "kind": "forbidden_import",
                        "line": node.lineno,
                        "symbol": alias.name,
                        "detail": f"module import {alias.name!r} is not in ALLOWED_IMPORTS",
                    })
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".")[0]
            for alias in node.names:
                full = f"{mod}.{alias.name}" if mod else alias.name
                bound = alias.asname or alias.name
                aliases[bound] = full
                if (node.level > 0
                        or not root
                        or root not in effective_allowed
                        or alias.name == "*"
                        or _is_dunder(alias.name)):
                    findings.append({
                        "kind": "forbidden_import",
                        "line": node.lineno,
                        "symbol": full,
                        "detail": f"from-import {full!r} is not permitted by ALLOWED_IMPORTS",
                    })

    # Pass 2: Fixed-point alias resolution across assignments, annotated assigns, unpacks, and walrus.
    def _iter_alias_pairs(tree_node: ast.AST) -> list[tuple[str, ast.AST]]:
        pairs: list[tuple[str, ast.AST]] = []
        for n in ast.walk(tree_node):
            if isinstance(n, ast.Assign):
                if isinstance(n.value, (ast.Tuple, ast.List)):
                    for tgt in n.targets:
                        if isinstance(tgt, (ast.Tuple, ast.List)) and len(tgt.elts) == len(n.value.elts):
                            for te, ve in zip(tgt.elts, n.value.elts):
                                if isinstance(te, ast.Name):
                                    pairs.append((te.id, ve))
                for tgt in n.targets:
                    if isinstance(tgt, ast.Name):
                        pairs.append((tgt.id, n.value))
            elif isinstance(n, ast.AnnAssign) and n.value is not None and isinstance(n.target, ast.Name):
                pairs.append((n.target.id, n.value))
            elif isinstance(n, ast.NamedExpr) and isinstance(n.target, ast.Name):
                pairs.append((n.target.id, n.value))
        return pairs

    alias_pairs = _iter_alias_pairs(tree)
    changed = True
    while changed:
        changed = False
        for target_name, val_node in alias_pairs:
            resolved = _resolve_dotted(val_node, aliases)
            if resolved:
                leaf = resolved.split(".")[-1]
                root = resolved.split(".")[0]
                if (leaf in FORBIDDEN_SINKS or leaf in FORBIDDEN_ATTR_SINKS
                        or (root in FORBIDDEN_IMPORTS and root not in effective_allowed)):
                    if aliases.get(target_name) != resolved:
                        aliases[target_name] = resolved
                        changed = True

    # Pass 2b: Structural full-AST check for forbidden sinks, ALL dunder Names/Attrs,
    # introspection attrs, constant-folded dunder/sink Subscripts, and unsafe format calls.
    safe_format_attrs = _safe_format_attr_ids(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and (
            node.id in FORBIDDEN_SINKS or _is_dunder(node.id)
        ):
            findings.append({
                "kind": "forbidden_sink",
                "line": node.lineno,
                "symbol": node.id,
                "detail": f"forbidden sink or dunder reference {node.id!r}",
            })
        elif isinstance(node, ast.Attribute) and (
            _is_dunder(node.attr)
            or node.attr in FORBIDDEN_DUNDER_ATTRS
            or node.attr in FORBIDDEN_INTROSPECTION_ATTRS
        ):
            findings.append({
                "kind": "forbidden_sink",
                "line": node.lineno,
                "symbol": node.attr,
                "detail": f"forbidden reflection or introspection attribute {node.attr!r}",
            })
        elif (isinstance(node, ast.Attribute)
              and node.attr in ("format", "format_map")
              and id(node) not in safe_format_attrs):
            findings.append({
                "kind": "forbidden_sink",
                "line": node.lineno,
                "symbol": node.attr,
                "detail": f"forbidden format reflection attribute {node.attr!r}",
            })
        elif isinstance(node, ast.Subscript):
            ok_s, s_val = _try_const_str(node.slice)
            if ok_s and (
                _is_dunder(s_val)
                or s_val in FORBIDDEN_DUNDER_ATTRS
                or s_val in FORBIDDEN_INTROSPECTION_ATTRS
                or s_val in FORBIDDEN_SINKS
            ):
                findings.append({
                    "kind": "forbidden_sink",
                    "line": node.lineno,
                    "symbol": s_val,
                    "detail": f"forbidden reflection subscript {s_val!r}",
                })

    def _is_forbidden_callable(resolved: str) -> bool:
        if not resolved:
            return False
        parts = resolved.split(".")
        leaf = parts[-1]
        root = parts[0]
        if leaf in FORBIDDEN_SINKS or _is_dunder(leaf):
            return True
        if len(parts) > 1 and (leaf in FORBIDDEN_ATTR_SINKS or leaf in FORBIDDEN_INTROSPECTION_ATTRS):
            return True
        if root in FORBIDDEN_IMPORTS and root not in effective_allowed:
            return True
        return False

    def _is_taint_sink_callable(resolved: str) -> bool:
        if not resolved:
            return False
        leaf = resolved.split(".")[-1]
        return leaf in sink_names or _is_forbidden_callable(resolved)

    # Pass 3: Forbidden sinks, division guards, unbounded loops, and intra-procedural taint-flow.
    def _scan_block(
        stmts: list[ast.stmt],
        guards: set[str],
        tainted: set[str],
    ) -> tuple[set[str], set[str]]:
        cur_guards = set(guards)
        cur_tainted = set(tainted)
        for stmt in stmts:
            if isinstance(stmt, ast.Assert):
                _scan_expr(stmt.test, cur_guards, cur_tainted)
                named_t = [nm for sub in ast.walk(stmt.test) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                t_g, _ = _extract_nonzero_guards(stmt.test)
                cur_guards |= _invalidate_guards(t_g, named_t)
                if stmt.msg is not None:
                    _scan_expr(stmt.msg, cur_guards, cur_tainted)
                continue

            if isinstance(stmt, ast.If):
                _scan_expr(stmt.test, cur_guards, cur_tainted)
                named_t = [nm for sub in ast.walk(stmt.test) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                t_g, f_g = _extract_nonzero_guards(stmt.test)
                t_g = _invalidate_guards(t_g, named_t)
                f_g = _invalidate_guards(f_g, named_t)
                _, body_t = _scan_block(stmt.body, cur_guards | t_g, cur_tainted)
                _, else_t = _scan_block(stmt.orelse, cur_guards | f_g, cur_tainted)
                # Guard fallthrough if `if denom == 0: return/raise`.
                if _stmts_always_exit(stmt.body) and not _stmts_always_exit(stmt.orelse):
                    cur_guards |= f_g
                elif _stmts_always_exit(stmt.orelse) and not _stmts_always_exit(stmt.body):
                    cur_guards |= t_g
                if _stmts_always_exit(stmt.body) and not _stmts_always_exit(stmt.orelse):
                    cur_tainted = else_t if stmt.orelse else set(cur_tainted)
                elif _stmts_always_exit(stmt.orelse) and not _stmts_always_exit(stmt.body):
                    cur_tainted = body_t
                else:
                    cur_tainted = body_t | (else_t if stmt.orelse else set(cur_tainted))
                continue

            if isinstance(stmt, ast.While):
                _scan_expr(stmt.test, cur_guards, cur_tainted)
                named_t = [nm for sub in ast.walk(stmt.test) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                t_g, _ = _extract_nonzero_guards(stmt.test)
                body_guards = cur_guards | _invalidate_guards(t_g, named_t)
                cond_vars = _expr_names(stmt.test)
                mutated: set[str] = set()
                for s in stmt.body:
                    for n in ast.walk(s):
                        if isinstance(n, ast.Assign):
                            for t in n.targets:
                                mutated.update(_target_names(t))
                        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
                            mutated.update(_target_names(n.target))
                if _is_const_truthy(stmt.test) or (cond_vars and not (cond_vars & mutated)):
                    findings.append({
                        "kind": "unbounded_loop",
                        "line": stmt.lineno,
                        "symbol": "while",
                        "detail": "while loop has constant truthy or unmutated condition",
                    })
                _scan_block(stmt.body, body_guards, cur_tainted)
                _scan_block(stmt.orelse, cur_guards, cur_tainted)
                continue

            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                _scan_expr(stmt.iter, cur_guards, cur_tainted)
                loop_targets = _target_names(stmt.target)
                loop_guards = _invalidate_guards(cur_guards, loop_targets)
                loop_t = set(cur_tainted)
                if _expr_tainted(stmt.iter, cur_tainted):
                    loop_t.update(loop_targets)
                _scan_block(stmt.body, loop_guards, loop_t)
                _scan_block(stmt.orelse, loop_guards, cur_tainted)
                cur_guards = loop_guards
                continue

            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn_taint = set(declared_sources)
                if not declared_sources:
                    fn_taint.update(a.arg for a in stmt.args.args)
                    fn_taint.update(a.arg for a in stmt.args.kwonlyargs)
                _scan_block(stmt.body, set(), fn_taint)
                continue

            if isinstance(stmt, ast.ClassDef):
                _scan_block(stmt.body, set(), cur_tainted)
                continue

            if isinstance(stmt, ast.Assign):
                _scan_expr(stmt.value, cur_guards, cur_tainted)
                val_t = _expr_tainted(stmt.value, cur_tainted)
                for tgt in stmt.targets:
                    names = _target_names(tgt)
                    if val_t:
                        cur_tainted.update(names)
                    else:
                        cur_tainted.difference_update(names)
                    cur_guards = _invalidate_guards(cur_guards, names)
                continue

            if isinstance(stmt, ast.AnnAssign):
                names = _target_names(stmt.target)
                if stmt.value is not None:
                    _scan_expr(stmt.value, cur_guards, cur_tainted)
                    if _expr_tainted(stmt.value, cur_tainted):
                        cur_tainted.update(names)
                    else:
                        cur_tainted.difference_update(names)
                cur_guards = _invalidate_guards(cur_guards, names)
                continue

            if isinstance(stmt, ast.AugAssign):
                _scan_expr(stmt.value, cur_guards, cur_tainted)
                if isinstance(stmt.op, (ast.Div, ast.FloorDiv, ast.Mod)):
                    _check_divisor(stmt.value, stmt.lineno, cur_guards)
                elif isinstance(stmt.op, ast.Pow):
                    try:
                        if _safe_const_eval(stmt.value) < 0:
                            _check_divisor(stmt.target, stmt.lineno, cur_guards)
                    except ValueError:
                        pass
                names = _target_names(stmt.target)
                if _expr_tainted(stmt.value, cur_tainted):
                    cur_tainted.update(names)
                cur_guards = _invalidate_guards(cur_guards, names)
                continue

            _try_types = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
            if isinstance(stmt, _try_types):
                _scan_block(stmt.body, cur_guards, cur_tainted)
                exc_names: list[str] = []
                for h in stmt.handlers:
                    h_names = [h.name] if h.name else []
                    exc_names.extend(h_names)
                    _scan_block(h.body, _invalidate_guards(cur_guards, h_names), cur_tainted)
                if exc_names:
                    cur_guards = _invalidate_guards(cur_guards, exc_names)
                _scan_block(stmt.orelse, cur_guards, cur_tainted)
                _scan_block(stmt.finalbody, cur_guards, cur_tainted)
                continue

            if isinstance(stmt, ast.Match):
                _scan_expr(stmt.subject, cur_guards, cur_tainted)
                subj_t = _expr_tainted(stmt.subject, cur_tainted)
                all_bound: list[str] = []
                for case in stmt.cases:
                    bound = _pattern_names(case.pattern)
                    all_bound.extend(bound)
                    case_guards = _invalidate_guards(cur_guards, bound)
                    case_taint = set(cur_tainted)
                    if subj_t and bound:
                        case_taint.update(bound)
                    if case.guard is not None:
                        _scan_expr(case.guard, case_guards, case_taint)
                        named_t = [nm for sub in ast.walk(case.guard) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                        tg, _ = _extract_nonzero_guards(case.guard)
                        case_guards = case_guards | _invalidate_guards(tg, named_t)
                    _scan_block(case.body, case_guards, case_taint)
                if all_bound:
                    cur_guards = _invalidate_guards(cur_guards, all_bound)
                continue

            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    _scan_expr(item.context_expr, cur_guards, cur_tainted)
                    if item.optional_vars is not None:
                        cur_guards = _invalidate_guards(cur_guards, _target_names(item.optional_vars))
                _scan_block(stmt.body, cur_guards, cur_tainted)
                continue

            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, ast.expr):
                    _scan_expr(child, cur_guards, cur_tainted)
        return cur_guards, cur_tainted

    def _check_divisor(denom: ast.AST, lineno: int, guards: set[str]) -> None:
        const_nz = _const_nonzero_number(denom)
        if const_nz is True:
            return
        if const_nz is False:
            findings.append({
                "kind": "division_risk",
                "line": lineno,
                "symbol": ast.unparse(denom),
                "detail": "division by literal zero",
            })
            return
        if ast.dump(denom) in guards:
            return
        findings.append({
            "kind": "division_risk",
            "line": lineno,
            "symbol": ast.unparse(denom),
            "detail": f"unguarded divisor {ast.unparse(denom)!r} may include zero",
        })

    def _scan_expr(expr: ast.AST, guards: set[str], tainted: set[str]) -> None:
        if isinstance(expr, ast.NamedExpr):
            _scan_expr(expr.value, guards, tainted)
            cleared = _invalidate_guards(guards, _target_names(expr.target))
            guards.clear()
            guards.update(cleared)
            return
        if isinstance(expr, ast.BinOp):
            _scan_expr(expr.left, guards, tainted)
            _scan_expr(expr.right, guards, tainted)
            if isinstance(expr.op, (ast.Div, ast.FloorDiv, ast.Mod)):
                _check_divisor(expr.right, expr.lineno, guards)
            elif isinstance(expr.op, ast.Pow):
                try:
                    if _safe_const_eval(expr.right) < 0:
                        _check_divisor(expr.left, expr.lineno, guards)
                except ValueError:
                    pass
            return
        if isinstance(expr, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            comp_guards = set(guards)
            comp_taint = set(tainted)
            for gen in expr.generators:
                _scan_expr(gen.iter, comp_guards, comp_taint)
                gen_targets = _target_names(gen.target)
                comp_guards = _invalidate_guards(comp_guards, gen_targets)
                if _expr_tainted(gen.iter, comp_taint):
                    comp_taint.update(gen_targets)
                else:
                    comp_taint.difference_update(gen_targets)
                for if_clause in gen.ifs:
                    _scan_expr(if_clause, comp_guards, comp_taint)
                    named_t = [nm for sub in ast.walk(if_clause) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                    tg, _ = _extract_nonzero_guards(if_clause)
                    comp_guards |= _invalidate_guards(tg, named_t)
            if isinstance(expr, ast.DictComp):
                _scan_expr(expr.key, comp_guards, comp_taint)
                _scan_expr(expr.value, comp_guards, comp_taint)
            else:
                _scan_expr(expr.elt, comp_guards, comp_taint)
            return
        if isinstance(expr, ast.Lambda):
            lam_args = (
                [a.arg for a in expr.args.posonlyargs]
                + [a.arg for a in expr.args.args]
                + [a.arg for a in expr.args.kwonlyargs]
                + ([expr.args.vararg.arg] if expr.args.vararg else [])
                + ([expr.args.kwarg.arg] if expr.args.kwarg else [])
            )
            for d in list(expr.args.defaults) + [d for d in expr.args.kw_defaults if d is not None]:
                _scan_expr(d, guards, tainted)
            lam_guards = _invalidate_guards(guards, lam_args)
            lam_taint = set(tainted)
            if not declared_sources:
                lam_taint.update(lam_args)
            _scan_expr(expr.body, lam_guards, lam_taint)
            return
        if isinstance(expr, ast.IfExp):
            test_guards = set(guards)
            _scan_expr(expr.test, test_guards, tainted)
            named_t = [nm for sub in ast.walk(expr.test) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
            t_g, f_g = _extract_nonzero_guards(expr.test)
            t_g = _invalidate_guards(t_g, named_t)
            f_g = _invalidate_guards(f_g, named_t)
            _scan_expr(expr.body, test_guards | t_g, tainted)
            _scan_expr(expr.orelse, test_guards | f_g, tainted)
            return
        if isinstance(expr, ast.Call):
            resolved = _resolve_dotted(expr.func, aliases)
            if resolved == "divmod" and len(expr.args) >= 2:
                _check_divisor(expr.args[1], expr.lineno, guards)
            elif resolved == "pow" and len(expr.args) >= 2:
                try:
                    if _safe_const_eval(expr.args[1]) < 0:
                        _check_divisor(expr.args[0], expr.lineno, guards)
                except ValueError:
                    pass
            if _is_forbidden_callable(resolved):
                findings.append({
                    "kind": "forbidden_sink",
                    "line": expr.lineno,
                    "symbol": resolved,
                    "detail": f"forbidden sink call {resolved!r}",
                })
            if _is_taint_sink_callable(resolved):
                args_list = list(expr.args) + [kw.value for kw in expr.keywords]
                if any(_expr_tainted(a, tainted) for a in args_list):
                    findings.append({
                        "kind": "taint_flow",
                        "line": expr.lineno,
                        "symbol": resolved,
                        "detail": f"tainted input reaches sink {resolved!r}",
                    })
            for a in expr.args:
                _scan_expr(a, guards, tainted)
            for kw in expr.keywords:
                _scan_expr(kw.value, guards, tainted)
            if not isinstance(expr.func, (ast.Name, ast.Attribute)):
                _scan_expr(expr.func, guards, tainted)
            return
        for child in ast.iter_child_nodes(expr):
            _scan_expr(child, guards, tainted)

    _scan_block(tree.body, set(), set(declared_sources))

    # Pass 4: Call-graph SCC recursion analysis (tracks ALL defs per name so shadowing cannot hide recursion).
    funcs_by_name: dict[str, list[ast.FunctionDef | ast.AsyncFunctionDef]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs_by_name.setdefault(node.name, []).append(node)
    edges: dict[str, set[str]] = {name: set() for name in funcs_by_name}
    for name, fn_list in funcs_by_name.items():
        for fn in fn_list:
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id in funcs_by_name:
                    edges[name].add(sub.func.id)
    for scc in _tarjan_sccs(list(funcs_by_name), edges):
        if len(scc) > 1:
            for fn_name in scc:
                for fn in funcs_by_name[fn_name]:
                    findings.append({
                        "kind": "recursion",
                        "line": fn.lineno,
                        "symbol": fn_name,
                        "detail": f"mutual recursion cycle: {','.join(scc)}",
                    })
        elif len(scc) == 1:
            fn_name = scc[0]
            if fn_name in edges[fn_name]:
                for fn in funcs_by_name[fn_name]:
                    calls_self = any(
                        isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == fn_name
                        for sub in ast.walk(fn)
                    )
                    if calls_self and not _is_guarded_direct_recursion(fn):
                        findings.append({
                            "kind": "recursion",
                            "line": fn.lineno,
                            "symbol": fn_name,
                            "detail": f"unguarded direct recursion in {fn_name!r}",
                        })

    clean = _sort_dedup_findings(findings)
    counts = {
        "forbidden_count": sum(1 for f in clean if f["kind"] in ("forbidden_import", "forbidden_sink")),
        "taint_count": sum(1 for f in clean if f["kind"] == "taint_flow"),
        "division_risk_count": sum(1 for f in clean if f["kind"] == "division_risk"),
        "recursion_count": sum(1 for f in clean if f["kind"] == "recursion"),
        "unbounded_loop_count": sum(1 for f in clean if f["kind"] == "unbounded_loop"),
    }
    digest = _findings_digest(clean)
    output = {
        "safe": len(clean) == 0,
        **counts,
        "findings_digest": digest,
    }
    certificate = {
        "ast_nodes": node_count,
        "findings": clean,
        "taint_sources": sorted(declared_sources),
        "allowed_imports": sorted(caller_allowed),
        "authority_created": False,
    }
    return {
        "output": output,
        "certificate": certificate,
        "status": "ANSWER",
        "abstention_state": "NONE",
        "missing": [],
        "authority_created": False,
    }


# ------------------------------------------------------------------ Independent second-pass verifier
def verify_source_analysis(data: dict[str, Any], output: Any, cert: dict[str, Any]) -> dict[str, bool]:
    """Independent second-pass AST scanner checking every finding, count, and digest."""
    req = {
        "safe", "forbidden_count", "taint_count", "division_risk_count",
        "recursion_count", "unbounded_loop_count", "findings_digest",
    }
    if not isinstance(output, dict) or set(output) != req:
        return {"shape": False}
    if type(output["safe"]) is not bool or not isinstance(output["findings_digest"], str):
        return {"types": False}
    for k in req - {"safe", "findings_digest"}:
        if type(output[k]) is not int or output[k] < 0:
            return {"count_types": False}

    source = data.get("source")
    if not isinstance(source, str) or not source.strip() or len(source.encode("utf-8")) > MAX_SOURCE_BYTES:
        return {"source_valid": False}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {"syntax_valid": False}

    findings = cert.get("findings")
    if not isinstance(findings, list):
        return {"cert_findings_shape": False}
    for f in findings:
        if (
            not isinstance(f, dict)
            or set(f) != {"kind", "line", "symbol", "detail"}
            or type(f["line"]) is not int
            or f["line"] < 1
        ):
            return {"finding_entry_shape": False}

    sorted_findings = _sort_dedup_findings(findings)
    digest_re = _findings_digest(sorted_findings)
    forbidden_re = sum(1 for f in sorted_findings if f["kind"] in ("forbidden_import", "forbidden_sink"))
    taint_re = sum(1 for f in sorted_findings if f["kind"] == "taint_flow")
    div_re = sum(1 for f in sorted_findings if f["kind"] == "division_risk")
    rec_re = sum(1 for f in sorted_findings if f["kind"] == "recursion")
    loop_re = sum(1 for f in sorted_findings if f["kind"] == "unbounded_loop")

    # Independent AST presence check (strict ALLOWED_IMPORTS + dunder/introspection + div/loop).
    caller_allowed = frozenset(str(x).split(".")[0] for x in data.get("allowed_imports", ()))
    effective_allowed = ALLOWED_IMPORTS | caller_allowed
    declared_src = tuple(data.get("taint_sources", ()))
    extra_sinks = tuple(data.get("taint_sinks", ()))

    lines_with_imports: set[int] = set()
    lines_with_calls: set[int] = set()
    lines_with_sink_refs: set[int] = set()
    lines_with_divs: set[int] = set()
    lines_with_loops: set[int] = set()
    lines_with_defs: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            lines_with_imports.add(node.lineno)
        elif isinstance(node, ast.Call):
            lines_with_calls.add(node.lineno)
            lines_with_sink_refs.add(node.lineno)
            if isinstance(node.func, ast.Name) and node.func.id in ("divmod", "pow"):
                lines_with_divs.add(node.lineno)
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            lines_with_sink_refs.add(node.lineno)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            lines_with_sink_refs.add(node.lineno)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
            lines_with_divs.add(node.lineno)
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
            lines_with_divs.add(node.lineno)
        elif isinstance(node, ast.While):
            lines_with_loops.add(node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines_with_defs.add(node.lineno)

    line_map = {
        "forbidden_import": lines_with_imports,
        "forbidden_sink": lines_with_sink_refs,
        "taint_flow": lines_with_calls,
        "division_risk": lines_with_divs,
        "unbounded_loop": lines_with_loops,
        "recursion": lines_with_defs,
    }
    lines_authentic = all(
        f["kind"] in line_map and f["line"] in line_map[f["kind"]] for f in sorted_findings
    )

    # Independent re-verification of ALLOWED_IMPORTS (incl. relative/star/dunder imports) and dunder/introspection.
    missed_import = False
    missed_sink = False
    safe_format_attrs = _safe_format_attr_ids(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                rt = a.name.split(".")[0]
                if rt not in effective_allowed:
                    if not any(f["kind"] == "forbidden_import" and f["line"] == node.lineno for f in sorted_findings):
                        missed_import = True
        elif isinstance(node, ast.ImportFrom):
            rt = (node.module or "").split(".")[0]
            for a in node.names:
                if (node.level > 0
                        or not rt
                        or rt not in effective_allowed
                        or a.name == "*"
                        or _is_dunder(a.name)):
                    if not any(f["kind"] == "forbidden_import" and f["line"] == node.lineno for f in sorted_findings):
                        missed_import = True
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and (
            node.id in FORBIDDEN_SINKS or _is_dunder(node.id)
        ):
            if not any(f["kind"] == "forbidden_sink" and f["line"] == node.lineno for f in sorted_findings):
                missed_sink = True
        elif isinstance(node, ast.Attribute) and (
            _is_dunder(node.attr)
            or node.attr in FORBIDDEN_DUNDER_ATTRS
            or node.attr in FORBIDDEN_INTROSPECTION_ATTRS
            or (node.attr in ("format", "format_map") and id(node) not in safe_format_attrs)
        ):
            if not any(f["kind"] == "forbidden_sink" and f["line"] == node.lineno for f in sorted_findings):
                missed_sink = True
        elif isinstance(node, ast.Subscript):
            ok_s, s_val = _try_const_str(node.slice)
            if ok_s and (
                _is_dunder(s_val)
                or s_val in FORBIDDEN_DUNDER_ATTRS
                or s_val in FORBIDDEN_INTROSPECTION_ATTRS
                or s_val in FORBIDDEN_SINKS
            ):
                if not any(f["kind"] == "forbidden_sink" and f["line"] == node.lineno for f in sorted_findings):
                    missed_sink = True

    # Verify exact agreement with a clean second invocation on same AST parameters.
    re_res = analyze_source(
        source,
        taint_sources=declared_src,
        allowed_imports=tuple(caller_allowed),
        taint_sinks=extra_sinks,
        max_ast_nodes=int(data.get("max_ast_nodes", MAX_AST_NODES_DEFAULT)),
    )
    re_ok = (
        re_res["status"] == "ANSWER"
        and re_res["output"]["findings_digest"] == output["findings_digest"]
    )
    return {
        "digest_match": output["findings_digest"] == digest_re,
        "safe_consistent": output["safe"] == (len(sorted_findings) == 0),
        "counts_consistent": (
            output["forbidden_count"] == forbidden_re
            and output["taint_count"] == taint_re
            and output["division_risk_count"] == div_re
            and output["recursion_count"] == rec_re
            and output["unbounded_loop_count"] == loop_re
        ),
        "finding_lines_authentic": lines_authentic,
        "no_missed_forbidden_import": not missed_import,
        "no_missed_forbidden_sink": not missed_sink,
        "independent_recheck_match": re_ok,
    }


# ------------------------------------------------------------------ Metamorphic fuzzing & shrinking
def _gen_value(spec: dict[str, Any], rng: random.Random) -> Any:
    kind = spec.get("type", "int")
    if kind == "int":
        return rng.randint(int(spec.get("low", -50)), int(spec.get("high", 50)))
    if kind == "float":
        lo, hi = float(spec.get("low", -50.0)), float(spec.get("high", 50.0))
        return rng.uniform(lo, hi)
    if kind == "list_int":
        n = rng.randint(int(spec.get("min_len", 1)), int(spec.get("max_len", 8)))
        lo, hi = int(spec.get("low", -20)), int(spec.get("high", 20))
        return [rng.randint(lo, hi) for _ in range(n)]
    if kind == "list_float":
        n = rng.randint(int(spec.get("min_len", 1)), int(spec.get("max_len", 8)))
        lo, hi = float(spec.get("low", -20.0)), float(spec.get("high", 20.0))
        return [rng.uniform(lo, hi) for _ in range(n)]
    raise ValueError(f"unsupported input_spec type: {kind!r}")


def _values_close(a: Any, b: Any, tol: float = 1e-6) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if not (math.isfinite(a) and math.isfinite(b)):
            return False
        return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b):
        return all(_values_close(x, y, tol) for x, y in zip(a, b))
    return a == b


def _check_relation(fn: Callable[..., Any], rel: str, args: tuple[Any, ...], rng: random.Random) -> bool:
    if rel == "idempotence":
        y1 = fn(*args)
        y2 = fn(y1)
        return _values_close(y1, y2)
    if rel == "symmetry":
        if len(args) != 2:
            return True
        return _values_close(fn(args[0], args[1]), fn(args[1], args[0]))
    if rel == "non_negative":
        y = fn(*args)
        return isinstance(y, (int, float)) and math.isfinite(y) and y >= -1e-9
    if rel == "scale_invariance":
        k = 2.0
        scaled = tuple(
            [v * k for v in a] if isinstance(a, list) else a * k
            for a in args
        )
        return _values_close(fn(*args), fn(*scaled))
    if rel == "permutation_invariance":
        if not args or not isinstance(args[0], list):
            return True
        perm = list(args[0])
        rng.shuffle(perm)
        return _values_close(fn(args[0], *args[1:]), fn(perm, *args[1:]))
    if rel == "monotonicity":
        if len(args) == 1 and isinstance(args[0], (int, float)):
            x1 = args[0]
            x2 = x1 + (1 if isinstance(x1, int) else 1.0)
            y1, y2 = fn(x1), fn(x2)
            return isinstance(y1, (int, float)) and isinstance(y2, (int, float)) and y2 + 1e-9 >= y1
        if len(args) == 2 and isinstance(args[0], (int, float)) and isinstance(args[1], (int, float)):
            lo, hi = (args[0], args[1]) if args[0] <= args[1] else (args[1], args[0])
            y1, y2 = fn(lo), fn(hi)
            return isinstance(y1, (int, float)) and isinstance(y2, (int, float)) and y2 + 1e-9 >= y1
        return True
    raise ValueError(f"unsupported metamorphic relation: {rel!r}")


def _shrink_value(val: Any) -> list[Any]:
    cands: list[Any] = []
    if type(val) is int:
        if val != 0:
            cands.append(0)
            half = int(val / 2)
            if half != val:
                cands.append(half)
            step = val - 1 if val > 0 else val + 1
            if step != val:
                cands.append(step)
    elif type(val) is float:
        if abs(val) > 1e-6:
            cands.append(0.0)
            cands.append(val * 0.5)
    elif isinstance(val, list) and len(val) > 1:
        cands.append(val[: len(val) // 2])
        cands.append(val[len(val) // 2 :])
        cands.append(val[:-1])
        cands.append(val[1:])
        for idx, elem in enumerate(val[:4]):
            for sub in _shrink_value(elem):
                nxt = list(val)
                nxt[idx] = sub
                cands.append(nxt)
    return cands


def _shrink_args(
    fn: Callable[..., Any],
    rel: str,
    args: tuple[Any, ...],
    rng: random.Random,
    shrink_steps: int,
) -> tuple[Any, ...]:
    cur = args
    for _ in range(shrink_steps):
        improved = False
        for i in range(len(cur)):
            for cand_i in _shrink_value(cur[i]):
                trial = list(cur)
                trial[i] = cand_i
                trial_t = tuple(trial)
                try:
                    ok = _check_relation(fn, rel, trial_t, random.Random(0))
                except Exception:
                    ok = False
                if not ok:
                    cur = trial_t
                    improved = True
                    break
            if improved:
                break
        if not improved:
            break
    return cur


def _safe_eval_expr_ast(node: ast.AST, env: dict[str, Any]) -> Any:
    """Safely evaluate bounded pure arithmetic/comparison AST expressions (zero code execution)."""
    if isinstance(node, ast.Constant) and type(node.value) in (int, float, bool):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            raise ValueError(f"unknown variable {node.id!r}")
        return env[node.id]
    if isinstance(node, ast.UnaryOp):
        v = _safe_eval_expr_ast(node.operand, env)
        if isinstance(node.op, ast.UAdd):
            return +v
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.Not):
            return not v
    if isinstance(node, ast.BinOp):
        lv = _safe_eval_expr_ast(node.left, env)
        rv = _safe_eval_expr_ast(node.right, env)
        if isinstance(node.op, ast.Add):
            return lv + rv
        if isinstance(node.op, ast.Sub):
            return lv - rv
        if isinstance(node.op, ast.Mult):
            return lv * rv
        if isinstance(node.op, ast.Div):
            return lv / rv
        if isinstance(node.op, ast.FloorDiv):
            return lv // rv
        if isinstance(node.op, ast.Mod):
            return lv % rv
        if isinstance(node.op, ast.Pow):
            if abs(rv) > 16:
                raise ValueError("exponent out of bounds")
            return lv ** rv
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn_name = node.func.id
        vals = [_safe_eval_expr_ast(a, env) for a in node.args]
        safe_funcs = {
            "abs": abs, "min": min, "max": max, "sum": sum, "len": len, "sorted": sorted,
        }
        if fn_name in safe_funcs:
            return safe_funcs[fn_name](*vals)
    raise ValueError("unsupported AST expression node")


def metamorphic_fuzz(
    fn_or_spec: Callable[..., Any] | dict[str, Any],
    *,
    input_spec: list[dict[str, Any]],
    relations: tuple[str, ...] | list[str],
    seed: int = 0,
    trials: int = 100,
    shrink_steps: int = 50,
    engine: str = "stdlib",
) -> dict[str, Any]:
    """Deterministic metamorphic property fuzzer with greedy counterexample shrinking."""
    if engine == "hypothesis":
        try:
            import hypothesis
            from hypothesis import strategies as st
        except ImportError as exc:
            return _dep_abstain(exc.name or "hypothesis")
        _ = (hypothesis, st)  # Optional wheel verified present; run deterministic strategy below.
    elif engine != "stdlib":
        return _abstain(f"unsupported fuzzing engine: {engine!r}")

    if callable(fn_or_spec):
        fn: Callable[..., Any] = fn_or_spec
    elif isinstance(fn_or_spec, dict) and "expr" in fn_or_spec and "params" in fn_or_spec:
        try:
            expr_ast = ast.parse(str(fn_or_spec["expr"]), mode="eval").body
        except SyntaxError as exc:
            return _abstain(f"invalid metamorphic expr: {exc.msg}")
        params = [str(p) for p in fn_or_spec["params"]]

        def _expr_fn(*args: Any) -> Any:
            return _safe_eval_expr_ast(expr_ast, dict(zip(params, args)))

        fn = _expr_fn
    else:
        return _abstain("fn_or_spec must be a callable or {expr, params} dict")

    if not isinstance(input_spec, list) or not input_spec or not relations:
        return _abstain("input_spec and relations must be non-empty")

    rng = random.Random(seed)
    trials_run = 0
    for _ in range(int(trials)):
        try:
            args = tuple(_gen_value(s, rng) for s in input_spec)
        except ValueError as exc:
            return _abstain(str(exc))
        trials_run += 1
        for rel in relations:
            try:
                ok = _check_relation(fn, str(rel), args, rng)
            except Exception as exc:
                shrunk = _shrink_args(fn, str(rel), args, rng, int(shrink_steps))
                return {
                    "passed": False,
                    "engine": engine,
                    "engine_requested": engine,
                    "engine_used": "stdlib",
                    "trials_run": trials_run,
                    "violations": 1,
                    "relation": str(rel),
                    "counterexample": list(shrunk),
                    "error": f"{type(exc).__name__}: {exc}",
                    "seed": seed,
                    "authority_created": False,
                }
            if not ok:
                shrunk = _shrink_args(fn, str(rel), args, rng, int(shrink_steps))
                return {
                    "passed": False,
                    "engine": engine,
                    "engine_requested": engine,
                    "engine_used": "stdlib",
                    "trials_run": trials_run,
                    "violations": 1,
                    "relation": str(rel),
                    "counterexample": list(shrunk),
                    "error": None,
                    "seed": seed,
                    "authority_created": False,
                }

    return {
        "passed": True,
        "engine": engine,
        "engine_requested": engine,
        "engine_used": "stdlib",
        "trials_run": trials_run,
        "violations": 0,
        "relation": None,
        "counterexample": None,
        "error": None,
        "seed": seed,
        "authority_created": False,
    }


def gate_l4_candidate(
    source: str,
    *,
    fn: Callable[..., Any] | None = None,
    input_spec: list[dict[str, Any]] | None = None,
    relations: tuple[str, ...] | list[str] = (),
    taint_sources: tuple[str, ...] | list[str] = (),
    allowed_imports: tuple[str, ...] | list[str] = (),
    seed: int = 0,
    trials: int = 100,
    engine: str = "stdlib",
) -> dict[str, Any]:
    """Mandatory L4 static + metamorphic safety gate returning a compact verdict."""
    static_res = analyze_source(source, taint_sources=taint_sources, allowed_imports=allowed_imports)
    if static_res["status"] != "ANSWER":
        return {
            "passed": False,
            "blocking_findings": [{"kind": "abstain", "line": 0, "symbol": "source", "detail": "; ".join(static_res["missing"])}],
            "taint_flows": [],
            "division_risks": [],
            "recursion_cycles": [],
            "counterexample": None,
            "findings_digest": None,
            "authority_created": False,
        }

    findings = static_res["certificate"]["findings"]
    taint_flows = [f for f in findings if f["kind"] == "taint_flow"]
    division_risks = [f for f in findings if f["kind"] == "division_risk"]
    recursion_cycles = [f for f in findings if f["kind"] == "recursion"]
    counterexample = None
    fuzz_passed = True

    if fn is not None and input_spec and relations:
        fres = metamorphic_fuzz(fn, input_spec=input_spec, relations=relations, seed=seed, trials=trials, engine=engine)
        if fres.get("abstention_state") == "DEPENDENCY_UNAVAILABLE":
            return {
                "passed": False,
                "blocking_findings": [{"kind": "dependency", "line": 0, "symbol": engine, "detail": "; ".join(fres["missing"])}],
                "taint_flows": taint_flows,
                "division_risks": division_risks,
                "recursion_cycles": recursion_cycles,
                "counterexample": None,
                "findings_digest": static_res["output"]["findings_digest"],
                "authority_created": False,
            }
        fuzz_passed = bool(fres.get("passed"))
        counterexample = fres.get("counterexample")

    return {
        "passed": (len(findings) == 0) and fuzz_passed,
        "blocking_findings": findings,
        "taint_flows": taint_flows,
        "division_risks": division_risks,
        "recursion_cycles": recursion_cycles,
        "counterexample": counterexample,
        "findings_digest": static_res["output"]["findings_digest"],
        "authority_created": False,
    }
