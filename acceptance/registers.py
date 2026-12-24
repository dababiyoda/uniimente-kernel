"""Status crosswalk: every machine-readable status value on the one acceptance ladder, held to the evidence it cites.

Directive asks S1.A2 ("Tested does not mean real-world verified") and S56.A1 ("Every major status claim must identify
its strongest truthful evidence level"), 2026-10-28. ``acceptance.claims`` maps the *labels* (the directive's
section-56 levels and its relatives) and refuses a label above the kind of evidence its record declares. It does not
read the other status words in use (``COMPLETE``, ``verified_by_execution``, ``ADMITTED``, ``ACTIVE``, ``met``), and
it does not open what a claim cites. This module adds those two things and no ladder of its own:

* ``VOCABULARIES``: each status vocabulary, value by value, onto ``acceptance.LADDER``, or onto None when the value
  says nothing about evidence (a goal's lifecycle, a feasibility, an authority level). A vocabulary that code or a
  record enumerates names that enumeration, and ``vocabulary_problems`` fails when the two differ;
* ``REGISTERS``: where the repository's current status claims are written, which vocabulary each uses and which
  fields of the same record cite its evidence;
* ``establishes``: the highest rung one cited reference can establish. A test in a file that drives a real Body
  process: BODY_VERIFIED; any other test: SANDBOX_VERIFIED; a recorded run: BODY_VERIFIED, what a test can reach;
  code: INTEGRATED; prose: DESIGNED. Nothing here establishes FOUNDER_ACCEPTED or above (``acceptance.BEYOND_TESTS``).

``audit`` fails when

(a) a claim is above what the strongest thing it cites can establish;
(b) a claim cites a file, a test or a JSON pointer that is not in this tree;
(c) a status value is not in its register's vocabulary, a prose status names no level, or a status-like field
    (``STATUS_FIELD``: a string under a name ending in status, tier, state, level and the like) appears in a
    scanned file that no register covers. A status under any other name is read only where a register names it.

What is known and open is listed in ``status-exceptions.json`` with its reason. The list only shrinks: an entry that
no longer matches a finding fails, and the unit test pins its size.

It checks existence and kind, statically. It runs nothing, so a level it prints is the most the cited evidence could
establish, never an attainment (``python -m acceptance run`` measures those), and it cannot tell whether a cited test
is about the claim. Recorded run output (``is_run_output``) is data about a run, not a claim about the machine; its
labels stay under ``acceptance.claims``. Dated reports (``DATED``) describe the tree on their date and are held the
same way.

    python -m acceptance claims              # every claim, its level as stated and its strongest truthful level
    python -m acceptance check               # fails on any finding here, with the rest of the harness
"""
from __future__ import annotations

import functools
import importlib
import importlib.util
import json
import os
from pathlib import Path
import re
from typing import NamedTuple

from acceptance import COVERAGE, HERE, LADDER, MANIFEST, TEST_TIERS, load, node_problem, rank, real_process_nodes
from acceptance import claims
from cortex.evidence_refs import resolve

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = HERE / "status-exceptions.json"

# -- vocabularies -----------------------------------------------------------------------------------------------------


class Vocabulary(NamedTuple):
    values: dict                    # value -> rung of acceptance.LADDER, or None: says nothing about evidence
    source: str = ""                # "module:ATTRIBUTE" or "path.json#/pointer": the enumeration it must equal
    prose: bool = False             # free text: read for the ladder's labels and a leading value of ``values``


LADDER_WORDS = {status: status for status in LADDER} | {"BLOCKED_WITH_REASON": None}
_LIFECYCLE = {
    # docs/UNIIMENTE_FINAL_BUILD_ORDER.md 4.3. Which implementation is in use, not how strongly it was verified:
    # ACTIVE says "in use on the canonical path" (INTEGRATED). TESTED and SANDBOXED name a kind of evidence.
    "DISCOVERED": "INTENDED", "SPECIFIED": "DESIGNED", "WRAPPED": "IMPLEMENTED", "TESTED": "UNIT_VERIFIED",
    "SANDBOXED": "SANDBOX_VERIFIED", "SHADOW": "SANDBOX_VERIFIED", "CANARY": "SANDBOX_VERIFIED",
    "ACTIVE": "INTEGRATED", "SPECIALIZED": "INTEGRATED", "FALLBACK": "INTEGRATED", "SUPERSEDED": "IMPLEMENTED",
    "HISTORICAL": "IMPLEMENTED", "QUARANTINED": "IMPLEMENTED"}
