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


# -- frozen pytest commands, held (I.G7, Angle B of docs/collaboration/IG7-ORACLE-DESIGN-2026-10-15.md) ---------------
#
# ``judge_tests`` turns one founder-frozen ``python -m pytest <targets>`` command into positive per-item evidence:
# the frozen tests run in a parent that never executes a byte of the writable surface (greg/acceptance_held.py), the
# code under test answers from confined children, and GREG reads the parent's results file afterwards. Outcomes:
#
# VERIFIED      every frozen item was collected and executed in the parent and passed, both canaries reported
#               correctly, no item touched an undecidable held object, and every child was confined.
# FAILED        a frozen item failed, or the frozen tests could not import the change.
# INCOMPLETE    no complete results with this run's nonce, a canary misreported, a named target or signed expected
#               test not collected, an item without a terminal outcome, or a child lost, hung or refused confinement.
# UNCOVERED     the command cannot be held (not a pytest command over plain targets), or an item asked a held object
#               to decide a comparison, truthiness, ordering, membership, hashing or type check, or handed it an
#               object that cannot cross. The exit code of the in-process run is then the only evidence it has.
# NEEDS_REVIEW  confinement is unavailable on this host, or a frozen item was skipped or xfailed by a frozen marker.
#
# Only VERIFIED can let an appraisal stay ACCEPTED; FAILED and INCOMPLETE reject; UNCOVERED and NEEDS_REVIEW need the
# founder. The worker's own tests (``run_changed_tests``) are evidence, never the sole proof (greg/workers.py).

TEST_OUTCOMES = ("VERIFIED", "FAILED", "INCOMPLETE", "UNCOVERED", "NEEDS_REVIEW")
PYTEST_FLAGS = frozenset({"-q", "-qq", "-v", "-vv", "-s", "-x", "-l", "--no-header", "--tb=short", "--tb=no",
                          "--tb=line", "--tb=long", "--tb=native", "-rA", "-ra", "-rN", "--strict-markers"})
PLAIN_TARGET = re.compile(r"^[A-Za-z0-9_./-]+(::[A-Za-z0-9_.\[\]-]+)*$")
RUNNER_CONFIG = ("conftest.py", "pytest.ini", ".pytest.ini", "pytest.toml", ".pytest.toml", "tox.ini", "setup.cfg",
                 "pyproject.toml")


def holdable(argv) -> tuple[list, list] | None:
    """``(options, targets)`` of a frozen pytest command the evaluator can hold, or None."""
    argv = list(argv)
    if argv[:3] in (["python", "-m", "pytest"], ["python3", "-m", "pytest"]):
        rest = argv[3:]
    elif argv[:1] == ["pytest"]:
        rest = argv[1:]
    else:
        return None
    options, targets, i = [], [], 0
    while i < len(rest):
        arg = str(rest[i])
        if arg == "-p" and i + 1 < len(rest) and rest[i + 1] == "no:cacheprovider":
            i += 2
            continue
        if arg in PYTEST_FLAGS:
            options.append(arg)
        elif arg.startswith("-") or not PLAIN_TARGET.match(arg) or ".." in arg.split("::")[0].split("/") \
                or arg.startswith("/"):
            return None
        else:
            targets.append(arg)
        i += 1
    return options, targets


def _module_of(path: str) -> tuple[str, bool] | None:
    """``pkg/calc.py`` -> ("pkg.calc", False); ``pkg/__init__.py`` -> ("pkg", True); else None."""
    if not path.endswith(".py"):
        return None
    parts = path[:-3].split("/")
    package = parts[-1] == "__init__"
    if package:
        parts = parts[:-1]
    if not parts or not all(p.isidentifier() for p in parts):
        return None
    return ".".join(parts), package


def _evaluator_files(targets, base_files) -> set:
    """The frozen evaluator: named test files (or every file under a named directory) and runner configuration."""
    named = {t.split("::", 1)[0].rstrip("/") for t in targets}
    keep = set()
    for path in base_files:
        if path in named or any(path.startswith(d + "/") for d in named):
            keep.add(path)
        if path.rsplit("/", 1)[-1] in RUNNER_CONFIG:
            keep.add(path)
    return keep


def _target_collected(target: str, collected) -> bool:
    if "::" in target:
        return any(n == target or n.startswith(target + "[") or n.startswith(target + "::") for n in collected)
    target = target.rstrip("/")
    return any(n == target or n.startswith(target + "::") or n.startswith(target + "/") for n in collected)


