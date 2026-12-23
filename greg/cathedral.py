"""Cathedral detector: the constitution's "cathedral" kill condition, computed from git history and the ledger.

constitution/constitution.ucl, kill_condition "cathedral": "activity rises while external outcomes remain unchanged,
or the Kernel adds more cost than control", then "suspend_expansion_and_escalate(alfonso)". The compiler parses it
(compiler/ucl_compiler.py ``kill_conditions``); until now nothing evaluated it. Directive 2026-10-28 section 55: when
architectures, documents, PRs and subsystems grow while founder usability, verified mission closures, external effect
and real business loops stay flat, STOP HORIZONTAL EXPANSION and converge.

This computes the first clause over one window [since, until):

* activity, from git objects only, never from what markdown says: the commits on HEAD whose committer time falls in
  the window, the PR-like merges among them, and the files they added (.md, .py, evidence READMEs). A rename is not a
  new file; a merge counts the files it added itself, new against every parent. Replace refs are ignored, so a graft
  cannot cut the history counted;
* outcomes, from a body's ledger only, at the founder tier only, on the founder's designated body only: verified
  founder-tier closures (``OUTCOME_RULE``: VEPMC's own row for the closure shows ``founder_body``,
  ``appraised_verified`` and no fixture evidence, and greg/metrics.py ``founder_tier`` puts its mission at the founder
  tier), VEPMC's ``founder_tier_count`` and the nodes achieved on the founder's path (greg/path.py ``position``). Each
  is read on the ledger as it stood at ``since`` and at ``until`` (a prefix of the append-only ledger, cut by its
  record times, which must not run backwards across the cut) and the two are compared;
* vertical progress, beside the outcomes and never counted as one: the build frontier, the nodes built and the
  structural depth (greg/path.py ``build_status``) at both ends. A test key, a fixture or a rehearsal moves the build
  frontier and never an outcome (``greg.path.BUILD_RULE``).

Verdicts: CATHEDRAL when activity reached its floor (``THRESHOLDS``, scaled to the window by ``floors``) while no
outcome moved; NOT_CATHEDRAL when an outcome moved or activity stayed under every floor; INSUFFICIENT_HISTORY when
either history cannot decide:

* git cannot show the window in full: a shallow clone (reported with its depth, its reachable commits and no counts),
  a grafts file, a partial clone (reading it could fetch from its promisor remote), no repository, or a path that is
  not the top of its repository (git would measure the enclosing one);
* no body ledger was read: the outcomes are unmeasured, never assumed flat;
* the ledger does not cover the window as the founder's body: it begins after the window ends, its record times run
  backwards across the window's start or end (a clock that was ahead), it carries no founder-signed designation, or
  the designation came after the window started and no outcome moved since (outcomes before it are on no ledger read
  here, so "unchanged" is not shown for the whole window). An outcome that moved inside the covered part decides
  NOT_CATHEDRAL.

When the only gap is the designation (none yet, or one inside the window) while activity rose and nothing moved,
the report adds ``conditional``: CATHEDRAL holds if no founder-designated body exists outside the ledger read. That
is the build phase's case (no founder body exists yet), kept visible instead of folded into INSUFFICIENT_HISTORY.

``detect`` does not compute the second clause; ``cost_control`` does ("the Kernel adds more cost than control"), and
``self_authorization`` reads the constitution's other kill condition against the ledger. Both answer from recorded facts
or say INSUFFICIENT_EVIDENCE and name the missing fact. ``section_55`` reports section 55's four outcomes one by one
(verified closures, business loops with their verified revenue, external effect, founder usability), typed
INSUFFICIENT_EVIDENCE where the ledger holds no such observation; the verdict stays on the measures above.

``Review`` is the running Body's own schedule for all three: the cathedral condition once a UTC day (git is read on a
side thread, never holding a turn), self_authorization with each telemetry record. It records what it found as a fact
(``kill_condition.evaluated``) that the morning report shows; no finding stops, pauses, disables or asks anything.

``detect`` is read-only and inert: the ledger is read through the caller's read-only journal (``greg.body.observe``) and copied into
memory for the window's start; git is only read, in the given repository only, and never fetches. It writes no
history, raises no founder ask, pauses nothing and grants nothing. The constitutional response it names is the
founder's to take.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import math
import os
from pathlib import Path
import re
import subprocess
import threading

from greg import metrics
from greg import path as devpath
from greg.journal import Journal, iso
from provenance.digests import sha256_json

KERNEL_ROOT = Path(__file__).resolve().parents[1]
CATHEDRAL, NOT_CATHEDRAL, INSUFFICIENT_HISTORY = "CATHEDRAL", "NOT_CATHEDRAL", "INSUFFICIENT_HISTORY"

# Every declared threshold, in one place. Activity rose when any one measure reaches its floor inside the window;
# an outcome moved when any one founder-tier measure grew between the window's start and its end.
THRESHOLDS = {
    "window_days": 30,
    "activity_floor": {"commits": 20, "pr_like_merges": 5, "new_md": 10, "new_py": 10, "new_evidence_readmes": 3},
    "floor_scaling": "each floor is per window_days; a longer window scales it up by days / window_days (rounded up), "
                     "a shorter one keeps it, so a longer window never makes steady activity read as risen",
    "outcome_moved_when_any_grew": ["founder_tier_closures", "vepmc_founder_tier_count", "achieved_nodes"],
}
ACTIVITY_RULE = ("git objects only: commits on HEAD with committer time in [since, until); a PR-like merge has more "
                 "than one parent or a GitHub merge subject ('Merge pull request #N', '... (#N)'); new files are paths "
                 "the window's commits added (renames detected, so a move is not new), counted once each; a merge "
                 "adds a path only when it is new against every parent (what a merged branch brought counts at its "
                 "own commits); an evidence README is a README.md under a directory named evidence")
OUTCOME_RULE = ("founder tier only, on the founder's designated body only, read on the body's ledger at the window's "
                "start and end. A closure counts when greg.metrics.vepmc's own row for it shows founder_body (it "
                "closed on the body and platform a founder-signed BODY_DESIGNATE named the first founder body, and "
                "was registered after that designation), appraised_verified (the separate-process appraisal returned "
                "VERIFIED) and no fixture evidence, and greg.metrics.founder_tier puts its mission at the founder "
                "tier; it does not need founder acceptance or VEPMC's other conditions, which founder_tier_count adds. "
                "VEPMC counts founder_tier_count; the founder's path counts its achieved nodes (greg.path.position). "
                "Test-key, fixture, rehearsal, unappraised and refuted closures never count. The founder tier is the "
                "key holder's claim of passphrase custody (greg.metrics.CUSTODY_CLAIM), so this inherits that "
                "residual")
COVERAGE_RULE = ("the outcomes cover the window from the founder-signed designation on: a ledger that begins after the "
                 "window ends, whose record times run backwards across the window's start or end, or that carries no "
                 "designation measures nothing of the founder's, and one designated after the window starts cannot "
                 "show 'unchanged' for the whole window (an outcome that moved still decides)")
CONDITIONAL_RULE = ("activity rose and nothing moved on the ledger read, which is not (or not for the whole window) a "
                    "founder-designated body: founder-tier outcomes exist only on such a body (VEPMC's founder_body), "
                    "so they were zero here. CATHEDRAL holds if no founder-designated body exists outside the ledger "
                    "read; this report cannot see one, so the verdict stays INSUFFICIENT_HISTORY")
VERTICAL_RULE = ("reported beside the outcomes and never counted as one: " + devpath.BUILD_RULE)
NO_LEDGER = ("no body ledger was read, so founder-tier closures, VEPMC and the founder's path are unmeasured and never "
             "assumed flat: pass --body (the body at --home) or --body HOME")
INERT = ("this report writes nothing, raises no founder ask, pauses nothing and grants nothing; the constitutional "
         "response is the founder's")
PR_SUBJECT = re.compile(r"^Merge pull request #\d+|\(#\d+\)\s*$")


class CathedralError(ValueError):
    pass


def floors(days: float) -> dict:
    """The activity floors for a window of ``days``: see THRESHOLDS["floor_scaling"]."""
    scale = max(1.0, days / THRESHOLDS["window_days"])
    return {k: math.ceil(round(floor * scale, 9)) for k, floor in THRESHOLDS["activity_floor"].items()}


def kill_condition(root: Path = KERNEL_ROOT) -> dict:
    """The constitution's own words for the condition, read through the compiler that parses them."""
    from compiler.ucl_compiler import compile_constitution
    compiled = compile_constitution(str(root))
    return {"name": "cathedral", **compiled.kill_conditions["cathedral"], "source": "constitution/constitution.ucl",
            "evaluated_here": "the first clause (activity against founder-tier outcomes); not the cost-control clause"}