VOCABULARIES = {
    "ladder": Vocabulary(LADDER_WORDS, "acceptance:STATUSES"),
    # A tier an ask or a gap demands. A demand states nothing about what exists.
    "demanded tier": Vocabulary(dict.fromkeys(LADDER)),
    "directive section": Vocabulary({"DONE": None, "PARTIAL": None, "OPEN": None},
                                    "acceptance.directive:SECTION_STATUSES"),
    "coverage": Vocabulary(dict.fromkeys(COVERAGE), "acceptance:COVERAGE"),
    "contract integration": Vocabulary({"INTEGRATED": "INTEGRATED", "PARTIAL": "IMPLEMENTED"}),
    "gap": Vocabulary({"OPEN": None, "CLOSED": None}),
    # COMPLETE is bounded local contract evidence (foundry/completion.yaml), re-derived by running the system.
    "foundry state": Vocabulary({"COMPLETE": "UNIT_VERIFIED", "PARTIAL": "IMPLEMENTED", "OUTSTANDING": "INTENDED"},
                                "foundry.completion:STATES"),
    "arsenal status": Vocabulary({"executable": "IMPLEMENTED", "partial": "IMPLEMENTED", "target": "INTENDED"},
                                 "foundry.arsenal:VALID_STATUSES"),
    # The word says a test or a run executed, never how strongly: the lowest rung an execution establishes.
    "path evidence": Vocabulary({"verified_by_execution": "UNIT_VERIFIED", "verified_by_inspection": "IMPLEMENTED",
                                 "asserted": "DESIGNED", "unresolved": "INTENDED"}, "greg.path:EVIDENCE_STATUS"),
    "path attested": Vocabulary({"ACHIEVED_ON_REVIEW_BRANCH": "SANDBOX_VERIFIED"}),
    "feasibility": Vocabulary(dict.fromkeys(
        ("CURRENTLY_BUILDABLE", "BUILDABLE_AFTER_PREREQUISITE", "REQUIRES_RESEARCH", "REQUIRES_ECONOMIC_SCALE",
         "REQUIRES_HARDWARE_MATURITY", "REQUIRES_LEGAL_INSTITUTIONAL_CAPACITY", "FRONTIER",
         "CURRENTLY_SCIENCE_FICTION")), "greg.path:FEASIBILITY"),
    "buildability": Vocabulary(dict.fromkeys(("BUILDABLE_NOW", "EXPERIMENTAL_NOW", "FRONTIER_RESEARCH",
                                              "SCIENCE_FICTION_DESCENDANT")), "greg.path:BUILDABILITY"),
    "reality prose": Vocabulary({"PARTIAL": "IMPLEMENTED", "HORIZON": "INTENDED",
                                 "ACHIEVED_ON_REVIEW_BRANCH": "SANDBOX_VERIFIED",
                                 "VERIFIED_IN_TESTED_ENVIRONMENT": "SANDBOX_VERIFIED"}, prose=True),
    # An intent record may say only that its work is under way: that states no level, and no level is read into it.
    "intent reality": Vocabulary({"active": None, "in_progress_not_complete": None, "partial": "IMPLEMENTED",
                                  "SANDBOX": "SANDBOX_VERIFIED", "LABORATORY-VERIFIED": "SANDBOX_VERIFIED",
                                  "INTEGRATION": "INTEGRATED", "SANDBOX-WHOLE-MACHINE": "SANDBOX_VERIFIED"},
                                 prose=True),
    "seed requirement": Vocabulary({"VERIFIED_IN_TESTED_ENVIRONMENT": "SANDBOX_VERIFIED", "INTEGRATED": "INTEGRATED",
                                    "IMPLEMENTED": "IMPLEMENTED", "PARTIAL": "IMPLEMENTED",
                                    "RESERVED_DISABLED": "DESIGNED", "HORIZON": "INTENDED", "RECORDED": "DESIGNED"},
                                   "docs/collaboration/requirements-greg-seed-genome-20261001.json"
                                   "#/implementation_states"),
    "lifecycle": Vocabulary(_LIFECYCLE, "contracts/organ-manifest.schema.json"
                                        "#/properties/capabilities/items/properties/lifecycle/enum"),
    "organ status": Vocabulary({"active": None, "planned": "INTENDED", "this_repository": None}),
    # docs/collaboration/MIND-COVERAGE-2026-10-21.json. BENCHMARKED and ADMITTED rest on a frozen evaluation; ATTACHED
    # is the founder's grant (authority, never evidence).
    "mind coverage": Vocabulary({"ABSENT": "INTENDED", "INVENTORIED": "DESIGNED", "IMPLEMENTED": "IMPLEMENTED",
                                 "INTEGRATED": "INTEGRATED", "BENCHMARKED": "SANDBOX_VERIFIED",
                                 "ADMITTED": "SANDBOX_VERIFIED", "ATTACHED": "INTEGRATED",
                                 "EXERCISED": "SANDBOX_VERIFIED"},
                                "docs/collaboration/MIND-COVERAGE-2026-10-21.json#/status_ladder"),
    # A step asserted on the ledger of the connected mission: its cited test sets how far that reaches.
    "connected mission": Vocabulary({"shown_in_connected_mission": "SANDBOX_VERIFIED", "partial": "IMPLEMENTED",
                                     "open": "INTENDED"}, "acceptance/section11.json#/statuses"),
    "coverage verdict": Vocabulary({"MET": "IMPLEMENTED", "PARTLY_MET": "IMPLEMENTED", "UNMET": "INTENDED"}),
    "prompt traceability": Vocabulary({"met": "IMPLEMENTED", "met_reported_negative": "SANDBOX_VERIFIED",
                                       "partial": "IMPLEMENTED", "blocked_external": None, "process": "DESIGNED",
                                       "preserved": "INTENDED"},
                                      "docs/cortex/BUILD_PROMPT_TRACEABILITY.json#/status_vocabulary"),
    "review register item": Vocabulary({"implemented": "IMPLEMENTED", "reserved": "DESIGNED",
                                        "outside_cortex": "IMPLEMENTED", "pursued": "INTENDED"},
                                       "docs/cortex/verbatim-register.json#/item_statuses"),
    # docs/FOUNDER_INTENT_LEDGER.md: "implemented: enforced by code, contract, test, workflow, or policy".
    "intent": Vocabulary({"active": None, "implemented": "IMPLEMENTED", "deferred": None, "superseded": None,
                          "prohibited": None, "exploratory": None, "needs_evidence": None, "conflicted": None}),
    "authority level": Vocabulary(dict.fromkeys(("constitutional_invariant", "active_requirement", "aspiration",
                                                 "advisory", "external_constraint", "unknown"))),
    # What one piece of a deliberation's evidence is. A kind, not a claim: the level is the most it can establish.
    "deliberation evidence": Vocabulary(
        {"readme_claim": "DESIGNED", "model_output": "DESIGNED", "deterministic_fixture": "UNIT_VERIFIED",
         "unit_test": "SANDBOX_VERIFIED", "sandbox_execution": "BODY_VERIFIED",
         "real_external_effect": "EXTERNALLY_VERIFIED", "independently_verified_outcome": "EXTERNALLY_VERIFIED",
         "commercial_result": "COMMERCIAL_OUTCOME_VERIFIED", "primary_source": "DESIGNED",
         "historical_artifact": "BODY_VERIFIED", "other": None},
        "tools/collaboration_protocol/scripts/validate_deliberation.py:EVIDENCE_TIERS"),
    "deliberation level": Vocabulary(dict.fromkeys(("standard", "constitutional"))),
    "approval": Vocabulary(dict.fromkeys(("not_required", "pending", "approved"))),
    "principal status": Vocabulary(dict.fromkeys(("active", "prohibited"))),
    "owner status": Vocabulary(dict.fromkeys(("CANONICAL", "NEEDS_FOUNDER_DECISION"))),
    "alternate status": Vocabulary({"ALTERNATE": "IMPLEMENTED", "RESEARCH": "IMPLEMENTED",
                                    "HISTORICAL": "IMPLEMENTED"}),
    "integration switch": Vocabulary(dict.fromkeys(("active_integration", "active_experimental",
                                                    "PROPOSED_NOT_EXECUTED", "TARGET_REACHED_NOT_AUTHORIZED",
                                                    "SIMULATED_NOT_AUTHORIZED"))),
    "simulation": Vocabulary({"SIMULATED": "SANDBOX_VERIFIED"}),
    "work": Vocabulary(dict.fromkeys(("active", "deferred", "active_not_complete"))),
    "read status": Vocabulary(dict.fromkeys(("READ", "PARTIALLY_READ", "UNAVAILABLE")),
                              "acceptance.sources:READ_STATUSES"),
    "inspection": Vocabulary(dict.fromkeys(("inspected", "partially_inspected", "unavailable")),
                             "acceptance.sources:INSPECTION_STATUSES"),
    "note": Vocabulary({}, prose=True),
}
NOTE = "note"                       # prose that describes something other than a level: its labels are read, no more

