from pathlib import Path
import re

from acceptance.directive import listed_lines, source_sections

ROOT = Path(__file__).resolve().parents[2]
DIRECTIVE = "docs/intent/sources/OPUS-MAXIMUS-MASTER-BUILD-DIRECTIVE-2026-10-28-source.md"


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _assert_effect_not_metaphor(text: str, source: str) -> None:
    lowered = text.lower()
    assert "effect" in lowered, source
    assert "literal" in lowered, source
    assert "metaphor" in lowered, source
    assert "preserve" in lowered, source


def test_canonical_effect_compiler_and_intent_record_exist() -> None:
    doctrine = _text("docs/FOUNDER_EFFECT_COMPILER.md")
    intent = _text("docs/intent/INTENT-0030-effect-not-metaphor.md")

    _assert_effect_not_metaphor(doctrine, "FOUNDER_EFFECT_COMPILER")
    assert "CapabilityDeficit" in doctrine
    assert "functional capability formation" in doctrine
    assert "INTENT-0030" in intent
    assert "REGRESS THE LITERAL INTERPRETATION" in intent


def test_agent_ingress_surfaces_effect_compiler() -> None:
    for path in (
        "AGENTS.md",
        "CLAUDE.md",
        ".github/copilot-instructions.md",
        "README.md",
        ".github/pull_request_template.md",
    ):
        _assert_effect_not_metaphor(_text(path), path)


def test_related_architecture_is_subordinate_to_effect() -> None:
    developmental = _text("developmental/README.md")
    morphogenesis = _text("morphogenesis/README.md")
    omnimorph = _text("omnimorph/README.md")
    foundry = _text("foundry/README.md")
    execution = _text("docs/CANONICAL_EXECUTION_ORDER.md")

    assert "Mechanism Research Laboratory" in developmental
    assert "not the canonical definition" in morphogenesis
    assert "optional organization-design" in omnimorph
    assert "mechanism anatomy atlas" in foundry
    assert "Compile founder intent into an effect" in execution


def test_doctrine_preserves_authority_separation() -> None:
    doctrine = _text("docs/FOUNDER_EFFECT_COMPILER.md")
    assert "Building software does not authorize installation" in doctrine
    assert "Installation does not authorize activation" in doctrine
    assert "Activation does not grant consequence authority" in doctrine
    assert "Alfonso remains root human authority" in doctrine


def test_effect_intent_id_does_not_collide_with_open_igc_allocation() -> None:
    doctrine = _text("docs/FOUNDER_EFFECT_COMPILER.md")
    ledger = _text("docs/FOUNDER_INTENT_LEDGER.md")
    assert "INTENT-0030-effect-not-metaphor.md" in doctrine
    assert "`INTENT-0030`" in ledger
    assert not (ROOT / "docs/intent/INTENT-0029-effect-not-metaphor.md").exists()


def _directive_section_9() -> dict[str, str | None]:
    """Section 9 of the directive's own text: each listed term and, where it states one, its meaning."""
    _, text = source_sections(ROOT / DIRECTIVE)[9]
    terms = [line.removeprefix("* ").rstrip(";.") for line in listed_lines(text) if line.startswith("* ")]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    meanings = {lines[i - 1].lower(): lines[i + 1] for i, line in enumerate(lines) if line == "Means:"}
    return {term: meanings.get(term) or meanings.get(term.removesuffix("s")) for term in terms}


def _missing_section_9_terms(doctrine: str, terms) -> list[str]:
    """The terms the doctrine's own list of metaphors does not name (it names cells, tissues and organs singly)."""
    listed = re.search(r"Metaphors such as \*\*(.+?) are mechanism-discovery prompts", doctrine)
    named = set(re.split(r",\s+(?:or\s+)?", listed[1])) if listed else set()
    return [t for t in terms if t not in named and t.removesuffix("s") not in named]


def test_the_doctrine_names_every_term_of_directive_section_9() -> None:
    terms = _directive_section_9()
    assert {"organism", "cells", "evolution", "survival", "immortality"} <= set(terms) and len(terms) >= 15
    assert _missing_section_9_terms(_text("docs/FOUNDER_EFFECT_COMPILER.md"), terms) == []


def test_removing_any_section_9_term_from_the_doctrine_is_seen() -> None:
    doctrine = _text("docs/FOUNDER_EFFECT_COMPILER.md")
    start = doctrine.index("Metaphors such as **")
    head, listed, rest = doctrine[:start], *doctrine[start:].partition("\n")[::2]
    terms = _directive_section_9()
    for term in terms:
        single = term if re.search(rf"\b{term}\b", listed) else term.removesuffix("s")
        without = re.sub(rf"\b{single}\b", "something", listed, count=1)
        assert without != listed, term
        assert _missing_section_9_terms(head + without + "\n" + rest, terms) == [term]
    assert _missing_section_9_terms("", terms) == list(terms)              # no list at all names nothing


def test_evolution_and_survival_compile_to_the_directives_own_meaning() -> None:
    examples = _text("docs/FOUNDER_EFFECT_COMPILER.md").split("## Effect examples")[1].split("\n## ")[0]
    meanings = _directive_section_9()
    for heading, term in (('### "Let UNIIMENTE evolve"', "evolution"), ('### "Make UNIIMENTE survive"', "survival")):
        assert meanings[term]
        example = examples.split(heading)[1].split("\n### ")[0]
        assert example.strip() == f"Compile to {meanings[term]}"
