"""Thin IntelligenceGenome wrapper for #33a wasm_metabolism (fuel-metered core Wasm capsules)."""
from __future__ import annotations

from greg.cognition.wasm_metabolism import (
    EXECUTABLE,
    INTELLIGENCES,
    baseline,
    competitor,
    instance,
    score,
    solve,
    subregion,
    verify,
)

__all__ = [
    "EXECUTABLE",
    "INTELLIGENCES",
    "baseline",
    "competitor",
    "instance",
    "score",
    "solve",
    "subregion",
    "verify",
]
