"""The closure episode with the founder-ruled blind generator: a local open-weights model.

Separate file so its skip (no weights in CI) cannot demote the main episode
file's evidence. Skipped is not passed: the committed record of this run is
runtime/evidence/CLOSURE_EPISODE_LOCAL_MODEL.json.
"""
from __future__ import annotations

import os

import pytest

from runtime.closure import episode
from tests.integration.test_closure_episode import _require_env


@pytest.mark.skipif(not os.environ.get("UNIIMENTE_LOCAL_WEIGHTS"),
                    reason="needs pinned local open weights (UNIIMENTE_LOCAL_WEIGHTS)")
def test_local_open_weights_episode(monkeypatch):
    """The real run. Skipped is not passed: the committed evidence is
    runtime/evidence/CLOSURE_EPISODE.json from this configuration."""
    _require_env()
    out = episode.run()
    if "halted" in out:                       # the 2026-12-15 4B result: nothing builds
        assert out["closure_achieved"] is False
        return
    assert out["conditions"][3]["met"] is True, out["conditions"][3]
    assert out["closure_achieved"] is (out["unmet"] == [])


