"""Does the gap register still describe the repository?

`blueprint/registry.py` carries named hardening gaps — the institution's own
list of what is wrong with it. Ten of them belong to the founder. It is the
shortest list of things only Alfonso can unblock, which makes it the surface
where a wrong entry costs the most.

Nothing checked it. A gap is prose written at one commit and read at another,
and prose does not notice when the repository moves underneath it.

**It had already drifted.** Technology #26 carries:

    "adapters/ is imported by no non-test module: the compatibility membrane
     is built and tested but connected to nothing that runs."

That was true when it was written and is false now — `bridges/signal_to_venture`
imports `adapters` and runs it. A founder reading the gap list sees an open
problem that is closed, on the one list where his attention is scarcest.

## What this module does, and what it deliberately does not

It evaluates the gap claims that *can* be evaluated and reports three verdicts:

- `VERIFIED_OPEN` — the repository still agrees the gap is real.
- `STALE` — the gap says open; the repository says closed. A false entry on the
  founder's plate.
- `ANCHOR_LOST` — the gap text changed and this check no longer matches
  anything. **Treated as a failure, not a skip.** A check whose subject was
  reworded stops guarding silently, which is the exact failure mode that let
  the drift above survive.

Gaps with no registered check are reported as `UNCHECKED` and counted honestly.
Most gap text is prose about things no static reading can settle, and claiming
otherwise would make this instrument the thing it exists to catch.

**It reports; it does not edit.** A system that quietly rewrote its own record
of what is wrong with it would be deleting evidence, and the register's whole
value is that a human wrote each entry deliberately. Correcting a stale gap is
an authored change with the audit output as its justification.
"""
from __future__ import annotations

import ast
import os
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from blueprint.registry import BINDINGS

KERNEL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: Directories that are not the running institution. A gap about what "runs"
#: must not be satisfied by a test that imports the thing.
NON_INSTITUTIONAL = {".git", "__pycache__", "tests", ".venv", "scripts"}


class Verdict(str, Enum):
    VERIFIED_OPEN = "VERIFIED_OPEN"
    STALE = "STALE"
    ANCHOR_LOST = "ANCHOR_LOST"
    UNCHECKED = "UNCHECKED"


@dataclass(frozen=True)
class GapRow:
    technology_id: int
    technology: str
    gap: str
    verdict: Verdict
    evidence: str = ""

    @property
    def needs_attention(self) -> bool:
        """A stale entry misleads; a lost anchor means a check stopped running.
        Both are defects in the register, not in the institution."""
        return self.verdict in (Verdict.STALE, Verdict.ANCHOR_LOST)


# --- the checks. Each returns (still_open, evidence). --------------------------

def _non_test_importers(package: str) -> set[str]:
    """Modules outside `package` that import it, excluding tests and scripts."""
    found: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(KERNEL_ROOT):
        dirnames[:] = [d for d in dirnames if d not in NON_INSTITUTIONAL]
        for name in filenames:
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, KERNEL_ROOT)
            if rel.split(os.sep)[0] == package:
                continue
            with open(path, encoding="utf-8", errors="ignore") as fh:
                try:
                    tree = ast.parse(fh.read())
                except SyntaxError:
                    continue
            for node in ast.walk(tree):
                modules: list[str] = []
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    modules = [node.module]
                if any(m.split(".")[0] == package for m in modules):
                    found.add(rel)
    return found


def _adapters_are_disconnected() -> tuple[bool, str]:
    importers = _non_test_importers("adapters")
    if importers:
        return False, (f"adapters/ is imported by {len(importers)} non-test module(s): "
                       f"{', '.join(sorted(importers))}")
    return True, "adapters/ has no non-test importer"