# -- registers --------------------------------------------------------------------------------------------------------


class Register(NamedTuple):
    files: str                      # a glob on the repository-relative path
    pointer: str                    # a JSON pointer pattern; '*' is one step, '**' any number
    vocabulary: str
    cites: tuple | None = None      # fields of the same record that cite its evidence; None: the register holds none
    enclosing: bool = False         # an item without those fields rests on its enclosing record's


_MIND_DELTA, _MIND_BASIS = "docs/collaboration/MIND-COVERAGE-2026-12-*.json", ("evidence_index", "trace", "prior")
_DELIBERATIONS = "docs/**/deliberation*.json"
REGISTERS = (
    # The harness's own records. acceptance.problems and directive.directive_problems enforce their tiers per node.
    Register("acceptance/missions.json", "/missions/*/requirements/*/tier", "ladder", ("tests",)),
    Register("acceptance/missions.json", "/missions/*/requirements/*/implementation", "ladder", ("tests",)),
    Register("acceptance/missions.json", "/missions/*/requirements/*/status", "ladder", ("tests", "owner_paths")),
    Register("acceptance/missions.json", "/missions/*/trace/*/tier", "ladder", ("proof",)),
    Register("acceptance/missions.json", "/missions/*/gaps/*/state", "gap"),
    Register("acceptance/completion-contract.json", "/functions/*/implementation", "ladder", ("owner_paths",)),
    Register("acceptance/completion-contract.json", "/functions/*/integration", "contract integration",
             ("owner_paths",)),
    Register("acceptance/directive-sections.json", "/sections/*/status", "directive section"),
    Register("acceptance/directive-sections.json", "/sections/*/asks/*/required_tier", "demanded tier"),
    Register("acceptance/directive-sections.json", "/sections/*/asks/*/tier", "ladder", ("evidence",)),
    Register("acceptance/directive-sections.json", "/sections/*/asks/*/tests_tier", "ladder", ("evidence",)),
    # The Foundry's 55 systems.
    Register("foundry/completion.yaml", "/*/state", "foundry state", ("tests", "evidence", "implementation",
                                                                       "existing")),
    Register("foundry/completion.yaml", "/*/evidence_tier", "ladder", ("tests", "evidence")),
    Register("foundry/completion.yaml", "/*/alternates/*/state", "foundry state",
             ("module", "tests", "evidence", "implementation", "existing")),
    # The Backcast GPS.
    Register("greg/path.json", "/nodes/*/evidence_status", "path evidence", ("evidence_refs",)),
    Register("greg/path.json", "/nodes/*/attested", "path attested", ("evidence_refs",)),
    Register("greg/path.json", "/horizons/*/current_reality", "reality prose", ("evidence_refs",)),
    Register("greg/path.json", "/horizons/*/feasibility", "feasibility"),
    Register("greg/path.json", "/frontier_backcasts/*/buildability_status", "buildability"),
    Register("greg/path.json", "/workstreams/*/nodes/*/status", "reality prose", ("evidence_refs",)),
    Register("greg/path.json", "/subordinate_workstreams/*/nodes/*/reality", "reality prose",
             ("evidence", "evidence_refs")),
    Register("greg/path.json", "/subordinate_workstreams/*/nodes/*/pr155_lineage/reality", NOTE,
             ("evidence", "evidence_refs", "implementation_refs")),
    Register("greg/path.json", "/subordinate_workstreams/*/nodes/*/status", "work"),
    Register("greg/path.json", "/subordinate_workstreams/*/nodes/*/pr155_lineage/status", NOTE),
    Register("greg/path.json", "/completion_boundary/state", "work"),
    Register("greg/path.json", "/reality_status", NOTE),
    # Organs, principals and ownership.
    Register("organs/kernel.manifest.yaml", "/capabilities/*/lifecycle", "lifecycle", ("implementation_path",)),
    # The other organs' paths are in their own repositories: nothing in this tree can check them.
    Register("organs/*.manifest.yaml", "/capabilities/*/lifecycle", "lifecycle"),
    Register("organs/*.manifest.yaml", "/status", "organ status"),
    Register("identity/organ-registry.yaml", "/organs/*/status", "organ status"),
    Register("authority/legal-principals.yaml", "/**/status", "principal status"),
    Register("integration/egregore-v1.yaml", "/**/*", "integration switch"),
    Register("docs/collaboration/ARCHITECTURE-OWNERSHIP-MAP.yaml", "/**/owner_status", "owner status"),
    Register("docs/collaboration/ARCHITECTURE-OWNERSHIP-MAP.yaml", "/**/status", "alternate status"),
    Register("docs/collaboration/ARCHITECTURE-OWNERSHIP-MAP.yaml", "/**/mission_state", NOTE),
    # Requirement and coverage records.
    Register("acceptance/section11.json", "/behaviours/*/status", "connected mission", ("connected_test",)),
    Register("acceptance/section11.json", "/behaviours/*/evidence_tier", NOTE),
    Register("docs/collaboration/requirements-greg-seed-genome-20261001.json", "/requirements/*/implementation_state",
             "seed requirement", ("implementation_refs", "tests", "evidence_refs")),
    Register("docs/collaboration/requirements-greg-seed-genome-20261001.json", "/requirements/*/lifecycle_state",
             "intent", ("implementation_refs", "tests", "evidence_refs")),
    # scripts/build_mind_coverage_delta.py writes these. Each names once, for the whole file, the evidence index or the
    # trace it was built from, and the record it carries forward. A verdict ranks a method against its competitors; it
    # states no level.
    *(Register(_MIND_DELTA, path, NOTE)
      for path in ("/**/mechanisms_since/*/verdict", "/**/executors/*/verdict", "/reality")),
    Register(_MIND_DELTA, "/section_31_carried/*/verdict", "coverage verdict", _MIND_BASIS, enclosing=True),
    Register(_MIND_DELTA, "/**/status", "mind coverage", _MIND_BASIS, enclosing=True),
    Register("docs/collaboration/MIND-COVERAGE-*.json", "/seed_requirement_crosswalk/*/status",
             "mind coverage"),
    Register("docs/collaboration/MIND-COVERAGE-*.json", "/frontier/*/status", "mind coverage",
             ("evidence",)),
    Register("docs/collaboration/MIND-COVERAGE-*.json", "/section_31/*/verdict", "coverage verdict",
             ("evidence",)),
    Register("docs/collaboration/MIND-COVERAGE-*.json", "/**/buildability_status", "buildability"),
    Register("docs/collaboration/MIND-COVERAGE-*.json", "/mechanisms/*/status", "mind coverage",
             ("evidence",)),
    Register("docs/collaboration/MIND-COVERAGE-*.json", "/**/status", "mind coverage",
             ("evidence", "mechanisms")),
    Register("docs/cortex/BUILD_PROMPT_TRACEABILITY.json", "/requirements/*/status", "prompt traceability",
             ("evidence",)),
    Register("docs/cortex/verbatim-register.json", "/rows/*/items/*/status", "review register item", ("evidence",),
             enclosing=True),
    Register("docs/cortex/SEED_GENOME_REQUIREMENTS.json", "/**/status", "intent", ("implementation_refs",)),
    Register("docs/cortex/SEED_GENOME_REQUIREMENTS.json", "/**/maturity", NOTE),
    Register("docs/cortex/invention.json", "/**/reality_tier", NOTE),
    Register("tools/redteam/threat_model.json", "/attack_classes/*/level", "ladder", ("nodes",)),
    Register("egregore/goal_chase_spec.json", "/reality_status", "simulation"),
    # Founder intent records: the lifecycle of an intention, and prose about what exists.
    Register("docs/intent/*.json", "/**/reality_status", "intent reality", ("implementation_refs", "evidence_refs")),
    Register("docs/intent/*.json", "/**/implementation_state", "intent reality",
             ("implementation_refs", "evidence_refs")),
    Register("docs/intent/*.json", "/**/authority_level", "authority level"),
    Register("docs/intent/*.json", "/**/*", "intent", ("implementation_refs", "evidence_refs")),
    Register("docs/**/intent*.json", "/**/authority_level", "authority level"),
    Register("docs/**/intent*.json", "/**/*", "intent", ("implementation_refs", "evidence_refs")),
    # Deliberation records: what kind of evidence each finding rests on.
    Register(_DELIBERATIONS, "/**/tier", "deliberation evidence"),
    Register(_DELIBERATIONS, "/**/claimed_tier", "deliberation evidence"),
    Register(_DELIBERATIONS, "/**/level", "deliberation level"),
    Register(_DELIBERATIONS, "/**/approval_status", "approval"),
    Register("docs/decisions/*.json", "/**/tier", "deliberation evidence"),
    Register("docs/decisions/*.json", "/**/level", "deliberation level"),
    Register("docs/decisions/*.json", "/**/approval_status", "approval"),
    # Source manifests: acceptance.sources checks these records.
    Register("docs/opus-maximus/SOURCE_COVERAGE_LEDGER.json", "/records/*/read_status", "read status"),
    Register("docs/opus-maximus/SOURCE_COVERAGE_LEDGER.json", "/**/*", NOTE),
    Register("docs/collaboration/SOURCE-COVERAGE-*.json", "/sources/*/inspection_status", "inspection"),
    Register("docs/collaboration/SOURCE-COVERAGE-*.json", "/sources/*/evidence_tier", NOTE),
)

