"""Default Routing learned from receipts: the Spider-Web compounding loop.

    mission execution -> receipts -> track record per capability
      -> reliability estimate -> strategy choice for the NEXT mission
      -> routing decision recorded -> compared with its outcome

Reliability is a Laplace (Beta(1,1)) estimate over retained outcomes, so an
unknown capability starts at 0.5 and every verified success or failure moves it.

Proof feeds routing (verification weighting, after memory/causal.py): when the
independent appraiser REFUTES a closure because its receipts or the re-observed
world do not hold, every capability that acted for that mission loses reliability.
A refutation for reasons that are not the capability's (signature, inbox, replay
boundary) does not move routing, and neither does a check the appraiser left open
because it ran no sensor for it or read the world too late (``not_established`` on
the appraisal: nothing was measured against the capability). Appraiser-VERIFIED
actions are counted apart.
Failures a capability demonstrably learned from (greg.resilience ANTIFRAGILE_EVIDENCE: measurably better after them
AND an attributable learning artifact) stop counting against it (antifragile_credit); nothing else does.
Each dispatched attempt is one outcome: a founder reconciliation of an UNCERTAIN
dispatch replaces that attempt's outcome and, having no receipt, is counted apart
(founder_reconciled) and never moves reliability.
Knowledge is institutional and cross-mission: one mission's failure changes the
next mission's routing. Nothing here grants authority; it only ranks options
that are already inside the founder-signed light cone.
"""
from __future__ import annotations

from collections import defaultdict
import re

from greg.journal import Journal

# The one form the engine blames an execution in (greg.missions fold): "executed but <check> still failing: <detail>".
_BLAME = re.compile(r"executed but (.+?) still failing: ", re.S)

SUCCESS = {"DONE"}
FAILURE = {"REFUSED", "UNAVAILABLE", "UNCERTAIN", "RECONCILED_NOT_EXECUTED"}
EFFECT_CHECKS = ("checks_rederived_from_receipts", "world_reobserved")  # appraiser checks a capability owns


RECONCILIATION_ROUTES = ("founder_reconciliation", "standing_reconciliation", "retry_reconciliation")


def founder_reconciled(action: dict) -> bool:
    """A statement about an UNCERTAIN dispatch, not a receipted execution: the founder's own, or one settled under
    the founder's signed standing mandate with a recorded proof (greg.workers.inert_interruption_proof).

    Records written before 2026-10-14 name no route; their reasons still say so."""
    return not action.get("receipt") and (action.get("route") in RECONCILIATION_ROUTES or any(
        str(r).startswith("founder reconciliation: ") for r in action.get("reasons") or ()))


def dispatch_outcomes(events):
    """Each dispatch's outcome counted once. A founder's RECONCILED_NOT_EXECUTED settles an UNCERTAIN dispatch whose
    failure was already counted (same mission, action and attempt), so it is not a second failure, even when it
    carries the capability for its spend record (a metered run's booked cap). A settlement with no UNCERTAIN before
    it is still counted."""
    uncertain = set()
    for event in events:
        data = event.payload
        dispatch = (data.get("mission_id"), data.get("action_id"), data.get("attempt"))
        if data.get("status") == "UNCERTAIN":
            uncertain.add(dispatch)
        elif data.get("status") == "RECONCILED_NOT_EXECUTED" and dispatch in uncertain:
            continue
        yield event


def track_record(journal: Journal) -> dict[str, dict]:
    record = defaultdict(lambda: {"done": 0, "failed": 0, "ineffective": 0, "refuted": 0, "verified": 0,
                                  "founder_reconciled": 0})
    appraisals = {}
    for event in journal.replay("mission.appraised"):
        data = event.payload
        left_open = data.get("not_established") or ()     # False without a measurement: not the capability's
        effect_ok = all(data.get("checks", {}).get(c, False) or c in left_open for c in EFFECT_CHECKS)
        if data["verdict"] == "VERIFIED":
            appraisals[data["mission_id"]] = "verified"
        elif data["verdict"] == "REFUTED" and not effect_ok:
            appraisals[data["mission_id"]] = "refuted"
        else:
            appraisals.pop(data["mission_id"], None)
    # One outcome per dispatched attempt: a founder reconciliation of an UNCERTAIN dispatch is a later fact
    # about the same (mission, action, attempt) and replaces it; it never adds a second outcome.
    attempts = {}
    for index, event in enumerate(journal.replay("mission.action")):
        data = event.payload
        key = (data.get("mission_id"), data.get("action_id"), data["attempt"]) if "attempt" in data else index
        prior = attempts.get(key)
        if prior is not None and not data.get("capability"):     # legacy reconciliations name no capability
            data = {**data, "capability": prior.get("capability")}
        attempts[key] = data
    for data in attempts.values():
        capability = data.get("capability")
        if not capability:
            continue
        if data["status"] in SUCCESS and founder_reconciled(data):
            record[capability]["founder_reconciled"] += 1     # no receipt: neither a success nor a failure
        elif data["status"] in SUCCESS:
            record[capability]["done"] += 1
            if data.get("mission_id") in appraisals:
                record[capability][appraisals[data["mission_id"]]] += 1
        elif data["status"] in FAILURE and data.get("failure_class") == "transient":
            continue    # a dependency outage (an organ timed out or would not start): the host's, not the capability's
        elif data["status"] in FAILURE:
            record[capability]["failed"] += 1
    for event in current_outcomes(journal):
        if event.payload["verdict"] == "ineffective":
            record[event.payload.get("capability") or "?"]["ineffective"] += 1
    if "worker.team" in record:
        from greg import organizations
        # Which team shapes a simpler form was retained over, by a founder-signed trial on this body (WU-04).
        retained = organizations.outperformed(journal)
        if retained:
            record["worker.team"]["outperformed"] = retained
    for capability, learned in antifragile_credit(journal).items():
        if capability in record and record[capability]["failed"]:
            record[capability]["learned_from"] = min(learned, record[capability]["failed"])
    return dict(record)