def _item_outcome(rec: dict) -> tuple[str, str]:
    phases = rec.get("phases") if isinstance(rec, dict) else None
    if not isinstance(phases, dict):
        return "INCOMPLETE", "no outcome recorded"
    if rec.get("incomplete"):
        return "INCOMPLETE", f"the child serving it was lost: {str(rec['incomplete'][0])[:120]}"
    if rec.get("uncovered"):
        return "UNCOVERED", str(rec["uncovered"][0])[:160]
    if "failed" in phases.values():
        return "FAILED", "failed in the parent"
    if rec.get("xfail") or "skipped" in phases.values():
        return "NEEDS_REVIEW", "skipped or xfailed by a frozen marker; not verified"
    if [phases.get(w) for w in ("setup", "call", "teardown")] == ["passed"] * 3:
        return "VERIFIED", "passed in a parent that never ran the worker's code"
    return "INCOMPLETE", "the item did not finish all of its phases"


def classify(results, *, nonce: str, targets, canaries: dict, expected=()) -> dict:
    """Read the parent's results file into one outcome. Anything missing is INCOMPLETE; nothing defaults to pass."""
    if not isinstance(results, dict) or results.get("nonce") != nonce or results.get("complete") is not True:
        return {"outcome": "INCOMPLETE", "findings": ["no complete held-test results carrying this run's nonce"]}
    items, collected = results.get("items"), results.get("collected")
    if not isinstance(items, dict) or not isinstance(collected, list):
        return {"outcome": "INCOMPLETE", "findings": ["the held-test results are malformed"]}
    seen = {name: _item_outcome(items.get(node))[0] for name, node in canaries.items()}
    if seen != {"must_pass": "VERIFIED", "must_fail": "FAILED"}:
        return {"outcome": "INCOMPLETE", "canaries": seen,
                "findings": [f"the held-test evaluator misreported its canaries {seen}; nothing it said is used"]}
    frozen = [n for n in collected if isinstance(n, str) and n not in canaries.values()]
    session = results.get("session") if isinstance(results.get("session"), dict) else {}
    out = {"canaries": seen, "collected": len(frozen), "items": [], "counts": {k: 0 for k in TEST_OUTCOMES},
           "children": sorted({json.dumps(c, sort_keys=True) for c in session.get("children") or []})}
    findings = []
    for node in frozen:
        outcome, reason = _item_outcome(items.get(node))
        out["counts"][outcome] += 1
        if len(out["items"]) < 200:
            out["items"].append({"id": node, "outcome": outcome, "reason": reason})
    errors = [e for e in results.get("collect_errors") or [] if e not in canaries.values()]
    if errors:
        lost = bool(session.get("incomplete"))
        out["counts"]["INCOMPLETE" if lost else "FAILED"] += len(errors)
        findings.append(f"frozen tests could not be collected against the change {errors[:5]}"
                        + (" (a child was lost)" if lost else ""))
    if not frozen:
        out["counts"]["INCOMPLETE"] += 1
        findings.append("no frozen test was collected")
    missing = [t for t in targets if not _target_collected(t, frozen)]
    missing += [t for t in expected if t not in frozen]
    if missing:
        out["counts"]["INCOMPLETE"] += len(missing)
        findings.append(f"named or signed-expected tests were not collected: {missing[:10]}")
    if session.get("uncovered"):
        out["counts"]["UNCOVERED"] += 1
        findings.append(f"collection asked a held object to decide: {session['uncovered'][0]}")
    bad = [i["id"] for i in out["items"] if i["outcome"] != "VERIFIED"]
    if bad:
        findings.append(f"{len(bad)} of {len(frozen)} frozen item(s) not verified: "
                        + "; ".join(f"{i['id']}: {i['outcome']} ({i['reason']})" for i in out["items"]
                                    if i["outcome"] != "VERIFIED")[:600])
    for outcome in ("FAILED", "INCOMPLETE", "UNCOVERED", "NEEDS_REVIEW"):
        if out["counts"][outcome]:
            return {**out, "outcome": outcome, "findings": findings}
    return {**out, "outcome": "VERIFIED", "findings": []}