#: Modules whose network sites are validated to loopback endpoints. Added on
#: main by founder-merged #135 (local Qwen inference) and #136 (local SearXNG).
#: A loopback-bounded site cannot by itself connect a payment rail, a
#: notarization service or a publisher, so it does not answer the question the
#: gaps below ask. The bound is tested behaviourally in
#: tests/unit/test_side_effect_inventory.py.
_LOOPBACK_BOUNDED_MODULES = frozenset({"egregore.local_model",
                                       "foundry.research_sources"})


def _no_external_reach() -> tuple[bool, str]:
    """Everything downstream of "this institution cannot reach a counterparty".

    One measurement, cited by several gaps, because they are one fact: no
    payment rail, no notarization service and no publisher can be connected
    while no NON-LOOPBACK egress site exists.

    AMENDED 2026-12-15. The check used to count every network site. When main
    merged two loopback-only clients it reported 10 sites and flipped five gaps
    to STALE — telling the founder payment, publishing, notarization and treasury
    gaps had closed when not one counterparty had become reachable. That is the
    proxy decay `_SUPERSEDED_ASYMMETRIC_PRIMITIVES` records, recurring, and in
    the worse direction. It now excludes loopback-bounded modules and still
    flips the moment any other module grows a network site.
    """
    from assurance.side_effects import Family, inventory

    sites = [s for s in inventory(KERNEL_ROOT) if s.family is Family.NETWORK
             and s.module not in _LOOPBACK_BOUNDED_MODULES]
    bounded = sum(1 for s in inventory(KERNEL_ROOT) if s.family is Family.NETWORK
                  and s.module in _LOOPBACK_BOUNDED_MODULES)
    if not sites:
        return True, (f"network_egress: 0 non-loopback sites ({bounded} loopback-"
                      "bounded) — no counterparty is reachable")
    return False, f"network_egress: {len(sites)} non-loopback site(s) now exist"


def _no_verified_outcome() -> tuple[bool, str]:
    """Gaps that say nothing has been compared against reality."""
    from bridges.reality_to_learning import EXTERNALLY_VERIFIED

    # Read the contract rather than a live ledger: the claim is about the
    # institution's record as a whole, and no committed record carries one.
    import json
    import glob

    verified = 0
    for path in glob.glob(os.path.join(KERNEL_ROOT, "**", "*.json"), recursive=True):
        if any(part in path for part in NON_INSTITUTIONAL):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                payload = json.load(fh)
        except (ValueError, OSError):
            continue
        if isinstance(payload, dict) and payload.get("validation_status") == EXTERNALLY_VERIFIED:
            verified += 1
    if verified == 0:
        return True, "no committed record carries validation_status externally_verified"
    return False, f"{verified} externally verified outcome record(s) now exist"


#: SUPERSEDED 2026-08-22, retained as the record of a measurement that expired.
#:
#: These were the primitives whose *absence* made "HMAC over a shared secret"
#: true, and whose arrival was expected to close #7 and #26. The reasoning was
#: sound and the proxy was still wrong: `identity/pki/` imports `cryptography`,
#: so this tuple would have reported both gaps closed while the live transport
#: kept authenticating with one shared key.
#:
#: Kept rather than deleted because it is the clearest example in this file of
#: how a proxy measurement decays — it stops tracking the gap at exactly the
#: moment the work starts, and it fails toward "closed". Replaced by
#: `_asymmetric_identity_is_not_adopted`, which measures use instead of
#: presence.
_SUPERSEDED_ASYMMETRIC_PRIMITIVES = (
    "cryptography", "ecdsa", "rsa", "nacl", "OpenSSL", "jwcrypto")


#: Where the asymmetric identity mechanism lives. Its own imports of
#: `cryptography` are not evidence that anything uses it.
_PKI_PACKAGE = os.path.join("identity", "pki")


