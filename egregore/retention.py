"""Asymmetry Retention (target H): every verified success leaves a durable asset.

After a mission outcome is recorded, extract what worked, which durable
assets were created, which capability became reusable (registered as a
Capability Genome under its own bounded envelope), which new options exist,
and which other goals became cheaper because a capability they were
missing now exists. Goals do not learn from claims: retention is anchored to
a ledger outcome reference.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import string
from typing import Any, Callable, Mapping, Sequence

from capabilities.genome import AuthorityEnvelope, CapabilityGenome, GenomeRegistry

from .contract_check import validate_record
from .contracts import canonical_copy, digest, require_text
from .goals import CONSEQUENCE_CLASSES, GoalRegistry, iso, parse_time

# ``template``: a procedure retention can run itself (pure rendering, nothing evaluated).
# ``registered``: a reference to an implementation the host already holds in its one capability registry (a GREG
# body: Genesis-formed code, an acquired binary or package), retained with its envelope and the qualification it
# passed. Retention never runs it and never registers it: the host's acceptor re-checks it on every read and the
# host's own execution path (on a GREG body, MissionEngine -> AuthorityOffice -> ConsequenceGate) runs it.
IMPLEMENTATION_KINDS = ("template", "registered")
REGISTERED_FIELDS = ("capability_id", "manifest_digest", "implementation_digest", "qualification_ref")
MAX_TEMPLATE_CHARS = 20000
MAX_ACCEPTANCE_CASES = 50


class RetentionError(ValueError):
    """A retained capability that cannot be executed: none retained, or its acceptance cases fail."""


def _template_fields(template: str) -> list[str]:
    """Plain ``{name}`` fields only: no attribute, index, conversion or format spec (nothing to evaluate)."""
    fields = []
    for _, name, spec, conversion in string.Formatter().parse(template):
        if name is None:
            continue
        if not name.isidentifier() or spec or conversion:
            raise RetentionError(f"template field {name!r} must be a plain name")
        fields.append(name)
    return fields


def validate_implementation(implementation: Mapping[str, Any], interface: Mapping[str, Any]) -> dict[str, Any]:
    """The executable procedure a reusable capability carries, checked against its genome interface.

    ``template``: the procedure that worked, as text with ``{input}`` fields drawn only from the interface's
    declared inputs, producing the interface's one declared output. Rendering evaluates no code and reaches
    nothing outside its inputs. ``acceptance_cases`` are inputs with the exact expected output."""
    if not isinstance(implementation, Mapping) or implementation.get("kind") not in IMPLEMENTATION_KINDS:
        raise RetentionError(f"implementation kind must be one of {IMPLEMENTATION_KINDS}")
    if implementation["kind"] == "registered":
        if set(implementation) != {"kind", *REGISTERED_FIELDS} \
                or not all(isinstance(implementation[f], str) and implementation[f] for f in REGISTERED_FIELDS):
            raise RetentionError(f"a registered implementation names exactly {REGISTERED_FIELDS} as text")
        return canonical_copy(dict(implementation))
    template = implementation.get("template")
    if not isinstance(template, str) or not template or len(template) > MAX_TEMPLATE_CHARS:
        raise RetentionError("implementation template must be non-empty text")
    inputs, outputs = dict(interface.get("inputs") or {}), dict(interface.get("outputs") or {})
    if len(outputs) != 1:
        raise RetentionError("a template implementation produces exactly one declared output")
    unknown = sorted(set(_template_fields(template)) - set(inputs))
    if unknown:
        raise RetentionError(f"template fields not in the interface inputs: {unknown}")
    cases = implementation.get("acceptance_cases")
    if not isinstance(cases, list) or not cases or len(cases) > MAX_ACCEPTANCE_CASES:
        raise RetentionError("an implementation needs 1 to 50 acceptance cases")
    for case in cases:
        if not isinstance(case, Mapping) or not isinstance(case.get("inputs"), Mapping) \
                or not isinstance(case.get("expected"), Mapping) or set(case["expected"]) != set(outputs):
            raise RetentionError("each acceptance case needs inputs and the exact expected output")
    return canonical_copy({"kind": "template", "template": template,
                           "acceptance_cases": [{"inputs": dict(c["inputs"]), "expected": dict(c["expected"])}
                                                for c in cases]})


def render(implementation: Mapping[str, Any], interface: Mapping[str, Any], inputs: Mapping[str, Any]) -> dict:
    """Run the retained procedure on ``inputs``: every template field must be supplied as text or a number."""
    fields = _template_fields(implementation["template"])
    missing = sorted(f for f in set(fields) if f not in inputs)
    if missing:
        raise RetentionError(f"inputs missing for the retained procedure: {missing}")
    values = {}
    for f in fields:
        value = inputs[f]
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise RetentionError(f"input {f!r} must be text or a number")
        values[f] = value
    (output,) = tuple(interface["outputs"])
    return {output: implementation["template"].format_map(values)}


def run_acceptance(implementation: Mapping[str, Any], interface: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Execute every acceptance case; a case passes only on the exact expected output."""
    results = []
    for index, case in enumerate(implementation["acceptance_cases"]):
        try:
            produced = render(implementation, interface, case["inputs"])
            passed, detail = produced == case["expected"], None if produced == case["expected"] else "output differs"
        except RetentionError as exc:
            passed, detail = False, str(exc)[:200]
        results.append({"case": index, "passed": passed, **({"detail": detail} if detail else {})})
    return results