def antifragile_credit(journal) -> dict[str, int]:
    """Evidence-gated antifragility (directive 2026-10-07, section 21): capability -> the failures GREG measurably
    learned from, which routing then stops holding against it.

    Only a capability whose greg.resilience verdict is ANTIFRAGILE_EVIDENCE earns credit: at least MIN_FAILURES
    failures, completion after them materially above completion before, AND a learning artifact attributable to that
    capability recorded after its first failure (a strategy excluded by the founder's signed critique of one of its
    failed actions, or an evaluated improvement or closed regression naming it). That artifact is evidence
    independent of the capability's own receipts. Improvement without it
    (IMPROVED_AFTER_FAILURE_WITHOUT_LEARNING_RECORD), redundancy, or a mere proposal earns nothing. The credit covers
    the failures up to the artifact; later failures count in full. A ledger the resilience projection cannot read
    (times without a timezone) earns nothing: the gate fails closed."""
    from greg import resilience
    try:
        verdicts = resilience.after_failure(journal)
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}
    return {cap: v["failures_before_learning"] for cap, v in verdicts.items()
            if v["verdict"] == "ANTIFRAGILE_EVIDENCE" and v.get("failures_before_learning")}


def material(outcome: dict) -> tuple:
    """What a ``routing.outcome`` says about its execution, without the observation's wording.

    An outcome is material in its verdict, the capability it judges, the receipt of the execution it judges and the
    check it blames. The rest of its reason is the latest observation's detail, which moves while the blame stands
    (another step moves the same check part way): a new wording of the same blame is not a new outcome. A reason that
    names no check in the engine's one form (truncated, or written by something else) is material word for word, so
    nothing unrecognised is ever deduplicated away. The ``supersedes`` link is bookkeeping, not content."""
    reason = str(outcome.get("reason") or "")
    blamed = _BLAME.match(reason)
    return (outcome.get("verdict"), outcome.get("capability"), outcome.get("receipt"),
            blamed.group(1) if blamed else reason)


def outcome_chains(journal: Journal) -> list[tuple]:
    """(first record, current record) of every routing outcome, in ledger order of the first.

    A material change to an execution's outcome is appended as a revision naming the record it ``supersedes``; history
    is never edited. The current record is the one nothing supersedes. Records that supersede nothing and are
    superseded by nothing (every legacy record) are their own chain."""
    events = journal.replay("routing.outcome")
    by_id = {e.event_id: e for e in events}
    successor = {e.payload["supersedes"]: e for e in events if e.payload.get("supersedes") in by_id}
    chains = []
    for e in events:
        if e.payload.get("supersedes") in by_id:
            continue                    # a revision belongs to the chain of the record it supersedes
        head, seen = e, {e.event_id}
        while head.event_id in successor and successor[head.event_id].event_id not in seen:
            head = successor[head.event_id]
            seen.add(head.event_id)
        chains.append((e, head))
    return chains


def current_outcomes(journal: Journal) -> list:
    """The current routing outcome of each judged execution: a superseded record no longer counts (it stays in the
    journal as history), so one execution moves routing once however often its outcome was corrected."""
    return [head for _, head in outcome_chains(journal)]


def reliability(record: dict | None) -> float:
    if not record:
        return 0.5
    penalties = record.get("ineffective", 0) + record.get("refuted", 0)
    good = record["done"] - penalties
    bad = record["failed"] - record.get("learned_from", 0) + penalties     # antifragile_credit: evidence-gated
    return (max(good, 0) + 1) / (max(good, 0) + bad + 2)


