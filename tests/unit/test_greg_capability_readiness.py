"""Directive section 32 (MU-B): the governed capability contract and the KNOWN..VERIFIED readiness ladder.

Every rung is computed from evidence the body retains (manifest, host availability, secret handle NAMES, attachment
state, founder-signed light cones, Gate receipts, the separate appraiser's verdict). The fake journal below holds only
records of the shapes greg/missions.py, greg/body.py and greg/genesis.py write; the sandbox test over a real body is
tests/integration/test_greg_mission_control_readiness.py.
"""
import json
from dataclasses import replace
from types import SimpleNamespace

from greg.capabilities import (BUILTINS, CONTRACT_FIELDS, READINESS, CapabilityManifest, capability_readiness,
                               governed_contract, readiness_evidence, readiness_summary)
from greg.sop import REQUIRED_CHECKS
from tests.greg_fixtures import horizon


class Journal:
    """``replay(prefix)`` over (kind, payload) pairs, as greg.journal.Journal answers it."""

    def __init__(self, *records):
        self.events = [SimpleNamespace(type="greg." + k, payload=p, event_id=f"e{i}") for i, (k, p) in enumerate(records)]

    def replay(self, prefix=""):
        return [e for e in self.events if e.type.startswith("greg." + prefix)]


def manifest(**kw) -> CapabilityManifest:
    base = BUILTINS["fs.write"][0]
    return replace(base, **kw)


def cone(mission_id, capabilities, ceiling="internal_write", until=None):
    return ("mission.registered", {"mission_id": mission_id, "spec": {"mission_id": mission_id, "light_cone": {
        "capabilities": capabilities, "max_consequence_class": ceiling, "horizon": until or horizon()}}})


def appraised(mission_id, verdict):
    """A closure and the separate appraisal of it, as the body writes them."""
    return (("mission.achieved", {"mission_id": mission_id}),
            ("mission.appraised", {"mission_id": mission_id, "verdict": verdict,
                                   "checks": {k: verdict != "REFUTED" for k in REQUIRED_CHECKS}}))


def ladder(m, journal, *, state="ATTACHED", health="available", held=()):
    return capability_readiness(m, state=state, health=health, held_handles=held, evidence=readiness_evidence(journal))


def test_every_catalog_capability_exposes_the_governed_contract():
    """S32.A1: each connected capability exposes section 32's fields, health, failure state and limitations included."""
    assert CONTRACT_FIELDS[:4] == ("id", "version", "provider", "function")
    for word in ("health", "failure_state", "limitations", "authority_ceiling", "rollback", "credentials"):
        assert word in CONTRACT_FIELDS
    for cid, (m, _) in sorted(BUILTINS.items()):
        ok, why = m.available()
        c = governed_contract(m, state="ATTACHED")
        assert tuple(c) == CONTRACT_FIELDS, cid
        assert c["id"] == cid and c["health"] == ("available" if ok else why)
        assert c["failure_state"]["state"] == ("NONE" if ok else "UNAVAILABLE") and c["failure_state"]["why"]
        assert c["limitations"] and all(isinstance(x, str) and x for x in c["limitations"]), cid
        assert any(x.startswith("fails as: ") for x in c["limitations"])
        assert [x["handle"] for x in c["credentials"]] == list(m.credentials)
        assert c["authority_ceiling"]["max_consequence_class"] == m.consequence_class
        assert c["authority_ceiling"]["grants"].startswith("none")
        for field in CONTRACT_FIELDS:
            assert c[field] not in (None, ""), (cid, field)


def test_contract_failure_state_names_quarantine_and_unavailability():
    m = manifest()
    q = governed_contract(m, state="QUARANTINED", failure={"why": "failed in service: boom", "incident": "sha256:i"})
    assert q["failure_state"] == {"state": "QUARANTINED", "why": "failed in service: boom", "incident": "sha256:i",
                                  "since": None}
    gone = governed_contract(m, state="ATTACHED", health="binary /x not installed or not executable")
    assert gone["failure_state"]["state"] == "UNAVAILABLE"
    assert "unavailable on this body: binary /x not installed or not executable" in gone["limitations"]
    own = governed_contract(replace(m, provenance={"limitations": ["writes UTF-8 text only"]}), state="ATTACHED")
    assert own["limitations"][0] == "writes UTF-8 text only"


