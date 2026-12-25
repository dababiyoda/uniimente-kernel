"""One graded dry-run cycle: real organs on new signals, readable briefs on the Grading Desk (WO-0013).

    python -m greg.cycle run --home H --railscout R --wmi W --daleobanks D --daleobanks-python PY --signals DIR
    python -m greg.cycle learn --home H

``run`` works only on a marked throwaway rehearsal body, which it creates at H. For each new signal it signs two
missions with that body's REHEARSAL key: RailScout and WealthMachine assess the signal (``venture.assess``), then the
exact brief texts are written to the workspace and DALEOBANKS checks each one (``daleobanks.verify``). There are two
missions because a founder signature covers literal text, and the text exists only once the assessment does.
Briefs of ACHIEVED and VERIFIED missions go to the desk, and a separate critic's guess is recorded before any grade.

No mission here holds a publish action, a budget or a contact. On any other body the command signs and writes
nothing: it prints the next mission for the founder to read and sign. Guide: docs/GRADED_CYCLE.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

from greg import brief_forms, grading
from greg.journal import iso
from greg.ventures import _git_head

PRODUCER = "cycle brief writer"
_ASSESSED = re.compile(r"assessment receipt (\S+) waits")        # the one this brief was signed from
CRITIC = "reading rule critic"
ORGAN = "venture-brief"
BRIEF_EVENT = "cycle.brief"            # which form an item used; the desk item itself does not say
LEARNED_EVENT = "cycle.learned"
MAX_TICKS = 12
TRY = re.compile(r"-try(\d+)\Z")
MAX_TRIES = 3                          # of one mission, when a crash cut it off
SETUP_KEY = "founder-key-not-moved-yet.pem"
# DALEOBANKS's own platform settings (its config.py and .env.example)
CREDENTIALS = re.compile(r"(X|TWITTER|LINKEDIN|MASTODON|TWILIO|BLUESKY)_\w*(KEY|SECRET|TOKEN|SID|PASSWORD)")
_ROLE = re.compile(r"brief form (\w+), role (current|challenger), phase (fit|later|single)\Z")
_IMPORTS = {"railscout": "import railscout.appraise", "wmi": "import src.services.opportunity_intake",
            "daleobanks": "import services.ethics_guard, services.critic, services.prompt_firewall"}


class CycleRefused(RuntimeError):
    """The cycle will not start, or will not go on; the message says why in plain words."""


class CycleStopped(CycleRefused):
    """STOP arrived."""


# -- before any organ starts ------------------------------------------------------------------

def refuse_if_armed(daleobanks: Path | None = None, env=None) -> None:
    """LIVE or any platform credential, in the environment or in a .env file DALEOBANKS would load, ends it here."""
    settings = [("the environment", k, v) for k, v in (os.environ if env is None else env).items()]
    if daleobanks is not None:
        for folder in (daleobanks, *daleobanks.parents):       # python-dotenv searches upwards from config.py
            if (folder / ".env").is_file():
                for line in (folder / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
                    name, _, value = line.strip().removeprefix("export ").partition("=")
                    settings.append((str(folder / ".env"), name.strip(), value.strip().strip("'\"")))
    for where, name, value in settings:
        live = name == "LIVE" and value.strip().lower() not in ("", "0", "false", "no", "off")
        if live or (CREDENTIALS.fullmatch(name) and value.strip()):
            raise CycleRefused(f"{name} is set in {where}. This is a dry run and will not start beside live settings; "
                               "unset it and try again.")


def preflight(organs: dict, python: Path, *, start: bool = True) -> dict:
    """Each checkout's commit, entry file and imports, so a missing package is named here and not mid-mission.
    ``start=False`` starts no interpreter: the imports are not tried."""
    entry = {"railscout": "railscout/appraise.py", "wmi": "src/services/opportunity_intake.py",
             "daleobanks": "services/ledger.py"}
    commits = {}
    for name, root in organs.items():
        if not (root / entry[name]).is_file():
            raise CycleRefused(f"{root} is not a {name} checkout: it has no {entry[name]}")
        commits[name] = _git_head(root)
        if commits[name] is None:
            raise CycleRefused(f"{root} has no git commit, so the briefs could not say which code made them")
        if not start:
            continue
        interpreter = python if name == "daleobanks" else Path(sys.executable)
        try:
            tried = subprocess.run([str(interpreter), "-c", _IMPORTS[name]], cwd=root, capture_output=True, text=True,
                                   timeout=120, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent",
                                                     "PYTHONPATH": str(root), "PYTHONDONTWRITEBYTECODE": "1"})
        except OSError as exc:
            raise CycleRefused(f"{name} cannot run with {interpreter}: {exc}") from None
        if tried.returncode:
            raise CycleRefused(f"{name} does not import with {interpreter}: "
                               f"{(tried.stderr.strip().splitlines() or ['no message'])[-1]}")
    return commits


def read_signals(folder: Path) -> list[dict]:
    """Every signal folder (one with a manifest.json) under ``folder``. A private one refuses the whole run: its text
    would be copied into a ledger nothing can be removed from."""
    found, seen = [], set()
    for manifest in sorted({*folder.glob("manifest.json"), *folder.glob("*/manifest.json")}):
        raw = manifest.read_bytes()
        try:
            sources = json.loads(raw)["sources"]
            private = any(re.search(r"private|confidential", str(s.get("rights", "")), re.I) for s in sources)
            synthetic = any(str(s.get("origin", "")).upper().startswith("SYNTHETIC") for s in sources)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise CycleRefused(f"{manifest} is not a RailScout signal ({type(exc).__name__}: {exc})") from None
        if private or (manifest.parent / "PRIVATE").exists():
            raise CycleRefused(f"{manifest.parent} is marked private; its text would stay in the ledger for good")
        digest = hashlib.sha256(raw).hexdigest()
        if digest not in seen:
            seen.add(digest)
            found.append({"name": manifest.parent.name, "manifest": manifest.resolve(), "digest": digest,
                          "synthetic": synthetic, "brief_id": f"m:brief-{digest[:12]}"})
    if not found:
        raise CycleRefused(f"no signals in {folder}: each needs its own folder with a manifest.json")
    return found


# -- the two missions --------------------------------------------------------------------------

def assessment_mission(signal: dict, organs: dict, *, rehearsal: bool) -> dict:
    from greg.templates import venture_assessment
    spec = venture_assessment(railscout_root=str(organs["railscout"]), wmi_root=str(organs["wmi"]),
                              manifest=str(signal["manifest"]), source_root=str(signal["manifest"].parent),
                              preauthorize_delivery=rehearsal)
    return _labelled(spec, rehearsal)


def brief_mission(signal: dict, output: dict, receipt: str, plan: dict, current: str, organs: dict, python: Path,
                  *, rehearsal: bool) -> dict:
    """Write each brief and have DALEOBANKS check it. The form is a literal in what is signed; there is no publish
    action to ask for. Slots a and b are in an order the reader cannot infer the forms from."""
    from greg.templates import _horizon
    forms = [(current, "current")] + ([(plan["challenger"], "challenger")] if plan["challenger"] else [])
    if int(hashlib.sha256((receipt + signal["digest"]).encode()).hexdigest(), 16) % 2:
        forms.reverse()
    checks, strategies, targets = [], [], []
    for slot, (form, role) in zip("ab", forms):
        path = f"brief-{slot}.txt"
        targets.append(f"workspace:{path}")
        checks.append({"check_id": f"brief_{slot}_verified", "description": "DALEOBANKS checked this brief: "
                       "no unsupported figure, no prompt injection risk, within length (style findings are only shown)",
                       "sensor": {"capability": "daleobanks.verify", "target": "daleobanks:verify",
                                  "params": {"daleobanks_root": str(organs["daleobanks"]), "python": str(python),
                                             "draft": path, "source": str(signal["manifest"]),
                                             "max_chars": brief_forms.MAX_CHARS}},
                       "predicate": {"op": "equals", "field": "internal_verdict", "value": "VERIFIED"}})
        strategies.append({"action_id": f"write-{slot}", "capability": "fs.write", "target": f"workspace:{path}",
                           "params": {"relative_path": path, "content": brief_forms.render(
                               form, output, synthetic=signal["synthetic"])},
                           "advances": [f"brief_{slot}_verified"],
                           "rationale": f"brief form {form}, role {role}, phase {plan['phase']}"})
    return _labelled({
        "mission_id": signal["brief_id"],
        "founder_expression": f"Write this signal's brief in the form {current}"
                              + (f", and one in the form {plan['challenger']} to compare" if plan["challenger"] else "")
                              + ". Do not send it anywhere.",
        "intended_effect": f"a readable brief of assessment receipt {receipt} waits for Alfonso's grade",
        "beneficiaries": ["Alfonso"],
        "unacceptable_outcomes": ["contacting anyone", "spending", "publishing", "a brief that hides an evidence gap"],
        "priority": 60, "closure": {"kind": "bounded"}, "success_checks": checks, "strategies": strategies,
        "light_cone": {"capabilities": ["daleobanks.verify"] + (["fs.write"] if rehearsal else []),
                       "targets": targets + ["daleobanks:*"], "max_consequence_class": "internal_write",
                       "budget_usd": 0, "horizon": _horizon(2)},
    }, rehearsal)


def _labelled(spec: dict, rehearsal: bool) -> dict:
    from greg.rehearsal import LABEL
    return {**spec, "founder_expression": f"{LABEL} {spec['founder_expression']}"} if rehearsal else spec


# -- reading the ledger ------------------------------------------------------------------------

def _registered(journal) -> dict:
    return {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}


def _latest(known: dict, mission_id: str):
    """The last signed try of a mission: itself, or the one that replaced a try a crash cut off."""
    tries = [mission_id] + [f"{mission_id}-try{n}" for n in range(2, MAX_TRIES + 1)]
    return next((known[t] for t in reversed(tries) if t in known), None)


def _done(journal, mission_id: str, action_id: str):
    return next((e for e in reversed(journal.replay("mission.action")) if e.payload.get("mission_id") == mission_id
                 and e.payload.get("action_id") == action_id and e.payload.get("status") == "DONE"
                 and e.payload.get("receipt")), None)


def _output(journal, action, artifacts: Path) -> dict:
    """The whole receipted output of one action, never a shortened one."""
    from greg.missions import artifact_output
    result = journal.ledger.find(action.payload["receipt"]).payload["result"]
    whole = artifact_output(result, artifacts, source=action.payload["action_id"])
    return result["output"] if whole is None else whole


def check_findings(journal, spec: dict, artifacts: Path) -> list[str]:
    """What DALEOBANKS's latest check of each brief reported, and whether it blocks. Nothing is left out."""
    lines = []
    for check in spec["success_checks"]:
        seen, output = grading.draft_check(journal, spec["mission_id"], check["check_id"], artifacts)
        brief = check["sensor"]["params"]["draft"]
        # A mission signed before internal_verdict existed blocks on every finding, so say so for it.
        shown_only = output.get("style_findings", []) if check["predicate"]["field"] == "internal_verdict" else []
        for finding in output.get("findings", []):
            lines.append(f"  {brief}: " + ("style rule for public posts, shown only: " if finding in shown_only
                                           else "BLOCKED by: ") + finding)
        if not output:
            lines.append(f"  {brief}: no answer from DALEOBANKS: {seen['detail'] if seen else 'the check did not run'}")
    return lines


