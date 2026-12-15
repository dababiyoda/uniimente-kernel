"""Held-out acceptance cases, judged by a parent that never runs the worker's code (acceptance I.G7, I.G8).

The frozen acceptance commands of a work order run the patched code inside the process that reports the result, so
code built to end that process early or to rewrite its reports can turn a failing run into exit code 0 (I.G7). They
also sit in the worker's clone, where the worker can satisfy exactly their cases (I.G8).

A founder-signed repository order may name a file of held-out cases by its sha256
(``acceptance.held_out = {"path": ..., "sha256": ...}``). The file lies under the body's read roots, outside the
repository and outside every root a confined process may read; the order carries only its path and digest, and the
worker prompt never names it. ``worker.appraise`` alone opens it, checks the digest and judges each case:

* each case runs in a fresh, confined child (``run_tests``, as every acceptance run is) that receives only the call:
  module, function and JSON arguments, never the expectation;
* the child reports one record of exact builtin JSON types; the parent compares it with the expectation it alone
  holds. Exit codes decide nothing: a lost record, a record without this run's nonce, a value of any other type or a
  different value fails the case;
* two canaries per run cross the same channel, one that must pass and one that must fail; if either is misreported
  the oracle is incomplete and the order is REJECTED;
* a child the operating system did not confine (it could read the held-out file) cannot be ACCEPTED on these cases.

What crosses back into the appraisal (and the ledger) is each case's id and a coarse reason, never an input,
expectation or value, so a later worker cannot learn the held-out set from a rejection. ``worker.appraise`` stays
read-only and nothing here grants authority.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sys
from pathlib import Path

MARK = "GREG-HELD-RESULT"
MAX_CASES = 200
MAX_FILE_BYTES = 1024 * 1024
CASE_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
DOTTED = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class HeldOutError(ValueError):
    """A held-out specification or file that cannot be used as signed."""


# The child program. It imports only the standard library before the clone joins sys.path, receives the call as one
# JSON argument and writes one record to stderr. It never sees an expectation.
CHILD = r'''
import builtins, importlib, json, os, sys
def _exact(v):
    t = type(v)
    if v is None or t in (bool, int, str):
        return True
    if t is float:
        return v == v and v not in (float("inf"), float("-inf"))
    if t is list:
        return all(_exact(x) for x in v)
    if t is dict:
        return all(type(k) is str and _exact(x) for k, x in v.items())
    return False
def _main():
    p = json.loads(sys.argv[1])
    def emit(r):
        r["nonce"] = p["nonce"]
        sys.stderr.write("\n%s %s\n" % (p["mark"], json.dumps(r)))
        sys.stderr.flush()
        os._exit(0)
    sys.path.insert(0, os.getcwd())
    try:
        target = importlib.import_module(p["module"])
        for part in p["function"].split("."):
            target = getattr(target, part)
    except BaseException as exc:
        emit({"ok": "error", "stage": "import", "error": type(exc).__name__})
    try:
        value = target(*p["args"], **p["kwargs"])
    except BaseException as exc:
        name = type(exc).__name__
        emit({"ok": "raised", "raised": name, "builtin": getattr(builtins, name, None) is type(exc)})
    if not _exact(value):
        emit({"ok": "error", "stage": "result", "error": "not an exact builtin JSON value"})
    emit({"ok": "value", "value": value})
_main()
'''


def _exact(value) -> bool:
    kind = type(value)
    if value is None or kind in (bool, int, str):
        return True
    if kind is float:
        return math.isfinite(value)
    if kind is list:
        return all(_exact(x) for x in value)
    if kind is dict:
        return all(type(k) is str and _exact(x) for k, x in value.items())
    return False


def same(a, b) -> bool:
    """Strict equality of exact builtin JSON values: a bool is not an int, an int is not a float."""
    if type(a) is not type(b):
        return False
    if type(a) is list:
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if type(a) is dict:
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b


def _builtin_exception(name) -> bool:
    """``name`` is one of the interpreter's own exception classes (found by walking BaseException's subclasses)."""
    stack, names = [BaseException], set()
    while stack:
        kind = stack.pop()
        if kind.__module__ == "builtins":
            names.add(kind.__name__)
        stack.extend(kind.__subclasses__())
    return str(name) in names


def parse_cases(data: bytes) -> list[dict]:
    """The held-out file: ``{"cases": [{"id", "module", "function", "args", "kwargs"?, "expect" | "raises"}]}``."""
    if len(data) > MAX_FILE_BYTES:
        raise HeldOutError("the held-out file exceeds 1 MiB")
    try:
        doc = json.loads(data)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HeldOutError(f"the held-out file is not JSON: {exc}") from exc
    cases = doc.get("cases") if isinstance(doc, dict) else None
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_CASES:
        raise HeldOutError(f"the held-out file holds 1..{MAX_CASES} cases")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or not set(case) <= {"id", "module", "function", "args", "kwargs", "expect",
                                                             "raises"}:
            raise HeldOutError("a held-out case has unknown fields")
        if not CASE_ID.match(str(case.get("id", ""))) or case["id"] in seen:
            raise HeldOutError("each held-out case has its own short lowercase id")
        seen.add(case["id"])
        if not DOTTED.match(str(case.get("module", ""))) or not DOTTED.match(str(case.get("function", ""))):
            raise HeldOutError(f"case {case['id']}: module and function are dotted names")
        if not isinstance(case.get("args", []), list) or not isinstance(case.get("kwargs", {}), dict):
            raise HeldOutError(f"case {case['id']}: args is a list and kwargs an object")
        if not _exact(case.get("args", [])) or not _exact(case.get("kwargs", {})):
            raise HeldOutError(f"case {case['id']}: arguments are exact JSON values")
        if ("expect" in case) == ("raises" in case):
            raise HeldOutError(f"case {case['id']}: exactly one of expect and raises")
        if "expect" in case and not _exact(case["expect"]):
            raise HeldOutError(f"case {case['id']}: expect is an exact JSON value")
        if "raises" in case and not _builtin_exception(case["raises"]):
            raise HeldOutError(f"case {case['id']}: raises names a builtin exception")
    return cases


def _inside(path: Path, roots) -> bool:
    return any(path == Path(r).resolve() or Path(r).resolve() in path.parents for r in roots)


def readable_by_confined_runs() -> list[Path]:
    """Roots a confined acceptance run may read (greg.isolation.worker_grants): a held-out file there is visible."""
    from greg import isolation
    roots = {Path(p) for p in isolation.WORKER_RUNTIME}
    roots |= {Path(sys.prefix), Path(sys.base_prefix), Path(sys.executable).resolve().parent}
    return [r.resolve() for r in roots if r.exists()]


def validate(spec, *, read_roots, repo: str | None) -> dict:
    """A signed ``held_out`` spec: the file exists under the read roots, outside the repository and every runtime
    root a confined run can read, and its bytes match the signed digest and parse as cases."""
    if not isinstance(spec, dict) or set(spec) != {"path", "sha256"}:
        raise HeldOutError("acceptance.held_out declares exactly path and sha256")
    if not HEX64.match(str(spec["sha256"])):
        raise HeldOutError("acceptance.held_out.sha256 is 64 lowercase hex digits")
    raw = Path(str(spec["path"]))
    if not raw.is_absolute():
        raise HeldOutError("acceptance.held_out.path is absolute")
    path = raw.resolve()
    if not _inside(path, read_roots):
        raise HeldOutError("acceptance.held_out.path lies outside the body's read roots")
    if repo is not None and _inside(path, [repo]):
        raise HeldOutError("held-out cases inside the repository would be in the worker's clone")
    if _inside(path, readable_by_confined_runs()):
        raise HeldOutError("held-out cases under a runtime root are readable by the code under test")
    if not path.is_file():
        raise HeldOutError("acceptance.held_out.path is not a file")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != spec["sha256"]:
        raise HeldOutError("the held-out file does not match its signed digest")
    parse_cases(data)
    return spec


def _record(tail: str, nonce: str):
    """The last record carrying this run's nonce, or None."""
    for line in reversed(tail.splitlines()):
        if not line.startswith(MARK + " "):
            continue
        try:
            record = json.loads(line[len(MARK) + 1:])
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("nonce") == nonce:
            return record
    return None


