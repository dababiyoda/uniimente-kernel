"""Backcast GPS: where GREG stands on the developmental path, from its own evidence.

The path (greg/path.json) runs from the current node to the founder's destination.
Founder corrections reroute it; they do not delete it (INTENT-2026-09-30-DEVELOPMENTAL-
INHERITANCE). Every founder-intended capability horizon stays on it at the node where
it becomes buildable, classified by present feasibility, never claimed as present.

Exactly one node is operationally primary: the first whose exit evidence does not
hold. A ledger predicate reports structural evidence, not external founder/body
verification, and it moves the path only at the founder tier (one rule, N1-N7).
Exit evidence comes from the body's ledger where a predicate exists; a node
without a predicate is never counted as passed, however much code exists for it.
Repository-attested nodes (N0) are labeled as such. Nothing here writes history,
grants authority or changes the destination.

Mechanism extracted from PR #68's planning model (node gate, single bottleneck metric,
exit evidence, pivot and kill conditions; a claim without evidence refs is
'unresolved'), wired to GREG's ledger-derived metrics.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import re

from greg import asks, metrics
from greg.journal import Journal

PATH_FILE = Path(__file__).with_name("path.json")
FEASIBILITY = ("CURRENTLY_BUILDABLE", "BUILDABLE_AFTER_PREREQUISITE", "REQUIRES_RESEARCH",
               "REQUIRES_ECONOMIC_SCALE", "REQUIRES_HARDWARE_MATURITY", "REQUIRES_LEGAL_INSTITUTIONAL_CAPACITY",
               "FRONTIER", "CURRENTLY_SCIENCE_FICTION")
EVIDENCE_STATUS = ("verified_by_execution", "verified_by_inspection", "asserted", "unresolved")
EVIDENCE_SOURCES = ("repository", "ledger", "external")
# Directive 2026-10-07 sections 25-26: every frontier capability keeps its backcast; none disappears.
BUILDABILITY = ("BUILDABLE_NOW", "EXPERIMENTAL_NOW", "FRONTIER_RESEARCH", "SCIENCE_FICTION_DESCENDANT")
BACKCAST_FIELDS = ("destination", "current_precursor", "missing_capabilities", "active_gate", "gate_crossing_evidence",
                   "dependencies", "single_bottleneck_metric", "nearest_falsifiable_experiment", "buildability_status",
                   "risk", "authority_implications", "activation_condition")


class PathError(ValueError):
    pass


def load(path: Path = PATH_FILE) -> dict:
    data = json.loads(Path(path).read_text())
    validate(data)
    return data


def validate(data: dict) -> None:
    nodes = data.get("nodes") or []
    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)) or not ids:
        raise PathError("node ids must be present and unique")
    for node in nodes:
        for field in ("title", "outcome", "gate", "sbm", "exit_evidence", "evidence_source", "evidence_status"):
            if not node.get(field):
                raise PathError(f"{node['id']}: missing {field}")
        if node["evidence_source"] not in EVIDENCE_SOURCES:
            raise PathError(f"{node['id']}: unknown evidence source")
        if node["evidence_status"] not in EVIDENCE_STATUS:
            raise PathError(f"{node['id']}: unknown evidence status")
        if node["evidence_status"] != "unresolved" and not node.get("evidence_refs"):
            raise PathError(f"{node['id']}: evidence without refs must be 'unresolved' (PR #68 invariant)")
        predicate = node.get("predicate")
        if predicate is not None and predicate not in PREDICATES:
            raise PathError(f"{node['id']}: unknown predicate {predicate!r}")
        if node["evidence_source"] == "repository" and not node.get("attested"):
            raise PathError(f"{node['id']}: a repository-attested node must say what is attested")
        for kind in node.get("may_be_pulled_forward_by", []):
            if not isinstance(kind, str) or not kind.isupper():
                raise PathError(f"{node['id']}: pull-forward triggers are decision kinds")
        # Which tests build the node's structure (greg path --build). Their existence is a unit test's job, not
        # this load's: `greg path` must run on an install that ships without tests/.
        rehearsal = node.get("rehearsal")
        if rehearsal is not None and not (isinstance(rehearsal, list) and rehearsal
                                          and all(isinstance(r, str) and "::" in r for r in rehearsal)):
            raise PathError(f"{node['id']}: rehearsal names pytest node ids (path::test)")
    for horizon in data.get("horizons") or []:
        for field in ("covers", "intended_effect", "node", "feasibility", "current_reality",
                      "nearest_precursor", "activation_evidence", "founder_sources"):
            if not horizon.get(field):
                raise PathError(f"horizon {horizon.get('id')}: missing {field}")
        if horizon["node"] not in ids:
            raise PathError(f"horizon {horizon['id']}: unknown node {horizon['node']}")
        if horizon["feasibility"] not in FEASIBILITY:
            raise PathError(f"horizon {horizon['id']}: unknown feasibility {horizon['feasibility']}")
        if horizon["feasibility"] != "CURRENTLY_BUILDABLE" and not horizon.get("prerequisite") \
                and horizon["feasibility"] not in ("FRONTIER",):
            raise PathError(f"horizon {horizon['id']}: a later capability names its prerequisite")
    horizon_ids = {h["id"] for h in data.get("horizons") or []}
    _validate_succession(nodes, ids, {h["id"]: h["node"] for h in data.get("horizons") or []})
    for item in data.get("frontier_backcasts") or []:
        missing = [f for f in BACKCAST_FIELDS if not item.get(f)]
        if missing:
            raise PathError(f"frontier {item.get('id')}: missing {missing}")
        if item["buildability_status"] not in BUILDABILITY:
            raise PathError(f"frontier {item['id']}: unknown buildability {item['buildability_status']}")
        if item.get("node") not in ids or item.get("horizon") not in horizon_ids:
            raise PathError(f"frontier {item['id']}: unknown node or horizon")


def _validate_succession(nodes: list, ids: list, horizon_node: dict) -> None:
    """Section 14, "Every node must make at least one future node easier": each node names the durable assets it
    leaves and at least one edge forward, to a later node or (the last node) to a horizon placed on it or later,
    with the asset that eases it and how. A declared plan, checked for shape and direction only."""
    order = {node_id: i for i, node_id in enumerate(ids)}
    for node in nodes:
        assets = node.get("durable_assets")
        if not (isinstance(assets, list) and assets and all(isinstance(a, str) and a.strip() for a in assets)):
            raise PathError(f"{node['id']}: names no durable asset it leaves")
        edges = node.get("eases")
        if not (isinstance(edges, list) and edges):
            raise PathError(f"{node['id']}: eases no later node")
        for edge in edges:
            if not isinstance(edge, dict) or set(edge) != {"to", "asset", "how"} or not str(edge["how"]).strip():
                raise PathError(f"{node['id']}: an eases entry is {{to, asset, how}}")
            if edge["asset"] not in assets:
                raise PathError(f"{node['id']}: eases {edge['to']} with an asset it does not leave")
            target = edge["to"]
            if isinstance(target, str) and target.startswith("horizon:"):
                placed = horizon_node.get(target.split(":", 1)[1])
                if placed is None:
                    raise PathError(f"{node['id']}: eases unknown {target}")
                if order[placed] < order[node["id"]]:
                    raise PathError(f"{node['id']}: eases {target}, placed backwards at {placed}")
            elif target not in order:
                raise PathError(f"{node['id']}: eases unknown node {target}")
            elif order[target] <= order[node["id"]]:
                raise PathError(f"{node['id']}: eases {target}, which is not later (backwards)")


def succession(data: dict) -> list[dict]:
    """Every succession edge in path order: ``{from, to, asset, how}``."""
    return [{"from": node["id"], **edge} for node in data.get("nodes") or [] for edge in node.get("eases") or []]


# -- ledger predicates: exit evidence the body itself holds --------------------------------

def vepmc_at_least_one(journal: Journal) -> dict:
    """N1: one VEPMC closure (all nine conditions) whose mission was signed at the founder tier."""
    result = metrics.vepmc(journal)
    rows = result["missions"]
    best = min(rows, key=lambda r: len(r["missing"])) if rows else None
    counted = [r["mission_id"] for r in rows if r["counts"]]
    passed, refused = _at_founder_tier(journal, {m: [m] for m in counted})
    return _tiered({"value": len(passed), "structural_value": len(counted),
                    "closest_closure": ({"mission_id": best["mission_id"], "missing": best["missing"]}
                                        if best else None),
                    "external_confirmation_required": result["external_confirmation_required"]},
                   structural=bool(counted), passed=passed, refused=refused)


def genesis_closure(journal: Journal) -> dict:
    """N2: a VEPMC-counting closure whose mission first resolved a genuinely absent capability."""
    from greg.capabilities import BUILTINS
    seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
    counted = {r["mission_id"]: r for r in metrics.vepmc(journal)["missions"] if r["counts"]}
    achieved = {e.payload["mission_id"]: seq[e.event_id] for e in journal.replay("mission.achieved")}
    opened = {e.payload["deficit_id"]: e.payload["mission_id"] for e in journal.replay("deficit.opened")}
    closures = []
    for event in journal.replay("deficit.resolved"):
        data = event.payload
        mid = data.get("mission_id")
        if (data.get("deficit_id") in opened and opened[data["deficit_id"]] == mid
                and data.get("capability_id") not in BUILTINS and mid in counted
                and seq[event.event_id] < achieved.get(mid, -1)):
            closures.append({"mission_id": mid, "capability_id": data["capability_id"]})
    passed, refused = _at_founder_tier(journal, {c["mission_id"]: [c["mission_id"]] for c in closures})
    founders = [c for c in closures if c["mission_id"] in passed]
    return _tiered({"value": len(founders), "structural_value": len(closures), "closures": closures,
                    "distinct_capabilities": len({c["capability_id"] for c in founders}),
                    "structural_distinct_capabilities": len({c["capability_id"] for c in closures}),
                    "generality": "unproven until a second closure on an unrelated function"},
                   structural=bool(closures), passed=passed, refused=refused)


# -- the founder tier gate, one rule for N1 through N7 -----------------------------------------
# Every ledger predicate proves a closure's structure, and each returns that as ``structurally_met``.
# A structure built with a test key, a fixture or a --no-passphrase rehearsal is real evidence that the
# machinery works. It is not the founder's closure, and N1's own kill condition forbids counting it.
# ``met``, the only field ``position`` reads, therefore also needs every closure the result rests on to
# be signed by the enrolled founder key at the founder tier (greg/metrics.py founder_tier). Short of that
# the result is a STRUCTURAL_CANDIDATE that names why each closure was refused. (#137 verifier condition
# for N3, N4, N6 and N7; #138's structural-candidate gate for N1 and N2 (673726a) uses the same rule
# instead of a hardcoded ``met=False``, so a genuine founder run can still clear N1.) Neither tier is an
# external verification: the ledger cannot prove whose machine this is or who held the key, and the founder
# tier is the key holder's unverified claim of custody (a direct self-attestation reaches it; review of
# 2026-10-14).
FOUNDER_TIER_RULE = ("the founder's path moves only on a closure signed by the enrolled founder key at the founder "
                     "tier; a test key, a fixture or a --no-passphrase rehearsal is structural evidence only "
                     "through the supported tools")
# The tier is the key holder's claim, not verified custody (greg/metrics.py CUSTODY_CLAIM); a met result
# says so, so no reader takes FOUNDER_TIER for proof that the key is protected or is Alfonso's.


def _at_founder_tier(journal: Journal | None, groups: dict) -> tuple[list, dict]:
    """(names of evidence groups whose every mission is at the founder tier, {mission: why not} for the rest)."""
    tiers = metrics.founder_tier(journal)
    passed, refused = [], {}
    for name, missions in groups.items():
        why = {m: (tiers.get(m) or {}).get("why_not", "not registered on this ledger") for m in missions
               if (tiers.get(m) or {}).get("tier") != metrics.FOUNDER_TIER}
        if missions and not why:
            passed.append(name)
        refused.update(why)
    return passed, refused


def _tiered(result: dict, *, structural: bool, passed: list, refused: dict) -> dict:
    met = bool(structural and passed)
    out = {**result, "met": met, "structurally_met": bool(structural),
           "evidence_level": metrics.FOUNDER_TIER if met else
           (metrics.STRUCTURAL_CANDIDATE if structural else "NONE")}
    if met:
        out["founder_tier_basis"] = metrics.CUSTODY_CLAIM
    if structural and not met:
        out["blocker"] = FOUNDER_TIER_RULE
        out["not_founder_tier"] = refused or {"(none)": "the result names no closure to attest"}
    return out


# A business case need not stop for an approval or survive a deliberate interruption to be real;
# it must be the founder's, on his body, appraised and accepted (N3, PR #68 node 4 definition).
N3_CONDITIONS = ("founder_signed", "interface_detached", "persistent_runtime", "real_capability",
                 "appraised_verified", "founder_accepted", "founder_body")
INTERNAL_CLASSES = ("read_only", "internal_write")
NOT_AI_WORKERS = ("script",)                    # greg.workers' deterministic worker: it runs a script it was given
OBSERVED = "the deliverable is observed"        # the only withdrawal reason that counts a person's work done


def business_loop_closed(journal: Journal) -> dict:
    """One customer case closed in commercial order with GREG taking no external action.

    The ledger proves: the founder-signed mission named the buyer, price and acceptance terms
    before anything ran; payment was reconciled to the cent by ``business.reconcile``; every act
    that reached a person outside the body was ``human.*`` work whose ask closed only when its
    evidence was observed (a step the person declined is not observed work); no write of GREG's
    own landed on a file that a person's step is measured by (a statement GREG wrote is not a
    payment); GREG's own actions stayed read-only or internal; the separate appraiser verified
    the closure and Alfonso accepted it. That the buyer is a real customer is attested by that
    acceptance, not provable from the ledger.
    """
    from greg.capabilities import BUILTINS
    specs = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
    rows = {r["mission_id"]: r for r in metrics.vepmc(journal)["missions"]}
    withdrawn = {e.payload["request_id"]: e.payload.get("why", "") for e in journal.replay("decision.withdrawn")}
    refusals = [e.payload for e in journal.replay("human.refusal_honored")]
    cases, incomplete = [], []
    for mid, spec in specs.items():
        paid = [c["check_id"] for c in spec.get("success_checks", [])
                if c["sensor"].get("capability") == "business.reconcile"]
        if not paid or mid not in rows:
            continue
        missing = [c for c in N3_CONDITIONS if not rows[mid][c]]
        if rows[mid].get("fixture_evidence"):       # simulated evidence never moves the path (FOUNDER_TIER_RULE)
            missing.append("no_fixture_evidence")
        observed = [e.payload for e in journal.replay("mission.observed")
                    if e.payload["mission_id"] == mid and e.payload["check_id"] in paid]
        if not (observed and observed[-1]["passed"]):
            missing.append("payment_reconciled")
        external = sorted({a.payload.get("capability") for a in journal.replay("mission.action")
                           if a.payload["mission_id"] == mid and a.payload.get("status") == "DONE"
                           and (a.payload.get("capability") not in BUILTINS
                                or BUILTINS[a.payload["capability"]][0].consequence_class not in INTERNAL_CLASSES)})
        if external:
            missing.append(f"greg_external_action:{','.join(map(str, external))}")
        missing += [f"greg_wrote_human_evidence:{aid}" for aid in _greg_wrote_human_evidence(journal, mid, spec)]
        human = [e.payload for e in journal.replay("decision.requested")
                 if e.payload["mission_id"] == mid and e.payload["kind"] == "HUMAN_WORK"]
        if not human:
            missing.append("no_person_did_the_outward_work")
        # N6's rule: only an ask withdrawn because its evidence was observed counts as the work done.
        if [h["request_id"] for h in human if not withdrawn.get(h["request_id"], "").startswith(OBSERVED)]:
            missing.append("human_work_not_observed")
        missing += [f"person_declined:{r['action_id']}" for r in refusals if r["mission_id"] == mid]
        (incomplete if missing else cases).append({"mission_id": mid, **({"missing": missing} if missing else {}),
                                                   "human_steps": len(human)})
    passed, refused = _at_founder_tier(journal, {c["mission_id"]: [c["mission_id"]] for c in cases})
    return _tiered({"value": len(passed), "structural_value": len(cases), "cases": cases, "incomplete": incomplete,
                    "reality": "order, reconciliation and GREG's own effects are proven from the ledger; that the "
                               "buyer is a real customer is attested by Alfonso's acceptance, not provable here"},
                   structural=bool(cases), passed=passed, refused=refused)


# Stage groups in loop order; within a group order is free (a case invoiced after delivery is paid after the buyer
# confirms, greg/templates.py business_case payment_terms), but every stage of a group precedes every stage after it.
WHOLE_LOOP_STAGES = (("researched",), ("offer_qa",), ("paid", "outcome_confirmed"), ("measured",), ("interpreted",))


def business_whole_loop(journal: Journal) -> dict:
    """The business whole loop of directive section 58, closed twice in a row with the second iteration improved.

    research -> grounded output -> QA -> authorized external effect -> analytics -> interpretation -> improvement ->
    business/customer result -> preserved causal episode. Each iteration is a whole-loop business case
    (greg/templates.py ``business_iteration``) that ``business_loop_closed`` counts as closed, whose stages were
    each first observed passing in that order: a person's research, the offer checked against the signed price,
    payment reconciled, the buyer's confirmation, the outcome records counted against the target signed before any
    was counted, then GREG's interpretation. The improvement is a second iteration that names the first as its
    prior, states its change, was registered only after the first's interpretation, and met a strictly higher target.
    The episode is the pair, read back from the ledger. That the higher bar was met *because of* the change is not
    identified here; that the customers are real is Alfonso's acceptance of each case, as in N3.
    """
    seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
    closed = {c["mission_id"] for c in business_loop_closed(journal)["cases"]}
    registered = {e.payload["mission_id"]: (seq.get(e.event_id, 0), e.payload["spec"])
                  for e in journal.replay("mission.registered")}
    first_pass = {}
    for e in journal.replay("mission.observed"):
        if e.payload["passed"]:
            first_pass.setdefault((e.payload["mission_id"], e.payload["check_id"]), seq.get(e.event_id, 0))
    iterations, incomplete = {}, []
    for mid, (_, spec) in registered.items():
        inputs = (spec.get("provenance") or {}).get("inputs") or {}
        if not inputs.get("whole_loop"):
            continue
        missing = [] if mid in closed else ["case_not_closed"]
        at = [[first_pass.get((mid, stage)) for stage in group] for group in WHOLE_LOOP_STAGES]
        missing += [f"stage_not_observed:{s}" for group, seen in zip(WHOLE_LOOP_STAGES, at)
                    for s, a in zip(group, seen) if a is None]
        seen = [[a for a in group if a is not None] for group in at]
        if any(max(early) > min(late) for i, early in enumerate(seen) if early
               for late in seen[i + 1:] if late):
            missing.append("stages_out_of_order")
        if missing:
            incomplete.append({"mission_id": mid, "missing": missing})
        else:
            iterations[mid] = {"target": inputs["target"], "prior": inputs.get("prior"),
                               "change": inputs.get("change"), "interpreted_at": at[-1][0]}
    episodes = []
    for mid, it in iterations.items():
        prior = it["prior"]
        if prior is None:
            continue
        why = []
        if prior not in iterations:
            why.append(f"prior_not_a_closed_iteration:{prior}")
        else:
            if registered[mid][0] <= iterations[prior]["interpreted_at"]:
                why.append("registered_before_prior_interpretation")
            if not it["target"] > iterations[prior]["target"]:
                why.append("target_not_higher_than_prior")
        if why:
            incomplete.append({"mission_id": mid, "missing": why})
            continue
        episodes.append({"prior": prior, "next": mid, "change": it["change"],
                         "targets": [iterations[prior]["target"], it["target"]],
                         "stages": [s for group in WHOLE_LOOP_STAGES for s in group]})
    missing = [] if episodes else ["no second whole-loop iteration met a higher target after interpreting the first"]
    passed, refused = _at_founder_tier(journal, {f"{e['prior']}->{e['next']}": [e["prior"], e["next"]]
                                                 for e in episodes})
    return _tiered({"value": len(passed), "structural_value": len(episodes), "episodes": episodes,
                    "iterations": sorted(iterations), "incomplete": incomplete, **({"missing": missing} if missing else {}),
                    "reality": "stage order, reconciliation, measured counts against pre-signed targets and GREG's own "
                               "effects are proven from the ledger; that the change caused the higher count is not "
                               "identified, and that the customers are real is attested by Alfonso's acceptance"},
                   structural=bool(episodes), passed=passed, refused=refused)


def _acceptances(journal: Journal, missions) -> list[str]:
    """Critique ids of Alfonso's signed accepting critiques of these missions' closures (or appraisals).

    For an ``external`` node this is the recorded external evidence ``position`` requires: the person or
    the second venture is attested by the founder's signed acceptance, which the ledger cannot produce
    by itself (review of 2026-10-14: the label was otherwise inert)."""
    missions = set(missions)
    if journal is None or not missions:
        return []
    targets = {e.event_id for kind in ("mission.achieved", "mission.appraised") for e in journal.replay(kind)
               if e.payload.get("mission_id") in missions}
    return sorted({e.payload["critique_id"] for e in journal.replay("critique.recorded")
                   if e.payload.get("verdict") == "accept" and e.payload.get("target_event_id") in targets})


def _greg_wrote_human_evidence(journal: Journal, mid: str, spec: dict) -> list[str]:
    """Action ids of GREG's own completed writes that landed on a file a person's step is measured by.

    A check that a ``human.*`` (or ``professional.*``) step advances, and that step's ``declined_if``,
    read evidence only a person may produce. If GREG wrote that file, the check measured GREG, not the
    person: a statement GREG filed is not a payment (review of 2026-10-14). The written path comes from
    the action's own receipt, never from the spec's intent."""
    import os
    from greg import asks
    from greg.capabilities import BUILTINS
    person = [s for s in spec.get("strategies", []) if asks.human_work(s.get("function"))]
    advanced = {c for s in person for c in s.get("advances", [])}
    sensors = [c["sensor"] for c in spec.get("success_checks", []) if c["check_id"] in advanced]
    sensors += [s["declined_if"]["sensor"] for s in person if s.get("declined_if")]
    evidence = {os.path.realpath(p) for p in ((x.get("params") or {}).get("path") for x in sensors)
                if isinstance(p, str)}
    wrote = []
    for event in journal.replay("mission.action"):
        action = event.payload
        manifest = BUILTINS.get(action.get("capability"), (None,))[0]
        if (action["mission_id"] != mid or action.get("status") != "DONE" or not action.get("receipt")
                or manifest is None or manifest.consequence_class == "read_only"):
            continue
        record = journal.ledger.find(action["receipt"])
        output = (record.payload.get("result") or {}).get("output") if record is not None else None
        path = output.get("path") if isinstance(output, dict) else None
        if isinstance(path, str) and os.path.realpath(path) in evidence:
            wrote.append(action["action_id"])
    return sorted(set(wrote))


N4_CONDITIONS = ("founder_signed", "interface_detached", "persistent_runtime", "real_capability",
                 "appraised_verified", "founder_body")


def sop_compounding(journal: Journal) -> dict:
    """A ratified SOP whose own runs on the body cut founder interventions and model cost per outcome.

    The procedure was proposed from at least three verified closures and ratified by Alfonso; at
    least three later missions are exact runs of its workflow, each founder-signed, hosted on the
    designated body, receipted and appraised VERIFIED; none failed appraisal, was rejected or was
    abandoned; and founder interventions per verified outcome fell while GREG's model cost per
    outcome did not rise (and fell, if it was ever above zero). Approval boundaries a run no longer
    meets were moved into the founder's signature on that run, never inherited.
    """
    from greg import sop
    rows = {r["mission_id"]: r for r in metrics.vepmc(journal)["missions"]}
    met, incomplete, evidence = [], [], {}
    for p in sop.trend(journal)["procedures"]:
        runs = [r["mission_id"] for r in p.get("sop_runs", {}).get("missions", [])]
        off_body = sorted({c for mid in runs for c in N4_CONDITIONS if not rows.get(mid, {}).get(c)})
        missing = list(p.get("why_not", [])) + [f"sop_run_not_{c}" for c in off_body]
        # Simulated evidence never moves the path: not in a run, nor in a closure the procedure learned from.
        learned = [r["mission_id"] for r in p["baseline"].get("missions", [])]
        missing += [f"fixture_evidence:{m}" for m in learned + runs if rows.get(m, {}).get("fixture_evidence")]
        summary = {"procedure_id": p["procedure_id"], "state": p["state"],
                   "before": {k: v for k, v in p["baseline"].items() if k != "missions"},
                   **({"after": {k: v for k, v in p["sop_runs"].items() if k != "missions"}}
                      if "sop_runs" in p else {})}
        (incomplete if missing else met).append({**summary, **({"missing": missing} if missing else {})})
        if not missing:                   # the closures that taught it and the runs from it: all carry the tier
            evidence[p["procedure_id"]] = [r["mission_id"] for r in p["baseline"].get("missions", [])] + runs
    passed, refused = _at_founder_tier(journal, evidence)
    return _tiered({"value": len(passed), "structural_value": len(met), "procedures": met, "incomplete": incomplete,
                    **({} if met or incomplete else {"missing": ["no SOP proposed yet: three verified closures of "
                                                                 "one procedure come first"]}),
                    "reality": "interventions, model cost and appraisal are measured from the ledger; whether the "
                               "outcomes mattered in the world is the founder's critique, not provable here"},
                   structural=bool(met), passed=passed, refused=refused)


N5_CONDITIONS = N4_CONDITIONS          # every accepted arm is a founder-signed, appraised closure on his body


def organization_beats_simpler(journal: Journal) -> dict:
    """A temporary organization measurably beat every simpler form on held-out work, and minted no authority.

    The trial and its verdict are greg/organizations.py's: declared and registered before any arm ran, the same
    held-out work under the same budget, an exact paired test against one worker, a fixed sequence of the same
    workers and (from three members) a smaller team. Only the latest decided trial of a team shape counts, so a
    later loss withdraws an earlier win. Here each accepted arm must also be a founder-signed, appraised closure on
    the designated body, and each team's own receipt must show that it dissolved, that every member worked under the
    one grant the founder's action was given, and that no member held more than the team was allowed to pass on.
    """
    from greg import organizations
    from greg.teams import MEMBER_CAPABILITIES
    rows = {r["mission_id"]: r for r in metrics.vepmc(journal)["missions"]}
    judged = organizations.trials(journal)
    current = {t["trial"] for t in organizations.settled(judged).values()}
    receipts = {}
    for e in journal.replay("mission.action"):
        if e.payload.get("capability") == "worker.team" and e.payload.get("status") == "DONE" and e.payload.get("receipt"):
            receipts.setdefault(e.payload["mission_id"], []).append(journal.ledger.find(e.payload["receipt"]))
    met, incomplete, evidence = [], [], {}
    for t in judged:
        missing = [] if t["verdict"] == organizations.KEEP_TEAM else [f"verdict_{t['verdict']}", *t.get("why", [])]
        if not missing and t["trial"] not in current:
            missing.append("a later trial of the same team decided against it")
        arms = [(f, a) for c in t.get("cases", []) for f, a in c["arms"].items()]
        accepted = [a["mission_id"] for _, a in arms if a["state"] == "ACCEPTED"]
        if not missing:
            missing += [f"{mid}_not_{c}" for mid in accepted for c in N5_CONDITIONS if not rows.get(mid, {}).get(c)]
            missing += [f"fixture_evidence:{mid}" for mid in accepted if rows.get(mid, {}).get("fixture_evidence")]
            for mid in [a["mission_id"] for f, a in arms if f == "team" and a["state"] == "ACCEPTED"]:
                missing += _team_overreach(mid, receipts.get(mid, []), set(MEMBER_CAPABILITIES))
        summary = {"trial": t["trial"], "verdict": t["verdict"], "metric": t["metric"],
                   **({"versus": t["versus"]} if "versus" in t else {})}
        (incomplete if missing else met).append({**summary, **({"missing": missing} if missing else {})})
        if not missing:
            evidence[t["trial"]] = sorted(a["mission_id"] for _, a in arms)
    passed, refused = _at_founder_tier(journal, evidence)
    return _tiered({"value": len(passed), "structural_value": len(met), "trials": met, "incomplete": incomplete,
                    **({} if met or incomplete else {"missing": ["no trial of a temporary organization declared yet"]}),
                    "reality": "acceptance, elapsed work, spend and founder interventions are measured from the ledger "
                               "on this body's own held-out work; it shows this team on this work, not teams in general"},
                   structural=bool(met), passed=passed, refused=refused)


def _team_overreach(mid: str, records: list, passable: set) -> list[str]:
    """What a team's own Gate receipts fail to show about its authority (empty: it minted none and it dissolved)."""
    if not records or any(r is None for r in records):
        return [f"{mid}_no_team_receipt"]
    out = []
    for r in records:
        output = (r.payload.get("result") or {}).get("output") or {}
        team, members = output.get("team") or {}, output.get("members") or {}
        if team.get("state") != "DISSOLVED":
            out.append(f"{mid}_team_not_dissolved")
        if not members or {m.get("grant_id") for m in members.values()} != {r.payload.get("grant_id")}:
            out.append(f"{mid}_member_outside_the_one_grant")
        held = {c for m in (team.get("members") or {}).values() for c in m.get("capabilities", [])}
        if output.get("authority_created") is not False or not held or not held <= passable:
            out.append(f"{mid}_coordinator_minted_authority")
    return out


