#!/usr/bin/env python3
"""Label every open pull request and refresh the counts and lists on the Control Board issue.

    github_alignment_engine.py                                      read only: prints the counts
    github_alignment_engine.py --apply-labels --board-issue N       writes labels and the board's generated part

Git answers what git knows: which files a PR changes, whether it really merges, and which other open PRs it already
contains. GitHub's API gives the open PRs, their checks and their labels. Each PR gets the first label that applies:

* ``ci-fix-needed``: a check failed, or it conflicts with its own base. Main lacks GREG's code, so a conflict with main
  counts only for a PR based on main;
* ``stack-blocked``: a draft, or its base is neither main nor the integration line, or it contains another open PR;
* no label: its checks have not finished, or no tests ran;
* ``founder-gate``: its tests passed and it touches a path that .github/CODEOWNERS gives to the founder, or merging it
  into its base would change one;
* ``green-ready``: its tests passed and neither is so.

``founder-gate`` is also added beside another label, or alone, so a locked path always shows. ``green-ready`` never
stands beside it. Only these four labels are ever added or removed. Nothing here merges, closes, approves, rebases or
deletes.

GITHUB_TOKEN reads everything and writes to uniimente-kernel. ORG_ALIGNMENT_TOKEN, if set, writes the labels in the
other repositories and nothing else. Python standard library and git.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from typing import Callable
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
HOME = "uniimente-kernel"
REPOS = (HOME, "DALEOBANKS", "WealthMachineIntelligence", "RAILSCOUT")
# Where a repository's work is put together before main. The Kernel's reaches main through a chain of drafts.
LINES = {HOME: "claude/greg-full-machine-completion-whgiee"}
PREFIX = "alignment:"
LABELS = {              # the founder's words of 2026-12-23; the SOP says what each means in detail
    "green-ready": ("0e8a16", "CI passing, non-authority paths, ready for merge review."),
    "ci-fix-needed": ("d93f0b", "CI failing or merge conflict with `main`."),
    "stack-blocked": ("fbca04", "Stacked on unmerged branch, draft, or overlapping duplicate cluster."),
    "founder-gate": ("5319e7", "Touches protected constitution/authority paths."),
}
OWNED = {PREFIX + name for name in LABELS}
START, END = "<!-- alignment:generated -->", "<!-- /alignment:generated -->"
FAILED = {"failure", "timed_out", "action_required", "startup_failure"}
PASSED = {"success", "neutral", "skipped"}
EVENTS = {"pull_request", "push", "workflow_dispatch"}       # the ones that test the commit itself
RECORDS = {"collaboration-receipt.yml", "pr-close-extraction.yml", "directive-completion.yml"}   # paperwork, not tests
REQUIRED = {HOME: "canonical-ci.yml"}                        # without its success nothing in that repository passes
MOVED = "opened or pushed during the audit"


class EngineError(RuntimeError):
    temporary = False       # GitHub did not answer, or said it could not; it may have done the work all the same


def rate_limited(exc: Exception) -> bool:
    return "rate limit" in str(exc).lower()


def founder_paths(text: str) -> tuple[str, ...]:
    """The paths CODEOWNERS locks. One list serves both GitHub and the label."""
    rows = [line.split("#")[0].split() for line in text.splitlines()]
    return tuple(row[0].lstrip("/") for row in rows if len(row) > 1)


def touches_protected_paths(files: list[str], locked: tuple[str, ...]) -> bool:
    # In any letter case: on a Mac, Constitution/x.ucl lands on constitution/x.ucl. With the slash, a file or a link
    # that takes the place of a locked folder counts too.
    return any(f == p or (p.endswith("/") and f"{f}/".startswith(p))
               for f in map(str.casefold, files) for p in map(str.casefold, locked))


@dataclass
class PR:
    repo: str
    number: int
    title: str
    base: str
    draft: bool
    head: str
    labels: list[str] = field(default_factory=list)
    ci: str = "none"                                 # passing, failing, waiting, none (no tests ran)
    failing: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)   # both names of a renamed file
    added: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)       # with main
    base_conflicts: list[str] = field(default_factory=list)  # with its own base, when that is another branch
    line_conflicts: list[str] | None = None          # with the line; None when the repository has none
    in_line: bool = False
    carries_line: bool = False                       # one of the PRs that bring the line to main
    contains: list[int] = field(default_factory=list)
    gated: bool = False                              # it changes a locked path, or merging it into its base would
    line_gated: bool = False                         # merging it into the line would
    bucket: str = ""                                 # empty: no label says how it stands yet
    unread: str = ""                                 # why it could not be read
    main: str = "main"                               # what the repository calls its default branch

    @property
    def clash(self) -> list[str]:
        """The conflicts that count: with its own base. Main lacks GREG's code, so only a PR based on main is measured
        against main."""
        return self.conflicts if self.base == self.main else self.base_conflicts

    @property
    def absorbed(self) -> bool:
        """The line has all of it, so nothing is left to merge."""
        return self.in_line and not self.carries_line

    def wanted(self) -> set[str]:
        return {PREFIX + name for name in (self.bucket, "founder-gate" if self.gated else "") if name}


def classify(pr: PR, line: str | None = None) -> str:
    if pr.ci == "failing" or pr.clash:
        return "ci-fix-needed"
    if pr.draft or pr.base not in (pr.main, line) or pr.contains:
        return "stack-blocked"
    if pr.ci != "passing":
        return ""
    return "founder-gate" if pr.gated else "green-ready"


def said(exc: urllib.error.HTTPError) -> bytes:
    try:
        return exc.read()[:200]
    except (OSError, http.client.HTTPException):        # even the refusal was cut off
        return b""


class GitHub:
    def __init__(self, owner: str, token: str):
        self.owner, self.token = owner, token

    def call(self, method: str, path: str, payload=None):
        head = {"Accept": "application/vnd.github+json", "User-Agent": "uniimente-alignment-engine",
                "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
        if self.token:
            head["Authorization"] = f"Bearer {self.token}"
        body = None if payload is None else json.dumps(payload).encode()
        if method in ("POST", "DELETE"):
            time.sleep(1)       # GitHub blocks bursts of writes. The board's PATCH waits before it reads instead.
        # Only what is harmless to do twice is tried again. Adding a label a PR already has changes nothing.
        tries = 3 if method in ("GET", "DELETE") or re.search(r"/issues/\d+/labels$", path) else 1
        while True:
            tries -= 1
            request = urllib.request.Request(f"https://api.github.com/repos/{self.owner}/{path}", body, head,
                                             method=method)
            try:
                with urllib.request.urlopen(request, timeout=60) as answer:
                    raw = answer.read()
                return json.loads(raw) if raw else {}
            except urllib.error.HTTPError as exc:
                asked = exc.headers.get("Retry-After") or ""
                wait = int(asked) if asked.isdigit() else 5
                temporary = exc.code == 429 or exc.code >= 500 or (exc.code == 403 and asked != "")
                error = EngineError(f"{method} {path}: {exc.code} {said(exc)!r}")
            except (OSError, http.client.HTTPException, ValueError) as exc:     # no answer, or half of one
                wait, temporary, error = 5, True, EngineError(f"{method} {path}: no answer, {exc!r}")
            error.temporary = temporary
            if not temporary or not tries or wait > 60:
                raise error
            time.sleep(wait)

    def pages(self, path: str, key: str | None = None) -> list[dict]:
        rows, page = [], 1
        while True:
            answer = self.call("GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
            batch = answer[key] if key else answer
            rows += batch
            if len(batch) < 100:
                return rows
            page += 1


def open_prs(hub: GitHub, repo: str) -> list[dict]:
    """Every open PR once. The list moves while it is read: one that closes hides another, one that opens repeats
    another. So it is read twice, and a number that only the first reading had is asked for by itself."""
    first, second = ({p["number"]: p for p in hub.pages(f"{repo}/pulls?state=open")} for _ in range(2))
    for number in first.keys() - second.keys():
        one = hub.call("GET", f"{repo}/pulls/{number}")
        if one["state"] == "open":
            second[number] = one
    return [second[number] for number in sorted(second, reverse=True)]


def run_id(check: dict) -> int:
    found = re.search(r"/actions/runs/(\d+)", check.get("details_url") or "")
    return int(found[1]) if found else 0


def ci_state(checks: list[dict], files: dict[int, str] | None = None) -> tuple[str, list[str]]:
    """The newest run of each check decides. A cancelled check did not finish: that is no result, not a failure.
    With the workflow file of each run, a job cannot hide the failure of a job of the same name in another file."""
    newest: dict[tuple[str, str], dict] = {}
    for check in checks:
        key = ((files or {}).get(run_id(check), ""), check["name"])
        if key not in newest or check["id"] > newest[key]["id"]:
            newest[key] = check
    failing = sorted({name for (_, name), c in newest.items() if c["conclusion"] in FAILED})
    if failing:
        return "failing", failing
    if not newest:
        return "none", []
    done = all(c["status"] == "completed" and c["conclusion"] in PASSED for c in newest.values())
    return ("passing" if done else "waiting"), []


def read_ci(hub: GitHub, repo: str, sha: str) -> tuple[str, list[str]]:
    """Whether the tests of this very commit ran and passed. Its checks alone cannot say so: a workflow that waits for
    a runner, or was cancelled before it began, leaves no check. So where they would say yes, the runs are read too."""
    checks = hub.pages(f"{repo}/commits/{sha}/check-runs", "check_runs")
    state, failing = ci_state(checks)
    if state == "failing" or (state == "waiting" and not any(c["conclusion"] in FAILED for c in checks)):
        return state, failing
    runs = hub.pages(f"{repo}/actions/runs?head_sha={sha}", "workflow_runs")
    listed = {run["id"] for run in runs} | {0}
    # A pull request from a fork can stand on the same commit. Its runs and their checks say nothing about ours.
    ours = [run for run in runs if (run["head_repository"] or {}).get("full_name") == f"{hub.owner}/{repo}"] or runs
    others = {run["id"] for run in runs} - {run["id"] for run in ours}
    checks, runs = [check for check in checks if run_id(check) not in others], ours
    runs += [hub.call("GET", f"{repo}/actions/runs/{n}")            # GitHub's list of runs can lag behind its checks
             for n in sorted({run_id(check) for check in checks} - listed)]
    files = {run["id"]: run["path"].split("@")[0].split("/")[-1] for run in runs}
    newest = {files[run["id"]]: run for run in sorted(runs, key=lambda run: run["id"]) if run["event"] in EVENTS}
    state, failing = ci_state(checks, files)
    # A run that broke before its first job has no check. One that waits for approval has not run.
    failing = failing or sorted(f for f, run in newest.items() if run["conclusion"] in FAILED - {"action_required"})
    if failing:
        return "failing", failing
    if state == "waiting" or any(run["conclusion"] not in PASSED for run in newest.values()):
        return "waiting", []
    tested = {f for f, run in newest.items() if run["conclusion"] == "success"} - RECORDS
    return ("passing" if (REQUIRED[repo] in tested if repo in REQUIRED else tested) else "none"), []


def try_git(clone: Path, *args: str) -> tuple[int, str, str]:
    run = subprocess.run(["git", "-C", str(clone), *args], capture_output=True)
    return run.returncode, run.stdout.decode("utf-8", "replace"), run.stderr.decode("utf-8", "replace")


def git(clone: Path, *args: str) -> str:
    code, out, err = try_git(clone, *args)
    if code:
        raise EngineError(f"git {' '.join(args)[:120]}: {err.strip()[-200:]}")
    return out


def fetch(url: str, clone: Path) -> Path:
    """Every branch and pull request head, into a repository of its own. No working tree, so no PR code can run."""
    git(clone.parent, "init", "-q", "--bare", str(clone))
    git(clone, "fetch", "-q", "--no-tags", url, "+refs/heads/*:refs/heads/*", "+refs/pull/*/head:refs/pull/*")
    return clone


def merge(clone: Path, ours: str, theirs: str) -> tuple[list[str], list[str]]:
    """What merging theirs into ours would do: the files that conflict, and every file of ours that would change."""
    code, out, err = try_git(clone, "merge-tree", "--write-tree", "--name-only", "--no-messages", "-z", ours, theirs)
    if code in (0, 1) and out:  # git also exits 1, with nothing on stdout, when a commit is missing
        tree, *clash = out.split("\0")[:-1]
        if code and not clash:      # git gives up without naming a file, for example when a folder was split in two
            clash = ["(git names no file)"]
        return clash, git(clone, "diff", "--name-only", "--no-renames", "-z", ours, tree).split("\0")[:-1]
    if "unrelated histories" in err:
        return ["(no shared history)"], []
    raise EngineError(f"merge-tree {ours} {theirs}: {err.strip()[-200:]}")


def conflicts(clone: Path, ours: str, theirs: str) -> list[str]:
    return merge(clone, ours, theirs)[0]


def exists(clone: Path, ref: str) -> bool:
    return try_git(clone, "cat-file", "-e", ref + "^{commit}")[0] == 0


def read_git(clone: Path, pr: PR, base_sha: str, default: str, line: str | None, locked: tuple[str, ...]) -> PR:
    base = f"refs/heads/{pr.base}" if exists(clone, f"refs/heads/{pr.base}") else base_sha
    if not exists(clone, base):
        raise EngineError("its base branch and base commit are both gone")
    if try_git(clone, "merge-base", base, pr.head)[0]:
        raise EngineError("it shares no history with its base")
    # -z because git otherwise quotes a name with an accent, a quote or a tab, and a quoted name matches no locked path.
    fields = iter(git(clone, "diff", "--name-status", "-z", "-M", f"{base}...{pr.head}").split("\0")[:-1])
    for status in fields:
        names = [next(fields) for _ in range(2 if status[0] in "RC" else 1)]
        pr.files += names
        pr.added += names if status == "A" else []
    # Its own changes are not all that a merge does. When both sides merged each other before, git compares with only one
    # of the places where they parted, and the merge can put an old text back that the comparison does not show.
    clash, changed = merge(clone, base, pr.head)
    pr.gated = touches_protected_paths(pr.files + changed, locked)
    pr.conflicts = clash if pr.base == default else conflicts(clone, f"refs/heads/{default}", pr.head)
    pr.base_conflicts = [] if pr.base == default else clash
    if line:
        pr.in_line = not git(clone, "rev-list", "-n", "1", pr.head, "--not", line).strip()
        pr.line_conflicts, changed = merge(clone, line, pr.head)    # with what the branch it stands on brings along
        pr.line_gated = touches_protected_paths(changed, locked)
    return pr


def contained(clone: Path, prs: list[PR], ours: set[int], known: list[str]) -> None:
    """Which other open PRs each one carries, leaving out what main or the line already has.

    Only ``ours``, not those from forks: a stranger could open one on a commit of ours and mark our PR as stacked."""
    def one(pr: PR) -> None:
        own = set(git(clone, "rev-list", pr.head, "--not", *known).split())
        pr.contains = sorted(o.number for o in prs if o.number in ours and o.number != pr.number and o.head in own
                             and o.head != pr.head)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, prs))


def audit(hub: GitHub, repo: str, clone: Path, locked: tuple[str, ...]) -> tuple[list[PR], list[PR], dict]:
    """The PRs that could be read, those that could not, and how the line stands."""
    default = hub.call("GET", repo)["default_branch"]
    raw = open_prs(hub, repo)
    line = f"refs/heads/{LINES[repo]}" if repo in LINES and exists(clone, f"refs/heads/{LINES[repo]}") else None

    def one(p: dict) -> PR:
        pr = PR(repo, p["number"], p["title"], p["base"]["ref"], p["draft"], p["head"]["sha"],
                [label["name"] for label in p["labels"]], main=default)
        try:
            if not exists(clone, pr.head):
                raise EngineError(MOVED)
            pr.ci, pr.failing = read_ci(hub, repo, pr.head)
            return read_git(clone, pr, p["base"]["sha"], default, line, locked)
        except EngineError as exc:
            if rate_limited(exc):       # every other PR would fail the same way
                raise
            pr.unread = str(exc)
            return pr
    with ThreadPoolExecutor(8) as pool:
        every = list(pool.map(one, raw))
    # A PR from a fork is not ours: it can name its branch like the line, or stand on any commit of another PR.
    own = [p for p in raw if (p["head"]["repo"] or {}).get("full_name") == p["base"]["repo"]["full_name"]]
    ours = {p["number"] for p in own}
    contained(clone, [pr for pr in every if pr.unread != MOVED], ours, [f"refs/heads/{default}", *([line] if line else [])])
    prs, unread = [pr for pr in every if not pr.unread], [pr for pr in every if pr.unread]
    broken = [pr.unread for pr in unread if pr.unread != MOVED]
    if broken and not prs:
        raise EngineError(f"none of its {len(every)} open pull requests could be read. The first: {broken[0]}")
    for pr in prs:
        pr.bucket = classify(pr, LINES.get(repo))
    facts = {}
    if line:
        facts = {"ahead": int(git(clone, "rev-list", "--count", line, "--not", f"refs/heads/{default}")),
                 "conflicts": conflicts(clone, f"refs/heads/{default}", line),
                 "chain": chain(own, LINES[repo], default)}
        for pr in prs:
            pr.carries_line = pr.number in facts["chain"]
    return prs, unread, facts


def chain(raw: list[dict], branch: str, default: str) -> list[int]:
    """The open PRs that carry the line to main, in order; empty when they do not reach it."""
    by_head, found = {p["head"]["ref"]: p for p in raw}, []
    while branch != default:
        if branch not in by_head or by_head[branch]["number"] in found:
            return []
        found.append(by_head[branch]["number"])
        branch = by_head[branch]["base"]["ref"]
    return found


def write_labels(hub: GitHub, repo: str, prs: list[PR], unread: list[PR] | tuple = ()) -> str:
    """Make each PR's alignment labels exactly the wanted ones; every other label stays. Returns what happened.
    A PR that could not be read only loses green-ready: nobody has checked its newest commit."""
    have = {label["name"] for label in hub.pages(f"{repo}/labels")}
    changed, wrote = 0, False

    def write(method: str, path: str, payload=None) -> None:
        nonlocal wrote
        try:
            hub.call(method, path, payload)
            wrote = True
        except EngineError as exc:
            if not (method == "DELETE" and ": 404 " in str(exc)):       # 404: someone took the label off already
                raise
    try:
        for name, (color, text) in LABELS.items():
            if PREFIX + name not in have:
                write("POST", f"{repo}/labels", {"name": PREFIX + name, "color": color, "description": text})
        for pr in [*prs, *unread]:
            now = OWNED & set(pr.labels)
            wanted = now - {PREFIX + "green-ready"} if pr.unread else pr.wanted()
            for name in sorted(now - wanted):       # first, so that a stop in between never leaves two that disagree
                write("DELETE", f"{repo}/issues/{pr.number}/labels/{urllib.parse.quote(name, safe='')}")
            if wanted - now:
                write("POST", f"{repo}/issues/{pr.number}/labels", {"labels": sorted(wanted - now)})
            changed += now != wanted
        return f"{changed} changed"
    except EngineError as exc:
        if not wrote and re.search(r": 40[34] ", str(exc)) and not rate_limited(exc):
            return "not written: this token may not label here"
        raise


INERT = str.maketrans({"`": "'", "|": "¦", "<": "‹", ">": "›"})


def quoted(text: str, room: int = 90) -> str:
    """What someone else wrote, as code: GitHub sees no mention, link, HTML, marker or table cell in it."""
    clean = "".join(c if c.isprintable() else " " for c in text).translate(INERT).strip() or "(empty)"
    return f"`{clean if len(clean) <= room else clean[:room - 1] + '…'}`"


def link(owner: str, pr: PR) -> str:
    return f"[#{pr.number}](https://github.com/{owner}/{pr.repo}/pull/{pr.number})"


def refs(repo: str, some: list[int]) -> str:
    """The board is a kernel issue: GitHub turns a bare #5 there into a link to the kernel's #5. Others go as code."""
    text = ", ".join(f"#{n}" for n in some[:30])
    return (text if repo == HOME else f"`{text}`") + (f" and {len(some) - 30} more" if len(some) > 30 else "")