def test_readiness_climbs_one_rung_per_kind_of_evidence():
    """S32.A2: KNOWN, INSTALLED, CREDENTIALLED, GRANTED, EXERCISED, VERIFIED, each computed from its own evidence."""
    m = manifest(credentials=("tok",))
    assert ladder(m, Journal(), health="binary /x not installed")["readiness"] == "KNOWN"
    r = ladder(m, Journal())
    assert r["readiness"] == "INSTALLED" and r["blocker"]["kind"] == "MISSING_CREDENTIAL"
    assert r["blocker"]["why"] == "handles not held: tok" and r["blocker"]["who_acts"] == "founder"
    assert ladder(m, Journal(), held=("tok",))["readiness"] == "CREDENTIALLED"
    j = Journal(cone("m:a", ["fs.*"]))
    r = ladder(m, j, held=("tok",))
    assert r["readiness"] == "GRANTED" and r["blocker"]["kind"] == "NEVER_EXERCISED" and r["grant_live_in"] == ["m:a"]
    done = ("mission.action", {"mission_id": "m:a", "capability": "fs.write", "status": "DONE", "receipt": "sha256:r"})
    j = Journal(cone("m:a", ["fs.*"]), done)
    r = ladder(m, j, held=("tok",))
    assert r["readiness"] == "EXERCISED" and r["blocker"]["kind"] == "UNVERIFIED"
    other = appraised("m:other", "VERIFIED")
    assert ladder(m, Journal(cone("m:a", ["fs.*"]), done, *other), held=("tok",))["readiness"] == "EXERCISED"
    for verdict in ("REFUTED", "UNAVAILABLE", "VERIFIED_UNMET"):
        bad = appraised("m:a", verdict)
        assert ladder(m, Journal(cone("m:a", ["fs.*"]), done, *bad), held=("tok",))["readiness"] == "EXERCISED"
    good = appraised("m:a", "VERIFIED")
    r = ladder(m, Journal(cone("m:a", ["fs.*"]), done, *good), held=("tok",))
    assert r["readiness"] == "VERIFIED" and r["blocker"] is None
    assert [x["rung"] for x in r["rungs"]] == list(READINESS) and all(x["counted"] for x in r["rungs"])


def test_a_rung_never_counts_above_a_missing_rung_and_its_evidence_stays_visible():
    m = manifest()
    history = Journal(cone("m:a", ["fs.write"]),
                      ("mission.action", {"mission_id": "m:a", "capability": "fs.write", "status": "DONE",
                                          "receipt": "sha256:r"}),
                      *appraised("m:a", "VERIFIED"))
    r = ladder(m, history, state="DETACHED")
    assert r["readiness"] == "CREDENTIALLED" and r["blocker"]["kind"] == "NOT_GRANTED"
    rungs = {x["rung"]: x for x in r["rungs"]}
    assert rungs["EXERCISED"]["evidence_present"] and not rungs["EXERCISED"]["counted"]
    assert rungs["VERIFIED"]["evidence_present"] and not rungs["VERIFIED"]["counted"]
    assert ladder(m, history, health="requires darwin; this body runs linux")["readiness"] == "KNOWN"


def test_grant_needs_attachment_a_signed_cone_and_its_ceiling():
    m = manifest()                                              # fs.write is internal_write
    assert ladder(m, Journal(cone("m:a", ["fs.write"], ceiling="read_only")))["blocker"]["kind"] == "NOT_GRANTED"
    assert ladder(m, Journal(cone("m:a", ["fs.read"])))["readiness"] == "CREDENTIALLED"
    assert ladder(m, Journal(cone("m:a", ["fs.write"])), state="VERIFIED")["readiness"] == "CREDENTIALLED"
    expired = ladder(m, Journal(cone("m:a", ["fs.write"], until="2020-01-01T00:00:00Z")))
    assert expired["readiness"] == "GRANTED" and expired["grant_live_in"] == []   # the signed grant is the record


