"""Contract-version adapter: DALEOBANKS ContextPacket -> canonical ContextPacket
(contracts/context-packet.schema.json).

Source: DALEOBANKS ``db.models.ContextPacket`` as ``services/context_packet.build_packet`` (and its
``from_mention`` / ``from_dm`` / ``from_timeline_post`` / ``from_trend`` / ``from_self_signal`` wrappers) builds
it, in dict form: ``dataclasses.asdict(packet)`` (``created_at`` a timezone-aware ``datetime``) or that dict
encoded as JSON (``created_at`` an RFC 3339 string). DALEOBANKS defines no wire schema for it and does not send
it over the bridge today; it lives inside the organ (``runner.py`` builds packets from mentions and DMs).

Doctrine (ADAPTERS, Final Build Order section 8): declared field mapping, declared loss and additions, declared
assumptions. A required canonical field the packet cannot supply comes back as an explicit unresolved field;
``resolve()`` completes it only with an attributed institutional identity. Nothing is fabricated.

Identity rule: the canonical ContextPacket has no author field. ``adapt`` takes the transport identity, refuses
any producer but DALEOBANKS, and records it on the result. The packet's own ``provenance.trust`` is a claim the
payload makes about itself and is dropped; trust for experience comes only from a verified transport
(``egregore/organ_signals.py``).

Schema-shape mismatches this adapter bridges (GOAL_GRAVITY section 4):

* ``source``: DALEOBANKS names the sensor (mention, dm, timeline, trend, article, self_signal); the kernel enum
  names the platform (x, feedly, ..., manual, other).
* ``risk``: DALEOBANKS carries an injection risk number in [0, 1]; the kernel carries a low/medium/high band.
* ``stakes`` / ``incentives``: DALEOBANKS carries one string each; the kernel carries arrays.
* ``provenance``: DALEOBANKS carries ``{trust, injection_patterns, vault_id}``; the kernel requires
  ``{evidence_refs: [sha256...], sanitized: true}``.

Validation: ``context-packet`` is not in the boundary allowlist of ``adapters/contract_validation.py``.
Registering it there changes what pinned organs admit, which is the boundary owners' decision, so this module
validates kernel-side with the same strict loader, the Draft 2020-12 meta-check and the same refusal when a
format implementation (``date-time`` needs ``rfc3339-validator``) is unavailable.

Source contract:  DALEOBANKS db/models.py ContextPacket (no schema file)
Dest contract:    contracts/context-packet.schema.json
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from importlib.resources import files

from jsonschema import Draft202012Validator, FormatChecker

from adapters.contract_validation import strict_json
from adapters.daleobanks_opportunity import SPIFFE_BY_TRANSPORT_IDENTITY, AdapterError

CONTRACT_FILE = "context-packet.schema.json"
PRODUCER = "daleobanks"

# Every field of db.models.ContextPacket, and every key build_packet writes into its provenance.
SOURCE_FIELDS = ("id", "source", "raw_ref", "actor", "topic", "text", "claims", "stakes", "incentives",
                 "human_cost", "system_failure", "evidence_needed", "risk", "recommended_action", "confidence",
                 "provenance", "created_at")
PROVENANCE_FIELDS = ("trust", "injection_patterns", "vault_id")

# DALEOBANKS sensor -> kernel source enum. Platform is inferred from DALEOBANKS's sensor wiring (see ASSUMPTIONS);
# a sensor with no platform on record maps to "other", never to a guessed platform.
SOURCE_MAP = {"mention": "x", "dm": "x", "timeline": "x", "self_signal": "manual", "trend": "other", "article": "other"}
STAKES_LEVELS = ("low", "medium", "high")
# DALEOBANKS's own injection line: runner.py flags packet.risk >= 0.4 as injection_suspect, InstinctEngine blocks at
# injection_risk >= 0.4, PromptFirewall.is_doctrine_safe requires risk < 0.4.
INJECTION_THRESHOLD = 0.4

# DALEOBANKS services/prompt_firewall.py: the characters sanitize() strips and the role markers it neutralizes. The
# adapter does not sanitize; it re-checks the organ's own invariant on every string it carries forward.
_INVISIBLE_RE = re.compile("[​-‏⁠﻿‪-‮⁦-⁩\x00-\x08\x0b\x0c\x0e-\x1f]")
_ROLE_MARKER_RE = re.compile(r"(?im)^(\s*)(system|assistant|developer|tool)\s*:")

FIELD_MAPPING = {
    "packet_id": "id (UUID pass-through; a non-UUID id becomes a deterministic UUIDv5 in the context-packet namespace)",
    "source": "source via SOURCE_MAP: mention|dm|timeline -> x, self_signal -> manual, trend|article -> other; "
              "any other value refused",
    "raw_ref": "daleobanks:vault:<provenance.vault_id> (the raw vault record keeps text, raw_ref, actor, trust and "
               "injection patterns verbatim); else daleobanks:item:<raw_ref>; else UNRESOLVED",
    "actor": "actor (pass-through, string or null)",
    "topic": "topic (pass-through, string or null)",
    "claims": "claims (pass-through; build_packet extracts at most five sanitized sentences)",
    "stakes": "['level:<stakes>'] (DALEOBANKS reports a low|medium|high level, not a list of what is at stake)",
    "incentives": "[incentives] when DALEOBANKS matched an incentive marker; omitted when it matched none",
    "human_cost": "human_cost (pass-through: the first matched marker, or null)",
    "system_failure": "system_failure (pass-through: the first matched marker, or null)",
    "evidence_needed": "evidence_needed (pass-through)",
    "risk": "risk (injection risk in [0, 1]) banded: 0 -> low, above 0 and below 0.4 -> medium, 0.4 and above -> high",
    "recommended_action": "recommended_action when it is a kernel enum value; null -> UNRESOLVED (build_packet never "
                          "sets it); any other value refused",
    "confidence": "confidence (pass-through; build_packet computes 1 - 0.7 x injection risk)",
    "created_at": "created_at (timezone-aware datetime or RFC 3339 string, normalized to UTC); a time without a zone "
                  "-> UNRESOLVED",
    "provenance.evidence_refs": "[sha256 of the sanitized text] when text is non-empty, else []",
    "provenance.sanitized": "true when the packet carries DALEOBANKS's firewall scan record "
                            "(provenance.injection_patterns) and no carried string holds a character or role marker "
                            "the firewall removes; no scan record -> UNRESOLVED",
}
INFORMATION_LOST = (
    "text (the sanitized content): the kernel contract has no text field; its sha256 is kept in "
    "provenance.evidence_refs and the raw original stays in the DALEOBANKS vault named by raw_ref",
    "risk as a number: only its band survives",
    "source granularity: mention, dm and timeline all become x; trend and article become other",
    "raw_ref (the platform item id) when a vault id is present: the vault record stores it",
    "provenance.trust: a trust level the payload claims for itself; trust comes from verified transport only",
    "provenance.injection_patterns: their effect survives as the risk band; the vault record stores them",
    "the UTC offset of created_at when it was not UTC (the instant is kept)",
)
INFORMATION_ADDED = (
    "the daleobanks:vault: and daleobanks:item: namespaces on raw_ref",
    "the 'level:' tag on the single stakes element, so a level is never read as a description of what is at stake",
    "provenance.evidence_refs: the content address of the dropped sanitized text",
    "provenance.sanitized = true, asserted from build_packet's construction plus the residue check described above",
    "the risk band edges: 0, and DALEOBANKS's own 0.4 injection line",
    "the platform in source (see ASSUMPTIONS)",
    "a UUIDv5 packet_id when DALEOBANKS's id is not a UUID",
)
ASSUMPTIONS = (
    "mention, dm and timeline packets come from X: runner.py feeds from_mention and from_dm from services/x_client.py "
    "(get_mentions, get_dm_events), and get_home_timeline is the only timeline reader; a packet built from another "
    "platform would be misattributed, because DALEOBANKS does not carry the platform on the packet",
    "self_signal packets are operator-entered (the OPINION command), so the kernel source is manual",
    "confidence is DALEOBANKS's text-cleanliness score (1 - 0.7 x injection risk), carried as-is; it is not "
    "confidence in the claims, and the experience layer never raises belief confidence from it",
    "build_packet sanitizes all text before extracting claims; the adapter cannot re-run the organ's firewall and only "
    "re-checks the firewall's residue set on what it carries",
    "the input is the dict form of db.models.ContextPacket; its field set is fixed, so any other key is refused",
)


@dataclass
class ContextAdaptation:
    """The honest output of a translation attempt."""
    canonical: dict | None            # complete canonical ContextPacket, or None
    unresolved: list[str]             # canonical fields awaiting an authorized answer
    partial: dict                     # everything that did translate
    producer: str                     # spiffe id of the verified transport identity
    evidence_refs: list = field(default_factory=list)   # content address of the sanitized text (provenance.evidence_refs)
    mapping: dict = field(default_factory=lambda: dict(FIELD_MAPPING))
    information_lost: tuple = INFORMATION_LOST
    information_added: tuple = INFORMATION_ADDED
    assumptions: tuple = ASSUMPTIONS

    @property
    def resolved(self) -> bool:
        return self.canonical is not None


# ------------------------------------------------------------------ kernel-side schema validation

KERNEL_SIDE_SCHEMAS = frozenset({CONTRACT_FILE, "venture-assessment-1.2.proposed.schema.json"})


def _formats(node):
    if isinstance(node, dict):
        if "format" in node:
            yield node["format"]
        for value in node.values():
            yield from _formats(value)
    elif isinstance(node, list):
        for value in node:
            yield from _formats(value)


@lru_cache
def schema_validator(filename: str) -> Draft202012Validator:
    """Full-strength validator for a kernel contract the boundary allowlist does not register.

    Kernel-side only: it admits nothing at an organ boundary. Same rules as ``contract_validation.validator``:
    strict JSON, a Draft 2020-12 meta-check, and refusal when a format the schema uses has no implementation.
    """
    if filename not in KERNEL_SIDE_SCHEMAS:
        raise ValueError("unregistered kernel-side contract")
    schema = strict_json(files("contracts").joinpath(filename).read_bytes())
    Draft202012Validator.check_schema(schema)
    checker = FormatChecker()
    missing = set(_formats(schema)) - checker.checkers.keys()
    if missing:
        raise ValueError("required schema format implementation unavailable: " + ", ".join(sorted(missing)))
    return Draft202012Validator(schema, format_checker=checker)


def validate_kernel_side(payload: dict, filename: str) -> dict:
    try:
        json.dumps(payload, allow_nan=False)
        validator = schema_validator(filename)
    except (TypeError, ValueError) as exc:
        raise AdapterError(f"{filename}: {exc}") from exc
    errors = sorted(validator.iter_errors(payload), key=lambda e: str(list(e.path)))
    if errors:
        raise AdapterError(f"{filename}: {errors[0].message}")
    return payload


def validate_canonical(packet: dict) -> dict:
    return validate_kernel_side(packet, CONTRACT_FILE)


def recommended_actions() -> tuple[str, ...]:
    """The kernel enum, read from the contract itself (no second list to drift)."""
    try:
        return tuple(schema_validator(CONTRACT_FILE).schema["properties"]["recommended_action"]["enum"])
    except ValueError as exc:
        raise AdapterError(f"{CONTRACT_FILE}: {exc}") from exc


# ------------------------------------------------------------------ translation

def _uuid_for(packet_id) -> str:
    if not isinstance(packet_id, str) or not packet_id.strip() or len(packet_id) > 256:
        raise AdapterError("bounded nonempty packet id required")
    try:
        return str(uuid.UUID(packet_id))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://uniimente.internal/daleobanks-context-packet/{packet_id}"))


def _sha256(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _number(name: str, value) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= float(value) <= 1.0:
        raise AdapterError(f"{name} must be a number in [0, 1]")
    return float(value)


def _optional_text(name: str, value):
    if value is not None and not isinstance(value, str):
        raise AdapterError(f"{name} must be a string or null")
    return value


def risk_band(risk: float) -> str:
    if risk >= INJECTION_THRESHOLD:
        return "high"
    return "medium" if risk > 0.0 else "low"


def utc_time(value) -> str | None:
    """RFC 3339 UTC for a zoned time; None for a time without a zone. Anything else is refused."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as exc:
            raise AdapterError("created_at is not an ISO 8601 / RFC 3339 time") from exc
    if not isinstance(value, datetime):
        raise AdapterError("created_at must be a datetime or an RFC 3339 string")
    if value.tzinfo is None or value.utcoffset() is None:
        return None
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _unsanitized(strings) -> list[str]:
    return [s for s in strings if isinstance(s, str) and (_INVISIBLE_RE.search(s) or _ROLE_MARKER_RE.search(s))]