def judge_tests(argv, fresh: Path, *, base: str, allowed_paths, git, run, timeout: int, work: Path,
                expected=()) -> dict:
    """Judge one frozen acceptance command over the patched clone ``fresh`` (the patch applied to the index at
    ``base``). ``run`` is the appraisal's confined runner; ``work`` an empty directory GREG owns."""
    import io
    import shutil
    import tarfile
    from greg import isolation
    from greg.workers import allowed
    record = {"argv": list(argv), "basis": "held: frozen tests in a parent that never runs the worker's code"}
    shape = holdable(argv)
    if shape is None:
        return {**record, "outcome": "UNCOVERED", "basis": "exit code only",
                "findings": [f"{list(argv)[:6]} is not a pytest command over plain targets the evaluator can hold; "
                             "its exit code is the only evidence, and an exit code cannot accept"]}
    options, targets = shape
    status = isolation.available()
    if not status.get("available") or int(status.get("abi") or 0) < 3:
        return {**record, "outcome": "NEEDS_REVIEW",
                "findings": ["Landlock is unavailable on this host, so the code under test could reach the "
                             "held-test results; the frozen tests were not held"]}
    snapshot, patched, harness = work / "snapshot", work / "patched", work / "harness"
    for d in (snapshot, patched, harness, work / "results", work / "scratch"):
        d.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(git(fresh, "archive", "--format=tar", base, text=False).stdout)) as tar:
        tar.extractall(snapshot, filter="data")
    git(fresh, "checkout-index", "-a", "-f", f"--prefix={patched}/")
    base_files = set(git(fresh, "ls-tree", "-r", "--name-only", base).stdout.split())
    patched_files = set(git(fresh, "ls-files").stdout.split())
    evaluator = _evaluator_files(targets, base_files)
    writable = {p for p in base_files | patched_files if allowed(p, tuple(allowed_paths)) and p not in evaluator}
    held_modules, held_packages = set(), set()
    for path in sorted(writable):
        if path.endswith(CODE_SUFFIXES_ORACLE):
            (snapshot / path).unlink(missing_ok=True)
            mod = _module_of(path)
            if mod:
                (held_packages if mod[1] else held_modules).add(mod[0])
        elif path.rsplit("/", 1)[-1] in RUNNER_CONFIG:
            continue                          # configuration the patch adds never configures the held judge
        elif path in patched_files:
            (snapshot / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(patched / path, snapshot / path)
        else:
            (snapshot / path).unlink(missing_ok=True)
    shutil.copyfile(Path(__file__).with_name("acceptance_held.py"), harness / "_greg_acceptance_held.py")
    shutil.copyfile(Path(__file__).with_name("isolation.py"), harness / "_greg_isolation.py")
    nonce, probe = secrets.token_hex(16), secrets.token_hex(8)
    canary = f"_greg_canary_{nonce[:12]}.py"
    (snapshot / canary).write_text(
        "import _greg_held\n\n\n"
        f"def test_must_pass():\n    assert _greg_held.remote(['builtins', 'len'], {probe!r}) == {len(probe)}\n\n\n"
        f"def test_must_fail():\n    assert _greg_held.remote(['builtins', 'len'], {probe!r}) == {len(probe) + 1}\n")
    canaries = {"must_pass": f"{canary}::test_must_pass", "must_fail": f"{canary}::test_must_fail"}
    results_path = work / "results" / "results.json"
    config = {"nonce": nonce, "snapshot": str(snapshot), "patched": str(patched), "harness": str(harness),
              "scratch_root": str(work / "scratch"), "results": str(results_path), "options": options,
              "targets": [*targets, canary], "held_modules": sorted(held_modules),
              "held_packages": sorted(held_packages)}
    (work / "config.json").write_text(json.dumps(config))
    [proc] = run([["python", "-I", str(harness / "_greg_acceptance_held.py"), "parent", str(work / "config.json")]],
                 work, timeout=timeout)
    try:
        results = json.loads(results_path.read_text())
    except (OSError, ValueError):
        results = None
    verdict = classify(results, nonce=nonce, targets=targets, canaries=canaries, expected=expected)
    if verdict["outcome"] == "INCOMPLETE" and not results:
        verdict["findings"].append(f"parent exit {proc.get('returncode')}: {(proc.get('tail') or '')[-300:]}")
    return {**record, "held_modules": len(held_modules) + len(held_packages),
            "parent_confinement": proc.get("filesystem"), **verdict}


CODE_SUFFIXES_ORACLE = (".py", ".pyc", ".pyo", ".pyw", ".so", ".pyd", ".pth")
