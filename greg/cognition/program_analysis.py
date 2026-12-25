"""Scientific Organ #26: Static AST Taint-Flow, Forbidden-Sink, Interval/Recursion & Metamorphic Fuzzer.

Mandatory safety gate for L4 synthesized capabilities (4A-Drift-Reversible).
Uses pure Python stdlib ``ast.parse`` with ZERO code execution and ZERO dangerous imports.
All forbidden module and sink identifiers are stored strictly as string literals.
Optional ``engine="hypothesis"`` imports ``hypothesis`` lazily and abstains with
``DEPENDENCY_UNAVAILABLE`` if absent.

Note: Static AST analysis is defense-in-depth and NOT a standalone execution
sandbox; L4 candidate execution must remain paired with a restricted runtime
sandbox (e.g., restricted builtins, Wasmtime fuel metering, or OS isolation).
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

# Capability-safe per-module pure leaf symbol allowlist (string literals only; ZERO bare builtin callables).
# Excludes module re-exports (sys, os, _os, _sys, bltns, builtins, inspect, importlib, operator, codecs,
# contextlib, copyreg, warnings, _warnings, types, _thread), random, string.Formatter/Template, and file I/O.
ALLOWED_MODULE_ATTRS: dict[str, frozenset[str]] = {
    "math": frozenset({
        "acos", "acosh", "asin", "asinh", "atan", "atan2", "atanh", "cbrt", "ceil", "comb",
        "copysign", "cos", "cosh", "degrees", "dist", "e", "erf", "erfc", "exp", "exp2",
        "expm1", "fabs", "factorial", "floor", "fmod", "frexp", "fsum", "gamma", "gcd",
        "hypot", "inf", "isclose", "isfinite", "isinf", "isnan", "isqrt", "lcm", "ldexp",
        "lgamma", "log", "log10", "log1p", "log2", "modf", "nan", "nextafter", "perm",
        "pi", "pow", "prod", "radians", "remainder", "sin", "sinh", "sqrt", "sumprod",
        "tan", "tanh", "tau", "trunc", "ulp",
    }),
    "cmath": frozenset({
        "acos", "acosh", "asin", "asinh", "atan", "atanh", "cos", "cosh", "e", "exp",
        "inf", "infj", "isclose", "isfinite", "isinf", "isnan", "log", "log10", "nan",
        "nanj", "phase", "pi", "polar", "rect", "sin", "sinh", "sqrt", "tan", "tanh", "tau",
    }),
    "statistics": frozenset({
        "NormalDist", "StatisticsError", "correlation", "covariance", "fmean",
        "geometric_mean", "harmonic_mean", "linear_regression", "mean", "median",
        "median_grouped", "median_high", "median_low", "mode", "multimode",
        "pstdev", "pvariance", "quantiles", "stdev", "variance",
    }),
    "fractions": frozenset({"Fraction"}),
    "decimal": frozenset({
        "Decimal", "InvalidOperation", "DivisionByZero", "ROUND_HALF_UP",
        "ROUND_HALF_EVEN", "ROUND_DOWN", "ROUND_UP", "ROUND_CEILING", "ROUND_FLOOR",
    }),
    "numbers": frozenset({"Complex", "Integral", "Number", "Rational", "Real"}),
    "itertools": frozenset({
        "accumulate", "batched", "chain", "combinations", "combinations_with_replacement",
        "compress", "count", "cycle", "dropwhile", "filterfalse", "groupby", "islice",
        "pairwise", "permutations", "product", "repeat", "starmap", "takewhile", "tee",
        "zip_longest",
    }),
    "functools": frozenset({
        "lru_cache", "cache", "reduce", "partial", "cmp_to_key", "total_ordering",
    }),
    "collections": frozenset({
        "deque", "Counter", "defaultdict", "OrderedDict", "namedtuple", "ChainMap",
    }),
    "heapq": frozenset({
        "heapify", "heappop", "heappush", "heappushpop", "heapreplace", "merge",
        "nlargest", "nsmallest",
    }),
    "bisect": frozenset({
        "bisect", "bisect_left", "bisect_right", "insort", "insort_left", "insort_right",
    }),
    "typing": frozenset({
        "AbstractSet", "Annotated", "Any", "AnyStr", "Callable", "ChainMap", "ClassVar",
        "Collection", "Concatenate", "Container", "Counter", "DefaultDict", "Deque",
        "Dict", "Final", "FrozenSet", "Generator", "Generic", "Hashable", "ItemsView",
        "Iterable", "Iterator", "KeysView", "List", "Literal", "LiteralString", "Mapping",
        "MappingView", "Match", "MutableMapping", "MutableSequence", "MutableSet",
        "NamedTuple", "Never", "NewType", "NoReturn", "NotRequired", "Optional",
        "OrderedDict", "ParamSpec", "Pattern", "Protocol", "Required", "Reversible",
        "Self", "Sequence", "Set", "Sized", "SupportsAbs", "SupportsBytes",
        "SupportsComplex", "SupportsFloat", "SupportsIndex", "SupportsInt", "SupportsRound",
        "Tuple", "Type", "TypeAlias", "TypeGuard", "TypeVar", "TypeVarTuple", "TypedDict",
        "Union", "Unpack", "ValuesView", "cast", "final", "overload", "override",
        "runtime_checkable",
    }),
    "dataclasses": frozenset({
        "dataclass", "field", "asdict", "astuple", "replace", "fields",
    }),
    "enum": frozenset({
        "Enum", "IntEnum", "StrEnum", "Flag", "IntFlag", "auto",
    }),
    "re": frozenset({
        "compile", "match", "search", "fullmatch", "findall", "finditer", "sub", "subn",
        "split", "escape", "IGNORECASE", "MULTILINE", "DOTALL", "ASCII", "VERBOSE",
        "Pattern", "Match",
    }),
    "json": frozenset({"loads", "dumps", "JSONDecodeError"}),
    "copy": frozenset({"copy", "deepcopy"}),
    "hashlib": frozenset({"sha256", "sha512", "sha1", "md5", "blake2b", "blake2s"}),
    "hmac": frozenset({"new", "compare_digest", "digest"}),
    "struct": frozenset({"pack", "unpack", "calcsize", "Struct", "error"}),
    "abc": frozenset({"ABC", "abstractmethod"}),
    "array": frozenset({"array"}),
    "string": frozenset({
        "ascii_letters", "ascii_lowercase", "ascii_uppercase", "digits", "hexdigits",
        "octdigits", "punctuation", "whitespace", "printable",
    }),
}

# Derived strict pure-Python safe-import allowlist for backwards compatibility.
ALLOWED_IMPORTS = frozenset(ALLOWED_MODULE_ATTRS)

# Kept exported for backwards compatibility with callers/tests inspecting the list.
FORBIDDEN_IMPORTS = frozenset({
    "os", "subprocess", "socket", "urllib", "http", "requests", "httpx",
    "shutil", "pathlib", "ctypes", "pickle", "marshal", "importlib",
    "runpy", "multiprocessing", "threading", "sys", "posix", "nt",
    "builtins", "asyncio", "webbrowser", "pty", "ftplib", "smtplib", "telnetlib",
    "io", "_io", "_posixsubprocess", "operator", "inspect", "codecs", "gc",
    "code", "codeop", "tempfile", "sqlite3", "ssl", "mmap", "signal",
    "types", "linecache", "zipfile", "tarfile", "pdb", "resource", "glob",
    "traceback", "posixpath", "random", "contextlib", "copyreg", "warnings",
    "_thread",
})

FORBIDDEN_SINKS = frozenset({
    "eval", "exec", "compile", "__import__", "__builtins__", "open", "getattr",
    "setattr", "delattr", "globals", "locals", "vars", "breakpoint", "input",
    "memoryview", "help", "license", "copyright", "credits", "exit", "quit",
    "type",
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

FORBIDDEN_ATTR_SINKS = (FORBIDDEN_SINKS - {"compile"}) | frozenset({
    "system", "popen", "fork", "forkpty", "spawn", "spawnl", "spawnle",
    "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe",
    "posix_spawn", "posix_spawnp",
    "execv", "execve", "execvp", "execl", "execle", "execlp", "execlpe", "execvpe",
    "Popen", "check_call", "check_output", "getoutput", "getstatusoutput",
    "urlopen", "urlretrieve", "unlink", "rmtree", "remove", "write_text",
    "write_bytes", "read_text", "read_bytes", "import_module",
    "bltns", "builtins", "sys", "os", "_os", "_sys", "_io", "io",
    "inspect", "importlib", "operator", "codecs", "contextlib", "copyreg",
    "warnings", "_warnings", "types", "_thread", "subprocess", "posix", "nt",
    "modules", "_getframe", "addaudithook", "settrace", "setprofile", "meta_path",
    "attrgetter", "methodcaller", "itemgetter",
    "fdopen", "environ", "listdir", "scandir", "walk",
    "getenv", "putenv", "unsetenv", "kill", "killpg",
    "chmod", "chown", "rename", "mkdir", "makedirs", "rmdir", "removedirs",
    "symlink", "link", "truncate", "chdir", "chroot", "setuid", "setgid",
    "sendfile", "copy_file_range", "mknod", "mkfifo", "utime",
    "getsource", "currentframe", "start_new_thread",
    "fromfile", "tofile",
    "Formatter", "vformat", "_vformat", "get_field", "get_value",
    "convert_field", "format_field", "format_map",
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


def _fn_header_exprs(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.expr]:
    """Return enclosing-scope expressions evaluated when defining a function."""
    exprs: list[ast.expr] = [
        *node.args.defaults,
        *(d for d in node.args.kw_defaults if d is not None),
    ]
    all_args = [
        *node.args.posonlyargs,
        *node.args.args,
        *([node.args.vararg] if node.args.vararg is not None else []),
        *node.args.kwonlyargs,
        *([node.args.kwarg] if node.args.kwarg is not None else []),
    ]
    for arg in all_args:
        if arg.annotation is not None:
            exprs.append(arg.annotation)
    if node.returns is not None:
        exprs.append(node.returns)
    exprs.extend(node.decorator_list)
    return exprs


def _class_header_exprs(node: ast.ClassDef) -> list[ast.expr]:
    """Return enclosing-scope expressions evaluated when defining a class."""
    return [*node.bases, *(kw.value for kw in node.keywords), *node.decorator_list]


def _walk_same_scope(nodes: list[ast.stmt]) -> list[ast.AST]:
    """Walk AST nodes without descending into nested def/async def/class/lambda bodies."""
    visited: list[ast.AST] = []
    stack: list[ast.AST] = list(nodes)
    while stack:
        cur = stack.pop()
        visited.append(cur)
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack.extend(_fn_header_exprs(cur))
            continue
        if isinstance(cur, ast.ClassDef):
            stack.extend(_class_header_exprs(cur))
            continue
        if isinstance(cur, ast.Lambda):
            stack.extend(cur.args.defaults)
            stack.extend(d for d in cur.args.kw_defaults if d is not None)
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


def _block_assigned_names(stmts: list[ast.stmt]) -> set[str]:
    """Collect variable names potentially rebound anywhere in the same scope inside stmts."""
    out: set[str] = set()
    for n in _walk_same_scope(stmts):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                out.update(_target_names(t))
        elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            out.update(_target_names(n.target))
        elif isinstance(n, (ast.For, ast.AsyncFor)):
            out.update(_target_names(n.target))
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            for item in n.items:
                if item.optional_vars is not None:
                    out.update(_target_names(item.optional_vars))
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.add(n.name)
        elif isinstance(n, ast.Match):
            for case in n.cases:
                out.update(_pattern_names(case.pattern))
        elif isinstance(n, ast.Delete):
            for t in n.targets:
                out.update(_target_names(t))
    return out


def _collect_non_import_bindings(tree: ast.AST) -> dict[str, list[int]]:
    """Map every name assigned/bound/shadowed outside import statements to its source lines."""
    bound: dict[str, list[int]] = {}

    def _add(nm: str, lineno: int) -> None:
        if nm:
            bound.setdefault(nm, []).append(lineno)

    for n in ast.walk(tree):
        ln = getattr(n, "lineno", 1)
        if isinstance(n, ast.Assign):
            for t in n.targets:
                for nm in _target_names(t):
                    _add(nm, ln)
        elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)):
            for nm in _target_names(n.target):
                _add(nm, ln)
        elif isinstance(n, (ast.For, ast.AsyncFor)):
            for nm in _target_names(n.target):
                _add(nm, ln)
        elif isinstance(n, ast.comprehension):
            for nm in _target_names(n.target):
                _add(nm, ln)
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            for item in n.items:
                if item.optional_vars is not None:
                    for nm in _target_names(item.optional_vars):
                        _add(nm, ln)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            _add(n.name, ln)
        elif isinstance(n, ast.arg):
            _add(n.arg, getattr(n, "lineno", ln))
        elif isinstance(n, ast.ExceptHandler) and n.name:
            _add(n.name, ln)
        elif isinstance(n, ast.Match):
            for case in n.cases:
                for nm in _pattern_names(case.pattern):
                    _add(nm, getattr(case.pattern, "lineno", ln))
        elif isinstance(n, ast.Delete):
            for t in n.targets:
                for nm in _target_names(t):
                    _add(nm, ln)
    return bound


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

    caller_allowed = frozenset(
        str(x).strip()
        for x in allowed_imports
        if isinstance(x, str)
        and str(x).strip()
        and not any(part.startswith("_") or _is_dunder(part) for part in str(x).strip().split("."))
    )
    declared_sources = frozenset(str(x) for x in taint_sources)
    caller_taint_sinks = frozenset(str(x) for x in taint_sinks)
    sink_names = DEFAULT_TAINT_SINKS | caller_taint_sinks

    findings: list[dict[str, Any]] = []
    aliases: dict[str, str] = {}
    module_aliases: dict[str, str] = {}
    module_alias_lines: dict[str, list[int]] = {}
    conflicted_module_aliases: set[str] = set()
    safe_re_compile_aliases: set[str] = set()
    re_compile_lines: dict[str, list[int]] = {}
    non_re_import_bindings: set[str] = set()

    top_level_from_ids = {id(s) for s in tree.body if isinstance(s, ast.ImportFrom)}
    # Pass 1: Strict exact-module & per-module symbol allowlist; reject ALL relative, star, and _/dunder imports.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                mod_name = alias.name
                bound = alias.asname or mod_name.split(".")[0]
                aliases[bound] = mod_name
                if bound in module_aliases and module_aliases[bound] != mod_name:
                    conflicted_module_aliases.add(bound)
                    findings.append({
                        "kind": "forbidden_sink",
                        "line": node.lineno,
                        "symbol": bound,
                        "detail": f"module alias {bound!r} mixes incompatible modules",
                    })
                elif bound in safe_re_compile_aliases:
                    safe_re_compile_aliases.discard(bound)
                    conflicted_module_aliases.add(bound)
                    findings.append({
                        "kind": "forbidden_sink",
                        "line": node.lineno,
                        "symbol": bound,
                        "detail": f"re.compile alias {bound!r} shadowed by import",
                    })
                elif bound in non_re_import_bindings:
                    conflicted_module_aliases.add(bound)
                    findings.append({
                        "kind": "forbidden_sink",
                        "line": node.lineno,
                        "symbol": bound,
                        "detail": f"module alias {bound!r} shadowed by from-import",
                    })
                else:
                    module_aliases[bound] = mod_name
                module_alias_lines.setdefault(bound, []).append(node.lineno)

                parts = mod_name.split(".")
                bad_part = any(p.startswith("_") or _is_dunder(p) for p in parts)
                if bad_part or (mod_name not in ALLOWED_MODULE_ATTRS and mod_name not in caller_allowed):
                    findings.append({
                        "kind": "forbidden_import",
                        "line": node.lineno,
                        "symbol": mod_name,
                        "detail": f"module import {mod_name!r} is not in ALLOWED_MODULE_ATTRS",
                    })
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            mod_parts = mod.split(".") if mod else []
            mod_bad = (not mod) or any(p.startswith("_") or _is_dunder(p) for p in mod_parts)
            for alias in node.names:
                sym = alias.name
                full = f"{mod}.{sym}" if mod else sym
                bound = alias.asname or sym
                aliases[bound] = full
                if bound in module_aliases:
                    conflicted_module_aliases.add(bound)
                    findings.append({
                        "kind": "forbidden_sink",
                        "line": node.lineno,
                        "symbol": bound,
                        "detail": f"module alias {bound!r} shadowed by from-import {full!r}",
                    })

                sym_bad = (
                    node.level > 0
                    or mod_bad
                    or sym == "*"
                    or sym.startswith("_")
                    or _is_dunder(sym)
                )
                if not sym_bad:
                    if mod in ALLOWED_MODULE_ATTRS:
                        sym_bad = sym not in ALLOWED_MODULE_ATTRS[mod]
                    elif mod in caller_allowed:
                        sym_bad = (
                            sym in FORBIDDEN_SINKS
                            or sym in FORBIDDEN_ATTR_SINKS
                            or sym in FORBIDDEN_DUNDER_ATTRS
                            or sym in FORBIDDEN_INTROSPECTION_ATTRS
                        )
                    else:
                        sym_bad = True

                if sym_bad:
                    if bound in safe_re_compile_aliases:
                        safe_re_compile_aliases.discard(bound)
                    non_re_import_bindings.add(bound)
                    findings.append({
                        "kind": "forbidden_import",
                        "line": node.lineno,
                        "symbol": full,
                        "detail": f"from-import {full!r} is not permitted by ALLOWED_MODULE_ATTRS",
                    })
                elif mod == "re" and sym == "compile" and id(node) in top_level_from_ids:
                    if bound in non_re_import_bindings:
                        safe_re_compile_aliases.discard(bound)
                        findings.append({
                            "kind": "forbidden_sink",
                            "line": node.lineno,
                            "symbol": bound,
                            "detail": f"re.compile alias {bound!r} conflicts with another binding",
                        })
                    else:
                        safe_re_compile_aliases.add(bound)
                        re_compile_lines.setdefault(bound, []).append(node.lineno)
                else:
                    if bound in safe_re_compile_aliases:
                        safe_re_compile_aliases.discard(bound)
                        findings.append({
                            "kind": "forbidden_sink",
                            "line": node.lineno,
                            "symbol": bound,
                            "detail": f"re.compile alias {bound!r} shadowed by from-import {full!r}",
                        })
                    non_re_import_bindings.add(bound)

    # Detect any reassignment/shadowing of tracked module aliases or safe re.compile aliases (fail closed).
    non_import_bindings = _collect_non_import_bindings(tree)
    for mod_alias in sorted(module_aliases):
        if mod_alias in non_import_bindings:
            conflicted_module_aliases.add(mod_alias)
            for ln in non_import_bindings[mod_alias]:
                findings.append({
                    "kind": "forbidden_sink",
                    "line": ln,
                    "symbol": mod_alias,
                    "detail": f"module alias {mod_alias!r} reassigned or shadowed",
                })
    for rc_alias in list(safe_re_compile_aliases):
        if rc_alias in non_import_bindings or rc_alias in conflicted_module_aliases:
            safe_re_compile_aliases.discard(rc_alias)
            for ln in non_import_bindings.get(rc_alias, re_compile_lines.get(rc_alias, [1])):
                findings.append({
                    "kind": "forbidden_sink",
                    "line": ln,
                    "symbol": rc_alias,
                    "detail": f"re.compile alias {rc_alias!r} reassigned or shadowed",
                })

    active_module_aliases = {
        k: v for k, v in module_aliases.items() if k not in conflicted_module_aliases
    }
    safe_re_compile_names = frozenset(safe_re_compile_aliases)
    # Remove poisoned safe_re_compile_names from aliases only if not needed? Keep aliases for taint resolution.

    def _is_safe_re_compile_node(node: ast.AST) -> bool:
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "compile"
            and isinstance(node.value, ast.Name)
            and active_module_aliases.get(node.value.id) == "re"
        ):
            return True
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node.id in safe_re_compile_names
        ):
            return True
        return False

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
                        or (root in FORBIDDEN_IMPORTS and root not in caller_allowed)):
                    if aliases.get(target_name) != resolved:
                        aliases[target_name] = resolved
                        changed = True

    # Pass 2b: Structural full-AST check for forbidden sinks, ALL dunder Names/Attrs,
    # FORBIDDEN_ATTR_SINKS, tracked module attribute allowlists, bare module escapes,
    # introspection attrs, constant-folded dunder/sink Subscripts, and unsafe format calls.
    safe_format_attrs = _safe_format_attr_ids(tree)
    attr_value_ids = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in module_aliases and id(node) not in attr_value_ids:
                findings.append({
                    "kind": "forbidden_sink",
                    "line": node.lineno,
                    "symbol": node.id,
                    "detail": f"bare allowed module reference {node.id!r} cannot escape attribute access",
                })
            elif node.id in FORBIDDEN_SINKS or _is_dunder(node.id):
                if not (node.id == "compile" and node.id in safe_re_compile_names):
                    findings.append({
                        "kind": "forbidden_sink",
                        "line": node.lineno,
                        "symbol": node.id,
                        "detail": f"forbidden sink or dunder reference {node.id!r}",
                    })
        elif isinstance(node, ast.Attribute):
            if (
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
            elif node.attr in FORBIDDEN_ATTR_SINKS:
                findings.append({
                    "kind": "forbidden_sink",
                    "line": node.lineno,
                    "symbol": node.attr,
                    "detail": f"forbidden attribute sink {node.attr!r}",
                })
            elif node.attr == "compile" and not _is_safe_re_compile_node(node):
                findings.append({
                    "kind": "forbidden_sink",
                    "line": node.lineno,
                    "symbol": node.attr,
                    "detail": "forbidden compile attribute on non-re target",
                })
            elif node.attr in ("format", "format_map") and id(node) not in safe_format_attrs:
                findings.append({
                    "kind": "forbidden_sink",
                    "line": node.lineno,
                    "symbol": node.attr,
                    "detail": f"forbidden format reflection attribute {node.attr!r}",
                })
            elif isinstance(node.value, ast.Name) and node.value.id in module_aliases:
                mod_name = module_aliases[node.value.id]
                if node.value.id in conflicted_module_aliases:
                    findings.append({
                        "kind": "forbidden_sink",
                        "line": node.lineno,
                        "symbol": f"{node.value.id}.{node.attr}",
                        "detail": f"attribute access on shadowed module alias {node.value.id!r}",
                    })
                elif mod_name in ALLOWED_MODULE_ATTRS:
                    if node.attr not in ALLOWED_MODULE_ATTRS[mod_name]:
                        findings.append({
                            "kind": "forbidden_sink",
                            "line": node.lineno,
                            "symbol": f"{mod_name}.{node.attr}",
                            "detail": f"attribute {node.attr!r} is not in ALLOWED_MODULE_ATTRS[{mod_name!r}]",
                        })
                elif mod_name in caller_allowed:
                    if node.attr.startswith("_"):
                        findings.append({
                            "kind": "forbidden_sink",
                            "line": node.lineno,
                            "symbol": f"{mod_name}.{node.attr}",
                            "detail": f"private attribute {node.attr!r} is not permitted on module {mod_name!r}",
                        })
        elif isinstance(node, ast.Subscript):
            ok_s, s_val = _try_const_str(node.slice)
            if ok_s and (
                _is_dunder(s_val)
                or s_val in FORBIDDEN_DUNDER_ATTRS
                or s_val in FORBIDDEN_INTROSPECTION_ATTRS
                or s_val in FORBIDDEN_SINKS
                or s_val in FORBIDDEN_ATTR_SINKS
            ):
                findings.append({
                    "kind": "forbidden_sink",
                    "line": node.lineno,
                    "symbol": s_val,
                    "detail": f"forbidden reflection subscript {s_val!r}",
                })

    def _is_forbidden_callable(resolved: str, func_node: ast.AST | None = None) -> bool:
        if not resolved:
            return False
        if func_node is not None and _is_safe_re_compile_node(func_node):
            return False
        parts = resolved.split(".")
        leaf = parts[-1]
        root = parts[0]
        if leaf in FORBIDDEN_SINKS or _is_dunder(leaf):
            return True
        if len(parts) > 1 and (leaf in FORBIDDEN_ATTR_SINKS or leaf in FORBIDDEN_INTROSPECTION_ATTRS):
            return True
        if root in FORBIDDEN_IMPORTS and root not in caller_allowed:
            return True
        return False

    def _is_taint_sink_callable(resolved: str, func_node: ast.AST | None = None) -> bool:
        if not resolved:
            return False
        if func_node is not None and _is_safe_re_compile_node(func_node) and "compile" not in caller_taint_sinks:
            return False
        leaf = resolved.split(".")[-1]
        return leaf in sink_names or _is_forbidden_callable(resolved, func_node)

    # Pass 3: Forbidden sinks, division guards, unbounded loops, and intra-procedural taint-flow.
    loop_budget = [256]
    loop_states: dict[int, set[str]] = {}
    in_loop_fixpoint = [False]
    nested_loop_changed = [False]

    def _widen_nested_states(nodes: list[ast.AST], names: set[str]) -> None:
        if not names:
            return
        for n in nodes:
            if isinstance(n, (ast.While, ast.For, ast.AsyncFor, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
                loop_states.setdefault(id(n), set()).update(names)

    def _run_fixpoint_loop(
        stmt: ast.While | ast.For | ast.AsyncFor,
        cur_guards: set[str],
        init_tainted: set[str],
        base_body_guards: set[str],
        loop_mut: set[str],
        bound_names: set[str],
        has_continue: bool,
        may_tainted: set[str] | None,
        enclosing_break_tainted: set[str] | None,
        enclosing_break_hit: list[bool] | None,
    ) -> tuple[set[str], set[str]]:
        is_while = isinstance(stmt, ast.While)
        is_outer = not in_loop_fixpoint[0]
        state = loop_states.setdefault(id(stmt), set())
        before_state = set(state)
        state.update(init_tainted)
        body_g = set(base_body_guards)
        else_t_in = set(state)
        break_may: set[str] = set()

        def _single_pass(pass_in: set[str], pass_break: set[str]) -> tuple[set[str], set[str], set[str]]:
            if is_while:
                test_g = set(cur_guards)
                test_t = set(pass_in)
                _scan_expr(stmt.test, test_g, test_t)
                b_in = test_t
                e_in = test_t
            else:
                b_in = set(pass_in)
                e_in = set(pass_in)
            body_may = set(b_in)
            bg, bt = _scan_block(stmt.body, set(base_body_guards), b_in, body_may, pass_break)
            if may_tainted is not None:
                may_tainted.update(body_may)
            carry = (b_in | bt | body_may) if has_continue else (b_in | bt)
            return bg, e_in, carry

        if is_outer:
            max_iters = max(2, min(64, len(loop_mut) + len(bound_names) + 2))
            in_loop_fixpoint[0] = True
            converged = False
            try:
                for _ in range(max_iters):
                    if loop_budget[0] <= 0:
                        break
                    loop_budget[0] -= 1
                    nested_loop_changed[0] = False
                    break_may = set()
                    body_g, else_t_in, carry = _single_pass(set(state), break_may)
                    grew = not carry.issubset(state)
                    state.update(carry)
                    if not grew and not nested_loop_changed[0]:
                        converged = True
                        break
                    if loop_budget[0] <= 0:
                        break
                if not converged:
                    # Fail closed on max_iters truncation or shared budget exhaustion.
                    widened = loop_mut | bound_names
                    state.update(widened)
                    _widen_nested_states(_walk_same_scope(stmt.body), widened)
                    break_may = set()
                    body_g, else_t_in, carry = _single_pass(set(state), break_may)
                    state.update(carry)
            finally:
                in_loop_fixpoint[0] = False
                nested_loop_changed[0] = False
        else:
            if loop_budget[0] > 0:
                loop_budget[0] -= 1
            body_g, else_t_in, carry = _single_pass(set(state), break_may)
            state.update(carry)
            if state != before_state:
                nested_loop_changed[0] = True

        base_exit_guards = cur_guards if is_while else base_body_guards
        else_g, else_t = _scan_block(
            stmt.orelse,
            base_exit_guards,
            set(else_t_in),
            may_tainted,
            enclosing_break_tainted,
            enclosing_break_hit,
        )
        post_guards = (
            _invalidate_guards(base_exit_guards, loop_mut | (bound_names if is_while else set()))
            & body_g
            & (else_g if stmt.orelse else base_exit_guards)
        )
        post_tainted = state | break_may | else_t
        if may_tainted is not None:
            may_tainted.update(post_tainted)
        return post_guards, post_tainted

    def _scan_block(
        stmts: list[ast.stmt],
        guards: set[str],
        tainted: set[str],
        may_tainted: set[str] | None = None,
        break_tainted: set[str] | None = None,
        break_hit: list[bool] | None = None,
    ) -> tuple[set[str], set[str]]:
        cur_guards = set(guards)
        cur_tainted = set(tainted)
        if may_tainted is not None:
            may_tainted.update(cur_tainted)
        for stmt in stmts:
            if isinstance(stmt, ast.Assert):
                _scan_expr(stmt.test, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                named_t = [nm for sub in ast.walk(stmt.test) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                t_g, _ = _extract_nonzero_guards(stmt.test)
                cur_guards |= _invalidate_guards(t_g, named_t)
                if stmt.msg is not None:
                    _scan_expr(stmt.msg, cur_guards, cur_tainted)
                    if may_tainted is not None:
                        may_tainted.update(cur_tainted)
                continue

            if isinstance(stmt, ast.If):
                _scan_expr(stmt.test, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                named_t = [nm for sub in ast.walk(stmt.test) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                t_g, f_g = _extract_nonzero_guards(stmt.test)
                t_g = _invalidate_guards(t_g, named_t)
                f_g = _invalidate_guards(f_g, named_t)
                body_g, body_t = _scan_block(stmt.body, cur_guards | t_g, cur_tainted, may_tainted, break_tainted, break_hit)
                else_g, else_t = _scan_block(stmt.orelse, cur_guards | f_g, cur_tainted, may_tainted, break_tainted, break_hit)
                # Guard fallthrough if `if denom == 0: return/raise`, and drop branch-reassigned vars.
                body_exits = _stmts_always_exit(stmt.body)
                else_exits = _stmts_always_exit(stmt.orelse)
                if body_exits and not else_exits:
                    cur_guards = else_g if stmt.orelse else (cur_guards | f_g)
                    cur_tainted = else_t if stmt.orelse else set(cur_tainted)
                elif else_exits and not body_exits:
                    cur_guards = body_g
                    cur_tainted = body_t
                else:
                    cur_guards = body_g & (else_g if stmt.orelse else cur_guards)
                    cur_tainted = body_t | (else_t if stmt.orelse else set(cur_tainted))
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                continue

            if isinstance(stmt, ast.While):
                loop_mut = _block_assigned_names(stmt.body) | _block_assigned_names(stmt.orelse)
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
                named_t = [nm for sub in ast.walk(stmt.test) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                t_g, _ = _extract_nonzero_guards(stmt.test)
                base_body_guards = cur_guards | _invalidate_guards(t_g, named_t)
                has_continue = any(isinstance(n, ast.Continue) for n in _walk_same_scope(stmt.body))
                cur_guards, cur_tainted = _run_fixpoint_loop(
                    stmt,
                    cur_guards,
                    cur_tainted,
                    base_body_guards,
                    loop_mut,
                    set(named_t),
                    has_continue,
                    may_tainted,
                    break_tainted,
                    break_hit,
                )
                continue

            if isinstance(stmt, (ast.For, ast.AsyncFor)):
                _scan_expr(stmt.iter, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                loop_targets = _target_names(stmt.target)
                loop_guards = _invalidate_guards(cur_guards, loop_targets)
                loop_t = set(cur_tainted)
                if _expr_tainted(stmt.iter, cur_tainted):
                    loop_t.update(loop_targets)
                loop_mut = _block_assigned_names(stmt.body) | _block_assigned_names(stmt.orelse)
                has_continue = any(isinstance(n, ast.Continue) for n in _walk_same_scope(stmt.body))
                cur_guards, cur_tainted = _run_fixpoint_loop(
                    stmt,
                    cur_guards,
                    loop_t,
                    loop_guards,
                    loop_mut,
                    set(loop_targets),
                    has_continue,
                    may_tainted,
                    break_tainted,
                    break_hit,
                )
                continue

            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for expr in _fn_header_exprs(stmt):
                    _scan_expr(expr, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                fn_taint = set(declared_sources)
                if not declared_sources:
                    fn_taint.update(a.arg for a in stmt.args.args)
                    fn_taint.update(a.arg for a in stmt.args.kwonlyargs)
                prev_in, prev_chg = in_loop_fixpoint[0], nested_loop_changed[0]
                in_loop_fixpoint[0] = False
                nested_loop_changed[0] = False
                try:
                    _scan_block(stmt.body, set(), fn_taint)
                finally:
                    in_loop_fixpoint[0] = prev_in
                    nested_loop_changed[0] = prev_chg
                continue

            if isinstance(stmt, ast.ClassDef):
                for expr in _class_header_exprs(stmt):
                    _scan_expr(expr, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                prev_in, prev_chg = in_loop_fixpoint[0], nested_loop_changed[0]
                in_loop_fixpoint[0] = False
                nested_loop_changed[0] = False
                try:
                    _scan_block(stmt.body, set(), cur_tainted)
                finally:
                    in_loop_fixpoint[0] = prev_in
                    nested_loop_changed[0] = prev_chg
                continue

            if isinstance(stmt, ast.Assign):
                _scan_expr(stmt.value, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                val_t = _expr_tainted(stmt.value, cur_tainted)
                for tgt in stmt.targets:
                    names = _target_names(tgt)
                    if val_t:
                        cur_tainted.update(names)
                    else:
                        cur_tainted.difference_update(names)
                    cur_guards = _invalidate_guards(cur_guards, names)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                continue

            if isinstance(stmt, ast.AnnAssign):
                names = _target_names(stmt.target)
                if stmt.value is not None:
                    _scan_expr(stmt.value, cur_guards, cur_tainted)
                    if may_tainted is not None:
                        may_tainted.update(cur_tainted)
                    if _expr_tainted(stmt.value, cur_tainted):
                        cur_tainted.update(names)
                    else:
                        cur_tainted.difference_update(names)
                cur_guards = _invalidate_guards(cur_guards, names)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                continue

            if isinstance(stmt, ast.AugAssign):
                _scan_expr(stmt.value, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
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
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                continue

            _try_types = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)
            if isinstance(stmt, _try_types):
                try_b: tuple[set[str], list[bool]] | None = (
                    (set(), [False])
                    if (stmt.finalbody and (break_tainted is not None or break_hit is not None))
                    else None
                )
                sub_bt = try_b[0] if try_b is not None else break_tainted
                sub_bh = try_b[1] if try_b is not None else break_hit
                body_may = set(cur_tainted)
                body_g, body_t = _scan_block(stmt.body, cur_guards, cur_tainted, body_may, sub_bt, sub_bh)
                if may_tainted is not None:
                    may_tainted.update(body_may)
                body_mut = _block_assigned_names(stmt.body)
                try_exit_guards = _invalidate_guards(cur_guards, body_mut) & body_g
                exc_names: list[str] = []
                handler_guards: list[set[str]] = []
                handler_taint_in = cur_tainted | body_t | body_may
                else_taint_in = cur_tainted | body_t
                post_tainted = set(handler_taint_in)
                htype_taint = set(handler_taint_in)
                for h in stmt.handlers:
                    if h.type is not None:
                        ht_guards = set(try_exit_guards)
                        _scan_expr(h.type, ht_guards, htype_taint)
                        post_tainted |= htype_taint
                        if may_tainted is not None:
                            may_tainted.update(htype_taint)
                        ht_named = [nm for sub in ast.walk(h.type) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                        if ht_named:
                            try_exit_guards = _invalidate_guards(try_exit_guards, ht_named)
                    h_names = [h.name] if h.name else []
                    exc_names.extend(h_names)
                    h_in_guards = _invalidate_guards(try_exit_guards, h_names)
                    hg, ht = _scan_block(h.body, h_in_guards, set(htype_taint), may_tainted, sub_bt, sub_bh)
                    h_mut = _block_assigned_names(h.body)
                    handler_guards.append(_invalidate_guards(h_in_guards, h_mut) & hg)
                    post_tainted |= ht
                post_guards = set(try_exit_guards)
                if exc_names:
                    post_guards = _invalidate_guards(post_guards, exc_names)
                for hg in handler_guards:
                    post_guards &= hg
                if stmt.orelse:
                    else_g, else_t = _scan_block(stmt.orelse, body_g, else_taint_in, may_tainted, sub_bt, sub_bh)
                    else_mut = _block_assigned_names(stmt.orelse)
                    post_guards &= _invalidate_guards(body_g, else_mut) & else_g
                    post_tainted |= else_t
                if stmt.finalbody:
                    fin_t_in = post_tainted | try_b[0] if try_b is not None else post_tainted
                    fin_g, fin_t = _scan_block(stmt.finalbody, post_guards, fin_t_in, may_tainted, break_tainted, break_hit)
                    fin_mut = _block_assigned_names(stmt.finalbody)
                    post_guards = _invalidate_guards(post_guards, fin_mut) & fin_g
                    post_tainted |= fin_t
                    if try_b is not None and try_b[1][0]:
                        if break_tainted is not None:
                            break_tainted.update(try_b[0] | fin_t)
                        if break_hit is not None:
                            break_hit[0] = True
                cur_guards = post_guards
                cur_tainted = post_tainted
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                continue

            if isinstance(stmt, ast.Match):
                _scan_expr(stmt.subject, cur_guards, cur_tainted)
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                subj_t = _expr_tainted(stmt.subject, cur_tainted)
                all_bound: list[str] = []
                case_post_guards: list[set[str]] = []
                post_tainted = set(cur_tainted)
                guard_tainted: set[str] = set()
                for case in stmt.cases:
                    bound = _pattern_names(case.pattern)
                    all_bound.extend(bound)
                    case_guards = _invalidate_guards(cur_guards, bound)
                    case_taint = set(cur_tainted) | guard_tainted
                    if subj_t and bound:
                        case_taint.update(bound)
                    if case.guard is not None:
                        pre_guard = set(case_taint)
                        _scan_expr(case.guard, case_guards, case_taint)
                        guard_new = case_taint - pre_guard
                        guard_tainted |= guard_new
                        post_tainted |= guard_new
                        if may_tainted is not None:
                            may_tainted.update(case_taint)
                        named_t = [nm for sub in ast.walk(case.guard) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                        tg, _ = _extract_nonzero_guards(case.guard)
                        case_guards = case_guards | _invalidate_guards(tg, named_t)
                    cg, ct = _scan_block(case.body, case_guards, case_taint, may_tainted, break_tainted, break_hit)
                    c_mut = _block_assigned_names(case.body)
                    case_post_guards.append(_invalidate_guards(case_guards, c_mut) & cg)
                    post_tainted |= ct
                if all_bound:
                    cur_guards = _invalidate_guards(cur_guards, all_bound)
                for cg in case_post_guards:
                    cur_guards &= cg
                cur_tainted = post_tainted
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                continue

            if isinstance(stmt, (ast.With, ast.AsyncWith)):
                with_t_in = set(cur_tainted)
                for item in stmt.items:
                    _scan_expr(item.context_expr, cur_guards, with_t_in)
                    if may_tainted is not None:
                        may_tainted.update(with_t_in)
                    if item.optional_vars is not None:
                        opt_names = _target_names(item.optional_vars)
                        cur_guards = _invalidate_guards(cur_guards, opt_names)
                        if _expr_tainted(item.context_expr, with_t_in):
                            with_t_in.update(opt_names)
                        if may_tainted is not None:
                            may_tainted.update(with_t_in)
                with_g, with_t = _scan_block(stmt.body, cur_guards, with_t_in, may_tainted, break_tainted, break_hit)
                w_mut = _block_assigned_names(stmt.body)
                cur_guards = _invalidate_guards(cur_guards, w_mut) & with_g
                cur_tainted = cur_tainted | with_t
                if may_tainted is not None:
                    may_tainted.update(cur_tainted)
                continue

            if isinstance(stmt, ast.Break):
                if break_tainted is not None:
                    break_tainted.update(cur_tainted)
                if break_hit is not None:
                    break_hit[0] = True
                continue

            for child in ast.iter_child_nodes(stmt):
                if isinstance(child, ast.expr):
                    _scan_expr(child, cur_guards, cur_tainted)
            if may_tainted is not None:
                may_tainted.update(cur_tainted)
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
            target_names = _target_names(expr.target)
            if _expr_tainted(expr.value, tainted):
                tainted.update(target_names)
            cleared = _invalidate_guards(guards, target_names)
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
            comp_walrus = [
                nm
                for sub in ast.walk(expr)
                if isinstance(sub, ast.NamedExpr)
                for nm in _target_names(sub.target)
            ]
            base_comp_guards = _invalidate_guards(set(guards), comp_walrus)
            comp_walrus_set = set(comp_walrus)

            def _scan_comp_pass(pass_in: set[str]) -> set[str]:
                comp_guards = set(base_comp_guards)
                pass_taint = set(pass_in)
                for gen in expr.generators:
                    _scan_expr(gen.iter, comp_guards, pass_taint)
                    gen_targets = _target_names(gen.target)
                    comp_guards = _invalidate_guards(comp_guards, gen_targets)
                    if _expr_tainted(gen.iter, pass_taint):
                        pass_taint.update(gen_targets)
                    else:
                        pass_taint.difference_update(gen_targets)
                    for if_clause in gen.ifs:
                        _scan_expr(if_clause, comp_guards, pass_taint)
                        named_t = [nm for sub in ast.walk(if_clause) if isinstance(sub, ast.NamedExpr) for nm in _target_names(sub.target)]
                        tg, _ = _extract_nonzero_guards(if_clause)
                        comp_guards |= _invalidate_guards(tg, named_t + comp_walrus)
                if isinstance(expr, ast.DictComp):
                    _scan_expr(expr.key, comp_guards, pass_taint)
                    _scan_expr(expr.value, comp_guards, pass_taint)
                else:
                    _scan_expr(expr.elt, comp_guards, pass_taint)
                return pass_taint

            if not comp_walrus:
                _scan_comp_pass(tainted)
                return

            is_outer = not in_loop_fixpoint[0]
            c_state = loop_states.setdefault(id(expr), set())
            c_before = set(c_state)
            c_state.update(tainted)

            if is_outer:
                comp_iters = max(2, min(64, len(comp_walrus_set) + 2))
                in_loop_fixpoint[0] = True
                converged = False
                try:
                    for _ in range(comp_iters):
                        if loop_budget[0] <= 0:
                            break
                        loop_budget[0] -= 1
                        nested_loop_changed[0] = False
                        pass_taint = _scan_comp_pass(set(c_state))
                        carried = {nm for nm in comp_walrus_set if nm in pass_taint}
                        grew = not carried.issubset(c_state)
                        c_state.update(carried)
                        if not grew and not nested_loop_changed[0]:
                            converged = True
                            break
                        if loop_budget[0] <= 0:
                            break
                    if not converged:
                        c_state.update(comp_walrus_set)
                        _widen_nested_states(list(ast.walk(expr)), comp_walrus_set)
                        _scan_comp_pass(set(c_state))
                finally:
                    in_loop_fixpoint[0] = False
                    nested_loop_changed[0] = False
            else:
                if loop_budget[0] > 0:
                    loop_budget[0] -= 1
                pass_taint = _scan_comp_pass(set(c_state))
                carried = {nm for nm in comp_walrus_set if nm in pass_taint}
                c_state.update(carried)
                if c_state != c_before:
                    nested_loop_changed[0] = True

            tainted.update(nm for nm in comp_walrus_set if nm in c_state)
            cleared = _invalidate_guards(guards, comp_walrus)
            guards.clear()
            guards.update(cleared)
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
            prev_in, prev_chg = in_loop_fixpoint[0], nested_loop_changed[0]
            in_loop_fixpoint[0] = False
            nested_loop_changed[0] = False
            try:
                _scan_expr(expr.body, lam_guards, lam_taint)
            finally:
                in_loop_fixpoint[0] = prev_in
                nested_loop_changed[0] = prev_chg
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
            if _is_forbidden_callable(resolved, expr.func):
                findings.append({
                    "kind": "forbidden_sink",
                    "line": expr.lineno,
                    "symbol": resolved,
                    "detail": f"forbidden sink call {resolved!r}",
                })
            if _is_taint_sink_callable(resolved, expr.func):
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

    # Independent AST presence check (capability-safe ALLOWED_MODULE_ATTRS + no bare module escape + sinks).
    caller_allowed = frozenset(
        str(x).strip()
        for x in data.get("allowed_imports", ())
        if isinstance(x, str)
        and str(x).strip()
        and not any(part.startswith("_") or _is_dunder(part) for part in str(x).strip().split("."))
    )
    declared_src = tuple(data.get("taint_sources", ()))
    extra_sinks = tuple(data.get("taint_sinks", ()))

    lines_with_imports: set[int] = set()
    lines_with_calls: set[int] = set()
    lines_with_sink_refs: set[int] = set()
    lines_with_divs: set[int] = set()
    lines_with_loops: set[int] = set()
    lines_with_defs: set[int] = set()
    v_top_from_ids = {id(s) for s in tree.body if isinstance(s, ast.ImportFrom)}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            lines_with_imports.add(node.lineno)
            lines_with_sink_refs.add(node.lineno)
        elif isinstance(node, ast.Call):
            lines_with_calls.add(node.lineno)
            lines_with_sink_refs.add(node.lineno)
            if isinstance(node.func, ast.Name) and node.func.id in ("divmod", "pow"):
                lines_with_divs.add(node.lineno)
        elif isinstance(node, (ast.Attribute, ast.Subscript)):
            lines_with_sink_refs.add(node.lineno)
        elif isinstance(node, ast.Name):
            lines_with_sink_refs.add(node.lineno)
        elif isinstance(node, (ast.arg, ast.ExceptHandler, ast.ClassDef)):
            if hasattr(node, "lineno"):
                lines_with_sink_refs.add(node.lineno)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
            lines_with_divs.add(node.lineno)
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)):
            lines_with_divs.add(node.lineno)
        elif isinstance(node, ast.While):
            lines_with_loops.add(node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lines_with_defs.add(node.lineno)
            lines_with_sink_refs.add(node.lineno)
        elif isinstance(node, ast.Match):
            for case in node.cases:
                if hasattr(case.pattern, "lineno"):
                    lines_with_sink_refs.add(case.pattern.lineno)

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

    # Independent re-verification of ALLOWED_MODULE_ATTRS, exact-module imports, bare module escapes,
    # FORBIDDEN_ATTR_SINKS, dunder/introspection, format, and folded subscripts.
    missed_import = False
    missed_sink = False
    v_mod_aliases: dict[str, str] = {}
    v_conflicted: set[str] = set()
    v_re_compile: set[str] = set()
    v_re_compile_lines: dict[str, list[int]] = {}
    v_non_re_imports: set[str] = set()
    safe_format_attrs = _safe_format_attr_ids(tree)
    attr_val_ids = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Attribute)}

    def _has_finding(kind: str, line: int) -> bool:
        return any(f["kind"] == kind and f["line"] == line for f in sorted_findings)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                mn = a.name
                bd = a.asname or mn.split(".")[0]
                if bd in v_mod_aliases and v_mod_aliases[bd] != mn:
                    v_conflicted.add(bd)
                    if not _has_finding("forbidden_sink", node.lineno):
                        missed_sink = True
                elif bd in v_re_compile:
                    v_re_compile.discard(bd)
                    v_conflicted.add(bd)
                    if not _has_finding("forbidden_sink", node.lineno):
                        missed_sink = True
                elif bd in v_non_re_imports:
                    v_conflicted.add(bd)
                    if not _has_finding("forbidden_sink", node.lineno):
                        missed_sink = True
                else:
                    v_mod_aliases[bd] = mn
                if any(p.startswith("_") or _is_dunder(p) for p in mn.split(".")) or (
                    mn not in ALLOWED_MODULE_ATTRS and mn not in caller_allowed
                ):
                    if not _has_finding("forbidden_import", node.lineno):
                        missed_import = True
        elif isinstance(node, ast.ImportFrom):
            mn = node.module or ""
            mn_bad = (not mn) or any(p.startswith("_") or _is_dunder(p) for p in mn.split("."))
            for a in node.names:
                sym = a.name
                bd = a.asname or sym
                if bd in v_mod_aliases:
                    v_conflicted.add(bd)
                    if not _has_finding("forbidden_sink", node.lineno):
                        missed_sink = True
                bad = node.level > 0 or mn_bad or sym == "*" or sym.startswith("_") or _is_dunder(sym)
                if not bad:
                    if mn in ALLOWED_MODULE_ATTRS:
                        bad = sym not in ALLOWED_MODULE_ATTRS[mn]
                    elif mn in caller_allowed:
                        bad = (
                            sym in FORBIDDEN_SINKS
                            or sym in FORBIDDEN_ATTR_SINKS
                            or sym in FORBIDDEN_DUNDER_ATTRS
                            or sym in FORBIDDEN_INTROSPECTION_ATTRS
                        )
                    else:
                        bad = True
                if bad:
                    v_re_compile.discard(bd)
                    v_non_re_imports.add(bd)
                    if not _has_finding("forbidden_import", node.lineno):
                        missed_import = True
                elif mn == "re" and sym == "compile" and id(node) in v_top_from_ids:
                    if bd in v_non_re_imports:
                        v_re_compile.discard(bd)
                        if not _has_finding("forbidden_sink", node.lineno):
                            missed_sink = True
                    else:
                        v_re_compile.add(bd)
                        v_re_compile_lines.setdefault(bd, []).append(node.lineno)
                else:
                    if bd in v_re_compile:
                        v_re_compile.discard(bd)
                        if not _has_finding("forbidden_sink", node.lineno):
                            missed_sink = True
                    v_non_re_imports.add(bd)

    v_non_imp = _collect_non_import_bindings(tree)
    for ma in v_mod_aliases:
        if ma in v_non_imp:
            v_conflicted.add(ma)
            for ln in v_non_imp[ma]:
                if not _has_finding("forbidden_sink", ln):
                    missed_sink = True
    for rca in list(v_re_compile):
        if rca in v_non_imp or rca in v_conflicted:
            v_re_compile.discard(rca)
            for ln in v_non_imp.get(rca, v_re_compile_lines.get(rca, [1])):
                if not _has_finding("forbidden_sink", ln):
                    missed_sink = True
    v_active_mods = {k: v for k, v in v_mod_aliases.items() if k not in v_conflicted}

    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in v_mod_aliases and id(node) not in attr_val_ids:
                if not _has_finding("forbidden_sink", node.lineno):
                    missed_sink = True
            elif (node.id in FORBIDDEN_SINKS or _is_dunder(node.id)) and not (
                node.id == "compile" and node.id in v_re_compile
            ):
                if not _has_finding("forbidden_sink", node.lineno):
                    missed_sink = True
        elif isinstance(node, ast.Attribute):
            is_safe_re_c = (
                node.attr == "compile"
                and isinstance(node.value, ast.Name)
                and v_active_mods.get(node.value.id) == "re"
            )
            bad_attr = (
                _is_dunder(node.attr)
                or node.attr in FORBIDDEN_DUNDER_ATTRS
                or node.attr in FORBIDDEN_INTROSPECTION_ATTRS
                or node.attr in FORBIDDEN_ATTR_SINKS
                or (node.attr == "compile" and not is_safe_re_c)
                or (node.attr in ("format", "format_map") and id(node) not in safe_format_attrs)
            )
            if not bad_attr and isinstance(node.value, ast.Name) and node.value.id in v_mod_aliases:
                mn = v_mod_aliases[node.value.id]
                if node.value.id in v_conflicted:
                    bad_attr = True
                elif mn in ALLOWED_MODULE_ATTRS:
                    bad_attr = node.attr not in ALLOWED_MODULE_ATTRS[mn]
                elif mn in caller_allowed:
                    bad_attr = node.attr.startswith("_")
            if bad_attr and not _has_finding("forbidden_sink", node.lineno):
                missed_sink = True
        elif isinstance(node, ast.Subscript):
            ok_s, s_val = _try_const_str(node.slice)
            if ok_s and (
                _is_dunder(s_val)
                or s_val in FORBIDDEN_DUNDER_ATTRS
                or s_val in FORBIDDEN_INTROSPECTION_ATTRS
                or s_val in FORBIDDEN_SINKS
                or s_val in FORBIDDEN_ATTR_SINKS
            ):
                if not _has_finding("forbidden_sink", node.lineno):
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
