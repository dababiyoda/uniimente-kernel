"""Thin IntelligenceGenome wrapper for #30 fast_weights (MesaNet-style anchored RLS)."""
from __future__ import annotations

from greg.cognition.fast_weights import (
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
