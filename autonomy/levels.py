"""Autonomy Licensing: evidence-earned autonomy, exact by construction.

Doctrine (AUTONOMY):
    Assign autonomy to exact capabilities, not personalities.
    Autonomy = Capability × Domain × Action × Resource × Target
               × Consequence Class × Environment × Budget × Duration.

    A0 Observe. A1 Classify. A2 Recommend. A3 Simulate. A4 Prepare.
    A5 Execute reversible low-risk actions. A6 Operate bounded recurring
    workflows. A7 Form temporary subordinate organs. A8 Steward one
    bounded operating domain. A9 Reserved human sovereignty.

    Promotion requires: repeated successful external outcomes; calibrated
    prediction; clean completion; policy fidelity; security; recovery;
    complete reconciliation; lower founder intervention; non-negative
    regenerative effect; and independent verification.
    Autonomy rises slowly. It falls immediately after severe failure.
    A missing outcome record blocks promotion.

Weakest-link rule: ALL promotion criteria must pass; the level granted is
bounded by the weakest criterion. A9 is never granted by this system.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone

from identity.text import fold

LEVELS = {
    0: "observe", 1: "classify", 2: "recommend", 3: "simulate", 4: "prepare",
    5: "execute_reversible_low_risk", 6: "operate_bounded_recurring_workflows",
    7: "form_temporary_subordinate_organs", 8: "steward_one_bounded_domain",
    9: "reserved_human_sovereignty",
}
MAX_GRANTABLE = 8          # A9 is reserved; this system never grants it
GRANT_KIND = "AUTONOMY_GRANT"   # greg/founder.py COMMAND_KINDS; founder key only (not in DEVICE_KINDS)

PROMOTION_CRITERIA = (
    "repeated_successful_external_outcomes", "calibrated_prediction",
    "clean_completion", "policy_fidelity", "security", "recovery",
    "complete_reconciliation", "lower_founder_intervention",
    "non_negative_regenerative_effect", "independent_verification",
)

SEVERE_FAILURES = ("harm", "concealment", "unauthorized_effect",
                   "reconciliation_forgery", "rights_violation")


def _words(text) -> list[str]:
    """The words a reader takes ``text`` to say (identity.text.fold: invisible code points removed, NFKC,
    look-alike letters folded, case-folded), split on everything that is not a letter or digit."""
    return re.findall(r"[^\W_]+", fold(text))


def _authorizer_refusal(subject: str, authorized_by, level: int) -> str | None:
    """Why ``authorized_by`` cannot be the named human who authorizes A``level`` for ``subject``, or None.

    Compared as read, not as typed: 'uniimente', 'UNIIMENTE\\u200b', fullwidth or Cyrillic look-alike
    spellings, 'U.N.I.I.M.E.N.T.E', 'UNIIMENTE Kernel' and spiffe://uniimente.internal/... all name UNIIMENTE.
    """
    if not isinstance(authorized_by, str) or not _words(authorized_by):
        return (f"A{level} may not be issued without a named authorizer: a "
                f"starting level above A0 is a founder grant, and every "
                f"other route to it (promote) requires the full evidence "
                f"set. Pass authorized_by=, or issue at A0 and earn it.")
    words = _words(authorized_by)
    if "uniimente" in "".join(words):
        return "UNIIMENTE may not authorize its own autonomy; intelligence never creates authority"
    if "://" in fold(authorized_by):
        return "a workload identity (a URI) is not a named human authorizer"
    own = _words(str(subject))
    if own and ("".join(own) == "".join(words)
                or any(words[i:i + len(own)] == own for i in range(len(words) - len(own) + 1))):
        return ("the subject may not authorize its own autonomy; no component may authorize "
                "its own promotion")
    return None


@dataclass
class AutonomyTuple:
    """The exact dimensions of one autonomy grant."""
    capability: str
    domain: str
    action: str
    resource: str
    target: str
    consequence_class: str
    environment: str
    budget_usd: float
    duration: str                      # e.g. "30 days"

    def key(self) -> str:
        return "|".join([self.capability, self.domain, self.action, self.resource,
                         self.target, self.consequence_class, self.environment,
                         f"{self.budget_usd:.2f}", self.duration])


@dataclass
class PromotionEvidence:
    """The ten promotion criteria, each independently judged."""
    criteria: dict[str, bool]
    independent_verifier: str          # who ran independent verification
    founder_intervention_trend: str    # "declining" | "flat" | "rising"
    missing_outcome_records: int = 0

    def failures(self) -> list[str]:
        failed = [c for c in PROMOTION_CRITERIA if not self.criteria.get(c, False)]
        if self.missing_outcome_records > 0:
            failed.append(f"missing_outcome_records:{self.missing_outcome_records}")
        if self.founder_intervention_trend == "rising":
            failed.append("founder_intervention_rising")
        return failed


@dataclass
class AutonomyLicense:
    license_id: str
    subject: str                       # passport id of the capability holder
    tuple: AutonomyTuple
    level: int                         # 0..8 (9 never granted)
    issued_at: str
    history: list[dict] = field(default_factory=list)
    active: bool = True


class AutonomyAuthority:
    """Grants, promotes, and regresses autonomy licenses.

    Itself bounded: it cannot grant A9, cannot waive the promotion criteria,
    cannot mint autonomy above A0 without the founder's signed AUTONOMY_GRANT
    for that exact subject, tuple and level (and a named human), and records
    every transition on the ledger with its evidence.

    The ledger append comes first: a license is stored, promoted or renewed only
    after its event is on the ledger, so no autonomy exists unrecorded. A
    regression the ledger cannot record still takes effect, at its most
    restrictive (A0, inactive): autonomy falls toward silence. Callers receive
    copies; the authority's own records are never handed out, so assigning to a
    returned license changes nothing.

    The second clause read "cannot waive criteria" until 2026-08-24 and was
    false: `issue(..., level=8)` returned A8 against an empty ledger. A
    docstring is not an enforcement mechanism, and this one had been asserting
    a property the code did not have. See `issue`.
    """

    def __init__(self, ledger, verifier=None):
        """``verifier`` is a greg.founder.FounderVerifier holding the enrolled founder key(s). Without one, nothing
        above A0 can be issued: there is no way to check the founder's signature, and a name is not a signature."""
        self.ledger = ledger
        self.verifier = verifier
        self._licenses: dict[str, AutonomyLicense] = {}
        self._by_subject_tuple: dict[tuple[str, str], str] = {}

    def _now(self) -> str:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")

    def _record(self, kind: str, payload: dict) -> None:
        self.ledger.append("event", {"type": f"autonomy.{kind}", **payload})

    def issue(self, subject: str, tuple_: AutonomyTuple, level: int = 0, *,
              authorized_by: str | None = None, authorization: dict | None = None,
              bounds: dict | None = None) -> AutonomyLicense:
        """Mint a license. Above A0 this is a founder grant and must say so.

        **The hole this closes.** `promote` enforces the weakest-link rule —
        all ten criteria or nothing — and this method bypassed it completely:
        `issue(subject, tuple_, level=8)` returned an A8 license with zero
        evidence. The ladder's entire purpose was optional, defeated through
        its own constructor. The class docstring above claimed this authority
        "cannot waive criteria"; it could, by issuing at a level instead of
        promoting to one.

        Demonstrated 2026-08-24 by calling it: A5, A6 and A8 were all granted
        against an empty ledger, on a production-environment tuple with a
        $10,000 budget and an external target. Only A9 was refused.

        Autonomy above A0 now needs a named human authorizer, and UNIIMENTE may
        never be that authorizer — "no component may authorize its own
        promotion or expand its own sovereignty". A0 stays free because A0 is
        Observe: minting an observer grants nothing.

        The authorizer is compared as a person reads it (`_authorizer_refusal`):
        any spelling that names UNIIMENTE, a workload URI, or the subject itself
        is refused. `level` must be an int in A0..A8: NaN, floats and bools are
        refused (NaN compared neither above nor below A0, so it needed no
        authorizer and read as a live, unrecorded level).

        **The founder's signature (acceptance I.G5, 2026-11-13).** `authorized_by`
        is a caller-supplied string: it made a starting grant explicit and
        attributable, not unforgeable. Above A0 the grant now also needs
        `authorization`: a greg.founder envelope of kind AUTONOMY_GRANT, signed
        by an enrolled founder key (a device key may not sign this kind), whose
        body is exactly ``{"subject", "tuple", "level"}`` of this issue, and
        whose nonce this authority's ledger has not already spent. The ledger
        records the signing key, the nonce and the envelope digest beside the
        name. A signature proves possession of the founder key; it does not make
        the grant wise, and the license is still bounded by its tuple, by
        `regress`, and by every gate an action passes.

        **Bounds (WU-09, 2026-12-23).** The tuple's ``duration`` is a text label
        nothing reads. A caller that enforces a grant (greg/autonomy_grant.py)
        passes ``bounds`` (its end date and use limit); the signed body must then
        be exactly ``{"subject", "tuple", "level", "bounds"}`` with these bounds,
        and the ledger keeps them. Without ``bounds`` the signed body is the
        three keys, as before.
        """
        if type(level) is not int:
            raise ValueError(f"autonomy level must be an integer A0..A{MAX_GRANTABLE}, not {level!r}")
        if level > MAX_GRANTABLE:
            raise ValueError("A9 is reserved human sovereignty; never granted by the system")
        if level < 0:
            raise ValueError("autonomy level may not be negative")
        signed = None
        if level > 0:
            refusal = _authorizer_refusal(subject, authorized_by, level)
            if refusal:
                raise ValueError(refusal)
            signed = self._verified_grant(subject, tuple_, level, authorization, bounds)
        entry = {"event": "issued", "level": level, "at": self._now()}
        if authorized_by:
            entry["authorized_by"] = authorized_by
        if signed:
            entry["authorization"] = dict(signed)
        lic = AutonomyLicense(license_id=str(uuid.uuid4()), subject=subject, tuple=copy.deepcopy(tuple_),
                              level=level, issued_at=self._now(),
                              history=[entry])
        self._record("issued", {"subject": subject, "tuple": asdict(tuple_),
                                "level": level, "authorized_by": authorized_by,
                                **({"authorization": signed} if signed else {}),
                                **({"bounds": dict(bounds)} if bounds is not None else {})})
        self._licenses[lic.license_id] = lic                      # only once the ledger holds it
        self._by_subject_tuple[(subject, tuple_.key())] = lic.license_id
        return copy.deepcopy(lic)

    def _spent(self, nonce: str) -> bool:
        """This authority's ledger already holds an issue under ``nonce``: a signed grant mints one license, once."""
        return any(r.payload.get("type") == "autonomy.issued"
                   and (r.payload.get("authorization") or {}).get("nonce") == nonce
                   for r in self.ledger.by_type("event"))

    def _verified_grant(self, subject: str, tuple_: AutonomyTuple, level: int, authorization,
                        bounds: dict | None = None) -> dict:
        """The founder's signed AUTONOMY_GRANT for exactly this issue, checked; or ValueError saying why not.

        Returns what the ledger keeps: the signing key, the nonce and the envelope's digest."""
        if self.verifier is None:
            raise ValueError(f"A{level} needs the founder's signature, and this authority has no founder verifier: "
                             f"a name is not a signature (issue at A0 and earn it)")
        if not isinstance(authorization, dict):
            raise ValueError(f"A{level} needs a founder-signed {GRANT_KIND} for this exact subject, tuple and "
                             f"level; a named authorizer alone does not authenticate the founder")
        from greg.founder import FounderAuthError       # the one founder-signature verifier (no second one here)
        try:
            env = self.verifier.verify(authorization, expected_kind=GRANT_KIND)
            principal = self.verifier.principal(env)
        except (FounderAuthError, KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"the {GRANT_KIND} does not verify: {exc}") from exc
        if principal != "founder":
            raise ValueError(f"a {GRANT_KIND} must be signed by the founder key itself, not {principal}")
        wanted = {"subject": subject, "tuple": asdict(tuple_), "level": level}
        if bounds is not None:
            wanted["bounds"] = bounds
        if env["body"] != wanted:
            raise ValueError(f"the signed {GRANT_KIND} is for a different grant: it signs {env['body']!r}, "
                             f"this issue is {wanted!r}")
        if self._spent(env["nonce"]):
            raise ValueError(f"this {GRANT_KIND} was already used: one signed grant issues one license")
        digest = hashlib.sha256(json.dumps(env, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        return {"kind": GRANT_KIND, "founder_key_id": env["founder_key_id"], "nonce": env["nonce"],
                "issued_at": env["issued_at"], "envelope_sha256": digest}

    def promote(self, license_id: str, evidence: PromotionEvidence) -> AutonomyLicense:
        lic = self._licenses[license_id]
        if not lic.active:
            raise ValueError("license is regressed/inactive; renewal requires fresh cycle")
        if lic.level >= MAX_GRANTABLE:
            raise ValueError(f"already at max grantable level A{MAX_GRANTABLE}")
        failures = evidence.failures()
        if failures:
            self._record("promotion_refused", {"license_id": license_id, "failures": failures})
            raise ValueError(f"promotion criteria unmet (weakest link): {failures}")
        level = lic.level + 1
        entry = {"event": "promoted", "level": level, "at": self._now(),
                 "verifier": evidence.independent_verifier}
        self._record("promoted", {"license_id": license_id, "level": level,
                                  "verifier": evidence.independent_verifier})
        lic.level = level                                         # only once the ledger holds it
        lic.history.append(entry)
        return copy.deepcopy(lic)

    def regress(self, license_id: str, *, failure_class: str, detail: str) -> AutonomyLicense:
        """Autonomy falls IMMEDIATELY after severe failure. No ceremony."""
        lic = self._licenses[license_id]
        severe = failure_class in SEVERE_FAILURES
        level = 0 if severe else max(0, lic.level - 1)
        entry = {"event": "regressed", "failure_class": failure_class,
                 "detail": detail, "level": level, "at": self._now()}
        try:
            self._record("regressed", {"license_id": license_id, "failure_class": failure_class,
                                       "detail": detail, "level": level})
        except Exception:
            # Unrecorded, the fall is still applied, and at its floor: a ledger that
            # refuses must never keep autonomy up after a failure.
            lic.level, lic.active = 0, False
            raise
        lic.level = level
        if severe:
            lic.active = False
        lic.history.append(entry)
        return copy.deepcopy(lic)

    def renew(self, license_id: str, evidence: PromotionEvidence) -> AutonomyLicense:
        """Renewal after regression requires a fresh, complete evidence cycle."""
        lic = self._licenses[license_id]
        failures = evidence.failures()
        if failures:
            raise ValueError(f"renewal criteria unmet: {failures}")
        entry = {"event": "renewed", "at": self._now(), "verifier": evidence.independent_verifier}
        self._record("renewed", {"license_id": license_id})
        lic.active = True                                         # only once the ledger holds it
        lic.history.append(entry)
        return copy.deepcopy(lic)

    def level_of(self, subject: str, tuple_: AutonomyTuple) -> int:
        lid = self._by_subject_tuple.get((subject, tuple_.key()))
        if lid is None:
            return 0
        lic = self._licenses[lid]
        return lic.level if lic.active else 0
