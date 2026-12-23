"""Layer 5 — Portable Capability Organelles: the capability genome.

Doctrine (CAPABILITIES): a capability is a portable organelle, fully
described by its genome — interface, contracts, authority envelope,
acceptance tests, failure modes, recovery path. A capability with an
incomplete genome does not instantiate anywhere. A genome with an
unbounded authority envelope is not a genome; it is a liability.

The genome is data. Organs consume genomes; the kernel validates them.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

KNOWN_CONTRACTS = (
    "capability-grant", "context-packet", "decision", "event", "evidence",
    "opportunity-packet", "outcome", "venture-assessment", "venture-cell-charter",
    "organ-manifest", "wire-opportunity-packet", "wire-venture-assessment",
)
CONSEQUENCE_CLASSES = ("read_only", "internal_write", "external_contact",
                       "financial", "irreversible")

PROCEDURES = ("attach", "detach", "migrate", "rollback")
#: Lifecycle states only a named human may move a genome into: they say it may
#: serve. The vocabulary is `capabilities.implementations.LIFECYCLES` (§4.3).
HUMAN_STATES = ("CANARY", "ACTIVE", "SPECIALIZED", "FALLBACK")


class GenomeError(ValueError):
    """Invalid or incomplete genome. Fails closed; nothing instantiates."""


@dataclass
class AuthorityEnvelope:
    max_consequence_class: str
    budget_ceiling_usd: float
    requires_human: bool = False

    def validate(self) -> list[str]:
        problems = []
        if self.max_consequence_class not in CONSEQUENCE_CLASSES:
            problems.append(f"unknown consequence class {self.max_consequence_class!r}")
        if self.budget_ceiling_usd < 0:
            problems.append("budget ceiling may not be negative")
        if self.max_consequence_class in ("financial", "irreversible") and not self.requires_human:
            problems.append(f"{self.max_consequence_class} capabilities must require a human")
        return problems


@dataclass
class CapabilityGenome:
    name: str
    version: str
    description: str
    interface: dict                       # {"inputs": {...}, "outputs": {...}}
    contracts: list[str]                  # names from KNOWN_CONTRACTS
    authority: AuthorityEnvelope
    acceptance_tests: list[str]
    failure_modes: list[str]
    recovery_path: str
    legal_operator: str = "alfonso_lopez"
    #: {genome name: PEP 440 range}, e.g. {"evidence.pack": ">=1.2,<2"}.
    requires: dict = field(default_factory=dict)
    #: {genome name: PEP 440 range} this genome may not be composed with.
    incompatible_with: dict = field(default_factory=dict)
    #: {"attach" | "detach" | "migrate" | "rollback": how}. Prose for an operator.
    procedures: dict = field(default_factory=dict)

    def validate(self) -> list[str]:
        problems = []
        for f in ("name", "version", "description", "recovery_path", "legal_operator"):
            if not getattr(self, f):
                problems.append(f"missing {f}")
        if self.legal_operator == "UNIIMENTE":
            problems.append("UNIIMENTE is never a legal operator")
        if not self.interface.get("inputs") or not self.interface.get("outputs"):
            problems.append("interface must declare inputs and outputs")
        unknown = [c for c in self.contracts if c not in KNOWN_CONTRACTS]
        if unknown:
            problems.append(f"unknown contracts: {unknown}")
        if not self.acceptance_tests:
            problems.append("genome requires acceptance tests")
        if not self.failure_modes:
            problems.append("genome must declare its failure modes")
        problems.extend(self.authority.validate())
        for label in ("requires", "incompatible_with"):
            for other, spec in getattr(self, label).items():
                if other == self.name:
                    problems.append(f"{label} names the genome itself")
                try:
                    SpecifierSet(spec)
                except (InvalidSpecifier, TypeError, AttributeError):
                    problems.append(f"{label}[{other}] is not a version range: {spec!r}")
        unknown = sorted(set(self.procedures) - set(PROCEDURES))
        if unknown:
            problems.append(f"unknown procedures: {unknown}")
        return problems


class GenomeRegistry:
    """The kernel's genome library. Instantiation is a bounded check, not a build."""

    def __init__(self, ledger=None):
        self.ledger = ledger
        self._genomes: dict[str, CapabilityGenome] = {}
        self._lifecycle: dict[str, str] = {}
        self._benchmarks: dict[str, list[dict]] = {}

    @classmethod
    def resume(cls, ledger) -> "GenomeRegistry":
        """Rebuild from the ledger. Records written before genomes were stored
        whole carry only a key; those are skipped, not guessed at."""
        reg = cls(ledger)
        for record in ledger.by_type("event"):
            p = record.payload
            kind = p.get("type")
            if kind == "capabilities.genome_registered" and "body" in p:
                body = dict(p["body"])
                body["authority"] = AuthorityEnvelope(**body["authority"])
                reg._genomes[p["genome"]] = CapabilityGenome(**body)
                reg._lifecycle[p["genome"]] = "SPECIFIED"
            elif kind == "capabilities.genome_lifecycle":
                reg._lifecycle[p["genome"]] = p["to"]
            elif kind == "capabilities.genome_benchmarked":
                reg._benchmarks.setdefault(p["genome"], []).append(p["result"])
        return reg

    def register(self, genome: CapabilityGenome) -> CapabilityGenome:
        problems = genome.validate()
        if problems:
            raise GenomeError(f"invalid genome: {problems}")
        key = f"{genome.name}@{genome.version}"
        held = self._genomes.get(key)
        if held is not None:
            if asdict(held) != asdict(genome):
                raise GenomeError(f"{key} is registered with different content; "
                                  "a change needs a new version")
            return held
        self._genomes[key] = copy.deepcopy(genome)
        self._lifecycle[key] = "SPECIFIED"
        self._record("genome_registered", key, body=asdict(genome))
        return genome

    def _record(self, kind: str, key: str, **detail) -> None:
        if self.ledger is not None:
            self.ledger.append("event", {"type": f"capabilities.{kind}",
                                         "genome": key, **detail})

    def _key(self, name: str, version: str) -> str:
        key = f"{name}@{version}"
        if key not in self._genomes:
            raise GenomeError(f"no genome {key} registered")
        return key

    def lifecycle(self, name: str, version: str) -> str:
        return self._lifecycle[self._key(name, version)]

    def set_lifecycle(self, name: str, version: str, state: str, *, operator: str,
                      authorized_by: str | None = None) -> None:
        """Move a genome. Into a serving state, or out of quarantine, only on a
        named human's word; `authorized_by` is attributable, not authenticated."""
        from capabilities.implementations import LIFECYCLES

        key = self._key(name, version)
        current = self._lifecycle[key]
        if state not in LIFECYCLES:
            raise GenomeError(f"unknown lifecycle {state!r}")
        if not operator or operator in (name, key):
            raise GenomeError("a genome may not move itself; name an operator")
        if state in HUMAN_STATES or current == "QUARANTINED":
            if not authorized_by or authorized_by in ("UNIIMENTE", name, key):
                raise GenomeError(f"{current} -> {state} needs a named human")
        self._lifecycle[key] = state
        self._record("genome_lifecycle", key, **{"from": current, "to": state},
                     operator=operator, authorized_by=authorized_by)

    def record_benchmark(self, name: str, version: str, *, metric: str,
                         value: float, evidence_ref: str) -> None:
        if not evidence_ref:
            raise GenomeError("a benchmark without evidence is a claim")
        key = self._key(name, version)
        result = {"metric": metric, "value": value, "evidence_ref": evidence_ref}
        self._benchmarks.setdefault(key, []).append(result)
        self._record("genome_benchmarked", key, result=result)

    def benchmarks(self, name: str, version: str) -> list[dict]:
        return copy.deepcopy(self._benchmarks.get(self._key(name, version), []))

    def candidates(self, name: str) -> list[CapabilityGenome]:
        """Non-quarantined versions of `name`, newest first."""
        found = []
        for key, genome in self._genomes.items():
            if genome.name != name or self._lifecycle[key] == "QUARANTINED":
                continue
            try:
                found.append((Version(genome.version), genome))
            except InvalidVersion:
                continue            # still usable by exact name; never by range
        return [g for _, g in sorted(found, key=lambda pair: pair[0], reverse=True)]

    def resolve(self, name: str, spec: str = "") -> list[CapabilityGenome]:
        """`name` and everything it requires, dependencies first.

        Newest version that fits, with backtracking. Resolving composes nothing
        and grants nothing; each genome keeps its own envelope.
        """
        def allowed(genome, chosen):
            for other in chosen.values():
                for a, b in ((genome, other), (other, genome)):
                    bad = a.incompatible_with.get(b.name)
                    if bad is not None and SpecifierSet(bad).contains(b.version, prereleases=True):
                        return False
            return True

        def solve(todo, chosen):
            if not todo:
                return chosen
            (want, rng), rest = todo[0], todo[1:]
            if want in chosen:
                return (solve(rest, chosen)
                        if SpecifierSet(rng).contains(chosen[want].version, prereleases=True)
                        else None)
            for genome in self.candidates(want):
                if (SpecifierSet(rng).contains(genome.version, prereleases=True)
                        and allowed(genome, chosen)):
                    found = solve(rest + list(genome.requires.items()),
                                  {**chosen, want: genome})
                    if found is not None:
                        return found
            return None

        chosen = solve([(name, spec)], {})
        if chosen is None:
            raise GenomeError(f"no compatible set of genomes satisfies {name} {spec}".rstrip())
        ordered: list[CapabilityGenome] = []
        visiting: set[str] = set()

        def visit(node):
            if chosen[node] in ordered:
                return
            if node in visiting:
                raise GenomeError(f"dependency cycle through {node}")
            visiting.add(node)
            for dep in chosen[node].requires:
                visit(dep)
            ordered.append(chosen[node])

        visit(name)
        return ordered

    def get(self, name: str, version: str) -> CapabilityGenome | None:
        return self._genomes.get(f"{name}@{version}")

    def may_instantiate(self, name: str, version: str, *,
                        requested_class: str, requested_budget_usd: float) -> tuple[bool, str]:
        """Bounded-authority check: the request must fit INSIDE the envelope."""
        genome = self.get(name, version)
        if genome is None:
            return False, f"no genome {name}@{version} registered"
        if self._lifecycle[f"{name}@{version}"] == "QUARANTINED":
            return False, f"{name}@{version} is quarantined"
        if requested_class not in CONSEQUENCE_CLASSES:
            return False, f"unknown consequence class {requested_class!r}"
        if CONSEQUENCE_CLASSES.index(requested_class) > \
                CONSEQUENCE_CLASSES.index(genome.authority.max_consequence_class):
            return False, (f"requested {requested_class} exceeds genome envelope "
                           f"{genome.authority.max_consequence_class}")
        if requested_budget_usd > genome.authority.budget_ceiling_usd:
            return False, (f"requested budget ${requested_budget_usd} exceeds ceiling "
                           f"${genome.authority.budget_ceiling_usd}")
        return True, f"{name}@{version} may instantiate at {requested_class} within envelope"
