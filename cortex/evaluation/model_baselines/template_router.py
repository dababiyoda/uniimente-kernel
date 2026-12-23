"""The deterministic baseline for geometry from words: the controlled schedule grammar, then ordered cue templates.

The grammar is the only route the cortex has today from free text to a class. The cues are the stronger simple
baseline a model must beat; they were written against the development requests only. No model, no score, first match wins.
"""
from __future__ import annotations

import re

from ...organs.schedule_extraction import ExtractionError, parse_controlled

CUES = (
    ("other", r"\b(legal|lawful|fair|fire someone|read me|thanks)\b"),
    ("causal", r"\b(because of|caus(?:e|ed|ing)|the reason|actually (?:reduce|increase)|will that)\b|^did the\b"
               r"|\bwould\b.*\bmake\b"),
    ("estimate", r"\b(roughly|ballpark|about how|give or take|a low and a high|do you think)\b|\bhow (?:many|much)\b"),
    ("optimization", r"\b(cheapest|fewest|shortest|smallest|the most|minimi[sz]e|maximi[sz]e)\b"),
    ("deductive_logical", r"\b(does it follow|does that mean|so it)\b|^(?:every|all|no one)\b"),
    ("constraint_feasibility", r"^(?:can|is there a)\b"),
    ("strategic", r"\bshould (?:i|we)\b|^do (?:i|we)\b|,? or (?:keep|wait|leave|add|hold)\b"),
)
_COMPILED = tuple((klass, re.compile(rule, re.I)) for klass, rule in CUES)


def grammar_only(text: str) -> str | None:
    try:
        parse_controlled(text)
    except ExtractionError:
        return None
    return "constraint_feasibility"


def template_router(text: str) -> str | None:
    return grammar_only(text) or next((klass for klass, rule in _COMPILED if rule.search(text)), None)
