"""Directive section 73, the required final report, computed from evidence instead of written by hand.

Section 73 asks a substantial reconciliation or build session to report forty items, and ends "Never inflate
completeness". ``final_report`` answers each item from what the repository records:

- the directive map and its computed report (``acceptance.directive``);
- the developmental path (``greg/path.json`` through ``greg.path.position`` and ``build_status``);
- the intent records (``docs/intent``);
- the placement, disposition and deliberation records (``docs/collaboration``);
- the mechanism cards (``docs/mechanisms``);
- the organ manifests (``organs``);
- git;
- a recorded test run and a recorded CI check-run list, when given.

Every item carries a ``basis``:

- ``COMPUTED``: the value was read or derived from the named sources; ``sources`` names them.
- ``NOT_RECORDED``: the item is computable, but its input was not supplied or does not describe this tree, for
  example no ``--since`` ref, no recorded run, or a CI record for another commit. ``reason`` says which.
- ``PROSE_ONLY``: no machine-readable record answers the item. ``refs`` names the prose a reader must check, and
  nothing is filled in for it.

The report is complete only when all forty items are ``COMPUTED``. It never claims the prompt is built: that
verdict is the directive report's, copied unchanged. Nothing here grants, attaches or activates anything.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

from acceptance import ROOT
from acceptance import directive

VERSION = "final-report/1"
BASES = ("COMPUTED", "NOT_RECORDED", "PROSE_ONLY")
ITEMS = (
    "SOURCE COVERAGE MANIFEST", "FOUNDER INTENT RECONSTRUCTION", "FOUNDER CORRECTION TIMELINE",
    "PERMANENT CAPABILITY HORIZON", "CURRENT REALITY", "FINAL DESTINATION", "ACTIVE BACKCAST NODE", "ACTIVE GATE",
    "ACTIVE SINGLE BOTTLENECK METRIC", "INTENT CONFLICT MATRIX", "REPOSITORY ROLE MAP", "CANONICAL OWNERSHIP",
    "OPEN PR / BRANCH METABOLISM", "SUPERSEDED IMPLEMENTATION ASSUMPTIONS", "PRESERVED INTENDED EFFECTS",
    "PORTED MECHANISMS", "RECOMBINED MECHANISMS", "RETAINED ALTERNATIVES", "HISTORICAL EVIDENCE",
    "ONE-GREG PRODUCT PATH", "BODY / RUNTIME STATUS", "INFINITE GOAL CHASE STATUS", "COMPUTER-USE STATUS",
    "CAPABILITY GENESIS STATUS", "AI WORKFORCE STATUS", "SOP COMPOUNDING STATUS", "HUMAN WORK FABRIC STATUS",
    "BUSINESS-RUNTIME STATUS", "ZERO-TRUST / EVIDENCE STATUS", "ECONOMIC / COMPUTE STATUS", "EXACT CODE CHANGES",
    "TESTS EXECUTED", "CI RESULTS", "NEGATIVE EVIDENCE", "REALITY LEVEL OF EACH MAJOR CLAIM", "CURRENT LIMITATIONS",
    "CURRENT ACTIVE BOTTLENECK", "NEXT ACHIEVABLE NODE", "EXACT NEXT EXECUTABLE ACTION", "FOUNDER DECISIONS REQUIRED",
)
# Items 20-30 report a subsystem's status: each is read from the directive sections that ask for that subsystem,
# named by number and checked against their headings so a renumbered map cannot silently change the answer.
STATUS_SECTIONS = {
    20: {3: "ONE GREG", 26: "INSTALLABLE PRODUCT EXPERIENCE", 27: "GREG IS THE FACE, NOT THE WHOLE MACHINE"},
    21: {24: "EMBODIMENT", 29: "PERSISTENT OPERATION", 49: "MULTIPLE BODIES"},
    22: {19: "INFINITE GOAL CHASE"},
    23: {31: "COMPUTER USE"},
    24: {21: "ACQUIRE BEFORE INVENTING", 22: "FUNCTIONAL MORPHOGENESIS / CAPABILITY GENESIS"},
    25: {38: "AI WORKERS", 39: "ORGANIZATIONAL MORPHOGENESIS"},
    26: {40: "SOP / CAPABILITY COMPOUNDING"},
    27: {41: "HUMAN WORK FABRIC"},
    28: {43: "END-TO-END BUSINESS OPERATION", 44: "BUSINESS OBJECTIVE FUNCTION", 61: "BUSINESS PORTFOLIO"},
    29: {33: "SECRET AND CREDENTIAL BROKER", 34: "HOSTILE INPUT DEFENSE", 35: "GENERATED CODE IS UNTRUSTED",
         36: "ZERO TRUST / CRYPTOGRAPHIC EVIDENCE"},
    30: {46: "ECONOMIC COMPOUNDING", 48: "COMPUTE SCALING"},
}
INHERITANCE = "docs/collaboration/DEVELOPMENTAL-INHERITANCE-2026-09-30.json"
KERNEL_PLACEMENTS = "docs/collaboration/KERNEL-PR-PLACEMENTS.json"
SOURCE_CENSUS = "docs/PROJECT_SOURCE_CENSUS_2026-09-26.md"
_DATE = re.compile(r"(20\d\d)-?(\d\d)-?(\d\d)")


class ReportError(ValueError):
    """An input the report was given cannot describe this tree."""


def _item(n: int, basis: str, value=None, sources=(), reason: str | None = None, refs=()) -> dict:
    if basis not in BASES:
        raise ValueError(basis)
    row = {"n": n, "title": ITEMS[n - 1], "basis": basis, "value": value, "sources": list(sources)}
    if reason:
        row["reason"] = reason
    if refs:
        row["refs"] = list(refs)
    return row


def _json(root: Path, rel: str):
    path = root / rel
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _git(root: Path, *args: str) -> str | None:
    try:
        return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.CalledProcessError):
        return None


# -- the intent records ------------------------------------------------------------------------------------------

def intent_records(root: Path) -> tuple[list[dict], list[str]]:
    """Every intent record under docs/intent, normalized to id, state, date, conflicts, supersedes. A file that
    names no intent id is returned in the second list, never dropped silently."""
    records, unreadable = [], []
    for path in sorted((root / "docs/intent").glob("*.json")):
        rel = str(path.relative_to(root))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            unreadable.append(rel)
            continue
        rows = data.get("intents") if isinstance(data, dict) and isinstance(data.get("intents"), list) else [data]
        named = False
        for r in rows:
            if not isinstance(r, dict):
                continue
            iid = r.get("intent_id") or r.get("id")
            if not iid:
                continue
            named = True
            date = r.get("source_date") or r.get("source_date_or_version") or r.get("created_at") or ""
            m = _DATE.search(str(date)) or _DATE.search(iid)
            conflicts = r.get("conflicts") or []
            supersedes = r.get("supersedes") or []
            records.append({"id": iid, "file": rel,
                            "state": r.get("status") or r.get("state") or r.get("lifecycle_state") or "UNSTATED",
                            "date": "-".join(m.groups()) if m else None,
                            "conflicts": conflicts if isinstance(conflicts, list) else [conflicts],
                            "supersedes": supersedes if isinstance(supersedes, list) else [supersedes]})
        if not named:
            unreadable.append(rel)
    return records, unreadable


def _deliberations(root: Path) -> list[dict]:
    rows = []
    for path in sorted((root / "docs/collaboration").glob("deliberation-*.json")):
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            rows.append({"file": str(path.relative_to(root)), "decision": None, "alternatives": []})
            continue
        dec = d.get("decision") if isinstance(d, dict) else None
        if isinstance(dec, dict):
            dec = dec.get("decision")
        alts = d.get("alternatives") if isinstance(d, dict) and isinstance(d.get("alternatives"), list) else []
        rows.append({"file": str(path.relative_to(root)), "decision": dec if isinstance(dec, str) else None,
                     "alternatives": alts})
    return rows


# -- section-backed status items ---------------------------------------------------------------------------------

def _section_status(n: int, rep: dict) -> dict:
    by_n = {s["n"]: s for s in rep["sections"]}
    rows, problems = [], []
    for num, heading in STATUS_SECTIONS[n].items():
        s = by_n.get(num)
        if s is None or s["heading"] != heading:
            problems.append(f"section {num} is not '{heading}'")
            continue
        rows.append({"section": num, "heading": heading, "status": s["status"],
                     "asks_met": sum(a["met"] for a in s["asks"]), "asks": len(s["asks"]),
                     "open": [a["id"] for a in s["asks"] if not a["met"]]})
    if problems:
        return _item(n, "NOT_RECORDED", reason="; ".join(problems), sources=[directive.DIRECTIVE_MAP.name])
    statuses = {r["status"] for r in rows}
    overall = "DONE" if statuses == {"DONE"} else "OPEN" if statuses == {"OPEN"} else "PARTIAL"
    return _item(n, "COMPUTED", {"status": overall, "sections": rows},
                 sources=[f"acceptance/directive-sections.json sections {', '.join(map(str, STATUS_SECTIONS[n]))}"])


# -- the report --------------------------------------------------------------------------------------------------

def ci_summary(ci: object, head: str | None) -> tuple[dict | None, str | None]:
    """A recorded check-run list (``gh api repos/O/R/commits/SHA/check-runs``, or its ``check_runs`` list). Every run
    must be for ``head``: a record of another commit says nothing about this one."""
    runs = ci.get("check_runs") if isinstance(ci, dict) else ci
    if not isinstance(runs, list) or not runs:
        return None, "the CI record lists no check runs"
    if not head:
        return None, "this tree's commit is unknown, so no CI record can be matched to it"
    shas = {r.get("head_sha") for r in runs if isinstance(r, dict)}
    if shas != {head}:
        return None, f"the CI record is for {sorted(map(str, shas))}, not this tree's commit {head}"
    by = Counter((r.get("conclusion") or r.get("status") or "unknown") for r in runs)
    failing = sorted(r.get("name", "?") for r in runs if r.get("conclusion") in ("failure", "timed_out", "cancelled",
                                                                                 "action_required", "startup_failure"))
    pending = sorted(r.get("name", "?") for r in runs if r.get("status") != "completed")
    return {"commit": head, "runs": len(runs), "by_conclusion": dict(sorted(by.items())), "failing": failing,
            "pending": pending, "all_green": not failing and not pending}, None


def final_report(doc: dict, manifest: dict, contract: dict, *, root: Path = ROOT, outcomes: dict | None = None,
                 since: str | None = None, ci: object = None, head: str | None = None,
                 path_data: dict | None = None) -> dict:
    """The forty items of directive section 73 for the tree at ``root``. ``outcomes``: a recorded run of this tree
    (otherwise the directive's static ceilings, and item 32 is NOT_RECORDED). ``since``: a git ref; items 31 and 34
    then include the change and the capability delta since it. ``ci``: a recorded check-run list for ``head``."""
    from greg import path as devpath

    rep = directive.directive_report(doc, manifest, contract, outcomes, root)
    s = rep["summary"]
    asks = [a for sec in rep["sections"] for a in sec["asks"]]
    live = {a["id"]: a for sec in doc["sections"] for a in sec["asks"] if "retired" not in a}
    units = {u["id"]: u for u in doc.get("units", [])}
    head = head if head is not None else (_git(root, "rev-parse", "HEAD") or "").strip() or None
    data = path_data if path_data is not None else devpath.load()
    pos = devpath.position(None, data)
    build = devpath.build_status(None, data)
    active = pos.get("active") or {}
    intents, unreadable = intent_records(root)
    delibs = _deliberations(root)
    inherit = _json(root, INHERITANCE) or {}
    placements = inherit.get("placements", [])
    kernel = (_json(root, KERNEL_PLACEMENTS) or {}).get("placements", [])
    MAP = "acceptance/directive-sections.json"
    items: list[dict] = []

    # 1. what the directive's own text is answered by, and which founder sources are on record
    census = root / SOURCE_CENSUS
    items.append(_item(1, "COMPUTED", {
        "directive_sections_read": s["sections"], "of": directive.SECTIONS,
        "listed_lines_no_ask_answers": s["listed_lines_unaccounted"],
        "intent_sources_on_record": len(list((root / "docs/intent/sources").glob("*"))),
        "intent_records": len(intents), "intent_files_without_an_id": unreadable,
        "project_source_census": SOURCE_CENSUS if census.is_file() else None},
        sources=[MAP, directive.SOURCE, "docs/intent/sources/", SOURCE_CENSUS]))
    # 2-3. the intent records and their order
    items.append(_item(2, "COMPUTED", {"records": len(intents),
                                       "by_state": dict(sorted(Counter(r["state"] for r in intents).items())),
                                       "unreadable": unreadable}, sources=["docs/intent/*.json"]))
    dated = sorted((r for r in intents if r["date"]), key=lambda r: (r["date"], r["id"]))
    items.append(_item(3, "COMPUTED", {"timeline": [{"date": r["date"], "id": r["id"], "state": r["state"]}
                                                    for r in dated],
                                       "undated": sorted(r["id"] for r in intents if not r["date"])},
                       sources=["docs/intent/*.json"]))
    # 4. the horizons on the path, with what is currently real
    items.append(_item(4, "COMPUTED", {"horizons": len(data.get("horizons", [])),
                                       "by_feasibility": dict(sorted(Counter(h.get("feasibility", "UNSTATED")
                                                                             for h in data.get("horizons", []))
                                                                     .items()))},
                       sources=["greg/path.json horizons"]))
    # 5. current reality: the directive report's own verdicts, unchanged
    items.append(_item(5, "COMPUTED", {"ran": rep["ran"], **{k: s[k] for k in (
        "sections", "by_status", "asks", "asks_met", "build_residual", "listed_lines_unaccounted",
        "prompt_completely_built", "every_section_done")}, "path_achieved": pos.get("achieved", [])},
        sources=[MAP, "greg/path.json"]))
    items.append(_item(6, "COMPUTED", {"destination": data.get("destination"),
                                       "completion_boundary": (data.get("completion_boundary") or {}).get("product"),
                                       "reality_status": data.get("reality_status")},
                       sources=["greg/path.json destination", "greg/path.json completion_boundary"]))
    # 7-9. the active node, its gate and its metric, as greg path computes them without a body ledger
    items.append(_item(7, "COMPUTED", {"id": active.get("id"), "title": active.get("title"),
                                       "achieved": pos.get("achieved", [])}, sources=["greg.path.position"]))
    items.append(_item(8, "COMPUTED", {"node": active.get("id"), "gate": active.get("gate"),
                                       "exit_evidence": active.get("exit_evidence", [])},
                       sources=["greg.path.position"]))
    items.append(_item(9, "COMPUTED", {"node": active.get("id"), "sbm": active.get("sbm"),
                                       "measurement": active.get("measurement")}, sources=["greg.path.position"]))
    # 10. conflicts each intent record names
    items.append(_item(10, "COMPUTED", {"records_naming_conflicts": sum(1 for r in intents if r["conflicts"]),
                                        "matrix": [{"id": r["id"], "conflicts": r["conflicts"]}
                                                   for r in intents if r["conflicts"]]},
                       sources=["docs/intent/*.json conflicts"]))
    # 11. organ manifests
    organs = []
    for path in sorted((root / "organs").glob("*.manifest.yaml")):
        text = path.read_text(encoding="utf-8")
        m = re.search(r"^\s*(?:organ_id|id|name):\s*(\S.*)$", text, re.M)
        organs.append({"manifest": str(path.relative_to(root)), "organ": m.group(1).strip("'\" ") if m else None})
    items.append(_item(11, "COMPUTED", {"organs": organs}, sources=["organs/*.manifest.yaml"]))
    # 12. which paths the map names as owning each ask
    owners = Counter(p for a in live.values() for p in a.get("owner_paths", []))
    items.append(_item(12, "COMPUTED", {"owner_paths": len(owners), "most_cited": owners.most_common(10),
                                        "asks_without_owner": sorted(i for i, a in live.items()
                                                                     if not a.get("owner_paths"))},
                       sources=[f"{MAP} owner_paths"]))
    # 13. branches git can see here and the recorded PR placements
    refs = _git(root, "for-each-ref", "--format=%(refname:short)", "refs/remotes")
    merged = _git(root, "branch", "-r", "--merged", "HEAD")
    if refs is None or merged is None:
        items.append(_item(13, "NOT_RECORDED", reason="git cannot list this tree's remote branches",
                           sources=[KERNEL_PLACEMENTS]))
    else:
        remote = [r for r in refs.split() if not r.endswith("/HEAD") and "/" in r]
        done = {r.strip() for r in merged.splitlines()}
        items.append(_item(13, "COMPUTED", {
            "remote_branches_fetched_here": len(remote),
            "not_merged_into_head": len([r for r in remote if r not in done]),
            "kernel_pr_placements": dict(sorted(Counter(p.get("disposition") for p in kernel).items()))},
            sources=["git for-each-ref refs/remotes (as fetched in this checkout)", KERNEL_PLACEMENTS]))
    # 14-19. placements on the path, cards, deliberated alternatives, evidence directories
    by_class = Counter(p.get("classification") for p in placements)
    items.append(_item(14, "COMPUTED", {
        "placements": [p["id"] for p in placements
                       if p.get("classification") == "SUPERSEDED_IMPLEMENTATION_ASSUMPTION"],
        "kernel_prs": [p.get("number") for p in kernel if p.get("disposition") == "SUPERSEDED IMPLEMENTATION"],
        "intent_records_superseding": sorted(r["id"] for r in intents if r["supersedes"])},
        sources=[INHERITANCE, KERNEL_PLACEMENTS, "docs/intent/*.json supersedes"]))
    effects = [h for h in data.get("horizons", []) if h.get("intended_effect")]
    items.append(_item(15, "COMPUTED", {
        "horizon_effects_kept": len(effects),
        "placements_effect_active": sum(1 for p in placements if p.get("intended_effect_status") == "active"),
        "placements": len(placements)}, sources=["greg/path.json horizons", INHERITANCE]))
    items.append(_item(16, "COMPUTED", {
        "placements": [p["id"] for p in placements if p.get("classification") == "PORTABLE_MECHANISM"],
        "kernel_prs": [p.get("number") for p in kernel if p.get("disposition") == "PORT MECHANISM"]},
        sources=[INHERITANCE, KERNEL_PLACEMENTS]))
    cards = []
    for path in sorted((root / "docs/mechanisms").glob("MC-*")):
        if path.suffix in (".json", ".md"):
            cards.append(path.stem)
    items.append(_item(17, "COMPUTED", {"mechanism_cards": sorted(set(cards)),
                                        "also_described_in_prose": "docs/FOUNDER_INTENT_LEDGER.md"},
                       sources=["docs/mechanisms/MC-*"]))
    items.append(_item(18, "COMPUTED", {
        "deliberations": len(delibs),
        "alternatives_recorded": sum(len(d["alternatives"]) for d in delibs),
        "by_decision": dict(sorted(Counter(d["decision"] or "UNREADABLE" for d in delibs).items()))},
        sources=["docs/collaboration/deliberation-*.json alternatives"]))
    evid = root / "docs/evidence"
    items.append(_item(19, "COMPUTED", {
        "evidence_directories": len([p for p in evid.iterdir() if p.is_dir()]) if evid.is_dir() else 0,
        "historical_placements": by_class.get("HISTORICAL_EVIDENCE", 0),
        "kernel_prs_historical": sum(1 for p in kernel if p.get("disposition") == "HISTORICAL")},
        sources=["docs/evidence/", INHERITANCE, KERNEL_PLACEMENTS]))
    # 20-30. subsystem status from the directive sections that ask for it
    for n in range(20, 31):
        items.append(_section_status(n, rep))
    # 31. the change since a ref, and the capability delta it bought
    delta = None
    if since is None:
        items.append(_item(31, "NOT_RECORDED", reason="no --since ref: there is no change to list"))
    else:
        diff = _git(root, "diff", "--name-status", since, "HEAD")
        base = directive.map_at(since, root) if diff is not None else None
        if diff is None:
            raise ReportError(f"cannot read git ref {since}")
        if base is not None:
            delta = directive.capability_delta(base, (doc, manifest, contract), directive.read_at(since, root),
                                               directive.read_tree(root), head_outcomes=outcomes, root=root)
        files = [line.split("\t", 1) for line in diff.splitlines() if line.strip()]
        items.append(_item(31, "COMPUTED", {
            "since": since, "files_changed": len(files),
            "by_status": dict(sorted(Counter(f[0][0] for f in files).items())),
            "files": [f[-1] for f in files][:200], "listed_up_to": 200,
            "capability_delta": None if delta is None else {
                k: [r["id"] for r in delta[k]] for k in ("gained", "rose", "lost", "unproven")}},
            sources=[f"git diff --name-status {since} HEAD", "acceptance.directive.capability_delta"]))
    # 32. a recorded run
    if outcomes is None:
        items.append(_item(32, "NOT_RECORDED", reason="no recorded run (--outcomes): no test ran for this report"))
    else:
        counted = Counter(v.get("outcome", "unknown") for v in outcomes.values())
        items.append(_item(32, "COMPUTED", {"nodes": len(outcomes), "by_outcome": dict(sorted(counted.items())),
                                            "commit_recorded": False},
                           sources=["--outcomes (an acceptance run; it does not record its commit)"]))
    # 33. CI for this commit
    if ci is None:
        items.append(_item(33, "NOT_RECORDED", reason="no CI record (--ci): the harness does not read CI"))
    else:
        summary, why = ci_summary(ci, head)
        items.append(_item(33, "COMPUTED", summary, sources=["--ci check-run record"]) if summary
                     else _item(33, "NOT_RECORDED", reason=why))
    # 34. negative evidence: what failed, what was lost, what stays open
    failed = sorted(k for k, v in (outcomes or {}).items() if v.get("outcome") in ("failed", "error"))
    items.append(_item(34, "COMPUTED", {
        "open_sections": [x["n"] for x in rep["sections"] if x["status"] == "OPEN"],
        "asks_open": s["asks"] - s["asks_met"],
        "failed_or_errored_nodes": failed if outcomes is not None else None,
        "asks_lost_since": None if delta is None else [r["id"] for r in delta["lost"]],
        "asks_gained_without_new_evidence": None if delta is None else [r["id"] for r in delta["unproven"]]},
        sources=[MAP] + (["--outcomes"] if outcomes is not None else [])
        + (["acceptance.directive.capability_delta"] if delta is not None else [])))
    # 35. the tier each ask reached, against the tier it needs
    items.append(_item(35, "COMPUTED", {
        "by_tier": dict(sorted(Counter(a["tier"] for a in asks).items())),
        "asks": [{"id": a["id"], "tier": a["tier"], "required": a["required_tier"], "met": a["met"]}
                 for a in asks],
        "static_ceiling": not rep["ran"]}, sources=[MAP]))
    # 36. what building cannot close
    blocked = [a for a in asks if not a["met"] and (a["blocker"] or {}).get("class") in ("EXTERNAL", "FOUNDER_ONLY")]
    items.append(_item(36, "COMPUTED", {
        "open_by_blocker": s["open_by_blocker"],
        "not_closable_by_building": [{"id": a["id"], "class": a["blocker"]["class"],
                                      "reason": a["blocker"].get("reason")} for a in blocked]},
        sources=[f"{MAP} blockers"]))
    # 37-39. the bottleneck, the build frontier, the first buildable unit
    order = rep["buildable_in_dependency_order"]
    first = next((r for r in order if not r.get("prerequisite_only")), order[0] if order else None)
    items.append(_item(37, "COMPUTED", {"acceptance_frontier": build.get("acceptance_frontier"),
                                        "sbm": active.get("sbm"),
                                        "first_buildable_unit": first and first["unit"]},
                       sources=["greg.path.build_status", MAP]))
    items.append(_item(38, "COMPUTED", {"build_frontier": build.get("build_frontier"),
                                        "units_in_dependency_order": [r["unit"] for r in order]},
                       sources=["greg.path.build_status", MAP]))
    if first is None:
        items.append(_item(39, "COMPUTED", {"unit": None, "smallest_next_build": active.get("smallest_next_build"),
                                            "note": "no BUILDABLE_NOT_BUILT ask is open"},
                           sources=["greg.path.position", MAP]))
    else:
        u = units.get(first["unit"] or "", {})
        items.append(_item(39, "COMPUTED", {"unit": first["unit"], "title": u.get("title"), "asks": first["asks"],
                                            "depends_on": u.get("depends_on", []),
                                            "command": "python -m acceptance directive"},
                           sources=[f"{MAP} units", "acceptance.directive.unit_order"]))
    # 40. founder decisions: founder-only asks and deliberations that end in one
    founder = [a for a in asks if not a["met"] and (a["blocker"] or {}).get("class") == "FOUNDER_ONLY"]
    items.append(_item(40, "COMPUTED", {
        "founder_only_asks": [{"id": a["id"], "reason": a["blocker"].get("reason")} for a in founder],
        "deliberations_awaiting_founder": [d["file"] for d in delibs if d["decision"] == "NEEDS_FOUNDER_DECISION"],
        "kernel_prs_awaiting_founder": [p.get("number") for p in kernel
                                        if p.get("disposition") == "NEEDS FOUNDER DECISION"]},
        sources=[f"{MAP} FOUNDER_ONLY blockers", "docs/collaboration/deliberation-*.json", KERNEL_PLACEMENTS]))

    assert [i["n"] for i in items] == list(range(1, 41)), "every item, in order"
    by_basis = Counter(i["basis"] for i in items)
    return {"version": VERSION, "head": head, "since": since, "ran": rep["ran"],
            "items": items,
            "summary": {"items": len(items), "by_basis": {b: by_basis.get(b, 0) for b in BASES},
                        "report_complete": by_basis.get("COMPUTED", 0) == len(ITEMS),
                        "prompt_completely_built": s["prompt_completely_built"],
                        "every_section_done": s["every_section_done"]}}


def report_problems(rep: dict) -> list[str]:
    """What would make a final report inflate completeness: a missing or reordered item, an uncomputed item
    without a stated reason or prose reference, or a summary that claims more than its items show."""
    found = []
    items = rep.get("items", [])
    if [i.get("n") for i in items] != list(range(1, len(ITEMS) + 1)):
        found.append("the report does not carry all forty items in order")
    for i in items:
        n = i.get("n")
        if i.get("basis") not in BASES:
            found.append(f"item {n}: basis {i.get('basis')!r} is not one of {BASES}")
        elif i["basis"] == "COMPUTED" and not i.get("sources"):
            found.append(f"item {n}: computed from no named source")
        elif i["basis"] == "NOT_RECORDED" and not i.get("reason"):
            found.append(f"item {n}: not recorded, without saying why")
        elif i["basis"] == "PROSE_ONLY" and not i.get("refs"):
            found.append(f"item {n}: prose-only, without naming the prose")
        if i.get("basis") != "COMPUTED" and i.get("value") is not None:
            found.append(f"item {n}: an uncomputed item carries a value")
    s = rep.get("summary", {})
    computed = sum(1 for i in items if i.get("basis") == "COMPUTED")
    if s.get("report_complete") and computed != len(ITEMS):
        found.append(f"the summary calls the report complete with {computed} of {len(ITEMS)} items computed")
    reality = next((i for i in items if i.get("n") == 5), None)
    if reality and reality.get("basis") == "COMPUTED":
        for key in ("prompt_completely_built", "every_section_done"):
            if bool(s.get(key)) != bool(reality["value"].get(key)):
                found.append(f"the summary's {key} differs from the directive report's")
    return found


def print_report(rep: dict) -> None:
    print(f"final report (directive section 73) at {rep['head'] or 'unknown commit'}"
          + (f", since {rep['since']}" if rep["since"] else "")
          + (" -- tests ran" if rep["ran"] else " -- static ceilings: no test ran"))
    for i in rep["items"]:
        mark = {"COMPUTED": "", "NOT_RECORDED": "  [NOT RECORDED: " + i.get("reason", "") + "]",
                "PROSE_ONLY": "  [PROSE ONLY: see " + ", ".join(i.get("refs", [])) + "]"}[i["basis"]]
        value = "" if i["value"] is None else json.dumps(i["value"], sort_keys=True, default=str)
        print(f"  {i['n']:>2}. {i['title']}{mark}")
        if value:
            print(f"      {value[:400]}{' ...' if len(value) > 400 else ''}")
    s = rep["summary"]
    print(f"{s['by_basis']['COMPUTED']}/{s['items']} items computed from evidence, {s['by_basis']['NOT_RECORDED']} "
          f"not recorded, {s['by_basis']['PROSE_ONLY']} prose only; report complete: "
          f"{'yes' if s['report_complete'] else 'NO'}; prompt completely built: "
          f"{'yes' if s['prompt_completely_built'] else 'NO'}")
