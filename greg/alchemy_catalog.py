"""Pure-stdlib read-only reader for the zero-deletion Mechanism Alchemy Catalog.

Single shared loader used by ``scripts/alchemy_search.py``, ``greg/sleep_compute.py``,
``greg/genesis.py``, and ``scripts/mind_frontier.py`` so catalog lookup logic lives in
exactly one place and never creates or widens runtime authority.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

DEFAULT_CATALOG_PATH = (
    Path(__file__).resolve().parents[1] / "docs" / "alchemy" / "MECHANISM_ALCHEMY_CATALOG.json"
)


def load_catalog_entries(catalog_path: Path | None = None) -> list[dict[str, Any]]:
    """Return raw catalog entry dicts without modifying the catalog file."""
    path = catalog_path if catalog_path is not None else DEFAULT_CATALOG_PATH
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return []
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return []
    return [dict(entry) for entry in entries if isinstance(entry, Mapping)]


def search_catalog(
    catalog_path: Path | None,
    query: str,
    *,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return top keyword-matched Mechanism Alchemy entries (read-only, deterministic)."""
    if limit <= 0:
        return []
    entries = load_catalog_entries(catalog_path)
    if not entries:
        return []
    tokens = [tok.lower() for tok in str(query or "").split() if tok.strip()]
    if not tokens:
        return entries[:limit]
    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in entries:
        blob = json.dumps(entry, sort_keys=True).lower()
        score = sum(1 for tok in tokens if tok in blob)
        if score > 0:
            scored.append((score, entry))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id", ""))))
    return [entry for _, entry in scored[:limit]]
