"""Does a temporary organization beat the simpler form? (WU-04; directive section 39, node N5)

"If the swarm does not outperform the simpler form under the same constraints, retain the simpler form." This module
measures that from the ledger. It dispatches nothing, grants nothing and stops nothing.

A **trial** is a set of ordinary founder-signed missions, one per case and form, that all carry the same signed
``comparison`` declaration. The forms do identical work items (same repository, base commit, objective, acceptance,
allowed paths, time limit and cap; only the worker differs) under the same mission budget:

    one_worker            every item is commissioned to one of the team's own providers
    static_workflow       the team's own item-to-provider assignment, run as a fixed sequence with no organization
    simpler_organization  a team with fewer members, the rest commissioned one by one (only when the team has 3 or
                          more members: below two members there is no organization)
    team                  one ``worker.team`` holding every item

``one_worker`` against ``team`` measures the organization as a whole; ``static_workflow`` isolates it from its
members' specialisation, since it uses exactly the same workers.

What makes the comparison fair is read from the ledger, never declared:

- *declared first*: every arm of the trial is registered before any arm dispatches, so no form, case, metric or
  threshold is chosen after a result;
- *held out*: no work item was ever dispatched on this body before the declaration was complete (the same objective,
  repository, base, acceptance and paths are the same work, whatever the limits, the names or the worker);
- *nothing dropped*: a missing arm leaves the trial INCOMPLETE; an arm that ended without an appraisal having rejected
  its work, or a refuted closure, makes it INVALID: stopping a form is not evidence against it;
- *measured*: an arm the body stopped inside of has no known working time or cost, so its trial is INVALID;
- *re-rolls cost*: the k-th trial of the same team shape must pass at 0.05/k, counting every registered trial;
- *decided once*: a trial is its declared arms, as first completely registered; a later arm changes nothing.

Specs are read tolerantly: worker parameters are free-form at signing, and this reading runs on every body turn, so a
malformed mission may make its own trial INVALID and nothing else.

The team is kept only if, against **every** simpler form, it lost no case the simpler form got accepted, wins an exact
one-sided sign test on the declared metric, and stayed inside the declared cost ratio without asking more of the
founder. A tie retains the simpler form.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from math import comb
import re

from provenance.ledger import sha256_json

FORMS = ("one_worker", "static_workflow", "simpler_organization", "team")     # simplest first
METRICS = ("working_seconds", "cost_usd", "accepted")
ALPHA = 0.05
MIN_CASES = 5          # the fewest cases on which an exact sign test can reach ALPHA (0.5 ** 5 = 0.03125)
KEEP_TEAM, KEEP_SIMPLER, INCOMPLETE, INVALID = "KEEP_TEAM", "KEEP_SIMPLER", "INCOMPLETE", "INVALID"
VERDICTS = (KEEP_TEAM, KEEP_SIMPLER, INCOMPLETE, INVALID)
WORK = ("worker.commission", "worker.team")
FREE = ("order", "provider")               # what may differ between two forms' orders for the same item
LIMITS = ("timeout_seconds", "max_budget_usd")   # how much an order may use, not what the work is
COMMIT = re.compile(r"^[0-9a-f]{40}$")
ENDED = ("ABANDONED", "SUPERSEDED")


class OrganizationError(ValueError):
    pass


# -- reading one mission's form from its signed spec -------------------------------------------------

def item_key(order: dict) -> str:
    """The work item an order states, whoever does it and whatever it is called."""
    return sha256_json({k: v for k, v in order.items() if k not in FREE})


def work_key(order: dict) -> str:
    """The work itself, for asking whether it was done before: new limits or respacing do not make it new work."""
    what = {k: v for k, v in order.items() if k not in FREE + LIMITS}
    what["mode"] = order.get("mode", "repository")
    what["objective"] = " ".join(str(order.get("objective", "")).casefold().split())
    if isinstance(order.get("allowed_paths"), list):
        what["allowed_paths"] = sorted(map(str, order["allowed_paths"]))
    return sha256_json(what)


def held_orders(params) -> tuple[list[dict], bool]:
    """(the work orders a strategy's parameters hold, whether every one could be read)."""
    if not isinstance(params, dict):
        return [], False
    if "members" not in params:
        return [params], True
    members = params["members"] if isinstance(params["members"], list) else [None]
    orders = [m["order"] for m in members if isinstance(m, dict) and isinstance(m.get("order"), dict)]
    return orders, len(orders) == len(members)


def team_shape(params: dict) -> str:
    """The identity of a team across missions: its workers. A role is a label, so renaming one is the same team."""
    return sha256_json(sorted(str(o.get("provider", "claude-code")) for o in held_orders(params)[0]))


def _arm(spec: dict) -> dict:
    """{teams: [[(item, provider)]], alone: [(item, provider)], problems: [...]} of one arm's signed strategies."""
    teams, alone, problems, orders = [], [], [], []
    previous: str | None = None
    advanced = {}
    for s in spec["strategies"]:
        if s.get("capability") not in WORK:
            problems.append(f"{s['action_id']} is not worker work")
            continue
        held, readable = held_orders(s.get("params") or {})
        if not readable or (s["capability"] == "worker.team") != ("members" in (s.get("params") or {})):
            problems.append(f"{s['action_id']} holds a member without a readable work order")
        orders += held
        pairs = [(item_key(o), str(o.get("provider", "claude-code"))) for o in held]
        teams.append(pairs) if s["capability"] == "worker.team" else alone.extend(pairs)
        # One after the other: each step waits for the acceptance the step before it advances.
        if previous is not None and not set(advanced[previous]) & set(s.get("requires", [])):
            problems.append(f"{s['action_id']} does not wait for {previous}")
        previous = s["action_id"]
        advanced[previous] = s["advances"]
    for o in orders:
        if o.get("mode", "repository") == "repository" and not COMMIT.match(str(o.get("base", ""))):
            problems.append(f"order {o.get('order')} does not pin its base commit")
    names = Counter(str(o.get("order")) for o in orders)
    judged = Counter()
    for c in spec["success_checks"]:
        sensor, predicate = c["sensor"], c["predicate"]
        if sensor.get("capability") == "worker.appraise" and predicate == {"op": "equals", "field": "verdict",
                                                                            "value": "ACCEPTED"}:
            judged[str((sensor.get("params") or {}).get("order"))] += 1
        else:
            problems.append(f"check {c['check_id']} is not an independent appraisal of a work item")
    if judged != names or any(n != 1 for n in names.values()):
        problems.append("every work item needs exactly one independent appraisal check")
    return {"teams": teams, "alone": alone, "problems": problems}


def _form_problems(form: str, arm: dict, team: dict) -> list[str]:
    """Why an arm's signed strategies are not the form it claims, given its case's team arm."""
    members = team["teams"][0] if len(team["teams"]) == 1 and not team["alone"] else None
    if members is None:
        return ["the team arm is not one worker.team holding every item"]
    done = [p for t in arm["teams"] for p in t] + arm["alone"]
    out = [] if Counter(k for k, _ in done) == Counter(k for k, _ in members) else \
        ["it does not do exactly the team's work items"]
    providers = {p for _, p in done}
    if form == "one_worker" and (arm["teams"] or len(providers) != 1 or not providers <= {p for _, p in members}):
        out.append("it is not one of the team's own workers doing every item alone")
    if form == "static_workflow" and (arm["teams"] or Counter(done) != Counter(members)):
        out.append("it is not the team's own assignment run as a sequence")
    if form == "simpler_organization" and (not arm["teams"] or any(len(t) >= len(members) for t in arm["teams"])
                                           or Counter(done) != Counter(members)):
        out.append("it is not a smaller team of the same workers")
    return out


# -- measuring one arm -------------------------------------------------------------------------------

def _seconds(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def _union(intervals: list) -> float:
    total, end = 0.0, float("-inf")
    for a, b in sorted(intervals):
        if b > end:
            total += b - max(a, end)
            end = b
    return round(total, 3)


class _Ledger:
    """The replays every arm is read from, taken once."""

    def __init__(self, journal):
        from greg.missions import MissionBook
        from greg.sop import _mission_costs
        self.journal = journal
        self.seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
        self.registered = journal.replay("mission.registered")
        self.missions = MissionBook(journal).missions
        self.appraised = {e.payload["mission_id"]: e.payload["verdict"] for e in journal.replay("mission.appraised")}
        self.interventions = _mission_costs(journal)
        self.dispatched, self.acted = {}, {}
        self.items = {}                                    # item -> [(seq, mission)] of every dispatch that named it
        specs = {e.payload["mission_id"]: e.payload["spec"] for e in self.registered}
        for e in journal.replay("mission.dispatching"):
            mid = e.payload["mission_id"]
            if e.payload.get("capability") not in WORK:
                continue
            self.dispatched.setdefault(mid, []).append(e)
            step = next((x for x in specs.get(mid, {}).get("strategies", [])
                      if x["action_id"] == e.payload["action_id"]), {})
            for o in held_orders(step.get("params") or {})[0]:
                self.items.setdefault(work_key(o), []).append((self.seq.get(e.event_id, 0), mid))
        for e in journal.replay("mission.action"):
            if e.payload.get("capability") in WORK:
                self.acted.setdefault(e.payload["mission_id"], []).append(e)
        latest = {}                                        # (mission, check) -> did its last reading reject the work
        for e in journal.replay("mission.observed"):
            mid = e.payload["mission_id"]
            if mid not in self.acted:
                continue
            latest[(mid, e.payload["check_id"])] = False
            if e.payload.get("passed") or not e.payload.get("receipt"):
                continue
            found = journal.ledger.find(e.payload["receipt"])
            result = (found.payload.get("result") if found else None) or {}
            latest[(mid, e.payload["check_id"])] = (result.get("output") or {}).get("verdict") == "REJECTED"
        self.rejected = {mid for (mid, _), said in latest.items() if said}

    def outcome(self, mid: str) -> dict:
        m = self.missions.get(mid)
        status = m.status if m else "UNREGISTERED"
        begun = {(e.payload["action_id"], e.payload["attempt"]): e.occurred_at for e in self.dispatched.get(mid, [])}
        intervals, known, open_ = [], True, set(begun)
        for e in self.acted.get(mid, []):
            key = (e.payload["action_id"], e.payload.get("attempt"))
            if key in open_:
                open_.discard(key)
                intervals.append((_seconds(begun[key]), _seconds(e.occurred_at)))
            known = known and not str(e.payload.get("spend_basis", "")).startswith(("signed_cap", "reserved"))
        verdict = self.appraised.get(mid)
        state = ("ACCEPTED" if status == "ACHIEVED" and verdict == "VERIFIED" else
                 "NOT_ACCEPTED" if status in ENDED or status == "ACHIEVED" and verdict == "REFUTED" else "PENDING")
        judged = status == "ACHIEVED" or mid in self.rejected
        broken = any(e.payload.get("status") in ("UNCERTAIN", "RECONCILED_NOT_EXECUTED")
                     for e in self.acted.get(mid, []))
        return {"mission_id": mid, "state": state, "judged": judged, "interrupted": broken,
                "working_seconds": _union(intervals),
                "cost_usd": round(m.committed_usd, 6) if m else 0.0, "cost_known": known,
                "founder_interventions": sum(self.interventions[mid]["interventions"].values())
                if mid in self.interventions else 0}


# -- the verdict -------------------------------------------------------------------------------------

def sign_test(wins: int, losses: int) -> float:
    """Exact one-sided probability of at least ``wins`` in ``wins + losses`` fair flips; 1.0 when nothing differs."""
    n = wins + losses
    return round(sum(comb(n, k) for k in range(wins, n + 1)) / 2 ** n, 6) if n else 1.0


def _versus(form: str, cases: list, declared: dict, alpha: float) -> dict:
    """The team against one simpler form, paired by case."""
    metric, lift = declared["metric"], float(declared["min_lift"])
    wins = losses = ties = 0
    lost = []
    team_cost = base_cost = team_asks = base_asks = 0.0
    unknown = False
    for c in cases:
        t, b = c["arms"]["team"], c["arms"][form]
        team_cost, base_cost = team_cost + t["cost_usd"], base_cost + b["cost_usd"]
        team_asks, base_asks = team_asks + t["founder_interventions"], base_asks + b["founder_interventions"]
        unknown = unknown or not (t["cost_known"] and b["cost_known"])
        ok_t, ok_b = t["state"] == "ACCEPTED", b["state"] == "ACCEPTED"
        if ok_b and not ok_t:
            losses += 1
            lost.append(c["case"])
        elif ok_t and not ok_b:
            wins += 1
        elif not ok_t or metric == "accepted":
            ties += 1
        elif t[metric] <= b[metric] * (1 - lift) and t[metric] < b[metric]:
            wins += 1
        elif t[metric] > b[metric]:
            losses += 1
        else:                                   # not better by the declared lift: not a win
            ties += 1
    p = sign_test(wins, losses)
    why = []
    if lost:
        why.append(f"the team lost accepted work: {', '.join(lost)}")
    if p > alpha:
        why.append(f"{wins} wins, {losses} losses and {ties} ties on {metric}: p={p} is above {round(alpha, 6)}")
    if team_cost > base_cost * float(declared["max_cost_ratio"]) + 1e-9:
        why.append(f"it cost ${team_cost:.4f} against ${base_cost:.4f}, above the declared ratio "
                   f"{declared['max_cost_ratio']}")
    if metric == "cost_usd" and unknown:
        why.append("some spend is booked at its cap, not measured, so cost cannot decide")
    if team_asks > base_asks:
        why.append(f"it asked the founder {int(team_asks)} times against {int(base_asks)}")
    return {"beats": not why, "wins": wins, "losses": losses, "ties": ties, "p_one_sided": p,
            "team_cost_usd": round(team_cost, 6), "form_cost_usd": round(base_cost, 6), **({"why_not": why} if why else {})}


def _limits(spec: dict) -> str:
    """What the founder allowed an arm, apart from what must differ by form: its capabilities and its steps."""
    cone = {k: v for k, v in spec["light_cone"].items() if k != "capabilities"}
    cone["budget_usd"] = float(cone["budget_usd"])
    return sha256_json([cone, spec.get("closure"), spec.get("priority"), spec.get("standing_reconciliation"),
                        bool(spec.get("pre_approved_steps"))])


def _declared_arms(arms: list) -> list:
    """The arms up to the first moment every declared one was registered. Later ones cannot reopen the trial."""
    declared = arms[0].payload["spec"]["comparison"]
    waiting = {(c, f) for c in declared["cases"] for f in declared["forms"]}
    for n, e in enumerate(arms, 1):
        waiting.discard((e.payload["spec"]["comparison"]["case"], e.payload["spec"]["comparison"]["form"]))
        if not waiting:
            return arms[:n]
    return arms


def _judged(trial: str, arms: list, book: _Ledger, attempt_of) -> dict:
    """One trial's verdict. What cannot be read decides nothing, and never stops the reading of the others."""
    try:
        return _judge(trial, arms, book, attempt_of)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return {"trial": trial, "metric": None, "verdict": INVALID,
                "why": [f"an arm cannot be read ({type(exc).__name__}: {exc})"]}


def _judge(trial: str, arms: list, book: _Ledger, attempt_of) -> dict:
    specs = [e.payload["spec"] for e in arms]
    declared = specs[0]["comparison"]
    problems = []
    if any({k: v for k, v in s["comparison"].items() if k not in ("case", "form")}
           != {k: v for k, v in declared.items() if k not in ("case", "form")} for s in specs):
        problems.append("the arms do not carry one identical declaration")
    wanted = {(c, f) for c in declared["cases"] for f in declared["forms"]}
    got = Counter((s["comparison"]["case"], s["comparison"]["form"]) for s in specs)
    if set(got) - wanted or any(n > 1 for n in got.values()):
        problems.append("an arm is undeclared or registered twice")
    out = {"trial": trial, "metric": declared["metric"], "min_lift": declared["min_lift"],
           "max_cost_ratio": declared["max_cost_ratio"], "cases_declared": len(declared["cases"]),
           "forms": list(declared["forms"])}
    team_specs = [s for s in specs if s["comparison"]["form"] == "team"]
    shapes = {team_shape(st.get("params") or {}) for s in team_specs for st in s["strategies"]
              if st.get("capability") == "worker.team"}
    if len(shapes) == 1:
        out["team_shape"] = next(iter(shapes))
        out["attempt"] = attempt_of(out["team_shape"], trial)
        out["alpha"] = round(ALPHA / out["attempt"], 6)
    elif team_specs:
        problems.append("the team is not the same shape in every case")
    missing = sorted(f"{c}/{f}" for c, f in wanted - set(got))
    if missing and not problems:
        return {**out, "verdict": INCOMPLETE, "why": ["not registered: " + ", ".join(missing)]}
    if problems:
        return {**out, "verdict": INVALID, "why": problems}

    by = {(s["comparison"]["case"], s["comparison"]["form"]): s for s in specs}
    parsed = {k: _arm(s) for k, s in by.items()}
    seen: Counter = Counter()
    for case in declared["cases"]:
        team = parsed[(case, "team")]
        seen.update(work_key(o) for s in by[(case, "team")]["strategies"] for o in held_orders(s.get("params") or {})[0])
        if len(team["teams"]) == 1 and (len(team["teams"][0]) > 2) != ("simpler_organization" in declared["forms"]):
            problems.append(f"{case}: a smaller team is compared exactly when the team has three or more members")
        if len({_limits(by[(case, f)]) for f in declared["forms"]}) != 1:
            problems.append(f"{case}: the forms were signed different budgets, horizons or other limits")
        for f in declared["forms"]:
            arm = parsed[(case, f)]
            problems += [f"{case}/{f}: {p}" for p in arm["problems"] + _form_problems(f, arm, team)]
    if any(n > 1 for n in seen.values()):
        problems.append("two cases hold the same work item, so they are not separate evidence")
    ids = {s["mission_id"] for s in specs}
    complete = max(book.seq.get(e.event_id, 0) for e in arms)
    first = min([book.seq.get(e.event_id, 0) for m in ids for e in book.dispatched.get(m, [])], default=None)
    if first is not None and first < complete:
        problems.append("an arm was dispatched before the whole trial was signed and registered")
    if [k for k in seen for at, _ in book.items.get(k, []) if at < complete]:
        problems.append("a work item had already been dispatched on this body: it is not held out")
    cases = [{"case": c, "arms": {f: book.outcome(by[(c, f)]["mission_id"]) for f in declared["forms"]}}
             for c in declared["cases"]]
    out["cases"] = cases
    for c in cases:
        for f, a in c["arms"].items():
            if a["state"] == "NOT_ACCEPTED" and not a["judged"]:
                problems.append(f"{c['case']}/{f} was ended before its work was judged: a dropped arm decides nothing")
            if a["interrupted"]:
                problems.append(f"{c['case']}/{f} was interrupted, so its working time and cost are not measured")
    if problems:
        return {**out, "verdict": INVALID, "why": sorted(set(problems), key=problems.index)}
    pending = [f"{c['case']}/{f}" for c in cases for f, a in c["arms"].items() if a["state"] == "PENDING"]
    if pending:
        return {**out, "verdict": INCOMPLETE, "why": ["not finished and appraised: " + ", ".join(pending)]}
    simpler = [f for f in FORMS if f in declared["forms"] and f != "team"]
    out["versus"] = {f: _versus(f, cases, declared, ALPHA / out["attempt"]) for f in simpler}
    retain = next((f for f in simpler if not out["versus"][f]["beats"]), None)
    return {**out, "verdict": KEEP_TEAM if retain is None else KEEP_SIMPLER, "retain": retain or "team",
            **({"why": [f"{retain}: {w}" for w in out["versus"][retain]["why_not"]]} if retain else {})}


def trials(journal) -> list[dict]:
    """Every declared trial on this ledger with its verdict, in the order they were first registered."""
    groups: dict[str, list] = {}
    for e in journal.replay("mission.registered"):
        declared = e.payload["spec"].get("comparison")
        if declared:
            groups.setdefault(declared["trial"], []).append(e)
    if not groups:
        return []
    groups = {trial: _declared_arms(arms) for trial, arms in groups.items()}
    book = _Ledger(journal)
    order: dict[str, list] = {}                # team shape -> the trials that used it, as first registered
    for trial, arms in groups.items():
        for e in arms:
            for s in e.payload["spec"]["strategies"]:
                if s.get("capability") == "worker.team" and e.payload["spec"]["comparison"]["form"] == "team":
                    seen = order.setdefault(team_shape(s.get("params") or {}), [])
                    if trial not in seen:
                        seen.append(trial)
    return [_judged(trial, arms, book, lambda shape, t: order[shape].index(t) + 1) for trial, arms in groups.items()]


def settled(judged: list) -> dict[str, dict]:
    """team shape -> its latest decided trial. A later result replaces an earlier one, in either direction."""
    return {t["team_shape"]: t for t in judged if t["verdict"] in (KEEP_TEAM, KEEP_SIMPLER)}


def outperformed(journal) -> dict[str, str]:
    """team shape -> the trial in which a simpler form was retained over it. Mission selection reads this
    (greg/routing.py): where a mission signs both the team and another route, the other route goes first."""
    return {shape: t["trial"] for shape, t in settled(trials(journal)).items() if t["verdict"] == KEEP_SIMPLER}


# -- composing a trial's missions for the founder to sign ----------------------------------------------

def compose(trial: dict) -> list[dict]:
    """The missions of one trial, from the founder's description of it; nothing is signed or run here.

    ``trial``: {trial, objective, metric, min_lift, max_cost_ratio, horizon, team: [{role, provider}],
    one_worker: provider, cases: [{case, items: {role: work order without order/provider}}]}."""
    try:
        name, team, cases = str(trial["trial"]), list(trial["team"]), list(trial["cases"])
        provider_of = {str(m["role"]): str(m["provider"]) for m in team}
        single, horizon = str(trial["one_worker"]), str(trial["horizon"])
        declared = {"trial": name, "metric": trial["metric"], "min_lift": trial["min_lift"],
                    "max_cost_ratio": trial["max_cost_ratio"]}
        items = {str(c["case"]): dict(c["items"]) for c in cases}
    except (KeyError, TypeError) as exc:
        raise OrganizationError(f"the trial is missing or malforms {exc}") from None
    roles = list(provider_of)
    if len(roles) != len(team) or not 2 <= len(roles) <= 8:
        raise OrganizationError("a team has 2 to 8 members with distinct roles")
    if len(items) != len(cases) or len(items) < MIN_CASES:
        raise OrganizationError(f"a trial needs at least {MIN_CASES} distinct cases: fewer can never pass its test")
    if single not in provider_of.values():
        raise OrganizationError("one_worker names one of the team's own providers")
    if any(set(i) != set(roles) for i in items.values()):
        raise OrganizationError("every case gives one work item to each role")
    forms = [f for f in FORMS if f != "simpler_organization" or len(roles) > 2]
    declared.update(cases=list(items), forms=forms)
    out = []
    for case, work in items.items():
        budget = round(sum(float(o["max_budget_usd"]) for o in work.values()), 6)

        def order(role, provider):
            return {**work[role], "order": f"{case}-{role}", "provider": provider}

        def alone(role, provider):
            o = order(role, provider)
            return {"capability": "worker.commission", "target": f"work:{o['order']}", "params": o,
                    "cost_usd": float(o["max_budget_usd"]), "does": [role], "action_id": f"do-{role}"}

        def together(some):
            cap = round(sum(float(work[r]["max_budget_usd"]) for r in some), 6)
            return {"capability": "worker.team", "target": f"team:{name}", "cost_usd": cap, "does": list(some),
                    "action_id": "field-team",
                    "params": {"team": name, "objective": str(trial["objective"]), "max_budget_usd": cap,
                               "members": [{"role": r, "order": order(r, provider_of[r])} for r in some]}}
        plans = {"one_worker": [alone(r, single) for r in roles],
                 "static_workflow": [alone(r, provider_of[r]) for r in roles],
                 "simpler_organization": [together(roles[:-1]), alone(roles[-1], provider_of[roles[-1]])],
                 "team": [together(roles)]}
        for form in forms:
            steps, before = [], []
            for step in plans[form]:
                advances = [f"{r}_accepted" for r in step.pop("does")]
                steps.append({**step, "advances": advances, **({"requires": before} if before else {}),
                              "rationale": f"{form.replace('_', ' ')} arm of trial {name}, case {case}"})
                before = advances
            capabilities = sorted({s["capability"] for s in steps} | {"worker.appraise"})
            out.append({
                "mission_id": f"m:org-{name}-{case}-{form.replace('_', '-')}",
                "founder_expression": f"{trial['objective']} ({form.replace('_', ' ')}, case {case} of trial {name})",
                "intended_effect": "the same work, done by this form, so the cheapest sufficient form can be kept",
                "priority": 50, "closure": {"kind": "bounded"},
                "comparison": {**declared, "case": case, "form": form},
                "success_checks": [{"check_id": f"{r}_accepted", "description": f"{case}-{r} is independently accepted",
                                    "sensor": {"capability": "worker.appraise", "params": {"order": f"{case}-{r}"},
                                               "target": f"work:{case}-{r}"},
                                    "predicate": {"op": "equals", "field": "verdict", "value": "ACCEPTED"}}
                                   for r in roles],
                "strategies": steps,
                "light_cone": {"capabilities": capabilities, "targets": [f"team:{name}", "work:*"],
                               "max_consequence_class": "internal_write", "budget_usd": budget, "horizon": horizon}})
    return out