def human_work_shared(journal: Journal) -> dict:
    """Alfonso, GREG and a named person closed one piece of work together.

    The ledger proves: the founder-signed mission named the person, the relationship and the
    acceptance terms; GREG wrote the handoff before any person was asked anything; each of the
    person's steps (those they may decline) closed because its evidence was observed, never
    by an answer; Alfonso's own review closed the same way; no write of GREG's own landed on a
    file those steps are measured by; an AI worker did a receipted part of the work, a separate appraisal accepted
    it, and only then was the person asked to work from it (section 58's human + AI team; the scripted worker, which
    reasons about nothing, is not an AI worker); GREG's actions stayed read-only or internal; the separate appraiser
    verified the closure and Alfonso accepted it. A refusal is
    honored when GREG asked that step nothing more afterwards; a declined case is not a
    completed one. That the person is real and the relationship lawful is attested by
    Alfonso's acceptance, not provable here.
    """
    from greg.capabilities import BUILTINS
    seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
    specs = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
    rows = {r["mission_id"]: r for r in metrics.vepmc(journal)["missions"]}
    withdrawn = {e.payload["request_id"]: e.payload["why"] for e in journal.replay("decision.withdrawn")}
    refusals = [e for e in journal.replay("human.refusal_honored")]
    cases, incomplete = [], []
    for mid, spec in specs.items():
        person = [s for s in spec.get("strategies", []) if "declined_if" in s]
        if not person:
            continue
        missing = [c for c in N3_CONDITIONS if not rows.get(mid, {}).get(c)]
        if rows.get(mid, {}).get("fixture_evidence"):  # simulated evidence never moves the path
            missing.append("no_fixture_evidence")
        asked = [e for e in journal.replay("decision.requested")
                 if e.payload["mission_id"] == mid and e.payload["kind"] == "HUMAN_WORK"]
        by_step = {}
        for e in asked:
            by_step.setdefault(e.payload.get("action_id"), []).append(e)
        reviews = [s["action_id"] for s in spec["strategies"] if s.get("function") == "human.founder_review"]
        for step in [s["action_id"] for s in person] + reviews:
            if not any(withdrawn.get(e.payload["request_id"], "").startswith(OBSERVED) for e in by_step.get(step, [])):
                missing.append(f"{'founder_review' if step in reviews else 'person_step'}_not_observed:{step}")
        for refusal in (r for r in refusals if r.payload["mission_id"] == mid):
            missing.append(f"person_declined:{refusal.payload['action_id']}")
            if any(seq.get(e.event_id, 0) > seq.get(refusal.event_id, 0)
                   for e in by_step.get(refusal.payload["action_id"], [])):
                missing.append(f"refusal_not_honored:{refusal.payload['action_id']}")
        writes = [seq.get(a.event_id, 0) for a in journal.replay("mission.action")
                  if a.payload["mission_id"] == mid and a.payload.get("status") == "DONE"]
        if asked and not (writes and min(writes) < min(seq.get(e.event_id, 0) for e in asked)):
            missing.append("handoff_not_before_asks")
        external = sorted({a.payload.get("capability") for a in journal.replay("mission.action")
                           if a.payload["mission_id"] == mid and a.payload.get("status") == "DONE"
                           and (a.payload.get("capability") not in BUILTINS
                                or BUILTINS[a.payload["capability"]][0].consequence_class not in INTERNAL_CLASSES)})
        if external:
            missing.append(f"greg_external_action:{','.join(map(str, external))}")
        missing += [f"greg_wrote_human_evidence:{aid}" for aid in _greg_wrote_human_evidence(journal, mid, spec)]
        ai, why = _ai_contribution(journal, mid, spec, person, by_step, seq)
        missing += why
        (incomplete if missing else cases).append({"mission_id": mid, **({"missing": missing} if missing else {}),
                                                   "person_steps": len(person), "ai_worker_steps": ai})
    passed, refused = _at_founder_tier(journal, {c["mission_id"]: [c["mission_id"]] for c in cases})
    return _tiered({"value": len(passed), "structural_value": len(cases), "cases": cases, "incomplete": incomplete,
                    "external_evidence": _acceptances(journal, passed),
                    "reality": "handoff order, observed evidence, honored refusals and GREG's own effects are proven "
                               "from the ledger; that the person is real and the relationship lawful is attested by "
                               "Alfonso's acceptance, not provable here"},
                   structural=bool(cases), passed=passed, refused=refused)