def _asymmetric_identity_is_not_adopted() -> tuple[bool, str]:
    """The shared-secret claim on #7 and #26, measured by ADOPTION.

    REPLACED 2026-08-22. This check previously asked whether any institutional
    module imported an asymmetric primitive, on the reasoning that a per-service
    identity needs one somewhere and none existed. That proxy held exactly until
    `identity/pki/` was built — at which point it would have reported the gap
    STALE, because `cryptography` was now imported.

    Which would have been wrong, and wrong in the worse direction: telling the
    founder a trust boundary had closed when the live transport was still
    authenticating with one shared key. Building a replacement is not adopting
    one.

    So the question changed to the one that is actually still open: does any
    institutional module OUTSIDE the PKI package and outside the tests actually
    use it? The PKI importing its own crypto proves nothing, and neither does a
    test — a test is how the mechanism is exercised, not how the institution
    adopts it.
    """
    users: list[str] = []
    for dirpath, dirnames, filenames in os.walk(KERNEL_ROOT):
        dirnames[:] = [d for d in dirnames if d not in NON_INSTITUTIONAL]
        for name in filenames:
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            relative = os.path.relpath(path, KERNEL_ROOT)
            # The mechanism does not adopt itself, and a test is not adoption.
            if relative.startswith(_PKI_PACKAGE) or relative.startswith("tests"):
                continue
            with open(path, encoding="utf-8", errors="ignore") as fh:
                try:
                    tree = ast.parse(fh.read())
                except SyntaxError:
                    continue
            for node in ast.walk(tree):
                modules: list[str] = []
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    modules = [node.module]
                if any(m.startswith("identity.pki") for m in modules):
                    users.append(relative)
    if not users:
        return True, ("identity/pki/ exists and is tested, but no institutional "
                      "module outside it imports it; the live transport is still "
                      "HMAC over one shared key")
    return False, ("asymmetric identity is now used by "
                   f"{', '.join(sorted(set(users)))}")


def _witness_v2_is_not_emitted() -> tuple[bool, str]:
    """GAP-BRIDGE-D-001 / G-001 after the migration: is v2 actually written?

    AMENDED 2026-12-15. This used to read the keywords of the gate's
    `new_witness(...)` call — a proxy for emission. It is now measured: a
    real gate, over a throwaway in-memory ledger, runs one internal_write
    action with an inert executor, and the durable witness it wrote is read
    back. Open unless that record is contract v2, its signature verifies, and
    its v2 facts equal the values the proposal and grant actually held
    (presence alone would accept fabricated values).
    """
    try:
        from compiler.ucl_compiler import compile_constitution
        from identity.machine_passport import PassportRegistry
        from policy.consequence_gate import ConsequenceGate
        from policy.engine import Proposal
        from provenance import witness_v2
        from provenance.commit_witness import WitnessSigner
        from provenance.ledger import EvidenceLedger

        compiled = compile_constitution(KERNEL_ROOT)
        passports = PassportRegistry()
        ledger = EvidenceLedger(compiled.constitution_hash)
        signer = WitnessSigner(env="development")
        gate = ConsequenceGate(compiled=compiled, passports=passports,
                               ledger=ledger, signer=signer)
        actor = passports.issue(
            kind="agent", creator="alfonso", owner_organ="uniimente-kernel",
            legal_principal="alfonso_lopez", declared_capabilities=["audit.probe"],
            budget_ceiling_usd=0.0, consequence_class="internal_write")
        proposal = Proposal(
            actor=actor.passport_id, legal_principal="alfonso_lopez",
            action_class="audit.probe", objective="measure witness emission",
            payload={"probe": True}, target="sandbox://gap-audit",
            consequence_class="internal_write", evidence_confidence=0.81,
            evidence_refs=["gap-audit"], estimated_cost_usd=0.0,
            requested_capability="audit.probe", expected_outcome="probe",
            predicted_success_probability=0.42)
        grant = gate.grants.issue_single_action(proposal=proposal,
                                                policy_version="1.0.0")
        gate.run(proposal, executor=lambda p: {"observed_outcome": "probe"},
                 standing_grant=grant)
    except Exception as exc:  # an unrunnable probe proves nothing either way
        return True, f"the emission probe could not run: {type(exc).__name__}: {exc}"

    records = [r.payload for r in ledger.by_type("witness")]
    if not records:
        return True, "the probe action wrote no witness at all"
    w = records[0]
    if witness_v2.detect_version(w) != 2:
        return True, ("the gate wrote a v1 witness; consequence_class, "
                      "evidence_confidence and the exposure ceiling are dropped "
                      "and every record reads as UNRECORDED")
    if not signer.verify_record(w):
        return True, "the gate wrote a v2-shaped witness whose signature does not verify"
    expected = {"evidence_confidence": 0.81, "consequence_class": "internal_write",
                "exposure_ceiling_usd": float(grant.get("spending_limit_usd", 0)),
                "predicted_success_probability": 0.42}
    wrong = {k: w.get(k) for k, v in expected.items() if w.get(k) != v}
    if wrong:
        return True, f"the gate wrote v2 with facts it did not hold: {wrong}"
    return False, ("the gate emits witness contract v2: signed, with the "
                   "proposal's own confidence, class, prediction and the grant's ceiling")