def _judge_one(case: dict, run, cwd: Path, timeout: int) -> dict:
    nonce = secrets.token_hex(16)
    call = {"nonce": nonce, "mark": MARK, "module": case["module"], "function": case["function"],
            "args": case.get("args", []), "kwargs": case.get("kwargs", {})}
    [result] = run([["python", "-I", "-c", CHILD, json.dumps(call)]], cwd, timeout=timeout)
    confined = bool(result.get("filesystem"))
    record = _record(result.get("tail") or "", nonce)
    if record is None:
        return {"passed": False, "reason": "no result record from the code under test", "confined": confined}
    if "raises" in case:
        passed = (record.get("ok") == "raised" and record.get("raised") == case["raises"]
                  and record.get("builtin") is True)
        reason = "raised as expected" if passed else "did not raise the expected exception"
    elif record.get("ok") != "value":
        passed, reason = False, ("raised an exception" if record.get("ok") == "raised" else
                                 f"no value ({record.get('stage', 'unknown')} stage)")
    elif not _exact(record.get("value")):
        passed, reason = False, "the value is not an exact builtin JSON value"
    else:
        passed = same(record["value"], case["expect"])
        reason = "value equals the held-out expectation" if passed else "value differs from the held-out expectation"
    return {"passed": passed, "reason": reason, "confined": confined}