def _role(strategy: dict):
    match = _ROLE.match(strategy.get("rationale", ""))
    return match.groups() if match else None


def current_form(journal) -> str:
    """The form in the last signed brief mission. Nothing else can set it, a proposal least of all."""
    form = brief_forms.DEFAULT_FORM
    for spec in _registered(journal).values():
        if TRY.search(spec["mission_id"]):
            continue                       # it repeats an older signature and may come after a newer choice of form
        for strategy in spec["strategies"]:
            role = _role(strategy) if spec["mission_id"].startswith("m:brief-") else None
            if role and role[1] == "current":
                form = role[0]
    return form


def rows(journal, *, synthetic: bool) -> list[dict]:
    """One row per signal, in the order the briefs were signed. Synthetic and real signals are never counted
    together, and only grades proven to be the founder's count, as on the desk."""
    from greg.autonomy import _verified_founder_grades
    at = journal.positions("")
    signed = {e.payload["mission_id"]: at[e.event_id] for e in journal.replay("mission.registered")}
    grades = {e.payload["item_id"]: e.payload["verdict"] for e in _verified_founder_grades(journal)}
    items = {e.payload["item_id"]: e.payload for e in journal.replay(grading.ITEM_EVENT)}
    found = {}
    for e in journal.replay(BRIEF_EVENT):
        p = e.payload
        if p["synthetic"] is synthetic and p["item_id"] in items:
            row = found.setdefault(p["mission_id"], {"at": signed.get(TRY.sub("", p["mission_id"]), at[e.event_id]),
                                                     "phase": p["phase"], "current": None, "challenger": None,
                                                     "grades": {}, "items": [], "facts": set()})
            row[p["role"]] = p["form"]
            row["items"].append(p["item_id"])
            row["facts"].add(brief_forms.facts_of(items[p["item_id"]]["summary"]))
            if p["item_id"] in grades:
                row["grades"][p["form"]] = grades[p["item_id"]]
    return [{**{k: v for k, v in r.items() if k not in ("facts", "at")}, "same_facts": len(r["facts"]) == 1 and None not in r["facts"]}
            for r in sorted(found.values(), key=lambda r: r["at"]) if r["current"]]