def test_receipts_and_only_receipts_count_as_exercise():
    m = manifest()
    base = [cone("m:a", ["fs.write"])]
    for record in (("mission.action", {"mission_id": "m:a", "capability": "fs.write", "status": "DONE", "receipt": None}),
                   ("mission.action", {"mission_id": "m:a", "capability": "fs.write", "status": "UNCERTAIN",
                                       "receipt": "sha256:r"}),
                   ("mission.action", {"mission_id": "m:a", "capability": "fs.write",
                                       "status": "RECONCILED_NOT_EXECUTED", "receipt": None}),
                   ("mission.action", {"mission_id": "m:a", "capability": "fs.read", "status": "DONE",
                                       "receipt": "sha256:r"})):
        assert ladder(m, Journal(*base, record))["readiness"] == "GRANTED", record
    sensor = ("mission.observed", {"mission_id": "m:a", "check_id": "c", "passed": False, "capability": "fs.write",
                                   "receipt": "sha256:o"})
    assert ladder(m, Journal(*base, sensor))["readiness"] == "EXERCISED"


def test_quarantine_is_a_typed_blocker_with_its_incident():
    m = manifest()
    j = Journal(cone("m:a", ["fs.write"]),
                ("capability.state", {"capability_id": "fs.write", "state": "QUARANTINED", "why": "failed in service: x",
                                      "incident": "sha256:inc"}))
    r = ladder(m, j, state="QUARANTINED")
    assert r["blocker"]["kind"] == "QUARANTINED" and "sha256:inc" in r["blocker"]["why"]
    assert readiness_evidence(j)["failures"]["fs.write"]["incident"] == "sha256:inc"


def test_success_is_verified_capabilities_never_a_raw_tool_count():
    """S32.A2: 'Do not count raw number of tools as success.'"""
    m = manifest()
    known = [ladder(replace(m, capability_id=f"tool.{i}"), Journal()) for i in range(40)]
    s = readiness_summary(known)
    assert s["success"] == 0 and s["at_least"]["KNOWN"] == 40 and s["success_rung"] == "VERIFIED"
    verified = ladder(m, Journal(cone("m:a", ["fs.write"]),
                                 ("mission.action", {"mission_id": "m:a", "capability": "fs.write", "status": "DONE",
                                                     "receipt": "sha256:r"}),
                                 *appraised("m:a", "VERIFIED")))
    more = readiness_summary(known + known + [verified])
    assert more["success"] == 1 and more["at"]["VERIFIED"] == 1 and more["at_least"]["KNOWN"] == 81
    assert sum(more["at"].values()) == 81


def test_credential_values_never_enter_the_contract_or_the_ladder(tmp_path):
    from greg.capabilities import SecretBroker
    broker = SecretBroker(tmp_path / "secrets.json")          # the body's mode-0600 file backend
    secret = "ghp_value-that-must-never-be-shown"
    broker.put("github_token", secret)
    m = BUILTINS["github.pulls"][0]
    names = broker.names()
    c = governed_contract(m, state="ATTACHED", held_handles=names)
    r = capability_readiness(m, state="ATTACHED", held_handles=names, evidence=readiness_evidence(Journal()))
    assert c["credentials"] == [{"handle": "github_token", "held": True}]
    assert r["rungs"][2]["evidence"] == "handles held: github_token"
    assert secret not in json.dumps([c, r], default=str)


def test_an_abandoned_or_superseded_mission_is_never_a_live_grant():
    """Review of MU-B: a founder LIFECYCLE command that ends a mission withdraws its cone. GRANTED keeps the signed
    record (so the rungs above it stay computable), but grant_live_in never lists an ended mission."""
    m = manifest()
    for state in ("ABANDONED", "SUPERSEDED"):
        j = Journal(cone("m:a", ["fs.write"]), ("mission.lifecycle", {"mission_id": "m:a", "state": state}))
        r = ladder(m, j)
        assert r["readiness"] == "GRANTED" and r["grant_live_in"] == [], state
        assert "0 live" in r["rungs"][3]["evidence"]
    paused = Journal(cone("m:a", ["fs.write"]), ("mission.lifecycle", {"mission_id": "m:a", "state": "PAUSED"}))
    assert ladder(m, paused)["grant_live_in"] == ["m:a"]
    other = Journal(cone("m:a", ["fs.write"]), cone("m:b", ["fs.*"]),
                    ("mission.lifecycle", {"mission_id": "m:a", "state": "ABANDONED"}))
    assert ladder(m, other)["grant_live_in"] == ["m:b"]
