"""Versioned institutional objects (Final Build Order 4.5), on git — not a new VCS.

Every major institutional object (constitution, policy, authority matrix,
Capability Genome, workflow, contract amendment, ...) becomes a chain of git
commits under ``refs/uniimente/objects/<kind>/<name>`` in a dedicated bare
store. Commodity-first: git already gives content addressing, ancestry, diffs
and integrity checking (``git fsck``); this module only fixes the shape of a
version and the rules.

Rules:
* the past is never overwritten: ``commit`` refuses unless the caller names
  the current head it is building on (compare-and-swap via ``update-ref``);
* every version carries a reason, an author, evidence references and an
  explicit rollback target (the version it supersedes);
* ``rollback`` creates a NEW version whose content equals the target — the
  history of having been somewhere else is preserved;
* the store is separate from the code repository, so versioning objects never
  rewrites or pollutes code history.
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass

TRAILER = "UNIIMENTE-Version: "


class VersioningError(RuntimeError):
    pass


@dataclass(frozen=True)
class Version:
    sha: str
    kind: str
    name: str
    reason: str
    author: str
    evidence: tuple[str, ...]
    rollback_target: str | None
    parent: str | None


class ObjectStore:
    def __init__(self, path: str) -> None:
        self.path = path
        if not os.path.isdir(os.path.join(path, "objects")):
            os.makedirs(path, exist_ok=True)
            self._git("init", "--bare", "-q", ".")

    def _git(self, *args: str, input: str | None = None, env: dict | None = None) -> str:
        proc = subprocess.run(["git", "-C", self.path, *args], input=input, text=True,
                              capture_output=True, env={**os.environ, **(env or {})})
        if proc.returncode:
            raise VersioningError(f"git {' '.join(args[:2])}: {proc.stderr.strip()}")
        return proc.stdout.strip()

    @staticmethod
    def _ref(kind: str, name: str) -> str:
        for part in (kind, name):
            if not part or "/" in part or part.startswith(".") or " " in part:
                raise VersioningError(f"invalid object identifier {part!r}")
        return f"refs/uniimente/objects/{kind}/{name}"

    def head(self, kind: str, name: str) -> str | None:
        try:
            return self._git("rev-parse", "--verify", "-q", self._ref(kind, name))
        except VersioningError:
            return None

    def commit(self, kind: str, name: str, content: str, *, reason: str, author: str,
               evidence: tuple[str, ...] = (), expected_head: str | None) -> str:
        if not reason.strip():
            raise VersioningError("a version needs a reason")
        ref = self._ref(kind, name)
        current = self.head(kind, name)
        if current != expected_head:
            raise VersioningError(f"stale head: expected {expected_head}, store has {current}")
        blob = self._git("hash-object", "-w", "--stdin", input=content)
        tree = self._git("mktree", input=f"100644 blob {blob}\tobject\n")
        meta = {"kind": kind, "name": name, "reason": reason, "author": author,
                "evidence": list(evidence), "rollback_target": current}
        message = f"{kind}/{name}: {reason}\n\n{TRAILER}{json.dumps(meta, sort_keys=True)}\n"
        args = ["commit-tree", tree, "-m", message] + (["-p", current] if current else [])
        ident = {"GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "versioning@uniimente.internal",
                 "GIT_COMMITTER_NAME": "uniimente.versioning",
                 "GIT_COMMITTER_EMAIL": "versioning@uniimente.internal"}
        sha = self._git(*args, env=ident)
        # compare-and-swap: refuses if someone else moved the head meanwhile
        self._git("update-ref", ref, sha, current or "0" * 40)
        return sha

    def read(self, sha: str) -> str:
        return self._git("cat-file", "blob", f"{sha}:object")

    def describe(self, sha: str) -> Version:
        body = self._git("log", "-1", "--format=%B", sha)
        meta = json.loads(body.split(TRAILER, 1)[1].strip())
        parent = self._git("log", "-1", "--format=%P", sha) or None
        return Version(sha, meta["kind"], meta["name"], meta["reason"], meta["author"],
                       tuple(meta["evidence"]), meta["rollback_target"], parent)

    def history(self, kind: str, name: str) -> list[Version]:
        head = self.head(kind, name)
        if head is None:
            return []
        return [self.describe(s) for s in self._git("rev-list", head).splitlines()]

    def diff(self, a: str, b: str) -> str:
        return self._git("diff", a, b, "--", "object")

    def rollback(self, kind: str, name: str, to: str, *, reason: str, author: str) -> str:
        if to not in {v.sha for v in self.history(kind, name)}:
            raise VersioningError("rollback target is not an ancestor of this object")
        return self.commit(kind, name, self.read(to), reason=f"rollback to {to[:12]}: {reason}",
                           author=author, evidence=(to,), expected_head=self.head(kind, name))

    def verify(self) -> bool:
        self._git("fsck", "--strict", "--no-dangling")
        return True