def critic_pairs(journal, *, synthetic: bool) -> list[tuple[str, str]]:
    """The critic's guess and the founder's latest verdict, only where the guess came before the first grade."""
    from greg.autonomy import _verified_founder_grades
    at, guess, graded = journal.positions(""), {}, {}
    mine = {e.payload["item_id"] for e in journal.replay(BRIEF_EVENT) if e.payload["synthetic"] is synthetic}
    for e in journal.replay(grading.CRITIC_EVENT):
        if e.payload["critic_actor"] == CRITIC:
            guess.setdefault(e.payload["item_id"], (at[e.event_id], e.payload["critic_verdict"]))
    for e in _verified_founder_grades(journal):
        first = graded.get(e.payload["item_id"], (at[e.event_id],))[0]
        graded[e.payload["item_id"]] = (first, e.payload["verdict"])
    return [(guess[i][1], graded[i][1]) for i in graded if i in mine and i in guess and guess[i][0] < graded[i][0]]


def outside_effects(body) -> list[str]:
    """Every action, or request for a decision, that could reach outside this computer. Expected to be empty."""
    from greg.capabilities import BUILTINS
    inside = {cid for cid, (manifest, _) in BUILTINS.items()
              if manifest.consequence_class in ("read_only", "internal_write")}
    used = [e.payload.get("capability") for e in body.journal.replay("mission.action")]
    body.engine.book.rebuild()
    asked = [(r.get("authority_requested") or {}).get("capability") for r in body.engine.book.requests.values()]
    return sorted({c for c in used + asked if c and c not in inside})


