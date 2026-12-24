"""Many tapes at once: CuBFF ``bff_noheads`` semantics in numpy, with no compiler, files or processes.

``spec.py`` is the slow reference; ``tests/unit/test_genomes_symbiosoup.py`` checks this module against it byte for
byte. ``bff_ref.c`` stays the fast path for the full 131,072-program Stage A soup.
"""
from __future__ import annotations

import numpy as np

TAPE, PAIR = 64, 128
OPS = b"<>{}-+.,[]"
_CODE = np.zeros(256, np.int64)
_CODE[list(OPS)] = range(1, 11)
_DEPTH = np.zeros(256, np.int64)
_DEPTH[ord("[")], _DEPTH[ord("]")] = 1, -1
_COL = np.arange(PAIR)


def _open(rows, pc):
    """Where a taken ``[`` lands: its matching ``]``, or past the end."""
    pc = pc[:, None]
    hit = (np.cumsum(np.where(pc > _COL, 0, _DEPTH[rows]), 1) == 0) & (pc < _COL)
    return np.where(hit.any(1), hit.argmax(1), PAIR)


def _close(rows, pc):
    """Where a taken ``]`` lands: its matching ``[``, or before the start."""
    pc = pc[:, None]
    hit = (np.cumsum(np.where(pc < _COL, 0, -_DEPTH[rows])[:, ::-1], 1) == 0)[:, ::-1] & (pc > _COL)
    return np.where(hit.any(1), PAIR - 1 - hit[:, ::-1].argmax(1), -1)


def run(tapes: np.ndarray, steps: int) -> np.ndarray:
    """Execute every 128-byte row of ``tapes`` (uint8) in place for at most ``steps`` steps."""
    row = np.arange(len(tapes))
    pc = np.zeros(len(tapes), np.int64)
    h0, h1 = pc.copy(), pc.copy()
    for _ in range(steps):
        if not len(row):
            break
        k = _CODE[tapes[row, pc]]
        h0 = (h0 + (k == 2) - (k == 1)) % PAIR
        h1 = (h1 + (k == 4) - (k == 3)) % PAIR
        w = np.flatnonzero((k >= 5) & (k <= 8))
        if len(w):
            r, kw, a, b = row[w], k[w], h0[w], h1[w]
            va, vb = tapes[r, a], tapes[r, b]
            out = kw == 7
            tapes[r, a] = np.where(kw == 5, va - 1, np.where(kw == 6, va + 1, np.where(kw == 8, vb, va)))
            tapes[r[out], b[out]] = va[out]
        for code, jump in ((9, _open), (10, _close)):
            j = np.flatnonzero(k == code)
            j = j[(tapes[row[j], h0[j]] == 0) == (code == 9)]
            if len(j):
                pc[j] = jump(tapes[row[j]], pc[j])
        live = pc >= 0
        pc = pc + 1
        live &= pc < PAIR
        if not live.all():
            row, pc, h0, h1 = row[live], pc[live], h0[live], h1[live]
    return tapes
