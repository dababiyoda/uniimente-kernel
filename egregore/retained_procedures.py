"""Retained procedures: the executable half of Asymmetry Retention (acceptance J.G5).

``egregore/retention.py`` registers a reusable capability's genome when a goal's verified success is retained.
A registry row alone executes nothing. This module adds what makes the retained capability runnable for a later
goal: the procedure that worked, retained only after its acceptance cases actually run and pass, re-accepted on
every hydration, and handed to one turn as a Gate executor.

It lives beside ``retention.py`` and not inside it because ``retention.py`` is one of the modules the frozen
Cortex evaluation hashes (``cortex/evaluation/run.py`` FROZEN_SUPPORT); changing it would break that freeze.
``ProceduralRetention`` extends ``AsymmetryRetention`` without changing it: the same ledger record type, the same
genome registration, the same goal and deficit folding. A ``RetainedAsset`` is a ``DurableAsset`` that also
carries its procedure, so the retained ledger record carries it in the asset's ``implementation`` field.

A loop built by ``egregore/gravity.py`` holds a plain ``AsymmetryRetention``; ``attach(loop)`` replaces it with a
``ProceduralRetention`` over the same ledger, registry and genomes. Retention holds no gate, grant or executor of
its own and never inflates authority.
"""
from __future__ import annotations

from dataclasses import dataclass
import string
from typing import Any, Callable, Mapping, Sequence

from capabilities.genome import AuthorityEnvelope, CapabilityGenome

from .contracts import canonical_copy, digest
from .goals import CONSEQUENCE_CLASSES
from .retention import AsymmetryRetention, DurableAsset

IMPLEMENTATION_KINDS = ("template",)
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


@dataclass(frozen=True)
class RetainedAsset(DurableAsset):
    """A ``DurableAsset`` that also carries the executable procedure of its reusable capability."""

    implementation: dict[str, Any] | None = None

    @classmethod
    def build(cls, *, kind: str, name: str, description: str, evidence_refs: Sequence[str] = (),
              capability: Mapping[str, Any] | None = None,
              implementation: Mapping[str, Any] | None = None) -> "RetainedAsset":
        base = DurableAsset.build(kind=kind, name=name, description=description, evidence_refs=evidence_refs,
                                  capability=capability)
        if implementation is not None:
            if not capability:
                raise ValueError("an implementation belongs to a reusable capability")
            implementation = validate_implementation(implementation, capability.get("interface") or {})
        return cls(kind=base.kind, name=base.name, description=base.description, evidence_refs=base.evidence_refs,
                   capability=base.capability, implementation=implementation)

    def to_dict(self) -> dict[str, Any]:
        out = super().to_dict()
        if self.implementation is not None:
            out["implementation"] = canonical_copy(self.implementation)
        return out


def _genome(cap: Mapping[str, Any]) -> CapabilityGenome:
    cap = dict(cap)
    return CapabilityGenome(authority=AuthorityEnvelope(**cap.pop("authority")), **cap)


class ProceduralRetention(AsymmetryRetention):
    """``AsymmetryRetention`` plus the retained, acceptance-passing procedures, folded from the same ledger."""

    def __init__(self, *, ledger: Any, registry: Any, genomes: Any,
                 source: str = "spiffe://uniimente.internal/egregore/goal-gravity"):
        self._implementations: dict[str, dict[str, Any]] = {}   # key -> accepted procedure, folded from the ledger
        super().__init__(ledger=ledger, registry=registry, genomes=genomes, source=source)

    def _hydrate_genomes(self) -> None:
        super()._hydrate_genomes()
        for record in self.ledger.by_type(self.ASSET_RECORD):
            for asset in record.payload.get("retention", {}).get("assets", []):
                if not asset.get("capability") or not asset.get("implementation"):
                    continue
                try:
                    genome = _genome(asset["capability"])
                except TypeError:
                    continue   # a malformed historical record is evidence, not a registration
                self._accept(genome, asset["implementation"])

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
        results = run_acceptance(procedure, genome.interface)
        if results and all(r["passed"] for r in results):
            self._implementations[f"{genome.name}@{genome.version}"] = {
                "procedure": procedure, "interface": canonical_copy(genome.interface),
                "authority": genome.authority.max_consequence_class, "acceptance": results,
                "procedure_digest": digest(procedure)}
        return results

    def accepted(self, capability_key: str) -> dict[str, Any] | None:
        """The retained, acceptance-passing procedure for ``name@version``, or None (a registry row is not one)."""
        found = self._implementations.get(capability_key)
        return canonical_copy(found) if found else None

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

    def _check_implementations(self, assets: Sequence[DurableAsset]) -> list[tuple[CapabilityGenome, dict]]:
        """Every carried procedure must pass its acceptance cases before anything is registered or recorded."""
        checked = []
        for asset in assets:
            implementation = getattr(asset, "implementation", None)
            if implementation is None or not asset.capability:
                continue
            genome = _genome(asset.capability)
            key = f"{genome.name}@{genome.version}"
            results = run_acceptance(validate_implementation(implementation, genome.interface), genome.interface)
            if not results or not all(r["passed"] for r in results):
                raise ValueError(f"{key}: the retained implementation fails its acceptance cases {results}; "
                                 f"retention never registers a capability that does not pass them")
            checked.append((genome, implementation))
        return checked

    def retain(self, *, goal_id: str, outcome_ref: str, what_worked: Sequence[str], assets: Sequence[DurableAsset],
               new_options: Sequence[str] = (), now: Any) -> Any:
        checked = self._check_implementations(assets)
        record = super().retain(goal_id=goal_id, outcome_ref=outcome_ref, what_worked=what_worked, assets=assets,
                                new_options=new_options, now=now)
        for genome, implementation in checked:
            self._accept(genome, implementation)
        return record


def attach(loop: Any) -> ProceduralRetention | None:
    """Give a Goal Gravity loop retained procedures: its retention becomes a ``ProceduralRetention`` over the same
    ledger, registry and genomes (a loop without genomes retains no capability and is left as it is)."""
    current = loop.retention
    if current is None or isinstance(current, ProceduralRetention):
        return current
    loop.retention = ProceduralRetention(ledger=current.ledger, registry=current.registry, genomes=current.genomes,
                                         source=current.source)
    return loop.retention