# -- the cycle ---------------------------------------------------------------------------------

def _go_on(body) -> None:
    # Asked before every step that could start an organ or reach the desk. It also reads a signed BODY_STOP.
    if body._stop_now():
        raise CycleStopped("STOP is in force: no further organ call, and nothing more goes to the desk")


def _run_mission(home: Path, key, body, spec: dict) -> tuple[str, dict]:
    """Run one mission; VERIFIED or why not, and the try that says so. A crash can leave an action whose result
    nobody knows, or a mission whose time ran out. That try stays as it is, with its question open, and the same work
    is signed again as a new mission that names it. This is safe only because every action here stays inside
    this practice body's own folder; a real body never comes here."""
    from greg.templates import _horizon
    base = TRY.sub("", spec["mission_id"])
    while True:
        verdict, unfinished = _run_try(home, key, body, spec)
        if not unfinished:
            return verdict, spec
        number = int((TRY.search(spec["mission_id"]) or [0, 1])[1]) + 1
        if number > MAX_TRIES:
            return f"not finished in {MAX_TRIES} tries, so it is not tried again ({verdict}): use a new --home", spec
        _go_on(body)
        _set_memo_aside(body, spec)
        words = re.sub(r" \(Again: .*\)\Z", "", spec["founder_expression"])
        spec = {**spec, "mission_id": f"{base}-try{number}",
                "light_cone": {**spec["light_cone"], "horizon": _horizon(2)},
                "founder_expression": f"{words} (Again: {spec['mission_id']} {unfinished}.)"}


def _set_memo_aside(body, spec: dict) -> None:
    """A memo an unfinished try left must not count as the next try's work. It is renamed, never deleted."""
    from greg.ventures import _same_economics
    for strategy in spec["strategies"]:
        if strategy["capability"] == "venture.assess":
            params = strategy["params"]
            marker = "manifest " + hashlib.sha256(Path(params["manifest"]).read_bytes()).hexdigest()
            for memo in sorted((body.layout.home / "deliveries" / "ventures").glob("venture-*.md")):
                text = memo.read_text(encoding="utf-8")
                if marker in text and _same_economics(text, params):
                    memo.rename(memo.with_name(f"{memo.name}.unfinished-try-{time.time_ns()}"))