#: Internal call sites that cross a trust boundary and should eventually
#: authenticate their peer. Enumerated rather than discovered, because "which
#: edges need workload identity" is a judgement about the trust model and not
#: something a file walk can infer. Adding an edge here is how a future session
#: widens the obligation; removing one requires saying why it is not a boundary.
_TRUST_EDGES = (
    "bridges/signal_to_venture.py",
    # Added 2026-12-15. Bridge F handshakes with both its peers from its first
    # commit, so it enters the count adopted rather than as another gap.
    "bridges/audience_to_business.py",
    "bridges/venture_to_experiment.py",
    "bridges/experiment_to_reality.py",
    "bridges/reality_to_learning.py",
    "bridges/workflow_to_capability.py",
    "embassy/gate.py",
)


def _asymmetric_identity_is_only_one_edge_deep() -> tuple[bool, str]:
    """#26 after adoption: how much of the internal graph authenticates?

    The previous check asked whether ANY institutional module used
    `identity.pki`. That question is now answered yes, permanently, and a check
    that can never fail again is a check that has stopped measuring anything.

    So the question moved to the one still open: adoption is one bridge deep.
    This counts trust edges that authenticate against those that do not, and
    closes only when every declared edge does. It will report open for a while,
    which is correct — the alternative is a green row over an internal graph
    that mostly still trusts by assumption.
    """
    adopted, missing = [], []
    for relative in _TRUST_EDGES:
        path = os.path.join(KERNEL_ROOT, relative)
        if not os.path.isfile(path):
            missing.append(f"{relative} (absent)")
            continue
        with open(path, encoding="utf-8", errors="ignore") as fh:
            try:
                tree = ast.parse(fh.read())
            except SyntaxError:
                missing.append(f"{relative} (unparseable)")
                continue
        uses = False
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            names = ([a.name for a in node.names]
                     if isinstance(node, ast.ImportFrom) else [])
            if (any(m.startswith("identity.pki") or m == "identity.mesh"
                    for m in modules) or "bridge_identity" in names):
                uses = True
                break
        (adopted if uses else missing).append(relative)

    unauthenticated_hops = _declared_hops_without_a_handshake()

    if not missing and not unauthenticated_hops:
        return False, (f"every declared trust edge authenticates its peer "
                       f"({len(adopted)}/{len(_TRUST_EDGES)}), and every "
                       f"declared hop inside them handshakes")
    detail = (f"{len(adopted)}/{len(_TRUST_EDGES)} declared trust edges "
              f"authenticate their peer")
    if missing:
        detail += f"; still unauthenticated: {sorted(missing)}"
    if unauthenticated_hops:
        detail += (f"; declared hops with no handshake: "
                   f"{sorted(unauthenticated_hops)}")
    return True, detail


