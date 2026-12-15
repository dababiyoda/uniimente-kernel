"""Static screen of a worker patch before acceptance (directive section 35, ask S35.A2; unit D35-A).

Only Genesis-built candidates had a static screen (``greg/builders.py screen``). A coding worker's patch was judged by
its acceptance tests, scope and protected surfaces alone, so three things passed unseen:

- a Python file that does not parse, which no acceptance test imported;
- a change to a dependency manifest or lockfile: new third-party code the tests never named;
- a newly introduced network, process or dynamic-execution reach in a changed Python file.

The first is REJECTED: broken code is not finished work. The second and third are not defects in themselves, but they
change what the codebase can reach or pull in, which tests do not judge; like a protected surface, they need the
founder's decision. This screen grants nothing and runs nothing: it parses text.

Each finding is measured against the base: an import the file already had is not new reach.
"""
from __future__ import annotations

import ast
from fnmatch import fnmatchcase
from pathlib import PurePosixPath
from typing import Callable, Optional

# Files that pull third-party code into a build or an environment (matched on the file name).
DEPENDENCY_FILES = (
    "requirements*.txt", "requirements*.in", "constraints*.txt", "pyproject.toml", "setup.py", "setup.cfg",
    "Pipfile", "Pipfile.lock", "poetry.lock", "uv.lock", "pdm.lock", "environment.yml", "environment.yaml",
    "conda-lock.yml", "package.json", "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml",
    "bun.lockb", "Cargo.toml", "Cargo.lock", "go.mod", "go.sum", "Gemfile", "Gemfile.lock", "composer.json",
    "composer.lock", ".gitmodules", "*.pth",
)

# Top-level modules whose import gives code a reach its tests do not judge.
REACH_MODULES = {
    "network": {"socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "aiohttp", "ftplib", "smtplib",
                "poplib", "imaplib", "telnetlib", "xmlrpc", "websocket", "websockets", "paramiko", "asyncssh"},
    "process": {"subprocess", "pty", "multiprocessing", "ctypes", "cffi", "signal"},
    "dynamic": {"importlib", "pickle", "marshal", "runpy", "code", "codeop"},
}
REACH_CALLS = {
    "process": {"os.system", "os.popen", "os.execv", "os.execve", "os.execl", "os.execlp", "os.execvp", "os.fork",
                "os.spawnv", "os.spawnl", "os.posix_spawn", "os.kill"},
    "dynamic": {"eval", "exec", "compile", "__import__"},
}
MAX_SCREENED_BYTES = 2 * 1024 * 1024     # a file larger than this is reported, not parsed


def dependency_file(path: str) -> bool:
    return any(fnmatchcase(PurePosixPath(path).name, pattern) for pattern in DEPENDENCY_FILES)


def _dotted(node) -> Optional[str]:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return None


def reach(source: str) -> set[str]:
    """``kind:name`` for every network, process or dynamic-execution import or call in ``source``."""
    tree = ast.parse(source)
    found = set()
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            names = [node.module]
        for name in names:
            for kind, modules in REACH_MODULES.items():
                if name.split(".")[0] in modules:
                    found.add(f"{kind}:{name.split('.')[0]}")
        if isinstance(node, ast.Call):
            called = _dotted(node.func)
            for kind, calls in REACH_CALLS.items():
                if called in calls:
                    found.add(f"{kind}:{called}()")
    return found


def _lines(data: Optional[bytes]) -> set[str]:
    if not data:
        return set()
    text = data.decode("utf-8", "replace")
    return {line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")}


def screen(names: list[str], read_new: Callable[[str], Optional[bytes]],
           read_base: Callable[[str], Optional[bytes]]) -> dict:
    """The screen of one patch. ``read_new``/``read_base`` return a path's bytes after/before it (None: absent).

    Returns ``{"syntax": [...], "dependencies": [...], "reach": [...]}``; empty lists mean nothing was found."""
    syntax, dependencies, reached = [], [], []
    for path in sorted(names):
        new = read_new(path)
        if dependency_file(path):
            old = read_base(path)
            added, removed = sorted(_lines(new) - _lines(old)), sorted(_lines(old) - _lines(new))
            if added or removed or (new is None) != (old is None):
                dependencies.append({"path": path, "added": added[:50], "removed": removed[:50],
                                     "state": "deleted" if new is None else "added" if old is None else "changed"})
        if not path.endswith(".py") or new is None:
            continue
        if len(new) > MAX_SCREENED_BYTES:
            syntax.append({"path": path, "error": f"larger than {MAX_SCREENED_BYTES} bytes; not screened"})
            continue
        try:
            text = new.decode("utf-8")
            now = reach(text)
        except (UnicodeDecodeError, SyntaxError, ValueError) as exc:
            where = f" at line {exc.lineno}" if getattr(exc, "lineno", None) else ""
            syntax.append({"path": path, "error": f"{type(exc).__name__}{where}"})
            continue
        old = read_base(path)
        try:
            before = reach(old.decode("utf-8")) if old is not None else set()
        except (UnicodeDecodeError, SyntaxError, ValueError):
            before = set()       # the base did not parse either: everything it reaches now is new
        if now - before:
            reached.append({"path": path, "new": sorted(now - before)})
    return {"syntax": syntax, "dependencies": dependencies, "reach": reached}


def findings(result: dict) -> tuple[list[str], bool, bool]:
    """(finding sentences, reject, needs founder decision) for one screen result."""
    out = []
    for item in result["syntax"]:
        out.append(f"{item['path']} does not parse ({item['error']}); broken code is not accepted")
    for item in result["dependencies"]:
        out.append(f"dependency file {item['path']} {item['state']} (added {item['added']}, removed "
                   f"{item['removed']}); new third-party code needs the founder's decision")
    for item in result["reach"]:
        out.append(f"{item['path']} newly reaches {item['new']}; a new network, process or dynamic-execution "
                   "reach needs the founder's decision")
    return out, bool(result["syntax"]), bool(result["dependencies"] or result["reach"])