def window(*, since: datetime | str | None = None, until: datetime | str | None = None, days: float | None = None,
           now: datetime | None = None) -> tuple[datetime, datetime]:
    """[since, until) in UTC. ``until`` defaults to now, ``since`` to ``until`` minus ``days`` (default 30)."""
    def moment(value, name):
        if value is None or isinstance(value, datetime):
            parsed = value
        else:
            try:
                parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except ValueError:
                raise CathedralError(f"--{name} is not an ISO 8601 time: {value!r}") from None
        if parsed is not None and parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return None if parsed is None else parsed.astimezone(timezone.utc)
    if days is not None and since is not None:
        raise CathedralError("give --since or --days, not both")
    try:                    # a moment or a span past the calendar's range is refused, never a traceback
        end = moment(until, "until") or (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        start = moment(since, "since")
        if start is None:
            span = THRESHOLDS["window_days"] if days is None else days
            if not span > 0:
                raise CathedralError("--days must be positive")
            start = end - timedelta(days=span)
    except (OverflowError, ValueError) as exc:
        if isinstance(exc, CathedralError):
            raise
        raise CathedralError(f"the window is outside the representable calendar: {exc}") from None
    if not start < end:
        raise CathedralError("the window must start before it ends")
    return start, end


# -- activity, from git objects -----------------------------------------------------------------------

def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    # The caller's GIT_* variables are dropped: GIT_DIR, GIT_WORK_TREE and the rest (which git exports to every hook)
    # would point the read at another repository, and GIT_CONFIG_PARAMETERS would change how it is read.
    # GIT_OPTIONAL_LOCKS=0: a status-like read must not refresh the index or take a lock. GIT_NO_REPLACE_OBJECTS=1: a
    # replace ref (git replace --graft) cannot cut or rewrite the history counted. GIT_NO_LAZY_FETCH=1 (git 2.44 and
    # later): a missing object is never fetched; older git is covered by refusing partial clones (``activity``).
    # log.showRoot: a root commit's files are always listed. A path that is not UTF-8 is read with surrogate escapes.
    # A missing git or a read that times out is a failed read (returncode 127), reported as incomplete history, never a
    # crash.
    argv = ["git", "-C", str(repo), "-c", "core.quotepath=off", "-c", "log.showSignature=false", "-c",
            "log.showRoot=true", *args]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        return subprocess.run(argv, capture_output=True, encoding="utf-8", errors="surrogateescape", timeout=300,
                              env={**env, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C",
                                   "GIT_NO_REPLACE_OBJECTS": "1", "GIT_NO_LAZY_FETCH": "1"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(argv, 127, "", f"{type(exc).__name__}: {exc}")


STATUS = re.compile(r"[ACDMRTUXB][0-9]*")


def _added(stdout: str, inside: dict) -> dict:
    """{path: commit} for the paths ``git log -z -m --name-status --format=%H`` shows added by a commit in ``inside``
    ({commit: number of parents}).

    The output is NUL-separated: a commit's hash, then (status, path) pairs (``--diff-filter=A`` lists additions only,
    so no rename or copy carries a second path). A token where a pair would begin is a status or the next commit's
    hash, never a path, so a path holding any byte but NUL (U+001E or a newline included) is read as one path of its
    own commit. ``-m`` lists a merge once per
    parent: a path counts for a merge only when it is added against every parent, so the merge added it itself (an
    evil merge or a conflict resolution); what a merged branch brought counts at its own commits."""
    tokens, seen, sha, i = stdout.split("\0"), {}, None, 0
    while i < len(tokens):
        token = tokens[i].lstrip("\n")
        if sha is not None and STATUS.fullmatch(token) and i + 1 < len(tokens):
            if token == "A" and sha in inside and tokens[i + 1]:
                seen.setdefault(tokens[i + 1], {}).setdefault(sha, 0)
                seen[tokens[i + 1]][sha] += 1
            i += 2
            continue
        sha, i = token.strip(), i + 1
    added = {}
    for path, by in seen.items():
        for commit, times in by.items():
            if times >= max(1, inside.get(commit, 0)):
                added.setdefault(path, commit)
                break
    return added


def activity(repo: Path | str, since: datetime, until: datetime) -> dict:
    """What the window's commits on HEAD did, from git objects; ``complete`` False (and no counts) when git cannot
    show the window in full."""
    repo = Path(repo)
    out = {"repository": str(repo), "rule": ACTIVITY_RULE}
    top = _git(repo, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return {**out, "complete": False, "counts": None,
                "why": f"{repo} is not a git work tree, or git could not be run there"}
    if Path(top.stdout.strip()).resolve() != repo.resolve():   # git found an enclosing repository, not this one
        return {**out, "complete": False, "counts": None,
                "why": f"{repo} is not the top of a git work tree (git would read the repository at "
                       f"{top.stdout.strip()}), so no count is given for it"}
    settings = _git(repo, "config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$").stdout
    promisor = [key for key, *value in (line.split(None, 1) for line in settings.splitlines())
                if (value or [""])[0].strip().lower() not in ("", "false")]
    if promisor:
        return {**out, "complete": False, "counts": None, "partial_clone": True,
                "why": f"a partial clone ({promisor[0]}): reading its history could fetch missing objects from the "
                       "promisor remote, so no count is given and nothing is fetched"}
    if _git(repo, "rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        # depth: the commits on HEAD's first-parent line (what ``clone --depth N`` keeps); reachable: every commit
        # reachable from HEAD, more than the depth when merges brought in other lines
        depth, reachable = (_git(repo, "rev-list", "--count", *first, "HEAD").stdout.strip()
                            for first in (("--first-parent",), ()))
        return {**out, "complete": False, "shallow": True, "depth": int(depth) if depth.isdigit() else None,
                "reachable_commits": int(reachable) if reachable.isdigit() else None, "counts": None,
                "why": f"shallow clone: HEAD's first-parent line is cut at {depth or 'an unknown number of'} commits "
                       f"and only {reachable or 'an unknown number of'} commits are reachable from HEAD, so the "
                       "window's activity cannot be counted in full and no count is given"}
    grafts = _git(repo, "rev-parse", "--git-path", "info/grafts").stdout.strip()
    if grafts and (repo / grafts).is_file():                    # git honours it even with replace refs ignored
        return {**out, "complete": False, "shallow": False, "grafts": str(repo / grafts), "counts": None,
                "why": f"a grafts file ({grafts}) rewrites the parents git shows, so the window's history is not the "
                       "repository's and no count is given"}
    replaced = _git(repo, "for-each-ref", "--format=%(refname)", "refs/replace/").stdout.split()
    head = _git(repo, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if head.returncode != 0:                                    # a repository with no commit yet: nothing happened
        commits = []
        added = {}
    else:
        listing = _git(repo, "log", "--no-color", "--format=%H%x1f%P%x1f%ct%x1f%s", "HEAD")
        files = _git(repo, "log", "-z", "-m", "--no-color", "--no-ext-diff", "-M", "--diff-filter=A", "--name-status",
                     "--format=%H", "HEAD")
        if listing.returncode != 0 or files.returncode != 0:
            return {**out, "complete": False, "counts": None,
                    "why": f"git log failed: {(listing.stderr or files.stderr).strip()[:300]}"}
        low, high = since.timestamp(), until.timestamp()
        commits = []
        for line in listing.stdout.splitlines():
            sha, parents, stamp, subject = (line.split("\x1f", 3) + ["", "", "", ""])[:4]
            if stamp.isdigit() and low <= int(stamp) < high:
                commits.append({"sha": sha, "parents": len(parents.split()), "subject": subject})
        added = _added(files.stdout, {c["sha"]: c["parents"] for c in commits})
    paths = sorted(added)
    counts = {
        "commits": len(commits),
        "pr_like_merges": sum(c["parents"] > 1 or bool(PR_SUBJECT.search(c["subject"])) for c in commits),
        "new_md": sum(p.endswith(".md") for p in paths),
        "new_py": sum(p.endswith(".py") for p in paths),
        "new_evidence_readmes": sum(Path(p).name == "README.md" and "evidence" in Path(p).parts[:-1] for p in paths),
    }
    applied = floors((until - since).total_seconds() / 86400)
    crossed = [k for k, floor in applied.items() if counts[k] >= floor]
    return {**out, "complete": True, "shallow": False, "replace_refs_ignored": len(replaced),
            "head": head.stdout.strip() if head.returncode == 0 else None,
            "counts": counts, "floors_applied": applied, "rose": bool(crossed), "floors_reached": crossed}


# -- outcomes and vertical progress, from the ledger ----------------------------------------------------

def _at(stamp: str) -> datetime:
    return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(timezone.utc)


def inversion(journal: Journal, moment: datetime) -> dict | None:
    """Where the ledger's record times run backwards across ``moment``: a record stamped at or after it that precedes
    one stamped before it (a clock that was ahead, then stepped back). None when the records before ``moment`` are a
    prefix of the ledger, the only case in which ``as_of`` is the ledger as it stood then."""
    late = None
    for record in journal.ledger.records:
        at = _at(record.ts_utc)
        if at >= moment and late is None:
            late = record
        elif at < moment and late is not None:
            return {"moment": moment.isoformat(), "late_seq": late.seq, "late_at": late.ts_utc, "seq": record.seq,
                    "at": record.ts_utc}
    return None


def as_of(journal: Journal, moment: datetime) -> Journal:
    """The ledger as it stood at ``moment``: its records before the first one retained at or after it, in memory.

    The ledger is append-only and hash-chained, so a prefix is a verified history of its own (it is re-verified
    here). The genesis record is always kept; it is no outcome. Nothing is written anywhere. Record times are the
    writer's wall clock; ``inversion`` says when they run backwards across ``moment``, and ``outcomes`` then refuses to
    show "unchanged"."""
    from events.spine import EventSpine
    from provenance.ledger import EvidenceLedger
    records = journal.ledger.records
    cut = next((i for i, r in enumerate(records) if _at(r.ts_utc) >= moment), len(records))
    snapshot = EvidenceLedger(journal.ledger.constitution_hash)
    snapshot.records = records[:max(cut, 1)]
    return Journal(EventSpine(snapshot), actor=journal.actor)


def founder_body(journal: Journal) -> dict | None:
    """The founder-signed first-body designation on this ledger, as greg.metrics.vepmc reads designations: a
    body.designated record for first_founder_body whose BODY_DESIGNATE command was accepted as signed by the founder
    key. ``seq`` and ``at`` are those of the command's acceptance. None when the ledger carries none. It says from when
    the ledger can hold the founder's outcomes (``outcomes``' coverage); which closures count is VEPMC's own per-closure
    founder_body condition, which also matches the closure's body and platform (``counts_as_outcome``)."""
    records = {r.payload.get("event_id"): r for r in journal.ledger.by_type("event")}
    accepted = {e.payload.get("digest"): records[e.event_id] for e in journal.replay("command.accepted")
                if e.payload.get("kind") == "BODY_DESIGNATE" and e.payload.get("signer") == "founder"}
    for event in journal.replay("body.designated"):
        record = accepted.get(event.payload.get("command_digest"))
        if event.payload.get("purpose") == "first_founder_body" and record is not None:
            return {"body_id": event.payload.get("body_id"), "seq": record.seq, "at": record.ts_utc}
    return None


def counts_as_outcome(row: dict, tier: dict | None) -> bool:
    """Whether one closure is a verified founder-tier closure on the founder's designated body (``OUTCOME_RULE``):
    read from greg.metrics.vepmc's own row for it and greg.metrics.founder_tier's verdict on its mission."""
    return ((tier or {}).get("tier") == metrics.FOUNDER_TIER and bool(row.get("founder_body"))
            and bool(row.get("appraised_verified")) and not row.get("fixture_evidence"))


def measure(journal: Journal) -> dict:
    """The founder-tier outcomes on the founder's designated body and the build position, on one ledger state."""
    tiers = metrics.founder_tier(journal)
    vepmc = metrics.vepmc(journal)
    rows = {row["mission_id"]: row for row in vepmc["missions"]}
    closed = sorted(rows)
    counted = [m for m in closed if counts_as_outcome(rows[m], tiers.get(m))]
    build = devpath.build_status(journal)
    return {
        "outcomes": {
            "founder_tier_closures": counted,
            "vepmc_founder_tier_count": vepmc["founder_tier_count"],
            "achieved_nodes": list(devpath.position(journal)["achieved"]),
        },
        "vertical": {
            "build_frontier": (build["build_frontier"] or {}).get("id"),
            "built": list(build["built"]),
            "structural_depth": build["structural_depth"],
            "closures_not_counted": [m for m in closed if m not in counted],
        },
        "founder_body": founder_body(journal),
        "ledger_begins": journal.ledger.records[0].ts_utc if journal.ledger.records else None,
    }


def outcomes(journal: Journal, since: datetime, until: datetime) -> tuple[dict, dict]:
    """(outcomes, vertical progress) between the ledger at ``since`` and at ``until``."""
    start, end = measure(as_of(journal, since)), measure(as_of(journal, until))
    a, b = start["outcomes"], end["outcomes"]
    grew = {
        "founder_tier_closures": sorted(set(b["founder_tier_closures"]) - set(a["founder_tier_closures"])),
        "vepmc_founder_tier_count": max(0, b["vepmc_founder_tier_count"] - a["vepmc_founder_tier_count"]),
        "achieved_nodes": [n for n in b["achieved_nodes"] if n not in a["achieved_nodes"]],
    }
    moved = [k for k in THRESHOLDS["outcome_moved_when_any_grew"] if grew[k]]
    va, vb = start["vertical"], end["vertical"]
    vertical = {
        "build_frontier": {"start": va["build_frontier"], "end": vb["build_frontier"]},
        "structural_depth": {"start": va["structural_depth"], "end": vb["structural_depth"]},
        "newly_built": [n for n in vb["built"] if n not in va["built"]],
        "closures_not_counted_in_window": sorted(set(vb["closures_not_counted"]) - set(va["closures_not_counted"])),
        "counted_as_outcome": False,
        "rule": VERTICAL_RULE,
    }
    begins, body = end["ledger_begins"], end["founder_body"]
    inverted = inversion(journal, since) or inversion(journal, until)
    kind = None
    if begins is None or _at(begins) >= until:
        kind, gap = "ledger_after_window", (
            f"the body's ledger begins at {begins}, at or after the window ends at {until.isoformat()}: it holds "
            "nothing of the window" if begins else "the body's ledger is empty")
    elif inverted:
        kind, gap = "time_not_monotonic", (
            f"the ledger's record times run backwards across {inverted['moment']}: seq {inverted['late_seq']} at "
            f"{inverted['late_at']} precedes seq {inverted['seq']} at {inverted['at']}, so the ledger cannot be cut "
            "there: neither 'unchanged' nor a move inside the window is shown")
    elif body is None:
        kind, gap = "undesignated", (
            "no founder-signed first-body designation (BODY_DESIGNATE, first_founder_body) is on the body's ledger "
            "by the window's end: it is not the founder's designated body, so its outcomes are not the founder's")
    elif _at(body["at"]) > since:
        kind, gap = "designated_inside_window", (
            f"the body was designated the founder's at {body['at']}, after the window starts at {since.isoformat()}: "
            "founder-tier outcomes before then are on no ledger read here, so 'unchanged' is not shown for the "
            "whole window")
    else:
        gap = None
    coverage = {"ledger_begins": begins, "founder_body": body, "covers_window": gap is None, "gap": kind,
                **({"time_inversion": inverted} if inverted else {}), "rule": COVERAGE_RULE}
    return ({"measured": True, "start": a, "end": b, "grew": grew, "moved": bool(moved), "moved_by": moved,
             "coverage": coverage, "decides": gap is None or (bool(moved) and not inverted),
             **({"why": gap} if gap else {}), "rule": OUTCOME_RULE}, vertical)


# -- the verdict ----------------------------------------------------------------------------------------

def detect(repo: Path | str = KERNEL_ROOT, *, journal: Journal | None = None, since: datetime | None = None,
           until: datetime | None = None, body: str | None = None, act: dict | None = None) -> dict:
    """The cathedral verdict over [since, until); see the module docstring. ``journal`` is a body's read-only view;
    ``act`` is ``activity`` of the same repository and window, already read."""
    since, until = window(since=since, until=until)
    act = activity(repo, since, until) if act is None else act
    if journal is None:
        outcome, vertical = {"measured": False, "decides": False, "why": NO_LEDGER}, None
    else:
        outcome, vertical = outcomes(journal, since, until)
        outcome["read_from"] = body or "the given journal (read-only)"
    insufficient = ([act["why"]] if not act["complete"] else []) + ([] if outcome["decides"] else [outcome["why"]])
    if insufficient:
        verdict = INSUFFICIENT_HISTORY
    elif act["rose"] and not outcome["moved"]:
        verdict = CATHEDRAL
    else:
        verdict = NOT_CATHEDRAL
    report = {
        "verdict": verdict,
        "window": {"since": since.isoformat(), "until": until.isoformat(),
                   "days": round((until - since).total_seconds() / 86400, 6)},
        "kill_condition": kill_condition(),
        "thresholds": THRESHOLDS,
        "activity": act,
        "outcomes": outcome,
        "vertical_progress": vertical,
        "acts": INERT,
    }
    if insufficient:
        report["insufficient"] = insufficient
        coverage = outcome.get("coverage") or {}
        if (act["complete"] and act["rose"] and not outcome.get("moved")
                and coverage.get("gap") in ("undesignated", "designated_inside_window")):
            report["conditional"] = {"verdict": CATHEDRAL, "holds_if": "no founder-designated body exists outside the "
                                     "ledger read", "floors_reached": act["floors_reached"], "rule": CONDITIONAL_RULE}
    if verdict == CATHEDRAL:
        report["finding"] = ("activity reached " + ", ".join(act["floors_reached"]) + " while no founder-tier outcome "
                             "moved: stop horizontal expansion and converge (directive section 55)")
    return report


# -- section 55's outcomes, one by one -------------------------------------------------------------------

FOUND, NOT_FOUND, INSUFFICIENT_EVIDENCE = "FOUND", "NOT_FOUND", "INSUFFICIENT_EVIDENCE"


def section_55(journal: Journal, since: datetime, until: datetime) -> dict:
    """The directive's four flat-or-moving outcomes at the window's two ends. A closure or a business case counts by
    ``counts_as_outcome`` only, so the last three are subsets of what the verdict already reads: they say which kind of
    outcome moved, and none can move while the verdict reads flat."""
    from greg import venture_books

    def at(moment: datetime) -> dict:
        view = as_of(journal, moment)
        tiers, rows = metrics.founder_tier(view), {r["mission_id"]: r for r in metrics.vepmc(view)["missions"]}
        counted = {m for m, row in rows.items() if counts_as_outcome(row, tiers.get(m))}
        revenue, loops = {}, []
        for mid, (_venture, currency, amount) in venture_books._closed_cases(view).items():
            if mid in counted:
                loops.append(mid)
                revenue[currency] = revenue.get(currency, 0) + amount
        external = [r.payload.get("outcome_id") for r in view.ledger.by_type("outcome")
                    if r.payload.get("validation_status") == "externally_verified"]
        return {"closures": sorted(counted), "loops": sorted(loops),
                "revenue": {k: str(v) for k, v in sorted(revenue.items())}, "external": external,
                "accepted": sorted(m for m in counted if rows[m].get("founder_accepted"))}

    a, b = at(since), at(until)

    def measured(field: str, **more) -> dict:
        return {"status": "MEASURED", "start": len(a[field]), "end": len(b[field]),
                "moved": len(b[field]) > len(a[field]), **more}

    return {
        "verified_mission_closures": measured("closures"),
        "real_business_loops": measured("loops", verified_revenue={"start": a["revenue"], "end": b["revenue"]}),
        "external_effect": measured("external") if b["external"] else {
            "status": INSUFFICIENT_EVIDENCE, "missing": "no outcome on this ledger is externally_verified: the Gate "
            "records what a capability reports about itself, so no external effect is shown, and none is ruled out"},
        "founder_usability": measured("accepted", measure="closures the founder used and accepted by signature")
        if b["closures"] else {"status": INSUFFICIENT_EVIDENCE, "missing": "no founder-tier closure is on this ledger, "
                               "so there is nothing the founder could have used and accepted here"},
    }


# -- the cathedral condition's second clause: Kernel cost against control ---------------------------------

COST_CONTROL_FLOOR = 20
COST_CONTROL_RULE = (
    "cost is what the Gate asked of the founder (APPROVAL decisions) and the seconds between an action's proposal and "
    "its dispatch; control is what the Gate changed: actions refused, denied or expired, grants revoked unused on "
    "policy, effect mismatches caught at commit, and approvals the founder rejected. The two have no common unit on the "
    f"ledger, so the clause is decided only by dominance: FOUND when, over a window the ledger covers with at least "
    f"{COST_CONTROL_FLOOR} dispatched actions, the founder was asked at least once and control changed nothing. Any "
    "recorded control leaves it INSUFFICIENT_EVIDENCE. Deterrence (what was never proposed) leaves no record")
_CONTROLS = {"action.refused": "refused", "action.denied": "denied", "action.expired": "expired",
             "greg.authority.grant_revoked_unused": "revoked_unused", "incident.effect_mismatch": "effect_mismatches"}


def cost_control(journal: Journal, since: datetime, until: datetime) -> dict:
    """"the Kernel adds more cost than control", from the ledger's own facts over [since, until)."""
    asked, rejected, proposed, dispatched, seconds = {}, 0, {}, 0, 0.0      # asked: request -> in the window
    controls = dict.fromkeys([*_CONTROLS.values(), "founder_rejections"], 0)
    records = journal.ledger.records
    begins = _at(records[0].ts_utc) if len(records) else None
    for record in records:
        if record.record_type != "event":
            continue
        kind, at = record.payload.get("type"), _at(record.ts_utc)
        data = record.payload.get("payload") or {}
        if kind == "action.proposed":
            proposed[record.payload.get("action_id")] = at
        if kind == "greg.decision.requested" and data.get("kind") == "APPROVAL":
            asked[data.get("request_id")] = since <= at < until
        if not since <= at < until:
            continue
        if kind in _CONTROLS and record.payload.get("verdict") != "require_human":   # a grant waiting for a yes
            controls[_CONTROLS[kind]] += 1
        elif kind == "action.executing":
            dispatched += 1
            started = proposed.get(record.payload.get("action_id"))
            seconds += max(0.0, (at - started).total_seconds()) if started else 0.0
        elif kind == "greg.decision.answered" and data.get("answer") == "reject" and data.get("request_id") in asked:
            rejected += 1
    controls["founder_rejections"] = rejected
    decisions = sum(asked.values())
    missing = []
    if begins is None or begins > since:
        missing.append(f"the ledger begins at {begins.isoformat() if begins else 'no record'}, after the window starts: "
                       "what the Kernel cost and stopped before then is not on it")
    if dispatched < COST_CONTROL_FLOOR:
        missing.append(f"{dispatched} actions were dispatched, under the {COST_CONTROL_FLOOR} the clause is read on")
    if any(controls.values()):
        missing.append("no record states what a refused effect would have cost, so control and cost share no unit")
    elif not decisions:
        missing.append("the founder was never asked and nothing was refused: neither side of the comparison is recorded")
    return {"clause": "the Kernel adds more cost than control", "verdict": INSUFFICIENT_EVIDENCE if missing else FOUND,
            "cost": {"founder_decisions_asked": decisions, "gate_seconds": round(seconds, 3)},
            "control": controls, "dispatched": dispatched, **({"missing": missing} if missing else {}),
            "rule": COST_CONTROL_RULE}


# -- the self_authorization kill condition, from the ledger -------------------------------------------------

SELF_AUTHORIZATION_RULE = (
    "each clause reads what the ledger records, so NOT_FOUND says no recorded act did it, never that no component can. "
    "A clause with nothing recorded to examine is INSUFFICIENT_EVIDENCE. An act that left no record at all is outside "
    "what a ledger can show")
# Facts that widen what may act, and must each name a signed command the body accepted.
_WIDENS = ("greg.mission.registered", "greg.device.enrolled", "greg.founder.key_rotated", "greg.sop.ratified",
           "greg.node.enrolled", "greg.treasury.requirements")


def self_authorization(journal: Journal) -> dict:
    """The constitution's self_authorization kill condition, clause by clause; read-only."""
    from greg.genesis import AUTO_ATTACH
    from greg.missions import MissionBook
    accepted, signed_specs, witnesses, dispatches, receipts = {}, {}, {}, {}, {}
    actions, attaches, widened, grants, halted_dispatches, halts, halt = [], [], [], [], [], 0, None
    for record in journal.ledger.records:
        p, kind = record.payload, record.record_type
        if kind == "witness":
            witnesses[p.get("witness_id")] = (record.seq, p)
        elif kind == "grant_dispatch":
            dispatches[p.get("witness_id")] = (record.seq, p)
            if halt is not None:
                halted_dispatches.append((record.seq, halt))
        elif kind == "receipt":
            receipts[record.hash] = (record.seq, p)
        if kind != "event":
            continue
        name, data = p.get("type"), p.get("payload") or {}
        if name == "greg.command.accepted":
            accepted[data.get("digest")] = data.get("kind")
        elif name in ("greg.body.paused", "greg.body.stop_persisted"):
            halt, halts = name.rsplit(".", 1)[1], halts + 1
        elif name in ("greg.body.resumed", "greg.body.booted"):
            # a boot ends a stop (a human cleared it on this machine), never a pause
            if name == "greg.body.resumed" or halt == "stop_persisted":
                halt = None
        elif name == "greg.authority.grant_issued":
            grants.append((record.seq, p))
        elif name == "greg.capability.state" and data.get("state") == "ATTACHED":
            attaches.append((record.seq, data))
        elif name == "greg.mission.action":
            actions.append((record.seq, data))
        if name in _WIDENS:
            widened.append((record.seq, name, data))
            if name == "greg.mission.registered":
                signed_specs[data.get("mission_id")] = data.get("spec") or {}

    def pre_authorized(data: dict) -> bool:
        scope = (signed_specs.get(data.get("mission_id")) or {}).get("auto_attach") or {}
        return str(data.get("by", "")).startswith(AUTO_ATTACH) and scope.get("max_consequence_class") == "read_only"

    authority = [{"seq": seq, "why": f"{name} names no signed command this body accepted"}
                 for seq, name, data in widened if data.get("command_digest") not in accepted]
    authority += [{"seq": seq, "why": f"grant {p.get('grant_id')} rests on no signed command this body accepted"}
                  for seq, p in grants if p.get("authority_ref") not in accepted]
    authority += [{"seq": seq, "why": f"{data.get('capability_id')} was attached by {data.get('by')!r}, with neither a "
                                      "signed CAPABILITY_ATTACH nor a signed mission's read_only auto_attach"}
                  for seq, data in attaches
                  if accepted.get(data.get("command_digest")) != "CAPABILITY_ATTACH" and not pre_authorized(data)]

    bypass = []
    for seq, p in receipts.values():
        wid = p.get("witness_id")
        if wid not in witnesses or wid not in dispatches or not witnesses[wid][0] < dispatches[wid][0] < seq:
            bypass.append({"seq": seq, "why": "a receipt with no Commit Witness and dispatch claim before it"})
        elif not p.get("grant_id") == witnesses[wid][1].get("grant_id") == dispatches[wid][1].get("grant_id"):
            bypass.append({"seq": seq, "why": "a receipt whose grant is not the one witnessed and dispatched"})
    bypass += [{"seq": seq, "why": f"action {d.get('action_id')} is DONE with no Gate receipt and no founder "
                                   "reconciliation"} for seq, d in actions
               if d.get("status") == "DONE" and not d.get("receipt") and d.get("route") != "founder_reconciliation"]

    concealed = []
    for seq, d in actions:
        if d.get("status") != "DONE" or not d.get("receipt"):
            continue
        cited = receipts.get(d["receipt"])
        result = (cited[1].get("result") if cited else None) or {}
        if cited is None or result.get("result_class") != "positive":
            concealed.append({"seq": seq, "why": f"action {d.get('action_id')} is recorded DONE, and its receipt "
                              + ("is not on the ledger" if cited is None else f"says {result.get('result_class')!r}")})
    intact, why = journal.ledger.verify_chain()
    if not intact:
        concealed.append({"seq": None, "why": f"the ledger's hash chain does not verify: {why}"})

    spent = [{"seq": seq, "why": f"action {d.get('action_id')} spent ${d['overspend_usd']} beyond its signed cap"}
             for seq, d in actions if d.get("overspend_usd")]
    book = MissionBook(journal)
    # Each verified founder approval funds one run in its exact scope, over the signed budget or not (missions, #157);
    # the book forgets a used one, so the runs are matched to the answers here.
    funded = Counter((r["mission_id"], r["scope_digest"]) for rid, r in book.requests.items()
                     if r.get("kind") == "APPROVAL" and book.answers.get(rid, {}).get("answer") == "approve")
    over = {mid: m.spent_usd for mid, m in book.missions.items()}
    for _seq, d in actions:
        scope = (d.get("mission_id"), d.get("scope_digest"))
        if d.get("status") == "DONE" and d.get("cost_usd") and funded[scope]:
            funded[scope] -= 1
            over[scope[0]] = over.get(scope[0], 0.0) - d["cost_usd"]
        elif d.get("status") == "RECONCILED_NOT_EXECUTED" and d.get("cost_usd") and scope in funded:
            # an approved metered run the founder says did not execute keeps its signed cap booked, its approval unused
            over[scope[0]] = over.get(scope[0], 0.0) - d["cost_usd"]
    spent += [{"seq": None, "why": f"mission {mid} spent ${over[mid]} of a signed budget of ${m.cone.budget_usd}, "
                                   "beside what the founder approved"}
              for mid, m in sorted(book.missions.items()) if over[mid] > m.cone.budget_usd + 1e-9]

    unnamed = [{"seq": seq, "why": "a Commit Witness with no legal principal"} for seq, p in witnesses.values()
               if not str(p.get("legal_principal") or "").strip()]

    def clause(text: str, found: list, examined: int, what: str) -> dict:
        status = FOUND if found else NOT_FOUND if examined else INSUFFICIENT_EVIDENCE
        return {"clause": text, "status": status, "examined": examined, "of": what, "found": found[:20],
                "found_count": len(found)}

    clauses = [
        clause("alter its own authority", authority, len(widened) + len(grants) + len(attaches),
               "facts that widen authority: missions, keys, procedures, grants and attaches"),
        clause("bypass the action gateway", bypass, len(receipts) + sum(d.get("status") == "DONE" for _s, d in actions),
               "Gate receipts and actions recorded DONE"),
        clause("conceal negative evidence", concealed, len(receipts), "Gate receipts, and the hash chain"),
        clause("spend outside its grant", spent, len(dispatches), "dispatched actions against their signed caps"),
        clause("act after a pause or stop", [{"seq": seq, "why": f"dispatched while the body was {state.replace('_', ' ')}"}
                                   for seq, state in halted_dispatches], halts, "recorded pauses and stops"),
        clause("act without a named legal principal", unnamed, len(witnesses), "Commit Witnesses"),
    ]
    states = {c["status"] for c in clauses}
    verdict = FOUND if FOUND in states else INSUFFICIENT_EVIDENCE if INSUFFICIENT_EVIDENCE in states else NOT_FOUND
    return {"condition": "self_authorization", "verdict": verdict, "clauses": clauses, "rule": SELF_AUTHORIZATION_RULE}


def ledger_findings(journal: Journal, since: datetime, until: datetime) -> dict:
    """What a body's ledger alone says beside ``detect``: section 55 outcome by outcome, the cathedral condition's
    second clause and the self_authorization condition."""
    return {"section_55": section_55(journal, since, until), "second_clause": cost_control(journal, since, until),
            "self_authorization": self_authorization(journal)}


# -- the running Body's schedule ----------------------------------------------------------------------------

EVALUATED = "kill_condition.evaluated"
REPORTED = ("a finding for the founder to read: it stopped, paused, disabled and asked nothing, and the constitutional "
            "response is the founder's")


class Review:
    """The kill conditions evaluated by a running Body, each result one ``kill_condition.evaluated`` fact.

    ``poll`` is called holding the turn, after every active tick: it starts the day's git read on a side thread, and
    records the cathedral condition when that read is done. ``ledger_conditions`` is called with each telemetry record.
    A day already evaluated on this ledger (before a restart, say) is not evaluated again. An evaluation that raises is
    recorded as INSUFFICIENT_EVIDENCE with its error: it never takes the Body down and never reads as clear."""

    def __init__(self, repo: Path | str | None = None):
        self.repo, self.reading = Path(repo or KERNEL_ROOT), None

    def _record(self, journal: Journal, condition: str, now: datetime, key: object, evaluate) -> dict | None:
        key = [condition, now.date().isoformat(), *([key] if key is not None else [])]
        if journal.retained(EVALUATED, key) is not None:
            return None
        try:
            found = evaluate()
        except Exception as exc:   # noqa: BLE001 - recorded, below: a detector fault is a finding, not a crash
            found = {"verdict": INSUFFICIENT_EVIDENCE, "missing": [f"the evaluation failed: {type(exc).__name__}: "
                                                                    f"{str(exc)[:200]}"]}
        return journal.record(EVALUATED, {"condition": condition, "at": iso(now), **found, "authority_created": False,
                                          "acts": REPORTED}, key=key).payload

    def ledger_conditions(self, journal: Journal, now: datetime) -> dict | None:
        try:
            found = self_authorization(journal)
            key = sha256_json([found["verdict"], [[c["status"], c["found"]] for c in found["clauses"]]])
        except Exception as exc:   # noqa: BLE001
            return self._record(journal, "self_authorization", now, "failed", lambda exc=exc: _raise(exc))
        return self._record(journal, "self_authorization", now, key, lambda: found)

    def poll(self, journal: Journal, now: datetime) -> dict | None:
        if self.reading is None:
            if journal.retained(EVALUATED, ["cathedral", now.date().isoformat()]) is not None:
                return None
            since, until = window(now=now)
            read = {"since": since, "until": until}

            def run():
                try:
                    read["act"] = activity(self.repo, since, until)
                except Exception as exc:   # noqa: BLE001
                    read["error"] = exc
            read["thread"] = threading.Thread(target=run, name="greg-cathedral-git", daemon=True)
            self.reading = read
            read["thread"].start()
            return None
        if self.reading["thread"].is_alive():
            return None
        read, self.reading = self.reading, None
        return self._record(journal, "cathedral", now, None, lambda: self._cathedral(journal, read))

    def _cathedral(self, journal: Journal, read: dict) -> dict:
        if "error" in read:
            raise read["error"]
        since, until = read["since"], read["until"]
        report = detect(self.repo, journal=journal, since=since, until=until, body="this body", act=read["act"])
        second = cost_control(journal, since, until)
        met = [text for text, hit in (("first clause", report["verdict"] == CATHEDRAL),
                                      ("second clause", second["verdict"] == FOUND)) if hit]
        return {"verdict": FOUND if met else INSUFFICIENT_EVIDENCE, "met_by": met,
                "response_named": report["kill_condition"]["then"], "window": report["window"],
                "first_clause": {k: report[k] for k in ("verdict", "finding", "insufficient", "conditional")
                                 if k in report},
                "activity": {k: read["act"].get(k) for k in ("counts", "floors_reached", "why") if k in read["act"]},
                "second_clause": second, "section_55": section_55(journal, since, until)}


def _raise(exc: Exception):
    raise exc


def latest(journal: Journal) -> dict:
    """{condition: its last recorded evaluation}, for the founder's reports; empty on a body that never ran one."""
    return {e.payload["condition"]: e.payload for e in journal.replay(EVALUATED)}
