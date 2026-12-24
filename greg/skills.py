"""Playbooks from the skill libraries the founder keeps under GREG's read roots, handed to a temporary worker.

A skill library is a folder of ``SKILL.md`` files (a name, a description that says when to use it, and the procedure),
the form Alfonso's forks ``agent-skills`` and ``knowledge-work-plugins`` use. GREG had no way to read one.

``find`` lists the playbooks a request could use and ranks them against its words. ``skills.read`` (read-only) returns
one playbook, pinned to the bytes the founder saw when signing. ``templates.code_change(playbook=...)`` makes that
reading a check the worker waits for, and binds its text into the worker's order as context.

What a playbook is not: authority. Its text is data from a file. It cannot widen the order's paths, budget, network or
acceptance, and the change it guided is judged exactly as any other. A worker takes at most 8000 characters of
context, so a longer playbook is given in whole sections, in order, and the sections left out are named.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import math
import os
from pathlib import Path
import re

import yaml

from greg.capabilities import CapabilityError, InvocationContext, _inside, faithful_text

FILE = "SKILL.md"
MAX_BYTES = 256 * 1024
MAX_SKILLS = 2000
MAX_DEPTH = 6                      # below a read root; a library in a checkout sits at <root>/<repo>/<area>/skills/<name>
MAX_ENTRIES = 50_000               # directory entries one search looks at
GIVEN_CHARS = 7000                 # of the 8000-character work order, leaving room for the frame around it
SKIP = {"node_modules", "__pycache__", "venv", "dist", "build"}
WORD = re.compile(r"[a-z][a-z0-9]{2,}")
COMMON = set("the and for with that this from into when use using used uses user users your you are not add any all its "
             "how what which who will can has have make makes new one etc via per our their them they than then".split())


def _words(text: str) -> list[str]:
    words = [w for w in WORD.findall(text.lower()) if w not in COMMON]
    return [w[:-1] if w.endswith("s") and not w.endswith("ss") and len(w) > 4 else w for w in words]


def parse(text: str) -> dict:
    """``{name, description, body}`` of one SKILL.md, or raise ``CapabilityError`` saying what is missing."""
    parts = re.split(r"^---[ \t]*$", text.replace("\r\n", "\n"), maxsplit=2, flags=re.M)
    if len(parts) != 3 or parts[0].strip():
        raise CapabilityError("not a playbook: no header between two --- lines")
    try:
        head = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        raise CapabilityError("not a playbook: its header is not YAML") from exc
    head = head if isinstance(head, dict) else {}
    name, description = head.get("name"), head.get("description")
    if not (isinstance(name, str) and name.strip() and isinstance(description, str) and description.strip()):
        raise CapabilityError("not a playbook: its header names no name and description")
    return {"name": name.strip(), "description": " ".join(description.split()), "body": parts[2].strip()}


def _load(path: Path, roots) -> dict:
    path = _inside(Path(path), roots)
    if path.name != FILE or not path.is_file():
        raise CapabilityError(f"{path} is not a {FILE} file")
    with path.open("rb") as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise CapabilityError(f"{path} is over {MAX_BYTES} bytes")
    text, why = faithful_text(data)
    if text is None:
        raise CapabilityError(f"{path} is {why}")
    return {**parse(text), "path": str(path), "sha256": hashlib.sha256(data).hexdigest()}


def library(roots) -> list[dict]:
    """Every readable playbook under the read roots, in path order. A file that is no playbook is left out."""
    found, seen, looked = [], set(), 0
    for root in roots:
        base = Path(root).resolve()
        for folder, folders, files in os.walk(base, followlinks=False):
            looked += len(folders) + len(files)
            depth = len(Path(folder).relative_to(base).parts)
            folders[:] = [] if depth >= MAX_DEPTH else sorted(
                d for d in folders if not d.startswith(".") and d not in SKIP)
            path = Path(folder) / FILE
            if FILE in files and path.resolve() not in seen:
                seen.add(path.resolve())
                try:
                    found.append(_load(path, roots))
                except (CapabilityError, OSError):
                    continue
            if len(found) >= MAX_SKILLS or looked >= MAX_ENTRIES:
                return found
    return found


def find(roots, task: str = "", name: str | None = None) -> list[dict]:
    """Playbooks called ``name``, or those whose name and description share at least two words with ``task``, best
    first. Rarer words count more, and a word in the name counts twice. A ranking of words, not of meaning."""
    skills = library(roots)
    if name is not None:
        return [s for s in skills if s["name"].lower() == name.lower()]
    texts = [Counter(set(_words(s["name"] + " " + s["description"]))) + Counter(set(_words(s["name"]))) for s in skills]
    holds = Counter(w for t in texts for w in t)
    wanted = set(_words(task))
    ranked = []
    for skill, words in zip(skills, texts):
        shared = wanted & set(words)
        if len(shared) >= 2:
            score = sum(words[w] * math.log(1 + len(skills) / holds[w]) for w in shared) / math.sqrt(len(words))
            ranked.append({**skill, "score": round(score, 6), "shared_words": sorted(shared)})
    return sorted(ranked, key=lambda s: (-s["score"], s["path"]))


def excerpt(body: str, limit: int = GIVEN_CHARS) -> tuple[str, list[str]]:
    """Whole sections of ``body`` from the start, within ``limit``, and the headings of those left out. A ``#`` inside
    a fenced code block is not a heading. A first section that is itself too long is cut at a line and named."""
    sections, fence = [[]], None
    for line in body.split("\n"):
        mark = re.match(r"\s*(```+|~~~+)", line)
        if mark and (fence is None or mark.group(1).startswith(fence)):
            fence = None if fence else mark.group(1)
        if fence is None and not mark and re.match(r"#{1,3} ", line) and any(x.strip() for x in sections[-1]):
            sections.append([])
        sections[-1].append(line)
    texts = ["\n".join(s).strip() for s in sections]
    given, left, size = [], [], 0
    for text in texts:
        if not left and size + len(text) + 2 <= limit:
            given.append(text)
            size += len(text) + 2
            continue
        title = text.split("\n", 1)[0].lstrip("# ").strip()[:120]
        if not given and not left:
            given.append(text[:limit].rsplit("\n", 1)[0][:limit])
            title += " (cut)"
        left.append(title)
    return "\n\n".join(given), left


def read(params: dict, ctx: InvocationContext) -> dict:
    """``skills.read``: one playbook, only if its bytes are those of ``sha256``."""
    if set(params) != {"path", "sha256"} or not all(isinstance(v, str) for v in params.values()):
        raise CapabilityError("skills.read takes exactly path and sha256")
    skill = _load(Path(params["path"]), ctx.read_roots)
    same = skill["sha256"] == params["sha256"]
    text, left = excerpt(skill["body"])
    return {"name": skill["name"], "path": skill["path"], "sha256": skill["sha256"], "as_signed": same,
            "text": text if same else "", "sections_left_out": left if same else [], "trust": "file data; no authority"}
