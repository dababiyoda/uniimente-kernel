"""Founder words are append-only (directive section 11, ask S11.A2; gap-map unit S11-B).

Every file under ``docs/intent/sources/`` is pinned by SHA-256 in ``docs/intent/founder-sources.sha256``, one
``<sha256>  <path>`` line per file, sorted by path. Three rules follow, and ``check`` reports a breach of each:

- A pinned file is never edited, deleted or renamed: its bytes must still hash to its pinned digest.
  Whole lines may be added at its end (a later repeat of the same message, say) and pinned again by this script.
- A file added under ``docs/intent/sources/`` is pinned in the same change (run this script with no arguments).
- The pin itself only grows: no line any committed version of the pin held may disappear, and a digest may
  change only when the file still begins with exactly the bytes the old digest covers.
  This reads the pin file's own git history, so it needs the history (Canonical CI job 1 checks out with
  ``fetch-depth: 0``). In a shallow clone it judges the versions it can see and says so.

A correction to founder words is a new source file that names the one it corrects; the old file stays as written.

Usage:
  python scripts/pin_founder_sources.py           # pin newly added source files; repins one only when lines were added at its end
  python scripts/pin_founder_sources.py --check   # exit 1 and list every breach
"""
from __future__ import annotations

import argparse
import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = Path("docs/intent/sources")
PIN = Path("docs/intent/founder-sources.sha256")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse(text: str) -> dict[str, str]:
    """The pin text as {path: sha256}. A malformed line or a repeated path raises ValueError."""
    pins: dict[str, str] = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        sha, sep, path = line.partition("  ")
        if not sep or len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha) or not path:
            raise ValueError(f"{PIN}:{n}: expected '<sha256>  <path>', got {line!r}")
        if path in pins:
            raise ValueError(f"{PIN}:{n}: {path} is pinned twice")
        pins[path] = sha
    return pins


def render(pins: dict[str, str]) -> str:
    head = ("# Founder sources, pinned by SHA-256. Append-only: never edit or remove a line.\n"
            "# Pin new or lengthened files with `python scripts/pin_founder_sources.py`; check with `--check`.\n")
    return head + "".join(f"{pins[p]}  {p}\n" for p in sorted(pins))


def begins_with(data: bytes, sha: str) -> bool:
    """Whether ``data`` is the bytes ``sha`` covers with whole lines added after them."""
    so_far = hashlib.sha256()
    for line in data.splitlines(keepends=True):
        so_far.update(line)
        if line.endswith(b"\n") and so_far.hexdigest() == sha:
            return True
    return False


def tree_files(root: Path) -> dict[str, str]:
    """{path: sha256} for every file under the sources directory in the working tree at ``root``."""
    base = root / SOURCES
    if not base.is_dir():
        return {}
    return {p.relative_to(root).as_posix(): digest(p.read_bytes())
            for p in sorted(base.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def pin_history(root: Path) -> tuple[list[tuple[str, dict[str, str]]], bool]:
    """Every committed version of the pin as (commit, pins), oldest first, and whether the clone is shallow."""
    shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=root,
                             capture_output=True, text=True).stdout.strip() == "true"
    log = subprocess.run(["git", "log", "--format=%H", "--reverse", "--full-history", "--", PIN.as_posix()],
                         cwd=root, capture_output=True, text=True)
    versions = []
    for commit in log.stdout.split():
        shown = subprocess.run(["git", "show", f"{commit}:{PIN.as_posix()}"], cwd=root, capture_output=True,
                               text=True)
        if shown.returncode == 0:      # the commit that deleted the pin has no version to read
            versions.append((commit, parse(shown.stdout)))
    return versions, shallow


def breaches(root: Path = ROOT, *, history: bool = True) -> list[str]:
    """Every way the tree at ``root`` breaks the append-only rule, as messages; empty when it holds."""
    out: list[str] = []
    pin_file = root / PIN
    if not pin_file.is_file():
        return [f"{PIN} is missing: founder sources are not pinned"]
    try:
        pins = parse(pin_file.read_text(encoding="utf-8"))
    except ValueError as exc:
        return [str(exc)]
    files = tree_files(root)
    for path, sha in sorted(pins.items()):
        if path not in files:
            out.append(f"{path} is pinned but gone: a founder source was deleted or renamed. Restore it as "
                       "committed; a correction is a new source file")
        elif files[path] != sha and begins_with((root / path).read_bytes(), sha):
            out.append(f"{path} has lines added after its pinned text: run `python scripts/pin_founder_sources.py`")
        elif files[path] != sha:
            out.append(f"{path} was edited: it no longer hashes to its pinned digest {sha[:12]}. Restore it as "
                       "committed; a correction is a new source file")
    for path in sorted(set(files) - set(pins)):
        out.append(f"{path} is a new founder source with no pin line: run `python scripts/pin_founder_sources.py`")
    if history:
        versions, _shallow = pin_history(root)
        for commit, old in versions:
            for path, sha in sorted(old.items()):
                if path not in pins:
                    out.append(f"{PIN}: the line for {path} (committed in {commit[:12]}) was removed; the pin "
                               "only grows")
                elif pins[path] != sha and not (path in files and begins_with((root / path).read_bytes(), sha)):
                    out.append(f"{PIN}: the digest of {path} changed from {sha[:12]} (committed in "
                               f"{commit[:12]}) to {pins[path][:12]}; the pin only grows")
    return sorted(set(out))


def add_new(root: Path = ROOT) -> list[str]:
    """Pin every source file that has no line yet, or that only had lines added at its end. Any other change to a
    pinned file is left as a breach. Returns the paths pinned."""
    pin_file = root / PIN
    pins = parse(pin_file.read_text(encoding="utf-8")) if pin_file.is_file() else {}
    files = tree_files(root)
    added = sorted(p for p, sha in files.items() if p not in pins
                   or (sha != pins[p] and begins_with((root / p).read_bytes(), pins[p])))
    if added:
        pins.update({p: files[p] for p in added})
        pin_file.write_text(render(pins), encoding="utf-8")
    return added


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="report breaches; change nothing")
    args = ap.parse_args(argv)
    if args.check:
        found = breaches()
        for line in found:
            print(line)
        _versions, shallow = pin_history(ROOT)
        if shallow:
            print("note: shallow clone; the pin's history was judged only as far as this clone sees it")
        return 1 if found else 0
    problems = [b for b in breaches(history=False)
                if "new founder source" not in b and "is missing" not in b
                and "lines added after" not in b]
    if problems:
        print("refusing to pin while a pinned source is broken:")
        for line in problems:
            print(" ", line)
        return 1
    for path in add_new():
        print(f"pinned {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
