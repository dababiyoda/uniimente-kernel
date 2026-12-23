#!/usr/bin/env python3
"""Label every open pull request and refresh the merge queue on the Control Board issue.

    github_alignment_engine.py                                      read only: prints the counts
    github_alignment_engine.py --apply-labels --board-issue N       writes labels and the board's generated part

Git answers what git knows: which files a PR changes, whether it really merges, and which other open PRs it already
contains. GitHub's API gives the open PRs, their check runs and their labels. Each PR gets one bucket, the first that
applies:

* ``ci-fix-needed``: a check failed, or the PR does not merge with main;
* ``stack-blocked``: its base is not main, it contains another open PR, or it is a draft;
* ``ci-fix-needed`` again when no complete passing result exists;
* ``founder-gate``: everything passes and it touches a path that .github/CODEOWNERS gives to the founder;
* ``green-ready``: everything passes and it touches none.

``founder-gate`` is also added beside another bucket, so a locked path always shows. ``green-ready`` never stands
beside it. Only ``alignment:*`` labels are ever added or removed. Nothing here merges, closes, approves, rebases or
deletes. Python standard library and git.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REPOS = ("uniimente-kernel", "DALEOBANKS", "WealthMachineIntelligence", "RAILSCOUT")
# Where a repository's work is put together before main. The Kernel's reaches main through a chain of drafts.
LINES = {"uniimente-kernel": "claude/greg-full-machine-completion-whgiee"}
PREFIX = "alignment:"
LABELS = {
    "green-ready": ("0e8a16", "CI passing, non-authority paths, ready for merge review."),
    "ci-fix-needed": ("d93f0b", "CI failing or merge conflict with `main`."),
    "stack-blocked": ("fbca04", "Stacked on unmerged branch, draft, or overlapping duplicate cluster."),
    "founder-gate": ("5319e7", "Touches protected constitution/authority paths."),
}
COLUMNS = ("open", "green-ready", "founder-gate", "ci-fix-needed", "stack-blocked", "gated")
START, END = "<!-- alignment:generated -->", "<!-- /alignment:generated -->"
FAILED = {"failure", "timed_out", "action_required", "startup_failure"}


class EngineError(RuntimeError):
    pass


def founder_paths(text: str) -> tuple[str, ...]:
    """The paths CODEOWNERS locks. One list serves both GitHub and the label."""
    rows = [line.split("#")[0].split() for line in text.splitlines()]
    return tuple(row[0].lstrip("/") for row in rows if len(row) > 1)


def touches_protected_paths(files: list[str], locked: tuple[str, ...]) -> bool:
    return any(f == p or (p.endswith("/") and f.startswith(p)) for f in files for p in locked)


@dataclass
class PR:
    repo: str
    number: int
    title: str
    base: str
    draft: bool
    head: str
    labels: list[str] = field(default_factory=list)
    ci: str = "none"                                 # passing, failing, waiting, none
    failing: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)   # both names of a renamed file
    added: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)       # with main
    base_conflicts: list[str] = field(default_factory=list)  # with its own base, when that is another branch
    line_conflicts: list[str] | None = None          # with the line; None when the repository has none
    in_line: bool = False
    contains: list[int] = field(default_factory=list)
    gated: bool = False
    bucket: str = ""

    def wanted(self) -> set[str]:
        return {PREFIX + self.bucket} | ({PREFIX + "founder-gate"} if self.gated else set())


def classify(pr: PR, default: str = "main") -> str:
    if pr.ci == "failing" or pr.conflicts:
        return "ci-fix-needed"
    if pr.base != default or pr.contains or pr.draft:
        return "stack-blocked"
    if pr.ci != "passing":
        return "ci-fix-needed"
    return "founder-gate" if pr.gated else "green-ready"


def ci_state(runs: list[dict]) -> tuple[str, list[str]]:
    """The newest run of each check decides. A cancelled check did not finish: that is no result, not a failure."""
    newest: dict[str, dict] = {}
    for run in runs:
        if run["name"] not in newest or run["id"] > newest[run["name"]]["id"]:
            newest[run["name"]] = run
    failing = sorted(n for n, r in newest.items() if r["conclusion"] in FAILED)
    if failing:
        return "failing", failing
    if not newest:
        return "none", []
    done = all(r["status"] == "completed" and r["conclusion"] in ("success", "neutral", "skipped")
               for r in newest.values())
    return ("passing" if done else "waiting"), []


class GitHub:
    def __init__(self, owner: str, token: str):
        self.owner, self.token = owner, token

    def call(self, method: str, path: str, payload=None):
        head = {"Accept": "application/vnd.github+json", "User-Agent": "uniimente-alignment-engine",
                "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
        if self.token:
            head["Authorization"] = f"Bearer {self.token}"
        body = None if payload is None else json.dumps(payload).encode()
        if method != "GET":
            time.sleep(1)       # GitHub asks for a second between writes and blocks bursts
        request = urllib.request.Request(f"https://api.github.com/repos/{self.owner}/{path}", body, head, method=method)
        try:
            with urllib.request.urlopen(request, timeout=60) as answer:
                raw = answer.read()
        except urllib.error.HTTPError as exc:
            raise EngineError(f"{method} {path}: {exc.code} {exc.read()[:200]!r}") from exc
        return json.loads(raw) if raw else {}

    def pages(self, path: str, key: str | None = None) -> list[dict]:
        rows, page = [], 1
        while True:
            answer = self.call("GET", f"{path}{'&' if '?' in path else '?'}per_page=100&page={page}")
            batch = answer[key] if key else answer
            rows += batch
            if len(batch) < 100:
                return rows
            page += 1


def git(clone: Path, *args: str, ok: tuple[int, ...] = (0,)) -> str:
    run = subprocess.run(["git", "-C", str(clone), *args], capture_output=True, text=True, errors="replace")
    if run.returncode not in ok:
        raise EngineError(f"git {' '.join(args)[:120]}: {run.stderr.strip()[-200:]}")
    return run.stdout


def fetch(url: str, clone: Path) -> Path:
    """Every branch and pull request head, into a repository of its own. No working tree, so no PR code can run."""
    git(clone.parent, "init", "-q", "--bare", str(clone))
    git(clone, "fetch", "-q", "--no-tags", url, "+refs/heads/*:refs/heads/*", "+refs/pull/*/head:refs/pull/*")
    return clone


def conflicts(clone: Path, ours: str, theirs: str) -> list[str]:
    run = subprocess.run(["git", "-C", str(clone), "merge-tree", "--write-tree", "--name-only", "--no-messages", ours,
                          theirs], capture_output=True, text=True, errors="replace")
    if run.returncode == 0:
        return []
    if run.returncode == 1 and run.stdout:       # git also exits 1, with nothing on stdout, when a commit is missing
        return run.stdout.split("\n")[1:-1]
    if "unrelated histories" in run.stderr:
        return ["(no shared history)"]
    raise EngineError(f"merge-tree {ours} {theirs}: {run.stderr.strip()[-200:]}")


def exists(clone: Path, ref: str) -> bool:
    return subprocess.run(["git", "-C", str(clone), "cat-file", "-e", ref + "^{commit}"],
                          capture_output=True).returncode == 0


def read_git(clone: Path, pr: PR, base_sha: str, default: str, line: str | None, locked: tuple[str, ...]) -> PR:
    main = f"refs/heads/{default}"
    base = f"refs/heads/{pr.base}" if exists(clone, f"refs/heads/{pr.base}") else base_sha
    rows = [r.split("\t") for r in git(clone, "diff", "--name-status", "-M", f"{base}...{pr.head}").splitlines()]
    pr.files = [name for row in rows for name in row[1:]]
    pr.added = [row[-1] for row in rows if row[0] == "A"]
    pr.gated = touches_protected_paths(pr.files, locked)
    pr.conflicts = conflicts(clone, main, pr.head)
    pr.base_conflicts = [] if pr.base == default else conflicts(clone, base, pr.head)
    if line:
        pr.in_line = not git(clone, "rev-list", "-n", "1", pr.head, "--not", line).strip()
        pr.line_conflicts = conflicts(clone, line, pr.head)
    return pr


def contained(clone: Path, prs: list[PR], known: list[str]) -> None:
    """Which other open PRs each one carries, leaving out what main or the line already has."""
    def one(pr: PR) -> None:
        own = set(git(clone, "rev-list", pr.head, "--not", *known).split())
        pr.contains = sorted(o.number for o in prs if o.number != pr.number and o.head in own and o.head != pr.head)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(one, prs))


def audit(hub: GitHub, repo: str, clone: Path, locked: tuple[str, ...]) -> tuple[list[PR], list[int], dict]:
    default = hub.call("GET", repo)["default_branch"]
    raw = hub.pages(f"{repo}/pulls?state=open")
    line = f"refs/heads/{LINES[repo]}" if repo in LINES and exists(clone, f"refs/heads/{LINES[repo]}") else None
    unread = [p["number"] for p in raw if not exists(clone, p["head"]["sha"])]      # opened or pushed since the fetch

    def one(p: dict) -> PR:
        pr = PR(repo, p["number"], p["title"], p["base"]["ref"], p["draft"], p["head"]["sha"],
                [label["name"] for label in p["labels"]])
        pr.ci, pr.failing = ci_state(hub.pages(f"{repo}/commits/{pr.head}/check-runs", "check_runs"))
        return read_git(clone, pr, p["base"]["sha"], default, line, locked)
    with ThreadPoolExecutor(8) as pool:
        prs = list(pool.map(one, [p for p in raw if p["number"] not in unread]))
    contained(clone, prs, [f"refs/heads/{default}", *([line] if line else [])])
    for pr in prs:
        pr.bucket = classify(pr, default)
    facts = {}
    if line:
        facts = {"ahead": int(git(clone, "rev-list", "--count", line, "--not", f"refs/heads/{default}")),
                 "conflicts": conflicts(clone, f"refs/heads/{default}", line),
                 "chain": chain(raw, LINES[repo], default)}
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


def write_labels(hub: GitHub, repo: str, prs: list[PR]) -> str:
    """Make each PR's alignment labels exactly the wanted ones; every other label stays. Returns what happened."""
    try:
        have = {label["name"] for label in hub.pages(f"{repo}/labels")}
        for name, (color, text) in LABELS.items():
            if PREFIX + name not in have:
                hub.call("POST", f"{repo}/labels", {"name": PREFIX + name, "color": color, "description": text})
        changed = 0
        for pr in prs:
            now = {name for name in pr.labels if name.startswith(PREFIX)}
            if pr.wanted() - now:
                hub.call("POST", f"{repo}/issues/{pr.number}/labels", {"labels": sorted(pr.wanted() - now)})
            for name in sorted(now - pr.wanted()):
                hub.call("DELETE", f"{repo}/issues/{pr.number}/labels/{urllib.parse.quote(name, safe='')}")
            changed += now != pr.wanted()
        return f"{changed} changed"
    except EngineError as exc:
        if (": 403 " in str(exc) or ": 404 " in str(exc)) and "rate limit" not in str(exc):
            return "not written: this token may not label here"
        raise


