"""Governed MCP/WIT-style external tool adapters for GREG (``WO-0011``).

Runtime note: ``wasmtime 49.0.0`` runs core WebAssembly modules only
(``foundry/systems/wasm.py`` lacks Wasm Component Model / WIT compilation).
Manifests in ``greg/tools/manifests/*.json`` are declarative WIT-shaped JSON
interface manifests enforced at the Python Gate/adapter boundary, NOT native
Wasm Component Model artifacts.
"""
from __future__ import annotations

from greg.tools.contracts import (
    CONSEQUENCE_CLASSES,
    MANIFEST_SCHEMA,
    MAX_RESULT_BYTES,
    RUNTIME_NOTE,
    TRUST_LABEL,
    BaseToolAdapter,
    GateApproval,
    ToolAdapter,
    ToolAdapterError,
    build_envelope,
    canonical_json,
    check_fuel_limit,
    compute_scope_digest,
    confine_path,
    load_manifest,
    require_bool_strict,
    scrub_text,
    scrub_value,
    validate_action_and_params,
    validate_manifest,
    validate_timeout,
    verify_gate_approval,
)
from greg.tools.gods_eye_view import GodsEyeViewAdapter
from greg.tools.hyperframes import HyperframesAdapter
from greg.tools.rea import (
    MCP_STARTUP_POLICY,
    AirGappedDockerSandbox,
    ReaAdapter,
    validate_docker_sandbox,
)
from greg.tools.registry import (
    ADAPTER_FACTORIES,
    all_manifests,
    get_adapter,
    healthcheck_all,
    list_adapters,
    validate_all_manifests,
)
from greg.tools.voicestudio import VoiceStudioAdapter

__all__ = [
    "ADAPTER_FACTORIES",
    "CONSEQUENCE_CLASSES",
    "MANIFEST_SCHEMA",
    "MAX_RESULT_BYTES",
    "MCP_STARTUP_POLICY",
    "RUNTIME_NOTE",
    "TRUST_LABEL",
    "AirGappedDockerSandbox",
    "BaseToolAdapter",
    "GateApproval",
    "GodsEyeViewAdapter",
    "HyperframesAdapter",
    "ReaAdapter",
    "ToolAdapter",
    "ToolAdapterError",
    "VoiceStudioAdapter",
    "all_manifests",
    "build_envelope",
    "canonical_json",
    "check_fuel_limit",
    "compute_scope_digest",
    "confine_path",
    "get_adapter",
    "healthcheck_all",
    "list_adapters",
    "load_manifest",
    "require_bool_strict",
    "scrub_text",
    "scrub_value",
    "validate_action_and_params",
    "validate_all_manifests",
    "validate_docker_sandbox",
    "validate_manifest",
    "validate_timeout",
    "verify_gate_approval",
]
