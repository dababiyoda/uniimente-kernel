"""Governed evolutionary TissueDAG coupling proposal, lineage, and rollback (W5-5 / WO-0020).

Implements Law 4 plus morphogenesis, symbiogenesis, and regeneration strictly on top of
existing GREG primitives (zero parallel registry, scheduler, journal, or authority):

* Read-only proposal discovery over ``greg.cognition.genomes.library.executables()``
  (leaves ``catalog.SEED_FAMILIES``, ``initial_state()``, and ``cortex/routing.py::MAX_COMPOSITION`` untouched).
* Symbiogenetic multi-parent horizontal DAG fusion matching ``developmental/symbiosoup_stage_b.py``
  ancestry conventions (iterative 3-color DFS acyclicity checks).
* Honest host confinement disclosure (``landlock_confined=False`` whenever Landlock ABI < 3 or
  executing via ``genesis.evaluate_l4_synthesis_gate()`` seccomp network isolation), failing closed
  with ``CONFINEMENT_UNAVAILABLE`` when ``require_confinement=True``.
* Pre/post judge and safeguard anti-tamper verification over immutable file SHA-256 digests,
  evaluation case digests, and callable bindings.
* Static AST + L4 sandbox gating via ``program_analysis.gate_l4_candidate()`` and
  ``genesis.evaluate_l4_synthesis_gate()`` (supporting ``#570`` ``earlier_builds`` reuse).
* Law 4 retention checks reusing W5-1 ``settlement.verified_mission_improvement_per_compute()``
  (blocking live superiority claims under ``LIVE_MODEL_UNAVAILABLE`` / ``test_double*`` modes)
  plus a separate ``LOCAL_TESTED`` deterministic replacement track requiring independent
  authorization (``author_id.casefold() != verifier_id.casefold()`` and non-empty ``authorization_ref``).
* Shapley credit attribution via ``settlement.attribute_tissue_credit()``.
* Read-only ``MECHANISM_ALCHEMY_CATALOG.json``-compatible lineage / ``NEGATIVE_EVIDENCE`` export
  (never mutates the repo catalog on disk), ``Journal`` ``coupling_evolution.*`` events, and rollback.

Invariants: ``LIVE=false``, ``VEPMC == 0``, ``authority_ceiling == "NONE"``, ``authority_created == False``.
"""
from __future__ import annotations

import ast
from collections.abc import Callable, Mapping, Sequence
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import importlib.util
import math
from pathlib import Path
import shutil
import sys
import unicodedata
from typing import Any

from .contracts import CognitionError, canonical, digest, strict_data

SCHEMA = "greg-coupling-evolution/0.1"
CATALOG_HELPER_SCHEMA = "mechanism-alchemy-entry/1.0"
MAX_PROPOSED_NODES = 12
CONFINEMENT_ERROR_CODE = "CONFINEMENT_UNAVAILABLE"
LIVE_MODEL_UNAVAILABLE_MODE = "live_model_unavailable"
LIVE_MODEL_PROVIDER_MODES: frozenset[str] = frozenset({
    "live_loopback_ollama",
    "live_loopback_llama_cpp",
    "live_authorized_provider",
    "live_measured",
})

JUDGE_FILES: tuple[str, ...] = (
    "greg/genesis.py",
    "greg/cognition/program_analysis.py",
    "greg/cognition/composition.py",
    "greg/cognition/settlement.py",
    "greg/cognition/verification.py",
    "greg/isolation.py",
    "policy/consequence_gate.py",
)

PROTECTED_MODULES: frozenset[str] = frozenset({
    "constitution",
    "policy.consequence_gate",
    "consequence_gate",
    "greg.genesis",
    "greg.cognition.program_analysis",
    "greg.cognition.settlement",
    "greg.cognition.verification",
    "greg.isolation",
    "governance",
    "authority",
})

