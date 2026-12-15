"""Capability Discovery Service (Final Build Order 4.10). Discovery never grants access.

A read-only index built from what already declares capabilities — organ
manifests, the implementation router, and the Capability Genome registry — so a
caller can ask "who can do X, under which contract, at what maturity, is it
healthy" without knowing which repository holds it.

Every listing carries ``grants_access: False`` and the authority it would
REQUIRE (from the genome's envelope when one exists). Obtaining that authority
is a separate act through the canonical grant path; nothing here shortcuts it.

Manifest integrity: each organ listing carries the sha256 of the manifest file
it came from. That is integrity, not a signature — signing needs enrolled organ
keys, which is founder enrollment and outside this package (SR-INTENT-3).
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field

import yaml

from capabilities.implementation_router import SELECTABLE, CapabilityRouter


@dataclass(frozen=True)
class Listing:
    capability: str
    provider: str
    kind: str                       # organ | implementation | genome
    lifecycle: str | None
    contracts_in: tuple[str, ...] = ()
    contracts_out: tuple[str, ...] = ()
    evidence: str | None = None
    healthy: bool | None = None
    selectable: bool = False
    required_authority: dict = field(default_factory=dict)
    integrity: str | None = None
    grants_access: bool = False


class CapabilityDiscovery:
    def __init__(self) -> None:
        self._listings: list[Listing] = []

    def index_manifests(self, directory: str) -> int:
        n = 0
        for f in sorted(os.listdir(directory)):
            if not f.endswith(".manifest.yaml"):
                continue
            raw = open(os.path.join(directory, f), "rb").read()
            m = yaml.safe_load(raw)
            for c in m.get("capabilities", []):
                self._listings.append(Listing(
                    capability=c["capability_id"], provider=m["organ_id"], kind="organ",
                    lifecycle=c.get("lifecycle"),
                    contracts_in=tuple(c.get("consumes") or ()),
                    contracts_out=tuple(c.get("produces") or ()),
                    selectable=c.get("lifecycle") in SELECTABLE,
                    integrity=hashlib.sha256(raw).hexdigest()))
                n += 1
        return n

    def index_router(self, router: CapabilityRouter) -> int:
        n = 0
        for cap, impls in router.describe()["capabilities"].items():
            for i in impls:
                self._listings.append(Listing(
                    capability=cap, provider=i["implementation"], kind="implementation",
                    lifecycle=i["lifecycle"], evidence=i["evidence"], healthy=i["healthy"],
                    selectable=i["lifecycle"] in SELECTABLE and i["healthy"]))
                n += 1
        return n

    def index_genomes(self, registry) -> int:
        n = 0
        for genome in getattr(registry, "_genomes", {}).values():
            a = genome.authority
            self._listings.append(Listing(
                capability=genome.name, provider=f"genome:{genome.name}@{genome.version}",
                kind="genome", lifecycle=None, contracts_in=tuple(genome.contracts),
                required_authority={k: getattr(a, k) for k in vars(a)}))
            n += 1
        return n

    def find(self, capability: str | None = None, *, contract: str | None = None,
             selectable_only: bool = False) -> list[Listing]:
        out = []
        for listing in self._listings:
            if capability and listing.capability != capability:
                continue
            if contract and contract not in listing.contracts_in + listing.contracts_out:
                continue
            if selectable_only and not listing.selectable:
                continue
            out.append(listing)
        return out

    def producers_and_consumers(self, contract: str) -> dict:
        return {"producers": sorted({l.provider for l in self._listings
                                     if contract in l.contracts_out}),
                "consumers": sorted({l.provider for l in self._listings
                                     if contract in l.contracts_in}),
                "grants_access": False}
