"""The practice missions of CHROMEBOOK_PRACTICE_RUNS.md: small, free, local, and slow enough for a person to
interrupt. Each is an ordinary founder-signed mission on the ordinary path; none is authority of its own.

- ``practice-goal``: a standing mission over two notes in its own workspace. One is repaired inside its light cone;
  the other always waits for the founder. Bound to a GOAL (``greg gravity authorize --from-mission``) it sleeps for a
  day at a time unless evidence about its notes arrives.
- ``practice-post``: one line posted to a file by a slow tool (``mcp.act``, never retried blindly), so GREG can be
  stopped before the change or after it, with no receipt either way.
- ``practice-worker``: one short report by a confined script worker (``worker.commission``), which leaves half a
  report behind when GREG is stopped under it.
"""
from __future__ import annotations

from pathlib import Path

from greg.templates import _horizon, _slug, mcp_act

DRAFT, NOTICE = "Shop hours: 9 to 5. (draft)", "Shop hours: 9 to 5."
WORKER_CENTS = 0.01        # a work order must name a cap above zero; the script worker has nothing to spend it on
WORKER = '''import pathlib, time
pathlib.Path("half-report.txt").write_text("This report is half")
time.sleep(20)
pathlib.Path("half-report.txt").unlink()
pathlib.Path("report.txt").write_text("Practice report: the work was done once, from the start.\\n")
'''


def practice_goal(*, name: str, workspace_root: Path, horizon_days: float = 7) -> dict:
    mid = f"m:practice-goal-{_slug(name, 30)}"
    notes = Path(workspace_root).resolve() / mid.replace(":", "_")

    def check(name, text):
        return {"check_id": name, "description": f"{name}.txt says: {text}",
                "sensor": {"capability": "fs.read", "params": {"path": str(notes / f"{name}.txt")},
                           "target": f"fs:{name}.txt"},
                "predicate": {"op": "contains", "field": "text", "value": text}}

    def write(name, text, why):
        return {"action_id": f"write-{name}", "capability": "fs.write", "target": f"workspace:{name}.txt",
                "params": {"relative_path": f"{name}.txt", "content": text + "\n"}, "advances": [name],
                "rationale": why}
    return {
        "mission_id": mid, "founder_expression": "Keep my shop notice right. Ask me before you write the notice.",
        "intended_effect": "draft.txt and notice.txt in the practice notes show the shop hours",
        "priority": 50, "closure": {"kind": "infinite", "ladder": [["draft"], ["notice"]], "cadence_seconds": 86400},
        "success_checks": [check("draft", DRAFT), check("notice", NOTICE)],
        "strategies": [write("draft", DRAFT, "keep the draft right (allowed once signed)"),
                       write("notice", NOTICE, "write the notice (asks Alfonso first)")],
        "light_cone": {"capabilities": ["fs.read", "fs.write"],
                       "targets": ["fs:draft.txt", "fs:notice.txt", "workspace:draft.txt"],
                       "max_consequence_class": "internal_write", "budget_usd": 0, "horizon": _horizon(horizon_days)}}


def practice_post(*, folder: str, text: str) -> dict:
    root, name = Path(folder).expanduser().resolve(), _slug(text, 30)
    outbox = str(root / "outbox")
    return {**mcp_act(server="post-line", root=str(root), command=[str(root / "post-line"), outbox], tool="post_line",
                      arguments={"name": name, "text": text}, writable=[outbox], check_path=f"{outbox}/{name}.txt",
                      expect={"op": "contains", "field": "text", "value": text},
                      founder_expression=f"Post this line to my practice outbox, once: {text}"),
            "mission_id": f"m:practice-post-{name}"}


def practice_worker(*, name: str) -> dict:
    order = f"practice-report-{_slug(name, 30)}"
    target = f"work:{order}"
    return {
        "mission_id": f"m:practice-worker-{_slug(name, 30)}", "founder_expression": "Have a worker write my practice report.",
        "intended_effect": "one short report, written by a confined script and checked by GREG",
        "priority": 50, "closure": {"kind": "bounded"},
        "success_checks": [{"check_id": "report_accepted", "description": "GREG's separate check accepts the report",
                            "sensor": {"capability": "worker.appraise", "params": {"order": order}, "target": target},
                            "predicate": {"op": "equals", "field": "verdict", "value": "ACCEPTED"}}],
        "strategies": [{"action_id": "write-report", "capability": "worker.commission", "target": target,
                        "params": {"order": order, "mode": "document", "objective": "write the practice report",
                                   "acceptance": {"output": "report.txt", "max_changed_files": 1},
                                   "allowed_paths": ["report.txt"], "provider": "script", "context": WORKER,
                                   "max_budget_usd": WORKER_CENTS, "timeout_seconds": 60},
                        "cost_usd": WORKER_CENTS, "advances": ["report_accepted"],
                        "rationale": "one confined script; no model, no network, nothing to pay"}],
        # Two caps: an interrupted run's cap stays booked, because GREG cannot show that it spent nothing.
        "light_cone": {"capabilities": ["worker.commission", "worker.appraise"], "targets": [target],
                       "max_consequence_class": "internal_write", "budget_usd": 2 * WORKER_CENTS,
                       "horizon": _horizon(1)}}


def build(template: str, *, text: str, folder: str | None, workspace_root: Path) -> dict:
    """One practice mission. ``text`` is its name (the line itself for ``practice-post``): another text, another run."""
    if template == "practice-goal":
        return practice_goal(name=text, workspace_root=workspace_root)
    return practice_post(folder=folder, text=text) if template == "practice-post" else practice_worker(name=text)
