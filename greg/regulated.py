"""Regulated-domain screen before closure (directive section 43, "escalation to licensed professionals").

A founder-signed mission whose own words name a regulated deliverable (a lease agreement, a tax return, a
diagnosis, a securities offering, a stamped structural plan, audited statements) is not closed on GREG's checks
alone. ``screen`` reads the mission's declared words and the names of the deliverables its checks read, and
reports, per domain, whether a ``professional.<field>`` step of the mission covers it, the founder's signed
closure waives it (``closure.professional_review_waived``), or it is uncovered. The mission engine holds an
uncovered mission before closure with one HUMAN_WORK ask for a licensed professional (``greg/missions.py``).

What it does not do: it reads no deliverable's contents, judges no professional's work, and its phrase list
misses a regulated deliverable described in words it does not name. It grants nothing and contacts no one.
"""
from __future__ import annotations

import re

# domain -> (professional field GREG asks for, phrases that name a regulated deliverable, field words that cover it)
DOMAINS = {
    "legal": ("professional.legal_review", (
        r"legal (?:advice|opinion)", r"lawsuits?", r"litigation", r"court (?:filing|case|order|motion)s?",
        r"cease[- ]and[- ]desist", r"power of attorney", r"last will", r"living trust",
        r"articles of (?:incorporation|organi[sz]ation)", r"operating agreement", r"shareholders?'? agreement",
        r"(?:lease|rental|employment|settlement|partnership|licen[cs]e|purchase|non-?disclosure) agreements?",
        r"(?:draft|sign|review|negotiate|execute) (?:a|the|my|our|this) (?:contract|lease)",
        r"trademark (?:filing|application|registration)s?", r"patent (?:filing|application|claim)s?",
        r"visa (?:application|petition)s?", r"immigration (?:filing|petition|case)s?", r"terms of service",
        r"privacy policy"),
        ("legal", "law", "lawyer", "attorney", "counsel", "paralegal", "notary")),
    "tax": ("professional.tax_preparation", (
        r"tax returns?", r"(?:file|prepare) (?:my |our |the )?taxes", r"\birs\b", r"form 1040", r"(?:form )?1099(?:-[a-z]+)? forms?", r"form 1099",
        r"w-2 forms?", r"sales tax (?:filing|return|remittance)s?", r"tax (?:advice|filing|deductions?|position)",
        r"estimated tax payments?"),
        ("tax", "cpa", "enrolled_agent", "ea")),
    "medical": ("professional.medical_review", (
        r"medical (?:advice|diagnos(?:is|es))",
        r"diagnos(?:e|is|es|ing) (?:of )?(?:a |the |my |his |her |their )?(?:patient|illness|disease|symptom)s?",
        r"prescri(?:be|bes|bing|ption) (?:for )?(?:a |the )?(?:medication|drug|patient)s?",
        r"prescription (?:drug|medication)s?", r"(?:medication )?dosages? (?:of|for)",
        r"treatment plans?", r"clinical (?:advice|decision|recommendation)s?", r"patient care"),
        ("medical", "physician", "doctor", "clinician", "nurse", "pharmacist", "clinical")),
    "securities": ("professional.securities_review", (
        r"investment advice", r"securities (?:offering|filing|registration)s?", r"token sales?",
        r"initial coin offerings?", r"accredited investors?", r"private placements?",
        r"(?:sell|issue|offer) (?:shares|equity|stock|securities)", r"reg(?:ulation)? (?:d|cf|a\+)\b",
        r"(?:seed|series [a-z]) (?:round|financing)"),
        ("securities", "investment", "broker", "ria", "financial_advisor", "compliance")),
    "engineering": ("professional.engineering_review", (
        r"structural (?:design|calculation|analysis|drawing|plan)s?", r"stamped (?:drawing|plan)s?",
        r"load[- ]bearing (?:wall|beam|column|structure)s?", r"building permits?", r"electrical (?:panel|wiring|service) (?:design|plan|upgrade)s?"),
        ("engineer", "engineering", "structural", "electrical", "pe", "architect")),
    "audit": ("professional.audit", (
        r"audited financial statements?", r"financial audits?", r"attestation reports?", r"\bsoc ?[12]\b"),
        ("audit", "auditor", "cpa", "accounting", "accountant")),
}
_PATTERNS = {domain: re.compile(r"\b(?:" + "|".join(phrases) + r")", re.IGNORECASE)
             for domain, (_, phrases, _) in DOMAINS.items()}


def _texts(spec: dict) -> list[str]:
    """Every declared word of the mission a regulated deliverable could be named in. Never file contents."""
    texts = [spec.get("founder_expression", ""), spec.get("intended_effect", "")]
    for s in spec.get("strategies", []):
        if str(s.get("function", "")).startswith("professional."):
            continue                          # the professional step's own words name the domain it covers
        texts += [s.get("rationale", ""), s.get("target", "")]
        texts += [v for v in (s.get("params") or {}).values() if isinstance(v, str)]
    for c in spec.get("success_checks", []):
        texts.append(c.get("description", ""))
        texts += [v for v in (c.get("sensor", {}).get("params") or {}).values() if isinstance(v, str)]
    return [re.sub(r"[_/\\.-]+", " ", t) if "/" in t or "\\" in t else t for t in texts if isinstance(t, str)]


def _covering(spec: dict, domain: str) -> str | None:
    words = DOMAINS[domain][2]
    for s in spec.get("strategies", []):
        function = str(s.get("function", ""))
        if function.startswith("professional."):
            field = set(re.split(r"[._-]+", function.split(".", 1)[1]))
            if field & set(words):
                return function
    return None


def screen(spec: dict) -> dict:
    """``{"uncovered": [{domain, ask_for, matched}], "covered": [{domain, by}], "waived": [domain]}``."""
    text = "\n".join(_texts(spec))
    waived = set((spec.get("closure") or {}).get("professional_review_waived") or [])
    result = {"uncovered": [], "covered": [], "waived": []}
    for domain, (ask_for, _, _) in DOMAINS.items():
        matched = sorted({m.group(0).lower() for m in _PATTERNS[domain].finditer(text)})
        if not matched:
            continue
        by = _covering(spec, domain)
        if by is not None:
            result["covered"].append({"domain": domain, "by": by})
        elif domain in waived:
            result["waived"].append(domain)
        else:
            result["uncovered"].append({"domain": domain, "ask_for": ask_for, "matched": matched[:5]})
    return result


def detected(result: dict) -> bool:
    return bool(result["uncovered"] or result["covered"] or result["waived"])
