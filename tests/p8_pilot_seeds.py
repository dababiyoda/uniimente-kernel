"""Pilot review seeds that a later genome admission also used, for other families.

A seed is only a number: each family draws its own problems from it. A P8 pilot is contaminated by an admission of the
family it tuned, not by an admission of another one. Every later run is named here, so an unlisted overlap still fails;
the admission harness refuses a seed that any earlier freeze spent, so a listed seed was spent by that run alone.
"""
import json

from greg.cognition.genomes import admission, library

LATER_RUNS = ("2026-12-23-v14", "2026-12-23-v15")


def reused_for_other_families(family: str) -> set[int]:
    assert family in library.executables(), family
    out = set()
    for run in LATER_RUNS:
        manifest = admission.EVIDENCE / run / "freeze.json"
        if not manifest.exists():                  # v14 lives on its own branch until both are merged
            continue
        inputs = json.loads(manifest.read_text())["inputs"]
        assert family not in inputs["families"], f"{run} admitted {family} itself"
        out |= set(inputs["heldout_seeds"])
    return out