def capped(rows: list[str], most: int) -> list[str]:
    return rows[:most] + ([f"- and {len(rows) - most} more"] if len(rows) > most else [])


def trouble(pr: PR) -> str:
    parts = [f"failed: {quoted(', '.join(pr.failing[:3]), 110)}"] if pr.failing else []
    if pr.clash:
        many = "" if pr.clash[0].startswith("(") else f" in {len(pr.clash)} file{'s' * (len(pr.clash) > 1)}"
        parts.append(f"conflicts with {'`main`' if pr.base == pr.main else 'its own base'}{many}")
    return "; ".join(parts) + (" (already inside the line)" if pr.absorbed else "")


def report(owner: str, found: dict[str, tuple[list[PR], list[PR], dict]], notes: dict[str, str],
           missing: dict[str, str] | None = None) -> str:
    """The generated part of the board. GitHub refuses an issue text over 65,536 characters, and people write the rest
    of it, so the lists get shorter until this part is under 50,000."""
    for most in (100, 50, 25, 10):
        text = page(owner, found, notes, missing or {}, most)
        if len(text) < 50000:
            break
    return text


def page(owner: str, found: dict[str, tuple[list[PR], list[PR], dict]], notes: dict[str, str],
         missing: dict[str, str], most: int) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    columns = {"open": "Open", "green-ready": "Green-ready", "founder-gate": "Founder-gate",
               "ci-fix-needed": "CI fix needed", "stack-blocked": "Stack-blocked", "gated": "Touch a locked path",
               "": "No state label yet", "waiting": "Checks not finished", "none": "No tests ran"}
    out = [f"_Generated {now} by `scripts/github_alignment_engine.py`. Edits here are overwritten._", "", "### Counts",
           "", "| Repository | " + " | ".join(columns.values()) + " |", "|---|" + "---:|" * len(columns)]
    total: Counter = Counter()
    for repo, (prs, unread, _) in found.items():
        row = Counter(pr.bucket for pr in prs) + Counter(pr.ci for pr in prs)
        row["open"], row["gated"] = len(prs) + len(unread), sum(pr.gated for pr in prs)
        total += row
        out.append("| " + " | ".join([repo, *(str(row[k]) for k in columns)]) + " |")
    out += ["| **All** | " + " | ".join(f"**{total[k]}**" for k in columns) + " |", "",
            "Locked path, checks not finished and no tests ran are counted across all labels. In uniimente-kernel only "
            "Canonical CI counts as tests."]
    for repo, why in missing.items():
        out += ["", f"**{repo} was not read** and is missing above and below: {quoted(why, 200)}"]
    for repo, (_, unread, _) in found.items():
        for why in dict.fromkeys(pr.unread for pr in unread):
            out += ["", f"Not read in {repo}, {quoted(why, 200)}: "
                    + refs(repo, [pr.number for pr in unread if pr.unread == why])]
        if repo in notes:
            out += ["", f"Labels in {repo}: {notes[repo]}."]
    every = [pr for prs, _, _ in found.values() for pr in prs]
    seen = lambda p: f"{link(owner, p)} at `{p.head[:7]}` {quoted(p.title)}"
    for bucket, title in (("green-ready", "Green-ready: compare the commit with the pull request before merging"),
                          ("founder-gate", "Passing, touches a locked path: the founder decides")):
        rows = [f"- {p.repo} {seen(p)}" for p in every if p.bucket == bucket]
        out += ["", f"### {title} ({len(rows)})", "", *capped(rows, most)]
    for repo, (prs, _, facts) in found.items():
        if facts:
            path = " → ".join(f"#{n}" for n in facts["chain"]) or "no complete chain of open PRs"
            clash = f"{len(facts['conflicts'])} conflicting files" if facts["conflicts"] else "no conflict"
            out += ["", f"### {repo}: how far `main` is behind", "",
                    f"The integration line `{LINES[repo]}` is **{facts['ahead']:,} commits** ahead of `main`, with "
                    f"{clash}. Path to `main`: {path}."]
            clean = [p for p in prs if p.ci == "passing" and not p.in_line and p.line_conflicts == []]
            ready = [p for p in clean if not p.gated and not p.line_gated]
            held = [p.number for p in clean if p.gated or p.line_gated]
            inside = {n for p in ready for n in p.contains}
            top = [p for p in ready if p.number not in inside]
            out += ["", f"### {repo}: green, no locked path, merges cleanly into the line ({len(ready)})", "",
                    "Drafts are listed too; a draft has no green-ready label. A PR carried by another one listed is "
                    "shown with it."]
            out += ["", f"Left out, because they touch a locked path or the merge would change one: {refs(repo, held)}"
                    ] if held else []
            out += capped([f"- {seen(p)}" + (f" (carries {refs(repo, p.contains)})" if p.contains else "")
                           for p in top], most)
            done = [link(owner, p) for p in prs if p.absorbed]
            out += ["", f"### {repo}: already inside the line ({len(done)})", "",
                    "They need no merge. The founder closes them after the line has landed.", "", ", ".join(done[:most])
                    + (f" and {len(done) - most} more" if len(done) > most else "")]
    stacks = sorted((p for p in every if len(p.contains) > 1 and not p.in_line
                     and not any(p.number in q.contains and q.repo == p.repo for q in every)),
                    key=lambda p: -len(p.contains))
    out += ["", "### One merge lands several", ""]
    out += capped([f"- {p.repo} {link(owner, p)} carries {refs(p.repo, p.contains)}" for p in stacks], most // 4)
    out += ["", "### Two PRs add the same file", ""]
    out += capped([f"- {repo}: {refs(repo, who)} add {quoted(names[0])}"
                   + (f" and {len(names) - 1} more" if names[1:] else "") for repo, who, names in same_new_file(every)],
                  most // 4)
    broken = [p for p in every if p.bucket == "ci-fix-needed"]
    out += ["", f"### To repair ({len(broken)})", "",
            "A check failed, or it conflicts with its own base: `main`, the line, or another branch. A conflict with "
            "`main` counts only for a pull request based on `main`."]
    for repo in found:
        out += ["", *capped([f"- {repo} {link(owner, p)}: {trouble(p)}" for p in broken if p.repo == repo], most)]
    return "\n".join(out)


def same_new_file(prs: list[PR]) -> list[tuple[str, list[int], list[str]]]:
    """Groups of PRs that each add the same file while none carries another: likely duplicates, for a person to read."""
    owners: dict[tuple[str, str], list[PR]] = {}
    for pr in prs:
        for name in ([] if pr.in_line else pr.added):
            owners.setdefault((pr.repo, name), []).append(pr)
    groups: dict[tuple, list[str]] = {}
    for (repo, name), who in owners.items():
        carried = {n for p in who for n in p.contains}
        rest = sorted(p.number for p in who if p.number not in carried)
        if len(rest) > 1:
            groups.setdefault((repo, tuple(rest)), []).append(name)
    return sorted(((r, list(n), sorted(f)) for (r, n), f in groups.items()), key=lambda g: (-len(g[2]), g[0], g[1]))


def finished(hub: GitHub, found: dict[str, tuple[list[PR], list[PR], dict]], text: str) -> str:
    """A line naming the PRs that the hand-kept order still lists although they are closed or inside the line."""
    order = re.search(r"^#+ The order\n(.*?)(?=^#+ |\Z)", text, re.M | re.S)
    named: dict[str, list[int]] = {}
    for row in (order[1] if order else "").splitlines():
        repo = HOME                     # until the row names another one: "WealthMachine #48, then #49"
        for name, number in re.findall(r"(kernel|DALEOBANKS|WealthMachine|RAILSCOUT)|#(\d+)\b", row, re.I):
            if name:
                repo = next(r for r in REPOS if name.lower() in r.lower())
            elif repo in found and int(number) not in named.setdefault(repo, []):
                named[repo].append(int(number))
    done = []
    for repo, some in named.items():
        inside = {pr.number: pr.absorbed for pr in [*found[repo][0], *found[repo][1]]}

        def over(number: int) -> bool:
            if number in inside:
                return inside[number]
            try:
                return hub.call("GET", f"{repo}/pulls/{number}")["state"] == "closed"
            except EngineError:         # an issue, not a pull request; or no answer, and then nothing is claimed
                return False
        some = sorted(n for n in some if over(n))
        done += [("" if repo == HOME else f"{repo} ") + refs(repo, some)] if some else []
    line = "Named in the order but finished (closed, or already inside the line): "
    return f"{line}{'; '.join(done)}.\n\n" if done else ""


def write_board(hub: GitHub, repo: str, number: int, generated: str,
                about: Callable[[str], str] = lambda above: "") -> None:
    """Replace only the part between the markers. What people wrote around it is kept, or nothing is written.
    ``about`` may add a line on what stands above the markers."""
    why = "someone edited it each time it was about to be written"
    for _ in range(3):
        time.sleep(1)       # before reading, not between reading and writing, where an edit would be lost
        body = hub.call("GET", f"{repo}/issues/{number}").get("body") or ""
        if body.count(START) != 1 or body.count(END) != 1 or body.index(START) > body.index(END):
            raise EngineError(f"issue #{number} does not hold exactly one generated section; nothing was written")
        above, below = body[:body.index(START)], body[body.index(END):]
        text = about(above) + generated
        if START in text or END in text:
            raise EngineError("the generated text itself holds a marker; nothing was written")
        new = f"{above}{START}\n{text}\n{below}"
        if len(new) > 65000:
            raise EngineError(f"the board would be {len(new)} characters, over GitHub's limit; nothing was written")
        if new == body:         # a try that seemed to fail did arrive
            return
        if (hub.call("GET", f"{repo}/issues/{number}").get("body") or "") != body:
            continue
        try:
            hub.call("PATCH", f"{repo}/issues/{number}", {"body": new})
            return
        except EngineError as exc:
            if not exc.temporary:
                raise
            why = str(exc)
    raise EngineError(f"issue #{number} was not refreshed: {why}")


def token() -> str:
    found = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not found:
        try:
            found = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            pass
    return found.strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--owner", default="dababiyoda")
    parser.add_argument("--repos", default=",".join(REPOS))
    parser.add_argument("--apply-labels", action="store_true")
    parser.add_argument("--board-issue", type=int, help="issue whose generated section is rewritten")
    parser.add_argument("--board-repo", default=HOME)
    parser.add_argument("--report-md", help="also write the report here")
    parser.add_argument(
        "--codeowners",
        type=Path,
        default=ROOT / ".github/CODEOWNERS",
        help="path to CODEOWNERS file defining founder-gated paths",
    )
    args = parser.parse_args(argv)
    if not args.codeowners.is_file():
        print(
            f"Error: CODEOWNERS file not found at '{args.codeowners}'. "
            "Provide an existing file via --codeowners PATH.",
            file=sys.stderr,
        )
        return 2
    home = GitHub(args.owner, token())
    away = GitHub(args.owner, os.environ.get("ORG_ALIGNMENT_TOKEN", "").strip() or home.token)
    locked = founder_paths(args.codeowners.read_text(encoding="utf-8"))
    found, notes, missing, failed = {}, {}, {}, []
    with tempfile.TemporaryDirectory() as scratch:
        for repo in args.repos.split(","):
            try:
                clone = fetch(f"https://github.com/{args.owner}/{repo}", Path(scratch) / f"{repo}.git")
                found[repo] = audit(home, repo, clone, locked)
            except (EngineError, OSError) as exc:
                missing[repo] = str(exc)
                failed.append(f"{repo} was not read: {exc}")
                continue
            if args.apply_labels:
                try:
                    notes[repo] = write_labels(home if repo == HOME else away, repo, *found[repo][:2])
                except EngineError as exc:
                    notes[repo] = f"not finished, {quoted(str(exc), 200)}"
                    failed.append(f"labels in {repo}: {exc}")
    text = report(args.owner, found, notes, missing)
    if args.report_md:
        Path(args.report_md).write_text(text + "\n", encoding="utf-8")
    if args.board_issue and found:
        try:
            write_board(home, args.board_repo, args.board_issue, text, lambda above: finished(home, found, above))
        except EngineError as exc:
            failed.append(f"the board: {exc}")
    print(re.split(r"\n### (?!Counts)", text)[0])
    for line in failed:
        print("Trouble:", " ".join(line.split()), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