def _run_try(home: Path, key, body, spec: dict) -> tuple[str, str | None]:
    """Sign, run and independently appraise one try: the verdict, and why it has to be tried again, if it has to."""
    from greg.body import send_signed
    mission_id = spec["mission_id"]
    _go_on(body)
    if mission_id not in _registered(body.journal):
        send_signed(home, key, "MISSION", spec)
    state = "NOT STARTED"
    for _ in range(MAX_TICKS):
        _go_on(body)
        body.tick()
        body.engine.book.rebuild()
        mission = body.engine.book.missions.get(mission_id)
        state = mission.status if mission else state
        blocker = getattr(mission, "blocker", None)
        blocker = blocker if isinstance(blocker, dict) else {"why": blocker} if blocker else {}
        unfinished = ("was cut off and its result is not known" if blocker.get("type") == "reconciliation" else
                      "ran out of time" if blocker.get("why") == "mandate expired" else None)
        if unfinished or state in ("ACHIEVED", "BLOCKED", "ABANDONED", "FAILED"):
            break
    if state != "ACHIEVED":
        return f"{state}: {blocker or 'see the ledger'}", unfinished
    # Only what this cycle reads later. A cognition.solve action has no receipt when the mission's own checks, which
    # run the same calculation, already answered it.
    if any(_done(body.journal, mission_id, s["action_id"]) is None for s in spec["strategies"]
           if s["capability"] in ("venture.assess", "fs.write")):
        return "ACHIEVED without a receipt of its own", "found work that has no receipt"
    kept = [e.payload["verdict"] for e in body.journal.replay("mission.appraised")
            if e.payload.get("mission_id") == mission_id]
    if not kept:
        _go_on(body)               # the appraiser runs the organs again
    return (kept or [body.appraise(mission_id)["verdict"]])[-1], None


def _to_desk(body, signal: dict, spec: dict, receipt: str) -> int:
    """Put each verified brief on the desk once; the critic's guess follows at once, before anyone can grade it."""
    from greg.autonomy import tuple_of
    journal = body.journal
    for strategy in spec["strategies"]:
        form, role, phase = _role(strategy)
        action_id, text = strategy["action_id"], strategy["params"]["content"]
        action = _done(journal, spec["mission_id"], action_id)
        written = _output(journal, action, body.layout.artifacts)
        digest = hashlib.sha256(Path(written["path"]).read_bytes()).hexdigest()
        if not digest == written["sha256"] == hashlib.sha256(text.encode()).hexdigest():
            raise CycleRefused(f"{written['path']} is not the brief that was signed; it does not go to the desk")
        item_id = "brief-" + hashlib.sha256(f"{spec['mission_id']} {action_id}".encode()).hexdigest()[:16]
        _go_on(body)
        journal.record(BRIEF_EVENT, {"item_id": item_id, "mission_id": spec["mission_id"], "form": form, "role": role,
                                     "phase": phase, "synthetic": signal["synthetic"],
                                     "assessment_receipt": receipt, "brief_receipt": action.payload["receipt"]},
                       key=item_id)
        if journal.retained(grading.ITEM_EVENT, item_id) is None:
            grading.submit_item(journal, organ=ORGAN, tuple_=tuple_of(journal, spec, action_id), summary=text,
                                artifact_sha256="sha256:" + digest, producer_actor=PRODUCER, now=body.clock(),
                                item_id=item_id, held_out=phase == "later", mission_id=spec["mission_id"],
                                action_id=action_id, target_event_id=action.event_id)
        known = {e.payload["item_id"] for kind in (grading.CRITIC_EVENT, grading.GRADED_EVENT)
                 for e in journal.replay(kind)}
        if item_id not in known:   # after a crash: guess only while no grade exists
            verdict, score = brief_forms.predict(text)
            grading.record_critic_score(journal, item_id, critic_verdict=verdict, critic_score=score,
                                        critic_actor=CRITIC, now=body.clock())
    return len(spec["strategies"])