#: Peer hops that must each run their own handshake, as
#: `path -> (peer organ, ...)`. Re-pointed 2026-12-23 from channel handshakes to
#: `bridge_identity.admit_peer`, which signs the message content itself.
#:
#: WHY THIS EXISTS, and it is the second time this probe has had to be made
#: finer. The check above asks whether a FILE imports `identity.mesh`. On
#: 2026-08-24 that reported `bridges/signal_to_venture.py` as adopted while its
#: leg 3 handed the adapter the literal string `"wealthmachine"` — the module
#: imported the mesh, authenticated its first peer, and trusted its second by
#: assumption. A file-level check cannot see that, because a module with two
#: boundaries and one handshake imports the mesh exactly as hard as a module
#: with two handshakes.
#:
#: So the unit moved from the file to the hop. Enumerated, not discovered, for
#: the same reason `_TRUST_EDGES` is: which boundaries need a handshake is a
#: judgement about the trust model.
#:
#: An empty tuple means "this file crosses a boundary, but whose peers should
#: hold declared workload identities has not been settled". That is a real
#: state and not a pass: `embassy/gate.py` admits foreign MCP/A2A agents and
#: `bridges/reality_to_learning.py` receives an outside observer's claim —
#: neither peer is a declared internal service, so the internal mesh is not
#: the mechanism, and saying so is more honest than enumerating hops that
#: cannot exist. Settling those is open work, tracked by the file-level count
#: above.
_TRUST_HOPS: dict[str, tuple[str, ...]] = {
    "bridges/signal_to_venture.py": ("daleobanks", "wealthmachine"),
    "bridges/audience_to_business.py": ("daleobanks", "wealthmachine"),
    "bridges/venture_to_experiment.py": (),
    "bridges/experiment_to_reality.py": (),
    "bridges/reality_to_learning.py": (),
    "bridges/workflow_to_capability.py": (),
    "embassy/gate.py": (),
}


def _declared_hops_without_a_handshake() -> list[str]:
    """Declared hops with no matching `admit_peer` call."""
    missing: list[str] = []
    for relative, hops in _TRUST_HOPS.items():
        if not hops:
            continue
        path = os.path.join(KERNEL_ROOT, relative)
        if not os.path.isfile(path):
            missing.extend(f"{relative}:{o} (file absent)" for o in hops)
            continue
        with open(path, encoding="utf-8", errors="ignore") as fh:
            try:
                tree = ast.parse(fh.read())
            except SyntaxError:
                missing.extend(f"{relative}:{o} (unparseable)" for o in hops)
                continue
        handshakes: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(
                func, "id", None)
            if name != "admit_peer":
                continue
            # The organ is the literal argument that names the hop.
            handshakes.update(a.value for a in node.args
                              if isinstance(a, ast.Constant) and isinstance(a.value, str))
        missing.extend(f"{relative}:{o}" for o in hops if o not in handshakes)
    return missing


def _routing_decision_is_untyped() -> tuple[bool, str]:
    """`RoutingDecision` has no schema in the canonical contract registry."""
    contracts = os.path.join(KERNEL_ROOT, "contracts")
    names = [n for n in os.listdir(contracts) if n.endswith(".schema.json")]
    routing = [n for n in names if "rout" in n.lower() or "decision" in n.lower()]
    # `decision.schema.json` is the constitutional decision record, not a
    # routing decision. Match the specific name a typed RoutingDecision needs.
    typed = [n for n in routing if "rout" in n.lower()]
    if not typed:
        return True, (f"contracts/ holds {len(names)} schemas, none for a routing "
                      f"decision")
    return False, f"a routing contract now exists: {', '.join(typed)}"