ASSET_KINDS = ("knowledge", "evidence", "software", "automation", "relationship", "reputation", "distribution",
               "data", "permission", "capability", "contract", "cash", "ownership", "infrastructure",
               "intellectual_property", "institutional_memory", "optionality")


@dataclass(frozen=True)
class DurableAsset:
    kind: str
    name: str
    description: str
    evidence_refs: tuple[str, ...]
    capability: dict[str, Any] | None = None   # CapabilityGenome fields when reusable
    implementation: dict[str, Any] | None = None   # the executable procedure of a reusable capability

    @classmethod
    def build(cls, *, kind: str, name: str, description: str, evidence_refs: Sequence[str] = (),
              capability: Mapping[str, Any] | None = None,
              implementation: Mapping[str, Any] | None = None) -> "DurableAsset":
        if kind not in ASSET_KINDS:
            raise ValueError(f"unknown asset kind {kind!r}")
        if implementation is not None:
            if not capability:
                raise ValueError("an implementation belongs to a reusable capability")
            implementation = validate_implementation(implementation, capability.get("interface") or {})
        return cls(kind=kind, name=require_text("name", name), description=require_text("description", description),
                   evidence_refs=tuple(require_text("evidence_refs[]", r) for r in evidence_refs),
                   capability=canonical_copy(dict(capability)) if capability else None,
                   implementation=implementation)

    def to_dict(self) -> dict[str, Any]:
        out = {"kind": self.kind, "name": self.name, "description": self.description,
               "evidence_refs": list(self.evidence_refs), "capability": canonical_copy(self.capability)}
        if self.implementation is not None:
            out["implementation"] = canonical_copy(self.implementation)
        return out


@dataclass(frozen=True)
class RetentionRecord:
    retention_id: str
    goal_id: str
    outcome_ref: str
    what_worked: tuple[str, ...]
    assets: tuple[dict[str, Any], ...]
    capabilities_registered: tuple[str, ...]
    goals_made_cheaper: tuple[str, ...]
    new_options: tuple[str, ...]
    retained_at: str

    def to_dict(self) -> dict[str, Any]:
        return {"retention_id": self.retention_id, "goal_id": self.goal_id, "outcome_ref": self.outcome_ref,
                "what_worked": list(self.what_worked), "assets": [canonical_copy(a) for a in self.assets],
                "capabilities_registered": list(self.capabilities_registered),
                "goals_made_cheaper": list(self.goals_made_cheaper), "new_options": list(self.new_options),
                "retained_at": self.retained_at}