def _ai_contribution(journal: Journal, mid: str, spec: dict, person: list, by_step: dict, seq: dict) -> tuple:
    """(accepted AI-worker orders a person's step was built on, what is missing).

    An order counts when its Gate receipt shows a worker other than the deterministic script finished it, a
    ``worker.appraise`` check of exactly that order passed, and a person's step requires that check and was first
    asked only after it passed."""
    judged = {c["check_id"]: (c["sensor"].get("params") or {}).get("order") for c in spec.get("success_checks", [])
              if c["sensor"].get("capability") == "worker.appraise"
              and c["predicate"] == {"op": "equals", "field": "verdict", "value": "ACCEPTED"}}
    done = set()
    for e in journal.replay("mission.action"):
        if (e.payload["mission_id"] != mid or e.payload.get("status") != "DONE" or not e.payload.get("receipt")
                or e.payload.get("capability") not in ("worker.commission", "worker.team")):
            continue
        record = journal.ledger.find(e.payload["receipt"])
        output = ((record.payload.get("result") or {}).get("output") or {}) if record is not None else {}
        members = output["members"].values() if e.payload["capability"] == "worker.team" else [output]
        done |= {m.get("work_order") for m in members
                 if (m.get("worker") or {}).get("provider") not in (None, *NOT_AI_WORKERS)}
    passed = {}
    for e in journal.replay("mission.observed"):
        if e.payload["mission_id"] == mid and e.payload["check_id"] in judged and e.payload["passed"]:
            passed.setdefault(e.payload["check_id"], seq.get(e.event_id, 0))
    accepted = {c for c, order in judged.items() if order in done and c in passed}
    if not accepted:
        return 0, ["no_appraised_ai_worker_contribution"]
    built_on = {c for s in person for c in set(s.get("requires", [])) & accepted
                if by_step.get(s["action_id"])
                and min(seq.get(e.event_id, 0) for e in by_step[s["action_id"]]) > passed[c]}
    return len(built_on), [] if built_on else ["ai_work_never_handed_to_the_person"]