# Reports of one date: they describe the tree they were written on and are not kept current. Their labels stay under
# acceptance.claims; their other words are not claims about this tree.
DATED = {
    "docs/collaboration/DELIBERATION-ROLLOUT-2026-10-21.json": "deliberation of the 2026-10-21 rollout",
    "docs/collaboration/DEVELOPMENTAL-INHERITANCE-2026-09-30.json": "lineage placements of 2026-09-30",
    "docs/collaboration/FOUNDER-INTENTS-ROLLOUT-2026-10-21.json": "intent record of the 2026-10-21 rollout",
    "docs/collaboration/GREG-RECONCILIATION-2026-09-30.json": "proposed dispositions of 2026-09-30",
    "docs/collaboration/LINEAGE-AUDIT-20260930.json": "audit of other repositories at pinned commits",
    "docs/collaboration/LINEAGE-MAP-2026-10-13.json": "measured branch map of 2026-10-13",
    "docs/collaboration/ORGAN-PR-PLACEMENTS-2026-09-30.json": "pull request placements of 2026-09-30",
    "docs/collaboration/RELEASE-EXCLUSIONS.json": "data-rights clearance, not a level",
    "docs/collaboration/REPOSITORY-METABOLISM-2026-09-25.json": "proposed dispositions of 2026-09-25",
    "docs/collaboration/REPOSITORY-SNAPSHOT.json": "repository routing snapshot",
    "docs/collaboration/full-machine-normalized-intent-20261001.json": "intent record of 2026-10-01",
    "docs/collaboration/full-machine-organ-pr-receipts-20261001.json": "pull request receipts of 2026-10-01",
    "docs/collaboration/goal-chase-v0-inspection.json": "pull request inspection of the goal-chase v0 work",
    "docs/collaboration/gods-eye-blocked-entry-patch-20261001.json": "a patch another repository refused",
    "docs/founder-loop-entry-gate.json": "entry gate of the 2026-09-10 bounded mission",
}
STATUS_FIELD = re.compile(r"(?:^|_)(?:status|tier|reality|maturity|state|lifecycle|level|attested|feasibility)$")
SUFFIXES = (".json", ".jsonl", ".yaml", ".yml")
SKIP_DIRS = {".git", ".github", "__pycache__", ".pytest_cache", "node_modules", ".venv", "venv"}
# Recorded inputs and output of runs, contracts and fixtures: no status in them is a claim about this machine.
RUN_OUTPUT = ("cortex/evaluation/", "docs/cortex/examples/", "docs/release/", "docs/collaboration/lineage-archive/",
              "examples/", "tests/", "verifier/", "contracts/", "governance/integrity/", "evolution/repair/",
              "sdk-typescript/", "deploy/")


