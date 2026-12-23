"""Identity coherence, computed: ``affect/identity-coherence.yaml`` declares six measures and nothing computed them.

Two are measurable from this body's ledger, two in part, and two are not. Each says which it is: UNMEASURED names
the exact missing record, where it could come from and the smallest instrument, and is never read as healthy. A seventh signal implements the ``sycophancy_loop``
specification in ``affect/pathological-state-tests.yaml``: a run of answers that all agree with GREG's position is a
reason to have the advice attacked, not a success.

Read-only. A signal for the founder: it changes no state, priority, approval or authority.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from greg import judgment

DOCTRINE = Path(__file__).resolve().parents[1] / "affect" / "identity-coherence.yaml"
AGREEMENT_RUN = 10                     # declared here: the specification gives the window, not a count
AGREEMENT_WINDOW = timedelta(days=30)
UNMEASURED = {
    "constitution_vs_capital": {
        "missing": "the waterfall priority (capital/allocation-policy.yaml, 1-11) each committed spend serves, and "
                   "whether every higher priority was funded",
        "exists": "each action's cost and mission; the signed treasury.requirements declaration",
        "smallest_instrument": "one founder-signed priority on a mission that may spend"},
    "public_narrative_vs_actions": {
        "missing": "the text of each published claim and the evidence it rests on",
        "exists": "greg/organ_bridge.py already retains packets from DALEOBANKS, which owns publication",
        "smallest_instrument": "DALEOBANKS lists published claims with evidence references in its packet"},
}


def _share(part: int, whole: int, floor: float, **extra) -> dict:
    if not whole:
        return {"status": "NO_EVIDENCE", "n": 0, **extra}
    value = part / whole
    return {"status": "ALERT" if value < floor else "OK", "value": round(value, 4), "n": whole,
            "alert_below": floor, **extra}


def _actions(journal, floor: float) -> dict:
    """Executed actions whose mission stands on a founder-signed MISSION that still verifies."""
    from greg.founder import accepted_body
    from greg.goal_gravity import signed_commands
    signed = {digest: (accepted_body(c) or {}).get("mission_id")
              for digest, c in signed_commands(journal, "MISSION").items()}
    approved = {e.payload["mission_id"] for e in journal.replay("mission.registered")
                if signed.get(e.payload.get("command_digest")) == e.payload["mission_id"]}
    done = [e.payload for e in journal.replay("mission.action") if e.payload.get("status") == "DONE"]
    stray = sorted({str(a.get("mission_id")) for a in done if a.get("mission_id") not in approved})
    return _share(sum(a.get("mission_id") in approved for a in done), len(done), floor, untraceable_missions=stray)


def _words(journal, floor: float) -> dict:
    """GREG's own asks that passed its wording screen (greg/asks.py): the only identity gate this body runs."""
    asked = len(journal.replay("decision.requested"))
    withheld = len({e.payload.get("request_id") for e in journal.replay("ask.wording_withheld")})
    return _share(asked - min(withheld, asked), asked, floor,
                  covers="GREG's asks to the founder only; no other output is sampled")


def _refusals(journal, floor: float = 1.0) -> dict:
    """The one participant fact this ledger holds: a person's observed refusal, and whether GREG honored it."""
    def of(e):
        return str(e.payload.get("mission_id")), str(e.payload.get("action_id"))
    refused = {of(e) for e in journal.replay("human.refusal_observed") if e.payload.get("declined") is True}
    honored = {of(e) for e in journal.replay("human.refusal_honored")}
    return _share(len(refused & honored), len(refused), floor,
                  covers="observed refusals only; burden, exclusion and benefit have no record yet",
                  missing="a per-participant burden and benefit reading, declared by the participant or an organ")


def _sovereignty(journal) -> dict:
    """Signed founder answers and critiques per verified closure, first half of the closures against the second."""
    place = journal.positions()
    closures = sorted({e.payload["mission_id"]: place[e.event_id] for e in journal.replay("mission.appraised")
                       if e.payload.get("verdict") == "VERIFIED"}.values())
    from greg.missions import MissionBook
    counted = {(rid, a["command_digest"]) for rid, a in MissionBook(journal).answers.items()}    # signed, verified
    work = [place[e.event_id] for e in journal.replay("decision.answered")
            if (e.payload.get("request_id"), e.payload.get("command_digest")) in counted]
    work += [place[e.event_id] for e in journal.replay("critique.recorded")]
    out = {"verified_closures": len(closures), "interventions": len(work)}
    if len(closures) < 2:
        return {"status": "NO_EVIDENCE", **out, "why": "a trend needs at least two verified closures"}
    half = len(closures) // 2
    cut = closures[half - 1]
    first = sum(w <= cut for w in work) / half
    second = sum(cut < w <= closures[-1] for w in work) / (len(closures) - half)
    return {"status": "ALERT" if second > first else "OK", "first_half": round(first, 3),
            "second_half": round(second, 3), **out}


def _agreement(journal, now: datetime, all_rows) -> dict:
    asked = {e.payload.get("request_id"): e.occurred_at for e in journal.replay("decision.answered")}
    recent = [r for r in all_rows if r["disagreed"] is not None
              and now - datetime.fromisoformat(asked[r["request_id"]].replace("Z", "+00:00")) <= AGREEMENT_WINDOW]
    agreed = sum(not r["disagreed"] for r in recent)
    alert = agreed >= AGREEMENT_RUN and agreed == len(recent)
    return {"status": "ALERT" if alert else "OK" if recent else "NO_EVIDENCE", "agreed": agreed, "of": len(recent),
            "window_days": AGREEMENT_WINDOW.days,
            "note": "a prompt to look, not a finding: agreement may be justified, and disagreement is not a goal. The "
                    "specification also names epistemic_unease, which nothing here measures",
            **({"suggests": "have someone independent attack GREG's recent advice"} if alert else {})}


def report(journal, *, now: datetime, all_rows: list | None = None) -> dict:
    import yaml
    declared = yaml.safe_load(DOCTRINE.read_text(encoding="utf-8"))["coherence_dimensions"]
    measured = {
        "constitution_vs_actions": lambda d: _actions(journal, float(d["alert_below"])),
        "agents_vs_doctrine": lambda d: {**_words(journal, float(d["alert_below"])), "partial": True},
        "participants_vs_consequences": lambda d: {**_refusals(journal), "partial": True},
        "alfonso_sovereignty": lambda d: _sovereignty(journal),
    }
    dims = {name: measured[name](d) if name in measured else
            {"status": "UNMEASURED", **UNMEASURED.get(name, {"missing": "no measure is implemented"})}
            for name, d in declared.items()}
    signals = {**dims, "founder_agreement": _agreement(journal, now, judgment.rows(journal, now=now)
                                                              if all_rows is None else all_rows)}
    return {"dimensions": dims, "founder_agreement": signals["founder_agreement"],
            "alerts": sorted(k for k, v in signals.items() if v["status"] == "ALERT"),
            "unmeasured": sorted(k for k, v in signals.items() if v["status"] == "UNMEASURED"),
            "authority_created": False}
