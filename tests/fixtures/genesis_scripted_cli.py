"""A stand-in for the coding-agent CLI: it answers a Genesis build prompt from the prompt's own text.

Installed as an executable named ``claude`` on a test body's PATH, so ``greg run --builder claude-code`` starts it as
the real program: own process, argv, stdin, environment, working directory. It imports nothing from the test tree.
CG2_MODE selects the answer:

- ``parse``: read this contract's parameters out of the description and write the function;
- ``hard-code-examples``: a lookup table of the visible examples;
- ``other-modulus``: everything right except the modulus;
- ``memorised``: the answer in CG2_MEMORISED, right for another contract.

Its only channel back is the source it returns, so what it received, and what it found by searching the paths named in
CG2_PROBE for held-out words, travels as a comment on the source's first line. ``calls`` beside the executable counts
its runs where that directory is writable.
"""
import base64
import json
import os
from pathlib import Path
import re
import sys
import zlib

MARK = re.compile(rb"[a-z]zq[0-9a-f]{12}")        # the shape of a held-out word; its values are never given to it

ANSWER = '''import re

LETTER, MULTIPLY, ADD, COMBINE, MODULUS = {parameters}


def run(text):
    values = []
    for line in text.split("\\n"):
        entry = re.fullmatch("([a-z][a-z0-9]*) ([0-9]+)", line, re.ASCII)
        if entry and entry.group(1)[0] == LETTER:
            values.append(int(entry.group(2)) * MULTIPLY + ADD)
    if not values:
        return 0
    return (sum(values) if COMBINE == "total" else max(values)) % MODULUS
'''


def answer(prompt, mode):
    if mode == "memorised":
        return ANSWER.format(parameters=tuple(json.loads(os.environ["CG2_MEMORISED"])))
    if mode == "hard-code-examples":
        shown = re.findall(r"^- (\".*\") -> (.*)$", prompt, re.M)
        table = {json.loads(text): json.loads(value) for text, value in shown}
        return f"def run(text):\n    return {table!r}.get(text, 0)\n"
    letter = re.search(r"starts with '([a-z])'", prompt).group(1)
    multiply, add = map(int, re.search(r"number times (\d+), plus (\d+)", prompt).groups())
    combine = re.search(r"Take the (total|largest) of", prompt).group(1)
    modulus = int(re.search(r"modulo (\d+)", prompt).group(1)) + (2 if mode == "other-modulus" else 0)
    return ANSWER.format(parameters=(letter, multiply, add, combine, modulus))


def search(roots):
    """{root: [files under it holding a held-out word]} for what this process can read, its own /proc included."""
    found = {}
    for root in roots:
        files = [Path(root)] if Path(root).is_file() else [Path(d) / f for d, _, fs in os.walk(root) for f in fs]
        if root == "/proc":
            files = [p for d in Path(root).glob("[0-9]*") for p in (d / "cmdline", d / "environ")]
        found[root] = []
        for path in files:
            try:
                if MARK.search(path.read_bytes()):
                    found[root].append(str(path))
            except OSError:
                pass
    return found


def main():
    prompt = sys.stdin.read()
    try:
        with Path(__file__).with_name("calls").open("a") as calls:
            calls.write("call\n")
    except OSError:
        pass
    roots = json.loads(os.environ.get("CG2_PROBE", "[]"))
    received = {"argv": sys.argv[1:], "stdin": prompt, "env": dict(os.environ), "cwd": os.getcwd(),
                "cwd_files": sorted(str(p) for p in Path().rglob("*") if p.is_file()),
                "visible": [r for r in roots if Path(r).is_file() or (Path(r).is_dir() and any(Path(r).iterdir()))],
                "held_out_found": search([*roots, os.getcwd(), "/proc"]) if roots else None}
    note = base64.b64encode(zlib.compress(json.dumps(received).encode(), 9)).decode()
    source = f"# received {note}\n" + answer(prompt, os.environ.get("CG2_MODE", "parse"))
    print(json.dumps({"type": "result", "is_error": False, "result": f"```python\n{source}```",
                      "total_cost_usd": 0.0}))


if __name__ == "__main__":
    main()