def is_run_output(relative: str) -> bool:
    """Recorded run output, by place: the directories of ``RUN_OUTPUT`` and any directory named evidence."""
    return relative.startswith(RUN_OUTPUT) or any(
        part == "evidence" or part.endswith("-evidence") for part in relative.split("/")[:-1])


# -- pointers ---------------------------------------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _pattern(pointer: str) -> re.Pattern:
    out = "".join(r"(?:/[^/]+)*" if step == "**" else r"/[^/]+" if step == "*" else "/" + re.escape(step)
                  for step in pointer.split("/")[1:])
    return re.compile(out + r"\Z")


@functools.lru_cache(maxsize=None)
def _registers_of(relative: str) -> tuple:
    return tuple(r for r in REGISTERS if _glob(r.files).match(relative))


@functools.lru_cache(maxsize=None)
def _glob(files: str) -> re.Pattern:
    """'*' within one path step, '**/' any number of steps."""
    body = re.escape(files).replace(r"\*\*/", "(?:[^/]+/)*").replace(r"\*", "[^/]*")
    return re.compile(body + r"\Z")


def register_of(relative: str, pointer: str) -> Register | None:
    """The first register whose glob and pointer pattern match; the order of ``REGISTERS`` decides."""
    return next((r for r in _registers_of(relative) if _pattern(r.pointer).match(pointer)), None)


