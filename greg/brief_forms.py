"""Brief forms for the graded dry-run cycle, and the rule that may PROPOSE a better one (WO-0013).

A brief is a short text laid out from one receipted ``venture.assess`` output. A form changes the order of the parts
and which optional parts appear. It can never change the facts part: the binding verdict, its reason and everything
that is not evidenced are the same characters in every form, and a brief that would lose them is refused.

``learn`` reads the founder's grades and returns a state. It writes nothing and decides nothing: a proposal is a row
of counts. A form changes only when the founder signs a mission that names it (greg/cycle.py).
"""
from __future__ import annotations

from math import comb

from greg.grading import VERDICT_SCORES

MAX_CHARS = 4000            # the Grading Desk's own limit for one item
_CLIP = 400                 # one quoted part; only optional parts are ever shortened

FORMS = {
    "verdict_first": ("facts", "next", "change", "objection", "support"),
    "next_action_first": ("next", "facts", "objection"),
    "objection_first": ("objection", "facts", "next", "change", "support"),
}
DEFAULT_FORM = "verdict_first"

FIT_SIGNALS = 4             # these grades choose one challenger, and are never used to score it
MIN_LATER = 5               # fewest later signals before anything may be proposed
MAX_LATER = 12              # then the test ends, so a challenger cannot be tried until luck favours it
MAX_CHANCE = 0.05


