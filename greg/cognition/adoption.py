"""Founder adoption of a configuration protected evolution retained, its canary, and its rollback (mission J, G9).

``greg/cognition/evolution.py`` decides RETAIN and changes nothing. This is the only path from there to use:

- **Adopt.** The founder signs CAPABILITY_ATTACH with ``configuration`` (the digest of the retained configuration),
  ``record`` (the cycle record, relative to the P8 evidence directory) and ``record_sha256``. ``check`` re-reads the
  record and its freeze and refuses unless every link holds. No device key can sign that kind (greg/founder.py), and
  no code here adopts anything by itself.
- **Use.** ``configured`` puts the configurations in force around one signed cognition call. The isolated worker runs
  the genome's evolvable method with exactly that configuration and names its digest in the answer's proof, so in
  every receipt. No shipped constant, genome version or pin changes: adoption is a fact on this body's ledger.
- **Canary.** ``settle`` (each unpaused tick) takes later mission cases the adopted configuration answered, withholds
  part of each from both configurations, scores both on that part with the cycle's loss, and records the pair.
  ``CANARY`` is written into the adoption fact, so the rule is fixed before the first case. A failed canary returns
  the genome to the recorded incumbent and asks for the founder's attention. This automatic step only narrows.
- **Roll back.** The founder signs CAPABILITY_DETACH with ``configuration``. The capability itself stays attached.

State is a projection of ``configuration.*`` facts, so it survives a restart. An adoption lapses, and the shipped
configuration answers, when the genome's version or pinned configuration is no longer the one the cycle measured.

Limits: competence history is keyed by method and version, not by configuration, and the routed admission verdict was
measured on the incumbent. A passed canary shows no harm on a few cases, not a gain.
"""
from __future__ import annotations

from contextlib import contextmanager
import contextvars
from dataclasses import replace
from functools import wraps
import hashlib
import json
import math
from pathlib import Path
import statistics
import subprocess

from .contracts import CognitionError, digest

EVIDENCE = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "greg-protected-evolution"
MAX_RECORD_BYTES = 4 * 1024 * 1024
PAIRS_PER_TICK = 2
RUN_SECONDS = 60
ADOPT_FIELDS = {"capability_id", "configuration", "record", "record_sha256"}
ROLLBACK_FIELDS = {"capability_id", "configuration"}
CANARY = {"pairs": 12, "harm_alpha": 0.05,
          "case": "a later mission case the adopted configuration answered, never one of the cycle's items, counted "
                  "once; part of it is withheld from both configurations and both are scored on the withheld part",
          "rollback_if": "any wrong adopted answer at once; at the last pair, an adopted mean loss above the "
                         "incumbent's, or significantly more losses than wins (one-sided sign test)",
          "keep_if": "otherwise, at the last pair"}
_IN_FORCE = contextvars.ContextVar("greg_cognition_configurations", default=None)


class AdoptionError(ValueError):
    """A refused adoption or rollback; the message is the stated reason."""


# ------------------------------------------------------------------ later cases a target can score by itself
def _release_case(data) -> tuple[str, dict, dict] | None:
    """Constraint release: the later half of the case's own validation jobs becomes the withheld test, scored against
    the exact optimum, as the cycle scores its generated test jobs. None when either half would hold under 4 jobs or
    the case is outside the genome's native size."""
    from .genomes import developmental as D
    from .genomes.contract import GenomeError
    try:
        train, validation, *_ = D._cr_inputs(data)
    except GenomeError:
        return None
    held = len(validation) // 2
    if len(train) < 4 or held < 4 or max(len(c[0]) for c in train + validation) > D.CR_NATIVE_JOBS:
        return None
    test = data["validation"][-held:]
    return (_release_identity(data), {**data, "validation": data["validation"][:-held]},
            {"test": test, "optimum": [D._twt_optimum(c) for c in validation[-held:]]})


def _release_identity(data) -> str:
    """The case is its jobs: the same jobs under another search seed or budget are the same case."""
    return digest({"train": data["train"], "validation": data["validation"]})


def _release_used(item_id: str) -> str:
    from .genomes import developmental as D
    return _release_identity(D.constraint_release_instance(int(item_id.removeprefix("s")))[0])


# target -> (mission data -> (identity, visible data, withheld truth) or None, cycle item id -> identity). A target
# without an entry has no truth a later case supplies by itself, so its adoption could not be watched: refused.
LATER_CASES = {"constraint_release": (_release_case, _release_used)}


