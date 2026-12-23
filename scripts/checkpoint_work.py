"""Keep unfinished work when a workspace, session or container disappears.

    python scripts/checkpoint_work.py save            # every worktree of this repository
    python scripts/checkpoint_work.py list
    python scripts/checkpoint_work.py restore <name> <new directory>
    python scripts/checkpoint_work.py push <name>     # publishes it: this repository is public

``save`` records each worktree's uncommitted and untracked files as a commit under ``refs/checkpoints/<name>``, on top
of that worktree's HEAD. It changes no file, index or branch. The objects live in the main repository's ``.git``, so
they outlive a deleted worktree or a wiped /tmp (docs/incidents/2026-12-23-shared-tmp-wipe.md). They do not outlive
the machine unless pushed; only ``push`` sends anything anywhere, one named checkpoint at a time.

Left out, and named in the output: ignored files, files over 5 MB, and anything that looks like a secret. If a file
that is already tracked now looks like a secret, its last committed version is kept instead.

Knowledge, not authority: a checkpoint holds files. Grants, approvals, leases and keys live in a body's ledger and
secret broker, never in a checkpoint, so restoring one revives no permission and repeats no action. Restored work is
unreviewed: read it before using it.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

REFS = "refs/checkpoints/"
LARGE = 5 * 1024 * 1024
SECRET_NAME = re.compile(r"(^|/)(\.env(\..*)?|\.netrc|\.npmrc|\.pypirc|id_(rsa|ed25519|ecdsa|dsa)|credentials(\.json)?|"
                         r"secrets?\.(json|ya?ml|toml|env)|.*\.(pem|key|p12|pfx|jks|keystore))$", re.I)
SECRET_TEXT = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|"
                         rb"\bsk-(ant-|proj-)?[A-Za-z0-9_-]{24,}|\bAKIA[0-9A-Z]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{20,}|"
                         rb"\bAIza[0-9A-Za-z_-]{35}")


class CheckpointError(RuntimeError):
    pass


def git(cwd, *args, env=None, check=True) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    if check and done.returncode:
        raise CheckpointError(f"git {args[0]}: {done.stderr.strip()}")
    return done.stdout


def worktrees(repo) -> list[Path]:
    found = [Path(line[9:]) for line in git(repo, "worktree", "list", "--porcelain").splitlines()
             if line.startswith("worktree ")]
    return [p for p in found if p.is_dir()]


def name_of(tree: Path) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", tree.name).strip("-.") or "worktree"


def withheld(path: Path, relative: str) -> str | None:
    """Why this file is not kept, or None."""
    if SECRET_NAME.search(relative):
        return "looks like a secret (name)"
    if path.is_symlink() or not path.is_file():
        return None
    if path.stat().st_size > LARGE:
        return "over 5 MB"
    return "looks like a secret (content)" if SECRET_TEXT.search(path.read_bytes()) else None


def save_one(tree: Path, name: str) -> dict:
    head = git(tree, "rev-parse", "HEAD").strip()
    changed = [p for p in git(tree, "ls-files", "-z", "--modified", "--deleted", "--others", "--exclude-standard").split("\0") if p]
    changed += [p for p in git(tree, "diff", "--cached", "--name-only", "-z").split("\0") if p]
    left_out = {}
    for relative in dict.fromkeys(changed):
        if reason := withheld(tree / relative, relative):
            left_out[relative] = reason
    keep = [p for p in dict.fromkeys(changed) if p not in left_out]
    report = {"name": name, "worktree": str(tree), "head": head, "files": len(keep), "left_out": left_out, "commit": None}
    if not keep:
        return report
    with tempfile.TemporaryDirectory() as scratch:
        env = {"GIT_INDEX_FILE": str(Path(scratch) / "index")}        # the worktree's own index is never touched
        git(tree, "read-tree", "HEAD", env=env)
        listing = Path(scratch) / "paths"
        listing.write_bytes(b"\0".join(p.encode() for p in keep))
        git(tree, "--literal-pathspecs", "add", "-A", f"--pathspec-from-file={listing}", "--pathspec-file-nul", env=env)
        contents = git(tree, "write-tree", env=env).strip()
    ref = REFS + name
    last = git(tree, "rev-parse", "-q", "--verify", ref, check=False).strip()
    if last and git(tree, "rev-parse", f"{last}^{{tree}}", f"{last}^").split() == [contents, head]:
        return {**report, "commit": last}
    who = {f"GIT_{role}_{k}": v for role in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "checkpoint"), ("EMAIL", "checkpoint@localhost"))}
    commit = git(tree, "commit-tree", "--no-gpg-sign", "-p", head, "-m",
                 f"checkpoint of {name}: {len(keep)} unfinished file(s), unreviewed", contents, env=who).strip()
    git(tree, "update-ref", "--create-reflog", ref, commit)           # earlier checkpoints stay in the ref's log
    return {**report, "commit": commit}


def save(repo) -> list[dict]:
    reports, used = [], {}
    for tree in worktrees(repo):
        name = name_of(tree)
        used[name] = used.get(name, 0) + 1
        reports.append(save_one(tree, name if used[name] == 1 else f"{name}-{used[name]}"))
    return reports


def restore(repo, name: str, target: Path) -> str:
    commit = git(repo, "rev-parse", "-q", "--verify", REFS + name, check=False).strip()
    if not commit:
        raise CheckpointError(f"no checkpoint named {name}")
    if target.exists():
        raise CheckpointError(f"{target} exists; restore into a new directory so nothing is overwritten")
    git(repo, "worktree", "add", "-q", "--detach", str(target), f"{commit}^")
    git(target, "restore", f"--source={commit}", "--worktree", ".")   # back as uncommitted changes, as it was
    return commit


def push(repo, name: str, remote: str = "origin") -> str:
    branch = f"checkpoint/{name}"
    git(repo, "push", remote, f"+{REFS}{name}:refs/heads/{branch}")
    return branch


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--repo", type=Path, default=Path("."))
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("save")
    sub.add_parser("list")
    r = sub.add_parser("restore")
    r.add_argument("name"), r.add_argument("directory", type=Path)
    sub.add_parser("push").add_argument("name")
    a = p.parse_args(argv)
    try:
        if a.do == "save":
            for x in save(a.repo):
                print(f"{x['name']}: " + (f"{x['files']} file(s) kept as {x['commit'][:10]}" if x["commit"] else "nothing unfinished"))
                for path, why in x["left_out"].items():
                    print(f"  LEFT OUT {path}: {why}")
        elif a.do == "list":
            print(git(a.repo, "for-each-ref", "--sort=-committerdate", REFS,
                      "--format=%(refname:lstrip=2)  %(objectname:short)  %(committerdate:iso)  %(subject)"), end="")
        elif a.do == "restore":
            print(f"restored {restore(a.repo, a.name, a.directory)[:10]} into {a.directory} as uncommitted changes; unreviewed")
        else:
            print(f"published as branch {push(a.repo, a.name)}")
    except CheckpointError as exc:
        print(f"checkpoint_work: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
