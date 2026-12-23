"""What an approve of an unpaid ask covers: every run of its exact scope (the default), or one run.

The founder chooses it with a signed ``APPROVAL_POLICY`` command (founder key only: greg/founder.py DEVICE_KINDS
excludes it). It is a command and not a body config value because the mission fold has to know *when* the choice took
effect, and only a signed record has a place in the ledger's order. No APPROVAL_POLICY on the ledger means the
default, and then nothing here changes a decision, a record or a surface.

``each_run`` only narrows. From the command's own ledger position:

* every APPROVAL ask still open, and every one raised while the setting holds, funds one run of its scope;
* an approve given before and not used yet funds one run; one that already ran is used up, so the next run asks;
* a run is used when it is recorded as completed (``mission.action`` or ``mission.compensated`` DONE: the dispatch's
  own record, a receipt recovered after a crash, or the founder's reconciliation "it happened"). A refused,
  unavailable, not-executed or still unknown dispatch uses nothing: the recovery rules decide what follows it.

``standing`` returns to the default for asks raised after it. It revives no used approve and widens no ask raised, or
approve given, while ``each_run`` held. Asks of other kinds (SENSOR_SCOPE observations), acts inside the signed cone and
steps the signed mission approves itself are not touched. The state lives in ``MissionBook`` (``approval_setting``,
``one_run``) and is derived from the ledger alone, so a restart changes nothing."""
from __future__ import annotations

from greg.founder import instant

KIND = "APPROVAL_POLICY"
FIELD = "unpaid_approve"
STANDING, EACH_RUN = "standing", "each_run"
MEANS = {STANDING: "an approve of an unpaid ask covers every run of its exact scope until the mission closes",
         EACH_RUN: "an approve of an unpaid ask covers one run of its exact scope; every later run asks you again"}


def validate(body) -> str:
    """The setting an APPROVAL_POLICY body names; ValueError for anything but exactly one known value."""
    if not isinstance(body, dict) or set(body) != {FIELD} or body[FIELD] not in (STANDING, EACH_RUN):
        raise ValueError(f"an {KIND} body is exactly {{\"{FIELD}\": \"{STANDING}\" or \"{EACH_RUN}\"}}")
    return body[FIELD]


def outdated(book, value: str, issued_at) -> str | None:
    """Why a command signed at ``issued_at`` may not replace the setting in force (None: it may). An older command
    never overrides a newer choice, and at the same instant only the narrower one wins."""
    current = book.approval_setting
    if current is None:
        return None
    signed, held = instant(issued_at), instant(current["issued_at"])
    if signed < held or (signed == held and value == STANDING and current[FIELD] == EACH_RUN):
        return f"signed at {issued_at}, not after the setting in force ({current[FIELD]}, {current['issued_at']})"
    return None


def each_run(book) -> bool:
    return book.approval_setting is not None and book.approval_setting[FIELD] == EACH_RUN


def accept(book, data: dict, event_id: str | None) -> None:
    """Fold one ``command.accepted`` of this kind: only where the founder's signature verified (``founder_facts``),
    on the ledger position it verified at. Any other record of it changes nothing, in either direction."""
    digest, cmd = data.get("digest"), {**data, "principal": data.get("signer")}
    if book.verify_answers:
        if not isinstance(digest, str) or book._signed_at.get(digest) != event_id:
            return
        cmd = book._signed[digest]
    if cmd.get("principal") != "founder":
        return
    try:
        env = cmd["envelope"]
        value = validate(env["body"])
        if outdated(book, value, env["issued_at"]) is not None:
            return
    except (KeyError, TypeError, ValueError):
        return
    book.approval_setting = {FIELD: value, "means": MEANS[value], "issued_at": env["issued_at"], "command": digest}
    if value == EACH_RUN:
        for rid, request in book.requests.items():
            if request.get("kind") == "APPROVAL" and rid not in book.one_run and rid not in book.withdrawn \
                    and rid not in book.consumed:
                book.one_run[rid] = None
                if rid in book._ran:
                    _use(book, rid, event_id)


def asked(book, request: dict) -> None:
    """An ask was recorded: while ``each_run`` holds, its approve funds one run, whatever is signed later."""
    if each_run(book) and request.get("kind") == "APPROVAL":
        book.one_run.setdefault(request["request_id"], None)


def ran(book, m, data: dict, event_id: str | None) -> None:
    """A run was recorded as completed: the live approve of its exact scope has run, and a one-run one is used up."""
    if data.get("status") != "DONE" or data.get("scope_digest") not in m.approved_scopes:
        return
    for rid in _live(book, m.mission_id, data["scope_digest"], "APPROVAL"):
        book._ran.add(rid)
        if rid in book.one_run:
            _use(book, rid, event_id)


def _live(book, mission_id: str, scope: str, kind: str) -> list[str]:
    return [rid for rid, r in book.requests.items() if r.get("scope_digest") == scope and r.get("kind") == kind
            and r.get("mission_id") == mission_id and rid not in book.consumed
            and book.answers.get(rid, {}).get("answer") == "approve"]


def _use(book, rid: str, event_id: str | None) -> None:
    request = book.requests[rid]
    book.one_run[rid] = event_id         # where it was used up (greg/revocation.py reads it)
    book.consumed.add(rid)               # used for every reader, exactly like a paid approve after its run
    m = book.missions.get(request.get("mission_id"))
    # a standing observation the founder approved for the same scope keeps it: only the APPROVAL is used up
    if m is not None and not _live(book, m.mission_id, request["scope_digest"], "SENSOR_SCOPE"):
        m.approved_scopes.discard(request["scope_digest"])


def shown(request: dict, book) -> dict:
    """The ask as a surface shows it: an unpaid APPROVAL that funds one run says so, also when it was recorded while
    approves were standing. The recorded ask is never rewritten; any other ask is returned as it is."""
    cost = (request.get("authority_requested") or {}).get("cost_usd")
    if request.get("request_id") not in book.one_run or (isinstance(cost, (int, float)) and cost > 0):
        return request
    from greg.goal_gravity import APPROVE_MEANS, APPROVE_MEANS_EACH_RUN   # goal_gravity imports greg.missions
    out, evidence = {**request, "one_run": True}, request.get("evidence")
    if isinstance(evidence, dict) and evidence.get("approve_means") == APPROVE_MEANS:
        out["evidence"] = {**evidence, "approve_means": APPROVE_MEANS_EACH_RUN}
    return out


def view(book) -> dict:
    """``{"approval_setting": ...}`` once the founder has signed one, else nothing (the default is not announced)."""
    return {} if book.approval_setting is None else {"approval_setting": dict(book.approval_setting)}