# ------------------------------------------------------------------ the record
def _need(ok, why: str) -> None:
    if not ok:
        raise AdoptionError(why)


def _read(relative: str, sha256: str | None = None) -> tuple[dict, str, Path]:
    root = EVIDENCE.resolve()
    path = (root / str(relative)).resolve()
    _need(root in path.parents and path.is_file(), f"no evolution record {relative!r} in the P8 evidence directory")
    raw = path.read_bytes()
    _need(len(raw) <= MAX_RECORD_BYTES, "the evolution record is over 4 MiB")
    found = "sha256:" + hashlib.sha256(raw).hexdigest()
    _need(sha256 is None or found == sha256, f"the evolution record is not the one signed: its digest is {found}")
    try:
        value = json.loads(raw)
    except ValueError:
        value = None
    _need(isinstance(value, dict), f"{relative!r} is not a JSON record")
    return value, found, path


def check(capability_id: str, configuration: str, record: str, record_sha256: str) -> dict:
    """The adoption these four values name, or AdoptionError with the reason. Reads files; changes nothing."""
    try:
        return _check(capability_id, configuration, record, record_sha256)
    except (KeyError, TypeError, AttributeError) as exc:
        raise AdoptionError(f"the evolution record is malformed: {type(exc).__name__}: {exc}") from None


def _check(capability_id, configuration, record, record_sha256):
    from . import evolution as E
    _need(isinstance(record_sha256, str) and record_sha256.startswith("sha256:"),
          "name the record's digest (record_sha256)")
    r, _, path = _read(record, record_sha256)
    _need(r.get("schema") == "greg-protected-evolution/1" and r.get("target") in E.TARGET_SPECS,
          "not a protected-evolution record of a known target")
    _need(r.get("decision") == "RETAIN", f"the record's decision is {r.get('decision')}, not RETAIN: only a "
                                         "configuration retained on held-out data can be adopted")
    family, version, pinned = E.EVOLVABLE_CONFIG_PINS[r["target"]]
    _need(capability_id == f"cognition.{family}", f"the record is about cognition.{family}, not {capability_id}")
    candidate, incumbent = r["candidate"]["config"], r["incumbent"]["config"]
    _need(digest(candidate) == configuration,
          f"the record retained {digest(candidate)}, not the configuration signed ({configuration})")
    target = E.TARGET_SPECS[r["target"]]().target()
    try:
        inside = digest(target.validate(candidate)) == configuration
    except E.EvolutionError as exc:
        raise AdoptionError(f"the configuration is outside the target's declared space: {exc}") from None
    _need(inside, "the configuration is not in the target's canonical form")
    change = r["proposal"]["change"]
    _need(change["to"] == candidate and change["from"] == incumbent == r["proposal"]["rollback"]["config"]
          and r["candidate"]["id"] == E.config_id(candidate) and r["incumbent"]["id"] == E.config_id(incumbent),
          "the record contradicts itself about which configurations it compared")
    _need(digest(incumbent) == pinned, "the shipped configuration is no longer the incumbent the cycle measured")
    _need(candidate != incumbent, "the configuration is the one already shipped")
    held = r["heldout"]
    wins, losses, n = held["candidate_wins"], held["candidate_losses"], held["n"]
    _need(all(type(v) is int and v >= 0 for v in (wins, losses, n)) and wins + losses <= n
          and round(E.sign_test(wins, losses), 6) == held["sign_test_p_one_sided"]
          and E.sign_test(wins, losses) < E.ALPHA and held["candidate_mean_loss"] < held["incumbent_mean_loss"],
          "the record's held-out numbers do not support RETAIN under the cycle's rule")
    _need(r.get("authority_created") is False and r["execution"]["recorded"] is True,
          "not a recorded cycle under a pre-registered freeze")
    try:
        frozen, _, _ = _read(path.with_name("freeze.json").relative_to(EVIDENCE.resolve()), r["freeze"]["sha256"])
    except AdoptionError as exc:
        raise AdoptionError(f"the cycle's freeze does not match its record: {exc}") from None
    f = frozen["inputs"]
    _need(f["target"] == r["target"] and f["rule"] == r["rule"] == E.RULE and f["seals"] == r["evaluator_seals"]
          and len(f["split"]["heldout"]) == n, "the cycle's freeze does not match its record")
    _need(r["target"] in LATER_CASES, f"no later case of {r['target']} carries its own truth, so a canary could not "
                                      "watch the adoption")
    used = LATER_CASES[r["target"]][1]
    return {"capability_id": capability_id, "family": family, "version": version, "target": r["target"],
            "configuration": configuration, "config": candidate, "incumbent": pinned, "incumbent_config": incumbent,
            "record": path.relative_to(EVIDENCE.resolve()).as_posix(), "record_sha256": record_sha256,
            "canary": dict(CANARY),
            "cycle_items": lambda: sorted({used(i) for part in ("train", "heldout") for i in f["split"][part]})}