def _bridge_f_is_unimplemented() -> tuple[bool, str]:
    """Bridge F — audience to business — has no module under `bridges/`."""
    bridges = os.path.join(KERNEL_ROOT, "bridges")
    present = sorted(n for n in os.listdir(bridges)
                     if n.endswith(".py") and n != "__init__.py")
    f_like = [n for n in present if "audience" in n or "to_business" in n]
    if not f_like:
        return True, (f"bridges/ holds {len(present)} modules, none implementing "
                      f"audience-to-business")
    return False, f"a Bridge F module now exists: {', '.join(f_like)}"


def _commerce_dependencies_unbuilt() -> tuple[bool, str]:
    """#54 depends on payments, marketplaces and reputation. Read their REALITY.

    Reality, not rung — and the distinction is the whole reason the ladder
    carries two axes. The first draft of this check asked whether each
    dependency had climbed past BLUEPRINT and reported the gap STALE because
    payments sits at EXERCISED. But payments is EXERCISED with
    `reality=SIMULATED`: it runs inside the institution's own loop against
    fixtures, and a fixture is not a payment rail. The gap says these do not
    exist, and against the axis that means existing, it is still right.

    A false STALE costs the founder exactly what a stale gap costs — it reports
    something closed that is open — so this check reads the axis that answers
    the question actually asked.
    """
    from blueprint.critical_path import compute
    from blueprint.ladder import Reality

    report = compute()
    named = {38: "payments", 37: "marketplaces", 41: "reputation"}
    real = {label: report.statuses[tid].reality.value
            for tid, label in named.items()
            if report.statuses[tid].reality is Reality.IMPLEMENTED}
    if not real:
        states = ", ".join(
            f"{label} #{tid} {report.statuses[tid].reality.value}"
            for tid, label in named.items())
        return True, f"none is IMPLEMENTED: {states}"
    return False, f"now real: {real}"


def _no_genome_contract() -> tuple[bool, str]:
    """#12: no schema types the Capability Genome at its boundary."""
    contracts = os.path.join(KERNEL_ROOT, "contracts")
    genome = [n for n in os.listdir(contracts)
              if n.endswith(".schema.json") and "genome" in n.lower()]
    if not genome:
        return True, "contracts/ holds no capability-genome schema"
    return False, f"a genome contract now exists: {', '.join(genome)}"


def _no_module_loader() -> tuple[bool, str]:
    """#13: the loader exists but its ACTIVE state gates nothing.

    Re-pointed 2026-12-15 when the loader was built. The first version asked
    whether a loader package existed, which stopped measuring anything the day
    it did. The open question is now adoption: does construction consult the
    loader, so that a module which is not ACTIVE cannot be instantiated?
    """
    loader_dir = os.path.join(KERNEL_ROOT, "loader")
    if not os.path.isdir(loader_dir):
        return True, "no module-loader package exists at the repository root"
    import inspect as _inspect

    from capabilities.instantiate import instantiate
    param = _inspect.signature(instantiate).parameters.get("loader")
    if param is None:
        return True, ("loader/ exists; capabilities/instantiate.py does not consult "
                      "it, so ACTIVE gates no construction")
    if param.default is None:
        return True, ("instantiate() consults the loader only when a caller passes "
                      "one; it is optional, so ACTIVE is not yet mandatory")
    return False, "instantiate() requires the module loader"


def _transport_is_in_memory_only() -> tuple[bool, str]:
    """#24: no production-grade store implements the transport interface.

    Re-pointed 2026-12-15. The first version grepped `events/` FILENAMES for
    "sqlite", "postgres" or "broker", so it measured naming rather than
    implementation: a SQLite store in a file called transport.py would have
    left it reporting open forever. It now asks the interface which stores
    implement it, and the gap is what those stores do not yet cover.
    """
    from events import transport

    stores = sorted(name for name, obj in vars(transport).items()
                    if isinstance(obj, type) and name.endswith("Transport")
                    and name != "EventTransport")
    production = [s for s in stores
                  if any(k in s.lower() for k in ("postgres", "broker", "kafka", "nats"))]
    if not production:
        return True, (f"stores implementing EventTransport: {stores}; none is a "
                      f"PostgreSQL outbox/inbox or a broker adapter")
    return False, f"a production store now exists: {production}"


