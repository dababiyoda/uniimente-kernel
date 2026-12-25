"""Unified registry for governed external tool adapters in ``greg.tools``.

Runtime note: ``wasmtime 49.0.0`` runs core WebAssembly modules only
(``foundry/systems/wasm.py`` lacks Wasm Component Model / WIT compilation).
Every registered manifest is a declarative WIT-shaped JSON interface manifest
enforced at the Python Gate/adapter boundary.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from greg.tools.contracts import BaseToolAdapter, load_manifest, validate_manifest
from greg.tools.gods_eye_view import GodsEyeViewAdapter
from greg.tools.hyperframes import HyperframesAdapter
from greg.tools.rea import ReaAdapter
from greg.tools.voicestudio import VoiceStudioAdapter

ADAPTER_FACTORIES: dict[str, Callable[..., BaseToolAdapter]] = {
    "voicestudio": VoiceStudioAdapter,
    "hyperframes": HyperframesAdapter,
    "gods_eye_view": GodsEyeViewAdapter,
    "rea": ReaAdapter,
}


def list_adapters() -> tuple[str, ...]:
    """Return canonical tool IDs registered in ``greg.tools``."""
    return tuple(ADAPTER_FACTORIES.keys())


def get_adapter(tool_id: str, **kwargs: Any) -> BaseToolAdapter:
    """Instantiate one registered governed tool adapter by exact ``tool_id``."""
    if type(tool_id) is not str or tool_id not in ADAPTER_FACTORIES:
        raise KeyError(f"unknown tool adapter: {tool_id!r}")
    return ADAPTER_FACTORIES[tool_id](**kwargs)


def all_manifests() -> dict[str, dict[str, Any]]:
    """Return validated copies of every registered tool manifest."""
    return {tool_id: load_manifest(tool_id) for tool_id in ADAPTER_FACTORIES}


def validate_all_manifests() -> dict[str, dict[str, Any]]:
    """Validate and return every registered tool manifest."""
    return {tool_id: validate_manifest(load_manifest(tool_id)) for tool_id in ADAPTER_FACTORIES}


def healthcheck_all(**adapter_kwargs: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Run ``healthcheck()`` across every registered adapter."""
    results: dict[str, dict[str, Any]] = {}
    for tool_id in ADAPTER_FACTORIES:
        per_adapter = adapter_kwargs.get(tool_id) or {}
        adapter = get_adapter(tool_id, **per_adapter)
        results[tool_id] = adapter.healthcheck()
    return results