def _as_dict(packet) -> dict:
    if dataclasses.is_dataclass(packet) and not isinstance(packet, type):
        packet = dataclasses.asdict(packet)
    if not isinstance(packet, dict):
        raise AdapterError("a DALEOBANKS ContextPacket (dataclass or its dict form) is required")
    return packet


def adapt(packet, *, transport_identity: str) -> ContextAdaptation:
    """Translate a DALEOBANKS ContextPacket. Untranslatable required fields come back in ``unresolved``."""
    packet = _as_dict(packet)
    actions = recommended_actions()   # loads the full-strength validator first: fail closed on every path
    if transport_identity != PRODUCER:
        raise AdapterError(f"transport identity {transport_identity!r} is not DALEOBANKS; identity comes from "
                           "verified transport, never the payload, and only DALEOBANKS produces ContextPackets")
    extra = sorted(set(packet) - set(SOURCE_FIELDS))
    if extra:
        raise AdapterError(f"keys outside the DALEOBANKS ContextPacket refused: {extra}")
    absent = [f for f in SOURCE_FIELDS if f not in packet]
    if absent:
        raise AdapterError(f"DALEOBANKS ContextPacket fields missing: {absent}")
    provenance = packet["provenance"]
    if not isinstance(provenance, dict):
        raise AdapterError("provenance must be an object")
    extra = sorted(set(provenance) - set(PROVENANCE_FIELDS))
    if extra:
        raise AdapterError(f"provenance keys outside DALEOBANKS's build_packet refused: {extra}")

    source = packet["source"]
    if not isinstance(source, str) or source not in SOURCE_MAP:
        raise AdapterError(f"source {source!r} is not a DALEOBANKS sensor ({sorted(SOURCE_MAP)})")
    stakes = packet["stakes"]
    if stakes not in STAKES_LEVELS:
        raise AdapterError(f"stakes {stakes!r} is not a DALEOBANKS level {STAKES_LEVELS}")
    raw_ref = packet["raw_ref"]
    text = packet["text"]
    if not isinstance(raw_ref, str) or not isinstance(text, str):
        raise AdapterError("raw_ref and text must be strings")
    claims = packet["claims"]
    if not isinstance(claims, list) or not all(isinstance(c, str) for c in claims):
        raise AdapterError("claims must be a list of strings")
    actor = _optional_text("actor", packet["actor"])
    topic = _optional_text("topic", packet["topic"])
    incentives = _optional_text("incentives", packet["incentives"])
    human_cost = _optional_text("human_cost", packet["human_cost"])
    system_failure = _optional_text("system_failure", packet["system_failure"])
    if not isinstance(packet["evidence_needed"], bool):
        raise AdapterError("evidence_needed must be a boolean")
    risk = _number("risk", packet["risk"])
    confidence = _number("confidence", packet["confidence"])
    action = packet["recommended_action"]
    if action is not None and action not in actions:
        raise AdapterError(f"recommended_action {action!r} is not a kernel action {actions}")
    vault_id = _optional_text("provenance.vault_id", provenance.get("vault_id"))
    patterns = provenance.get("injection_patterns")
    if patterns is not None and (not isinstance(patterns, list) or not all(isinstance(p, str) for p in patterns)):
        raise AdapterError("provenance.injection_patterns must be a list of strings")
    _optional_text("provenance.trust", provenance.get("trust"))
    carried = [*claims, actor, topic, incentives, human_cost, system_failure, vault_id, raw_ref]   # refs too
    if _unsanitized(carried):
        raise AdapterError("a carried string holds characters or role markers DALEOBANKS's firewall removes; "
                           "an unsanitized packet is refused, never cleaned here")

    partial: dict = {
        "packet_id": _uuid_for(packet["id"]),
        "source": SOURCE_MAP[source],
        "actor": actor,
        "topic": topic,
        "claims": list(claims),
        "stakes": [f"level:{stakes}"],
        "human_cost": human_cost,
        "system_failure": system_failure,
        "evidence_needed": packet["evidence_needed"],
        "risk": risk_band(risk),
        "confidence": confidence,
    }
    if incentives is not None:
        partial["incentives"] = [incentives]
    if vault_id:
        partial["raw_ref"] = f"daleobanks:vault:{vault_id}"
    elif raw_ref:
        partial["raw_ref"] = f"daleobanks:item:{raw_ref}"
    if action is not None:
        partial["recommended_action"] = action
    created_at = utc_time(packet["created_at"])
    if created_at is not None:
        partial["created_at"] = created_at
    evidence_refs = [_sha256(text)] if text else []
    if patterns is not None:
        partial["provenance"] = {"evidence_refs": evidence_refs, "sanitized": True}

    unresolved = [f for f in ("raw_ref", "recommended_action", "created_at") if f not in partial]
    if "provenance" not in partial:
        unresolved.append("provenance.sanitized")
    producer = SPIFFE_BY_TRANSPORT_IDENTITY[PRODUCER]
    if unresolved:
        return ContextAdaptation(canonical=None, unresolved=unresolved, partial=partial, producer=producer,
                                 evidence_refs=evidence_refs)
    validate_canonical(partial)
    return ContextAdaptation(canonical=dict(partial), unresolved=[], partial=partial, producer=producer,
                             evidence_refs=evidence_refs)


