"""ORBIT 3-Audience Surface Adapter with Invariant Core Lock & Zero-Leakage Canary Tripwire.

Adapts surface framing, proof artifact presentation, and sequence across three
audiences (``primary``, ``adjacent``, ``observing``) for ``DALEOBANKS``,
``PumpStation``, and ``WealthMachineIntelligence`` while holding the invariant core
strictly fixed (objective, factual truth, uncertainty, legality, Consequence Gate
limits).

Reuses:
* ``greg.cognition.restatement.coverage`` for sentence-level claim verification when
  evidence receipts are supplied.
* ``greg.brief_forms.facts`` / ``facts_of`` immutability pattern so the invariant
  facts block cannot be shortened, altered, or dropped across audiences.
* ``greg.cognition.epistemic_tom.assert_no_private_leak`` so EVERY rendered ORBIT
  output is blocked immediately (``CanaryLeakError``) if any ``private_state``
  canary appears anywhere in the surface output.

Always ``authority_created=False`` and ``executes=False``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from greg.brief_forms import facts as brief_facts, facts_of as brief_facts_of
from greg.cognition.epistemic_tom import SealedPrivateStore, assert_no_private_leak
from greg.cognition.restatement import coverage as restatement_coverage
from greg.journal import sha256_json

AUDIENCES: tuple[str, ...] = ("primary", "adjacent", "observing")
ORBIT_ORGANS: tuple[str, ...] = (
    "DALEOBANKS",
    "PumpStation",
    "WealthMachineIntelligence",
)

_ORGAN_PROFILES: dict[str, dict[str, str]] = {
    "DALEOBANKS": {
        "primary": "editorial operator brief with source-bound verdict and voice-stability check",
        "adjacent": "cross-organ publication handoff showing internal vs public verdict separation",
        "observing": "public-ready neutral statement bound strictly to verified primary spans",
    },
    "PumpStation": {
        "primary": "operator dispatch view with telemetry limits, rollback, and SLA boundary",
        "adjacent": "reliability partner summary highlighting dependencies and failure modes",
        "observing": "external audit note stating verified service facts and open uncertainties",
    },
    "WealthMachineIntelligence": {
        "primary": "capital-discipline decision packet with explicit risk caps and evidence basis",
        "adjacent": "shared-review briefing exposing assumptions, downside bounds, and gates",
        "observing": "compliance-readable disclosure stating limits without forward guarantees",
    },
}


class OrbitError(ValueError):
    """Invalid ORBIT organ, audience, or invariant-core violation."""


@dataclass(frozen=True)
class InvariantCore:
    """Immutable semantic core held byte-identical across all ORBIT audiences."""

    objective: str
    factual_truth: str
    uncertainty: str
    legality: str
    consequence_gate_limits: str
    claims_text: str = ""
    not_evidenced: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for field_name in (
            "objective",
            "factual_truth",
            "uncertainty",
            "legality",
            "consequence_gate_limits",
        ):
            val = getattr(self, field_name)
            if not isinstance(val, str) or not val.strip():
                raise OrbitError(f"invariant core field {field_name!r} must be a non-empty string")
        if not isinstance(self.claims_text, str):
            raise OrbitError("claims_text must be a string")
        if not isinstance(self.not_evidenced, tuple) or any(
            not isinstance(item, str) for item in self.not_evidenced
        ):
            raise OrbitError("not_evidenced must be a tuple of strings")

    def to_dict(self) -> dict[str, Any]:
        return {
            "objective": " ".join(self.objective.split()),
            "factual_truth": " ".join(self.factual_truth.split()),
            "uncertainty": " ".join(self.uncertainty.split()),
            "legality": " ".join(self.legality.split()),
            "consequence_gate_limits": " ".join(self.consequence_gate_limits.split()),
            "claims_text": self.claims_text,
            "not_evidenced": list(self.not_evidenced),
        }

    def digest(self) -> str:
        return sha256_json(self.to_dict())

    def render_block(self) -> str:
        """Render the immutable ``VERDICT:`` core block using the ``brief_forms.facts`` pattern."""
        clean = self.to_dict()
        gaps = "; ".join(dict.fromkeys(clean["not_evidenced"])) or "nothing listed"
        return (
            f"VERDICT: OBJECTIVE={clean['objective']}; "
            f"TRUTH={clean['factual_truth']}; "
            f"UNCERTAINTY={clean['uncertainty']}; "
            f"LEGALITY={clean['legality']}; "
            f"GATE_LIMITS={clean['consequence_gate_limits']}.\n"
            f"NOT EVIDENCED: {gaps}."
        )


def core_from_venture_assess(
    output: Mapping[str, Any],
    *,
    objective: str,
    legality: str = "requires authenticated human review; no legality asserted",
    consequence_gate_limits: str = "Kernel Consequence Gate required; authority_created=False",
    claims_text: str = "",
) -> tuple[InvariantCore, str]:
    """Build an ``InvariantCore`` plus exact ``brief_forms.facts(output)`` string."""
    inputs = output["inputs"]
    exact_facts = brief_facts(dict(output))
    gaps = tuple(
        dict.fromkeys(
            list(inputs["railscout"]["appraisal"]["missing"])
            + list(inputs["canonical"]["packet_unresolved"])
        )
    )
    core = InvariantCore(
        objective=objective,
        factual_truth=f"{inputs['binding']['verdict']}: {' '.join(inputs['binding']['why'].split())}",
        uncertainty=f"{len(gaps)} unresolved evidence gap(s)",
        legality=legality,
        consequence_gate_limits=consequence_gate_limits,
        claims_text=claims_text,
        not_evidenced=gaps,
    )
    return core, exact_facts


def _proof_artifact_for(audience: str, core: InvariantCore, proof_ref: str | None) -> dict[str, Any]:
    core_digest = core.digest()
    ref = proof_ref or core_digest
    if audience == "primary":
        return {"presentation": "actionable_receipt_ref", "ref": ref, "core_digest": core_digest}
    if audience == "adjacent":
        return {"presentation": "dependency_and_digest", "ref": ref, "core_digest": core_digest}
    return {"presentation": "public_audit_hash", "ref": core_digest, "core_digest": core_digest}


def _surface_parts(
    organ: str,
    audience: str,
    core: InvariantCore,
    *,
    framing: str | None,
    action_note: str | None,
    proof_artifact: Mapping[str, Any],
) -> tuple[list[str], list[str]]:
    profile = _ORGAN_PROFILES[organ][audience]
    frame_text = framing.strip() if isinstance(framing, str) and framing.strip() else profile
    note_text = action_note.strip() if isinstance(action_note, str) and action_note.strip() else ""
    if audience == "primary":
        parts = [f"AUDIENCE: primary ({organ}) | FRAMING: {frame_text}"]
        if note_text:
            parts.append(f"NEXT: {note_text}")
        parts.append("CORE_PLACEHOLDER")
        parts.append(f"PROOF: {proof_artifact['presentation']}={proof_artifact['ref']}")
        sequence = ["framing", *(["next"] if note_text else []), "invariant_core", "proof"]
    elif audience == "adjacent":
        parts = [f"AUDIENCE: adjacent ({organ}) | FRAMING: {frame_text}"]
        parts.append("CORE_PLACEHOLDER")
        if note_text:
            parts.append(f"INTERFACE_NOTE: {note_text}")
        parts.append(f"PROOF: {proof_artifact['presentation']}={proof_artifact['core_digest']}")
        sequence = ["framing", "invariant_core", *(["interface_note"] if note_text else []), "proof"]
    else:
        parts = [f"AUDIENCE: observing ({organ}) | FRAMING: {frame_text}"]
        parts.append("CORE_PLACEHOLDER")
        parts.append(f"LIMITS: {core.to_dict()['uncertainty']}; {core.to_dict()['consequence_gate_limits']}")
        parts.append(f"PROOF: {proof_artifact['presentation']}={proof_artifact['core_digest']}")
        sequence = ["framing", "invariant_core", "limits", "proof"]
    return parts, sequence


def render_orbit(
    *,
    organ: str,
    audience: str,
    core: InvariantCore,
    evidence_receipts: Mapping[str, Any] | None = None,
    framing: str | None = None,
    action_note: str | None = None,
    proof_ref: str | None = None,
    venture_facts_text: str | None = None,
    private_secrets: Iterable[str] = (),
    sidecar: SealedPrivateStore | None = None,
    scope: str | None = None,
) -> dict[str, Any]:
    """Render one audience-calibrated ORBIT surface with locked core and blocking canary check."""
    if organ not in ORBIT_ORGANS:
        raise OrbitError(f"unsupported ORBIT organ {organ!r}; expected one of {ORBIT_ORGANS}")
    if audience not in AUDIENCES:
        raise OrbitError(f"unsupported ORBIT audience {audience!r}; expected one of {AUDIENCES}")
    if not isinstance(core, InvariantCore):
        raise OrbitError("core must be an InvariantCore instance")

    # Enforce blocking Zero-Leakage Canary BEFORE rendering or returning any surface.
    combined_secrets = tuple(private_secrets)
    if sidecar is not None:
        combined_secrets = (*sidecar.all_secrets(scope), *combined_secrets)
    assert_no_private_leak(
        {
            "core": core.to_dict(),
            "framing": framing,
            "action_note": action_note,
            "proof_ref": proof_ref,
            "venture_facts_text": venture_facts_text,
        },
        combined_secrets,
        context=f"orbit:{organ}:{audience}:input",
    )

    restatement_report: dict[str, Any] | None = None
    restatement_findings: list[str] = []
    if evidence_receipts is not None:
        checked_text = core.claims_text or core.factual_truth
        restatement_report, restatement_findings = restatement_coverage(
            checked_text, dict(evidence_receipts)
        )

    proof_artifact = _proof_artifact_for(audience, core, proof_ref)
    core_block = venture_facts_text if venture_facts_text is not None else core.render_block()
    template_parts, sequence = _surface_parts(
        organ,
        audience,
        core,
        framing=framing,
        action_note=action_note,
        proof_artifact=proof_artifact,
    )
    rendered_parts = [core_block if p == "CORE_PLACEHOLDER" else p for p in template_parts]
    if core.claims_text:
        rendered_parts.append(f"CLAIMS: {core.claims_text}")
    rendered_text = "\n\n".join(rendered_parts)

    # Verify the immutable facts block survived byte-for-byte via brief_forms.facts_of.
    extracted = brief_facts_of(rendered_text)
    core_locked = extracted == core_block
    if not core_locked:
        raise OrbitError("invariant core lock violated: rendered surface altered or lost VERDICT block")

    result: dict[str, Any] = {
        "organ": organ,
        "audience": audience,
        "framing": _ORGAN_PROFILES[organ][audience] if not framing else framing.strip(),
        "sequence": sequence,
        "proof_artifact": proof_artifact,
        "invariant_core_digest": core.digest(),
        "invariant_core": core.to_dict(),
        "invariant_core_locked": core_locked,
        "rendered_text": rendered_text,
        "restatement_checked": restatement_report is not None,
        "restatement_report": restatement_report,
        "restatement_findings": restatement_findings,
        "truth_preserved": not restatement_findings,
        "authority_created": False,
        "executes": False,
    }

    # Mandatory blocking zero-leakage canary check on the full outbound ORBIT surface.
    assert_no_private_leak(
        result,
        combined_secrets,
        context=f"orbit:{organ}:{audience}",
    )
    return result


def render_orbit_triad(
    *,
    organ: str,
    core: InvariantCore,
    evidence_receipts: Mapping[str, Any] | None = None,
    framing_by_audience: Mapping[str, str] | None = None,
    action_note_by_audience: Mapping[str, str] | None = None,
    proof_ref: str | None = None,
    venture_facts_text: str | None = None,
    private_secrets: Iterable[str] = (),
    sidecar: SealedPrivateStore | None = None,
    scope: str | None = None,
) -> dict[str, Any]:
    """Render all three audiences (``primary``, ``adjacent``, ``observing``) with shared core lock."""
    framing_map = framing_by_audience or {}
    notes_map = action_note_by_audience or {}
    surfaces = {
        aud: render_orbit(
            organ=organ,
            audience=aud,
            core=core,
            evidence_receipts=evidence_receipts,
            framing=framing_map.get(aud),
            action_note=notes_map.get(aud),
            proof_ref=proof_ref,
            venture_facts_text=venture_facts_text,
            private_secrets=private_secrets,
            sidecar=sidecar,
            scope=scope,
        )
        for aud in AUDIENCES
    }
    digests = {aud: surfaces[aud]["invariant_core_digest"] for aud in AUDIENCES}
    blocks = {aud: brief_facts_of(surfaces[aud]["rendered_text"]) for aud in AUDIENCES}
    invariant_verified = len(set(digests.values())) == 1 and len(set(blocks.values())) == 1
    if not invariant_verified:
        raise OrbitError("ORBIT triad invariant core mismatch across audiences")
    return {
        "organ": organ,
        "audiences": list(AUDIENCES),
        "invariant_core_digest": core.digest(),
        "invariant_verified": invariant_verified,
        "surfaces": surfaces,
        "authority_created": False,
        "executes": False,
    }
