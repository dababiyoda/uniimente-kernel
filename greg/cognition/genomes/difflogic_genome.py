"""Thin IntelligenceGenome wrapper for #31 difflogic (uint64 Boolean circuits)."""
from __future__ import annotations

from greg.cognition.difflogic import (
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
