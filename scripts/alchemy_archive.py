#!/usr/bin/env python3
"""Zero-deletion Mechanism Alchemy archival engine.

NEVER trusts stale markdown lists. Queries live git ancestry (`git merge-base --is-ancestor`)
to verify which open PR heads are 100% contained in a target ref, creates annotated
`archive/lineage/<repo>-pr-<NUM>-<shortsha>` tags (treated as permanent under
zero-deletion policy; note ruleset 30362853 does not yet cover refs/tags/archive/lineage/*),
pushes and verifies them on origin, updates docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json,
and (only with --close-prs) closes verified contained PRs with full provenance comments.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json"


PROTECTED_PRS: frozenset[int] = frozenset({182, 196, 582})


def _load_allowlist(path: Path) -> set[int]:
    """Load explicit PR numbers permitted to be closed by --close-prs.

    Accepts either a JSON list of positive ints (or {"allow_close_prs": [...]})
    or a newline-separated integer list ignoring blank lines and '#' comments.
    """
    if not path.is_file():
        raise FileNotFoundError(f"allowlist file not found: {path}")
    text = path.read_text(encoding="utf-8")
    stripped = text.strip()
    if not stripped:
        return set()
    if stripped[0] in "[{":
        data = json.loads(stripped)
        items = data.get("allow_close_prs") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError(f"allowlist file {path} must contain a JSON list of PR numbers")
        out: set[int] = set()
        for item in items:
            if type(item) is not int or item <= 0:
                raise ValueError(f"invalid PR number {item!r} in allowlist file {path}")
            out.add(item)
        return out
    out = set()
    for lineno, raw in enumerate(text.splitlines(), start=1):
        entry = raw.split("#", 1)[0].strip()
        if not entry:
            continue
        if not entry.isascii() or not entry.isdigit() or int(entry) <= 0:
            raise ValueError(f"invalid PR number {entry!r} in allowlist file {path} line {lineno}")
        out.add(int(entry))
    return out


TARGET_BRANCH_FORBIDDEN_CHARS = frozenset("~^:?*[\\ ")


def _validate_target_ref(target_ref: str) -> str:
    """Validate that target_ref uses canonical `origin/<branch>` spelling; return `<branch>`."""
    if not isinstance(target_ref, str) or not target_ref.startswith("origin/"):
        raise ValueError(
            f"target_ref must use 'origin/<branch>' spelling (got {target_ref!r}); refusing stale or ambiguous ref"
        )
    branch = target_ref.removeprefix("origin/")
    if (
        not branch
        or not branch.isascii()
        or any(ord(ch) <= 32 or ord(ch) >= 127 or ch in TARGET_BRANCH_FORBIDDEN_CHARS for ch in branch)
        or branch.startswith(("-", "/", "."))
        or branch.endswith(("/", "."))
        or branch in ("@", "HEAD")
        or ".." in branch
        or "@{" in branch
        or "//" in branch
        or any(not part or part.startswith(".") or part.endswith(".") or part.endswith(".lock") for part in branch.split("/"))
    ):
        raise ValueError(
            f"target_ref must use 'origin/<branch>' spelling with a valid branch name (got {target_ref!r})"
        )
    return branch


def _fetch_target_sha(repo_dir: Path, target_ref: str) -> str:
    """Refresh origin/<branch> from origin and return its verified commit SHA."""
    target_branch = _validate_target_ref(target_ref)
    fetch = _git(
        repo_dir,
        "fetch",
        "--no-tags",
        "origin",
        f"+refs/heads/{target_branch}:refs/remotes/origin/{target_branch}",
        check=False,
    )
    if fetch.returncode != 0:
        raise RuntimeError(
            f"failed to fetch latest {target_ref} from origin "
            f"(exit {fetch.returncode}): {fetch.stderr.strip()}"
        )
    return _git(repo_dir, "rev-parse", "--verify", f"refs/remotes/origin/{target_branch}^{{commit}}").stdout.strip()


def _git(repo_dir: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        text=True,
        capture_output=True,
        check=check,
    )


def _infer_tags(title: str) -> list[str]:
    words = re.findall(r"[a-z0-9]{3,}", title.lower())
    stop = {"the", "and", "for", "with", "that", "from", "into", "not", "this", "are", "was", "has", "its", "one", "two"}
    seen: list[str] = []
    for w in words:
        if w not in stop and w not in seen:
            seen.append(w)
        if len(seen) >= 8:
            break
    return seen


def find_contained_prs(
    repo_dir: Path,
    repo_name: str,
    target_ref: str,
    exclude_prs: set[int],
) -> tuple[list[dict], list[dict]]:
    """Return (contained, not_contained) lists using live git merge-base checks."""
    effective_excludes = set(exclude_prs) | PROTECTED_PRS
    target_sha = _fetch_target_sha(repo_dir, target_ref)
    raw = subprocess.check_output(
        [
            "gh", "api", f"repos/{repo_name}/pulls?state=open&per_page=100",
            "--paginate",
            "--jq",
            ".[] | {number, title, head_sha: .head.sha, head_ref: .head.ref, base_ref: .base.ref}",
        ],
        text=True,
    )
    prs = [json.loads(line) for line in raw.splitlines() if line.strip()]
    contained, not_contained = [], []

    for pr in prs:
        num = int(pr["number"])
        if num in effective_excludes:
            continue
        sha = pr["head_sha"]
        # Ensure object exists locally (fetch pull ref if missing)
        cat = _git(repo_dir, "cat-file", "-e", f"{sha}^{{commit}}", check=False)
        if cat.returncode != 0:
            _git(repo_dir, "fetch", "--no-tags", "origin", f"refs/pull/{num}/head", check=False)
        anc = _git(repo_dir, "merge-base", "--is-ancestor", sha, target_sha, check=False)
        rec = {
            "number": num,
            "title": pr["title"],
            "commit_sha": sha,
            "head_ref": pr["head_ref"],
            "base_ref": pr["base_ref"],
            "target_sha": target_sha,
        }
        if anc.returncode == 0:
            contained.append(rec)
        else:
            not_contained.append(rec)
    contained.sort(key=lambda x: x["number"])
    not_contained.sort(key=lambda x: x["number"])
    return contained, not_contained


def _load_catalog(path: Path) -> dict:
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "schema_version": "1.0",
        "policy": "Zero-deletion Mechanism Alchemy Catalog. Never delete branches, experiments, or negative results.",
        "updated_utc": "",
        "entries": [],
    }


def _save_catalog(path: Path, catalog: dict, now_iso: str) -> None:
    catalog["updated_utc"] = now_iso
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(catalog, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _upsert_catalog_entry(
    catalog: dict,
    *,
    repo: str,
    pr: dict,
    tag: str,
    entry_id: str,
    now_iso: str,
) -> str:
    """Update an existing matching entry (by id or repo+pr_number) or append a new one.

    Preserves existing seed metadata fields (id, title, disposition, carried_by,
    recombination_tags) while updating archival fields (commit_sha, archive_tag, archived_utc).
    """
    num = int(pr["number"])
    sha = pr["commit_sha"]
    entries = catalog.setdefault("entries", [])
    match = None
    for entry in entries:
        if entry.get("id") == entry_id:
            match = entry
            break
        if num > 0 and entry.get("repo") == repo and entry.get("pr_number") == num:
            match = entry
            break

    if match is not None:
        match["commit_sha"] = sha
        match["archive_tag"] = tag
        match["archived_utc"] = now_iso
        if not match.get("title"):
            match["title"] = pr["title"]
        if not match.get("disposition"):
            match["disposition"] = "ALREADY_IN_INTEGRATION_LINE"
        if not match.get("carried_by"):
            match["carried_by"] = pr["target_sha"]
        if not match.get("recombination_tags"):
            match["recombination_tags"] = _infer_tags(pr["title"])
        return str(match["id"])

    entries.append({
        "id": entry_id,
        "repo": repo,
        "pr_number": num,
        "title": pr["title"],
        "commit_sha": sha,
        "archive_tag": tag,
        "disposition": "ALREADY_IN_INTEGRATION_LINE",
        "carried_by": pr["target_sha"],
        "recombination_tags": _infer_tags(pr["title"]),
        "archived_utc": now_iso,
    })
    return entry_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-dir", type=Path, default=ROOT)
    parser.add_argument("--repo", default="dababiyoda/uniimente-kernel")
    parser.add_argument("--target-ref", default="origin/claude/greg-full-machine-completion-whgiee")
    parser.add_argument(
        "--exclude",
        type=int,
        nargs="*",
        default=sorted(PROTECTED_PRS),
        help="Additional PR numbers to exclude (#182, #196, and #582 are always protected via PROTECTED_PRS)",
    )
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--apply-tags", action="store_true")
    parser.add_argument("--close-prs", action="store_true")
    parser.add_argument(
        "--allowlist-file",
        type=Path,
        default=None,
        help="Explicit allowlist of PR numbers permitted to close (REQUIRED when --close-prs is passed)",
    )
    parser.add_argument("--limit", type=int, default=0, help="0 = no limit")
    args = parser.parse_args(argv)

    allow_close_prs: set[int] | None = None
    if args.close_prs:
        if args.allowlist_file is None:
            print(
                "ERROR: --close-prs requires an explicit --allowlist-file; refusing to close any PR.",
                file=sys.stderr,
            )
            return 2
        try:
            allow_close_prs = _load_allowlist(args.allowlist_file)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"ERROR: failed to load --allowlist-file {args.allowlist_file}: {exc}", file=sys.stderr)
            return 2

    try:
        _validate_target_ref(args.target_ref)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    short_repo = args.repo.split("/")[-1]
    effective_excludes = set(args.exclude) | PROTECTED_PRS
    contained, not_contained = find_contained_prs(
        args.repo_dir, args.repo, args.target_ref, effective_excludes
    )
    print(f"Target {args.target_ref}: {len(contained)} PRs 100% git-contained, {len(not_contained)} PRs NOT contained (untouched).")
    if args.limit > 0:
        contained = contained[: args.limit]

    if not args.apply_tags:
        for pr in contained:
            print(f"  [CONTAINED] #{pr['number']} {pr['commit_sha'][:8]} | {pr['title']}")
        return 0

    catalog = _load_catalog(args.catalog)
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    closed_count = 0
    tagged_count = 0

    for pr in contained:
        num = int(pr["number"])
        if num in effective_excludes:
            print(f"REFUSED #{num}: PR is protected/excluded", file=sys.stderr)
            continue
        sha = pr["commit_sha"]
        tag = f"archive/lineage/{short_repo}-pr-{num}-{sha[:8]}"
        entry_id = f"ALC-{short_repo}-PR{num}"

        # Create tag locally if absent. A tag of this name on another commit is a false
        # preservation record, so it stops this PR before anything is pushed or closed.
        chk = _git(args.repo_dir, "rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}", check=False)
        if chk.returncode == 0 and chk.stdout.strip() != sha:
            print(f"REFUSED #{num}: local tag {tag} points at {chk.stdout.strip()[:12]}, not PR head {sha[:12]}",
                  file=sys.stderr)
            continue
        if chk.returncode != 0:
            msg = (
                f"Preserved UNIIMENTE lineage: {args.repo} PR #{num}\n"
                f"Title: {pr['title']}\n"
                f"Disposition: ALREADY_IN_INTEGRATION_LINE\n"
                f"Contained in: {pr['target_sha']}\n"
                f"Archived: {now_iso}"
            )
            _git(args.repo_dir, "tag", "-a", tag, sha, "-m", msg)
            tagged_count += 1

        # Push the tag, then verify the remote tag resolves to the PR head before ANY close
        _git(args.repo_dir, "push", "origin", f"refs/tags/{tag}")
        remote = _git(args.repo_dir, "ls-remote", "--tags", "origin",
                      f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}").stdout.split("\n")
        # An annotated tag lists its own object first and the commit it points at (^{}) last.
        remote_sha = next((line.split()[0] for line in reversed(remote) if line.strip()), "")
        if remote_sha != sha:
            print(f"REFUSED close for #{num}: remote tag {tag} is at {remote_sha[:12] or '<absent>'}, "
                  f"not PR head {sha[:12]}", file=sys.stderr)
            continue

        record_id = _upsert_catalog_entry(
            catalog,
            repo=args.repo,
            pr=pr,
            tag=tag,
            entry_id=entry_id,
            now_iso=now_iso,
        )
        # Persist immediately after each verified tag/upsert so a mid-run error never loses prior records.
        _save_catalog(args.catalog, catalog, now_iso)

        if args.close_prs:
            if allow_close_prs is None or num not in allow_close_prs:
                print(
                    f"REFUSED close for #{num}: PR is not listed in explicit --allowlist-file ({args.allowlist_file})",
                    file=sys.stderr,
                )
                continue
            live_proc = subprocess.run(
                ["gh", "api", f"repos/{args.repo}/pulls/{num}", "--jq", "{state, head_sha: .head.sha}"],
                check=False,
                capture_output=True,
                text=True,
            )
            if live_proc.returncode != 0:
                print(
                    f"REFUSED close for #{num}: failed to re-query live PR state: {live_proc.stderr.strip()}",
                    file=sys.stderr,
                )
                continue
            try:
                live = json.loads(live_proc.stdout)
            except (ValueError, json.JSONDecodeError) as exc:
                print(f"REFUSED close for #{num}: invalid live PR state response ({exc})", file=sys.stderr)
                continue
            if live.get("state") != "open" or live.get("head_sha") != sha:
                print(
                    f"REFUSED close for #{num}: PR state/head changed since listing "
                    f"(state={live.get('state')!r}, head={str(live.get('head_sha') or '')[:12]}, expected={sha[:12]})",
                    file=sys.stderr,
                )
                continue
            try:
                fresh_target_sha = _fetch_target_sha(args.repo_dir, args.target_ref)
            except RuntimeError as exc:
                print(f"REFUSED close for #{num}: target freshness re-check failed ({exc})", file=sys.stderr)
                continue
            if fresh_target_sha != pr["target_sha"]:
                print(
                    f"REFUSED close for #{num}: target {args.target_ref} moved during run "
                    f"(was {pr['target_sha'][:12]}, now {fresh_target_sha[:12]}); re-run archival pass",
                    file=sys.stderr,
                )
                continue
            anc_recheck = _git(args.repo_dir, "merge-base", "--is-ancestor", sha, fresh_target_sha, check=False)
            if anc_recheck.returncode != 0:
                print(
                    f"REFUSED close for #{num}: commit {sha[:12]} is no longer an ancestor of {fresh_target_sha[:12]}",
                    file=sys.stderr,
                )
                continue
            comment = (
                f"**Zero-Deletion Mechanism Alchemy Archive (`{record_id}`)**\n\n"
                f"Verified via live `git merge-base --is-ancestor`: 100% of this PR's commits "
                f"(head `{sha}`) are already ancestors of the integration line (`{pr['target_sha'][:12]}`).\n\n"
                f"- **Archive tag (treated as permanent under zero-deletion policy):** `{tag}` "
                f"(verified on remote; note: ruleset `30362853` does not yet cover `refs/tags/archive/lineage/*`)\n"
                f"- **Branch:** preserved, NOT deleted\n"
                f"- **Catalog record:** `docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json` (`{record_id}`)\n\n"
                f"Closing this PR cleanly to eliminate backlog noise without deleting a single byte of history."
            )
            subprocess.run(
                ["gh", "pr", "comment", str(num), "-R", args.repo, "--body", comment],
                check=True,
                capture_output=True,
                text=True,
            )
            subprocess.run(
                ["gh", "pr", "close", str(num), "-R", args.repo],
                check=True,
                capture_output=True,
                text=True,
            )
            closed_count += 1
            print(f"  [ARCHIVED+CLOSED] #{num} -> {tag}")
        else:
            print(f"  [TAGGED] #{num} -> {tag}")

    print(f"Done: tagged={tagged_count}, closed={closed_count}, catalog_entries={len(catalog['entries'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