def venture_compounding(journal: Journal) -> dict:
    """A capability proven in one venture made a second venture faster or cheaper, and the second
    venture's verified revenue funds every obligation and reserve with surplus left to reinvest.

    The transplant is a ratified SOP taught by one venture's verified cases and run, at least
    twice, as closed N3 cases in another venture, with fewer founder interventions, less model
    spend or less time per outcome and no quality failure. The books run that venture's reconciled
    revenue through capital/allocation-policy.yaml against the amounts Alfonso signed; GREG moves
    and allocates no money. Revenue on which a trust floor is broken (greg/trust_floors.py: an outcome rejected or
    refuted, or paid for and never delivered) funds nothing. Whether a second venture could stand alone is Alfonso's
    judgment.
    """
    from greg import venture_books
    moved = venture_books.transfers(journal)
    proven = [t for t in moved if t["faster_or_cheaper"]]
    ledgers = venture_books.books(journal)
    funded = [b for b in ledgers if b["venture"] in {t["to_venture"] for t in proven}
              and venture_books.reinvestable(b)]
    missing = []
    if not moved:
        missing.append("no ratified procedure from one venture has run in another")
    elif not proven:
        missing.append("no transplant was faster or cheaper: " + "; ".join(
            f"{t['procedure_id']} {t['from_venture']}->{t['to_venture']}: {', '.join(t.get('why_not', []))}"
            for t in moved))
    if proven and not funded:
        distrusted = sorted({b["venture"] for b in ledgers if b.get("trust_floors") == "BROKEN"
                             and b["venture"] in {t["to_venture"] for t in proven}})
        missing.append("the second venture's verified revenue leaves no surplus after signed obligations and "
                       "reserves (or none were signed)" + (f"; trust floor broken in {', '.join(distrusted)}"
                                                           if distrusted else ""))
    # Every closure the result rests on carries the tier: the runs that taught the procedure, the runs in
    # the second venture, and the cases whose revenue funds that venture's books.
    into = {b["venture"] for b in funded}
    evidence = sorted({m for t in proven if t["to_venture"] in into
                       for m in [*t.get("taught", []), *t.get("missions", [])]}
                      | {m for b in funded for m in b.get("cases", [])})
    passed, refused = _at_founder_tier(journal, {"N7": evidence})
    return _tiered({"value": len(funded) if passed else 0, "structural_value": len(funded), "transfers": moved,
                    "external_evidence": _acceptances(journal, {m for b in funded for m in b.get("cases", [])})
                    if passed else [],
                    "books": ledgers, **({"missing": missing} if missing else {}),
                    "reality": "transfer, reconciliation and the waterfall are computed from the ledger; GREG moves no "
                               "money; whether the second venture could stand alone is Alfonso's judgment"},
                   structural=not missing, passed=passed, refused=refused)


# N8: an infrastructure change the founder authorized after a measured ask, then measured. Only an approve of the ask
# (greg/missions.py DECISION_ANSWERS) authorizes; a reject authorizes no acquisition.
N8_ASK_KINDS = ("COMPUTE", "BODY_AVAILABILITY")


def _commands_at_founder_tier(journal: Journal, digests: list) -> tuple[list, dict]:
    """(digests signed by the founder key at the founder tier, {digest: why not} for the rest).

    The rule metrics.founder_tier applies to a MISSION, applied to any accepted command: not a rehearsal body,
    signed by the enrolled founder key (never a device), and that key attested FOUNDER_TIER before the command."""
    from greg.founder import FOUNDER_TIER_BODY, accepted_body
    accepted = journal.replay("command.accepted")
    rehearsal = metrics.rehearsal_body(journal, accepted)
    seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
    attested, where = {}, {}
    for event in accepted:
        command = event.payload
        where.setdefault(command.get("digest"), (command, seq[event.event_id]))
        if (command.get("kind") == "FOUNDER_TIER" and command.get("signer") == "founder"
                and accepted_body(command) == FOUNDER_TIER_BODY):
            attested.setdefault(command.get("founder_key_id"), seq[event.event_id])
    passed, refused = [], {}
    for digest in digests:
        command, at = where.get(digest, ({}, None))
        key = command.get("founder_key_id")
        why = (metrics.REHEARSAL_BODY if rehearsal else "no accepted command has this digest" if at is None
               else f"signed by {command.get('signer')}, a delegation, not the founder key"
               if command.get("signer") != "founder" else metrics.NOT_FOUNDER_TIER if key not in attested
               else "its key attested passphrase custody only after this command" if attested[key] > at else None)
        if why:
            refused[digest] = why
        else:
            passed.append(digest)
    return passed, refused


def infrastructure_scaling(journal: Journal) -> dict:
    """N8: a measured bottleneck, the founder's decision, a node enrolled under its own identity, measured better.

    In ledger order: a COMPUTE or BODY_AVAILABILITY ask (greg/compute.py, greg/presence.py), the founder's signed
    DECISION approving it, a node enrolled by NODE_ENROLL after
    that answer, a receipt that node signed for an evaluation lease and the body admitted inside the node's cone
    (greg/node_work.py), and that evaluation's RETAIN: the node's benchmark of the leased workload VERIFIED faster than the
    body's own. The node's timings are its own signed measurement; the body verifies that it did the work. Whether the
    machine was bought, rented or borrowed, and at what price, is the founder's and is not on the ledger.
    """
    from greg import node_work as nodes
    from greg.missions import signed_answer
    seq = {r.payload.get("event_id"): r.seq for r in journal.ledger.by_type("event")}
    signed = {e.payload.get("digest"): e.payload for e in journal.replay("command.accepted")}
    asked = {e.payload["request_id"]: e.payload for e in journal.replay("decision.requested")
             if e.payload.get("kind") in N8_ASK_KINDS}
    decisions = []
    for event in journal.replay("decision.answered"):
        row = event.payload
        if row.get("request_id") in asked and signed_answer(signed, row["request_id"], row) is not None \
                and row.get("answer") == "approve":
            decisions.append({"request_id": row["request_id"], "kind": asked[row["request_id"]]["kind"],
                              "answer": row["answer"], "command_digest": row["command_digest"],
                              "seq": seq[event.event_id]})
    enrolled = [(e.payload, seq[e.event_id]) for e in journal.replay("node.enrolled")]
    retained = {(e["node_id"], e["enrollment_digest"]): e for e in nodes.evaluations(journal) if e["decision"] == nodes.RETAIN}
    regressed = [e for e in nodes.evaluations(journal) if e["decision"] != nodes.RETAIN]
    closures = []
    for enrollment, at in enrolled:
        authorized = [d for d in decisions if d["seq"] < at]
        kept = retained.get((enrollment["node_id"], enrollment["command_digest"]))
        if authorized and kept:
            closures.append({"node_id": enrollment["node_id"], "decision": authorized[-1]["request_id"],
                             "answer": authorized[-1]["answer"], "enrollment_digest": enrollment["command_digest"],
                             "lease_id": kept["lease_id"], "verdict": kept["verdict"]["verdict"],
                             "relative_effect": kept["verdict"].get("relative_effect"),
                             "commands": [authorized[-1]["command_digest"], enrollment["command_digest"]]})
    missing = []
    if not asked:
        missing.append("no measured COMPUTE or BODY_AVAILABILITY ask")
    elif not decisions:
        missing.append("the founder has not authorized an infrastructure change in answer to a measured ask")
    elif not any(at > d["seq"] for _, at in enrolled for d in decisions):
        missing.append("no node was enrolled after the founder's decision")
    elif not closures:
        missing.append("no node enrolled after the decision was benchmarked and VERIFIED better (RETAIN)"
                       + (f"; {len(regressed)} evaluation(s) were REGRESS" if regressed else ""))
    groups = {c["node_id"]: c["commands"] for c in closures}
    passed, refused = [], {}
    for name, commands in groups.items():
        ok, why = _commands_at_founder_tier(journal, commands)
        if len(ok) == len(commands):
            passed.append(name)
        refused.update(why)
    return _tiered({"value": len(passed), "structural_value": len(closures), "closures": closures,
                    "asks": sorted(asked), "regressed": [{"node_id": e["node_id"], "lease_id": e["lease_id"],
                                                          "verdict": e["verdict"]["verdict"]} for e in regressed],
                    **({"missing": missing} if missing else {}),
                    "reality": "the node's timings are its own signed measurement and the body verifies its output; "
                               "how the machine was acquired, and its price, is the founder's and not on the ledger"},
                   structural=bool(closures), passed=passed, refused=refused)


