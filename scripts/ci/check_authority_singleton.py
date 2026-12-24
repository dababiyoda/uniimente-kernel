#!/usr/bin/env python3
"""Required check 3 — exactly one source of authority.

One authority, many governed capabilities (UNIIMENTE_FINAL_BUILD_ORDER §3).
This check enforces the authority half only. It does NOT restrict multiple
capability implementations, which the build order explicitly preserves.
"""
import argparse
import sys
from importlib.machinery import PathFinder
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKIP = {".git", "__pycache__", "node_modules", ".venv", "venv", "archive"}

# name -> (glob, expected count, what a duplicate would mean)
SINGLETONS = {
    "Constitution": ("**/constitution.ucl", 1, "a second body of supreme law"),
    "Consequence Gate": ("**/consequence_gate.py", 1, "a second path to external effect"),
    "Authority matrix": ("**/authority-matrix.yaml", 1, "a second authority source"),
    "Legal principals": ("**/legal-principals.yaml", 1, "a second legal-actor registry"),
    "Organ registry": ("**/organ-registry.yaml", 1, "a second identity registry"),
    "Agent registry": ("**/agent-registry.yaml", 1, "a second identity registry"),
}


def find(pattern):
    return sorted(
        p for p in ROOT.glob(pattern)
        if not any(part in SKIP for part in p.relative_to(ROOT).parts) and p.is_file()
    )


def gate_import_failures(root):
    """Prove `import policy.consequence_gate` loads the one hashed file.

    A package, .so or .pyc of the same name beside the module wins or falls back in the
    import order without changing the .py bytes. PathFinder only locates; it runs no code.
    """
    failures = []
    policy = root / "policy"
    for name, where, expected in (
        ("policy", root, policy / "__init__.py"),
        ("policy.consequence_gate", policy, policy / "consequence_gate.py"),
    ):
        spec = PathFinder.find_spec(name, [str(where)])
        origin = spec.origin if spec else None
        if origin != str(expected) or expected.is_symlink():
            failures.append(f"Consequence Gate import: {name} loads from {origin}, not {expected}")
    # Another platform or Python version could pick a file this one skips.
    for p in sorted(policy.iterdir()) if policy.is_dir() else []:
        stem = p.name.split(".")[0].casefold()
        if stem in {"consequence_gate", "__init__"} and p.name not in {"consequence_gate.py", "__init__.py"}:
            failures.append(f"Consequence Gate import: policy/{p.name} can shadow the Gate")
    # An unchecked-hash .pyc (flags 1) is loaded without looking at the source.
    for p in sorted((policy / "__pycache__").glob("*.pyc")):
        if p.name.split(".")[0].casefold() in {"consequence_gate", "__init__"} \
                and int.from_bytes(p.read_bytes()[4:8], "little") == 1:
            failures.append(f"Consequence Gate import: policy/__pycache__/{p.name} is loaded without checking its source")
    return failures


def main(argv=None):
    global ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="tree to check (read as data, never imported)")
    ROOT = parser.parse_args(argv).root.resolve()
    failures = []
    print(f"{'artifact':<20} {'found':<6} paths")
    for name, (pattern, expected, meaning) in SINGLETONS.items():
        hits = find(pattern)
        rel = [str(p.relative_to(ROOT)) for p in hits]
        print(f"{name:<20} {len(hits):<6} {', '.join(rel) if rel else '(none)'}")
        if len(hits) > expected:
            failures.append(f"{name}: {len(hits)} found (expected {expected}) — {meaning}: {rel}")
        elif len(hits) < expected:
            failures.append(f"{name}: MISSING (expected {expected})")

    failures.extend(gate_import_failures(ROOT))
    print()
    for failure in failures:
        print(f"FAIL {failure}")
    if failures:
        print(f"\n{len(failures)} authority-duplication failure(s)")
        return 1
    print("exactly one source of authority for each governed artifact")
    return 0


if __name__ == "__main__":
    sys.exit(main())
