"""What each built-in external capability says it cannot undo is pinned, so a softened declaration fails here.

The founder accepts the words a capability declares (policy/disclosure.py). Nothing at run time can tell that the
words became less than the truth, so a change to them must show as a reviewed diff of consequence-declarations.json.
It does not prove a declaration complete.
"""
import json
from pathlib import Path

from greg.capabilities import BUILTINS
from policy import disclosure

PIN = Path(__file__).resolve().parents[1] / "security" / "consequence-declarations.json"


def declared(builtins):
    out = {}
    for cid, (manifest, _adapter) in sorted(builtins.items()):
        if manifest.consequence_class in disclosure.EXTERNAL_CLASSES:
            shown = manifest.disclosure(target="t", cost_usd=0.0, expected_outcome="o")
            out[cid] = {"consequence_class": manifest.consequence_class,
                        "tier": disclosure.tier(manifest.consequence_class, shown),
                        "parties": shown["affected"]["parties"], "effects": shown["effects"]}
    return out


def test_external_declarations_match_the_reviewed_list():
    found = declared(BUILTINS)
    assert len(found) >= 3 and found == json.loads(PIN.read_text())["declarations"]


def test_a_softened_declaration_is_caught(monkeypatch):
    from dataclasses import replace
    manifest, adapter = BUILTINS["mcp.act"]
    soft = json.loads(json.dumps(manifest.consequences))
    soft["effects"][0]["reversibility"] = "reversible"
    softened = {**BUILTINS, "mcp.act": (replace(manifest, consequences=soft), adapter)}
    # Softened anywhere but in the reviewed source, it still needs the founder's acceptance.
    assert declared(softened)["mcp.act"]["tier"] == disclosure.MATERIALLY_IRREVERSIBLE
    # Softened in the source itself, it no longer does, and this file's pin is what fails.
    monkeypatch.setitem(BUILTINS, "mcp.act", softened["mcp.act"])
    changed = declared(BUILTINS)
    assert changed != json.loads(PIN.read_text())["declarations"]
    assert changed["mcp.act"]["tier"] != disclosure.MATERIALLY_IRREVERSIBLE
