"""What settled outcomes say when read together: contradictions, thin evidence and methods never exercised.

Ported from draft #143's offline consolidation (SG-A40, head 89303f3). ``settlement.competence`` counts right and
wrong per method, version and geometry, so two answers to one input that disagree only average out there. This
review keeps them apart and names them:

- a **contradiction**: one method at one version, on one identical input, settled both correct and incorrect. When
  the signed check was the same both times, the method is not deterministic or the world it was judged against
  moved. When the checks differ, two missions asked for different things, and that is said instead.
- **thin** evidence: fewer settled outcomes than the compiler needs before live evidence may inhibit a method.
- **unexercised**: a usable cognitive method no settled outcome has ever counted.

It reads ``settlement.measured_outcomes`` and writes nothing: no cache, no routing change, no authority. #143 also
drafted unsigned exploration missions from its benchmark generator. The line has no such generator, and ``greg
cognition mission`` already builds one from a request, so that half is not carried.
"""
from __future__ import annotations

from collections import defaultdict

from .compiler import SETTLED_MIN_N
from .settlement import _wilson, measured_outcomes

LIMIT = ("only missions appraised VERIFIED settle, and most outcomes rest on a local re-check, so a high share "
         "correct is expected; a contradiction shows that something changed, not which answer is right")


def review(journal, registry) -> dict:
    usable = {cid for cid, manifest in registry.manifests.items()
              if manifest.cognitive_profile and registry.usable(cid)[0]}
    return review_outcomes(measured_outcomes(journal), usable)


def review_outcomes(outcomes: list[dict], usable) -> dict:
    cells, same_input = defaultdict(list), defaultdict(list)
    for o in outcomes:
        cells[o["method"], o["method_version"], o["geometry_key"]].append(o)
        same_input[o["method"], o["method_version"], o["input_digest"]].append(o)
    rows = []
    for (method, version, geometry), seen in sorted(cells.items()):
        n, k = len(seen), sum(bool(o["correct"]) for o in seen)
        rows.append({"method": method, "version": version, "geometry_key": geometry, "settled": n, "correct": k,
                     "wilson95": [round(x, 4) for x in _wilson(k, n)], "thin": n < SETTLED_MIN_N})
    contradictions = []
    for (method, version, given), seen in sorted(same_input.items()):
        right = [o for o in seen if o["correct"]]
        wrong = [o for o in seen if not o["correct"]]
        if not right or not wrong:
            continue
        shared = {o["check_digest"] for o in right} & {o["check_digest"] for o in wrong}
        contradictions.append({
            "method": method, "version": version, "input_digest": given,
            "correct_in": sorted({o["mission_id"] for o in right}),
            "incorrect_in": sorted({o["mission_id"] for o in wrong}),
            "same_check": bool(shared),
            "reading": ("one signed check settled both ways: the method is not deterministic, or what it was judged "
                        "against changed" if shared else
                        "the missions checked different things about one input; compare their checks first")})
    return {"schema": "greg-outcome-review/1", "settled_outcomes": len(outcomes), "minimum_evidence": SETTLED_MIN_N,
            "cells": rows, "contradictions": contradictions,
            "unexercised": sorted(set(usable) - {o["method"] for o in outcomes}),
            "limit": LIMIT, "writes": "none", "authority_created": False}