def score(*, gain: int, reliability_estimate: float, cost_usd: float, value_per_check_usd: float) -> float:
    """Expected discrepancy value closed minus spend (both in dollars)."""
    return gain * reliability_estimate * value_per_check_usd - cost_usd


def routing_knowledge(journal: Journal) -> list[dict]:
    rows = []
    for capability, record in sorted(track_record(journal).items()):
        rows.append({"capability": capability, **record, "reliability": round(reliability(record), 3)})
    return rows


def cognitive_knowledge(journal: Journal) -> list[dict]:
    """Conditional outcome projection; never edits routing weights or protected policy.

    Latest corrections supersede, not erase. Missing outcomes stay unscored.
    Benchmark, synthetic and observed tiers cannot lend each other credibility.
    """
    from greg.cognition.seed_path import claim_ran
    latest = {}
    for event in journal.replay('cognition.outcome'):
        latest[event.payload['receipt_id']] = event.payload
    receipts = {e.payload['receipt_id']: e.payload for e in journal.replay('cognition.receipt')}
    groups = {}
    import json
    for outcome in latest.values():
        methods = outcome['methods']
        if 'unexecuted_methods' not in outcome:
            # An outcome retained before 0.2.2 listed every claim: count only the claims that ran (verified 2026-10-21).
            claims = (receipts.get(outcome['receipt_id']) or {}).get('claims') or []
            methods = [m for m, c in zip(methods, claims) if claim_ran(c)]
        for method in methods:
            key = json.dumps([method, outcome['tier'], outcome['conditions']], sort_keys=True)
            row = groups.setdefault(key, {'method': method, 'tier': outcome['tier'],
                'conditions': outcome['conditions'], 'observations': 0, 'missing': 0, 'scores': [],
                'authority_created': False, 'routing_update': 'none; held-out promotion gate required'})
            row['observations'] += 1
            if outcome['score'] is None:
                row['missing'] += 1
            else:
                row['scores'].append(outcome['score'])
    return [groups[k] for k in sorted(groups)]


# Sensors and acquired readers. A method that did not measure the world is recorded on
# mission.observed with a detail the engine prefixes "sensor " (the same marker as
# greg.missions.measured). Later selection reads this projection. It is recomputed from
# the journal, bounded to the newest observations, and it never receives or rewrites a
# signed check.
OBSERVATION_WINDOW = 64


def observation_method_failed(observation: dict) -> bool:
    """True when this observation's method failed to measure the world.

    A predicate miss is a measurement: its detail does not start with "sensor ". A reading the Mind declined
    (``declined``: a compile receipt with no answer and no host stop) carries that marker so that nobody is blamed
    for it, but the method ran and answered as it should: a prohibition or a named deficit is not its failure.
    """
    return str(observation.get("detail", "")).startswith("sensor ") and not observation.get("declined")


def observation_competence(journal) -> dict[str, dict]:
    """Latest retained outcome per capability, inside the newest OBSERVATION_WINDOW observations that name one.

    ``method_failed`` is the only fact selection uses. Older than the window, a failure no longer ranks.
    No journal, no memory. The payloads are not copied back and are not signed checks.
    """
    if journal is None:
        return {}
    named = [e.payload for e in journal.replay("mission.observed")
             if isinstance(e.payload, dict) and e.payload.get("capability")]
    latest = {}
    for payload in named[-OBSERVATION_WINDOW:]:
        latest[payload["capability"]] = {"method_failed": observation_method_failed(payload)}
    return latest


def observation_record(journal) -> dict[str, dict]:
    """Every retained observation per capability: how many measured the world and how many did not.

    The same fact ``observation_competence`` reads (``observation_method_failed``), counted over the whole journal
    rather than the latest one in a window, so ``reliability`` can be read for a sensor as for an actor:
    ``{"done": measured, "failed": failed}``. A predicate miss is a measurement. Read-only; no authority."""
    if journal is None:
        return {}
    record: dict[str, dict] = {}
    for event in journal.replay("mission.observed"):
        payload = event.payload if isinstance(event.payload, dict) else {}
        capability = payload.get("capability")
        if not capability:
            continue
        row = record.setdefault(capability, {"done": 0, "failed": 0})
        row["failed" if observation_method_failed(payload) else "done"] += 1
    return record


def rank_observation_methods(items, competence: dict, capability_id):
    """Stable order: a method whose latest in-window observation failed sorts after the others.

    Nothing is removed. ``items`` are not signed checks; this does not write into them.
    """
    return sorted(items, key=lambda item: 1 if competence.get(capability_id(item), {}).get("method_failed") else 0)
