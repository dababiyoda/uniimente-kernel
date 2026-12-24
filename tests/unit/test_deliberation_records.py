"""Directive ask S65.A1: every deliberation record passes the founder's two-pass protocol validator.

The validator is the founder-installed skill's own, vendored unchanged under tools/collaboration_protocol/
(PROVENANCE.json pins its bytes). A record is any tracked JSON file named deliberation* (any case), or any JSON
file whose top level carries both "pass_1" and "pass_2".

Records written before this check that it refuses are listed below with the reason. The list only shrinks: a new
record that fails, a listed record that now passes, and a listed record that is gone all fail this file. The
records themselves are not rewritten here; each belongs to its author.

Two things the validator cannot see are checked by tools/deliberation_audit.py, which sits beside the vendored copy
and never changes it: a material decision (an ADR under docs/decisions/) that cites no deliberation record in the
tree, and consensus manufactured by a record whose roles disagree with its decision while its dissent is silent,
whose roles copy one position, or whose roles name no concern while pass 1 lists a high or critical downside.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "collaboration_protocol"
VALIDATOR = TOOL / "scripts" / "validate_deliberation.py"
SCHEMA = TOOL / "references" / "deliberation-schema.json"

# path -> why it is refused. Shrink-only.
KEPT_INVALID = {
    "docs/collaboration/deliberation-kimi-2026-08-22.json":
        "older record shape: it passed this validator off-repo on 2026-08-21 (verifier/README.md, run family "
        "collab-protocol-skill-v1); the skill's validator has since required decision_id, problem, "
        "founder_intent_refs, baseline, do_nothing_option, pass_1, pass_2 and more, which it lacks",
    "docs/collaboration/deliberation-foundry-09-oci-completion-20261026.json":
        "a different record shape (no title, problem, baseline, do_nothing_option, pass_1 or pass_2 fields)",
    "docs/collaboration/deliberation-revoked-device-authority-20261111.json":
        "alternatives lack description, advantages, disadvantages and revival_evidence; its unit was marked work in "
        "progress by its author (#96 comment 6799013915)",
}

# ADR path -> why it has no record. Shrink-only, like KEPT_INVALID: the decision belongs to its author, and a record
# written now by someone else would be a manufactured deliberation, not the one that was held.
KEPT_UNRECORDED = {
    "docs/decisions/ADR-GOAL-GRAVITY-002-greg-binding.md":
        "Deliberation level: Constitutional, but it cites no deliberation record and none in the tree names "
        "ADR-GOAL-GRAVITY-002 (written 2026-10-14, before this check)",
}

MIN_RECORDS = 60  # measured on #196 at the #327 intake: 59 named deliberation*, plus docs/decisions/SR001-COMPAT-01.json


def _validator():
    spec = importlib.util.spec_from_file_location("validate_deliberation", VALIDATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SKIP_DIRS = {".claude", ".git", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}


def _json_files() -> list[str]:
    # A walk, not `git ls-files`: the mutation gates run this file in a copy without .git.
    out = []
    for path in ROOT.rglob("*.json"):
        rel = path.relative_to(ROOT)
        if SKIP_DIRS.intersection(rel.parts[:-1]):
            continue
        out.append(rel.as_posix())
    return out


def deliberation_records() -> list[str]:
    found = []
    for rel in _json_files():
        if rel.startswith("tools/collaboration_protocol/"):
            continue
        if Path(rel).name.lower().startswith("deliberation"):
            found.append(rel)
            continue
        try:
            text = (ROOT / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if '"pass_1"' not in text or '"pass_2"' not in text:
            continue
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if isinstance(data, dict) and "pass_1" in data and "pass_2" in data:
            found.append(rel)
    return sorted(found)


def errors_of_record(record) -> list[str]:
    """The validator's refusals, with a crash on a malformed record reported as a refusal.

    The vendored validator must stay byte-identical, and a list or dict where it expects a string raises
    instead of refusing. Reporting the crash keeps one malformed record from hiding every other record's result.
    """
    module = _validator()
    schema = module.load_json(SCHEMA)
    try:
        return module.validate_record(record, schema)
    except Exception as exc:  # noqa: BLE001 - any crash is a refusal, never a pass
        return [f"validator crashed on this record: {type(exc).__name__}: {exc}"]


def errors_of(rel: str) -> list[str]:
    return errors_of_record(_validator().load_json(ROOT / rel))


def test_the_vendored_validator_is_the_founders_bytes():
    pinned = json.loads((TOOL / "PROVENANCE.json").read_text())["files"]
    for rel, digest in pinned.items():
        assert hashlib.sha256((TOOL / rel).read_bytes()).hexdigest() == digest, rel


def test_every_record_is_found():
    records = deliberation_records()
    assert len(records) >= MIN_RECORDS, records
    assert "docs/decisions/SR001-COMPAT-01.json" in records


def test_every_deliberation_record_passes_the_two_pass_protocol():
    refused = {rel: errors_of(rel) for rel in deliberation_records()}
    refused = {rel: errs for rel, errs in refused.items() if errs}
    new = {rel: errs[:5] for rel, errs in refused.items() if rel not in KEPT_INVALID}
    assert not new, f"deliberation records the two-pass protocol refuses: {new}"


def test_the_kept_list_only_shrinks():
    records = set(deliberation_records())
    gone = sorted(set(KEPT_INVALID) - records)
    assert not gone, f"listed records no longer in the tree; remove them from KEPT_INVALID: {gone}"
    now_valid = sorted(rel for rel in KEPT_INVALID if not errors_of(rel))
    assert not now_valid, f"listed records now pass; remove them from KEPT_INVALID: {now_valid}"


# The validator, run on a record that passes, refuses each defect S65.A1 names. These keep the check honest if the
# vendored copy is ever swapped for a weaker one.
BASE = "docs/collaboration/deliberation-node-revoke-20261030.json"


def _base():
    module = _validator()
    return module, module.load_json(SCHEMA), module.load_json(ROOT / BASE)


def test_the_base_record_passes():
    module, schema, record = _base()
    assert module.validate_record(record, schema) == []


@pytest.mark.parametrize("defect", ["four_roles", "one_pass", "three_passes", "two_decisions", "no_do_nothing", "dissent_erased",
                                    "disposition_omitted"])
def test_each_named_defect_is_refused(defect):
    module, schema, record = _base()
    bad = copy.deepcopy(record)
    if defect == "four_roles":
        # Five entries, one of them a role the protocol does not require: only the missing-role check can see it.
        bad["roles"][-1] = dict(bad["roles"][-1], role="Product Owner")
    elif defect == "one_pass":
        del bad["pass_2"]
    elif defect == "two_decisions":
        bad["decision"] = "RETAIN and KILL"
    elif defect == "no_do_nothing":
        del bad["do_nothing_option"]
    elif defect == "three_passes":
        bad["pass_3"] = copy.deepcopy(bad["pass_2"])
    elif defect == "disposition_omitted":
        bad["pass_2"]["pass_1_disadvantage_dispositions"] = bad["pass_2"]["pass_1_disadvantage_dispositions"][1:]
    elif defect == "dissent_erased":
        # Declared dissent whose entries were dropped: the form of manufactured consensus the validator can see.
        # A record that never declares dissent and lists none passes; whether that is honest is for review.
        bad["dissent"]["entries"] = []
    assert module.validate_record(bad, schema), defect


def test_a_malformed_record_is_refused_not_crashed_on():
    base = json.loads((ROOT / "docs/decisions/SR001-COMPAT-01.json").read_text(encoding="utf-8"))
    base["decision"] = ["RETAIN"]   # the vendored validator raises on a list here instead of refusing it
    errors = errors_of_record(base)
    assert errors and "validator crashed" in errors[0]


# --- What the validator cannot see (tools/deliberation_audit.py) -------------------------------------------------

AUDIT = ROOT / "tools" / "deliberation_audit.py"


def _audit():
    spec = importlib.util.spec_from_file_location("deliberation_audit", AUDIT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_material_decision_cites_a_record_in_the_tree():
    missing = _audit().decisions_without_record(ROOT, set(deliberation_records()))
    new = {adr: why for adr, why in missing.items() if adr not in KEPT_UNRECORDED}
    assert not new, f"material decisions with no deliberation record in the tree: {new}"


def test_the_unrecorded_list_only_shrinks():
    missing = _audit().decisions_without_record(ROOT, set(deliberation_records()))
    gone = sorted(adr for adr in KEPT_UNRECORDED if not (ROOT / adr).exists())
    assert not gone, f"listed decisions no longer in the tree; remove them from KEPT_UNRECORDED: {gone}"
    recorded = sorted(adr for adr in KEPT_UNRECORDED if adr not in missing)
    assert not recorded, f"listed decisions now cite a record; remove them from KEPT_UNRECORDED: {recorded}"


def _decisions(tmp_path, adrs: dict[str, str], records: dict[str, dict]):
    for rel, text in {**{f"docs/decisions/{name}": body for name, body in adrs.items()}}.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    for rel, record in records.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(json.dumps(record), encoding="utf-8")
    return _audit().decisions_without_record(tmp_path, set(records))


def test_a_decision_that_cites_no_record_is_found(tmp_path):
    found = _decisions(tmp_path, {"ADR-x.md": "# ADR\n- Deliberation level: Constitutional\n"}, {})
    assert found == {"docs/decisions/ADR-x.md": "cites no deliberation record"}


def test_a_decision_whose_cited_record_is_not_in_the_tree_is_found(tmp_path):
    found = _decisions(tmp_path, {"ADR-x.md": "Deliberation: [r](../collaboration/deliberation-gone.json)\n"}, {})
    assert list(found) == ["docs/decisions/ADR-x.md"] and "deliberation-gone.json" in found["docs/decisions/ADR-x.md"]


def test_a_cited_file_that_is_not_a_record_does_not_count(tmp_path):
    # The file exists, but the record finder did not take it as a deliberation record.
    (tmp_path / "docs/collaboration").mkdir(parents=True)
    (tmp_path / "docs/collaboration/deliberation-notes.json").write_text("{}", encoding="utf-8")
    found = _decisions(tmp_path, {"ADR-x.md": "see ../collaboration/deliberation-notes.json\n"}, {})
    assert list(found) == ["docs/decisions/ADR-x.md"]


@pytest.mark.parametrize("cite", ["[r](../collaboration/deliberation-a.json)", "`docs/collaboration/deliberation-a.json`",
                                  "deliberation-a.json"])
def test_a_decision_that_cites_a_record_in_the_tree_passes(tmp_path, cite):
    found = _decisions(tmp_path, {"ADR-x.md": f"- Deliberation record: {cite}\n"},
                       {"docs/collaboration/deliberation-a.json": {"pass_1": {}, "pass_2": {}}})
    assert found == {}


def test_no_record_in_the_tree_manufactures_consensus():
    audit = _audit()
    findings = {}
    for rel in deliberation_records():
        try:
            record = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        except ValueError:
            continue
        if isinstance(record, dict) and "roles" in record:
            found = audit.consensus_findings(record)
            if found:
                findings[rel] = found[:3]
    assert not findings, f"records whose consensus the two-pass protocol does not support: {findings}"


def _overruled(record):
    # An approved, final RETAIN that one role argued to KILL.
    bad = copy.deepcopy(record)
    bad["decision"] = bad["pass_2"]["recommendation"] = "RETAIN"
    bad["authority_impact"]["approval_status"] = "approved"
    for role in bad["roles"]:
        role["recommendation"] = "RETAIN"
    bad["roles"][2]["recommendation"] = "KILL"
    return bad


@pytest.mark.parametrize("defect", ["overruled_silently", "overruled_dissent_erased", "copied_position",
                                    "concerns_erased"])
def test_each_manufactured_consensus_is_refused(defect):
    _, _, record = _base()
    bad = copy.deepcopy(record)
    if defect == "overruled_silently":
        bad = _overruled(record)
        bad["dissent"]["entries"] = [e for e in bad["dissent"]["entries"] if e["role"] != bad["roles"][2]["role"]]
    elif defect == "overruled_dissent_erased":
        bad = _overruled(record)
        bad["dissent"] = {"present": False, "handling": "No dissent.", "entries": []}
    elif defect == "copied_position":
        bad["roles"][3]["position"] = "  " + bad["roles"][1]["position"].upper() + " "
    elif defect == "concerns_erased":
        bad["pass_1"]["disadvantages"][0]["severity"] = "high"
        for role in bad["roles"]:
            role["material_concerns"] = []
    assert _audit().consensus_findings(bad), defect


def test_the_validator_alone_does_not_see_a_silently_overruled_role():
    # The gap this audit closes: the founder's validator accepts a record whose decision overrules a role with no
    # dissent recorded at all.
    module, schema, record = _base()
    bad = _overruled(record)
    bad["dissent"] = {"present": False, "handling": "No dissent.", "entries": []}
    assert module.validate_record(bad, schema) == []
    assert _audit().consensus_findings(bad)


def test_a_recorded_dissent_and_a_forwarded_decision_are_not_manufactured():
    _, _, record = _base()
    assert record["decision"] == "NEEDS_FOUNDER_DECISION"
    assert _audit().consensus_findings(record) == []   # recommendations forwarded to the founder, not overruled
    bad = _overruled(record)
    overruled = bad["roles"][2]["role"]
    if not any(e["role"] == overruled for e in bad["dissent"]["entries"]):
        bad["dissent"]["entries"].append(dict(bad["dissent"]["entries"][0], role=overruled.lower()))
    assert _audit().consensus_findings(bad) == []