EXTERNAL_GATE = ("an external node passes only on recorded external evidence (Alfonso's signed acceptance of the "
                 "closures it rests on); the ledger predicate alone does not cross it")

PREDICATES = {"vepmc_at_least_one": vepmc_at_least_one, "genesis_closure": genesis_closure,
              "business_loop_closed": business_loop_closed, "sop_compounding": sop_compounding,
              "organization_beats_simpler": organization_beats_simpler,
              "human_work_shared": human_work_shared, "venture_compounding": venture_compounding,
              "infrastructure_scaling": infrastructure_scaling}


def _walk(journal: Journal | None, data: dict) -> tuple[list, dict | None, dict]:
    """(achieved node ids, the active node, every node's measurement): the founder-tier walk of the path."""
    achieved, active, measurements = [], None, {}
    for node in data["nodes"]:
        if node["evidence_source"] == "repository":
            passed = node["attested"].startswith("ACHIEVED")
            measurements[node["id"]] = {"source": "repository", "attested": node["attested"]}
        elif node.get("predicate") and journal is not None:
            measured = PREDICATES[node["predicate"]](journal)
            measurements[node["id"]] = {"source": "ledger", **measured}
            passed = measured["met"]
            if node["evidence_source"] == "external" and passed and not measured.get("external_evidence"):
                # An external gate is crossed on recorded external evidence, never on the ledger predicate alone.
                passed = False
                measurements[node["id"]]["external_gate"] = EXTERNAL_GATE
        else:
            passed = False
            why = ("no body ledger here: measure on the body" if node.get("predicate")
                   else "no ledger predicate yet; never counted as passed")
            measurements[node["id"]] = {"source": node["evidence_source"], "not_yet_measurable": why}
        if passed and active is None:
            achieved.append(node["id"])
        elif active is None:
            active = node
    return achieved, active, measurements


def position(journal: Journal | None, data: dict | None = None) -> dict:
    """The one operationally primary node and what stands between GREG and its exit."""
    data = data or load()
    achieved, active, measurements = _walk(journal, data)
    ids = [n["id"] for n in data["nodes"]]
    following = data["nodes"][ids.index(active["id"]) + 1] if active and ids.index(active["id"]) + 1 < len(ids) \
        else None
    # Later nodes this ledger already meets: reported as measured, never as achieved, because the
    # path's order is the dependency order. Without this a founder who closed N6 or N7 while an
    # earlier node had no predicate saw his own verified work nowhere.
    met_ahead = [{"id": n["id"], "title": n["title"]} for n in data["nodes"][ids.index(active["id"]) + 1:]
                 if measurements[n["id"]].get("met")] if active else []
    open_kinds = set()
    if journal is not None:
        # An answer row counts only as the verified fold counts it (MissionBook.answers), as on every founder surface.
        from greg.missions import MissionBook
        book = MissionBook(journal)
        open_kinds = {r.get("kind") for r in asks.open_requests(
            journal.replay("decision.") + journal.replay("mission.achieved") + journal.replay("mission.lifecycle"),
            counted=book.answers, uncounted=book.unverified)}
    pull_forward = [{"node": n["id"], "title": n["title"], "triggered_by": sorted(open_kinds & set(n["may_be_pulled_forward_by"]))}
                    for n in data["nodes"] if open_kinds & set(n.get("may_be_pulled_forward_by", []))]
    horizons = data.get("horizons", [])
    return {
        "reality_status": "RETAINED_EVIDENCE_PROJECTION",
        "achieved": achieved,
        "active": None if active is None else {
            "id": active["id"], "title": active["title"], "gate": active["gate"], "sbm": active["sbm"],
            "exit_evidence": active["exit_evidence"], "measurement": measurements[active["id"]],
            "smallest_next_build": active.get("smallest_next_build"),
            "pivot_condition": active.get("pivot_condition"), "kill_condition": active.get("kill_condition")},
        "next": None if following is None else {"id": following["id"], "title": following["title"],
                                                  "gate": following["gate"]},
        "pull_forward_seams": pull_forward,
        "met_ahead": met_ahead,
        "horizons": {"total": len(horizons),
                     "at_active_node": [h["id"] for h in horizons if active and h["node"] == active["id"]],
                     "by_feasibility": {f: sorted(h["id"] for h in horizons if h["feasibility"] == f)
                                        for f in FEASIBILITY if any(h["feasibility"] == f for h in horizons)}},
        "destination": data["destination"],
        "rule": "a correction reroutes; it does not delete. Not now is not never.",
    }


def measure(journal: Journal | None, node_id: str, data: dict | None = None) -> dict:
    """One node's own exit measurement, read directly even when an earlier node blocks the path.

    ``position`` stops at the first node whose exit evidence does not hold, so a later node the ledger
    already meets never shows there as achieved (review of 2026-10-14). Reading a later node
    here moves nothing: the path still stops where ``position`` says, and this says so."""
    data = data or load()
    nodes = {n["id"]: n for n in data["nodes"]}
    if node_id not in nodes:
        raise PathError(f"unknown node {node_id}; known: {sorted(nodes)}")
    node = nodes[node_id]
    out = {"id": node_id, "title": node["title"], "gate": node["gate"], "evidence_source": node["evidence_source"],
           "exit_evidence": node["exit_evidence"]}
    if node["evidence_source"] == "repository":
        out["measurement"] = {"source": "repository", "attested": node["attested"]}
    elif node.get("predicate") and journal is not None:
        out["measurement"] = {"source": "ledger", **PREDICATES[node["predicate"]](journal)}
    else:
        out["measurement"] = {"source": node["evidence_source"],
                              "not_yet_measurable": "no body ledger here: measure on the body" if node.get("predicate")
                              else "no ledger predicate yet; never counted as passed"}
    where = position(journal, data)
    active = (where["active"] or {}).get("id")
    out["path_stops_at"] = active
    if active and [n["id"] for n in data["nodes"]].index(node_id) > [n["id"] for n in data["nodes"]].index(active):
        out["on_the_path"] = (f"not yet: the path stops at {active} until its exit evidence holds; this measurement "
                              "is reported, not counted")
    return out


# -- directive section 15: off-node work is admitted only for one of five reasons --------------------
# "At all times keep exactly one operationally primary developmental node. Parallel work is allowed only when it
# directly: clears the active gate; preserves a necessary future seam; removes a blocker; protects validated
# capability; produces decisive evidence." and "Do not attempt Node 8 because the destination contains Node 8."
# A pull-forward seam (``position()['pull_forward_seams']``) was the only off-node work admitted by rule. This
# checks any proposed work item against the active node read from the same ledger, and admits off-node work only
# when it names one of the five reasons and the facts that make it direct. Each reason's facts are checked against
# the path, not trusted: the gate it clears is the active one, the node a seam is needed by lies ahead of it, the
# blocked node is not achieved, the protected capability is an achieved node, and decisive evidence names both
# outcomes and what each changes. Admission orders work; it moves no node, grants no installation, activation or
# consequence authority, and writes nothing.

OFF_NODE_REASONS = {
    "CLEARS_ACTIVE_GATE": ("gate",),                     # the active node whose gate this work clears
    "PRESERVES_FUTURE_SEAM": ("seam", "needed_by"),      # the interface kept open, and the later node that needs it
    "REMOVES_BLOCKER": ("blocker", "blocks"),            # what blocks, and the not-yet-achieved node it blocks
    "PROTECTS_VALIDATED_CAPABILITY": ("protects",),      # an achieved node whose capability this work protects
    "PRODUCES_DECISIVE_EVIDENCE": ("decides", "if_met", "if_not_met"),  # the open node it decides, both outcomes
}
ON_ACTIVE_NODE = "ON_ACTIVE_NODE"
OFF_NODE_RULE = ("work on the operationally primary node is admitted; work on any other node is admitted only when it "
                 "directly clears the active gate, preserves a necessary future seam, removes a blocker, protects "
                 "validated capability or produces decisive evidence, names the facts its reason rests on and cites "
                 "evidence refs. That the destination contains a node is never a reason. Admission moves no node and "
                 "grants no installation, activation or consequence authority")
DESTINATION_IS_NOT_A_REASON = "Do not attempt Node 8 because the destination contains Node 8 (directive section 15)"


def _refused(work: dict, why: str, **extra) -> dict:
    return {"id": work.get("id") if isinstance(work, dict) else None, "admitted": False, "why": why, **extra}


