"""Route live work through a candidate — executed inside the chamber, every time.

This is the ``TopologyProvider`` a qualified candidate becomes once attached.
When the seam materialises a route through it, the candidate's source runs in
the same isolated chamber the evaluator used: uid 65534, read-only root, no
network. A replacement that only ever ran inside the evaluator would satisfy
the evaluator and nothing else; condition 7 asks that the RUNTIME routes work
through it, so the runtime calls it in the chamber on the live organism.
"""
from __future__ import annotations

from dataclasses import dataclass

from linker.linker import CONTRACTS_DIR, Edge, known_contracts
from linker.manifest import ORGANS_DIR, load_all
from runtime.closure.providers import Candidate
from runtime.evaluator.protected_eval import run_in_chamber
from runtime.seam.topology import EdgeResolutionUnavailable


def organism_input(organs_dir: str = ORGANS_DIR, contracts_dir: str = CONTRACTS_DIR) -> dict:
    """The live organism, reduced to exactly the public spec's input shape."""
    return {
        "organs": [{"organ_id": m.organ_id, "produces": list(m.produces),
                    "consumes": list(m.consumes)} for m in load_all(organs_dir)],
        "schemas": sorted(known_contracts(contracts_dir)),
    }


@dataclass
class ChamberedCandidateTopology:
    candidate: Candidate
    organs_dir: str = ORGANS_DIR
    contracts_dir: str = CONTRACTS_DIR

    @property
    def provider_id(self) -> str:
        return f"chambered:{self.candidate.candidate_id}"

    def resolve_edges(self) -> list[Edge]:
        payload = organism_input(self.organs_dir, self.contracts_dir)
        out = run_in_chamber(self.candidate.source, [payload])
        if "build_error" in out or not out["results"][0].get("ok"):
            raise EdgeResolutionUnavailable(
                f"candidate {self.candidate.candidate_id} failed in the chamber: "
                f"{out.get('build_error') or out['results'][0].get('error')}")
        schemas = known_contracts(self.contracts_dir)
        return [Edge(producer=p, consumer=q, contract=c, schema_path=schemas.get(c, ""))
                for p, c, q in {tuple(e) for e in out["results"][0]["edges"]}]