def _statuses(data, named=frozenset(), parts=(), chain=()):
    """(pointer, the enclosing records from the outermost in, value) for every string under a status-like field, or
    under one of the ``named`` fields (those a register names although they do not read like a status)."""
    if isinstance(data, dict):
        if claims.is_schema(data):
            return
        for key, value in data.items():
            if isinstance(value, str) and (key in named or STATUS_FIELD.search(claims.field_name(key))):
                yield claims._pointer((*parts, key)), (*chain, data), value
            else:
                yield from _statuses(value, named, (*parts, key), (*chain, data))
    elif isinstance(data, list):
        for i, value in enumerate(data):
            yield from _statuses(value, named, (*parts, i), chain)


# -- evidence ---------------------------------------------------------------------------------------------------------

_LINE = re.compile(r":\d+(?:-\d+)?\Z")
_REPOSITORY = re.compile(r"[A-Za-z][\w-]*:(?![:\d])(?=[\w.])")                   # DALEOBANKS:app.py, another repository
_REVISION = re.compile(r"git:[0-9a-f]{7,40}:")                                  # git:<sha>:<path>, another revision
_TOKEN = re.compile(r"[\w.-]+(?:/[\w.*-]+)+/?(?:::[\w:\[\].-]+|#[\w/.~-]+|:\d+(?:-\d+)?)?")
_CODE = {".py", ".sh", ".js", ".mjs", ".ts", ".html", ".css", ".yaml", ".yml", ".json", ".toml", ".tla", ".service"}


def references(value, root: Path = ROOT) -> list[str]:
    """The references in an evidence field: a path, a list or map of them, or prose, of which the parts that open
    with a directory of this tree are read."""
    if isinstance(value, dict):
        return [r for item in value.values() for r in references(item, root)]
    if isinstance(value, (list, tuple)):
        return [r for item in value for r in references(item, root)]
    if not isinstance(value, str) or not value.strip():
        return []
    text = value.strip()
    if " " not in text or ("::" in text.split(" ", 1)[0] and "[" in text.split(" ", 1)[0]):
        return [text]                                       # one reference; a parametrized node id may hold a space
    return [t.rstrip(".") for t in _TOKEN.findall(text) if (root / t.split("/", 1)[0]).is_dir()]


def expand(reference: str, document, root: Path = ROOT) -> list[str]:
    """A reference to another record, as the references that record cites: ``mission:C.R8`` (its tests) and
    ``contract:BODY-AUTHORITY`` (its requirements) of the acceptance manifest, and a mechanism of a coverage record."""
    kind, _, name = reference.partition(":")
    manifest = root / "acceptance" / "missions.json"
    if kind == "mission" and manifest.is_file():
        mission, _, rid = name.partition(".")
        cited = [t for m in _document(manifest)["missions"] if m["id"] == mission
                 for r in m["requirements"] + [{"id": x["link"], "tests": x["proof"]} for x in m.get("trace", [])]
                 if r["id"] == rid for t in r.get("tests", [])]
        return cited or [reference]
    contract = root / "acceptance" / "completion-contract.json"
    if kind == "contract" and contract.is_file():
        cited = [e for f in _document(contract)["functions"] if f["id"] == name for e in f["evidence"]]
        return [t for e in cited for t in expand(f"mission:{e}", document, root)] or [reference]
    mechanisms = document.get("mechanisms") if isinstance(document, dict) else None
    if isinstance(mechanisms, dict) and reference in mechanisms:
        return references(mechanisms[reference].get("evidence"), root)
    return [reference]


def _split(reference: str) -> tuple[str, str]:
    """(path, the rest: ::node, #pointer or :line)."""
    for mark in ("::", "#"):
        path, found, rest = reference.partition(mark)
        if found:
            return path, found + rest
    line = _LINE.search(reference)
    return (reference[:line.start()], line.group()) if line else (reference, "")


@functools.lru_cache(maxsize=256)
def _document(path: Path):
    return claims._load(path)


def reference_problem(reference: str, root: Path = ROOT) -> str | None:
    """Why a cited reference is not in this tree, or None. One that names another
    repository or another revision is not judged: nothing here can open it."""
    if _REVISION.match(reference) or (_REPOSITORY.match(reference)
                                      and reference.partition(":")[0] not in ("mission", "contract")):
        return None
    path, rest = _split(reference)
    if "*" in path:
        return None if any(root.glob(path)) else f"{reference}: no file matches"
    if not path or path.startswith(("/", "..")) or not (root / path).exists():
        return f"{reference}: no such file or directory"
    if rest.startswith("::") and path.startswith("tests/"):
        return node_problem(reference, root)
    if rest.startswith("::") or (rest.startswith("#/") and path.endswith(".json")) \
            or (rest.startswith("#") and path.endswith(".md")):
        try:
            resolve(root, reference)
        except (AssertionError, KeyError, IndexError, ValueError, TypeError) as exc:
            return str(exc) if isinstance(exc, AssertionError) else f"{reference}: the pointer names nothing"
    if _LINE.fullmatch(rest or " "):
        last = int(re.split(r"[:-]", rest)[-1])
        if (root / path).is_file() and last > len((root / path).read_text(errors="replace").splitlines()):
            return f"{reference}: the file has fewer lines"
    return None


