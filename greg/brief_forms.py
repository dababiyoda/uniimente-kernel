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

    Going back to the form that was replaced is the safe direction, so it needs only fewer rejects. A new form also
    needs a record that a coin would give at most one time in twenty."""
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
    good, tally = judge(later, reverting=challenger == previous)
    state.update(challenger=challenger, later=tally)
    if good:
        state["proposal"] = {"form": challenger, "instead_of": current, "going_back": challenger == previous,
                             "counts": tally, "items": [i for r in later if _paired(r) for i in r["items"]]}
        if challenger == previous:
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


# ------------------------------------------------------------------ Wave 3: SECI Boolean Compiler (4A-Drift-Reversible)
from dataclasses import dataclass as _dataclass  # noqa: E402
import hashlib as _hashlib  # noqa: E402
import math as _math  # noqa: E402

SECI_MIN_OCCURRENCES = 2
SECI_ALLOWED_ACTIONS: tuple[str, ...] = ("downgrade", "hold", "block")
DISPOSITION_SEVERITY: tuple[str, ...] = ("recommend", "bounded_test", "handoff", "abstain")


@_dataclass(frozen=True)
class SECIGate:
    """Deterministic System 2 Boolean pre-flight gate compiled from recurring signed rejections.

    Strictly monotonically tightening: ``action`` may only be ``downgrade``, ``hold``,
    or ``block``. It may NEVER auto-approve or relax ``ConsequenceGate``.
    """

    gate_id: str
    tag: str
    action: str
    occurrences: int
    signed_event_ids: tuple[str, ...]
    predicate_field: str = "tags"
    monotonic: bool = True
    authority_created: bool = False

    def __post_init__(self) -> None:
        if self.action not in SECI_ALLOWED_ACTIONS:
            raise ValueError(
                f"SECI gate action {self.action!r} refused; only monotonically tightening {SECI_ALLOWED_ACTIONS} allowed"
            )
        if not isinstance(self.tag, str) or not self.tag.strip():
            raise ValueError("SECI gate tag must be a non-empty string")
        if self.occurrences < SECI_MIN_OCCURRENCES:
            raise ValueError(f"SECI gate requires >= {SECI_MIN_OCCURRENCES} signed rejection occurrences")
        if self.monotonic is not True:
            raise ValueError("SECI gates must be monotonically tightening")
        if self.authority_created is not False:
            raise ValueError("SECI gates never create authority")

    def evaluate(self, candidate: dict) -> dict:
        """Pure zero-token Boolean check against a candidate brief/action dict."""
        triggered = False
        raw_field = candidate.get(self.predicate_field)
        if isinstance(raw_field, (list, tuple, set, frozenset)):
            triggered = any(str(x).casefold() == self.tag.casefold() for x in raw_field)
        elif isinstance(raw_field, str):
            triggered = self.tag.casefold() in raw_field.casefold()
        elif isinstance(raw_field, dict):
            triggered = bool(raw_field.get(self.tag))
        return {
            "gate_id": self.gate_id,
            "tag": self.tag,
            "triggered": triggered,
            "effect": self.action if triggered else None,
            "authority_created": False,
        }

    def to_dict(self) -> dict:
        return {
            "gate_id": self.gate_id,
            "tag": self.tag,
            "action": self.action,
            "occurrences": self.occurrences,
            "signed_event_ids": list(self.signed_event_ids),
            "predicate_field": self.predicate_field,
            "monotonic": True,
            "authority_created": False,
        }


def compile_seci_gates(
    signed_rejections: list[dict] | tuple[dict, ...],
    *,
    min_occurrences: int = SECI_MIN_OCCURRENCES,
    default_action: str = "hold",
    predicate_field: str = "tags",
) -> list[SECIGate]:
    """Compile recurring signed founder rejection tags (``>= min_occurrences``) into Boolean pre-flight gates.

    Unsigned records and non-reject verdicts are ignored. Attempting to compile a
    non-tightening action (e.g. ``approve`` or ``relax``) raises ``ValueError``.
    """
    if isinstance(min_occurrences, bool) or not isinstance(min_occurrences, int) or min_occurrences < SECI_MIN_OCCURRENCES:
        raise ValueError(f"min_occurrences must be an integer >= {SECI_MIN_OCCURRENCES}")
    if default_action not in SECI_ALLOWED_ACTIONS:
        raise ValueError(f"default_action must be one of {SECI_ALLOWED_ACTIONS}, got {default_action!r}")

    action_rank = {name: idx for idx, name in enumerate(SECI_ALLOWED_ACTIONS)}
    buckets: dict[str, dict[str, object]] = {}
    for idx, rec in enumerate(signed_rejections):
        if not isinstance(rec, dict):
            continue
        if rec.get("signed") is not True:
            continue
        if rec.get("verdict", "reject") != "reject":
            continue
        requested_action = rec.get("action", default_action)
        if requested_action not in SECI_ALLOWED_ACTIONS:
            raise ValueError(
                f"non-tightening SECI action {requested_action!r} refused; allowed={SECI_ALLOWED_ACTIONS}"
            )
        eid = str(rec.get("event_id") or f"signed-reject-{idx}")
        raw_tags = rec.get("rejection_tags")
        if raw_tags is None:
            raw_tags = rec.get("tags")
        if isinstance(raw_tags, str):
            raw_tags = [raw_tags]
        if not isinstance(raw_tags, (list, tuple, set, frozenset)):
            continue
        for tag in raw_tags:
            if not isinstance(tag, str) or not tag.strip():
                continue
            norm_tag = tag.strip().casefold()
            if norm_tag not in buckets:
                buckets[norm_tag] = {"events": {}, "action": requested_action}
            slot = buckets[norm_tag]
            events_map = slot["events"]
            assert isinstance(events_map, dict)
            if eid not in events_map:
                events_map[eid] = True
            cur_action = str(slot["action"])
            if action_rank[requested_action] > action_rank[cur_action]:
                slot["action"] = requested_action

    gates: list[SECIGate] = []
    for norm_tag, slot in buckets.items():
        events_map = slot["events"]
        assert isinstance(events_map, dict)
        eids = tuple(sorted(events_map))
        if len(eids) < min_occurrences:
            continue
        action = str(slot["action"])
        gid = "seci:" + _hashlib.sha256(f"{norm_tag}\0{action}\0{predicate_field}".encode("utf-8")).hexdigest()[:12]
        gates.append(
            SECIGate(
                gate_id=gid,
                tag=norm_tag,
                action=action,
                occurrences=len(eids),
                signed_event_ids=eids,
                predicate_field=predicate_field,
            )
        )
    gates.sort(key=lambda g: (-g.occurrences, g.tag))
    return gates


def apply_seci_preflight(
    candidate: dict,
    gates: list[SECIGate] | tuple[SECIGate, ...],
    *,
    baseline_disposition: str = "recommend",
) -> dict:
    """Apply compiled SECI Boolean gates monotonically without ever relaxing ``ConsequenceGate``."""
    if baseline_disposition not in DISPOSITION_SEVERITY:
        raise ValueError(f"unknown disposition {baseline_disposition!r}; expected {DISPOSITION_SEVERITY}")
    base_rank = DISPOSITION_SEVERITY.index(baseline_disposition)
    cur_rank = base_rank
    consequence_blocked = bool(candidate.get("consequence_gate_blocked", False))
    if consequence_blocked:
        cur_rank = len(DISPOSITION_SEVERITY) - 1  # abstain / blocked

    triggered: list[dict] = []
    for gate in gates:
        if not isinstance(gate, SECIGate):
            raise ValueError("all gates must be SECIGate instances")
        ev = gate.evaluate(candidate)
        if ev["triggered"]:
            triggered.append(ev)
            eff = ev["effect"]
            if eff == "block":
                cur_rank = len(DISPOSITION_SEVERITY) - 1
            elif eff == "hold":
                cur_rank = max(cur_rank, DISPOSITION_SEVERITY.index("handoff"))
            elif eff == "downgrade":
                cur_rank = min(len(DISPOSITION_SEVERITY) - 1, max(cur_rank, base_rank) + 1)
    # Hard monotonic assertion: never relax beyond baseline or ConsequenceGate.
    cur_rank = max(cur_rank, base_rank)
    if consequence_blocked:
        cur_rank = len(DISPOSITION_SEVERITY) - 1
    final_disposition = DISPOSITION_SEVERITY[cur_rank]
    return {
        "baseline_disposition": baseline_disposition,
        "final_disposition": final_disposition,
        "tightened": cur_rank > base_rank,
        "relaxed": False,
        "consequence_gate_blocked": consequence_blocked,
        "consequence_gate_preserved": True,
        "triggered_gates": triggered,
        "authority_created": False,
    }


def compute_pce(value_added_seconds: float, lead_time_seconds: float) -> float:
    """Process Cycle Efficiency: ``PCE = T_va / T_lead``."""
    for label, val in (("value_added_seconds", value_added_seconds), ("lead_time_seconds", lead_time_seconds)):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not _math.isfinite(val):
            raise ValueError(f"{label} must be a finite number")
    t_va = float(value_added_seconds)
    t_lead = float(lead_time_seconds)
    if t_va < 0.0:
        raise ValueError("value_added_seconds must be >= 0")
    if t_lead <= 0.0:
        raise ValueError("lead_time_seconds must be > 0")
    if t_va > t_lead:
        raise ValueError("value_added_seconds cannot exceed lead_time_seconds")
    return t_va / t_lead


def doctrine_update_velocity(
    updates: list[dict] | tuple[dict, ...],
    *,
    window_days: float,
) -> dict:
    """Measure Doctrine Update Velocity over a positive window in days (distinct signed updates)."""
    if isinstance(window_days, bool) or not isinstance(window_days, (int, float)) or not _math.isfinite(window_days) or window_days <= 0:
        raise ValueError("window_days must be finite and > 0")
    seen_ids: set[str] = set()
    for idx, upd in enumerate(updates):
        if isinstance(upd, dict) and upd.get("signed") is True:
            seen_ids.add(str(upd.get("update_id") or upd.get("gate_id") or upd.get("event_id") or f"u-{idx}"))
    count = len(seen_ids)
    w = float(window_days)
    return {
        "update_count": count,
        "window_days": w,
        "updates_per_day": count / w,
        "updates_per_week": (count / w) * 7.0,
        "authority_created": False,
    }

