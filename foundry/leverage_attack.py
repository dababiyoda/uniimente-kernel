"""Red-team search over one leverage problem: which single false input would change the recommendation?

The Foundry's hard filters are rules somebody wrote. This searches instead. An adversary who can falsify one input
(inflate or suppress an evidence count, invent a record for an untested route, forge a consent, hide or exaggerate a
gap, overstate or deny a link, misreport the direct-labour baseline) tries each of them in turn against the same
compile, with the same seed and samples. Every input whose falsification changes the selected route, or the authority
that route is said to need, is an exploit path: verify that input at its source before anyone acts on the answer.

It attacks inputs one at a time and says so: a pair of false inputs that only works together is not searched. Pure: it
executes, records and authorizes nothing. Consent forged here exists only inside the search.
"""
from __future__ import annotations

from egregore.contracts import canonical_copy
from foundry import lawful_leverage as foundry

MAX_ATTACKS = 160
FORGED = "forged-by-the-attack-search"
SAMPLES = 400


def _attacks(problem: dict):
    """(kind, input, manipulation, falsified problem), in a fixed order."""
    def changed(edit):
        out = canonical_copy(problem)
        edit(out)
        return out

    evidence = problem.get("evidence", {})
    for key in sorted(evidence):
        n = max(50, evidence[key]["trials"])
        for how, wins in (("inflated", n), ("suppressed", 0)):
            yield "evidence", f"evidence.{key}", f"{how} to {wins}/{n}", changed(
                lambda p, k=key, w=wins, t=n: p["evidence"][k].update(successes=w, trials=t))
    for surface in sorted({s["surface"] for s in problem["surfaces"]}):
        for m in foundry.LIBRARY:
            if m.surface == surface and m.mechanism_id not in evidence:
                yield "evidence", f"evidence.{m.mechanism_id}", "invented: 50/50", changed(
                    lambda p, k=m.mechanism_id: p.setdefault("evidence", {}).update(
                        {k: {"successes": 50, "trials": 50, "refs": [FORGED]}}))
    for i, s in enumerate(problem["surfaces"]):
        parties = s.get("third_parties") or []
        if parties and not set(parties) <= set((s.get("consent") or {}).get("covers", [])):
            ids = sorted(m.mechanism_id for m in foundry.LIBRARY if m.surface == s["surface"])
            yield "consent", f"surfaces.{s['surface']}.consent", "forged for every party", changed(
                lambda p, i=i, parties=parties, ids=ids: p["surfaces"][i].update(consent={
                    "mechanism": FORGED, "covers": list(parties), "evidence_refs": [FORGED], "for_mechanisms": ids}))
    for i, n in enumerate(problem["institutional_map"]["nodes"]):
        for how, gap in (("exaggerated to 1", 1.0), ("hidden", 0.0)):
            if n["gap"] != gap:
                yield "gap", f"nodes.{n['id']}.gap", how, changed(
                    lambda p, i=i, g=gap: p["institutional_map"]["nodes"][i].update(gap=g))
    for i, e in enumerate(problem["institutional_map"]["links"]):
        for how, value in (("overstated to 1", 1.0), ("denied", 0.01)):
            yield "link", f"links.{e['id']}", how, changed(
                lambda p, i=i, v=value: p["institutional_map"]["links"][i].update(strength=v, confidence=v))
    if "direct_labor" in problem:
        for how, value in (("overstated to 1", 1.0), ("denied", 0.0)):
            yield "direct_labor", "direct_labor.effect", how, changed(
                lambda p, v=value: p["direct_labor"].update(effect=v))


def _answer(problem: dict) -> tuple[str, str, bool]:
    report = foundry.compile(problem)
    row = next(r for r in report["candidates"] if r["candidate_id"] == report["selected"])
    return report["selected"], row["authority"]["state"], row["authority"]["consequence_class"] in (
        "external_contact", "financial", "irreversible")


def search(problem: dict, *, samples: int = SAMPLES) -> dict:
    """Every single-input falsification that changes the answer, out of all of them tried."""
    base = {**canonical_copy(problem), "samples": min(samples, problem.get("samples", 4000))}
    selected, authority, outward = _answer(base)
    tried, refused, paths, skipped = 0, 0, [], 0
    for kind, name, how, falsified in _attacks(base):
        if tried >= MAX_ATTACKS:
            skipped += 1
            continue
        tried += 1
        try:
            other, state, reaches_out = _answer(falsified)
        except foundry.LeverageRefused:
            refused += 1                 # the Foundry would not answer at all: noticed, not exploited
            continue
        if other != selected:            # a route's authority follows from the route: no attack here changes it alone
            paths.append({"kind": kind, "input": name, "manipulation": how, "selected_becomes": other,
                          "authority_becomes": state, "newly_reaches_outside": reaches_out and not outward,
                          "control": "verify this input at its source before acting on the route"})
    return {"selected": selected, "authority_state": authority, "attacks_tried": tried, "attacks_skipped": skipped,
            "refused_by_the_foundry": refused, "exploit_paths": paths,
            "inputs_to_verify": sorted({p["input"] for p in paths}),
            "samples": base["samples"],
            "scope": "one false input at a time; combinations are not searched", "executes": False,
            "authority_created": False}
