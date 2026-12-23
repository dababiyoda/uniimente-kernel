"""Keep unfinished work when a workspace, session or container disappears.

    python scripts/checkpoint_work.py save            # every worktree of this repository
    python scripts/checkpoint_work.py list
    python scripts/checkpoint_work.py restore <name> <new directory>
    python scripts/checkpoint_work.py push <name> --confirmed     # publishes it: this repository is public

``save`` records each worktree's uncommitted and untracked files as a commit under ``refs/checkpoints/<name>``, on top
of that worktree's HEAD. It changes no file, index or branch. The objects live in the main repository's ``.git``, so
they outlive a deleted worktree or a wiped /tmp (docs/incidents/2026-12-23-shared-tmp-wipe.md). They do not outlive
the machine unless pushed; only ``push`` sends anything anywhere, one named checkpoint at a time.

Left out, and named in the output: files over 5 MB, nested repositories (checkpoint those from inside) and anything
that looks like a secret. If a tracked file now looks like a secret, its last committed version is kept instead.
Ignored files are left out silently. The secret check is a pattern list, not proof: read what you ``push``.

``push`` sends one checkpoint and nothing else: it refuses while the commit underneath is not on the remote, and it
names the files and stops unless you add ``--confirmed``.

Knowledge, not authority: a checkpoint holds files. Grants, approvals, leases and keys live in a body's ledger and
secret broker, never in a checkpoint, so restoring one revives no permission and repeats no action. Restored work is
unreviewed: read it before using it.
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

REFS = "refs/checkpoints/"
LARGE = 5 * 1024 * 1024
SECRET_NAME = re.compile(r"(^|/)([^/]*\.env(\..*)?|\.netrc|\.npmrc|\.pypirc|\.git-credentials|\.htpasswd|kubeconfig|"
                         r"\.(kube|docker|aws|ssh|gnupg)/.*|id_(rsa|ed25519|ecdsa|dsa)|[^/]*(credential|secret|passw|token)"
                         r"s?[^/]*\.(json|ya?ml|toml|ini|cfg|txt|csv)|.*\.(pem|key|p12|pfx|jks|keystore|kdbx|forgotten))$", re.I)
SECRET_TEXT = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{30,}|"
                         rb"\bglpat-[A-Za-z0-9_-]{20,}|\bhf_[A-Za-z0-9]{30,}|\b[sr]k_(live|test)_[A-Za-z0-9]{16,}|"
                         rb"\bsk-(ant-|proj-)?[A-Za-z0-9_-]{24,}|\b(AKIA|ASIA)[0-9A-Z]{16}\b|\bxox[abprs]-[A-Za-z0-9-]{20,}|"
                         rb"\bAIza[0-9A-Za-z_-]{35}|\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.|://[^/\s:@]+:[^/\s:@]{8,}@")


class CheckpointError(RuntimeError):
    pass


def git(cwd, *args, env=None, check=True) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, encoding="utf-8",
                          errors="surrogateescape", env={**os.environ, **(env or {})})
    if check and done.returncode:
        raise CheckpointError(f"git {args[0]}: {done.stderr.strip()}")
    return done.stdout


def worktrees(repo) -> list[Path]:
    found = [Path(line[9:]) for line in git(repo, "worktree", "list", "--porcelain").splitlines()
             if line.startswith("worktree ")]
    return [p for p in found if p.is_dir()]


def name_of(tree: Path) -> str:
    """Readable, valid as a git ref, and never shared by two directories of the same name."""
    plain = re.sub(r"[^A-Za-z0-9_-]+", "-", tree.name).strip("-") or "worktree"
    return f"{plain}-{hashlib.sha256(os.fsencode(tree.resolve())).hexdigest()[:6]}"


def withheld(path: Path, relative: str) -> str | None:
    """Why this file is not kept, or None."""
    if relative.endswith("/") or path.is_dir() and not path.is_symlink():
        return "a nested repository"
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
    changed += [p for p in git(tree, "diff", "--cached", "--no-renames", "--name-only", "-z").split("\0") if p]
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
        base = set(git(tree, "ls-files", "-z", env=env).split("\0"))
        keep = [p for p in keep if p in base or os.path.lexists(tree / p)]       # added, then deleted: nothing to keep
        if not keep:
            return {**report, "files": 0}
        report["files"] = len(keep)
        listing.write_bytes(b"\0".join(os.fsencode(p) for p in keep))
        git(tree, "--literal-pathspecs", "add", "-A", "-f", f"--pathspec-from-file={listing}", "--pathspec-file-nul", env=env)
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
    """Every worktree; one that cannot be saved is reported and does not stop the others."""
    reports = []
    for tree in worktrees(repo):
        try:
            reports.append(save_one(tree, name_of(tree)))
        except (CheckpointError, OSError) as exc:
            reports.append({"name": name_of(tree), "worktree": str(tree), "files": 0, "left_out": {}, "commit": None,
                            "error": str(exc)})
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


def push(repo, name: str, *, confirmed: bool, remote: str = "origin") -> str:
    ref = REFS + name
    commit = git(repo, "rev-parse", "-q", "--verify", ref, check=False).strip()
    if not commit:
        raise CheckpointError(f"no checkpoint named {name}")
    if git(repo, "rev-list", commit, "--not", f"--remotes={remote}").split() != [commit]:
        raise CheckpointError(f"the commits under {name} are not on {remote}; push that branch first, or they would be "
                              "published unread")
    if not confirmed:
        files = git(repo, "diff", "--name-only", f"{commit}^", commit)
        raise CheckpointError(f"nothing sent. This would publish:\n{files}Read them, then add --confirmed")
    branch = f"checkpoint/{name}"
    git(repo, "push", remote, f"+{ref}:refs/heads/{branch}")
    return branch


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--repo", type=Path, default=Path("."))
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("save")
    sub.add_parser("list")
    r = sub.add_parser("restore")
    r.add_argument("name"), r.add_argument("directory", type=Path)
    q = sub.add_parser("push")
    q.add_argument("name"), q.add_argument("--confirmed", action="store_true")
    a = p.parse_args(argv)
    try:
        if a.do == "save":
            reports = save(a.repo)
            for x in reports:
                print(f"{x['name']}: NOT SAVED: {x['error']}" if "error" in x else f"{x['name']}: " + (f"{x['files']} file(s) kept as {x['commit'][:10]}" if x["commit"] else "nothing unfinished"))
                for path, why in x["left_out"].items():
                    print(f"  LEFT OUT {path!r}: {why}")
            return 1 if any("error" in x for x in reports) else 0
        elif a.do == "list":
            print(git(a.repo, "for-each-ref", "--sort=-committerdate", REFS,
                      "--format=%(refname:lstrip=2)  %(objectname:short)  %(committerdate:iso)  %(subject)"), end="")
        elif a.do == "restore":
            print(f"restored {restore(a.repo, a.name, a.directory)[:10]} into {a.directory} as uncommitted changes; unreviewed")
        else:
            print(f"published as branch {push(a.repo, a.name, confirmed=a.confirmed)}")
    except CheckpointError as exc:
        print(f"checkpoint_work: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