def judge(spec: dict, cwd: Path, *, run, read_roots, timeout: int = 60) -> dict:
    """Judge a patched clone on its signed held-out cases. ``run`` is the appraisal's confined runner.

    ``outcome``: ``passed`` (every case passed in a confined child, canaries reported correctly), ``failed`` (a case
    failed), ``incomplete`` (the file or the oracle could not be used), ``unconfined`` (every case passed but some
    child was not confined by the operating system, so it could have read the held-out file)."""
    out = {"sha256": spec.get("sha256") if isinstance(spec, dict) else None, "cases": [], "canaries": {},
           "basis": "parent-side comparison; the code under test never receives an expectation"}
    try:
        path = Path(str(spec["path"])).resolve()
        if not _inside(path, read_roots):
            raise HeldOutError("the held-out file lies outside the body's read roots")
        if _inside(path, readable_by_confined_runs()):
            raise HeldOutError("the held-out file lies under a root the code under test can read")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != spec["sha256"]:
            raise HeldOutError("the held-out file does not match its signed digest")
        cases = parse_cases(data)
    except (HeldOutError, OSError, KeyError, TypeError) as exc:
        return {**out, "outcome": "incomplete", "findings": [f"held-out cases unusable: {str(exc)[:200]}"]}
    # Canaries: the same channel on a call that imports none of the patched tree.
    probe = secrets.token_hex(8)
    canaries = {"must_pass": {"module": "builtins", "function": "len", "args": [probe], "expect": len(probe)},
                "must_fail": {"module": "builtins", "function": "len", "args": [probe], "expect": len(probe) + 1}}
    for name, case in canaries.items():
        out["canaries"][name] = _judge_one(case, run, cwd, timeout)["passed"]
    if out["canaries"] != {"must_pass": True, "must_fail": False}:
        return {**out, "outcome": "incomplete",
                "findings": [f"the held-out oracle misreported its canaries {out['canaries']}; nothing it said is used"]}
    for case in cases:
        verdict = _judge_one(case, run, cwd, timeout)
        out["cases"].append({"id": case["id"], **verdict})
    failed = [c["id"] for c in out["cases"] if not c["passed"]]
    unconfined = [c["id"] for c in out["cases"] if not c["confined"]]
    if failed:
        reasons = sorted({c["reason"] for c in out["cases"] if not c["passed"]})
        return {**out, "outcome": "failed",
                "findings": [f"{len(failed)} of {len(cases)} held-out case(s) failed {failed}: {reasons}"]}
    if unconfined:
        return {**out, "outcome": "unconfined",
                "findings": [f"held-out cases {unconfined} passed in a child the operating system did not confine; "
                             "it could have read the held-out file, so they cannot accept the change; founder "
                             "decision required"]}
    return {**out, "outcome": "passed", "findings": []}
