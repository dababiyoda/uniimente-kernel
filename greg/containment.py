"""What GREG may still do when its own constitutional integrity is in doubt.

``governance/integrity`` answers whether each protected artifact is what Alfonso authorized. Until now only CI read
that answer; a running body did not. This module turns it into one of four modes, on the ladder that
``constitution/shutdown-policy.ucl`` already defines ("Movement down may be automatic. Movement up requires human
authority."), and ``AuthorityOffice.act`` holds every act to it before any grant exists.

============  ===========  ==================================================================================
mode          ladder       what still runs
============  ===========  ==================================================================================
normal        normal       everything the other gates admit
restricted    read_only    observation and reversible workspace work; no external effect
recovery      recovery     observation only, so the founder can inspect; mission work waits
hard          quarantined  nothing: no sensor, no work; signed commands, status and black_start.py remain
============  ===========  ==================================================================================

- **restricted**: named protected files outside ``constitution/`` differ from their authorized bytes. The office
  refuses an external act before the changed file is ever consulted for it, so the rest can go on safely.
- **hard**: the record of what is authorized is unsound or unreadable, a protected file is missing, one was added,
  or the constitution itself changed. What is lawful cannot be established, so nothing is separable.
- **recovery**: a hard episode whose files verify again, waiting for the founder.

An episode is retained (``containment.entered``) and does not end because the files look right again. It ends only on
a BODY_RESUME signed by the founder key (never a device key) that names the episode, and only while everything
verifies. That command cannot authorize bytes: an unauthorized file must first be restored, or authorized with an
``INTEGRITY_AUTHORIZE`` signature. So recovery is not a second way past the integrity check, and no setting, argument
or environment variable turns this module off.

Limits, stated plainly. The body compares the files as they are and starts no git, so a rewritten key or
authorization log that is sound in itself is caught by CI's history check, not here. It runs inside the process it judges: code that replaced this module or the office would not
be caught by it, only by CI and review. Neither file is on the protected list, and adding them is an amendment only
Alfonso can make. In ``restricted`` internal work still passes through the Gate, whose changed bytes are loaded.
"""
from __future__ import annotations

from dataclasses import dataclass
import os

from governance import integrity
from policy.disclosure import EXTERNAL_CLASSES
from provenance.ledger import sha256_json

NORMAL, RESTRICTED, RECOVERY, HARD = "normal", "restricted", "recovery", "hard"
SHUTDOWN_STATE = {NORMAL: "normal", RESTRICTED: "read_only", RECOVERY: "recovery", HARD: "quarantined"}
CONTAINMENT_ASK = "CONTAINMENT"      # no DECISION answers it (greg/missions.py NOT_ANSWERABLE)
RESTORE_LIFTS = ("a BODY_RESUME signed by the founder key that names this episode (greg resume --restore <id>), "
                 "once every protected file verifies")


@dataclass(frozen=True)
class Reading:
    """One look at the protected files: ``severity`` is NORMAL, RESTRICTED or HARD."""
    severity: str
    findings: tuple = ()


@dataclass(frozen=True)
class Containment:
    mode: str = NORMAL
    findings: tuple = ()
    episode: str | None = None

    def refusal(self, consequence_class: str) -> str | None:
        """Why an act of this class may not run in this mode, or None."""
        if self.mode == NORMAL or (self.mode == RECOVERY and consequence_class == "read_only") or \
                (self.mode == RESTRICTED and consequence_class not in EXTERNAL_CLASSES):
            return None
        why = "; ".join(f["artifact"] + ": " + f["verdict"] for f in self.findings) or "an earlier integrity failure"
        return (f"constitutional integrity is in {self.mode} mode ({why}); a {consequence_class} act does not run "
                f"until the founder restores it")

    def to_dict(self) -> dict:
        return {"mode": self.mode, "ladder": SHUTDOWN_STATE[self.mode], "episode": self.episode,
                "findings": list(self.findings), "lifted_by": None if self.mode == NORMAL else RESTORE_LIFTS}


def read(root: str = integrity.KERNEL_ROOT) -> Reading:
    """Read the live files. Whatever prevents a verdict is HARD: not knowing is never normal."""
    try:
        report = integrity.verify(root, read_history=False)
    except Exception as exc:
        return Reading(HARD, ({"artifact": "governance/integrity", "verdict": "UNSOUND_RECORD",
                               "why": f"{type(exc).__name__}: {str(exc)[:300]}"},))
    if report.intact:
        return Reading(NORMAL)
    separable = all(s.verdict is integrity.Verdict.UNAUTHORIZED_CHANGE and not s.artifact.startswith("constitution/")
                    for s in report.findings)
    return Reading(RESTRICTED if separable else HARD, tuple(
        {"artifact": s.artifact, "verdict": s.verdict.value, "authorized_sha256": s.authorized_sha256,
         "observed_sha256": s.observed_sha256} for s in report.findings))