def establishes(reference: str, root: Path = ROOT, registry: dict | None = None, cache: dict | None = None) -> str:
    """The highest rung this one reference can establish, by what it is. A file in another repository shows at most
    that code is named there."""
    if _REVISION.match(reference):
        reference = reference.split(":", 2)[2]
    elif _REPOSITORY.match(reference):
        return "IMPLEMENTED"
    path = _split(reference)[0]
    parts = path.rstrip("/").split("/")
    if any(p == "evidence" or p.endswith("-evidence") for p in parts) or path.startswith("verifier/runs"):
        return TEST_TIERS[-1]
    if parts[0] == "tests":
        if registry and real_process_nodes([reference], registry, root, cache):
            return TEST_TIERS[-1]
        return "SANDBOX_VERIFIED" if parts[-1].startswith("test_") or not Path(path).suffix else "INTEGRATED"
    if (root / path).is_dir() or Path(path).suffix in _CODE or path.startswith("requirements"):
        return "INTEGRATED" if parts[0] != "docs" else "DESIGNED"
    return "DESIGNED"


# -- the audit --------------------------------------------------------------------------------------------------------

UNCITED = "DESIGNED"                # what a claim that cites nothing can establish: that someone wrote it down
KINDS = ("ABOVE_EVIDENCE", "MISSING_EVIDENCE", "UNMAPPED_VALUE", "NAMES_NO_LEVEL", "UNREGISTERED_FIELD")


class Claim(NamedTuple):
    file: str
    pointer: str
    value: str
    level: str                      # the rung the value states
    ceiling: str | None             # the highest rung its evidence can establish; None: the register cites none
    strongest: str                  # the lower of the two: the strongest truthful level
    evidence: tuple


def levels_of(value: str, vocabulary: Vocabulary) -> tuple[bool, str | None]:
    """(the value is mapped, the rung it states or None). A prose status states its highest label not negated, or the
    vocabulary word it opens with."""
    if not vocabulary.prose:
        return value in vocabulary.values, vocabulary.values.get(value)
    found = [rung for _label, rung in claims.asserted(value) if rung in LADDER]
    word = re.match(r"[A-Za-z_-]+", value)
    opens = word is not None and word.group() in vocabulary.values
    if opens and vocabulary.values[word.group()]:
        found.append(vocabulary.values[word.group()])
    return bool(found) or opens, max(found, key=rank, default=None)


def _files(root: Path) -> list[str]:
    out = []
    for directory, subdirectories, names in os.walk(root):
        subdirectories[:] = sorted(d for d in subdirectories if d not in SKIP_DIRS)
        base = Path(directory).relative_to(root)
        out += [(base / name).as_posix() for name in names if name.lower().endswith(SUFFIXES)]
    return sorted(f for f in out if not is_run_output(f))


def audit(root: Path = ROOT, *, files: list | None = None, registry: dict | None = None,
          vocabularies: dict | None = None) -> dict:
    """{claims, findings, dated, values}: every status claim in the registers, and what is wrong with each."""
    root = Path(root)
    vocabularies = VOCABULARIES if vocabularies is None else vocabularies
    if registry is None:
        registry = {e["file"]: e["starts"] for e in load(MANIFEST)["body_process_tests"]}
    found, out, problems_of, ceiling_of, cache, counts = [], [], {}, {}, {}, {"dated": 0, "values": 0}

    def finding(kind, file, pointer, value, detail):
        found.append({"kind": kind, "file": file, "pointer": pointer, "value": value[:160], "detail": detail})

    for relative in (_files(root) if files is None else files):
        if relative in DATED:
            counts["dated"] += 1
            continue
        try:
            data = claims._load(root / relative)
        except Exception as exc:  # noqa: BLE001 - a status file nothing can read is a finding, never a pass
            finding("UNREGISTERED_FIELD", relative, "", "", f"cannot be read: {type(exc).__name__}")
            continue
        named = frozenset(r.pointer.rsplit("/", 1)[1] for r in _registers_of(relative)) - {"*"}
        for pointer, chain, value in _statuses(data, named):
            counts["values"] += 1
            register = register_of(relative, pointer)
            if register is None:
                finding("UNREGISTERED_FIELD", relative, pointer, value, "no register in acceptance/registers.py covers "
                        "this status field: map it onto the ladder, or register it as saying nothing about evidence")
                continue
            vocabulary = vocabularies[register.vocabulary]
            mapped, level = levels_of(value, vocabulary)
            if not mapped and not vocabulary.prose:
                finding("UNMAPPED_VALUE", relative, pointer, value,
                        f"not a value of the '{register.vocabulary}' vocabulary")
                continue
            if not mapped and register.vocabulary != NOTE:
                finding("NAMES_NO_LEVEL", relative, pointer, value, "a status in prose must name a level of the ladder")
                continue
            held = [record for record in reversed(chain) if any(record.get(f) for f in register.cites or ())]
            record = chain[-1] if not register.enclosing or not held else held[0]
            cited = tuple(dict.fromkeys(e for f in register.cites or () for r in references(record.get(f), root)
                                        for e in expand(r, data, root)))
            for reference in cited:
                if reference not in problems_of:
                    problems_of[reference] = reference_problem(reference, root)
                    ceiling_of[reference] = None if problems_of[reference] else \
                        establishes(reference, root, registry, cache)
                if problems_of[reference]:
                    finding("MISSING_EVIDENCE", relative, pointer, value, problems_of[reference])
            if level is None:
                continue
            ceiling = None
            if register.cites is not None or rank(level) > rank(TEST_TIERS[-1]):
                ceiling = max([c for c in map(ceiling_of.get, cited) if c], key=rank, default=UNCITED)
                if rank(level) > rank(ceiling):
                    finding("ABOVE_EVIDENCE", relative, pointer, value,
                            f"states {level}; what it cites ({', '.join(cited[:3]) or 'nothing'}) establishes at most "
                            f"{ceiling}")
            out.append(Claim(relative, pointer, value, level, ceiling,
                             level if ceiling is None or rank(level) <= rank(ceiling) else ceiling, cited))
    return {"claims": out, "findings": found, **counts}