# ------------------------------------------------------------------ state: a projection of configuration.* facts
def adoptions(journal) -> list[dict]:
    """Every adoption in order, each with its state, its canary pairs and how it ended."""
    out = {}
    for e in journal.replay("configuration.") if journal is not None else ():
        p = e.payload
        if e.type == "greg.configuration.adopted":
            out[p["adoption"]] = {**p, "state": "CANARY", "pairs": [], "unmeasured": [], "ended": None}
        elif p.get("adoption") not in out:
            continue
        elif e.type == "greg.configuration.canary_pair":
            out[p["adoption"]]["unmeasured" if p.get("unmeasured") else "pairs"].append(p)
        elif e.type == "greg.configuration.kept" and out[p["adoption"]]["state"] == "CANARY":
            out[p["adoption"]].update(state="KEPT", verdict=p)
        elif e.type == "greg.configuration.rolled_back":
            out[p["adoption"]].update(state="ROLLED_BACK", ended=p)
    return list(out.values())


def _lapsed(a: dict) -> bool:
    from .evolution import EVOLVABLE_CONFIG_PINS
    return EVOLVABLE_CONFIG_PINS.get(a["target"]) != (a["family"], a["version"], a["incumbent"])


def in_force(journal) -> dict[str, dict]:
    """family -> the configuration its worker must run, for every genome ever adopted for: the adopted one, or the
    recorded incumbent after a rollback. A lapsed adoption is absent: the shipped configuration answers unnamed."""
    out = {}
    for a in adoptions(journal):
        if _lapsed(a):
            out.pop(a["family"], None)
            continue
        adopted = a["state"] != "ROLLED_BACK"
        out[a["family"]] = {"target": a["target"], "adoption": a["adoption"],
                            "digest": a["configuration"] if adopted else a["incumbent"],
                            "config": a["config"] if adopted else a["incumbent_config"],
                            "basis": "founder-adopted" if adopted else "incumbent after rollback"}
    return out


@contextmanager
def configured(journal):
    """Inside, the numeric worker runs each genome with its configuration in force. Frozen evaluation runners never
    enter it and keep the shipped configuration."""
    token = _IN_FORCE.set(in_force(journal))
    try:
        yield
    finally:
        _IN_FORCE.reset(token)


def with_configurations(adapter):
    """The adapter of one signed cognition call (``cognition.solve``, ``cognition.compose``), run ``configured``."""
    @wraps(adapter)
    def run(params, ctx):
        with configured(ctx.journal):
            return adapter(params, ctx)
    return run


def current(family: str) -> dict | None:
    return (_IN_FORCE.get() or {}).get(family)


def run_configured(family: str, data: dict, geometry: dict, configuration: dict) -> dict:
    """In the isolated worker process: the genome's own solve, with its evolvable method given ``configuration``. The
    digest is recomputed here from the configuration that runs, and named in the proof."""
    import importlib
    from .evolution_sandbox import TARGETS
    from .genomes import library
    ran = digest(configuration["config"])
    if ran != configuration["digest"]:
        raise CognitionError("the configuration in force does not match its digest")
    module, function, _ = TARGETS[configuration["target"]]
    method, table = getattr(importlib.import_module(module), function), library.executables()
    table[family] = replace(table[family], solve=lambda data, budget: method(configuration["config"], data))
    answer = library.run(family, data, geometry)     # this process ends with its one answer: nothing to restore
    answer["proof"]["configuration"] = {"digest": ran, "adoption": configuration["adoption"],
                                        "basis": configuration["basis"]}
    return answer


# ------------------------------------------------------------------ the founder's two commands
def adopt(journal, body: dict, command_digest: str, now) -> dict:
    """Apply a verified founder CAPABILITY_ATTACH that names a configuration. Called by ``Body._dispatch`` only."""
    from greg.journal import iso
    _need(set(body) == ADOPT_FIELDS, f"adopting a configuration takes exactly {sorted(ADOPT_FIELDS)}")
    found = check(**body)
    active = [a for a in adoptions(journal) if a["family"] == found["family"] and a["state"] != "ROLLED_BACK"
              and not _lapsed(a)]
    _need(not active, f"{active and active[-1]['configuration']} is already adopted for {body['capability_id']}; "
                      "sign its rollback first")
    fact = {**found, "cycle_items": found["cycle_items"](), "adoption": command_digest, "by": "founder command",
            "command_digest": command_digest, "adopted_at": iso(now)}
    journal.record("configuration.adopted", fact, key=command_digest)
    return {"capability_id": body["capability_id"], "configuration": body["configuration"], "adopted": True,
            "incumbent": fact["incumbent"], "canary_pairs": CANARY["pairs"]}