def fingerprint(root: str = integrity.KERNEL_ROOT) -> tuple:
    """Names, sizes and times of every governed file: when it is unchanged, so is the last reading. Used only
    between ticks; an external act always reads the files themselves."""
    paths = [os.path.join(root, "governance", "integrity"), *(os.path.join(root, t) for t in integrity.WATCHED_TREES)]
    out = []
    for directory in paths:
        try:
            out += sorted((e.path, e.stat().st_mtime_ns, e.stat().st_size, e.stat().st_ino)
                          for e in os.scandir(directory) if e.is_file())
        except OSError as exc:
            out.append((directory, type(exc).__name__))
    try:
        governed = [a for a in integrity.load_manifest(root).baseline if os.path.dirname(a) not in integrity.WATCHED_TREES]
    except Exception:
        governed = []
    for relative in governed:
        try:
            st = os.stat(os.path.join(root, relative))
            out.append((relative, st.st_mtime_ns, st.st_size, st.st_ino))
        except OSError as exc:
            out.append((relative, type(exc).__name__))
    return tuple(out)


def open_episode(journal) -> dict | None:
    """The retained episode in force, with the worst severity it reached, or None."""
    current = None
    for event in journal.replay("containment."):
        if event.type == "greg.containment.entered":
            current = {**event.payload, "severity": HARD if current and current["severity"] == HARD
                       else event.payload["severity"], "episode": (current or event.payload)["episode"]}
        elif event.type == "greg.containment.restored" and current and event.payload["episode"] == current["episode"]:
            current = None
    return current


def judge(reading: Reading, episode: dict | None) -> Containment:
    worst = (episode or {}).get("severity")
    findings = reading.findings or tuple((episode or {}).get("findings", ()))
    name = (episode or {}).get("episode")
    if reading.severity == HARD:
        return Containment(HARD, findings, name)
    if worst == HARD:
        return Containment(RECOVERY, findings, name)
    if RESTRICTED in (reading.severity, worst):
        return Containment(RESTRICTED, findings, name)
    return Containment()


def enter(journal, reading: Reading, at: str) -> None:
    """Retain a new finding: a new episode, or a change within the one in force."""
    if reading.severity == NORMAL:
        return
    episode = open_episode(journal)
    findings = list(reading.findings)
    if episode is not None and episode["findings"] == findings:     # the same files give the same severity
        return
    number = len(journal.replay("containment.entered"))
    name = episode["episode"] if episode else sha256_json({"findings": findings, "number": number, "at": at})[7:23]
    journal.record("containment.entered", {"episode": name, "severity": reading.severity, "findings": findings,
                                           "at": at}, key=[name, number])


def ask(episode: dict) -> dict:
    """The one founder ask of an episode. Asking grants nothing; no DECISION answers it."""
    name = episode["episode"]
    files = "; ".join(f"{f['artifact']} ({f['verdict']})" for f in episode["findings"])
    return {"request_id": "req-containment-" + name, "kind": CONTAINMENT_ASK, "mission_id": None, "action_id": None,
            "scope_digest": sha256_json({"containment": name}),
            "why_now": f"protected files are not what you authorized: {files}",
            "recommendation": "run python -m governance.integrity --check for the exact steps: restore each file, or "
                              "review it and sign its bytes; then sign the restoration",
            "alternatives": ["restore the authorized bytes, then greg resume --restore " + name,
                             "authorize the new bytes with your founder key, then greg resume --restore " + name,
                             "do nothing: the affected capabilities stay disabled"],
            "authority_requested": {"body": "end containment episode " + name, "spend": "none"},
            "consequence_of_no_response": "the affected capabilities stay disabled; missions stay durable",
            "evidence": {"episode": name, "severity": episode["severity"], "findings": episode["findings"]},
            "created_at": episode["at"], "reality_status": "RECORDED_LOCAL_MESSAGE"}


def restore(journal, reading: Reading, named: str, *, principal: str, command_digest: str, at: str) -> dict:
    """End the episode in force. Raises unless the founder key signed it, it names the episode, and all verifies."""
    episode = open_episode(journal)
    if principal != "founder":
        raise ValueError("only the founder key restores constitutional integrity")
    if episode is None or episode["episode"] != named:
        raise ValueError(f"no containment episode {named} is in force")
    if reading.severity != NORMAL:
        raise ValueError("protected files are still not what you authorized; a restoration cannot authorize them: "
                         + "; ".join(f["artifact"] for f in reading.findings))
    journal.record("containment.restored", {"episode": named, "command_digest": command_digest, "at": at},
                   key=[named, "restored"])
    return {"episode": named, "restored": True}