# -- what is known and open ---------------------------------------------------------------------------------------------

def exceptions(path: Path = EXCEPTIONS) -> list[dict]:
    return json.loads(path.read_text())["exceptions"]


def problems(root: Path = ROOT, *, kept: list | None = None, result: dict | None = None) -> list[str]:
    """Every finding that is not a kept exception, every kept exception that matches no finding, and every drift of a
    vocabulary from its enumeration. Empty means no status claim states more than its evidence can establish."""
    result = audit(root) if result is None else result
    kept = exceptions() if kept is None else kept
    def key(row):                       # with the value: an exception for one wording never excuses another
        return row["file"], row["pointer"], row["kind"], row["value"]

    known, seen = {key(k) for k in kept}, {key(f) for f in result["findings"]}
    return (vocabulary_problems()
            + [f"{f['kind']} {f['file']}#{f['pointer']} {f['value']!r}: {f['detail']}" for f in result["findings"]
               if key(f) not in known]
            + [f"stale exception {kind} {file}#{pointer} {value!r}: no finding matches it; remove it from "
               f"{EXCEPTIONS.name}" for file, pointer, kind, value in sorted(known - seen)])


def _enumeration(source: str) -> set[str]:
    path, _, pointer = source.partition("#")
    if pointer:
        value = _document(ROOT / path)
        for step in pointer.split("/")[1:]:
            value = value[step]
        return set(value)
    path, _, name = source.partition(":")
    if path.endswith(".py"):
        spec = importlib.util.spec_from_file_location("_status_enumeration", ROOT / path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    else:
        module = importlib.import_module(path)
    return set(getattr(module, name))


def vocabulary_problems(vocabularies: dict | None = None) -> list[str]:
    """Where a vocabulary is not total over the enumeration it names, or maps a value onto something that is no rung."""
    out = list(claims.crosswalk_problems())
    for name, vocabulary in (VOCABULARIES if vocabularies is None else vocabularies).items():
        out += [f"vocabulary '{name}': {value} maps onto {rung!r}, not a rung of the acceptance ladder"
                for value, rung in vocabulary.values.items() if rung is not None and rung not in LADDER]
        if vocabulary.source:
            known = _enumeration(vocabulary.source)
            out += [f"vocabulary '{name}': {vocabulary.source} has {value!r}, which the crosswalk does not map"
                    for value in sorted(known - set(vocabulary.values))]
            out += [f"vocabulary '{name}': {value!r} is not in {vocabulary.source}"
                    for value in sorted(set(vocabulary.values) - known)]
    return out


# -- the view -----------------------------------------------------------------------------------------------------------

def print_crosswalk() -> None:
    for rung in LADDER:
        labels = sorted(label for label, at in claims.LABELS.items() if at == rung and label not in LADDER)
        words = [f"{name}: {', '.join(v)}" for name, vocabulary in VOCABULARIES.items() if name != "ladder"
                 if (v := [value for value, at in vocabulary.values.items() if at == rung])]
        print(rung, *([f"labels: {', '.join(labels)}"] if labels else []), *words, sep="\n  ")
    print("says nothing about evidence", *[f"{name}: {', '.join(v)}" for name, vocabulary in VOCABULARIES.items()
          if name != "demanded tier" and (v := [x for x, at in vocabulary.values.items() if at is None])], sep="\n  ")


def print_claims(result: dict, kept: list, *, only: str | None = None) -> None:
    """Every claim: its strongest truthful level, the level it states when that is higher, and where it is."""
    file = None
    for c in result["claims"]:
        if only and only not in c.file:
            continue
        if c.file != file:
            file = c.file
            print(file)
        note = "" if c.strongest == c.level else f"  [states {c.level}: above its evidence]"
        basis = "  [cites no evidence here]" if c.ceiling is None else ""
        print(f"  {c.strongest:<18} {c.pointer}  {c.value[:60]!r}{note}{basis}")
    counts = {rung: sum(c.strongest == rung for c in result["claims"]) for rung in LADDER}
    print(f"{len(result['claims'])} claims in {len({c.file for c in result['claims']})} files; strongest truthful level: "
          + ", ".join(f"{n} {rung}" for rung, n in counts.items() if n))
    print("These are ceilings read from what each claim cites, not measurements: `python -m acceptance run` measures.")
    print(f"{result['dated']} dated reports and all recorded run output are not read here "
          "(acceptance.claims reads their labels).")
    for k in kept:
        print(f"known and open: {k['kind']} {k['file']}#{k['pointer']}: {k['reason']}")