def record_learning(body) -> dict:
    """Recompute what the grades support and record it when it changed. Recording a proposal changes nothing else."""
    journal, states = body.journal, {}
    for name, synthetic in (("real", False), ("synthetic", True)):
        state = {**brief_forms.learn(rows(journal, synthetic=synthetic), current_form(journal)),
                 "critic": brief_forms.critic_record(critic_pairs(journal, synthetic=synthetic))}
        states[name] = state
        past = [e for e in journal.replay(LEARNED_EVENT) if e.payload["signals"] == name]
        if state["graded_signals"] and (not past or past[-1].payload["state"] != state):
            journal.record(LEARNED_EVENT, {"signals": name, "state": state, "has_effect": False, "at": iso(body.clock())},
                           key=[name, len(past)])
    return states


def describe(states: dict) -> list[str]:
    out = []
    for name, s in states.items():
        if not s["graded_signals"]:
            continue
        note = " (SYNTHETIC test signals: practice, not evidence about real ones)" if name == "synthetic" else ""
        out.append(f"What your grades show{note}: {s['says']}")
        for label, c in (("first signals", s["fit"]), ("later signals", s["later"])):
            if c and c["signals"]:
                out.append(f"  {label}: {c['signals']} compared; the other form won {c['wins']}, lost {c['losses']}, "
                           f"tied {c['ties']}; rejects: current {c['rejects_current']}, other {c['rejects_challenger']}")
        c = s["critic"]
        out.append(f"  critic: right on {c['critic_right']} of {c['graded']}; always guessing your most common grade: "
                   f"{c['constant_guess_right']} of {c['graded']}; false approvals: {c['false_approvals']}")
        if s["proposal"]:
            p = s["proposal"]
            out.append(f"  proposed form: {p['form']} instead of {p['instead_of']}; graded items: {', '.join(p['items'])}")
            out.append(f"  To adopt it, sign the next brief mission with it: add --form {p['form']} to the run command. "
                       "To refuse, do nothing.")
    return out or ["No brief has been graded yet, so nothing has been learned."]


def _key_file(home: Path) -> Path:
    return home.parent / f"{home.name}-REHEARSAL-throwaway-founder-key.pem"


def _is_rehearsal(home: Path) -> bool:
    from greg.metrics import REHEARSAL_MARK
    return REHEARSAL_MARK in json.loads((home / "body.json").read_text())


def _create(home: Path, read_roots: list[Path]) -> None:
    """Built beside HOME and renamed into place, so a crash leaves either no body or a whole one."""
    from greg.body import Body, init_body
    from greg.founder import generate_founder_key
    from greg.rehearsal import mark_body, refuse_rehearsal_directory
    refuse_rehearsal_directory(home)
    if (home.exists() and any(home.iterdir())) or _key_file(home).exists():
        raise CycleRefused(f"{home} is not empty and holds no GREG body, or its rehearsal key is left over; "
                           "choose a new folder")
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{home.name}-setup-", dir=home.parent) as scratch:
        new = Path(scratch) / "body"
        init_body(new, read_roots=[str(p) for p in read_roots], deliver_root=home / "deliveries")
        mark_body(new)                                         # before any key exists on it
        public = generate_founder_key(new / SETUP_KEY, None)
        with Body(new) as body:
            body.enroll_founder(public)
        os.rename(new, home)
    _move_key_out(home)


def _move_key_out(home: Path) -> None:
    """The last step of the setup; done by the next run if a crash came between the two."""
    if (home / SETUP_KEY).is_file() and not _key_file(home).exists():
        os.rename(home / SETUP_KEY, _key_file(home))