class AsymmetryRetention:
    ASSET_RECORD = "egregore.asset_retained"

    INTERVENTION_RECORD = "egregore.intervention"   # written by the loop; read here to bind outcomes to goals

    def __init__(self, *, ledger: Any, registry: GoalRegistry, genomes: GenomeRegistry,
                 source: str = "spiffe://uniimente.internal/egregore/goal-gravity"):
        self.ledger = ledger
        self.registry = registry
        self.genomes = genomes
        self.source = require_text("source", source)
        self._implementations: dict[str, dict[str, Any]] = {}   # key -> accepted procedure, folded from the ledger
        self._outcome_binder: Callable[[str, str], Mapping[str, Any] | None] | None = None
        self._acceptor: Callable[[CapabilityGenome, Mapping[str, Any]], list[dict[str, Any]]] | None = None
        self._hydrate_genomes()

    def bind_host(self, *, outcome_binder: Callable[[str, str], Mapping[str, Any] | None],
                  acceptor: Callable[[CapabilityGenome, Mapping[str, Any]], list[dict[str, Any]]]) -> None:
        """A host that executes goals' work itself (a GREG body: the loop runs in body mode, with no executor).

        ``outcome_binder(goal_id, outcome_ref)`` returns the host's verified outcome when it belongs to work this
        goal authorized, else None; ``acceptor(genome, implementation)`` re-checks a ``registered`` implementation
        against the host's registry and its recorded qualification, as acceptance results. Neither grants anything:
        the binder only answers whether an outcome is this goal's, and the acceptor only whether an implementation
        is still the one that was qualified. The retained records are folded again under the host's checks."""
        self._outcome_binder, self._acceptor = outcome_binder, acceptor
        self._implementations = {}
        self._hydrate_genomes()

    @property
    def execution_authority(self) -> str:
        return "none"

    def _hydrate_genomes(self) -> None:
        """Capabilities retained on the ledger survive a restart: re-register them into the genome registry."""
        for record in self.ledger.by_type(self.ASSET_RECORD):
            for asset in record.payload.get("retention", {}).get("assets", []):
                cap = asset.get("capability")
                if not cap:
                    continue
                cap = dict(cap)
                try:
                    genome = CapabilityGenome(authority=AuthorityEnvelope(**cap.pop("authority")), **cap)
                except TypeError:
                    continue   # a malformed historical record is evidence, not a registration
                replay = getattr(self.genomes, "_genomes", None)   # a host registry is its own: never replayed into
                if replay is not None and self.genomes.get(genome.name, genome.version) is None \
                        and not genome.validate():
                    replay[f"{genome.name}@{genome.version}"] = genome   # replay, no new ledger event
                self._accept(genome, asset.get("implementation"))

    def _accept(self, genome: CapabilityGenome, implementation: Mapping[str, Any] | None) -> list[dict[str, Any]]:
        """Re-run the acceptance cases; only a procedure that passes them all becomes executable.

        Run again on every hydration, so an edited ledger record or a changed renderer is never executed on
        the strength of an old pass."""
        if not implementation:
            return []
        try:
            procedure = validate_implementation(implementation, genome.interface)
        except RetentionError as exc:
            return [{"case": None, "passed": False, "detail": str(exc)[:200]}]
        results = self._acceptance(genome, procedure)
        if results and all(r["passed"] for r in results):
            self._implementations[f"{genome.name}@{genome.version}"] = {
                "kind": procedure["kind"], "genome": genome,
                "procedure": procedure, "interface": canonical_copy(genome.interface),
                "authority": genome.authority.max_consequence_class, "acceptance": results,
                "procedure_digest": digest(procedure)}
        return results

    def _acceptance(self, genome: CapabilityGenome, procedure: Mapping[str, Any]) -> list[dict[str, Any]]:
        if procedure["kind"] == "template":
            return run_acceptance(procedure, genome.interface)
        if self._acceptor is None:
            return [{"case": None, "passed": False, "detail": "a registered implementation is accepted only by the "
                                                             "host that holds it; no host is bound"}]
        return [dict(r) for r in self._acceptor(genome, procedure)]

    def accepted(self, capability_key: str) -> dict[str, Any] | None:
        """The retained, acceptance-passing procedure for ``name@version``, or None (a registry row is not one)."""
        found = self._implementations.get(capability_key)
        if found is None:
            return None
        if found["kind"] == "registered":
            # The host's registry can change after hydration (quarantine, detach, a changed source): asked again now.
            now = self._acceptance(found["genome"], found["procedure"])
            if not (now and all(r["passed"] for r in now)):
                return None
            found = {**found, "acceptance": now}
        return canonical_copy({k: v for k, v in found.items() if k != "genome"})

    def executor(self, capability_key: str) -> Callable[[Any], dict]:
        """The retained capability as a Gate executor, for the caller to hand to one turn.

        It renders the accepted procedure from the proposal's payload and reports the move's expected outcome
        only when the output carries the declared field; the claim stays the executor's own
        (``internally_observed``). With no accepted procedure for ``capability_key`` it refuses at dispatch,
        so a registry row alone executes nothing. Retention holds no gate, grant or executor of its own."""
        def run(proposal: Any) -> dict:
            found = self._implementations.get(capability_key)
            if found is None:
                raise RetentionError(f"no accepted retained implementation for {capability_key}")
            if found["kind"] != "template":
                raise RetentionError(f"{capability_key} is held by the host's registry; only the host's own "
                                     "execution path runs it")
            if CONSEQUENCE_CLASSES.index(proposal.consequence_class) > CONSEQUENCE_CLASSES.index(found["authority"]):
                raise RetentionError(f"{capability_key} is retained under {found['authority']}; "
                                     f"the move asks {proposal.consequence_class}")
            produced = render(found["procedure"], found["interface"], proposal.payload)
            (field,) = tuple(found["interface"]["outputs"])
            ok = isinstance(produced.get(field), str) and bool(produced[field].strip())
            return {"observed_outcome": proposal.expected_outcome if ok else f"{field} empty",
                    "result_class": "positive" if ok else "negative", "validation_status": "internally_observed",
                    "output": produced, "retained_capability": capability_key,
                    "procedure_digest": found["procedure_digest"]}
        return run

    def _outcome(self, outcome_ref: str) -> dict[str, Any] | None:
        for record in self.ledger.by_type("outcome"):
            if record.hash == outcome_ref or record.payload.get("outcome_id") == outcome_ref:
                return canonical_copy(record.payload)
        return None

    def _outcome_bound_to_goal(self, goal_id: str, outcome: Mapping[str, Any]) -> bool:
        """The outcome must belong to a move this goal executed (loop intervention record carrying the action id)."""
        action_ref = outcome.get("action_ref")
        for record in self.ledger.by_type(self.INTERVENTION_RECORD):
            p = record.payload
            if p.get("goal_id") == goal_id and p.get("evidence_state") in ("executed", "externally_verified") \
                    and p.get("detail", {}).get("action_id") == action_ref:
                return True
        return False

    def retain(self, *, goal_id: str, outcome_ref: str, what_worked: Sequence[str], assets: Sequence[DurableAsset],
               new_options: Sequence[str] = (), now: datetime | str) -> RetentionRecord:
        spec = self.registry.get(goal_id)
        outcome_ref = require_text("outcome_ref", outcome_ref)
        if self._outcome_binder is not None:
            # A host that executes the goal's work (body mode) binds the outcome itself: its verified outcome of
            # work this goal authorized, or nothing.
            if self._outcome_binder(goal_id, outcome_ref) is None:
                raise ValueError("the outcome is not a verified outcome of work this goal authorized on its host")
        else:
            outcome = self._outcome(outcome_ref)
            if outcome is None:
                raise ValueError("retention requires a ledgered outcome; a claim is not an outcome")
            if not self._outcome_bound_to_goal(goal_id, outcome):
                raise ValueError("the outcome is not bound to a move this goal executed through the Gate")
        retained_at = iso(parse_time(now))
        ceiling = CONSEQUENCE_CLASSES.index(spec.authority["max_consequence_class"])
        registered: list[str] = []
        for asset in assets:
            if not isinstance(asset, DurableAsset):
                raise ValueError("assets must be DurableAsset instances")
            if asset.capability:
                cap = dict(asset.capability)
                envelope = AuthorityEnvelope(**cap.pop("authority"))
                if CONSEQUENCE_CLASSES.index(envelope.max_consequence_class) > ceiling:
                    raise ValueError(f"capability envelope {envelope.max_consequence_class} exceeds the goal's authority "
                                     f"ceiling {spec.authority['max_consequence_class']}; retention never inflates authority")
                genome = CapabilityGenome(authority=envelope, **cap)
                key = f"{genome.name}@{genome.version}"
                if asset.implementation is not None:
                    results = self._acceptance(genome, validate_implementation(asset.implementation,
                                                                               genome.interface))
                    if not results or not all(r["passed"] for r in results):
                        raise ValueError(f"{key}: the retained implementation fails its acceptance cases {results}; "
                                         f"retention never registers a capability that does not pass them")
                if self.genomes.get(genome.name, genome.version) is None:
                    self.genomes.register(genome)
                self._accept(genome, asset.implementation)
                registered.append(key)
        cheaper: list[str] = []
        for other in self.registry.goals():
            state = self.registry.state(other)
            if state.status in ("revoked", "completed", "superseded"):
                continue
            missing = list(state.missing_capabilities)
            resolved = [c for c in missing if c in registered]
            if resolved:
                remaining = [c for c in missing if c not in registered]
                self.registry.transition(other, reason=f"capability retained from goal {goal_id[:19]}: {', '.join(resolved)}",
                                         now=now, missing_capabilities=remaining)
                cheaper.append(other)
                self._resolve_deficits(other, resolved, retained_at=retained_at, resolved_by=f"retention:{goal_id[:19]}")
        record = RetentionRecord(
            retention_id=digest({"kind": "egregore-retention", "goal_id": goal_id, "outcome_ref": outcome_ref}),
            goal_id=goal_id, outcome_ref=outcome_ref, what_worked=tuple(require_text("what_worked[]", w) for w in what_worked),
            assets=tuple(a.to_dict() for a in assets), capabilities_registered=tuple(registered),
            goals_made_cheaper=tuple(cheaper), new_options=tuple(new_options), retained_at=retained_at)
        self.ledger.append(self.ASSET_RECORD, {"source": self.source, "retention": record.to_dict(),
                                               "disposition": "durable_asset_recorded"})
        return record

    def _resolve_deficits(self, goal_id: str, capabilities: Sequence[str], *, retained_at: str, resolved_by: str) -> None:
        """Close open capability deficits whose missing capabilities are now registered; the goal resumes."""
        from .interventions import InterventionClassifier
        open_ids: set[str] = set()
        resolved_ids: set[str] = set()
        records = self.ledger.by_type(InterventionClassifier.DEFICIT_RECORD)
        for r in records:
            d = r.payload.get("deficit")
            if not d:
                continue
            if d["disposition"] == "resolved_resume_original_goal":
                resolved_ids.add(d["deficit_id"])
            elif d["goal_id"] == goal_id:
                open_ids.add(d["deficit_id"])
        for r in records:
            d = r.payload.get("deficit")
            if not d or d["deficit_id"] not in open_ids or d["deficit_id"] in resolved_ids:
                continue
            if not set(d["missing_capabilities"]) <= set(capabilities):
                continue
            closed = {**d, "lifecycle": "TESTED", "disposition": "resolved_resume_original_goal",
                      "resolved_at": retained_at, "resolved_by": resolved_by}
            validate_record(closed, "capability-deficit")
            self.ledger.append(InterventionClassifier.DEFICIT_RECORD, {
                "source": self.source, "deficit": closed, "goal_id": goal_id,
                "missing_capabilities": closed["missing_capabilities"], "founder_intent": closed["founder_intent"],
                "disposition": closed["disposition"]})
            resolved_ids.add(d["deficit_id"])

    def compounding_report(self) -> dict[str, Any]:
        by_kind: dict[str, int] = {}
        capabilities: set[str] = set()
        cheaper: set[str] = set()
        retentions = 0
        for record in self.ledger.by_type(self.ASSET_RECORD):
            retentions += 1
            r = record.payload["retention"]
            for asset in r["assets"]:
                by_kind[asset["kind"]] = by_kind.get(asset["kind"], 0) + 1
            capabilities.update(r["capabilities_registered"])
            cheaper.update(r["goals_made_cheaper"])
        return {"retentions": retentions, "assets_by_kind": by_kind, "capabilities_registered": sorted(capabilities),
                "goals_made_cheaper": sorted(cheaper)}