def admit_work(work: dict, journal: Journal | None = None, data: dict | None = None,
               where: dict | None = None) -> dict:
    """Whether one proposed work item may proceed now (directive section 15), against the one primary node.

    ``work`` names ``id`` and the path ``node`` it advances. On the active node it is admitted as such. Off it, it
    names a ``reason`` from ``OFF_NODE_REASONS``, that reason's fields and non-empty ``evidence_refs``; each field
    is checked against the path as measured on ``journal`` (or the given ``where``). Anything else is refused with
    the reason, and the active node is reported unchanged."""
    data = data or load()
    if not isinstance(work, dict) or not str(work.get("id") or "").strip():
        return _refused(work if isinstance(work, dict) else {}, "a work item names its id")
    where = where or position(journal, data)
    ids = [n["id"] for n in data["nodes"]]
    active = (where.get("active") or {}).get("id")
    achieved = set(where.get("achieved") or [])
    node = work.get("node")
    base = {"node": node, "active": active}
    if node not in ids:
        return _refused(work, f"unknown node {node!r}; work is placed on a path node", **base)
    if node == active:
        return {"id": work["id"], "admitted": True, "basis": ON_ACTIVE_NODE, **base}
    reason = work.get("reason")
    if not isinstance(reason, str) or reason not in OFF_NODE_REASONS:
        why = (DESTINATION_IS_NOT_A_REASON if "DESTINATION" in str(reason).upper()
               else f"off the active node {active}, work names one of {sorted(OFF_NODE_REASONS)}; got {reason!r}")
        return _refused(work, why, **base)
    missing = [f for f in OFF_NODE_REASONS[reason] if not str(work.get(f) or "").strip()]
    if missing:
        return _refused(work, f"{reason}: missing {missing}", reason=reason, **base)
    not_text = [f for f in OFF_NODE_REASONS[reason] if not isinstance(work[f], str)]
    if not_text:                                   # a list or dict here would be unhashable in the checks below
        return _refused(work, f"{reason}: {not_text} must each be text", reason=reason, **base)
    refs = work.get("evidence_refs")
    if not (isinstance(refs, list) and refs and all(isinstance(r, str) and r.strip() for r in refs)):
        return _refused(work, f"{reason}: 'directly' is shown by evidence_refs; none cited", reason=reason, **base)
    index = {i: k for k, i in enumerate(ids)}
    problem = None
    if reason == "CLEARS_ACTIVE_GATE" and work["gate"] != active:
        problem = f"the gate cleared is {work['gate']!r}; the active gate is {active!r}"
    elif reason == "PRESERVES_FUTURE_SEAM":
        later = work["needed_by"]
        if later not in index:
            problem = f"needed_by names unknown node {later!r}"
        elif active is not None and index[later] <= index[active]:
            problem = f"a future seam is needed by a node after the active {active}; {later} is not after it"
    elif reason == "REMOVES_BLOCKER":
        if work["blocks"] not in index:
            problem = f"blocks names unknown node {work['blocks']!r}"
        elif work["blocks"] in achieved:
            problem = f"{work['blocks']} is achieved; nothing there is blocked"
    elif reason == "PROTECTS_VALIDATED_CAPABILITY" and work["protects"] not in achieved:
        problem = (f"validated capability is an achieved node ({sorted(achieved)}); {work['protects']!r} is not "
                   "achieved on this evidence")
    elif reason == "PRODUCES_DECISIVE_EVIDENCE":
        if work["decides"] not in index:
            problem = f"decides names unknown node {work['decides']!r}"
        elif work["decides"] in achieved:
            problem = f"{work['decides']} is already achieved; evidence about it decides nothing open"
        elif str(work["if_met"]).strip() == str(work["if_not_met"]).strip():
            problem = "evidence is decisive only when its two outcomes lead to different next steps"
    if problem:
        return _refused(work, f"{reason}: {problem}", reason=reason, **base)
    seams = {s["node"] for s in where.get("pull_forward_seams") or []}
    out = {"id": work["id"], "admitted": True, "basis": reason, **base}
    if reason == "PRESERVES_FUTURE_SEAM":
        out["pull_forward_seam_open"] = bool({node, work["needed_by"]} & seams)
    return out


def admit_all(items, journal: Journal | None = None, data: dict | None = None) -> dict:
    """Every proposed work item checked by ``admit_work`` against one reading of the path."""
    data = data or load()
    where = position(journal, data)
    decisions = [admit_work(w, journal, data, where) for w in items or []]
    return {"active": (where.get("active") or {}).get("id"), "rule": OFF_NODE_RULE,
            "admitted": [d for d in decisions if d["admitted"]],
            "refused": [d for d in decisions if not d["admitted"]]}


# -- the build frontier, beside the acceptance frontier ---------------------------------------------
# Founder correction of 2026-10-30 (INTENT-20261030-BUILD-BEFORE-DEVICE-RUN): "Continue building and doing the
# prompt verbatim. No real Chromebook run is needed. That is done when we completely build the prompt". The
# sequence changed, not the evidence rule: the founder-device run is the final acceptance, after the build. So
# how far the build has reached is read on its own axis, from the predicates' own ``structurally_met``, and it
# moves nothing on the founder's path: ``achieved`` and ``position()['active']`` (the one operationally primary
# node, the acceptance frontier) still move only at the founder tier.
STRUCTURALLY_BUILT, BUILD_OPEN, NO_PREDICATE = "STRUCTURALLY_BUILT", "BUILD_OPEN", "NO_PREDICATE"
BUILD_RULE = ("the build frontier is the first node, in path order, that is not structurally built; a node without a "
              "ledger predicate stops it, and a node built past it is reported, never counted. Structural evidence (a "
              "test key, a fixture, a rehearsal) moves only this frontier; the founder's path moves only at the "
              "founder tier")
# What the acceptance frontier waits for depends on its own build state: a node that is not built, or that has no
# ledger predicate, is not one founder step from accepted, and saying so would be the inflated completion the
# correction forbids (review WU01-F2).
ACCEPTANCE_PENDING = "founder acceptance pending (final step)"
ACCEPTANCE_AFTER_BUILD = "build open; acceptance follows the build"
ACCEPTANCE_UNMEASURABLE = "no ledger predicate yet; cannot be accepted"
ACCEPTANCE_STATUS = {STRUCTURALLY_BUILT: ACCEPTANCE_PENDING, BUILD_OPEN: ACCEPTANCE_AFTER_BUILD,
                     NO_PREDICATE: ACCEPTANCE_UNMEASURABLE}
MUTANT_GATE = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "check_path_predicate_mutants.py"
MUTATION_GUARD_RULE = ("mutation_guarded: the path-predicate mutation gate (scripts/ci/check_path_predicate_mutants.py) "
                       "lists a live weakening of the node's predicate: its text occurs exactly once in greg/path.py, "
                       "inside the node's predicate or a function that predicate calls, the replacement changes it, "
                       "and the test it names is defined. The gate runs exactly the list read here. Whether that test "
                       "catches it is evidenced only by a run of the gate, never by this read")
PREDICATE_SOURCE = "greg/path.py"


def _gate_mutants(gate: Path) -> list:
    """The gate's ``MUTANTS``, parsed and never imported or run; [] when the gate is absent or the list is not a list
    of plain literals. A literal that is not a list (``None``, a number, a set) reads as nothing, never a crash.

    The gate runs this same read, so it must be the whole story (review WU01-ATK-2): ``MUTANTS`` is bound once, by
    one top-level assignment, and named nowhere else in the gate (no second assignment, ``.clear()``, ``+=``,
    ``del``, alias, attribute, ``global``, or ``"MUTANTS"`` string). A gate that names it again could run another
    list, so it reads as nothing."""
    try:
        tree = ast.parse(Path(gate).read_text())
    except (OSError, SyntaxError, ValueError, MemoryError, RecursionError):
        return []
    bindings = [s for s in tree.body if isinstance(s, ast.Assign) and len(s.targets) == 1
                and isinstance(s.targets[0], ast.Name) and s.targets[0].id == "MUTANTS"]
    if len(bindings) != 1:
        return []
    for node in ast.walk(tree):
        if ((isinstance(node, ast.Name) and node.id == "MUTANTS" and node is not bindings[0].targets[0])
                or (isinstance(node, (ast.Global, ast.Nonlocal)) and "MUTANTS" in node.names)
                or (isinstance(node, ast.Constant) and node.value == "MUTANTS")
                or "MUTANTS" in (getattr(node, "name", None), getattr(node, "asname", None),
                                 getattr(node, "arg", None), getattr(node, "attr", None))):
            return []
    try:
        mutants = ast.literal_eval(bindings[0].value)
    except (ValueError, TypeError, MemoryError, RecursionError):   # e.g. {[1]: 2}: unhashable while evaluated
        return []
    return list(mutants) if isinstance(mutants, (list, tuple)) else []


def _predicate_lines(root: Path) -> dict:
    """{node id: set of 1-based lines of greg/path.py}: the node's predicate (``PREDICATES[name]``) and every
    module-level function it reaches by name, as written in the repository at ``root``. {} when unreadable."""
    try:
        tree = ast.parse((root / PREDICATE_SOURCE).read_text())
        nodes = json.loads((root / "greg" / "path.json").read_text())["nodes"]
    except (OSError, SyntaxError, ValueError, KeyError, TypeError, MemoryError, RecursionError):
        return {}
    functions = {s.name: s for s in tree.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))}
    table = next((s.value for s in tree.body if isinstance(s, ast.Assign) and isinstance(s.value, ast.Dict)
                  and any(isinstance(t, ast.Name) and t.id == "PREDICATES" for t in s.targets)), None)
    named = {} if table is None else {k.value: v.id for k, v in zip(table.keys, table.values)
                                      if isinstance(k, ast.Constant) and isinstance(v, ast.Name)}
    lines = {}
    for node in nodes if isinstance(nodes, list) else []:
        if not (isinstance(node, dict) and isinstance(node.get("id"), str) and isinstance(node.get("predicate"), str)):
            continue
        start = named.get(node["predicate"])
        reached, todo = set(), [start] if start in functions else []
        while todo:
            name = todo.pop()
            if name not in reached:
                reached.add(name)
                todo += [n.id for n in ast.walk(functions[name]) if isinstance(n, ast.Name) and n.id in functions]
        if reached:
            lines[node["id"]] = {line for f in reached
                                 for line in range(functions[f].lineno, functions[f].end_lineno + 1)}
    return lines


