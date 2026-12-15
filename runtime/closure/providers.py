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


# --- local open-weights model (founder ruling 2026-12-15) ----------------------

#: What the system message may say. Only the attempt counter varies; it carries
#: no mechanism hint. The adjudicator re-renders this and compares.
LOCAL_SYSTEM_TEMPLATE = (
    "You write one Python function from a specification. Return a JSON object with "
    "exactly one field, \"source\", whose value is the complete Python source of the "
    "function, named exactly as in the signature. Standard library only. No docstring, "
    "no comments, no explanation. Attempt {k} of {n}."
)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class LocalModelProvider:
    """Candidates written by a local open-weights model shown ONLY the public spec.

    The kernel starts the inference server itself on a loopback port from a
    weights file it hashes itself, so the binding "these published weights
    produced these candidates" is established by the kernel rather than
    declared by whoever ran the model. The user prompt is exactly
    :func:`public_spec_text`; the system prompt is :data:`LOCAL_SYSTEM_TEMPLATE`.
    Both are recorded verbatim so the adjudicator can recompute and compare.
    Inference goes through main's ``egregore.local_model.LocalModelClient``
    (loopback-only, no hosted fallback) -- reused, not reimplemented.
    """

    weights_path: str
    server_python: str
    alias: str = "qwen3.5-4b-q4_k_m"
    provider_id: str = "local_model.open_weights.v1"

    def generate(self, n: int) -> list[Candidate]:
        import json
        import socket
        import subprocess
        import time
        import urllib.request

        from egregore.local_model import LocalModelClient, LocalModelConfig

        weights_sha = _sha256_file(self.weights_path)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen(
            [self.server_python, "-m", "llama_cpp.server", "--model", self.weights_path,
             "--model_alias", self.alias, "--host", "127.0.0.1", "--port", str(port),
             "--n_ctx", "4096"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f"http://127.0.0.1:{port}/v1"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            served = None
            for _ in range(600):
                if server.poll() is not None:
                    raise RuntimeError(f"local inference server exited rc={server.returncode}")
                try:
                    served = [m["id"] for m in json.loads(
                        opener.open(base + "/models", timeout=2).read())["data"]]
                    break
                except OSError:
                    time.sleep(0.5)
            if served is None:
                raise RuntimeError("local inference server never became ready")
            client = LocalModelClient(LocalModelConfig(base_url=base, model=self.alias,
                                                       timeout_seconds=300, max_tokens=512))
            user = public_spec_text()
            out, seen = [], set()
            for k in range(1, n + 1):
                system = LOCAL_SYSTEM_TEMPLATE.format(k=k, n=n)
                started = _now()
                reply = client.complete(system, user)
                try:
                    source = json.loads(reply)["source"]
                except (ValueError, KeyError, TypeError):
                    source = ""                  # preserved and judged; it will not qualify
                if not isinstance(source, str):
                    source = ""
                digest = hashlib.sha256(source.encode()).hexdigest()
                cid = f"lm-{k:02d}-{digest[:8]}"
                out.append(Candidate(
                    candidate_id=cid, source=source, provider_id=self.provider_id,
                    generated_at=started,
                    lineage={
                        "provider_kind": "local_open_weights",
                        "declared_author": f"local model {self.alias}",
                        "model_alias": self.alias, "served_models": served,
                        "weights_file": os.path.basename(self.weights_path),
                        "weights_sha256": weights_sha,
                        "system_prompt": system, "user_prompt": user,
                        "user_prompt_sha256": hashlib.sha256(user.encode()).hexdigest(),
                        "sampling": {"temperature": 0.2, "max_tokens": 512,
                                     "response_format": "json_object"},
                        "raw_reply_sha256": hashlib.sha256(reply.encode()).hexdigest(),
                        "duplicate_of_earlier_attempt": digest in seen,
                        "public_spec_only": True,
                        "authored_with_knowledge_of_reference": False,
                        "blindness_basis": (
                            "kernel-verifiable: the only task input was the public spec "
                            "(recorded and recomputed). Not verifiable: whether the model's "
                            "pretraining corpus contained this repository."),
                    }))
                seen.add(digest)
            return out
        finally:
            server.terminate()
            try:
                server.wait(timeout=30)
            except subprocess.TimeoutExpired:
                server.kill()
