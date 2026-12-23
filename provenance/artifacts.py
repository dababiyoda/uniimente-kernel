"""Versioned institutional artifacts (FBO §4.5).

Bytes live in the content store; lineage lives in the ledger. A version is
never overwritten: a rollback is a new version whose content is an old one.
Publishing records what changed. It does not adopt the change: constitutional
artifacts are still governed by `governance/integrity`.
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass

__all__ = ["ArtifactHistory", "ArtifactVersion"]

EVENT = "artifact.version_recorded"


@dataclass(frozen=True)
class ArtifactVersion:
    artifact: str
    version: int
    content: str                    # content address
    parent: str | None              # content address of the version before it
    author: str
    reason: str
    evidence_refs: tuple[str, ...]
    rollback_of: int | None = None


class ArtifactHistory:
    def __init__(self, ledger, store):
        self.ledger, self.store = ledger, store

    def versions(self, artifact: str) -> list[ArtifactVersion]:
        out = []
        for record in self.ledger.by_type("event"):
            p = record.payload
            if p.get("type") == EVENT and p["artifact"] == artifact:
                fields = {k: v for k, v in p.items() if k != "type"}
                fields["evidence_refs"] = tuple(fields["evidence_refs"])
                out.append(ArtifactVersion(**fields))
        return out

    def record(self, artifact: str, data: bytes, *, author: str, reason: str,
               evidence_refs: tuple[str, ...] = (), expected_parent: str | None = None,
               _rollback_of: int | None = None) -> ArtifactVersion:
        """`expected_parent` is the version the author edited. If someone else
        recorded one since, this is refused rather than silently winning."""
        if not (artifact and author and reason):
            raise ValueError("a version needs an artifact name, an author and a reason")
        history = self.versions(artifact)
        parent = history[-1].content if history else None
        if expected_parent != parent:
            raise ValueError(f"{artifact} is at {parent}, not {expected_parent}")
        version = ArtifactVersion(artifact, len(history) + 1, self.store.put(data), parent,
                                  author, reason, tuple(evidence_refs), _rollback_of)
        self.ledger.append("event", {"type": EVENT, **version.__dict__,
                                     "evidence_refs": list(version.evidence_refs)})
        return version

    def rollback(self, artifact: str, to_version: int, *, author: str,
                 reason: str) -> ArtifactVersion:
        history = self.versions(artifact)
        if not 1 <= to_version <= len(history):
            raise ValueError(f"{artifact} has no version {to_version}")
        return self.record(artifact, self.store.get(history[to_version - 1].content),
                           author=author, reason=reason,
                           expected_parent=history[-1].content, _rollback_of=to_version)

    def diff(self, artifact: str, a: int, b: int) -> str:
        history = self.versions(artifact)
        old, new = (self.store.get(history[n - 1].content).decode("utf-8", "replace")
                    .splitlines() for n in (a, b))
        return "\n".join(difflib.unified_diff(old, new, f"{artifact}@{a}",
                                              f"{artifact}@{b}", lineterm=""))