def _test_defined(root: Path, test: str) -> bool:
    """Whether ``path::name`` (or ``path::Class::name``) names a test pytest would collect: a ``test*`` function
    defined at module level, or in that class, in the parsed file. Text that only looks like one (a ``def`` in a
    docstring or a string, a nested function, a helper) is not a test."""
    file, _, name = test.partition("::")
    parts = [p.split("[")[0] for p in name.split("::")] if name else []
    try:
        tree = ast.parse((root / file).read_text())
    except (OSError, SyntaxError, ValueError, MemoryError, RecursionError):
        return False
    body = tree.body
    for cls in parts[:-1]:
        body = next((s.body for s in body if isinstance(s, ast.ClassDef) and s.name == cls), None)
        if body is None:
            return False
    found = [s for s in body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return bool(parts) and parts[-1].startswith("test") and any(s.name == parts[-1] for s in found)


def _mutant_liveness(gate: Path) -> list:
    """(mutant, [why it cannot be run as written]) for every listed mutant; an empty list means live.

    Live: a (name, node or None, file, old, new, test) literal whose ``old`` text occurs exactly once in ``file``,
    whose ``new`` text differs from it, and whose test (``path::name``) is defined (``_test_defined``). A mutant
    tagged with a node must also sit on that node's predicate: in greg/path.py, inside the predicate or a function
    it calls (``_predicate_lines``); text anywhere else weakens some other code. Files are read relative to the
    repository that holds the gate (``<root>/scripts/ci/<gate>``). A stale, no-op or off-target mutant weakens
    nothing of its node, and a mutant naming no test can be caught by nothing; this read says so without running
    the gate."""
    root = Path(gate).resolve().parent.parent.parent
    predicate_lines = None
    out = []
    for mutant in _gate_mutants(gate):
        if not (isinstance(mutant, tuple) and len(mutant) == 6 and (mutant[1] is None or isinstance(mutant[1], str))
                and all(isinstance(mutant[i], str) for i in (0, 2, 3, 4, 5))):
            out.append((mutant, ["not a (name, node, file, old, new, test) literal"]))
            continue
        _name, node, relative, old, new, test = mutant
        why = []
        try:
            text = (root / relative).read_text()
            found = text.count(old)
        except (OSError, ValueError):
            found = None
            why.append(f"no file {relative}")
        if found is not None and found != 1:
            why.append(f"stale: its text occurs {found} times in {relative}")
        if new == old:
            why.append("no-op: its replacement equals its text")
        if not _test_defined(root, test):
            why.append(f"no test {test}")
        if node is not None and found == 1:
            predicate_lines = _predicate_lines(root) if predicate_lines is None else predicate_lines
            first = text[:text.index(old)].count("\n") + 1
            span = set(range(first, first + old.count("\n") - old.endswith("\n") + 1))
            on_source = (root / relative).resolve() == (root / PREDICATE_SOURCE).resolve()
            if not (on_source and span <= predicate_lines.get(node, set())):
                why.append(f"off target: its text is not in {node}'s predicate in {PREDICATE_SOURCE}")
        out.append((mutant, why))
    return out


def mutant_problems(gate: Path | None = None) -> list:
    """(mutant name, why) for every listed mutant that is not live (``_mutant_liveness``)."""
    return [(m[0] if isinstance(m, tuple) and m and isinstance(m[0], str) else repr(m)[:80], reason)
            for m, why in _mutant_liveness(Path(gate or MUTANT_GATE)) for reason in why]


def mutation_guarded(gate: Path | None = None) -> set:
    """Node ids whose predicate the path-predicate mutation gate lists a live weakening for (``_mutant_liveness``).

    Listed, not caught: the gate fails when any mutant survives its test, but only a run of the gate shows that.
    An install without the gate, a list that is not plain literals, or a node whose every mutant is stale, a no-op
    or names no test, guards nothing."""
    return {m[1] for m, why in _mutant_liveness(Path(gate or MUTANT_GATE)) if not why and m[1] is not None}


def build_status(journal: Journal | None, data: dict | None = None) -> dict:
    """How much of the path is structurally built, beside the one node the founder's path stops at.

    Per node: STRUCTURALLY_BUILT when its ledger predicate is structurally met on this ledger (a repository node
    when its attestation says ACHIEVED), BUILD_OPEN when it is not, NO_PREDICATE when the node has no ledger
    predicate yet (never built, however much code exists for it). ``mutation_guarded`` says whether the mutation
    gate lists a live weakening of the node's predicate (``MUTATION_GUARD_RULE``); that a test catches it is shown
    only by running the gate. The acceptance frontier's status follows its own build state (``ACCEPTANCE_STATUS``).
    Nothing here is founder use, external verification or authority, and nothing here moves ``achieved``."""
    data = data or load()
    achieved, active, measurements = _walk(journal, data)
    guarded = mutation_guarded()
    rows, built, frontier = [], [], None
    for node in data["nodes"]:
        measured = measurements[node["id"]]
        if node["evidence_source"] == "repository":
            status = STRUCTURALLY_BUILT if node["attested"].startswith("ACHIEVED") else BUILD_OPEN
        elif not node.get("predicate"):
            status = NO_PREDICATE
        else:
            status = STRUCTURALLY_BUILT if measured.get("structurally_met") else BUILD_OPEN
        if frontier is None and status == STRUCTURALLY_BUILT:
            built.append(node["id"])
        elif frontier is None:
            frontier = node
        rows.append({"id": node["id"], "title": node["title"], "build": status,
                     "evidence_level": measured.get("evidence_level", measured.get("attested", "NONE")),
                     "counted": node["id"] in built, "mutation_guarded": node["id"] in guarded,
                     "operationally_primary": active is not None and node["id"] == active["id"],
                     **({"why": measured["not_yet_measurable"]} if "not_yet_measurable" in measured else {}),
                     **({"rehearsed_by": node["rehearsal"]} if node.get("rehearsal") else {})})
    by_id = {r["id"]: r for r in rows}
    # The build-phase depth: consecutive predicate nodes, from the first, built on THIS ledger and mutation-guarded
    # (a live weakening listed in the gate; caught only where the gate is run).
    # It is the path's build depth only on one body driven through the product CLI; separate bodies do not add up.
    depth = 0
    for node in data["nodes"]:
        if node["evidence_source"] == "repository":
            continue
        row = by_id[node["id"]]
        if not (node.get("predicate") and row["counted"] and row["mutation_guarded"]):
            break
        depth += 1
    return {
        "reality_status": "RETAINED_EVIDENCE_PROJECTION",
        "build_frontier": None if frontier is None else {
            "id": frontier["id"], "title": frontier["title"], "build": by_id[frontier["id"]]["build"],
            "gate": frontier["gate"], "measurement": measurements[frontier["id"]]},
        "acceptance_frontier": None if active is None else {
            "id": active["id"], "title": active["title"], "operationally_primary": True,
            "build": by_id[active["id"]]["build"], "status": ACCEPTANCE_STATUS[by_id[active["id"]]["build"]],
            "evidence_level": by_id[active["id"]]["evidence_level"]},
        "achieved": achieved,
        "built": built,
        "built_ahead": [{"id": r["id"], "title": r["title"]} for r in rows
                        if r["build"] == STRUCTURALLY_BUILT and not r["counted"]],
        "structural_depth": depth,
        "nodes": rows,
        "rule": BUILD_RULE,
        "mutation_guard": MUTATION_GUARD_RULE,
        "sequencing": "INTENT-20261030-BUILD-BEFORE-DEVICE-RUN: the founder-device run is the final acceptance, "
                      "after the build; it is not redefined, and a test key never moves it",
    }


# -- developmental inheritance: rules for placing lineages on the path ---------------------

CLASSES = ("ALREADY_ACHIEVED_NODE", "CURRENT_NODE_IMPLEMENTATION", "NEXT_NODE_INPUT", "FUTURE_NODE_CAPABILITY",
           "PORTABLE_MECHANISM", "REQUIRES_ADAPTATION", "TEMPORARILY_DEFERRED",
           "SUPERSEDED_IMPLEMENTATION_ASSUMPTION", "GENUINELY_OBSOLETE", "HISTORICAL_EVIDENCE")
AXES = ("current_hardware", "sequence", "timing", "provider", "interface", "implementation_mechanism", "scale",
        "maturity_level", "budget", "authority", "immediate_priority", "final_intended_effect")
INHERITANCE_QUESTIONS = ("q1_original_capability", "q2_still_in_destination", "q3_assumption_that_became_false",
                         "q4_replace_without_discarding", "q5_portable_parts", "q6_later_node_parts",
                         "q7_extract_into_current_path", "q8_incompatible_with_corrected_destination",
                         "q9_cheapest_distinguishing_test")
OBSOLESCENCE_BASES = ("effect_no_longer_wanted", "replaced_by_stronger_canonical", "violates_current_constraints")
TERMINAL_WORDS = ("OUTDATED", "OBSOLETE", "STALE", "SUPERSEDED", "ARCHIVE", "ARCHIVED", "DEPRECATED", "DEAD")


def validate_placements(record: dict, path: dict | None = None) -> None:
    """Enforce INTENT-2026-09-30-DEVELOPMENTAL-INHERITANCE on a placement record.

    A correction reroutes: every placement names what it was trying to do, whether that
    is still intended, the class and node it has now, and which axis changed. Retiring
    or superseding anything substantial answers the nine-question inheritance test;
    genuine obsolescence needs one of the three founder-given bases with references.
    """
    node_ids = {n["id"] for n in (path or load())["nodes"]}
    seen = set()
    for p in record.get("placements") or []:
        pid = p.get("id")
        if not pid or pid in seen:
            raise PathError(f"placement ids must be present and unique: {pid!r}")
        seen.add(pid)
        cls = p.get("classification")
        if cls not in CLASSES:
            hint = " (never a terminal 'outdated' label: decompose by changed axis)" \
                if str(cls).upper().split("_")[0] in TERMINAL_WORDS else ""
            raise PathError(f"{pid}: unknown classification {cls!r}{hint}")
        for field in ("lineage", "intended_effect", "intended_effect_status", "node"):
            if not p.get(field):
                raise PathError(f"{pid}: missing {field}")
        if p["node"] not in node_ids:
            raise PathError(f"{pid}: unknown node {p['node']}")
        axes = p.get("changed_axes")
        if not isinstance(axes, list) or set(axes) - set(AXES):
            raise PathError(f"{pid}: changed_axes must be a list drawn from {AXES}")
        if "final_intended_effect" in axes and not p.get("founder_source_for_destination_change"):
            raise PathError(f"{pid}: only an explicit founder decision changes the destination; cite it")
        if p["intended_effect_status"] != "active" and not p.get("founder_source_for_destination_change"):
            raise PathError(f"{pid}: an intended effect stops being active only by explicit founder decision")
        if cls in ("SUPERSEDED_IMPLEMENTATION_ASSUMPTION", "GENUINELY_OBSOLETE"):
            if not axes:
                raise PathError(f"{pid}: name the axis that changed before superseding anything")
            answers = p.get("inheritance_test") or {}
            missing = [q for q in INHERITANCE_QUESTIONS if not str(answers.get(q, "")).strip()]
            if missing:
                raise PathError(f"{pid}: temporal inheritance test unanswered: {missing}")
        if cls == "GENUINELY_OBSOLETE":
            basis = p.get("obsolescence_basis") or {}
            if basis.get("kind") not in OBSOLESCENCE_BASES or not basis.get("refs"):
                raise PathError(f"{pid}: genuine obsolescence needs one of {OBSOLESCENCE_BASES} with references")
            if basis["kind"] == "effect_no_longer_wanted" and not p.get("founder_source_for_destination_change"):
                raise PathError(f"{pid}: 'effect no longer wanted' requires the founder's own words")
        archived = p.get("archived")
        if archived is not None:                  # directive section 76: leave the active tree only when justified
            if cls not in ("SUPERSEDED_IMPLEMENTATION_ASSUMPTION", "GENUINELY_OBSOLETE"):
                raise PathError(f"{pid}: only a superseded or genuinely obsolete implementation leaves the active tree")
            if not re.fullmatch(r"[0-9a-f]{7,40}", str(archived.get("last_commit", ""))) or not archived.get("paths"):
                raise PathError(f"{pid}: an archive names the last commit that contained it and every path removed")
            if not p.get("surviving_mechanisms") or not archived.get("behaviours_carried"):
                raise PathError(f"{pid}: an archive names the canonical mechanism and tests that now carry its effect")
        if cls in ("REQUIRES_ADAPTATION", "TEMPORARILY_DEFERRED", "PORTABLE_MECHANISM",
                   "SUPERSEDED_IMPLEMENTATION_ASSUMPTION") and not (p.get("adaptation") or p.get("inheritance_test")):
            raise PathError(f"{pid}: say what adapts, ports or reroutes")
        if cls != "HISTORICAL_EVIDENCE" and not (p.get("activation_evidence") or p.get("inheritance_test")):
            raise PathError(f"{pid}: say what evidence would activate the next step")


# -- directive section 5: one disposition index ------------------------------------------------
# "Every material artifact must be accounted for." The repository metabolism record and the inheritance
# placements each speak their own vocabulary (RETAIN_CANONICAL, LAB, BENCHMARK, ...; class names; archives).
# The index in the metabolism record translates them into the section-5 vocabulary, one current disposition
# per material path. This only reads records and the tree: it grants, attaches, activates and deletes nothing.

SECTION5 = ("PRODUCTIZE", "EXTRACT", "RECOMBINE", "ADAPT", "RETAIN_AS_ALTERNATIVE", "EVIDENCE", "ARCHIVE",
            "KILL_ACTIVE_COMPLEXITY")
SECTION5_TREE = "uniimente-kernel"     # the repository whose every tracked file must resolve to one row
# Leading words of the metabolism vocabulary whose section-5 meaning is fixed. Any other wording is a judgement
# the index row must explain in its `reason`.
SECTION5_TRANSLATION = {"RETAIN_CANONICAL": "PRODUCTIZE", "PRODUCTIZE": "PRODUCTIZE", "EXTRACTED": "EXTRACT",
                        "EXTRACT_NEXT": "EXTRACT", "MECHANISM_EXTRACTED_INTO": "EXTRACT", "RECOMBINE": "RECOMBINE",
                        "ADAPT": "ADAPT", "BENCHMARK": "RETAIN_AS_ALTERNATIVE", "COMPARE": "RETAIN_AS_ALTERNATIVE",
                        "LAB": "EVIDENCE", "RETAIN_LABORATORY": "EVIDENCE", "HISTORICAL": "EVIDENCE",
                        "RETAIN_HISTORICAL": "EVIDENCE", "SUPERSEDED": "ARCHIVE"}
SECTION5_RULE = ("each material path has exactly one current section-5 disposition: a tracked file of the kernel takes "
                 "the row naming it, else the one glob row matching it, else the row of its longest directory prefix; "
                 "a path the metabolism names takes its last naming entry's disposition, translated; a path an "
                 "inheritance placement archived is ARCHIVE (it left the tree; its lineage did not); every other row "
                 "says why. No blanket row covers the whole tree.")
_REPO_ROOT = Path(__file__).resolve().parents[1]
METABOLISM_FILE = _REPO_ROOT / "docs" / "collaboration" / "REPOSITORY-METABOLISM-2026-09-25.json"
INHERITANCE_FILE = _REPO_ROOT / "docs" / "collaboration" / "DEVELOPMENTAL-INHERITANCE-2026-09-30.json"


def metabolism_paths(entry: dict) -> list[str]:
    """The paths one metabolism entry names ('a/ + b/', 'x.py, y.py', 'p.py symbol', '(repository)' -> '.')."""
    out = []
    for part in re.sub(r"\(.*?\)", "", entry["path"]).replace(" + ", ",").split(","):
        out.append(part.strip().split(" ")[0] or ".")
    return list(dict.fromkeys(out))


def section5_translation(text: str) -> str | None:
    """The fixed section-5 meaning of a metabolism disposition, or None when its wording needs a stated reason."""
    match = re.match(r"[A-Z_]+", str(text).strip())
    return SECTION5_TRANSLATION.get(match.group(0).rstrip("_")) if match else None


def tracked_files(root: Path = _REPO_ROOT) -> list[str]:
    import subprocess
    try:
        out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise PathError(f"the disposition index needs the tracked file list (git ls-files): {exc}") from None
    return [p for p in out.decode().split("\0") if p]


def _governing_row(rows: dict, file: str) -> tuple[str | None, list[str]]:
    """The row that governs one tracked file, and any rival rows that would make it ambiguous."""
    import fnmatch
    if file in rows:
        return file, []
    globs = [p for p in rows if any(c in p for c in "*?[") and fnmatch.fnmatchcase(file, p)]
    prefixes = [p for p in rows if p.endswith("/") and file.startswith(p)]
    if globs:
        # A glob may not silently override a directory row narrower than the glob's own literal directory:
        # '*.py' would otherwise replace every directory's disposition, translated ones included.
        literal = re.split(r"[*?\[]", globs[0], maxsplit=1)[0]
        literal = literal[:literal.rfind("/") + 1]
        return globs[0], globs[1:] + [p for p in prefixes if len(p) > len(literal)]
    return (max(prefixes, key=len), []) if prefixes else (None, [])


def disposition_index(record: dict | None = None, placements: dict | None = None,
                      tracked: list[str] | None = None) -> dict:
    """Check the section-5 index and resolve every material path to its one current disposition.

    Returns {"vocabulary", "rows", "tree": {file: disposition}, "named": {"repo:path": disposition}}.
    Raises PathError naming every problem: a path without a disposition, two rows for one path, a row whose
    disposition is stale against its source, a wrong fixed translation, an archive that is not ARCHIVE, a
    row for a path that does not exist, or a blanket row over the whole tree.
    """
    record = record if record is not None else json.loads(METABOLISM_FILE.read_text())
    placements = placements if placements is not None else json.loads(INHERITANCE_FILE.read_text())
    tracked = tracked if tracked is not None else tracked_files()
    index = record.get("section5_index") or {}
    problems: list[str] = []
    if tuple(index.get("vocabulary") or ()) != SECTION5:
        problems.append(f"section5_index.vocabulary must be exactly {list(SECTION5)} (directive section 5)")
    current: dict[tuple, str] = {}                       # (repo, path) -> disposition text of its last naming entry
    for entry in record.get("entries") or []:
        for path in metabolism_paths(entry):
            current[(entry["repo"], path)] = entry["disposition"]
    archived: dict[tuple, tuple] = {}                    # (repo, path) -> (placement id, classification)
    for p in placements.get("placements") or []:
        for path in (p.get("archived") or {}).get("paths") or []:
            archived[(SECTION5_TREE, path)] = (p["id"], p["classification"])
    rows: dict[tuple, dict] = {}
    for row in index.get("rows") or []:
        key = (row.get("repo"), row.get("path"))
        where = f"{key[0]}:{key[1]}"
        if not key[0] or not key[1]:
            problems.append(f"row {row!r}: repo and path are required")
            continue
        if key in rows:
            problems.append(f"{where}: two rows, so two current dispositions")
            continue
        rows[key] = row
        disposition, source = row.get("disposition"), row.get("source")
        if disposition not in SECTION5:
            problems.append(f"{where}: {disposition!r} is not a section-5 disposition")
        if key[0] == SECTION5_TREE and key[1] in (".", "/", "*", "**"):
            problems.append(f"{where}: no blanket row may cover the whole tree")
        if key in archived:
            pid, cls = archived[key]
            if source != f"placement:{pid}" or disposition != "ARCHIVE" or row.get("from") != cls:
                problems.append(f"{where}: archived by placement {pid}; its row is ARCHIVE from placement:{pid} "
                                f"({cls})")
            continue
        if key[0] == SECTION5_TREE and disposition == "ARCHIVE":
            problems.append(f"{where}: ARCHIVE in the tree needs an inheritance placement that archived it")
        if source == "metabolism":
            if key not in current:
                problems.append(f"{where}: no metabolism entry names this path")
            elif row.get("from") != current[key]:
                problems.append(f"{where}: stale; its current metabolism disposition is {current[key]!r}")
            else:
                fixed = section5_translation(current[key])
                if fixed and disposition != fixed:
                    problems.append(f"{where}: {current[key]!r} translates to {fixed}, not {disposition}")
                if not fixed and not str(row.get("reason", "")).strip():
                    problems.append(f"{where}: {current[key]!r} has no fixed translation; give the reason")
        elif source == "index":
            if key in current:
                problems.append(f"{where}: the metabolism names this path; its row derives from it")
            if not str(row.get("reason", "")).strip():
                problems.append(f"{where}: an index-only row says why")
        else:
            problems.append(f"{where}: source must be 'metabolism', 'index' or the archiving placement")
    for key in sorted(set(current) | set(archived)):
        if key not in rows:
            problems.append(f"{key[0]}:{key[1]}: named by a record but has no section-5 disposition")
    tree_rows = {path: row for (repo, path), row in rows.items() if repo == SECTION5_TREE}
    resolved: dict[str, str] = {}
    used: set[str] = set()
    for file in tracked:
        path, rivals = _governing_row(tree_rows, file)
        if path is None:
            problems.append(f"{SECTION5_TREE}:{file}: material path without a section-5 disposition")
            continue
        if rivals:
            problems.append(f"{SECTION5_TREE}:{file}: matched by several rows {[path, *rivals]}; a glob may "
                            "not override another glob or a narrower directory row")
        used.add(path)
        resolved[file] = tree_rows[path]["disposition"]
    tracked_set = set(tracked)
    for path in tree_rows:
        if path not in used and (SECTION5_TREE, path) not in archived:
            problems.append(f"{SECTION5_TREE}:{path}: governs no tracked file (gone without an archive, or "
                            "shadowed by narrower rows)")
        if (SECTION5_TREE, path) in archived and path in tracked_set:
            problems.append(f"{SECTION5_TREE}:{path}: archived by a placement but still tracked")
    if problems:
        raise PathError("section-5 disposition index:\n  " + "\n  ".join(sorted(set(problems))))
    return {"vocabulary": list(SECTION5), "rows": len(rows), "tree": resolved,
            "named": {f"{r}:{p}": row["disposition"] for (r, p), row in rows.items()}}