def resolve(result: ContextAdaptation, answers: dict, *, resolved_by: str) -> dict:
    """Complete an unresolved translation with attributed answers. Only the named unresolved fields may be
    supplied; the resolver cannot rewrite what DALEOBANKS already said."""
    if not isinstance(result, ContextAdaptation):
        raise AdapterError("resolve takes a ContextAdaptation")
    if result.resolved:
        raise AdapterError("nothing to resolve; the packet is already canonical")
    if not isinstance(resolved_by, str) or not resolved_by.startswith("spiffe://uniimente.internal/"):
        raise AdapterError("resolution requires an institutional identity")
    extra = set(answers) - set(result.unresolved)
    if extra:
        raise AdapterError(f"answers outside the unresolved set refused: {sorted(extra)}")
    missing = [f for f in result.unresolved if answers.get(f) in (None, "")]
    if missing:
        raise AdapterError(f"unresolved fields still unanswered: {missing}")
    packet = dict(result.partial)
    for name, value in answers.items():
        if name == "provenance.sanitized":
            if value is not True:
                raise AdapterError("provenance.sanitized can only be attested true")
            packet["provenance"] = {"evidence_refs": list(result.evidence_refs), "sanitized": True}
        elif name == "created_at":
            normalized = utc_time(value)
            if normalized is None:
                raise AdapterError("created_at must carry a time zone")
            packet["created_at"] = normalized
        else:
            packet[name] = value
    validate_canonical(packet)
    from adapters.contract_validation import Resolved
    return Resolved(packet, {name.split(".", 1)[0]: resolved_by for name in answers})