def run(home: Path, organs: dict, python: Path, signals_dir: Path, *, form: str | None = None, say=print) -> int:
    """One cycle; 0 when every new signal's briefs are on the desk."""
    from greg.body import Body, BodyError, Layout
    from greg.founder import load_founder_key
    refuse_if_armed(organs["daleobanks"])
    signals = read_signals(signals_dir)
    ours = (home / "body.json").is_file()
    real, stopped = ours and not _is_rehearsal(home), ours and Layout(home).stop_file.exists()
    if stopped and not real:
        raise CycleStopped("STOP is in force: no organ was started, and nothing more goes to the desk")
    commits = preflight(organs, python, start=not stopped)
    say("Organs: " + "; ".join(f"{name} {commit}" for name, commit in commits.items()))
    if real:
        return _print_for_founder(home, organs, python, signals, form, say)
    # body.json holds resolved paths, so a path through a link has to be resolved before the two are compared.
    roots = [Path(p).resolve() for p in (*organs.values(), python.parent.parent, signals_dir)]
    if not ours:
        _create(home, roots)
    _move_key_out(home)
    allowed = [Path(p) for p in json.loads((home / "body.json").read_text())["read_roots"]]
    outside = [str(r) for r in roots if not any(r == p or p in r.parents for p in allowed)]
    if outside:
        raise CycleRefused(f"this rehearsal body was not made to read {', '.join(outside)}; use a new --home")
    key, failed, finished, form_used = load_founder_key(_key_file(home), None), 0, 0, False
    try:
        with Body(home) as body:
            _go_on(body)
            body.boot()
            body.tick()                                        # takes in grades signed since the last run
            for signal in signals:
                known = _registered(body.journal)
                spec = _latest(known, signal["brief_id"])
                if spec and _complete(body.journal, spec):
                    say(f"[{signal['name']}] already on the desk; a repeated signal does no new work")
                    continue
                current = form or current_form(body.journal)
                if spec is None:
                    plan = brief_forms.learn(rows(body.journal, synthetic=signal["synthetic"]), current)["next"]
                    if plan is None:
                        say(f"[{signal['name']}] waits: grade the briefs already on the desk first")
                        continue
                assess = assessment_mission(signal, organs, rehearsal=True)
                verdict, assess = _run_mission(home, key, body, _latest(known, assess["mission_id"]) or assess)
                say(f"[{signal['name']}] assessed by RailScout and WealthMachine: {verdict}")
                if verdict == "VERIFIED":
                    action = _done(body.journal, assess["mission_id"], "assess-venture")
                    receipt = action.payload["receipt"]
                    if spec is None:
                        spec = brief_mission(signal, _output(body.journal, action, body.layout.artifacts), receipt, plan,
                                             current, organs, python, rehearsal=True)
                    signed_before = signal["brief_id"] in _registered(body.journal)
                    try:
                        verdict, spec = _run_mission(home, key, body, spec)
                    finally:
                        form_used |= not signed_before and signal["brief_id"] in _registered(body.journal)
                    say(f"[{signal['name']}] briefs checked by DALEOBANKS: {verdict}")
                    reported = check_findings(body.journal, spec, body.layout.artifacts)
                    for line in reported:
                        say(line)
                    if verdict != "VERIFIED" and any("BLOCKED by: " in line for line in reported):
                        say("  The signed text does not change, so running this again gives the same answer. To retry, "
                            "correct the signal (a changed manifest is a new signal) or use a new --home.")
                if verdict != "VERIFIED":
                    failed += 1
                    continue
                on_desk = _to_desk(body, signal, spec, _ASSESSED.search(spec["intended_effect"])[1])
                finished += 1
                say(f"[{signal['name']}] ACHIEVED and VERIFIED; {on_desk} brief(s) on the Grading Desk")
            effects = outside_effects(body)
            waiting = len(grading.desk_snapshot(body.journal)["pending"])
            learned = record_learning(body)
    except BodyError as exc:
        raise CycleRefused(str(exc)) from None
    say(f"Signals finished: {finished}, failed: {failed}. Briefs waiting for your grade: {waiting}. "
        f"External effects: {len(effects)}{' ' + str(effects) if effects else ''}")
    if form and not form_used:
        say(f"--form {form} changed nothing: no new brief was signed in this run. Add a new signal and use it again.")
    for line in describe(learned):
        say(line)
    return 1 if failed or effects else 0


def _complete(journal, spec: dict) -> bool:
    mine = {e.payload["item_id"] for e in journal.replay(grading.ITEM_EVENT)
            if e.payload.get("mission_id") == spec["mission_id"]}
    known = {e.payload["item_id"] for kind in (grading.CRITIC_EVENT, grading.GRADED_EVENT) for e in journal.replay(kind)}
    return len(mine) == len(spec["strategies"]) and mine <= known