def _clip(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= _CLIP else text[:_CLIP - 3].rstrip() + "..."


def facts(output: dict) -> str:
    """The part no form may change. Never shortened."""
    inputs = output["inputs"]
    gaps = list(dict.fromkeys(list(inputs["railscout"]["appraisal"]["missing"])
                              + list(inputs["canonical"]["packet_unresolved"])))
    return (f"VERDICT: {inputs['binding']['verdict']}. WHY: {' '.join(inputs['binding']['why'].split())}.\n"
            f"NOT EVIDENCED: {'; '.join(gaps) or 'nothing listed'}.")


def facts_of(text: str) -> str | None:
    """The facts part as a brief carries it, to check that two briefs on one signal say the same."""
    found = [part for part in text.split("\n\n") if part.startswith("VERDICT: ")]
    return found[0] if len(found) == 1 else None


def render(form: str, output: dict, *, synthetic: bool = False) -> str:
    """One brief, from the receipt only. The same receipt and form always give the same text."""
    if form not in FORMS:
        raise ValueError(f"unknown brief form {form!r}; the forms are {', '.join(FORMS)}")
    appraisal = output["inputs"]["railscout"]["appraisal"]
    against = appraisal.get("strongest_counterexample")
    support = [c["assertion"] for c in appraisal["claims"] if c["stance"] == "supports"][:3]
    parts = {
        "facts": facts(output),
        "next": f"NEXT STEP: {_clip(appraisal['next_action'])}.",
        "change": f"WHAT WOULD CHANGE THIS: {_clip(output['inputs']['flip'])}",
        "objection": (f"STRONGEST OBJECTION: {_clip(against['assertion'])}. Source says: \"{_clip(against['excerpt'])}\""
                      if against else "STRONGEST OBJECTION: none was found in the sources, which is itself a gap."),
        "support": "FOR IT (source passages, not independently verified): "
                   + ("; ".join(_clip(s) for s in support) or "nothing") + ".",
    }
    head = ("[SYNTHETIC TEST SIGNAL] " if synthetic else "") + f"SIGNAL: {_clip(appraisal['question'])}"
    text = "\n\n".join([head] + [parts[p] for p in FORMS[form]])
    if len(text) > MAX_CHARS or facts_of(text) != parts["facts"]:
        raise ValueError(f"form {form} cannot carry this verdict and every evidence gap in {MAX_CHARS} characters")
    return text


def predict(text: str) -> tuple[str, float]:
    """The critic's guess, from the text alone: it is not told the form. A crude reading rule (short, and the next
    step near the top), kept crude on purpose; its worth is only its record against the founder's grades."""
    early = 0 <= text.find("NEXT STEP:") < 500
    return ("approve", 0.8) if early and len(text) < 1500 else ("approve_with_edits", 0.6)


# -- learning: rows are one per signal, oldest first:
#    {"phase": "fit" | "later" | "single", "current": form, "challenger": form | None,
#     "grades": {form: founder verdict}, "same_facts": bool, "items": [item ids]}

def _paired(row: dict) -> bool:
    return row["challenger"] is not None and row["current"] in row["grades"] and row["challenger"] in row["grades"]


def counts(rows: list[dict]) -> dict:
    """Raw paired counts, challenger against current form."""
    out = {"signals": 0, "wins": 0, "losses": 0, "ties": 0, "rejects_current": 0, "rejects_challenger": 0}
    for row in filter(_paired, rows):
        a, b = row["grades"][row["current"]], row["grades"][row["challenger"]]
        out["signals"] += 1
        out["wins" if VERDICT_SCORES[b] > VERDICT_SCORES[a] else
            "losses" if VERDICT_SCORES[b] < VERDICT_SCORES[a] else "ties"] += 1
        out["rejects_current"] += a == "reject"
        out["rejects_challenger"] += b == "reject"
    return out


def choose_challenger(rows: list[dict]) -> str | None:
    """The one form worth testing, from the first signals only."""
    if any(row["phase"] != "fit" for row in rows):
        raise ValueError("a later (held-out) signal may not help choose the challenger")
    best = {}
    for form in FORMS:
        c = counts([r for r in rows if r["challenger"] == form])
        best[form] = c["wins"] - c["losses"]
    form = max(best, key=best.get)
    return form if best[form] > 0 else None


def judge(rows: list[dict], *, reverting: bool = False) -> tuple[bool, dict]:
    """May this challenger be proposed? Later signals only.

    Undoing the adoption of a new form is the safe direction, so it needs only fewer rejects. Any other change,
    including to a form that was already abandoned, also needs a record that a coin would give at most one time in
    twenty."""
    if any(row["phase"] != "later" for row in rows):
        raise ValueError("only later (held-out) signals may score a challenger")
    c = counts(rows)
    decided = c["wins"] + c["losses"]
    chance = sum(comb(decided, k) for k in range(c["wins"], decided + 1)) / 2 ** decided
    good = (c["signals"] >= MIN_LATER and c["rejects_challenger"] < c["rejects_current"]
            and all(r["same_facts"] for r in rows if _paired(r)) and (reverting or chance <= MAX_CHANCE))
    return good, {**c, "chance_if_no_better": round(chance, 4)}


def learn(rows: list[dict], current: str) -> dict:
    """What the grades support so far, and what the next signal should compare. Has no effect of its own."""
    split = len(rows)
    while split and rows[split - 1]["current"] == current:
        split -= 1
    here, previous = rows[split:], rows[split - 1]["current"] if split else None
    # Only the adoption of a form never used before can be undone. After going back, the abandoned form is no undo.
    undo = previous if all(r["current"] != current for r in rows[:split]) else None
    fit = [r for r in here if r["phase"] == "fit"]
    later = [r for r in here if r["phase"] == "later"]
    state = {"current": current, "graded_signals": sum(bool(r["grades"]) for r in rows), "fit": counts(fit),
             "challenger": None, "later": None, "proposal": None, "next": {"phase": "single", "challenger": None}}
    if previous is None and not later:
        if len(fit) < FIT_SIGNALS:
            others = [f for f in FORMS if f != current]
            state["next"] = {"phase": "fit", "challenger": others[len(fit) % len(others)]}
            return {**state, "says": f"Too early: {state['fit']['signals']} of the first {FIT_SIGNALS} signals have "
                                     "both briefs graded. No form is preferred yet."}
        if not all(_paired(r) for r in fit):
            state["next"] = None        # the choice waits for the founder; more signals would not help it
            return {**state, "says": f"Waiting for your grades: the first {FIT_SIGNALS} signals choose what is tested."}
    # The first later mission the founder's key signed fixes the challenger; a grade changed afterwards cannot.
    challenger = later[0]["challenger"] if later else previous or choose_challenger(fit)
    if challenger is None:
        return {**state, "says": "Null result: no other form did better than the current one on the first signals. "
                                 "Nothing is proposed."}
    good, tally = judge(later, reverting=challenger == undo)
    state.update(challenger=challenger, later=tally)
    if good:
        state["proposal"] = {"form": challenger, "instead_of": current, "going_back": challenger == undo,
                             "counts": tally, "items": [i for r in later if _paired(r) for i in r["items"]]}
        if challenger == undo:
            return {**state, "says": f"SUGGESTION TO GO BACK: {challenger}, the form used before {current}. {current} was "
                                     f"rejected {tally['rejects_current']} times and {challenger} "
                                     f"{tally['rejects_challenger']} times on {tally['signals']} later signals. This is "
                                     "weaker evidence than a proposal for a new form needs: a coin toss would do as well "
                                     f"{round(100 * tally['chance_if_no_better'])} times in 100. Nothing changes unless "
                                     "you sign it."}
        return {**state, "says": f"PROPOSAL ONLY: {challenger} instead of {current}. Nothing changes unless you sign it."}
    if len(later) < MAX_LATER:
        state["next"] = {"phase": "later", "challenger": challenger}
        return {**state, "says": f"Testing {challenger} against {current} on later signals. No proposal: the counts "
                                 "do not support one yet."}
    if tally["signals"] < len(later):
        return {**state, "says": "Waiting for your grades on the last test signals. No proposal."}
    return {**state, "says": f"Null result: after {tally['signals']} later signals {challenger} is not shown to be "
                             f"better than {current}. Nothing is proposed."}


def critic_record(pairs: list[tuple[str, str]]) -> dict:
    """(critic's guess, founder's verdict) pairs against always guessing the founder's most common verdict. The
    constant is picked with hindsight, so the comparison leans against the critic."""
    given = [verdict for _, verdict in pairs]
    return {"graded": len(pairs), "critic_right": sum(a == b for a, b in pairs),
            "constant_guess_right": max((given.count(v) for v in set(given)), default=0),
            "false_approvals": sum(a == "approve" and b == "reject" for a, b in pairs)}