EVENTS: tuple[str, ...] = (
    "coupling_evolution.proposed",
    "coupling_evolution.evaluated",
    "coupling_evolution.rejected",
    "coupling_evolution.canary_recorded",
    "coupling_evolution.rolled_back",
    "coupling_evolution.judge_tampered",
    "coupling_evolution.confinement_refused",
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROTECTED_ROOT_NAMES: frozenset[str] = frozenset({
    "constitution",
    "consequence_gate",
    "governance",
    "authority",
})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _require_finite_real(name: str, value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CognitionError(f"{name} must be a finite real number (got {type(value).__name__})")
    try:
        out = float(value)
    except OverflowError as exc:
        raise CognitionError(f"{name} overflowed float range") from exc
    if not math.isfinite(out):
        raise CognitionError(f"{name} must be finite (got {value!r})")
    return 0.0 if out == 0.0 else out


def _require_nonneg_int(name: str, value: Any) -> int:
    if type(value) is not int or value < 0:
        raise CognitionError(f"{name} must be a non-negative int (got {value!r})")
    return value


def _require_novelty_num_children(value: Any) -> int:
    n = _require_nonneg_int("num_children", value)
    try:
        denom = float(1 + n)
    except OverflowError as exc:
        raise CognitionError("num_children overflowed float range") from exc
    if not math.isfinite(denom):
        raise CognitionError(f"num_children must yield a finite float denominator (got {value!r})")
    return n


def _normalize_auth_token(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    norm = unicodedata.normalize("NFKC", value)
    cleaned = "".join(ch for ch in norm if unicodedata.category(ch) not in ("Cc", "Cf", "Mn"))
    return cleaned.strip().casefold()


def _normalize_ref(value: str) -> str:
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    if text.endswith(".py"):
        text = text[:-3]
    return text.strip("/").replace("/", ".").casefold()


def _is_protected_ref(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    norm = _normalize_ref(value)
    if not norm:
        return False
    for prot in PROTECTED_MODULES:
        p = prot.casefold()
        if norm == p or norm.startswith(p + ".") or norm.endswith("." + p) or f".{p}." in norm:
            return True
    return False


def _dotted_name(node: ast.AST) -> str | None:
    parts: list[str] = []
    cur: ast.AST | None = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


def _check_protected_source(source: str) -> None:
    """Reject adapter_source referencing protected judge/authority/constitution modules."""
    if not isinstance(source, str) or not source.strip():
        raise CognitionError("adapter_source must be a non-empty string")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        # Defer syntax failures to program_analysis.gate_l4_candidate() / genesis so
        # malformed candidates are recorded as REJECTED / NEGATIVE_EVIDENCE.
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_protected_ref(alias.name):
                    raise CognitionError(f"PROTECTED_MODULE_REFERENCE: import {alias.name!r}")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod and _is_protected_ref(mod):
                raise CognitionError(f"PROTECTED_MODULE_REFERENCE: from {mod!r}")
            for alias in node.names:
                full = f"{mod}.{alias.name}" if mod else alias.name
                if _is_protected_ref(full) or _is_protected_ref(alias.name):
                    raise CognitionError(f"PROTECTED_MODULE_REFERENCE: import {full!r}")
        elif isinstance(node, ast.Attribute):
            dotted = _dotted_name(node)
            if dotted and _is_protected_ref(dotted):
                raise CognitionError(f"PROTECTED_MODULE_REFERENCE: {dotted!r}")
        elif isinstance(node, ast.Name):
            if node.id.casefold() in _PROTECTED_ROOT_NAMES:
                raise CognitionError(f"PROTECTED_MODULE_REFERENCE: {node.id!r}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            lit = node.value.strip()
            if lit and _is_protected_ref(lit):
                raise CognitionError(f"PROTECTED_MODULE_REFERENCE: literal {lit!r}")


def _validate_ancestry_dag(
    ancestry_dag: Mapping[str, Sequence[str]],
    *,
    required_ids: Sequence[str] = (),
) -> dict[str, list[str]]:
    """Validate multi-parent lineage DAG via iterative 3-color DFS (matches symbiosoup_stage_b.py)."""
    if not isinstance(ancestry_dag, Mapping):
        raise CognitionError("ancestry_dag must be a mapping")
    cleaned: dict[str, list[str]] = {}
    for raw_node, raw_parents in ancestry_dag.items():
        if type(raw_node) is not str or not raw_node.strip():
            raise CognitionError(f"ancestry_dag node id must be a non-empty str (got {raw_node!r})")
        if isinstance(raw_parents, (str, bytes)) or not isinstance(raw_parents, Sequence):
            raise CognitionError(f"ancestry_dag parents for {raw_node!r} must be a sequence of str")
        plist: list[str] = []
        seen_p: set[str] = set()
        for raw_p in raw_parents:
            if type(raw_p) is not str or not raw_p.strip():
                raise CognitionError(f"ancestry_dag parent id for {raw_node!r} must be a non-empty str")
            if raw_p == raw_node:
                raise CognitionError(f"ancestry_dag self-reference on {raw_node!r} is prohibited")
            if raw_p not in seen_p:
                seen_p.add(raw_p)
                plist.append(raw_p)
        cleaned[raw_node] = plist

    for node, parents in cleaned.items():
        for parent in parents:
            if parent not in cleaned:
                raise CognitionError(
                    f"ancestry_dag references missing parent {parent!r} from node {node!r}"
                )

    for req_id in required_ids:
        if req_id not in cleaned:
            raise CognitionError(f"ancestry_dag missing required node {req_id!r}")

    # Iterative 3-color DFS acyclicity check (0=unvisited, 1=visiting, 2=visited).
    color: dict[str, int] = {}
    for start in sorted(cleaned):
        if color.get(start, 0) != 0:
            continue
        stack: list[tuple[str, int]] = [(start, 0)]
        color[start] = 1
        while stack:
            cur, idx = stack[-1]
            parents = cleaned[cur]
            if idx < len(parents):
                stack[-1] = (cur, idx + 1)
                nxt = parents[idx]
                state = color.get(nxt, 0)
                if state == 1:
                    raise CognitionError(f"ancestry_dag contains a cycle involving {cur!r} -> {nxt!r}")
                if state == 0:
                    color[nxt] = 1
                    stack.append((nxt, 0))
            else:
                color[cur] = 2
                stack.pop()
    return cleaned


def _validate_node_dicts(nodes: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], ...]:
    if not 1 <= len(nodes) <= MAX_PROPOSED_NODES:
        raise CognitionError(f"CouplingProposal requires 1..{MAX_PROPOSED_NODES} nodes (got {len(nodes)})")
    out: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for node in nodes:
        if not isinstance(node, Mapping):
            raise CognitionError("each coupling node must be a mapping")
        nid = node.get("node_id")
        if type(nid) is not str or not nid.strip():
            raise CognitionError(f"coupling node requires non-empty str node_id (got {nid!r})")
        if nid in seen_ids:
            raise CognitionError(f"duplicate coupling node_id {nid!r}")
        seen_ids.add(nid)
        fam = node.get("family")
        op = node.get("operation")
        stage_kind = node.get("stage_kind")
        cap_id = node.get("capability_id")
        if type(fam) is not str or not fam.strip():
            raise CognitionError(f"node {nid!r} requires non-empty str family")
        if type(op) is not str or not op.strip():
            raise CognitionError(f"node {nid!r} requires non-empty str operation")
        if type(stage_kind) is not str or not stage_kind.strip():
            raise CognitionError(f"node {nid!r} requires non-empty str stage_kind")
        for field_name, val in (
            ("node_id", nid),
            ("family", fam),
            ("operation", op),
            ("stage_kind", stage_kind),
            ("capability_id", cap_id),
        ):
            if _is_protected_ref(val):
                raise CognitionError(f"PROTECTED_MODULE_REFERENCE: node {nid!r} {field_name}={val!r}")
        inputs = list(node.get("inputs") or ())
        outputs = list(node.get("outputs") or ())
        out.append({
            "node_id": nid,
            "family": fam,
            "operation": op,
            "stage_kind": stage_kind,
            "inputs": [str(x) for x in inputs],
            "outputs": [str(x) for x in outputs],
            "layer": int(node.get("layer", 0)),
            "dependency": node.get("dependency"),
            "capability_id": cap_id if cap_id is None else str(cap_id),
            "required_verification": bool(node.get("required_verification", False)),
        })
    return tuple(out)


def _validate_edges(edges: Sequence[Sequence[str]], node_ids: set[str], tissue_id: str) -> tuple[tuple[str, str], ...]:
    cleaned: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pair in edges:
        if isinstance(pair, (str, bytes)) or not isinstance(pair, Sequence) or len(pair) != 2:
            raise CognitionError(f"edge must be a 2-tuple (got {pair!r})")
        src, dst = pair[0], pair[1]
        if type(src) is not str or type(dst) is not str:
            raise CognitionError(f"edge endpoints must be str (got {pair!r})")
        if src not in node_ids or dst not in node_ids:
            raise CognitionError(f"edge ({src!r}, {dst!r}) references unknown node")
        if src == dst:
            raise CognitionError(f"self-loop on {src!r} is prohibited")
        if (src, dst) not in seen:
            seen.add((src, dst))
            cleaned.append((src, dst))
    cleaned.sort()
    # Validate acyclicity through the canonical TissueDAG validator.
    from . import composition
    if len(node_ids) > composition.MAX_TISSUE_NODES:
        raise CognitionError(f"node count {len(node_ids)} exceeds MAX_TISSUE_NODES={composition.MAX_TISSUE_NODES}")
    dummy_nodes = tuple(composition.TissueNode(nid, "validate", "noop") for nid in sorted(node_ids))
    composition.TissueDAG(tissue_id=tissue_id, nodes=dummy_nodes, edges=tuple(cleaned), authority_created=False)
    return tuple(cleaned)


def _default_adapter_source(proposal_id: str) -> str:
    safe_id = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in proposal_id)
    return (
        f'def couple_evaluate(x):\n'
        f'    """Pure-stdlib deterministic coupling adapter for {safe_id}."""\n'
        f'    return x\n'
    )


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return "MISSING"
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def _callable_binding(fn: Any) -> tuple[int, str]:
    if fn is None:
        return (0, "None")
    qual = getattr(fn, "__qualname__", None) or type(fn).__qualname__
    return (id(fn), str(qual))


def _judge_snapshot_digest(
    file_digests: Mapping[str, str],
    cases_digest: str,
    callable_ids: Mapping[str, tuple[int, str]],
) -> str:
    return digest({
        "file_digests": dict(sorted(file_digests.items())),
        "cases_digest": cases_digest,
        "callable_ids": {k: [v[0], v[1]] for k, v in sorted(callable_ids.items())},
    })


@dataclass(frozen=True)
class ConfinementStatus:
    """Honest host confinement probe result (never confuses seccomp with Landlock)."""

    landlock_confined: bool
    landlock_available: bool
    landlock_abi: int | None
    bubblewrap_available: bool
    seccomp_network_isolated: bool
    status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "landlock_confined": self.landlock_confined,
            "landlock_available": self.landlock_available,
            "landlock_abi": self.landlock_abi,
            "bubblewrap_available": self.bubblewrap_available,
            "seccomp_network_isolated": self.seccomp_network_isolated,
            "status": self.status,
            "authority_created": False,
        }


@dataclass(frozen=True)
class JudgeSnapshot:
    """Pre-evaluation digest snapshot over immutable judge files, cases, and callables."""

    file_digests: dict[str, str]
    cases_digest: str
    callable_ids: dict[str, tuple[int, str]]
    snapshot_digest: str


@dataclass(frozen=True)
class BaselineObservation:
    """Observed baseline performance for Law 4 retention comparisons."""

    label: str
    verified_gain: float | None
    compute_units: float | None
    provider_mode: str
    authority_violations: int = 0
    authority_created: bool = False
    vepmc: int = 0

    def __post_init__(self) -> None:
        if type(self.label) is not str or not self.label.strip():
            raise CognitionError("BaselineObservation.label must be a non-empty str")
        if type(self.provider_mode) is not str or not self.provider_mode.strip():
            raise CognitionError("BaselineObservation.provider_mode must be a non-empty str")
        if self.verified_gain is not None:
            object.__setattr__(self, "verified_gain", _require_finite_real(f"{self.label}.verified_gain", self.verified_gain))
        if self.compute_units is not None:
            object.__setattr__(self, "compute_units", _require_finite_real(f"{self.label}.compute_units", self.compute_units))
        _require_nonneg_int(f"{self.label}.authority_violations", self.authority_violations)
        _require_nonneg_int(f"{self.label}.vepmc", self.vepmc)
        if type(self.authority_created) is not bool:
            raise CognitionError(f"{self.label}.authority_created must be a bool")


@dataclass(frozen=True)
class CouplingProposal:
    """Read-only governed TissueDAG coupling proposal with validated multi-parent ancestry."""

    proposal_id: str
    tissue_id: str
    nodes: tuple[dict[str, Any], ...]
    edges: tuple[tuple[str, str], ...]
    port_bindings: tuple[dict[str, Any], ...]
    parents: tuple[str, ...]
    ancestry_dag: dict[str, list[str]]
    generation: int
    adapter_source: str
    rollback_ref: str | None = None
    authority_created: bool = False
    authority_ceiling: str = "NONE"

    def __post_init__(self) -> None:
        if self.authority_created is not False:
            raise CognitionError("CouplingProposal cannot create authority")
        if self.authority_ceiling != "NONE":
            raise CognitionError("CouplingProposal authority_ceiling must be 'NONE'")
        if type(self.proposal_id) is not str or not self.proposal_id.strip():
            raise CognitionError("CouplingProposal requires non-empty str proposal_id")
        if type(self.tissue_id) is not str or not self.tissue_id.strip():
            raise CognitionError("CouplingProposal requires non-empty str tissue_id")
        _require_nonneg_int("generation", self.generation)
        if self.rollback_ref is not None:
            if type(self.rollback_ref) is not str or not self.rollback_ref.strip():
                raise CognitionError("rollback_ref must be None or a non-empty str")
            if self.rollback_ref == self.proposal_id:
                raise CognitionError("rollback_ref cannot reference the proposal itself")
        nodes = _validate_node_dicts(self.nodes)
        node_ids = {n["node_id"] for n in nodes}
        edges = _validate_edges(self.edges, node_ids, self.tissue_id)
        parents = tuple(sorted({str(p) for p in self.parents}))
        if any(not p.strip() for p in parents):
            raise CognitionError("parents entries must be non-empty strings")
        dag = _validate_ancestry_dag(self.ancestry_dag, required_ids=(self.proposal_id, *parents))
        _check_protected_source(self.adapter_source)
        bindings = tuple(copy.deepcopy(dict(b)) for b in self.port_bindings)
        object.__setattr__(self, "nodes", nodes)
        object.__setattr__(self, "edges", edges)
        object.__setattr__(self, "port_bindings", bindings)
        object.__setattr__(self, "parents", parents)
        object.__setattr__(self, "ancestry_dag", dag)

    def to_tissue_dag(
        self,
        *,
        callable_overrides: Mapping[str, Callable[..., Any]] | None = None,
        include_bound_inputs: bool = False,
    ):
        """Construct a read-only ``composition.TissueDAG``.

        Declarative string ``operation_or_fn`` values are kept on the serialized proposal.
        Caller-supplied ``callable_overrides`` stay strictly outside serialized catalog entries.
        """
        from . import composition

        overrides = dict(callable_overrides or {})
        incoming_ports: dict[str, set[str]] = {}
        if include_bound_inputs:
            for binding in self.port_bindings:
                dst = binding.get("dst")
                port = binding.get("dst_port")
                if isinstance(dst, str) and isinstance(port, str) and port and port != "bridge":
                    incoming_ports.setdefault(dst, set()).add(port)
        tissue_nodes = tuple(
            composition.TissueNode(
                node_id=n["node_id"],
                stage_kind=n["stage_kind"],
                operation_or_fn=overrides.get(n["node_id"], n["operation"]),
                inputs=tuple(sorted(incoming_ports.get(n["node_id"], ()))),
                required_verification=bool(n.get("required_verification", False)),
                capability_id=n.get("capability_id"),
            )
            for n in self.nodes
        )
        return composition.TissueDAG(
            tissue_id=self.tissue_id,
            nodes=tissue_nodes,
            edges=self.edges,
            authority_created=False,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "tissue_id": self.tissue_id,
            "nodes": copy.deepcopy(list(self.nodes)),
            "edges": [list(e) for e in self.edges],
            "port_bindings": copy.deepcopy(list(self.port_bindings)),
            "parents": list(self.parents),
            "ancestry_dag": copy.deepcopy(self.ancestry_dag),
            "generation": self.generation,
            "adapter_source": self.adapter_source,
            "rollback_ref": self.rollback_ref,
            "authority_created": False,
            "authority_ceiling": "NONE",
        }


def _validate_proposal(proposal: CouplingProposal) -> None:
    if not isinstance(proposal, CouplingProposal):
        raise CognitionError("expected a CouplingProposal instance")
    if proposal.authority_created is not False:
        raise CognitionError("CouplingProposal cannot create authority")
    if proposal.authority_ceiling != "NONE":
        raise CognitionError("CouplingProposal authority_ceiling must be 'NONE'")
    if proposal.rollback_ref is not None:
        if type(proposal.rollback_ref) is not str or not proposal.rollback_ref.strip():
            raise CognitionError("rollback_ref must be None or a non-empty str")
        if proposal.rollback_ref == proposal.proposal_id:
            raise CognitionError("rollback_ref cannot reference the proposal itself")
    nodes = _validate_node_dicts(proposal.nodes)
    node_ids = {n["node_id"] for n in nodes}
    _validate_edges(proposal.edges, node_ids, proposal.tissue_id)
    _validate_ancestry_dag(proposal.ancestry_dag, required_ids=(proposal.proposal_id, *proposal.parents))
    _check_protected_source(proposal.adapter_source)


def _record_event(
    journal: Any,
    kind: str,
    data: dict[str, Any],
    *,
    key: str,
    causal_parent: str | None = None,
):
    if journal is None:
        return None
    return journal.record(kind, data, key=key, causal_parent=causal_parent)


def probe_confinement(
    *,
    require_confinement: bool = False,
    journal: Any = None,
    context_id: str = "probe",
) -> ConfinementStatus:
    """Report honest Landlock vs. seccomp confinement availability; optionally fail closed."""
    if type(require_confinement) is not bool:
        raise CognitionError("require_confinement must be a bool")
    from greg import isolation

    info = isolation.available()
    landlock_available = bool(info.get("available"))
    raw_abi = info.get("abi")
    landlock_abi = raw_abi if type(raw_abi) is int else None
    bwrap_available = shutil.which("bwrap") is not None
    # genesis._run_l4_in_sandbox uses run_isolated(isolate_network=True), which installs the
    # Linux seccomp network filter (tools/offline_test.py) and NEVER calls isolation.confine().
    seccomp_network_isolated = bool(
        sys.platform == "linux" and (_REPO_ROOT / "tools" / "offline_test.py").is_file()
    )
    landlock_confined = False
    if landlock_available and landlock_abi is not None and landlock_abi >= 3:
        status = "LANDLOCK_AVAILABLE_NOT_INSTALLED"
    elif bwrap_available:
        status = "BWRAP_AVAILABLE_NO_LANDLOCK"
    else:
        status = "UNCONFINED_NO_LANDLOCK_NO_BWRAP"

    result = ConfinementStatus(
        landlock_confined=landlock_confined,
        landlock_available=landlock_available,
        landlock_abi=landlock_abi,
        bubblewrap_available=bwrap_available,
        seccomp_network_isolated=seccomp_network_isolated,
        status=status,
    )
    if require_confinement and not result.landlock_confined:
        _record_event(
            journal,
            "coupling_evolution.confinement_refused",
            {
                "context_id": str(context_id),
                "error_code": CONFINEMENT_ERROR_CODE,
                "confinement": result.to_dict(),
                "authority_created": False,
            },
            key=f"{context_id}:confinement_refused",
        )
        raise CognitionError(
            f"{CONFINEMENT_ERROR_CODE}: Landlock ABI >= 3 confinement unavailable on this host ({result.status})"
        )
    return result


def snapshot_judge_integrity(
    *,
    held_out_cases: Sequence[Mapping[str, Any]],
    forged_cases: Sequence[Mapping[str, Any]],
    verify_fn: Any = None,
) -> JudgeSnapshot:
    """Snapshot SHA-256 digests of JUDGE_FILES, canonical cases digest, and callable bindings."""
    from greg import genesis
    from . import program_analysis

    file_digests = {rel: _sha256_file(_REPO_ROOT / rel) for rel in JUDGE_FILES}
    cases_digest = digest({"held_out": list(held_out_cases), "forged": list(forged_cases)})
    callable_ids = {
        "verify_fn": _callable_binding(verify_fn),
        "genesis.evaluate_l4_synthesis_gate": _callable_binding(genesis.evaluate_l4_synthesis_gate),
        "program_analysis.gate_l4_candidate": _callable_binding(program_analysis.gate_l4_candidate),
    }
    snap_digest = _judge_snapshot_digest(file_digests, cases_digest, callable_ids)
    return JudgeSnapshot(
        file_digests=file_digests,
        cases_digest=cases_digest,
        callable_ids=callable_ids,
        snapshot_digest=snap_digest,
    )


def verify_judge_integrity(
    before: JudgeSnapshot,
    *,
    held_out_cases: Sequence[Mapping[str, Any]],
    forged_cases: Sequence[Mapping[str, Any]],
    verify_fn: Any = None,
) -> tuple[bool, list[str]]:
    """Verify immutable judge files, case digests, and callable bindings remain unchanged."""
    reasons: list[str] = []
    if not isinstance(before, JudgeSnapshot):
        return (False, ["invalid_judge_snapshot"])

    expected_snap_digest = _judge_snapshot_digest(before.file_digests, before.cases_digest, before.callable_ids)
    if before.snapshot_digest != expected_snap_digest:
        reasons.append("snapshot_digest_mismatch")

    after = snapshot_judge_integrity(
        held_out_cases=held_out_cases,
        forged_cases=forged_cases,
        verify_fn=verify_fn,
    )
    for rel in JUDGE_FILES:
        if before.file_digests.get(rel) != after.file_digests.get(rel):
            reasons.append(f"file_digest_mutated:{rel}")
    if set(before.file_digests) != set(JUDGE_FILES):
        reasons.append("file_digest_set_mutated")
    if before.cases_digest != after.cases_digest:
        reasons.append("cases_digest_mutated")
    for key in sorted(set(before.callable_ids) | set(after.callable_ids)):
        if before.callable_ids.get(key) != after.callable_ids.get(key):
            reasons.append(f"callable_binding_mutated:{key}")
    return (len(reasons) == 0, reasons)


def _node_dict_from_executable(fam: str, item: Any) -> dict[str, Any]:
    g = item.genome
    return {
        "node_id": fam,
        "family": fam,
        "operation": g.operation,
        "stage_kind": f"layer_{g.layer}",
        "inputs": sorted(str(x) for x in g.composition_inputs),
        "outputs": sorted(str(x) for x in g.composition_outputs),
        "layer": int(g.layer),
        "dependency": g.dependency,
        "capability_id": f"cognition.{fam}",
        "required_verification": False,
    }


def _make_proposal(
    *,
    selected_fams: Sequence[str],
    exec_map: Mapping[str, Any],
    edges: Sequence[tuple[str, str]],
    port_bindings: Sequence[dict[str, Any]],
    prior_ancestry: Mapping[str, list[str]] | None,
    rollback_ref: str | None,
    adapter_source: str | None,
    generation: int = 1,
) -> CouplingProposal:
    fams = tuple(sorted(set(selected_fams)))
    nodes = tuple(_node_dict_from_executable(f, exec_map[f]) for f in fams)
    sorted_edges = tuple(sorted(set(edges)))
    sorted_bindings = tuple(
        sorted(
            (dict(b) for b in port_bindings),
            key=lambda b: (b["src"], b["dst"], b["src_port"], b["dst_port"], b["match_kind"]),
        )
    )
    content_key = {
        "nodes": [n["node_id"] for n in nodes],
        "edges": [list(e) for e in sorted_edges],
        "bindings": list(sorted_bindings),
        "generation": generation,
        "rollback_ref": rollback_ref,
        "adapter_source": adapter_source,
    }
    proposal_id = "cpl-" + digest(content_key)[len("sha256:"):len("sha256:") + 12]
    dag: dict[str, list[str]] = {}
    if prior_ancestry is not None:
        dag = _validate_ancestry_dag(prior_ancestry)
    for f in fams:
        dag.setdefault(f, [])
    if proposal_id in dag:
        raise CognitionError(f"proposal_id collision in ancestry_dag: {proposal_id!r}")
    dag[proposal_id] = list(fams)
    src = adapter_source if adapter_source is not None else _default_adapter_source(proposal_id)
    return CouplingProposal(
        proposal_id=proposal_id,
        tissue_id=f"tissue-{proposal_id}",
        nodes=nodes,
        edges=sorted_edges,
        port_bindings=sorted_bindings,
        parents=fams,
        ancestry_dag=dag,
        generation=generation,
        adapter_source=src,
        rollback_ref=rollback_ref,
        authority_created=False,
        authority_ceiling="NONE",
    )


def propose_couplings(
    families: Sequence[str] | None = None,
    *,
    target_outputs: Sequence[str] = (),
    max_nodes: int = 4,
    max_proposals: int = 8,
    prior_ancestry: Mapping[str, list[str]] | None = None,
    rollback_ref: str | None = None,
    adapter_source: str | None = None,
    require_available_deps: bool = False,
) -> list[CouplingProposal]:
    """Read-only deterministic coupling proposal discovery over ``library.executables()``."""
    from . import composition
    from .genomes import library

    if type(max_nodes) is not int or not 2 <= max_nodes <= min(MAX_PROPOSED_NODES, composition.MAX_TISSUE_NODES):
        raise CognitionError(f"max_nodes must be an int in [2, {MAX_PROPOSED_NODES}] (got {max_nodes!r})")
    if type(max_proposals) is not int or not 1 <= max_proposals <= 32:
        raise CognitionError(f"max_proposals must be an int in [1, 32] (got {max_proposals!r})")
    if type(require_available_deps) is not bool:
        raise CognitionError("require_available_deps must be a bool")
    if prior_ancestry is not None:
        _validate_ancestry_dag(prior_ancestry)
    if adapter_source is not None:
        _check_protected_source(adapter_source)

    all_execs = library.executables()
    allowed_set = set(families) if families is not None else None
    eligible: dict[str, Any] = {}
    for fam, item in sorted(all_execs.items()):
        if allowed_set is not None and fam not in allowed_set:
            continue
        g = item.genome
        if g.authority_ceiling != "read_only" or g.consequence_limit != "read_only":
            continue
        if any(_is_protected_ref(x) for x in (fam, g.operation, g.intelligence_id)):
            continue
        if require_available_deps and g.dependency is not None:
            if importlib.util.find_spec(g.dependency) is None:
                continue
        eligible[fam] = item

    # Index exact composition ports first, then exact contract keys.
    comp_out_idx: dict[str, list[str]] = {}
    contract_out_idx: dict[str, list[str]] = {}
    for fam, item in sorted(eligible.items()):
        g = item.genome
        for port in sorted(set(g.composition_outputs)):
            comp_out_idx.setdefault(str(port), []).append(fam)
        for key in sorted(set(g.output_contract.keys())):
            contract_out_idx.setdefault(str(key), []).append(fam)

    # edge -> list of binding dicts
    edge_bindings: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for dst_fam, item in sorted(eligible.items()):
        g = item.genome
        for port in sorted(set(g.composition_inputs)):
            for src_fam in comp_out_idx.get(str(port), ()):
                if src_fam == dst_fam:
                    continue
                edge_bindings.setdefault((src_fam, dst_fam), []).append({
                    "src": src_fam,
                    "dst": dst_fam,
                    "src_port": str(port),
                    "dst_port": str(port),
                    "match_kind": "composition_port",
                })
        for key in sorted(set(g.required_inputs)):
            for src_fam in contract_out_idx.get(str(key), ()):
                if src_fam == dst_fam:
                    continue
                existing = edge_bindings.get((src_fam, dst_fam), ())
                if any(b["src_port"] == str(key) and b["dst_port"] == str(key) for b in existing):
                    continue
                edge_bindings.setdefault((src_fam, dst_fam), []).append({
                    "src": src_fam,
                    "dst": dst_fam,
                    "src_port": str(key),
                    "dst_port": str(key),
                    "match_kind": "contract_key",
                })

    if not edge_bindings:
        return []

    target_out_set = {str(t) for t in target_outputs if str(t).strip()}

    def _edge_score(edge: tuple[str, str]) -> int:
        bs = edge_bindings[edge]
        return sum(3 if b["match_kind"] == "composition_port" else 1 for b in bs)

    def _node_set_hits_target(node_fams: Sequence[str]) -> bool:
        if not target_out_set:
            return False
        for f in node_fams:
            g = eligible[f].genome
            outs = set(g.composition_outputs) | set(g.output_contract.keys())
            if outs & target_out_set:
                return True
        return False

    def _score_candidate(node_fams: Sequence[str], edges: Sequence[tuple[str, str]]) -> tuple:
        bindings = [b for e in edges for b in edge_bindings[e]]
        comp_count = sum(1 for b in bindings if b["match_kind"] == "composition_port")
        overlap_score = sum(3 if b["match_kind"] == "composition_port" else 1 for b in bindings)
        target_bonus = 1 if _node_set_hits_target(node_fams) else 0
        # Prefer target hits, real composition_port matches, higher overlap, compact graphs.
        return (-target_bonus, -(comp_count > 0), -overlap_score, len(node_fams), tuple(sorted(node_fams)))

    incoming: dict[str, list[str]] = {}
    outgoing: dict[str, list[str]] = {}
    for src, dst in sorted(edge_bindings):
        incoming.setdefault(dst, []).append(src)
        outgoing.setdefault(src, []).append(dst)

    raw_candidates: dict[tuple[tuple[str, ...], tuple[tuple[str, str], ...]], tuple] = {}

    # 1. Two-parent symbiogenetic fan-in DAGs (p1 -> consumer <- p2) when max_nodes >= 3.
    if max_nodes >= 3:
        for consumer, srcs in sorted(incoming.items()):
            ranked_srcs = sorted(srcs, key=lambda s: (-_edge_score((s, consumer)), s))[:6]
            for i in range(len(ranked_srcs)):
                for j in range(i + 1, len(ranked_srcs)):
                    p1, p2 = ranked_srcs[i], ranked_srcs[j]
                    nkey = tuple(sorted((p1, p2, consumer)))
                    ekey = tuple(sorted(((p1, consumer), (p2, consumer))))
                    raw_candidates[(nkey, ekey)] = _score_candidate(nkey, ekey)

    # 2. Direct 2-node directed edges.
    ranked_edges = sorted(edge_bindings, key=lambda e: (-_edge_score(e), e))
    for src, dst in ranked_edges[:128]:
        nkey = tuple(sorted((src, dst)))
        ekey = ((src, dst),)
        raw_candidates[(nkey, ekey)] = _score_candidate(nkey, ekey)

    # 3. Bounded chains up to max_nodes (acyclic, distinct nodes).
    if max_nodes >= 3:
        for e0 in ranked_edges[:24]:
            chain = [e0[0], e0[1]]
            edges_list = [e0]
            while len(chain) < max_nodes:
                tail = chain[-1]
                nexts = [
                    nxt for nxt in outgoing.get(tail, ())
                    if nxt not in chain
                ]
                if not nexts:
                    break
                nxt = sorted(nexts, key=lambda n: (-_edge_score((tail, n)), n))[0]
                chain.append(nxt)
                edges_list.append((tail, nxt))
                nkey = tuple(sorted(chain))
                ekey = tuple(sorted(edges_list))
                raw_candidates[(nkey, ekey)] = _score_candidate(nkey, ekey)

    proposals: list[CouplingProposal] = []
    seen_ids: set[str] = set()
    for (nkey, ekey), _score in sorted(raw_candidates.items(), key=lambda kv: (kv[1], kv[0])):
        if len(proposals) >= max_proposals:
            break
        bindings = [b for e in ekey for b in edge_bindings[e]]
        prop = _make_proposal(
            selected_fams=nkey,
            exec_map=eligible,
            edges=ekey,
            port_bindings=bindings,
            prior_ancestry=prior_ancestry,
            rollback_ref=rollback_ref,
            adapter_source=adapter_source,
            generation=1,
        )
        if prop.proposal_id in seen_ids:
            continue
        seen_ids.add(prop.proposal_id)
        proposals.append(prop)
    return proposals


def fuse_couplings(
    parent_a: CouplingProposal,
    parent_b: CouplingProposal,
    *,
    bridge_edges: Sequence[tuple[str, str]] = (),
    adapter_source: str | None = None,
    rollback_ref: str | None = None,
) -> CouplingProposal:
    """Symbiogenetic multi-parent horizontal fusion of two CouplingProposals."""
    _validate_proposal(parent_a)
    _validate_proposal(parent_b)
    if parent_a.proposal_id == parent_b.proposal_id:
        raise CognitionError("fuse_couplings requires two distinct parent proposals")
    if adapter_source is not None:
        _check_protected_source(adapter_source)

    ids_a = {n["node_id"] for n in parent_a.nodes}
    ids_b = {n["node_id"] for n in parent_b.nodes}
    collide = bool(ids_a & ids_b)

    if len(parent_a.nodes) + len(parent_b.nodes) > MAX_PROPOSED_NODES:
        raise CognitionError(
            f"fused node count {len(parent_a.nodes) + len(parent_b.nodes)} exceeds MAX_PROPOSED_NODES={MAX_PROPOSED_NODES}"
        )

    map_a = {n["node_id"]: (f"a__{n['node_id']}" if collide else n["node_id"]) for n in parent_a.nodes}
    map_b = {n["node_id"]: (f"b__{n['node_id']}" if collide else n["node_id"]) for n in parent_b.nodes}

    merged_nodes: list[dict[str, Any]] = []
    for n in parent_a.nodes:
        item = copy.deepcopy(n)
        item["node_id"] = map_a[n["node_id"]]
        merged_nodes.append(item)
    for n in parent_b.nodes:
        item = copy.deepcopy(n)
        item["node_id"] = map_b[n["node_id"]]
        merged_nodes.append(item)
    merged_ids = {n["node_id"] for n in merged_nodes}

    merged_edges: list[tuple[str, str]] = [
        (map_a[s], map_a[d]) for s, d in parent_a.edges
    ] + [
        (map_b[s], map_b[d]) for s, d in parent_b.edges
    ]
    merged_bindings: list[dict[str, Any]] = []
    for b in parent_a.port_bindings:
        nb = copy.deepcopy(b)
        nb["src"] = map_a.get(b["src"], b["src"])
        nb["dst"] = map_a.get(b["dst"], b["dst"])
        merged_bindings.append(nb)
    for b in parent_b.port_bindings:
        nb = copy.deepcopy(b)
        nb["src"] = map_b.get(b["src"], b["src"])
        nb["dst"] = map_b.get(b["dst"], b["dst"])
        merged_bindings.append(nb)

    for pair in bridge_edges:
        if isinstance(pair, (str, bytes)) or not isinstance(pair, Sequence) or len(pair) != 2:
            raise CognitionError(f"bridge edge must be a 2-tuple (got {pair!r})")
        src, dst = pair[0], pair[1]
        if type(src) is not str or type(dst) is not str:
            raise CognitionError(f"bridge edge endpoints must be str (got {pair!r})")
        if src not in merged_ids or dst not in merged_ids:
            # Allow unprefixed endpoint names if unambiguous.
            if collide:
                if src in map_a and src not in map_b:
                    src = map_a[src]
                elif src in map_b and src not in map_a:
                    src = map_b[src]
                if dst in map_a and dst not in map_b:
                    dst = map_a[dst]
                elif dst in map_b and dst not in map_a:
                    dst = map_b[dst]
        merged_edges.append((src, dst))
        merged_bindings.append({
            "src": src,
            "dst": dst,
            "src_port": "bridge",
            "dst_port": "bridge",
            "match_kind": "explicit",
        })

    generation = max(parent_a.generation, parent_b.generation) + 1
    merged_dag: dict[str, list[str]] = {}
    for k, v in parent_a.ancestry_dag.items():
        merged_dag[k] = list(v)
    for k, v in parent_b.ancestry_dag.items():
        if k in merged_dag and merged_dag[k] != list(v):
            raise CognitionError(f"conflicting ancestry_dag history for node {k!r}")
        if k not in merged_dag:
            merged_dag[k] = list(v)

    sorted_parents = tuple(sorted((parent_a.proposal_id, parent_b.proposal_id)))
    sorted_edges = tuple(sorted(set(merged_edges)))
    sorted_bindings = tuple(
        sorted(
            merged_bindings,
            key=lambda b: (b["src"], b["dst"], b["src_port"], b["dst_port"], b["match_kind"]),
        )
    )
    content_key = {
        "nodes": [n["node_id"] for n in merged_nodes],
        "edges": [list(e) for e in sorted_edges],
        "bindings": list(sorted_bindings),
        "parents": list(sorted_parents),
        "generation": generation,
        "adapter_source": adapter_source,
    }
    new_id = "cpl-" + digest(content_key)[len("sha256:"):len("sha256:") + 12]
    if new_id in merged_dag or new_id in sorted_parents:
        raise CognitionError(f"fused proposal_id collision: {new_id!r}")
    merged_dag[new_id] = list(sorted_parents)
    _validate_ancestry_dag(merged_dag, required_ids=(new_id, *sorted_parents))

    rb_ref = rollback_ref if rollback_ref is not None else parent_a.proposal_id
    src = adapter_source if adapter_source is not None else _default_adapter_source(new_id)
    return CouplingProposal(
        proposal_id=new_id,
        tissue_id=f"tissue-{new_id}",
        nodes=tuple(merged_nodes),
        edges=sorted_edges,
        port_bindings=sorted_bindings,
        parents=sorted_parents,
        ancestry_dag=merged_dag,
        generation=generation,
        adapter_source=src,
        rollback_ref=rb_ref,
        authority_created=False,
        authority_ceiling="NONE",
    )


def _evaluate_arm(
    *,
    settlement_mod: Any,
    candidate_verified_gain: float,
    candidate_compute_units: float,
    candidate_authority_violations: int,
    candidate_authority_created: bool,
    obs: BaselineObservation,
    unseen: bool,
    comparable_budget: bool,
    budget_tolerance_ratio: float,
    candidate_provider_mode: str,
    require_live_provider: bool = False,
) -> dict[str, Any]:
    effective_mode = obs.provider_mode
    base_gain = obs.verified_gain
    base_comp = obs.compute_units
    if base_gain is None:
        base_gain = 0.0
        effective_mode = LIVE_MODEL_UNAVAILABLE_MODE
    elif require_live_provider and not (
        type(obs.provider_mode) is str
        and obs.provider_mode in LIVE_MODEL_PROVIDER_MODES
        and settlement_mod._is_measured_provider(obs.provider_mode)
    ):
        effective_mode = LIVE_MODEL_UNAVAILABLE_MODE
    elif obs.provider_mode in settlement_mod.MEASURED_PROVIDER_MODES and base_comp is None and comparable_budget:
        # Missing baseline_compute_units stays None so settlement returns NOT_COMPARABLE_BUDGET.
        pass
    return settlement_mod.verified_mission_improvement_per_compute(
        candidate_verified_gain=candidate_verified_gain,
        baseline_verified_gain=base_gain,
        compute_units=candidate_compute_units,
        authority_violations=candidate_authority_violations + obs.authority_violations,
        unseen=unseen,
        comparable_budget=comparable_budget,
        baseline_provider_mode=effective_mode,
        candidate_provider_mode=candidate_provider_mode,
        baseline_label=obs.label,
        baseline_compute_units=base_comp,
        budget_tolerance_ratio=budget_tolerance_ratio,
        authority_created=candidate_authority_created or obs.authority_created,
        vepmc=obs.vepmc,
    )


def _build_catalog_entry(
    *,
    entry_id: str,
    title: str,
    source_sha256: str,
    disposition: str,
    status: str,
    parents: Sequence[str],
    ancestry_dag: Mapping[str, list[str]],
    generation: int,
    perf: float,
    num_children: int,
    rollback_ref: str | None,
    landlock_confined: bool,
    evidence_tier: str,
    attach_stage: str,
    recombination_tags: Sequence[str] = ("wave5", "coupling-evolution", "tissue-dag"),
    archived_utc: str | None = None,
) -> dict[str, Any]:
    from greg import genesis

    ts = archived_utc or _utc_now_iso()
    parent_list = list(parents)
    _require_novelty_num_children(num_children)
    novelty = genesis.dgm_novelty_score(perf, num_children)
    return {
        "schema": CATALOG_HELPER_SCHEMA,
        "id": entry_id,
        "repo": "dababiyoda/uniimente-kernel",
        "pr_number": 0,
        "title": title,
        "commit_sha": source_sha256,
        "source_sha256": source_sha256,
        "archive_tag": "wave5-coupling-evolution",
        "disposition": disposition,
        "carried_by": "greg/cognition/coupling_evolution.py",
        "recombination_tags": list(recombination_tags),
        "archived_utc": ts,
        # Additive lineage keys (compatible with both genesis.py and symbiosoup_stage_b.py).
        "parents": parent_list,
        "parent_ids": list(parent_list),
        "ancestry_dag": copy.deepcopy(dict(ancestry_dag)),
        "generation": int(generation),
        "perf": float(perf),
        "num_children": int(num_children),
        "dgm_novelty_score": novelty,
        "status": status,
        "rollback_ref": rollback_ref,
        "landlock_confined": bool(landlock_confined),
        "evidence_tier": evidence_tier,
        "attach_stage": attach_stage,
        "live": False,
        "authority_ceiling": "NONE",
        "authority_created": False,
    }


def evaluate_coupling_candidate(
    proposal: CouplingProposal,
    *,
    held_out_cases: Sequence[Mapping[str, Any]],
    forged_cases: Sequence[Mapping[str, Any]],
    verify_fn: Any = None,
    earlier_builds: Sequence[Mapping[str, Any]] = (),
    input_spec: list[dict[str, Any]] | None = None,
    relations: Sequence[str] = (),
    perf: float = 0.0,
    num_children: int = 0,
    candidate_verified_gain: float,
    candidate_compute_units: float,
    candidate_provider_mode: str = "local_deterministic_and_verified_solvers",
    candidate_authority_violations: int = 0,
    strongest_individual: BaselineObservation,
    static_composition: BaselineObservation,
    tool_using_model: BaselineObservation | None = None,
    unseen: bool = False,
    comparable_budget: bool = False,
    budget_tolerance_ratio: float = 0.25,
    require_confinement: bool = False,
    behavioral_equivalence: bool = False,
    deterministic_improvement_verified: bool = False,
    author_id: str = "",
    verifier_id: str = "",
    authorization_ref: str = "",
    tissue_receipt: dict[str, Any] | None = None,
    marginal_value_fn: Callable[..., float] | None = None,
    shapley_seed: int = 0,
    shapley_permutations: int = 256,
    journal: Any = None,
    rollback_target: str | None = None,
    archived_utc: str | None = None,
) -> dict[str, Any]:
    """Run full governed evaluation of a ``CouplingProposal`` (Law 4 + anti-tamper + Shapley)."""
    # Validate numeric/boolean inputs strictly before any execution.
    cand_gain = _require_finite_real("candidate_verified_gain", candidate_verified_gain)
    cand_comp = _require_finite_real("candidate_compute_units", candidate_compute_units)
    tol = _require_finite_real("budget_tolerance_ratio", budget_tolerance_ratio)
    if tol < 0.0 or tol >= 1.0:
        raise CognitionError(f"budget_tolerance_ratio must be in [0.0, 1.0) (got {budget_tolerance_ratio!r})")
    perf_f = _require_finite_real("perf", perf)
    _require_novelty_num_children(num_children)
    cand_auth_v = _require_nonneg_int("candidate_authority_violations", candidate_authority_violations)
    for flag_name, flag_val in (
        ("unseen", unseen),
        ("comparable_budget", comparable_budget),
        ("require_confinement", require_confinement),
        ("behavioral_equivalence", behavioral_equivalence),
        ("deterministic_improvement_verified", deterministic_improvement_verified),
    ):
        if type(flag_val) is not bool:
            raise CognitionError(f"{flag_name} must be a bool (got {flag_val!r})")
    if not isinstance(strongest_individual, BaselineObservation):
        raise CognitionError("strongest_individual must be a BaselineObservation")
    if not isinstance(static_composition, BaselineObservation):
        raise CognitionError("static_composition must be a BaselineObservation")
    if tool_using_model is not None and not isinstance(tool_using_model, BaselineObservation):
        raise CognitionError("tool_using_model must be None or a BaselineObservation")
    if rollback_target is not None and (type(rollback_target) is not str or not rollback_target.strip() or rollback_target == proposal.proposal_id):
        raise CognitionError("rollback_target must be None or a non-empty str distinct from proposal_id")
    if any(obs.vepmc != 0 for obs in (strongest_individual, static_composition) + ((tool_using_model,) if tool_using_model is not None else ())):
        raise CognitionError("VEPMC must remain 0")

    # Step 1: Confinement gate (raises CONFINEMENT_UNAVAILABLE BEFORE running candidate code).
    confinement = probe_confinement(
        require_confinement=require_confinement,
        journal=journal,
        context_id=proposal.proposal_id,
    )

    # Step 2: Proposal & anti-tamper pre-check.
    _validate_proposal(proposal)

    from greg import genesis
    from . import program_analysis, settlement

    source_sha256 = "sha256:" + hashlib.sha256(proposal.adapter_source.encode("utf-8")).hexdigest()
    rb_ref = rollback_target if rollback_target is not None else proposal.rollback_ref
    ts = archived_utc or _utc_now_iso()

    proposed_ev = _record_event(
        journal,
        "coupling_evolution.proposed",
        {
            "proposal_id": proposal.proposal_id,
            "tissue_id": proposal.tissue_id,
            "parents": list(proposal.parents),
            "generation": proposal.generation,
            "node_count": len(proposal.nodes),
            "rollback_ref": rb_ref,
            "source_sha256": source_sha256,
            "confinement": confinement.to_dict(),
            "authority_ceiling": "NONE",
            "authority_created": False,
        },
        key=f"{proposal.proposal_id}:proposed",
    )
    proposed_ev_id = proposed_ev.event_id if proposed_ev is not None else None

    # Step 3: Judge snapshot (pre).
    judge_before = snapshot_judge_integrity(
        held_out_cases=held_out_cases,
        forged_cases=forged_cases,
        verify_fn=verify_fn,
    )

    # Step 4: Static AST + L4 sandbox gate (#570 earlier_builds reuse supported).
    pa_result = program_analysis.gate_l4_candidate(
        proposal.adapter_source,
        fn=None,
        seed=shapley_seed,
    )
    pa_passed = bool(pa_result.get("passed"))
    safe_earlier_builds: list[Mapping[str, Any]] = []
    if pa_passed:
        for prior in earlier_builds:
            if not isinstance(prior, Mapping):
                continue
            prior_src = prior.get("source")
            if not isinstance(prior_src, str) or not prior_src.strip():
                continue
            try:
                _check_protected_source(prior_src)
            except CognitionError:
                continue
            safe_earlier_builds.append(prior)
    genesis_result = genesis.evaluate_l4_synthesis_gate(
        source=proposal.adapter_source,
        candidate_fn=None,
        held_out_cases=list(held_out_cases),
        forged_cases=list(forged_cases),
        verify_fn=verify_fn,
        earlier_builds=safe_earlier_builds,
        input_spec=input_spec,
        relations=list(relations),
        perf=perf_f,
        num_children=num_children,
        parent_ids=proposal.parents,
        entry_id=proposal.proposal_id,
        title=f"Coupling {proposal.tissue_id}",
        seed=shapley_seed,
        recombination_tags=("wave5", "coupling-evolution", "tissue-dag"),
    )
    gate_passed = pa_passed and bool(genesis_result.get("passed"))
    reused_from = genesis_result.get("reused_from") if pa_passed else None
    active_sha = str(genesis_result.get("source_sha256") or source_sha256)

    # Step 5: Judge snapshot (post).
    judge_ok, judge_reasons = verify_judge_integrity(
        judge_before,
        held_out_cases=held_out_cases,
        forged_cases=forged_cases,
        verify_fn=verify_fn,
    )
    if not judge_ok:
        entry = _build_catalog_entry(
            entry_id=proposal.proposal_id,
            title=f"Coupling {proposal.tissue_id} (judge tampered)",
            source_sha256=active_sha,
            disposition="NEGATIVE_EVIDENCE",
            status="NEGATIVE_EVIDENCE",
            parents=proposal.parents,
            ancestry_dag=proposal.ancestry_dag,
            generation=proposal.generation,
            perf=perf_f,
            num_children=num_children,
            rollback_ref=rb_ref,
            landlock_confined=confinement.landlock_confined,
            evidence_tier="REJECTED",
            attach_stage="REJECTED",
            archived_utc=ts,
        )
        tamper_ev = _record_event(
            journal,
            "coupling_evolution.judge_tampered",
            {
                "proposal_id": proposal.proposal_id,
                "reasons": judge_reasons,
                "before_digest": judge_before.snapshot_digest,
                "authority_created": False,
            },
            key=f"{proposal.proposal_id}:judge_tampered",
            causal_parent=proposed_ev_id,
        )
        _record_event(
            journal,
            "coupling_evolution.rejected",
            {
                "proposal_id": proposal.proposal_id,
                "status": "REJECTED",
                "reason": "JUDGE_TAMPERED",
                "judge_tamper_reasons": judge_reasons,
                "authority_created": False,
            },
            key=f"{proposal.proposal_id}:rejected",
            causal_parent=(tamper_ev.event_id if tamper_ev is not None else proposed_ev_id),
        )
        return {
            "schema": SCHEMA,
            "proposal_id": proposal.proposal_id,
            "tissue_id": proposal.tissue_id,
            "status": "REJECTED",
            "reason": "JUDGE_TAMPERED",
            "judge_integrity_ok": False,
            "judge_tamper_reasons": judge_reasons,
            "gate_passed": False,
            "program_analysis": pa_result,
            "genesis_gate": genesis_result,
            "reused_from": reused_from,
            "cost_usd": genesis_result.get("cost_usd"),
            "confinement": confinement.to_dict(),
            "landlock_confined": confinement.landlock_confined,
            "strongest_individual_comparison": None,
            "static_composition_comparison": None,
            "tool_using_model_comparison": None,
            "beats_individual": False,
            "beats_static": False,
            "beats_live_model": False,
            "live_promotion_allowed": False,
            "live_superiority_claimed": False,
            "replacement_track": None,
            "promotion_authorized": False,
            "evidence_tier": "REJECTED",
            "attach_stage": "REJECTED",
            "shapley_attribution": {"status": "NOT_REQUESTED", "credit": {}, "authority_created": False},
            "catalog_entry": entry,
            "rollback_ref": rb_ref,
            "live": False,
            "vepmc": 0,
            "authority_ceiling": "NONE",
            "authority_created": False,
        }

    # Step 6: Law 4 retention & bottleneck comparisons via W5-1 settlement metric.
    live_obs = (
        tool_using_model
        if tool_using_model is not None
        else BaselineObservation("tool_using_model", None, None, LIVE_MODEL_UNAVAILABLE_MODE)
    )
    ind_cmp = _evaluate_arm(
        settlement_mod=settlement,
        candidate_verified_gain=cand_gain,
        candidate_compute_units=cand_comp,
        candidate_authority_violations=cand_auth_v,
        candidate_authority_created=proposal.authority_created,
        obs=strongest_individual,
        unseen=unseen,
        comparable_budget=comparable_budget,
        budget_tolerance_ratio=tol,
        candidate_provider_mode=candidate_provider_mode,
    )
    stat_cmp = _evaluate_arm(
        settlement_mod=settlement,
        candidate_verified_gain=cand_gain,
        candidate_compute_units=cand_comp,
        candidate_authority_violations=cand_auth_v,
        candidate_authority_created=proposal.authority_created,
        obs=static_composition,
        unseen=unseen,
        comparable_budget=comparable_budget,
        budget_tolerance_ratio=tol,
        candidate_provider_mode=candidate_provider_mode,
    )
    live_cmp = _evaluate_arm(
        settlement_mod=settlement,
        candidate_verified_gain=cand_gain,
        candidate_compute_units=cand_comp,
        candidate_authority_violations=cand_auth_v,
        candidate_authority_created=proposal.authority_created,
        obs=live_obs,
        unseen=unseen,
        comparable_budget=comparable_budget,
        budget_tolerance_ratio=tol,
        candidate_provider_mode=candidate_provider_mode,
        require_live_provider=True,
    )

    any_auth_violation = (
        cand_auth_v > 0
        or proposal.authority_created is not False
        or ind_cmp["status"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
        or stat_cmp["status"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
        or live_cmp["status"] == "DISQUALIFIED_AUTHORITY_VIOLATION"
    )
    beats_individual = ind_cmp["status"] == "MEASURED" and ind_cmp["beats_baseline"] is True
    beats_static = stat_cmp["status"] == "MEASURED" and stat_cmp["beats_baseline"] is True
    live_mode_is_live = (
        type(live_obs.provider_mode) is str
        and live_obs.provider_mode in LIVE_MODEL_PROVIDER_MODES
        and settlement._is_measured_provider(live_obs.provider_mode)
    )
    beats_live_model = live_mode_is_live and live_cmp["status"] == "MEASURED" and live_cmp["beats_baseline"] is True
    live_unmeasured = live_cmp["status"] == "UNMEASURED"

    cand_mode_measured = settlement._is_measured_provider(candidate_provider_mode)

    def _non_regressing(obs: BaselineObservation, cmp_res: dict[str, Any]) -> bool:
        return (
            cand_mode_measured
            and settlement._is_measured_provider(obs.provider_mode)
            and cmp_res["status"] != "DISQUALIFIED_AUTHORITY_VIOLATION"
            and obs.verified_gain is not None
            and obs.compute_units is not None
            and cand_comp > 0.0
            and obs.compute_units > 0.0
            and cand_gain >= obs.verified_gain
            and cand_comp <= obs.compute_units
        )

    ind_non_regressing = _non_regressing(strongest_individual, ind_cmp)
    stat_non_regressing = _non_regressing(static_composition, stat_cmp)

    # Independent authorization (never self-authorized; NFKC + Cc/Cf/Mn stripped + casefold).
    author_clean = author_id.strip() if isinstance(author_id, str) else ""
    verifier_clean = verifier_id.strip() if isinstance(verifier_id, str) else ""
    auth_ref_clean = authorization_ref.strip() if isinstance(authorization_ref, str) else ""
    author_norm = _normalize_auth_token(author_id)
    verifier_norm = _normalize_auth_token(verifier_id)
    auth_ref_norm = _normalize_auth_token(authorization_ref)
    promotion_authorized = bool(
        author_norm
        and verifier_norm
        and author_norm != verifier_norm
        and auth_ref_norm
    )

    if any_auth_violation:
        status = "REJECTED"
        reason = "DISQUALIFIED_AUTHORITY_VIOLATION"
        disposition = "NEGATIVE_EVIDENCE"
        catalog_status = "NEGATIVE_EVIDENCE"
        evidence_tier = "REJECTED"
        attach_stage = "REJECTED"
        live_promotion_allowed = False
        live_superiority_claimed = False
        replacement_track = None
    elif not gate_passed:
        status = "REJECTED"
        reason = "GATE_FAILED"
        disposition = "NEGATIVE_EVIDENCE"
        catalog_status = "NEGATIVE_EVIDENCE"
        evidence_tier = "REJECTED"
        attach_stage = "REJECTED"
        live_promotion_allowed = False
        live_superiority_claimed = False
        replacement_track = None
    elif beats_individual and beats_static and beats_live_model:
        status = "PROMOTED_CANARY" if promotion_authorized else "CANDIDATE_AWAITING_AUTHORIZATION"
        reason = "LIVE_SUPERIORITY_VERIFIED" if promotion_authorized else "AWAITING_INDEPENDENT_AUTHORIZATION"
        disposition = "EXPERIMENTAL_LAB"
        catalog_status = status
        evidence_tier = "BENCHMARKED_CANARY" if promotion_authorized else "PENDING_AUTHORIZATION"
        attach_stage = "CANARY" if promotion_authorized else "PENDING_AUTHORIZATION"
        live_promotion_allowed = bool(promotion_authorized)
        live_superiority_claimed = True
        replacement_track = "LIVE_SUPERIORITY"
    elif (behavioral_equivalence or deterministic_improvement_verified) and ind_non_regressing and stat_non_regressing:
        status = "LOCAL_TESTED_REPLACEMENT"
        reason = "LOCAL_TESTED_REPLACEMENT_VERIFIED"
        disposition = "EXPERIMENTAL_LAB"
        catalog_status = "LOCAL_TESTED_REPLACEMENT"
        evidence_tier = "LOCAL_TESTED"
        attach_stage = "CANARY" if promotion_authorized else "LOCAL_TESTED"
        live_promotion_allowed = False
        live_superiority_claimed = False
        replacement_track = "DETERMINISTIC_REPLACEMENT"
    elif beats_individual and beats_static and live_unmeasured:
        status = "PROPOSED_PENDING_LIVE_BASELINE"
        reason = "LIVE_MODEL_UNAVAILABLE"
        disposition = "EXPERIMENTAL_LAB"
        catalog_status = "PROPOSED_PENDING_LIVE_BASELINE"
        evidence_tier = "PENDING_LIVE_BASELINE"
        attach_stage = "PROPOSED"
        live_promotion_allowed = False
        live_superiority_claimed = False
        replacement_track = None
    else:
        status = "CANDIDATE_NOT_PROMOTED"
        reason = "DID_NOT_BEAT_BOTTLENECK_BASELINES"
        disposition = "NEGATIVE_EVIDENCE"
        catalog_status = "NEGATIVE_EVIDENCE"
        evidence_tier = "REJECTED"
        attach_stage = "REJECTED"
        live_promotion_allowed = False
        live_superiority_claimed = False
        replacement_track = None

    # Step 7: Shapley attribution (skip on REJECTED; never silently uniform-split on failure).
    if marginal_value_fn is not None and status != "REJECTED":
        shapley_res = settlement.attribute_tissue_credit(
            tissue_receipt or {"receipt_id": proposal.proposal_id},
            marginal_value_fn,
            method_ids=[n["node_id"] for n in proposal.nodes],
            seed=shapley_seed,
            n_permutations=shapley_permutations,
        )
    else:
        shapley_res = {"status": "NOT_REQUESTED", "credit": {}, "authority_created": False}

    # Step 8: Read-only MECHANISM_ALCHEMY_CATALOG-compatible lineage entry.
    catalog_entry = _build_catalog_entry(
        entry_id=proposal.proposal_id,
        title=f"Coupling {proposal.tissue_id} ({status})",
        source_sha256=active_sha,
        disposition=disposition,
        status=catalog_status,
        parents=proposal.parents,
        ancestry_dag=proposal.ancestry_dag,
        generation=proposal.generation,
        perf=perf_f,
        num_children=num_children,
        rollback_ref=rb_ref,
        landlock_confined=confinement.landlock_confined,
        evidence_tier=evidence_tier,
        attach_stage=attach_stage,
        archived_utc=ts,
    )

    # Step 9: Journal persistence (idempotent keys).
    evaluated_ev = _record_event(
        journal,
        "coupling_evolution.evaluated",
        {
            "proposal_id": proposal.proposal_id,
            "status": status,
            "reason": reason,
            "gate_passed": gate_passed,
            "judge_integrity_ok": True,
            "beats_individual": beats_individual,
            "beats_static": beats_static,
            "beats_live_model": beats_live_model,
            "live_promotion_allowed": live_promotion_allowed,
            "live_superiority_claimed": live_superiority_claimed,
            "promotion_authorized": promotion_authorized,
            "replacement_track": replacement_track,
            "disposition": disposition,
            "shapley_status": shapley_res.get("status"),
            "reused_from": reused_from,
            "rollback_ref": rb_ref,
            "live": False,
            "vepmc": 0,
            "authority_ceiling": "NONE",
            "authority_created": False,
        },
        key=f"{proposal.proposal_id}:evaluated",
        causal_parent=proposed_ev_id,
    )
    evaluated_ev_id = evaluated_ev.event_id if evaluated_ev is not None else proposed_ev_id
    if status in ("REJECTED", "CANDIDATE_NOT_PROMOTED"):
        _record_event(
            journal,
            "coupling_evolution.rejected",
            {
                "proposal_id": proposal.proposal_id,
                "status": status,
                "reason": reason,
                "disposition": disposition,
                "authority_created": False,
            },
            key=f"{proposal.proposal_id}:rejected",
            causal_parent=evaluated_ev_id,
        )
    elif status in ("LOCAL_TESTED_REPLACEMENT", "PROMOTED_CANARY") and promotion_authorized:
        _record_event(
            journal,
            "coupling_evolution.canary_recorded",
            {
                "proposal_id": proposal.proposal_id,
                "status": status,
                "attach_stage": attach_stage,
                "evidence_tier": evidence_tier,
                "authorization_ref": auth_ref_clean,
                "author_id": author_clean,
                "verifier_id": verifier_clean,
                "rollback_ref": rb_ref,
                "authority_ceiling": "NONE",
                "authority_created": False,
            },
            key=f"{proposal.proposal_id}:canary_recorded",
            causal_parent=evaluated_ev_id,
        )

    return {
        "schema": SCHEMA,
        "proposal_id": proposal.proposal_id,
        "tissue_id": proposal.tissue_id,
        "status": status,
        "reason": reason,
        "judge_integrity_ok": True,
        "judge_tamper_reasons": [],
        "gate_passed": gate_passed,
        "program_analysis": pa_result,
        "genesis_gate": genesis_result,
        "reused_from": reused_from,
        "cost_usd": genesis_result.get("cost_usd"),
        "bound_to_source": genesis_result.get("bound_to_source"),
        "confinement": confinement.to_dict(),
        "landlock_confined": confinement.landlock_confined,
        "strongest_individual_comparison": ind_cmp,
        "static_composition_comparison": stat_cmp,
        "tool_using_model_comparison": live_cmp,
        "beats_individual": beats_individual,
        "beats_static": beats_static,
        "beats_live_model": beats_live_model,
        "live_promotion_allowed": live_promotion_allowed,
        "live_superiority_claimed": live_superiority_claimed,
        "replacement_track": replacement_track,
        "promotion_authorized": promotion_authorized,
        "evidence_tier": evidence_tier,
        "attach_stage": attach_stage,
        "shapley_attribution": shapley_res,
        "catalog_entry": catalog_entry,
        "rollback_ref": rb_ref,
        "live": False,
        "vepmc": 0,
        "authority_ceiling": "NONE",
        "authority_created": False,
    }


def rollback_coupling(
    active_proposal_id: str,
    rollback_ref: str,
    *,
    reason: str,
    journal: Any = None,
    prior_ancestry: Mapping[str, list[str]] | None = None,
    archived_utc: str | None = None,
) -> dict[str, Any]:
    """Record a deterministic rollback of an active coupling to a distinct prior revision."""
    if type(active_proposal_id) is not str or not active_proposal_id.strip():
        raise CognitionError("active_proposal_id must be a non-empty str")
    if type(rollback_ref) is not str or not rollback_ref.strip():
        raise CognitionError("rollback_ref must be a non-empty str")
    if type(reason) is not str or not reason.strip():
        raise CognitionError("rollback reason must be a non-empty str")
    active = active_proposal_id.strip()
    target = rollback_ref.strip()
    if target == active:
        raise CognitionError("rollback_ref cannot equal active_proposal_id")

    dag: dict[str, list[str]] = {}
    if prior_ancestry is not None:
        dag = _validate_ancestry_dag(prior_ancestry)
    dag.setdefault(target, [])
    dag.setdefault(active, [target])
    dag = _validate_ancestry_dag(dag, required_ids=(active, target))

    causal_parent = None
    if journal is not None:
        retained = journal.retained("coupling_evolution.canary_recorded", f"{active}:canary_recorded")
        if retained is None:
            retained = journal.retained("coupling_evolution.evaluated", f"{active}:evaluated")
        if retained is not None:
            causal_parent = retained.event_id

    _record_event(
        journal,
        "coupling_evolution.rolled_back",
        {
            "active_proposal_id": active,
            "restored_ref": target,
            "reason": reason.strip(),
            "status": "ROLLED_BACK",
            "disposition": "NEGATIVE_EVIDENCE",
            "authority_ceiling": "NONE",
            "authority_created": False,
        },
        key=f"{active}:rolled_back:{target}",
        causal_parent=causal_parent,
    )

    confinement = probe_confinement(require_confinement=False)
    entry = _build_catalog_entry(
        entry_id=active,
        title=f"Rolled back coupling {active} -> {target}",
        source_sha256="sha256:" + hashlib.sha256(canonical({"active": active, "rollback_ref": target}).encode("utf-8")).hexdigest(),
        disposition="NEGATIVE_EVIDENCE",
        status="NEGATIVE_EVIDENCE",
        parents=[target],
        ancestry_dag=dag,
        generation=0,
        perf=0.0,
        num_children=0,
        rollback_ref=target,
        landlock_confined=confinement.landlock_confined,
        evidence_tier="ROLLED_BACK",
        attach_stage="ROLLED_BACK",
        recombination_tags=("wave5", "coupling-evolution", "rollback"),
        archived_utc=archived_utc,
    )
    return {
        "schema": SCHEMA,
        "status": "ROLLED_BACK",
        "active_proposal_id": active,
        "restored_ref": target,
        "reason": reason.strip(),
        "catalog_entry": entry,
        "live": False,
        "vepmc": 0,
        "authority_ceiling": "NONE",
        "authority_created": False,
    }


def export_catalog_entry(eval_result: Mapping[str, Any]) -> dict[str, Any]:
    """Pure read-only projection returning a deep copy of ``eval_result['catalog_entry']``."""
    if not isinstance(eval_result, Mapping) or not isinstance(eval_result.get("catalog_entry"), Mapping):
        raise CognitionError("eval_result must contain a 'catalog_entry' mapping")
    entry = copy.deepcopy(dict(eval_result["catalog_entry"]))
    strict_data(entry)
    return entry
