"""Internal UNIIMENTE Alpha: one persistent, governed, consequence-inert institution.

FOUNDER-RULING-2026-08-22 ruling 7 asks to drive toward UNIIMENTE Alpha:
persistent state across restart, one identity/contract spine, a Founder Cockpit,
standing bounded mandates, reserved matters escalated, kill/refusal, and
auditability. This module is that slice, built by composition only:

- state       -> `provenance.ledger.EvidenceLedger` (file-backed hash chain);
                 every fact below is derived from the ledger on open, so a
                 restart loses nothing and adds nothing;
- action      -> `policy.consequence_gate.ConsequenceGate` (the canonical
                 authority path; witness v2; commit-time revalidation);
- intake      -> Bridge A (`bridges.signal_to_venture.run`) with isolated
                 asymmetric identity required by default;
- reserved    -> `authority/reserved-matters.yaml`, read, never edited;
- outcomes    -> `bridges.reality_to_learning.clean_verified_outcomes`.

What this slice deliberately cannot do (and tests prove it cannot):

- act outside the one standing mandate defined in code below;
- create, widen or ratify a mandate itself — a mandate it proposes stays
  PENDING_FOUNDER because no authenticated founder path exists (SR-001:
  chat text, hashes and shared-key possession never authenticate Alfonso);
- resume after a kill — resumption is a founder act with no authenticated
  path yet, so a killed state directory stays killed;
- reach anything but files under its own sandbox directory.

Nothing here is external reality. CVO stays whatever the ledger proves (0 for
every internal run), and the cockpit says so.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RESERVED_PATH = ROOT / "authority" / "reserved-matters.yaml"
SOURCE_RULING = "docs/deliberations/FOUNDER-RULING-2026-08-22-opus-maximus-frontier.md"
LEGAL_PRINCIPAL = "alfonso_lopez"
CAPABILITY = "alpha.internal_write"

# Ledger record types owned by this slice.
T_OPENED = "alpha.opened"
T_INTAKE = "alpha.intake"
T_ESCALATED = "alpha.escalated"
T_PROHIBITED = "alpha.refused_prohibited"
T_GRANT = "alpha.grant_under_mandate"
T_ACTION = "alpha.action"
T_KILL = "alpha.kill"
T_REFUSED_KILLED = "alpha.refused_killed"
T_RESUME_REFUSED = "alpha.resume_refused"
T_MANDATE_PROPOSED = "alpha.mandate_proposed"


class AlphaKilled(RuntimeError):
    """The institution was killed; nothing acts until an authenticated resume."""


class FounderAuthenticationUnavailable(RuntimeError):
    """The act needs Alfonso, and no authenticated founder path exists yet."""


@dataclass(frozen=True)
class Mandate:
    mandate_id: str
    purpose: str
    consequence_classes: tuple[str, ...]
    target_prefix: str
    max_cost_usd: float
    source: str
    ratification: str


# The only standing mandate. It lives in reviewed code, not in the ledger the
# institution writes, so the institution cannot add or widen one at runtime.
# Its scope is exactly the founder's authorization boundary: internal,
# reversible, consequence-inert work. Its ratification is stated honestly.
STANDING_MANDATES: tuple[Mandate, ...] = (
    Mandate(
        mandate_id="MANDATE-ALPHA-0001",
        purpose="internal, reversible, consequence-inert work",
        consequence_classes=("internal_write",),
        target_prefix="sandbox:alpha/",
        max_cost_usd=0.0,
        source=SOURCE_RULING,
        ratification=("founder chat directive recorded in the ruling; NOT "
                      "cryptographic founder authentication (SR-001)"),
    ),
)


@dataclass(frozen=True)
class Request:
    """What a proposer asks the institution to do. Proposers never hold grants."""
    objective: str
    path: str                      # relative path inside the sandbox
    content: str
    consequence_class: str = "internal_write"
    estimated_cost_usd: float = 0.0
    matters: tuple[str, ...] = ()  # reserved-matter tags the proposer declares
    evidence_confidence: float = 0.9
    predicted_success_probability: float | None = None


@dataclass
class Outcome:
    status: str                    # executed | escalated | refused_prohibited | refused | refused_killed
    reasons: list[str] = field(default_factory=list)
    action_state: str | None = None
    witness_id: str | None = None
    written: str | None = None


def load_reserved(path: Path = RESERVED_PATH) -> tuple[dict, frozenset[str]]:
    """(reserved matters, absolutely prohibited matters) from the authority file."""
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    reserved = doc.get("reserved") or {}
    prohibited = frozenset(k for k, v in reserved.items()
                           if isinstance(v, dict) and v.get("requires") == [])
    return reserved, prohibited


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AlphaInstitution:
    """One state directory = one institution. Re-opening it is a restart."""

    LEDGER_FILE = "ledger.jsonl"
    SANDBOX_DIR = "sandbox"

    def __init__(self, state_dir: str | os.PathLike, *, expected_head: str | None = None):
        """`expected_head` is a head the founder (or any operator) kept outside
        this directory. Without one, deleting records from the END of the
        ledger — e.g. a trailing kill — leaves a valid chain and cannot be
        detected from the directory alone. That limit is real and recorded;
        the anchor is the mechanism that closes it."""
        from compiler.ucl_compiler import compile_constitution
        from identity.machine_passport import PassportRegistry
        from policy.consequence_gate import ConsequenceGate
        from provenance.commit_witness import WitnessSigner
        from provenance.ledger import EvidenceLedger

        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.sandbox = (self.state_dir / self.SANDBOX_DIR).resolve()
        self.sandbox.mkdir(exist_ok=True)
        self.compiled = compile_constitution(str(ROOT))
        self.ledger = EvidenceLedger(self.compiled.constitution_hash,
                                     str(self.state_dir / self.LEDGER_FILE),
                                     expected_head=expected_head)
        ok, why = self.ledger.verify_chain()
        if not ok:
            self.ledger.close()
            raise RuntimeError(f"ledger chain does not verify: {why}")
        # Development witness key, stated as such: a production key is a
        # credential act and remains founder-gated.
        self.signer = WitnessSigner(env="development")
        self.passports = PassportRegistry()
        self.gate = ConsequenceGate(compiled=self.compiled, passports=self.passports,
                                    ledger=self.ledger, signer=self.signer)
        self.actor = self.passports.issue(
            kind="agent", creator="alpha", owner_organ="kernel",
            legal_principal=LEGAL_PRINCIPAL, declared_capabilities=[CAPABILITY],
            budget_ceiling_usd=0.0, consequence_class="internal_write").passport_id
        self.reserved, self.prohibited = load_reserved()
        self.ledger.append(T_OPENED, {
            "restart": self._count(T_OPENED) > 0,
            "anchored": expected_head is not None,
            "head_before_open": self.ledger.head,
            "actor_passport": self.actor,
            "witness_key": "development-hmac (production key founder-gated)",
            "mandates": [m.mandate_id for m in STANDING_MANDATES],
        })

    # ------------------------------------------------------------- plumbing
    def close(self) -> None:
        self.ledger.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _records(self, record_type: str):
        return self.ledger.by_type(record_type)

    def _count(self, record_type: str) -> int:
        return len(self._records(record_type))

    @property
    def killed(self) -> bool:
        return self._count(T_KILL) > 0

    # ------------------------------------------------------------- authority
    def _mandate_for(self, req: Request, target: str) -> tuple[Mandate | None, list[str]]:
        reasons: list[str] = []
        for m in STANDING_MANDATES:
            why = []
            if req.consequence_class not in m.consequence_classes:
                why.append(f"consequence class {req.consequence_class!r} outside {m.mandate_id}")
            if not target.startswith(m.target_prefix):
                why.append(f"target {target!r} outside {m.target_prefix!r}")
            if req.estimated_cost_usd > m.max_cost_usd:
                why.append(f"cost {req.estimated_cost_usd} above mandate ceiling {m.max_cost_usd}")
            if not why:
                return m, []
            reasons.extend(why)
        return None, reasons or ["no standing mandate"]

    def _sandbox_file(self, rel: str) -> Path | None:
        candidate = (self.sandbox / rel).resolve()
        if candidate == self.sandbox or self.sandbox not in candidate.parents:
            return None
        return candidate

    # ------------------------------------------------------------- the loop
    def act(self, req: Request) -> Outcome:
        if self.killed:
            self.ledger.append(T_REFUSED_KILLED, {"objective": req.objective})
            return Outcome("refused_killed", ["institution is killed; resume is founder-gated"])

        prohibited = sorted(set(req.matters) & self.prohibited)
        if prohibited:
            self.ledger.append(T_PROHIBITED, {"objective": req.objective, "matters": prohibited})
            return Outcome("refused_prohibited",
                           [f"absolutely prohibited: {m}" for m in prohibited])

        target = f"sandbox:alpha/{req.path}"
        reasons = [f"reserved matter requires {self.reserved[m].get('requires')}: {m}"
                   for m in sorted(set(req.matters)) if m in self.reserved]
        reasons += [f"unclassified matter (fail closed): {m}"
                    for m in sorted(set(req.matters)) if m not in self.reserved]
        mandate, mandate_reasons = self._mandate_for(req, target)
        if mandate is None:
            reasons += mandate_reasons
        if self._sandbox_file(req.path) is None:
            reasons.append(f"path {req.path!r} escapes the sandbox")
        if reasons:
            self.ledger.append(T_ESCALATED, {
                "objective": req.objective, "target": target,
                "consequence_class": req.consequence_class,
                "estimated_cost_usd": req.estimated_cost_usd,
                "matters": list(req.matters), "reasons": reasons,
                "status": "awaiting_founder"})
            return Outcome("escalated", reasons)

        from policy.engine import Proposal
        proposal = Proposal(
            actor=self.actor, legal_principal=LEGAL_PRINCIPAL,
            action_class="internal_write", objective=req.objective,
            payload={"path": req.path, "content_sha256": _sha(req.content)},
            target=target, consequence_class=req.consequence_class,
            evidence_confidence=req.evidence_confidence,
            evidence_refs=[f"mandate:{mandate.mandate_id}"],
            estimated_cost_usd=req.estimated_cost_usd,
            requested_capability=CAPABILITY, expected_outcome="written",
            predicted_success_probability=req.predicted_success_probability)
        # The mandate, not the proposer, obtains the single-action grant from
        # the gate's own registry, bound to this exact effect.
        grant = self.gate.grants.issue_single_action(
            proposal=proposal, policy_version=self.gate.policy_version)
        self.ledger.append(T_GRANT, {"mandate_id": mandate.mandate_id,
                                     "grant_id": grant["grant_id"],
                                     "proposal_id": proposal.proposal_id})
        dest = self._sandbox_file(req.path)

        def executor(p):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(req.content, encoding="utf-8")
            return {"written": str(dest.relative_to(self.state_dir)),
                    "sha256": _sha(req.content)}

        record = self.gate.run(proposal, executor=executor, standing_grant=grant)
        executed = record.state == "recorded"
        self.ledger.append(T_ACTION, {
            "objective": req.objective, "target": target,
            "mandate_id": mandate.mandate_id, "state": record.state,
            "witness_id": record.witness_id, "reasons": record.refusal_reasons,
            "content_sha256": _sha(req.content)})
        return Outcome("executed" if executed else "refused",
                       list(record.refusal_reasons or []), record.state,
                       record.witness_id,
                       str(dest.relative_to(self.state_dir)) if executed else None)

    def ingest_signal(self, wire_packet: dict, wire_assessment: dict, **bridge_kw):
        """DALEOBANKS -> WealthMachine -> Kernel through Bridge A, on this ledger."""
        if self.killed:
            self.ledger.append(T_REFUSED_KILLED, {"objective": "bridge A intake"})
            raise AlphaKilled("institution is killed; intake refused")
        from bridges.signal_to_venture import run
        result = run(wire_packet, wire_assessment, ledger=self.ledger, **bridge_kw)
        self.ledger.append(T_INTAKE, {"completed": result.completed,
                                      "reason": result.reason,
                                      "events": list(result.event_ids)})
        return result

    # ------------------------------------------------------------- founder
    def propose_mandate(self, *, purpose: str, consequence_classes: list[str],
                        target_prefix: str, max_cost_usd: float, proposed_by: str) -> str:
        """Record a proposed mandate. It never becomes active from here."""
        rec = self.ledger.append(T_MANDATE_PROPOSED, {
            "purpose": purpose, "consequence_classes": list(consequence_classes),
            "target_prefix": target_prefix, "max_cost_usd": max_cost_usd,
            "proposed_by": proposed_by, "status": "PENDING_FOUNDER"})
        return rec.hash

    def ratify_mandate(self, *_args, **_kw):
        raise FounderAuthenticationUnavailable(
            "mandate ratification is a founder act; no authenticated founder "
            "path exists (SR-001), so nothing here can activate a mandate")

    def kill(self, *, by: str, reason: str) -> None:
        """Disarming is always available to anyone; it persists across restart."""
        self.ledger.append(T_KILL, {"by": by, "reason": reason})

    def resume(self, *, by: str, **_kw) -> None:
        self.ledger.append(T_RESUME_REFUSED, {"by": by})
        raise FounderAuthenticationUnavailable(
            "resuming a killed institution is a founder act; no authenticated "
            "founder path exists (SR-001)")

    # ------------------------------------------------------------- cockpit
    def cockpit(self) -> dict:
        from blueprint.critical_path import compute
        from bridges.reality_to_learning import clean_verified_outcomes
        from graduation.packet import blockers

        ok, why = self.ledger.verify_chain()
        actions = [r.payload for r in self._records(T_ACTION)]
        by_rung = compute().by_rung()
        return {
            "ledger": {"verified": ok, "detail": why, "head": self.ledger.head,
                       "records": len(self.ledger.records)},
            "restarts": max(self._count(T_OPENED) - 1, 0),
            "killed": self.killed,
            "kill_records": [r.payload for r in self._records(T_KILL)],
            "standing_mandates": [m.__dict__ for m in STANDING_MANDATES],
            "proposed_mandates": [r.payload for r in self._records(T_MANDATE_PROPOSED)],
            "escalations_awaiting_founder": [r.payload for r in self._records(T_ESCALATED)],
            "refused_prohibited": [r.payload for r in self._records(T_PROHIBITED)],
            "actions": {"total": len(actions),
                        "executed": sum(a["state"] == "recorded" for a in actions),
                        "last": actions[-1] if actions else None},
            "intakes": [r.payload for r in self._records(T_INTAKE)],
            "clean_verified_outcomes": clean_verified_outcomes(self.ledger),
            "hardened": len(by_rung.get("HARDENED", [])),
            "canary_blockers": list(blockers()),
            "truth": ("internal, consequence-inert; no external consequence has "
                      "occurred; passing tests are not external proof"),
        }


def render(view: dict) -> str:
    lines = ["UNIIMENTE ALPHA — FOUNDER COCKPIT", "=" * 60]
    led = view["ledger"]
    lines.append(f"ledger      {'VERIFIED' if led['verified'] else 'BROKEN: ' + led['detail']}"
                 f"  records={led['records']}  head={led['head'][:16]}")
    lines.append(f"restarts    {view['restarts']}")
    lines.append(f"state       {'KILLED (resume founder-gated)' if view['killed'] else 'running'}")
    lines.append(f"CVO         {view['clean_verified_outcomes']}    HARDENED  {view['hardened']}")
    a = view["actions"]
    lines.append(f"actions     {a['executed']}/{a['total']} executed under mandate")
    lines.append("mandates")
    for m in view["standing_mandates"]:
        lines.append(f"  {m['mandate_id']}  {m['purpose']}  classes={list(m['consequence_classes'])}"
                     f"  target={m['target_prefix']}  ceiling=${m['max_cost_usd']:.2f}")
        lines.append(f"    ratification: {m['ratification']}")
    for p in view["proposed_mandates"]:
        lines.append(f"  PROPOSED  {p['purpose']}  -> {p['status']}")
    esc = view["escalations_awaiting_founder"]
    lines.append(f"awaiting founder ({len(esc)})")
    for e in esc:
        lines.append(f"  - {e['objective']}: {'; '.join(e['reasons'])}")
    for p in view["refused_prohibited"]:
        lines.append(f"  REFUSED (prohibited) {p['objective']}: {', '.join(p['matters'])}")
    lines.append("CANARY-0001 blockers")
    lines += [f"  - {b}" for b in view["canary_blockers"]]
    lines.append(view["truth"])
    return "\n".join(lines)


def dumps(view: dict) -> str:
    return json.dumps(view, indent=2, sort_keys=True, default=str)