def _print_for_founder(home: Path, organs: dict, python: Path, signals: list[dict], form, say) -> int:
    """A real body: print the next unsigned mission of each signal. No key, no organ run, no write."""
    from greg.body import Layout, observe
    say(f"{home} is not a rehearsal body. Nothing was signed, run or written; these are for you to read and sign.")
    with observe(home) as journal:
        known, current = _registered(journal), form or current_form(journal)
        for signal in signals:
            spec = assessment_mission(signal, organs, rehearsal=False)
            action = _done(journal, spec["mission_id"], "assess-venture")
            if signal["brief_id"] in known or (action is None and spec["mission_id"] in known):
                say(f"[{signal['name']}] already signed")
                continue
            if action is not None:
                spec = brief_mission(signal, _output(journal, action, Layout(home).artifacts), action.payload["receipt"],
                                     {"phase": "single", "challenger": None}, current, organs, python, rehearsal=False)
            say(json.dumps(spec, indent=1, ensure_ascii=False))
    say("Save one mission to a file, then sign it: python -m greg --home HOME mission submit FILE --key YOUR_KEY")
    return 0


def learn(home: Path, *, say=print) -> dict:
    """Take in the grades signed at the desk and say what they show. Runs no organ."""
    from greg.body import Body
    if not (home / "body.json").is_file() or not _is_rehearsal(home):
        raise CycleRefused(f"{home} is not a rehearsal body; this command learns only from practice grades")
    with Body(home) as body:
        _go_on(body)
        body.ingest_inbox()                                    # no tick: that would go on with an unfinished mission
        _go_on(body)
        grading.settle(body.journal, now=body.clock(), book=body.engine.book)
        states = record_learning(body)
    for line in describe(states):
        say(line)
    return states


def serve_desk(home: Path, port: int, *, say=print) -> None:
    """The existing console, with this rehearsal body taking in each signed grade, until STOP or Ctrl-C."""
    from greg.body import Layout
    from greg.console import Console, serve
    from greg.founder import load_founder_key
    layout = Layout(home)
    console = Console(home, key=load_founder_key(_key_file(home), None))
    try:
        server = serve(console, port=port)
    except OSError as exc:
        raise CycleRefused(f"the desk cannot open on port {port} ({exc.strerror}). If a desk is already open there, close "
                           f"it, or use another number: --console {port + 1}") from None
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    say(f"[REHEARSAL] Open this private link once, then choose the Grading Desk (/grading):\n  "
        f"{console.owner_url(server.server_address[1])}\n(Ctrl-C ends it)")
    try:
        while not layout.stop_file.exists():
            if any(layout.inbox.glob("*.json")):
                learn(home, say=say)
            time.sleep(0.5)
        say("STOP is in force; the desk is closed.")
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m greg.cycle", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the organs on new signals and put briefs on the Grading Desk")
    for name in ("home", "railscout", "wmi", "daleobanks", "daleobanks-python", "signals"):
        r.add_argument(f"--{name}", required=True, type=Path)
    r.add_argument("--form", choices=sorted(brief_forms.FORMS), help="sign this cycle's briefs with this form")
    r.add_argument("--console", type=int, metavar="PORT", help="then open the Grading Desk on this port")
    q = sub.add_parser("learn", help="take in signed grades and say what they show")
    q.add_argument("--home", required=True, type=Path)
    args = parser.parse_args(argv)
    say = lambda line: print(line, flush=True)
    home = args.home.expanduser().resolve()
    try:
        if args.cmd == "learn":
            learn(home, say=say)
            return 0
        organs = {"railscout": args.railscout.expanduser().resolve(), "wmi": args.wmi.expanduser().resolve(),
                  "daleobanks": args.daleobanks.expanduser().resolve()}
        # Not resolved: a virtual environment's interpreter is a link, and following it loses the environment.
        code = run(home, organs, Path(os.path.abspath(args.daleobanks_python.expanduser())),
                   args.signals.expanduser().resolve(), form=args.form, say=say)
        if _is_rehearsal(home):
            if args.console is not None:
                serve_desk(home, args.console, say=say)
            else:
                say("To grade, run the same command again with --console 8766 and open the link it prints.")
        return code
    except (CycleRefused, FileNotFoundError, ValueError) as exc:
        say(f"Stopped: {exc}" if isinstance(exc, CycleStopped) else f"Refused: {exc}")
        return 3 if isinstance(exc, CycleStopped) else 2
    except RuntimeError as exc:                                # another process holds the body, a refused directory
        say(f"Refused: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
