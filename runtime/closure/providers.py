"""Candidate providers. Provider-neutral by design (P4).

The founder's Effect Compiler ladder puts generation late and says it competes
rather than presides. So the episode does not care where a candidate came from;
it asks a provider for N candidates against the PUBLIC spec, records lineage,
and lets the frozen evaluator decide. Two providers ship:

* ``RecombinationProvider`` — composes programs at run time from a fixed grammar
  of mechanism choices. It is a BASELINE, and its lineage says honestly why it
  cannot carry a closure: its primitives were authored in the same session as
  the held-out set, by an author who knew the reference implementation. The
  correct program is in its space because its author put the parts there. That
  is the contract's disqualifier, "selection among prewritten candidates",
  whatever the timestamps say.
* ``DirectoryProvider`` — loads candidate sources dropped into a directory by
  something that did NOT see the evaluator: a commissioned coding agent, a local
  model, another session given only ``spec.py``. This is the slot where genuine
  generation plugs in (Effect Compiler rung 8). Its lineage records whatever the
  dropper declares, and the adjudicator trusts only what it can check.
"""
from __future__ import annotations

import hashlib
import itertools
import os
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Protocol

from runtime.closure import spec


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class Candidate:
    candidate_id: str
    source: str
    provider_id: str
    generated_at: str
    lineage: dict = field(default_factory=dict)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.source.encode()).hexdigest()

    def describe(self) -> dict:
        return {"candidate_id": self.candidate_id, "provider_id": self.provider_id,
                "generated_at": self.generated_at, "sha256": self.sha256,
                "lineage": self.lineage}


class CandidateProvider(Protocol):
    provider_id: str

    def generate(self, n: int) -> list[Candidate]:  # pragma: no cover - protocol
        ...


# --- recombination baseline ---------------------------------------------------

_TRAVERSALS = ("producer_major", "contract_index", "consumer_major")
_GATES = (True, False)


def _render(traversal: str, schema_gate: bool, self_gate: bool, dedup: bool) -> str:
    gate = []
    if schema_gate:
        gate.append("c in schema_set")
    if self_gate:
        gate.append("p_id != q_id")
    cond = " and ".join(gate) or "True"
    acc_init = "set()" if dedup else "[]"
    add = "out.add((p_id, c, q_id))" if dedup else "out.append([p_id, c, q_id])"
    body = {
        "producer_major": f"""
    for p in organs:
        p_id = p["organ_id"]
        for c in p["produces"]:
            for q in organs:
                q_id = q["organ_id"]
                if c in q["consumes"] and {cond}:
                    {add}""",
        "contract_index": f"""
    producers, consumers = {{}}, {{}}
    for o in organs:
        for c in o["produces"]:
            producers.setdefault(c, []).append(o["organ_id"])
        for c in o["consumes"]:
            consumers.setdefault(c, []).append(o["organ_id"])
    for c, ps in producers.items():
        for p_id in ps:
            for q_id in consumers.get(c, []):
                if {cond}:
                    {add}""",
        "consumer_major": f"""
    for q in organs:
        q_id = q["organ_id"]
        for c in q["consumes"]:
            for p in organs:
                p_id = p["organ_id"]
                if c in p["produces"] and {cond}:
                    {add}""",
    }[traversal]
    return (f"def resolve_edges(organs, schemas):\n"
            f"    schema_set = set(schemas)\n"
            f"    out = {acc_init}{body}\n"
            f"    return [list(e) for e in out]\n")


@dataclass
class RecombinationProvider:
    seed: int = 7
    provider_id: str = "recombination.fixed_grammar.v1"

    def generate(self, n: int) -> list[Candidate]:
        space = list(itertools.product(_TRAVERSALS, _GATES, _GATES, _GATES))
        picks = random.Random(self.seed).sample(space, min(n, len(space)))
        at = _now()
        out = []
        for traversal, schema_gate, self_gate, dedup in picks:
            cid = (f"rc-{traversal}-s{int(schema_gate)}-x{int(self_gate)}-d{int(dedup)}")
            out.append(Candidate(
                candidate_id=cid, source=_render(traversal, schema_gate, self_gate, dedup),
                provider_id=self.provider_id, generated_at=at,
                lineage={
                    "mechanism_choices": {"traversal": traversal, "schema_gate": schema_gate,
                                          "self_edge_gate": self_gate, "dedup": dedup},
                    "grammar_space": len(space),
                    "public_spec_only": True,
                    "authored_with_knowledge_of_reference": True,
                    "why_this_cannot_carry_a_closure": (
                        "the primitive grammar was written in the same session as the "
                        "held-out set by an author who knew the reference linker, so the "
                        "correct program is reachable because its parts were supplied"),
                }))
        return out


# --- external generation slot ------------------------------------------------

@dataclass
class DirectoryProvider:
    """Candidates written elsewhere, by something given only ``spec.py``."""

    directory: str
    declared_author: str = "undeclared"
    provider_id: str = "directory.external.v1"

    def generate(self, n: int) -> list[Candidate]:
        names = sorted(f for f in os.listdir(self.directory) if f.endswith(".py"))[:n]
        at = _now()
        return [Candidate(
            candidate_id=f"ext-{os.path.splitext(f)[0]}",
            source=open(os.path.join(self.directory, f), encoding="utf-8").read(),
            provider_id=self.provider_id, generated_at=at,
            lineage={"declared_author": self.declared_author, "public_spec_only": "declared",
                     # Only an explicit attestation counts. "unknown" is not
                     # evidence of blindness, and condition 3 must not pass on it.
                     "authored_with_knowledge_of_reference":
                         False if os.environ.get("UNIIMENTE_CANDIDATE_BLIND") == "1" else "unknown",
                     "attestation": "declared by the dropper; not verifiable by the kernel"})
            for f in names]


def public_spec_text() -> str:
    """Exactly what a provider is given."""
    return f"{spec.BEHAVIOR}\n{spec.SIGNATURE}\n\n{spec.CONTRACT}"