def roll_back(journal, body: dict, command_digest: str, now) -> dict:
    """Apply a verified founder CAPABILITY_DETACH that names a configuration: back to the recorded incumbent."""
    _need(set(body) == ROLLBACK_FIELDS, f"rolling a configuration back takes exactly {sorted(ROLLBACK_FIELDS)}")
    active = [a for a in adoptions(journal) if a["capability_id"] == body["capability_id"]
              and a["configuration"] == body["configuration"] and a["state"] != "ROLLED_BACK"]
    _need(active, f"{body['configuration']} is not adopted for {body['capability_id']}")
    _end(journal, active[-1], now, by="founder command", why="the founder signed the rollback",
         command_digest=command_digest)
    return {"capability_id": body["capability_id"], "configuration": active[-1]["incumbent"], "rolled_back": True}


def _end(journal, a: dict, now, *, by: str, why: str, **extra) -> None:
    from greg.journal import iso
    journal.record("configuration.rolled_back", {
        "adoption": a["adoption"], "capability_id": a["capability_id"], "configuration": a["configuration"],
        "to": a["incumbent"], "by": by, "why": why, "at": iso(now), **extra}, key=[a["adoption"], "rolled_back"])


# ------------------------------------------------------------------ the canary
def verdict(rule: dict, pairs: list[dict]) -> tuple[str, str] | None:
    """(KEEP or ROLL_BACK, why) under the rule the adoption recorded, or None while it is undecided."""
    from .evolution import sign_test
    pairs = pairs[:rule["pairs"]]
    loss = [(math.inf if p["adopted_loss"] is None else p["adopted_loss"],
             math.inf if p["incumbent_loss"] is None else p["incumbent_loss"]) for p in pairs]
    if any(math.isinf(adopted) for adopted, _ in loss):
        return "ROLL_BACK", "the adopted configuration gave a wrong answer on a later case"
    if len(pairs) < rule["pairs"]:
        return None
    wins, losses = sum(a < i - 1e-12 for a, i in loss), sum(i < a - 1e-12 for a, i in loss)
    adopted, incumbent = statistics.fmean(a for a, _ in loss), statistics.fmean(i for _, i in loss)
    text = f"{wins} wins, {losses} losses in {len(pairs)} pairs; mean loss {adopted:.6g} against {incumbent:.6g}"
    harmed = adopted > incumbent + 1e-12 or sign_test(losses, wins) < rule["harm_alpha"]
    return ("ROLL_BACK" if harmed else "KEEP"), text


def _later_data(journal, ledger, a: dict) -> list[tuple[str, dict]]:
    """(receipt, data) of each mission case this adoption answered, in ledger order. The data is the signed mission's
    own; a request whose data came from an earlier action's output is not in the mission, and is not a case."""
    signed: dict[str, dict] = {}

    def walk(value):
        if isinstance(value, dict):
            if isinstance(value.get("data"), dict):
                signed.setdefault(digest(value["data"]), value["data"])
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
    out = []
    for record in ledger.by_type("receipt"):
        output = (record.payload.get("result") or {}).get("output")
        if not isinstance(output, dict):
            continue
        for r in (output, output.get("selected_receipt"), *(output.get("receipts") or ())):
            proof = r.get("proof_artifact") if isinstance(r, dict) else None
            if isinstance(proof, dict) and (proof.get("configuration") or {}).get("adoption") == a["adoption"] \
                    and proof["configuration"].get("digest") == a["configuration"]:
                if not signed:
                    for e in journal.replay("mission.registered"):
                        walk(e.payload.get("spec"))
                if proof.get("inputs_digest") in signed:
                    out.append((record.hash, signed[proof["inputs_digest"]]))
    return out