def _egregore_is_disconnected() -> tuple[bool, str]:
    """#48: standing cognition imported by nothing and registered nowhere.

    Both clauses. The gap is one sentence making two claims, and a check that
    answered only half of it would report the gap open on the strength of a
    condition that had already changed.
    """
    from closure.integration_registry import build_registry

    importers = _non_test_importers("egregore")
    registered = "egregore-standing-cognition" in build_registry().modules()
    if not importers and not registered:
        return True, "egregore/ has no non-test importer and is in no closure registry"
    return False, (f"imported by {', '.join(sorted(importers)) or 'nothing'}; "
                   f"registered with the closure controller: {registered}")


#:
#: The #26 adapters check was retired when the gap it watched was closed: this
#: audit reported it STALE, the register was corrected in the same change, and a
#: check with no subject would then report ANCHOR_LOST forever. The regression it
#: guarded against is still covered — Bridge A's own suite asserts that
#: `adapters/` is imported by something that is not a test.
#: (technology_id, anchor, check). The anchor is a distinctive fragment of the
#: gap text; if it stops matching, the row reports ANCHOR_LOST rather than
#: quietly dropping out of the audit.
CHECKS: tuple[tuple[int, str, Callable[[], tuple[bool, str]]], ...] = (
    (6, "No external timestamping or independent notarization", _no_external_reach),
    (38, "No payment rail is connected", _no_external_reach),
    (49, "No company has published anything", _no_external_reach),
    (25, "No live traffic has routed through either router", _no_verified_outcome),
    # Anchors re-pointed 2026-08-22 with the gap texts they track. Both rows
    # measure adoption now, not the presence of a primitive — see
    # `_asymmetric_identity_is_not_adopted`.
    # #7 / #26 adoption rows retired 2026-12-15: Bridge A adopted isolated
    # asymmetric identity, the check reported STALE, and both register entries
    # were rewritten to the residue (peers unmigrated; channel mTLS absent).
    # `_asymmetric_identity_is_not_adopted` is kept and tested so a regression
    # that drops the kernel-side adoption is caught.
    # 2026-12-23: #26 is measured by breadth. #7's residue is peer parity.
    (7, "Peer organs are not migrated", _no_external_reach),
    (26, "Adoption is two bridges deep", _asymmetric_identity_is_only_one_edge_deep),
    (30, "No emitted witness describes a real external effect", _no_verified_outcome),
    # #30 witness-v2 row retired 2026-12-15: the gate emits v2, the check
    # reported STALE, and the register entry was removed in the same change.
    # `_witness_v2_is_not_emitted` is kept and still tested, so a regression
    # to v1 emission is caught by `test_witness_v2_migration.py`.
    # The #25 RoutingDecision-typing check was retired 2026-08-22, the same way
    # #26 and #48 were: it reported the gap STALE, the register was corrected in
    # the same change, and a check whose subject no longer exists would report
    # ANCHOR LOST forever. `contracts/routing-decision.schema.json` now types the
    # boundary and `tests/unit/test_routing_decision_contract.py` validates real
    # router output against it — including that an extra field fails, which is
    # what keeps it ONE contract rather than the first of two.
    (37, "Bridge F halts at payment", _no_external_reach),
    (39, "No account, ledger export, or reconciliation against a real balance",
     _no_external_reach),
    (55, "No restricted fund, no real obligation, no reconciliation", _no_external_reach),
    (54, "Depends on payments (#38), marketplaces (#37) and reputation (#41)",
     _commerce_dependencies_unbuilt),
    # #12 genome-contract row retired 2026-12-15: the schema exists. The probe is
    # kept above and asserted by test_capability_genome_contract.py.
    (13, "The module loader is built and not mandatory", _no_module_loader),
    (24, "No PostgreSQL outbox/inbox and no broker adapter", _transport_is_in_memory_only),
)