def link(owner: str, pr: PR) -> str:
    return f"[#{pr.number}](https://github.com/{owner}/{pr.repo}/pull/{pr.number})"


def report(owner: str, found: dict[str, tuple[list[PR], list[int], dict]], notes: dict[str, str]) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    out = [f"_Generated {now} by `scripts/github_alignment_engine.py`. Edits here are overwritten._", "", "### Counts",
           "", "| Repository | Open | Green-ready | Founder-gate | CI fix needed | Stack-blocked | Touch a locked path |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    total: Counter = Counter()
    for repo, (prs, unread, _) in found.items():
        row = Counter(pr.bucket for pr in prs)
        row["open"], row["gated"] = len(prs) + len(unread), sum(pr.gated for pr in prs)
        total += row
        out.append("| " + " | ".join([repo, *(str(row[k]) for k in COLUMNS)]) + " |")
    out.append("| **All** | " + " | ".join(f"**{total[k]}**" for k in COLUMNS) + " |")
    for repo, (prs, unread, facts) in found.items():
        if unread:
            out += ["", f"Not read in {repo} (pushed during the audit): " + ", ".join(f"#{n}" for n in unread)]
        if repo in notes:
            out += ["", f"Labels in {repo}: {notes[repo]}."]
        if facts:
            path = " → ".join(f"#{n}" for n in facts["chain"]) or "no complete chain of open PRs"
            clash = f"{len(facts['conflicts'])} conflicting files" if facts["conflicts"] else "no conflict"
            out += ["", f"### {repo}: how far `main` is behind", "",
                    f"The integration line `{LINES[repo]}` is **{facts['ahead']:,} commits** ahead of `main`, with "
                    f"{clash}. Path to `main`: {path}."]
            ready = [p for p in prs if p.ci == "passing" and not p.gated and not p.in_line and p.line_conflicts == []]
            inside = {n for p in ready for n in p.contains}
            top = [p for p in ready if p.number not in inside]
            out += ["", f"### {repo}: green, no locked path, merges cleanly into the line ({len(ready)})", "",
                    "Drafts, so not labelled green-ready. A PR carried by another one listed is shown with it."]
            out += [f"- {link(owner, p)} {p.title[:90]}" + (f" (carries {', '.join(f'#{n}' for n in p.contains)})"
                                                            if p.contains else "") for p in top[:45]]
            done = [p for p in prs if p.in_line]
            out += ["", f"### {repo}: already inside the line ({len(done)})", "",
                    "They need no merge. They close when the line reaches `main`: " + ", ".join(link(owner, p) for p in done)]
    every = [pr for prs, _, _ in found.values() for pr in prs]
    stacks = sorted((p for p in every if len(p.contains) > 1 and not p.in_line
                     and not any(p.number in q.contains and q.repo == p.repo for q in every)),
                    key=lambda p: -len(p.contains))
    out += ["", "### One merge lands several", ""]
    out += [f"- {p.repo} {link(owner, p)} carries {', '.join(f'#{n}' for n in p.contains[:30])}" for p in stacks[:20]]
    out += ["", "### Two PRs add the same file", ""]
    out += [f"- {repo}: {', '.join(f'#{n}' for n in numbers)} add `{names[0]}`" + (f" and {len(names) - 1} more" if names[1:]
                                                                                   else "")
            for repo, numbers, names in same_new_file(every)[:20]]
    broken = [p for p in every if p.failing or p.conflicts or p.base_conflicts]
    out += ["", f"### To repair ({len(broken)})", ""]
    out += [f"- {p.repo} {link(owner, p)}: " + "; ".join(
        ([f"failed: {', '.join(p.failing[:3])[:110]}"] if p.failing else [])
        + ([f"conflicts with `main` in {len(p.conflicts)} files"] if p.conflicts else [])
        + ([f"conflicts with its own base in {len(p.base_conflicts)} files"] if p.base_conflicts else []))
        for p in broken]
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


def write_board(hub: GitHub, repo: str, number: int, generated: str) -> None:
    """Replace only the part between the markers. What people wrote around it is kept, or nothing is written."""
    body = hub.call("GET", f"{repo}/issues/{number}").get("body") or ""
    if body.count(START) != 1 or body.count(END) != 1 or body.index(START) > body.index(END):
        raise EngineError(f"issue #{number} does not hold exactly one generated section; nothing was written")
    new = body[:body.index(START) + len(START)] + "\n" + generated + "\n" + body[body.index(END):]
    if len(new) > 65000:
        raise EngineError(f"the board would be {len(new)} characters, over GitHub's limit; nothing was written")
    hub.call("PATCH", f"{repo}/issues/{number}", {"body": new})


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
    parser.add_argument("--board-repo", default="uniimente-kernel")
    parser.add_argument("--report-md", help="also write the report here")
    args = parser.parse_args(argv)
    hub, locked = GitHub(args.owner, token()), founder_paths((ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8"))
    found, notes = {}, {}
    try:
        with tempfile.TemporaryDirectory() as scratch:
            for repo in args.repos.split(","):
                clone = fetch(f"https://github.com/{args.owner}/{repo}", Path(scratch) / f"{repo}.git")
                found[repo] = audit(hub, repo, clone, locked)
                if args.apply_labels:
                    notes[repo] = write_labels(hub, repo, found[repo][0])
        text = report(args.owner, found, notes)
        if args.report_md:
            Path(args.report_md).write_text(text + "\n", encoding="utf-8")
        if args.board_issue:
            write_board(hub, args.board_repo, args.board_issue, text)
        print(re.split(r"\n### (?!Counts)", text)[0])
        return 0
    except (EngineError, OSError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