def _measure(a: dict, visible: dict, truth: dict) -> dict:
    """Both configurations on one case, each in the P8 sandbox runner's own isolated process, by the cycle's loss."""
    from . import evolution as E
    spec = E.TARGET_SPECS[a["target"]]()
    evaluator = E.SealedEvaluator({"case": {"data": visible, "truth": truth}}, spec.score)
    out = {}
    for name, config in (("adopted_loss", a["config"]), ("incumbent_loss", a["incumbent_config"])):
        ran = E.run_candidate(spec.target(), config, evaluator.problems(), require_confinement=False,
                              timeout=RUN_SECONDS)
        loss = evaluator.losses(ran["outputs"])["case"]
        out[name] = None if math.isinf(loss) else loss             # None is a wrong answer: JSON carries no infinity
    return out


def settle(journal, ledger, now) -> None:
    """Measure the canary cases that arrived, at most PAIRS_PER_TICK, and apply the pre-declared rule. Idempotent; a
    body stopped anywhere in it continues from the recorded facts."""
    from greg.journal import iso
    from .evolution import EvolutionError
    for a in adoptions(journal):
        if a["state"] == "CANARY" and not _lapsed(a):
            seen, ran = {p["case"] for p in a["pairs"] + a["unmeasured"]} | set(a["cycle_items"]), 0
            for receipt, data in _later_data(journal, ledger, a):
                if ran == PAIRS_PER_TICK or verdict(a["canary"], a["pairs"]):
                    break
                case = LATER_CASES[a["target"]][0](data)
                if case is None or case[0] in seen:
                    continue
                seen.add(case[0])
                ran += 1
                fact = {"adoption": a["adoption"], "case": case[0], "receipt": receipt,
                        "adopted": a["configuration"], "incumbent": a["incumbent"], "at": iso(now)}
                try:
                    fact.update(_measure(a, case[1], case[2]))
                except (EvolutionError, OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
                    fact["unmeasured"] = f"{type(exc).__name__}: {str(exc)[:300]}"      # shown; never a pair
                journal.record("configuration.canary_pair", fact, key=[a["adoption"], case[0]])
                a["unmeasured" if "unmeasured" in fact else "pairs"].append(fact)
            decided = verdict(a["canary"], a["pairs"])
            if decided and decided[0] == "KEEP":
                journal.record("configuration.kept", {"adoption": a["adoption"], "configuration": a["configuration"],
                                                      "why": decided[1], "at": iso(now)}, key=[a["adoption"], "kept"])
            elif decided:
                _end(journal, a, now, by="canary rule", why=decided[1])
                a.update(state="ROLLED_BACK", ended={"by": "canary rule", "why": decided[1]})
        if a["state"] == "ROLLED_BACK" and a["ended"]["by"] == "canary rule":
            _tell(journal, a, now)


def _tell(journal, a: dict, now) -> None:
    """The automatic rollback in front of the founder, once; the answer is only recorded (greg/asks.py)."""
    from greg import asks
    from greg.journal import iso
    request_id = "configuration-" + digest({"adoption": a["adoption"]})[7:31]
    if journal.retained("decision.requested", request_id) is not None:
        return
    asks.record(journal, {
        "request_id": request_id, "kind": "CAPABILITY_DISPOSITION", "mission_id": None, "action_id": None,
        "scope_digest": a["adoption"], "capability_id": a["capability_id"],
        "why_now": f"the configuration you adopted for {a['capability_id']} ({a['configuration']}) failed its canary: "
                   f"{a['ended']['why']}. {a['incumbent']} answers again",
        "recommendation": "REGRESS: keep the incumbent configuration; nothing more is needed",
        "alternatives": ["keep the incumbent (costs nothing)", "sign the adoption again: a new canary starts"],
        "evidence": {"record": a["record"], "pairs": len(a["pairs"])},
        "authority_requested": {"command": None, "spend": "none"},
        "consequence_of_no_response": "nothing changes: the incumbent configuration stays in force",
        "created_at": iso(now), "reality_status": "RECORDED_LOCAL_MESSAGE"})


def summary(journal) -> list[dict]:
    """Each adoption as the founder reads it (``greg status``, the morning report)."""
    return [{"capability_id": a["capability_id"], "configuration": a["configuration"], "incumbent": a["incumbent"],
             "state": "LAPSED" if a["state"] != "ROLLED_BACK" and _lapsed(a) else a["state"],
             "record": a["record"], "adopted_at": a["adopted_at"], "canary_pairs": len(a["pairs"]),
             "canary_needs": a["canary"]["pairs"], "unmeasured_cases": len(a["unmeasured"]),
             "ended": a["ended"] and {k: a["ended"].get(k) for k in ("by", "why", "at")}} for a in adoptions(journal)]