#: The #48 egregore check was retired the same way #26 was: it reported the gap
#: STALE, the register was corrected in the same change, and a check whose
#: subject no longer exists would report ANCHOR_LOST forever. The connection it
#: verified is guarded by `tests/integration/test_egregore_reaches_the_gate.py`,
#: which asserts both the import and the closure registration directly.
#:
#: Deliberately NOT checked, having just shipped a false STALE on #54:
#:
#: #16 says no test node asserts the behaviour of `scripts/ci/*.py`. A test does
#: reference that path — `test_developmental_inertness` — but referencing a
#: script is not asserting its behaviour, and the two are easy to confuse from
#: the outside.
#:
#: #51 says candidate generation is registered in no closure registry. A module
#: named `evolution` is registered; whether that is the same thing as
#: `evolution/repair/candidate.py` is a judgement, not an observation.
#:
#: Both claims might be stale. Guessing would risk the failure mode with the
#: worse polarity — telling the founder something closed that is open — so they
#: stay in the honest UNCHECKED count until someone settles what they mean.


def audit() -> tuple[GapRow, ...]:
    """Every gap in the register, with a verdict where one can be earned."""
    rows: list[GapRow] = []
    checked: set[tuple[int, str]] = set()

    for technology_id, anchor, check in CHECKS:
        binding = BINDINGS.get(technology_id)
        gap = next((g for g in (binding.gaps if binding else ()) if anchor in g), None)
        if gap is None:
            rows.append(GapRow(
                technology_id=technology_id,
                technology=binding.name if binding else "unknown",
                gap=f"(anchor no longer matches any gap: {anchor!r})",
                verdict=Verdict.ANCHOR_LOST,
                evidence="the gap text changed; this check stopped guarding it"))
            continue
        checked.add((technology_id, gap))
        still_open, evidence = check()
        rows.append(GapRow(
            technology_id=technology_id, technology=binding.name, gap=gap,
            verdict=Verdict.VERIFIED_OPEN if still_open else Verdict.STALE,
            evidence=evidence))

    for technology_id, binding in sorted(BINDINGS.items()):
        for gap in binding.gaps:
            if (technology_id, gap) in checked:
                continue
            rows.append(GapRow(
                technology_id=technology_id, technology=binding.name, gap=gap,
                verdict=Verdict.UNCHECKED,
                evidence="no registered check; prose a static reading cannot settle"))

    return tuple(rows)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - CLI entry
    rows = audit()
    stale = [r for r in rows if r.verdict is Verdict.STALE]
    lost = [r for r in rows if r.verdict is Verdict.ANCHOR_LOST]
    verified = [r for r in rows if r.verdict is Verdict.VERIFIED_OPEN]
    unchecked = [r for r in rows if r.verdict is Verdict.UNCHECKED]

    print("=" * 74)
    print("GAP REGISTER AUDIT — does the institution's own list still hold?")
    print("=" * 74)
    print(f"  gaps registered   {len(rows)}")
    print(f"  machine-checked   {len(rows) - len(unchecked)}")
    print(f"  verified open     {len(verified)}")
    print(f"  STALE             {len(stale)}")
    print(f"  ANCHOR LOST       {len(lost)}")
    print(f"  unchecked prose   {len(unchecked)}")

    for label, group in (("STALE — closed, still listed", stale),
                         ("ANCHOR LOST — a check stopped guarding", lost)):
        if not group:
            continue
        print()
        print("-" * 74)
        print(label)
        print("-" * 74)
        for row in group:
            print(f"  #{row.technology_id} {row.technology}")
            print(f"      gap : {row.gap[:100]}")
            print(f"      now : {row.evidence}")

    print()
    print("This audit reports. It does not edit the register: a system that")
    print("rewrote its own record of what is wrong with it would be deleting")
    print("evidence. Correcting a stale gap is an authored change.")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
