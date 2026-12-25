"""Capability Genesis: canonical UNIIMENTE morphogenesis as a working mechanism.

When a mission needs a function GREG does not have, it does not stop and it does
not pretend. It opens a CapabilityDeficit, freezes the acceptance test *before*
any candidate exists, then searches reality in resourcefulness order:

    1. an ATTACHED capability with that function            (use what exists)
    2. a VERIFIED, never explicitly detached capability     (attach in signed scope)
       then, for a function with a founder-signed contract, a reconfiguration or composition of ATTACHED
       read-only readers the mission's cone admits (one reader's field, or two chained), found through the
       registry inventory and its GenomeRegistry by signature and judged on the contract (acceptance C.G4)
    3. installed commodity software on this body            (acquire)
       - an executable, or
       - an installed open-source package (DEPEND, greg/mechanisms.py): Mechanism Card
         with version, license, upstream and file digest; GREG's certificate checks
         every answer it gives
    4. a pluggable builder (coding agent / human / model)   (build the residual)
    5. founder escalation                                   (ask, wait)

Every candidate is untrusted. It runs with no network, a scrubbed environment and
a timeout, and is judged by an independent oracle that the candidate never sees.
A passing candidate is registered with provenance (binary path and content hash,
version string, builder identity) as VERIFIED. Attachment still needs either a
founder CAPABILITY_ATTACH command or a founder-signed mission ``auto_attach``
limited to read-only functions. The original mission then resumes; genesis
completion never closes the mission.

An explicit founder DETACHED identity is skipped by automatic discovery,
including when installed software or a builder returns that identity again.
A different independently verified provider can still serve the function.

Self-repair: a formed capability that later fails in service (its built source or
binary changed, or it raises on live input) is quarantined with the failure as
evidence, and the same search runs again as a new deficit generation. A rebuilt
candidate must pass the same frozen oracle *and* run cleanly on the live input
that broke its predecessor (replayed locally in isolation; never sent to a model).

Failure corpus (directive S17.A1): the input that broke a formed capability is kept,
by content, in the body's own store when the capability is quarantined
(``genesis.failure_vector``). Every later candidate for that function, built or
installed, in any mission and after any restart, must run cleanly on every kept
input before it is registered. An input that cannot be kept is recorded with the
reason; one whose stored bytes are damaged is reported unavailable, never dropped.

Cognition deficits (directive 2026-10-07 section 24; section 31 item 14): when the
Competency Compiler finds no method for a geometry it reports ``cognition.<class>:<sub>``
with the inputs the request carries. Genesis then searches, simplest first:

    1. an ATTACHED capability with that function
    2. the registered repertoire (catalog families and the executable genome library), read
       through the compiler's own rows (``compiler.family_rows``: native class, inputs, frozen
       admission evidence, relaxations), so a candidate is exactly a family the compiler routes
       to once attached; a registered, withheld one is reported, never attached
    3. installed open-source mechanisms whose declared geometry serves the residual
       (``signature``), qualified like any package: Mechanism Card, frozen oracle drawn from
       admission instance generators on development seeds only, GREG's certificate
    4. a builder against a founder-signed contract, then the founder

The residual is matched exactly as the compiler reported it (its declared geometry and every
input), and the founder is offered what the latest search pass found. Nothing found for a
cognition deficit is ever attached by GREG, not even under a mission's ``auto_attach``: the
mission waits on the compiler's open ask for one of the candidates, else records one founder ask
(greg/asks.py) naming them. After the founder's attach, the compiler routes the geometry to the
formed mechanism, accepts each answer only on GREG's certificate, and the answer's own receipt
settles like any method's.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import random
import stat
import subprocess
import sys
import tempfile
import time

from greg.capabilities import (CapabilityError, CapabilityManifest, InvocationContext, installed_binary,
                               run_isolated)
from greg.artifacts import ArtifactStore
from greg.background import BuildHandedOff
from greg import builders, documents, licensing, mechanisms, recombine
from greg.cognition import assignment, flow, linear, network, spanning
from greg.journal import Journal, iso
from greg.mechanisms import PackageCandidate
from provenance.ledger import sha256_json


# -- frozen acceptance oracles ------------------------------------------------------
# An oracle produces test vectors and judges outputs. It is written before any
# candidate is searched and is never passed to a candidate.

def _vectors_hash(seed: int):
    rng = random.Random(seed)
    cases = []
    for index in range(6):
        size = rng.choice([0, 1, 17, 1024, 65537, rng.randint(2, 5000)])
        data = bytes(rng.getrandbits(8) for _ in range(size))
        cases.append({"name": f"case{index}.bin", "data": data,
                      "expected": hashlib.sha256(data).hexdigest()})
    return cases


def _vectors_wordcount(seed: int):
    rng = random.Random(seed)
    words = ["alpha", "beta", "gamma", "delta", "ñandú", "egregore", "x"]
    cases = []
    for index in range(6):
        text = "\n".join(" ".join(rng.choice(words) for _ in range(rng.randint(0, 12)))
                         for _ in range(rng.randint(0, 6)))
        cases.append({"name": f"case{index}.txt", "data": text.encode(), "expected": len(text.split())})
    return cases


# What settles a started builder call (genesis.build_started): a candidate, a billed failure (its bill booked), or
# a failure. Every reader of the build reservation uses this one set (Genesis, MissionBook, Mission Control, SOPs).
EARLIER_BUILDS = 4      # rejected builds of a function run again before a builder is paid: each costs up to three runs
EARLIER_LESSONS = 8     # lines of what they failed that one builder prompt may carry
REAL_INPUT = "an earlier implementation raised on real input ({}); handle arbitrary text without raising"
SETTLES_BUILD = ("genesis.built", "genesis.unbuilt", "genesis.build_failed")


@dataclass(frozen=True)
class Candidate:
    """How one installed tool realizes a function: argv template and output parser."""
    binary_name: str
    argv: tuple                        # tokens; "{binary}" and "{file}" are substituted
    parse: str                         # parser id below
    # Installed binaries run alongside, on the same file, whose raw output the function's derive step reads
    # (pdfimages beside pdftotext: which pages carry an image). Each is pinned by hash in the manifest; one
    # that is missing on the body is reported as missing, never assumed.
    companions: tuple = ()             # ((binary_name, argv), ...)


PARSERS = {
    "first_hex_token": lambda out: out.split()[0].lower() if out.split() else "",
    "last_hex_token": lambda out: out.strip().split()[-1].lower() if out.split() else "",
    "first_int": lambda out: int(out.split()[0]) if out.split() else -1,
    "words": documents.fold,               # whitespace collapsed, in the folded comparison form (DOC-5)
    "text": lambda out: out[:-1] if out.endswith("\n") else out,     # the output as printed, one final newline off
    "lines": lambda out: out.splitlines(),
}

# Discovery by behaviour (acceptance C.G3): a function with a founder-signed contract and no catalog entry is
# tried against installed tools before any builder is commissioned. The set is fixed and auditable: each entry is a
# POSIX/coreutils filter that reads the one file it is given and writes only stdout. Nothing here is found by
# scanning PATH for arbitrary programs, and every run is the acquired-binary run (isolated, no network, output,
# memory and time ceilings) on a copy in a throwaway directory. A match proves behaviour on the contract's
# vectors, never meaning: the founder's contract is the whole acceptance.
DISCOVERY_TEMPLATES = (
    Candidate("wc", ("{binary}", "-l", "{file}"), "first_int"),
    Candidate("wc", ("{binary}", "-w", "{file}"), "first_int"),
    Candidate("wc", ("{binary}", "-c", "{file}"), "first_int"),
    Candidate("wc", ("{binary}", "-m", "{file}"), "first_int"),
    Candidate("wc", ("{binary}", "-L", "{file}"), "first_int"),
    Candidate("sha256sum", ("{binary}", "--", "{file}"), "first_hex_token"),
    Candidate("sha1sum", ("{binary}", "--", "{file}"), "first_hex_token"),
    Candidate("sha512sum", ("{binary}", "--", "{file}"), "first_hex_token"),
    Candidate("md5sum", ("{binary}", "--", "{file}"), "first_hex_token"),
    Candidate("b2sum", ("{binary}", "--", "{file}"), "first_hex_token"),
    Candidate("cksum", ("{binary}", "{file}"), "first_int"),
    Candidate("sort", ("{binary}", "--", "{file}"), "lines"),
    Candidate("sort", ("{binary}", "-u", "--", "{file}"), "lines"),
    Candidate("sort", ("{binary}", "-n", "--", "{file}"), "lines"),
    Candidate("uniq", ("{binary}", "--", "{file}"), "lines"),
    Candidate("tac", ("{binary}", "--", "{file}"), "lines"),
    Candidate("head", ("{binary}", "-n", "1", "--", "{file}"), "text"),
    Candidate("tail", ("{binary}", "-n", "1", "--", "{file}"), "text"),
    Candidate("base64", ("{binary}", "-w", "0", "--", "{file}"), "text"),
)

CATALOG = {
    "hash.sha256": {
        "description": "SHA-256 digest of one file",
        "oracle": _vectors_hash, "output_field": "sha256",
        "candidates": (Candidate("sha256sum", ("{binary}", "--", "{file}"), "first_hex_token"),
                       Candidate("shasum", ("{binary}", "-a", "256", "{file}"), "first_hex_token"),
                       Candidate("openssl", ("{binary}", "dgst", "-sha256", "{file}"), "last_hex_token")),
    },
    "text.wordcount": {
        "description": "Whitespace-separated word count of one text file",
        "oracle": _vectors_wordcount, "output_field": "words",
        "candidates": (Candidate("wc", ("{binary}", "-w", "{file}"), "first_int"),),
    },
    # Directive 2026-10-22 (open-source metabolism): reading a PDF is commodity software, acquired, never rebuilt.
    "document.text": {
        "description": "The words of a PDF in reading order, whitespace-normalized (text drawn in a standard font; "
                       "no OCR of scanned images)",
        "oracle": documents.oracle_document_text, "output_field": "text", "derive": documents.find_phrase,
        "candidates": (Candidate("pdftotext", ("{binary}", "-enc", "UTF-8", "-q", "{file}", "-"), "words",
                                 companions=(("pdfimages", ("{binary}", "-list", "{file}")),)),),
    },
    # Open-source packages (founder correction 2026-10-01, #144): installed engines, never installed by GREG.
    "graph.shortest_path": {
        "kind": "package", "description": "Every shortest distance from a source over nonnegative weights, and the "
                                          "path to an optional target, with an optimality certificate",
        "oracle": network.oracle_shortest, "oracle_kind": "Bellman-Ford in exact fractions (GREG)",
        "output_field": "certified", "normalize": network.normalize_shortest, "certify": network.certify_shortest,
        "judge": network.judge_shortest, "probe": network.probe_shortest, "size": network.size,
        "baseline": ("local binary-heap Dijkstra (plain Python)", network.local_dijkstra, "distances"),
        "project": [("cognition.graph", "PR #140 op: one s-t path, checked for validity but not optimality; no "
                                        "distances or unreachability certificate")],
        "candidates": (
            PackageCandidate("networkx", "networkx", "networkx.shortest_path",
                             ("networkx/__init__.py", "networkx/classes/", "networkx/algorithms/shortest_paths/",
                              "networkx/utils/", "networkx/exception.py"),
                             "Dijkstra with predecessor lists (networkx.dijkstra_predecessor_and_distance)",
                             "nonnegative finite weights; GREG keeps the lightest of parallel edges"),
            PackageCandidate("scipy", "scipy.sparse.csgraph", "scipy.shortest_path",
                             ("scipy/__init__.py", "scipy/sparse/csgraph/"),
                             "compiled Dijkstra on a sparse matrix (scipy.sparse.csgraph.dijkstra)",
                             "nonnegative finite weights in float64; GREG keeps the lightest of parallel edges, "
                             "since the sparse matrix would sum them", ("numpy",))),
    },
    "graph.max_flow": {
        "kind": "package", "description": "Maximum flow from a source to a sink over integer arc capacities, with a "
                                          "minimum cut as its certificate",
        "oracle": network.oracle_max_flow, "oracle_kind": "brute-force minimum cut over every source side (GREG)",
        "output_field": "certified", "normalize": network.normalize_max_flow, "certify": network.certify_max_flow,
        "judge": network.judge_max_flow, "probe": network.probe_max_flow, "size": network.size,
        "baseline": ("local Edmonds-Karp (plain Python)", network.local_edmonds_karp, "value"),
        "project": [("cognition.graph", "PR #140 op: shortest paths only; no flow")],
        "candidates": (
            PackageCandidate("networkx", "networkx", "networkx.max_flow",
                             ("networkx/__init__.py", "networkx/classes/", "networkx/algorithms/flow/",
                              "networkx/utils/", "networkx/exception.py"),
                             "preflow-push maximum flow (networkx.maximum_flow)",
                             "integer capacities, total at most 2^31-1; directed arcs"),
            PackageCandidate("scipy", "scipy.sparse.csgraph", "scipy.max_flow",
                             ("scipy/__init__.py", "scipy/sparse/csgraph/"),
                             "compiled Dinic maximum flow (scipy.sparse.csgraph.maximum_flow)",
                             "int32 capacities, total at most 2^31-1; directed arcs", ("numpy",))),
    },
}


CATALOG["lp.optimize"] = {
    "kind": "package", "description": "Maximize or minimize a linear objective under linear constraints and bounds, "
                                      "with a duality certificate",
    "oracle": linear.oracle_lp, "oracle_kind": "vertex enumeration in exact fractions (GREG)",
    "output_field": "certified", "normalize": linear.normalize_lp, "certify": linear.certify_lp,
    "certificate_error": linear.CertificateError, "runners": linear.RUNNERS, "follow_up": linear.follow_up_lp,
    "judge": linear.judge_lp, "probe": linear.probe_lp, "size": linear.size,
    "inputs": {"variables": "list", "objective": "dict", "constraints": "list"},
    # a compile request for a continuous linear programme reaches this engine once formed and attached: the
    # catalogued cognition.optimization reads the same inputs but takes integer models only
    "signature": {"classes": ("optimization",), "required": ("variables", "objective", "constraints"),
                  "optional": ()},
    "evidence_type": "optimality_certificate",
    "baseline": ("none simple at this size: GREG's exact vertex enumeration is exponential and serves only as "
                 "the oracle", None, None),
    "project": [("cognition.optimization", "PR #140 op: integer CP-SAT models; no continuous optimum and no dual "
                                           "certificate"),
                ("cognition.cortex.optimization.cpsat", "cortex organ: integer variables only")],
    "candidates": (
        PackageCandidate("scipy", "scipy.optimize", "scipy.lp", ("scipy/__init__.py", "scipy/optimize/_linprog",
                                                                  "scipy/optimize/_highspy/", "scipy/optimize/__init__.py"),
                         "HiGHS dual simplex and interior point (scipy.optimize.linprog, method='highs')",
                         "at most 500 variables and 2,000 constraints; coefficients up to 1e9", ("numpy",)),
        PackageCandidate("ortools", "ortools.linear_solver.pywraplp", "ortools.lp",
                         ("ortools/__init__.py", "ortools/linear_solver/"),
                         "GLOP primal and dual simplex (ortools.linear_solver)",
                         "at most 500 variables and 2,000 constraints; coefficients up to 1e9",
                         ("numpy", "protobuf"))),
}
# Cognition mechanisms (directive 2026-10-07 section 24): installed engines Genesis forms for a residual geometry
# the Competency Compiler reports. ``signature`` is the geometry each serves; nothing else routes to it.
CATALOG[assignment.FUNCTION] = {
    "kind": "package", "signature": assignment.SIGNATURE, "evidence_type": "optimality_certificate",
    "description": "Least-cost (or greatest-value) assignment of the rows of a cost matrix to distinct columns, with "
                   "a linear-programming dual certificate",
    "oracle": assignment.oracle_assignment,
    "oracle_kind": "brute force over every injective map in exact integers, on fixed cases and on flock admission "
                   "instances from development seeds only (GREG)",
    "output_field": "certified", "normalize": assignment.normalize_assignment,
    "certify": assignment.certify_assignment, "certificate_error": assignment.CertificateError,
    "runners": assignment.RUNNERS, "judge": assignment.judge_assignment, "probe": assignment.probe_assignment,
    "size": assignment.size, "inputs": {"costs": "list", "maximize": "bool"},
    "baseline": ("local Hungarian algorithm (plain Python)", assignment.local_hungarian, "total"),
    "project": [("cognition.optimization", "integer CP-SAT models: an assignment must first be written as a formal "
                                           "model, and no dual certificate is returned"),
                ("cognition.assignment_lsa", "a genome in the registered repertoire on the same engine "
                                             "(scipy.optimize.linear_sum_assignment) with its own certificate; it "
                                             "reads cost_matrix (integer costs, rows <= columns, minimisation only), "
                                             "so a request carrying costs does not fit it, and a request carrying "
                                             "cost_matrix is routed to it once the founder attaches it")],
    "same_engine": [("networkx", "bipartite.minimum_weight_full_matching defers to SciPy's linear_sum_assignment: "
                                 "the same engine, not an alternative")],
    "candidates": (
        PackageCandidate("scipy", "scipy.optimize", "scipy.assignment",
                         ("scipy/__init__.py", "scipy/optimize/__init__.py", "scipy/optimize/_lsap"),
                         "shortest augmenting path assignment in compiled code (scipy.optimize.linear_sum_assignment)",
                         "rectangular matrices up to 200 x 200; finite costs up to 1e12 in magnitude, solved in "
                         "float64; GREG's certificate is exact", ("numpy",)),
        PackageCandidate("ortools", "ortools.graph.python.linear_sum_assignment", "ortools.assignment",
                         ("ortools/__init__.py", "ortools/graph/python/__init__.py",
                          "ortools/graph/python/linear_sum_assignment"),
                         "cost-scaling assignment (OR-Tools SimpleLinearSumAssignment)",
                         "integer costs only: GREG's runner refuses non-integer costs, so it cannot qualify where the "
                         "frozen oracle has real-valued costs; rectangular matrices padded with zero-cost rows")),
}
CATALOG["graph.spanning_tree"] = {
    "kind": "package", "description": "The cheapest set of links connecting every site of an undirected network "
                                      "(a minimum spanning forest), with a cycle-property certificate",
    "oracle": spanning.oracle_spanning, "oracle_kind": "brute force over every edge subset (GREG)",
    "output_field": "certified", "normalize": spanning.normalize_spanning, "certify": spanning.certify_spanning,
    "certificate_error": spanning.CertificateError, "runners": spanning.RUNNERS, "judge": spanning.judge_spanning,
    "probe": spanning.probe_spanning, "size": spanning.size, "inputs": {"edges": "list"},
    "baseline": ("local Kruskal with union-find (plain Python)", spanning.local_kruskal, "total"),
    "project": [("cognition.graph", "shortest paths only; no spanning forest")],
    "candidates": (
        PackageCandidate("networkx", "networkx", "networkx.spanning_tree",
                         ("networkx/__init__.py", "networkx/classes/", "networkx/algorithms/tree/",
                          "networkx/utils/", "networkx/exception.py"),
                         "Kruskal minimum spanning forest (networkx.minimum_spanning_tree)",
                         "at most 2,000 sites and 20,000 links; GREG keeps the lightest of parallel links"),
        PackageCandidate("scipy", "scipy.sparse.csgraph", "scipy.spanning_tree",
                         ("scipy/__init__.py", "scipy/sparse/csgraph/"),
                         "compiled Kruskal on a sparse matrix (scipy.sparse.csgraph.minimum_spanning_tree)",
                         "csgraph reads 0 as no link, so the runner shifts every weight by one constant (a tree's "
                         "edge count is fixed, so the optimum is unchanged)", ("numpy",))),
}
CATALOG["flow.min_cost"] = {
    "kind": "package", "description": "Send stated supplies to stated demands over capacitated arcs at the least "
                                      "total cost, with a no-cheaper-rerouting certificate",
    "oracle": flow.oracle_min_cost, "oracle_kind": "brute force over every whole-number flow (GREG)",
    "output_field": "certified", "normalize": flow.normalize_min_cost, "certify": flow.certify_min_cost,
    "certificate_error": flow.CertificateError, "runners": flow.RUNNERS, "judge": flow.judge_min_cost,
    "probe": flow.probe_min_cost, "size": flow.size, "inputs": {"arcs": "list", "supplies": "dict"},
    "baseline": ("local successive shortest paths (plain Python)", flow.local_successive_shortest_paths,
                 "total_cost"),
    "project": [("lp.optimize", "formed function: a transport LP has the same optimum, but GREG would certify a "
                                "continuous plan; whole-number shipments need the network certificate"),
                ("graph.max_flow", "formed function: moves the most, not the cheapest")],
    "candidates": (
        PackageCandidate("networkx", "networkx", "networkx.min_cost",
                         ("networkx/__init__.py", "networkx/classes/", "networkx/algorithms/flow/",
                          "networkx/utils/", "networkx/exception.py"),
                         "primal network simplex (networkx.network_simplex)",
                         "at most 1,000 sites and 5,000 arcs; whole-number supplies and capacities"),
        PackageCandidate("ortools", "ortools.graph.python.min_cost_flow", "ortools.min_cost",
                         ("ortools/__init__.py", "ortools/graph/python/__init__.py",
                          "ortools/graph/python/min_cost_flow"),
                         "cost-scaling push-relabel (OR-Tools SimpleMinCostFlow)",
                         "integer costs (GREG scales decimals once); whole-number supplies and capacities")),
}
for _spec in CATALOG.values():
    if _spec.get("kind") == "package":
        _spec.setdefault("certificate_error", network.CertificateError)
        _spec.setdefault("runners", network.RUNNERS)

COGNITION_SEARCH = ["attached", "verified_detached", "genome_library", "installed_package", "builder", "founder"]
CONTROL_INPUTS = ("formalization_complete",)        # compiler-level flags carried in data; no method reads them
# The compiler's own bound on a request's inputs (contracts.strict_data): a deficit naming more did not come from it
# and is matched to nothing. Input names are never bounded or filtered: a family fits when its native inputs are among
# the request's, so an extra name never stops a fit, and a formed mechanism serves only an exact set of names, so an
# extra name always does, exactly as in the compiler. SHOWN_NAME bounds only how a name is quoted in a route.
MAX_INPUTS, SHOWN_NAME = 1000, 64


def genomes_by_signature(genomes, inputs: dict) -> list:
    """Genomes in ``genomes`` (a capabilities.genome.GenomeRegistry) whose required inputs are exactly ``inputs``'
    keys (an optional input's type ends in ``?``), in registration order. A query of the library by interface,
    never an instantiation. It lives here, not on GenomeRegistry, because capabilities/genome.py is frozen code of
    the Cortex held-out evaluation (cortex/evaluation/run.py FROZEN_CODE, freeze-v0.2.4.json)."""
    wanted = set(inputs)
    return [g for g in genomes._genomes.values()
            if {k for k, kind in g.interface.get("inputs", {}).items() if not str(kind).endswith("?")} == wanted]


def is_cognition_deficit(function: str) -> bool:
    """A residual geometry the Competency Compiler reported (``cognition.<class>:<sub>``), as opposed to a
    capability's own function (``cognition.exact``) or a catalogued mechanism function."""
    return function.startswith("cognition.") and ":" in function and function not in CATALOG


def is_epistemic_class(geometry) -> bool:
    from greg.cognition.genomes.contract import EPISTEMIC_CLASSES
    return isinstance(geometry, str) and geometry in EPISTEMIC_CLASSES


def cognition_record(function: str, deficit: dict | None = None) -> dict:
    """The residual geometry Genesis searches for: the epistemic class and the inputs the request carries.

    Built from the compiler's ``capability_deficit`` when the mission engine passes it, exactly as reported: the
    declared geometry is kept as given (one that is not an epistemic class matches no family and no mechanism,
    which is the compiler's own result; an undeclared one matches by inputs alone, as in the compiler), and every
    input name is kept whole, whatever its length. An entry that is not a name (a receipt keeps a name longer than
    its text bound as a digest) is counted in ``unnamed_inputs``: it is no family's native input, so the family fit
    is unchanged, and no formed mechanism reads it, so none is matched. More inputs than the compiler's bound are
    refused: the residual is then matched to nothing. Without a deficit the record comes from the function name
    alone, with no inputs (nothing then matches by inputs, so the search ends with the founder)."""
    head, _, sub = function.removeprefix("cognition.").partition(":")
    raw = deficit if isinstance(deficit, dict) else {}
    geometry = raw.get("geometry") if isinstance(raw.get("geometry"), dict) else None
    # the compiler names an undeclared geometry "unknown" in the function; its own geometry is then None
    declared = geometry.get("geometry") if geometry is not None else (None if head == "unknown" else head)
    inputs = raw.get("required_inputs")
    known = isinstance(inputs, list) and len(inputs) <= MAX_INPUTS
    named = raw.get("acquisition_candidates") if isinstance(raw.get("acquisition_candidates"), list) else []
    record = {"geometry": declared,
              "subgeometry": str((geometry or {}).get("subgeometry") or sub or "")[:120] or None,
              "required_inputs": sorted({x for x in inputs if isinstance(x, str)}) if known else [],
              "inputs_known": known,
              "named_by_compiler": [{"mechanism": str(c.get("mechanism"))[:200],
                                     "supersedes": str(c.get("supersedes") or c.get("subregion") or "")[:120]}
                                    for c in named[:5] if isinstance(c, dict)]}
    unnamed = sum(1 for x in inputs if not isinstance(x, str)) if known else 0
    if unnamed:
        record["unnamed_inputs"] = unnamed
    if isinstance(inputs, list) and not known:
        record["inputs_refused"] = {"why": f"{len(inputs)} inputs exceed the compiler's bound of {MAX_INPUTS}",
                                    "inputs_digest": sha256_json({"inputs": inputs})}
    return record


def compiler_tried(deficit) -> list[list[str]] | None:
    """The formed mechanisms the compile that reported this deficit ran and got no certified answer from
    (``compiler._formed_tried``), as ``[capability_id, digest]`` pairs, else None (a deficit that does not say)."""
    rows = deficit.get("tried") if isinstance(deficit, dict) else None
    if not isinstance(rows, list):
        return None
    return [[r[0], r[1]] for r in rows[:MAX_INPUTS] if isinstance(r, (list, tuple)) and len(r) == 2
            and all(isinstance(x, str) and 0 < len(x) <= 200 for x in r)]


def compiler_fitting(deficit) -> list[dict] | None:
    """The methods the compiler found fitting the request (``compiler.fitting``: genome families, cortex organs,
    compositions), as its capability deficit reports them, else None (a deficit the compiler did not report). The
    need is served once one of them can run (``compiler.runnable``). An entry that is not such a row is dropped: it
    names nothing the compiler routes to, so it could never serve the need."""
    from greg.cognition import compiler
    rows = deficit.get("fitting") if isinstance(deficit, dict) else None
    if not isinstance(rows, list):
        return None
    return [{"method": r["method"], "kind": r["kind"], "operation": r["operation"]} for r in rows[:MAX_INPUTS]
            if isinstance(r, dict) and r.get("kind") in compiler.FIT_KINDS
            and isinstance(r.get("method"), str) and 0 < len(r["method"]) <= 200
            and isinstance(r.get("operation"), str) and 0 < len(r["operation"]) <= 200]


def residual_mechanisms(record: dict) -> list[str]:
    """Catalogued installed mechanisms that serve a residual record exactly as the compiler would route to them: a
    mechanism reads an exact set of input names, so an input that is not a name leaves none."""
    if record.get("unnamed_inputs"):
        return []
    return cognition_mechanisms(record["required_inputs"], record["geometry"])


def shown(names, n: int = 12) -> list[str]:
    """Up to ``n`` input names as a route quotes them: a name longer than SHOWN_NAME keeps a prefix and its length."""
    return [x if len(x) <= SHOWN_NAME else f"{x[:SHOWN_NAME - 24]}... ({len(x)} characters)" for x in list(names)[:n]]


def cognition_mechanisms(inputs, geometry: str | None) -> list[str]:
    """Catalogued installed mechanisms whose declared geometry serves this residual: the same epistemic class (or
    none declared), every required input present, and no input the mechanism would not read."""
    provided = set(inputs) - set(CONTROL_INPUTS)
    out = []
    for function, spec in CATALOG.items():
        signature = spec.get("signature")
        if not signature or (geometry and geometry not in signature["classes"]):
            continue
        if set(signature["required"]) <= provided <= set(signature["required"]) | set(signature["optional"]):
            out.append(function)
    return out


def formed_cognition(registry, data: dict, geometry: str | None) -> list:
    """(manifest, adapter) for every usable capability Genesis formed for this geometry. Usable means ATTACHED,
    which only the founder's command does for these."""
    out = []
    for function in cognition_mechanisms(data, geometry):
        for manifest in registry.by_function(function):
            if is_formed(manifest) and registry.usable(manifest.capability_id)[0]:
                out.append((manifest, registry.adapters[manifest.capability_id]))
    return out


def project_formed(registry, journal) -> None:
    """Register on a read-only registry projection (``greg.cognition.cortex.registry_view``) every installed
    open-source mechanism Genesis registered on this body's journal, with its package adapter and registration
    state; the projection then applies the journal's later state changes (the founder's attach, a quarantine).
    It records nothing and trusts nothing: every call re-pins the package and checks GREG's certificate. So a
    separate appraisal re-observes a formed answer exactly as the body produced it."""
    latest = {}
    for event in journal.replay("capability.registered"):
        data = event.payload
        if (data.get("origin") or {}).get("kind") == "package" \
                and str(data["manifest"].get("provider", "")).startswith("installed:python:"):
            latest[data["manifest"]["capability_id"]] = data
    for cid, data in latest.items():
        origin = data["origin"]
        candidate = next((c for c in CATALOG.get(origin["function"], {}).get("candidates", ())
                          if isinstance(c, PackageCandidate) and c.runner == origin["runner"]), None)
        if candidate is not None and cid not in registry.manifests:
            registry.register(CapabilityManifest.from_dict(data["manifest"]),
                              package_adapter(origin["function"], candidate), state=data.get("state", "VERIFIED"))


def run_formed(manifest, adapter, data: dict) -> dict:
    """One call of a formed cognition mechanism on the inputs its signature reads; the adapter re-pins the package
    and accepts the engine's claim only on GREG's certificate (CapabilityError otherwise)."""
    signature = CATALOG[manifest.function]["signature"]
    params = {k: data[k] for k in (*signature["required"], *signature["optional"]) if k in data}
    with tempfile.TemporaryDirectory(prefix="greg-formed-") as tmp:
        return adapter(params, InvocationContext(workspace=Path(tmp), read_roots=(), secrets=None, manifest=manifest))


def _refusing_adapter(why: str):
    """The adapter of a restored capability that has nothing left to run: a founder attach may reach it, it never serves."""
    def adapter(params, ctx):
        raise CapabilityError(f"cannot run: {why}")
    return adapter


def package_adapter(function: str, candidate: PackageCandidate):
    """Adapter bound to one qualified package; re-pinned and certificate-checked on every call.

    ``adapter.batch`` answers many requests in one isolated run under the same pin check, and
    certifies each answer separately; a refused answer is returned in its place, never hidden."""
    spec = CATALOG[function]

    def pinned(ctx):
        prov = ctx.manifest.provenance
        dist = mechanisms.installed(candidate.distribution)
        if dist is None or dist.version != prov["version"] \
                or mechanisms.digest(dist, candidate.digest_paths)[0] != prov["package_digest"]:
            raise CapabilityError("capability refused: package changed since qualification; quarantine required")
        return prov

    def settle(request, claim, prov):
        if "error" in claim:
            raise CapabilityError(f"capability refused: package {candidate.distribution} raised "
                                  f"{claim['error'][:200]}")
        try:
            answer = spec["certify"](request, claim["result"])
            if answer.get("follow_up") and spec.get("follow_up"):
                # The engine's negative claim is proved or refuted by a second, certified solve.
                extras = mechanisms.run(candidate, spec["runners"][candidate.runner], answer["follow_up"],
                                        location=prov["location"], version=prov["version"])
                if any("error" in e for e in extras):
                    raise CapabilityError(f"capability refused: package {candidate.distribution} raised "
                                          f"{next(e['error'] for e in extras if 'error' in e)[:200]}")
                answer = spec["follow_up"](request, answer, [e["result"] for e in extras])
        except spec["certificate_error"] as exc:
            raise CapabilityError(f"capability refused: package output failed its certificate: {exc}") from exc
        answer.pop("follow_up", None)
        return {**answer, "engine": f"{candidate.distribution} {prov['version']}", "license": prov["license"],
                "authority_created": False}

    def adapter(params, ctx: InvocationContext):
        request = spec["normalize"](params)          # competence is enforced before the engine sees anything
        prov = pinned(ctx)
        [claim] = mechanisms.run(candidate, spec["runners"][candidate.runner], [request],
                                 location=prov["location"], version=prov["version"])
        return settle(request, claim, prov)

    def batch(params_list, ctx: InvocationContext) -> list:
        requests = []
        for params in params_list:
            try:
                requests.append(spec["normalize"](params))
            except CapabilityError as exc:
                requests.append(exc)
        prov = pinned(ctx)
        valid = [r for r in requests if not isinstance(r, Exception)]
        claims = iter(mechanisms.run(candidate, spec["runners"][candidate.runner], valid, location=prov["location"],
                                     version=prov["version"], cpu_seconds=60) if valid else [])
        out = []
        for request in requests:
            if isinstance(request, Exception):
                out.append(request)
                continue
            try:
                out.append(settle(request, next(claims), prov))
            except CapabilityError as exc:
                out.append(exc)
        return out

    adapter.batch = batch
    return adapter


# An acquired binary runs under ceilings it cannot raise: its stdout and stderr go to files in the
# workspace, and RLIMIT_FSIZE stops it at the first byte past the output ceiling (SIGXFSZ), so an oversized
# answer is refused without ever being buffered; RLIMIT_AS bounds its memory (a decompression bomb). The
# limiter is the standard library's ``resource`` applied in a child of the isolated process, then ``execv``.
BINARY_MEMORY = 2 * 1024 ** 3
BINARY_SECONDS = 30                      # wall clock per run (run_isolated's default, now stated and typed)
VERSION_LINE = 200                       # characters of a binary's --version kept on its card
_LIMITER = (
    "import os, resource, signal, sys\n"
    "signal.signal(signal.SIGXFSZ, signal.SIG_DFL)\n"     # Python ignores it; the binary must die at the ceiling
    "out, err, cap, mem = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])\n"
    "for fd, path in ((1, out), (2, err)):\n"
    "    f = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)\n"
    "    os.dup2(f, fd)\n"
    "    os.close(f)\n"
    "resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))\n"
    "try:\n"
    "    resource.setrlimit(resource.RLIMIT_AS, (mem, mem))\n"
    "except (ValueError, OSError):\n"
    "    if sys.platform.startswith('linux'):\n"     # enforceable here: a ceiling that did not take is a refusal
    "        raise\n"
    "os.execv(sys.argv[5], sys.argv[5:])\n")


def ceilings() -> dict:
    """The ceilings an acquired binary runs under on this body, as the qualification report states them."""
    return {"output_bytes": mechanisms.MAX_OUTPUT, "memory_bytes": BINARY_MEMORY,
            "memory_enforced": sys.platform.startswith("linux"),
            "memory_note": None if sys.platform.startswith("linux") else "RLIMIT_AS is not enforced on this platform"}


def _read_spool(path: Path, limit: int) -> bytes | None:
    """Read a spool file the binary may have tampered with: never through a link, never a FIFO or a device,
    and never more than ``limit + 1`` bytes. None when it is missing."""
    import stat as stat_module
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:                   # ELOOP: the binary replaced its spool file with a link
        raise CapabilityError(f"capability refused: spool file {path.name} was replaced ({exc.strerror})") from None
    try:
        if not stat_module.S_ISREG(os.fstat(fd).st_mode):
            raise CapabilityError(f"capability refused: spool file {path.name} is no longer a regular file")
        chunks, left = [], limit + 1
        while left > 0 and (chunk := os.read(fd, min(left, 1 << 20))):
            chunks.append(chunk)
            left -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _run_bounded(argv: list, workspace: Path, name: str) -> tuple[int, bytes, str]:
    """Run one acquired binary under the output and memory ceilings; (returncode, stdout, stderr tail)."""
    import secrets
    import signal
    tag = secrets.token_hex(8)
    out, err = workspace / f".out-{tag}", workspace / f".err-{tag}"
    try:
        try:
            proc = run_isolated([sys.executable, "-I", "-c", _LIMITER, str(out), str(err),
                                 str(mechanisms.MAX_OUTPUT + 1), str(BINARY_MEMORY), *argv], cwd=workspace,
                                timeout=BINARY_SECONDS)
        except subprocess.TimeoutExpired:
            raise CapabilityError(f"{name} did not finish within {BINARY_SECONDS}s",
                                  failure_class="transient") from None
        if proc.returncode == -signal.SIGXFSZ:
            raise CapabilityError(f"capability refused: {name} output exceeds {mechanisms.MAX_OUTPUT} bytes "
                                  "(killed at the ceiling by SIGXFSZ, never buffered)")
        stdout = _read_spool(out, mechanisms.MAX_OUTPUT) or b""
        if len(stdout) > mechanisms.MAX_OUTPUT:
            raise CapabilityError(f"capability refused: {name} output exceeds {mechanisms.MAX_OUTPUT} bytes "
                                  "(stopped at the ceiling, never buffered)")
        tail = (_read_spool(err, mechanisms.MAX_OUTPUT) or b"")[-400:]
        return proc.returncode, stdout, tail.decode("utf-8", errors="replace")
    finally:
        out.unlink(missing_ok=True)
        err.unlink(missing_ok=True)


def _exit_refusal(name: str, returncode: int, stderr: str) -> CapabilityError:
    """What a non-zero exit says. A binary reading arbitrary files refuses inputs it cannot read (pdftotext exits 1
    on a file that is not a PDF, 99 on one with no pages): that is the world, never evidence against the binary,
    so it is untyped and matches no fault marker. A kill at a ceiling GREG set (memory, CPU) is a budget. Evidence
    against the binary itself is a changed hash or a failed oracle, typed where those are raised."""
    import signal
    tail = stderr[-200:]
    if returncode in (-signal.SIGKILL, -signal.SIGXCPU) or (
            returncode == -signal.SIGABRT and ("bad_alloc" in tail or "memory" in tail.lower())):
        return CapabilityError(f"{name} stopped at a resource ceiling (signal {-returncode}): {tail}".rstrip(": "),
                               failure_class="budget_exceeded")
    return CapabilityError(f"{name} could not read this input (exit status {returncode}): {tail}".rstrip(": "))


def _companion_outputs(candidate: Candidate, path: Path, ctx: InvocationContext) -> dict:
    """Run each pinned companion binary on the same file; its raw output, or None when it is not on this body."""
    pinned = ctx.manifest.provenance.get("companions") or {}
    outputs = {}
    for name, template in candidate.companions:
        entry = pinned.get(name)
        if not entry:
            outputs[name] = None
            continue
        if hashlib.sha256(Path(entry["binary"]).read_bytes()).hexdigest() != entry["binary_sha256"]:
            raise CapabilityError(f"installed {name} changed since verification; quarantine required",
                                  failure_class="executor_error")
        argv = [entry["binary"] if t == "{binary}" else str(path) if t == "{file}" else t for t in template]
        returncode, stdout, stderr = _run_bounded(argv, ctx.workspace, name)
        if returncode:
            raise _exit_refusal(name, returncode, stderr)
        outputs[name] = stdout.decode("utf-8", errors="replace")
    return outputs


def catalog_adapter(function: str, candidate: Candidate, binary: str, spec: dict | None = None):
    """Adapter bound to one verified binary; re-checked against its content hash. ``spec`` is the contract's
    description and output field for a tool found by behaviour (C.G3); otherwise the catalog entry."""
    spec = spec or CATALOG[function]

    def adapter(params, ctx: InvocationContext):
        path = Path(params["path"]).resolve()
        roots = ctx.read_roots + (ctx.workspace,)
        if not any(path == Path(r).resolve() or Path(r).resolve() in path.parents for r in roots):
            raise CapabilityError(f"path {path} outside permitted roots")
        expected = ctx.manifest.provenance.get("binary_sha256")
        if expected and hashlib.sha256(Path(binary).read_bytes()).hexdigest() != expected:
            raise CapabilityError("installed binary changed since verification; quarantine required")
        requalified, why = licensing.requalify_binary(ctx.manifest, binary)   # P4c draft; P0 returns at once
        if not requalified:
            raise CapabilityError(f"capability refused: {why}")
        ctx.workspace.mkdir(parents=True, exist_ok=True)
        # with companions, every binary reads one snapshot of the input, so a file replaced between the runs
        # cannot pair one version's text with another's image listing (#201 review DOC-11)
        snapshot, digest = _snapshot(path, ctx.workspace) if candidate.companions else (path, None)
        try:
            argv = [binary if t == "{binary}" else str(snapshot) if t == "{file}" else t for t in candidate.argv]
            returncode, stdout, stderr = _run_bounded(argv, ctx.workspace, candidate.binary_name)
            if returncode:
                raise _exit_refusal(candidate.binary_name, returncode, stderr)
            raw = stdout.decode("utf-8", errors="replace")
            value = PARSERS[candidate.parse](raw)
            if not spec.get("derive"):
                return {spec["output_field"]: value, "path": str(path)}
            extras = _companion_outputs(candidate, snapshot, ctx)
            return {spec["output_field"]: value, "path": str(path),
                    **({"input_sha256": digest} if digest else {}), **spec["derive"](value, params, raw, extras)}
        finally:
            if snapshot != path:
                snapshot.unlink(missing_ok=True)
    return adapter


# -- composition of attached capabilities (doctrine rung 2; acceptance C.G4) ----------------------------------------
# A function with a founder-signed contract may already be served by what the body has: one ATTACHED read-only
# reader whose output field answers the contract (reconfiguration), or two in a chain, the first's text handed to the
# second as a file (composition). Only readers the mission's signed light cone admits are composed, so a composition
# reaches nothing the mission could not already call; the composed capability still attaches only by the founder or
# a signed read-only auto_attach.
PIPELINE = "composed:pipeline:"            # provider prefix: a FORMED provider, restored from its recorded steps
_MISSING = object()
MAX_COMPOSE_READERS = 16                   # in-cone readers tried; two-step chains are at most this squared


def _reader_inputs(manifest) -> set:
    return {k for k, kind in manifest.inputs.items() if not str(kind).endswith("?")}


def _same(got, expected) -> bool:
    """Exact, typed equality: True is not 1 and 2.0 is not 2, as the contract's JSON says."""
    return json.dumps(got, sort_keys=True) == json.dumps(expected, sort_keys=True)


def pipeline_adapter(steps: list, output_field: str, registry):
    """Run recorded steps in order over one file: each step an ATTACHED capability with the exact manifest digest it
    was qualified with; a middle step's text is handed to the next as a workspace file, removed afterwards."""

    def adapter(params, ctx: InvocationContext):
        for step in steps:
            ok, why = registry.usable(step["capability_id"])
            if not ok:
                raise CapabilityError(f"capability refused: composed step {step['capability_id']} is not usable "
                                      f"({why})")
            if registry.manifests[step["capability_id"]].digest() != step["manifest_digest"]:
                raise CapabilityError(f"capability refused: composed step {step['capability_id']} changed since "
                                      "qualification; quarantine required")
        current, scratch = params["path"], None
        try:
            for i, step in enumerate(steps):
                cid = step["capability_id"]
                out = registry.adapters[cid]({"path": current}, replace(ctx, manifest=registry.manifests[cid]))
                if not isinstance(out, dict) or step["field"] not in out:
                    raise CapabilityError(f"composed step {cid} returned no {step['field']!r}")
                value = out[step["field"]]
                if i == len(steps) - 1:
                    return {output_field: value, "path": str(params["path"])}
                if not isinstance(value, str):
                    raise CapabilityError(f"composed step {cid} gave {step['field']!r} that is not text")
                ctx.workspace.mkdir(parents=True, exist_ok=True)
                if scratch is not None:
                    scratch.unlink(missing_ok=True)
                handle, name = tempfile.mkstemp(prefix=".composed-", suffix=".txt", dir=ctx.workspace)
                os.close(handle)
                scratch = Path(name)
                scratch.write_text(value, encoding="utf-8")
                current = str(scratch)
        finally:
            if scratch is not None:
                scratch.unlink(missing_ok=True)
    return adapter


def _screen(candidate: Candidate, binary: str, examples: list) -> str | None:
    """Run one discovery template on the contract's public examples; None when it answers every one, else why not."""
    with tempfile.TemporaryDirectory(prefix="greg-discover-") as tmp:
        tmp = Path(tmp)
        for index, example in enumerate(examples):
            path = tmp / f"example{index}.txt"
            path.write_text(example["input_text"])
            argv = [binary if t == "{binary}" else str(path) if t == "{file}" else t for t in candidate.argv]
            returncode, stdout, stderr = _run_bounded(argv, tmp, candidate.binary_name)
            if returncode:
                return f"public example {index}: exit status {returncode}"
            got = PARSERS[candidate.parse](stdout.decode("utf-8", errors="replace"))
            if got != example["expected"]:
                return f"public example {index}: got {str(got)[:60]!r}"
    return None


SNAPSHOT_MAX = 256 * 1024 ** 2          # bytes of one input copied for a reader with companions


def _snapshot(path: Path, workspace: Path) -> tuple[Path, str]:
    """Copy one regular file, never through a link, into the workspace (bounded), and hash the copy."""
    import secrets
    try:
        fd = os.open(path, os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK)
    except OSError as exc:
        raise CapabilityError(f"could not open {path.name} for reading: {exc.strerror}") from None
    target = workspace / f".in-{secrets.token_hex(8)}{path.suffix[:16]}"
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise CapabilityError(f"{path.name} is not a regular file")
        if info.st_size > SNAPSHOT_MAX:
            raise CapabilityError(f"{path.name} exceeds the {SNAPSHOT_MAX}-byte input ceiling")
        digest, copied = hashlib.sha256(), 0
        with os.fdopen(os.dup(fd), "rb") as src, open(target, "xb") as dst:
            while chunk := src.read(1 << 20):
                copied += len(chunk)
                if copied > SNAPSHOT_MAX:
                    raise CapabilityError(f"{path.name} grew past the {SNAPSHOT_MAX}-byte input ceiling")
                digest.update(chunk)
                dst.write(chunk)
        return target, digest.hexdigest()
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        os.close(fd)


UNRESOLVED = "unresolved"     # no package manager on this body says which package owns the binary, or its version


def _binary_license(binary: str) -> dict:
    """What the OS package owning an installed binary declares, read from DEP-5 where the body has dpkg."""
    assessment = licensing.system_binary(binary)
    if assessment is None:
        return {"license": "system package; license not readable on this body (no dpkg or no DEP-5 file)",
                "package": UNRESOLVED, "package_version": UNRESOLVED, "license_source": UNRESOLVED}
    package = assessment.get("package")
    if not package:                                       # an assessment that names no package says nothing more
        return {"license": assessment["parts"][0]["expression"][:200], "license_assessment": assessment,
                "package": UNRESOLVED, "package_version": UNRESOLVED, "license_source": UNRESOLVED}
    return {"license": assessment["parts"][0]["expression"][:200], "license_assessment": assessment,
            "package": package, "package_version": licensing.installed_package_version(package) or UNRESOLVED,
            "license_source": f"/usr/share/doc/{package}/copyright ({assessment['parts'][0]['basis']})"}


def _companions(candidate: Candidate) -> dict:
    """Pin each companion binary the body has: path, content hash and its own DEP-5 license."""
    pinned = {}
    for name, _ in candidate.companions:
        found = installed_binary(name)
        if found:
            pinned[name] = {"binary": found, "binary_sha256": hashlib.sha256(Path(found).read_bytes()).hexdigest(),
                            **_binary_license(found)}
    return pinned


def qualify_package(function: str, candidate: PackageCandidate, card: dict, seed: int) -> tuple[bool, dict]:
    """Frozen oracle plus a scale probe, in one isolated run; compared with the simplest local implementation."""
    spec = CATALOG[function]
    cases = spec["oracle"](seed)
    probe = spec["normalize"](spec["probe"](seed))
    requests = [spec["normalize"](c["input"]) for c in cases] + [probe]
    report = {"cases": len(cases), "failures": [], "isolation": "no-network interpreter", "platform": sys.platform,
              "oracle": spec["oracle_kind"], "certificate": "GREG-owned, exact; shares no code with the package"}
    started = time.perf_counter()
    try:
        claims = mechanisms.run(candidate, spec["runners"][candidate.runner], requests, location=card["location"],
                                version=card["version"], cpu_seconds=60)
    except CapabilityError as exc:
        if exc.failure_class == "transient":
            raise                                 # the host could not run it: no result either way
        report["failures"].append({"case": "all", "error": str(exc)[:300]})
        return False, report
    wall = time.perf_counter() - started
    named = cases + [{"name": "scale-probe"}]
    answers = []
    for case, request, claim in zip(named, requests, claims):
        if "error" in claim:
            report["failures"].append({"case": case["name"], "error": claim["error"][:160]})
            answers.append(None)
            continue
        try:
            answers.append(spec["certify"](request, claim["result"]))
        except spec["certificate_error"] as exc:
            report["failures"].append({"case": case["name"], "certificate": str(exc)[:160]})
            answers.append(None)
    pending = [i for i, a in enumerate(answers) if a and a.get("follow_up") and spec.get("follow_up")]
    if pending:                                   # negative claims are proved by a second, certified solve
        flat = [r for i in pending for r in answers[i]["follow_up"]]
        try:
            extras = mechanisms.run(candidate, spec["runners"][candidate.runner], flat, location=card["location"],
                                    version=card["version"], cpu_seconds=60)
        except CapabilityError as exc:
            if exc.failure_class == "transient":
                raise
            extras = [{"error": str(exc)}] * len(flat)
        position = 0
        for i in pending:
            group = extras[position:position + len(answers[i]["follow_up"])]
            position += len(answers[i]["follow_up"])
            try:
                if any("error" in e for e in group):
                    raise spec["certificate_error"](next(e["error"] for e in group if "error" in e)[:160])
                answers[i] = spec["follow_up"](requests[i], answers[i], [e["result"] for e in group])
            except spec["certificate_error"] as exc:
                report["failures"].append({"case": named[i]["name"], "certificate": str(exc)[:160]})
                answers[i] = None
    for case, answer in zip(named, answers):
        if answer is not None and "expected" in case and not spec["judge"](answer, case["expected"]):
            report["failures"].append({"case": case["name"], "expected": str(case["expected"])[:120],
                                       "got": str({k: answer.get(k) for k in case["expected"]})[:120]})
    probe_answer = answers[-1]
    report["scale_probe"] = {**spec["size"](probe), "package_solve_seconds": round(claims[-1].get("seconds", 0.0), 4),
                             "package_run_seconds_with_interpreter": round(wall, 3),
                             "certified": bool(probe_answer and probe_answer.get("certified"))}
    name, local, field = spec["baseline"]
    if local is None:
        report["scale_probe"]["simplest_local_alternative"] = name
    else:
        local_started = time.perf_counter()
        local_answer = local(probe)
        report["scale_probe"].update({"simplest_local_alternative": name,
                                      "local_seconds": round(time.perf_counter() - local_started, 4),
                                      "agrees_with_local": probe_answer is not None
                                      and probe_answer[field] == local_answer[field]})
    return not report["failures"] and report["scale_probe"]["certified"], report


FORMED = ("built:", "installed:", "composed:")   # providers Genesis formed, and therefore can re-form
AUTO_ATTACH = "founder-signed mission auto_attach (read_only)"   # Genesis._attach, the one attach it records itself
FAULT_MARKERS = ("capability refused: built capability", "capability refused: installed binary changed",
                 "capability refused: package", "capability refused: composed")


RECOVERABLE = ("failed in service",)      # quarantine reasons that leave the capability's identity intact
RECOVERY_BASE = timedelta(minutes=15)    # first probe after a quarantine; doubles per failed probe and per fault
RECOVERY_CAP = timedelta(hours=24)
RECOVERY_MAX_FAILED_PROBES = 5
RECOVERY_MAX_QUARANTINES = 3            # more in-service quarantines than this is flapping: the founder decides
RECOVERED_BY = "recovery probe (sandbox, fresh frozen-oracle seed)"


class _ProbeView:
    """Registry view for one sandbox probe: the construction may call its pinned engine even while that
    engine is only VERIFIED. Nothing else differs; nothing is attached; service adapters never see it."""

    def __init__(self, registry, engine_id: str):
        self._registry, self._engine_id = registry, engine_id
        self.manifests, self.adapters, self.state = registry.manifests, registry.adapters, registry.state

    def usable(self, capability_id: str):
        if capability_id == self._engine_id and self.state.get(capability_id) in ("ATTACHED", "VERIFIED"):
            return True, "sandbox probe"
        return self._registry.usable(capability_id)


def is_formed(manifest) -> bool:
    return manifest.provider.startswith(FORMED)


def is_capability_fault(manifest, reason: str, failure_class: str | None = None) -> bool:
    """A failure of the capability itself, not of the world it reads (missing file, scope) nor of the
    host it runs on (timeout, unavailable isolation). Decided by the failure's type where one was
    recorded; the message markers below serve only retained records written before types existed."""
    if not is_formed(manifest):
        return False
    if failure_class is not None:
        return failure_class == "executor_error"
    binary = Path(manifest.binaries[0]).name if manifest.binaries else None
    return any(m in reason for m in FAULT_MARKERS) or bool(binary and f"capability refused: {binary} exited" in reason)


class Genesis:
    """The resourceful capability-formation loop, recorded on the canonical spine."""

    def __init__(self, *, journal: Journal, registry, workspace_root: Path, builder=None, read_roots=()):
        self.journal, self.registry = journal, registry
        self.workspace_root, self.builder = Path(workspace_root), builder
        self.read_roots = tuple(Path(r).resolve() for r in read_roots)
        self.builder_cap = getattr(builder, "max_budget_usd", None)   # the builder's own ceiling, never ratcheted
        self.store = self.workspace_root.parent / "capabilities" / "built"   # content-addressed built sources
        self.objects = ArtifactStore(self.store, legacy_source_suffix=".py")  # preserve existing bodies' paths
        self._form_only = None   # goal id while forming on a goal's request (form_for_goal)
        # () -> the kill-condition suspension in force, or None; the running body sets it (greg/kill_conditions.py)
        self.expansion_hold = None
        # greg.background.OffTurnBuilds while the Body's main loop steps a mission: the builder call then runs off
        # the turn. None (every other caller) calls the builder inline.
        self.off_turn = None

    # -- queries used by the mission engine --------------------------------------
    def find_attached(self, function: str):
        """A usable attached implementation of ``function``.

        Selection consults observation competence (greg.routing.observation_competence): an attached
        sensor or acquired reader whose latest in-window observation failed to measure the world ranks
        after the others. With no such failure, registry order is unchanged. The signed check is not an
        argument here and is not rewritten.
        """
        from greg.routing import observation_competence, rank_observation_methods
        usable = [manifest for manifest in self.registry.by_function(function)
                  if self.registry.usable(manifest.capability_id)[0]]
        if not usable:
            return None
        return rank_observation_methods(usable, observation_competence(self.journal),
                                        lambda manifest: manifest.capability_id)[0]

    def acquired_reader_order(self, function: str, candidates):
        """Installed acquired readers of ``function``, a failed observation method last.

        The identity is ``acquired.<function>.<binary>``, the id ``_manifest_for`` gives that binary.
        Catalog order otherwise. Same candidates, none dropped, none rewritten.
        """
        from greg.routing import observation_competence, rank_observation_methods
        return rank_observation_methods(list(candidates), observation_competence(self.journal),
                                        lambda candidate: f"acquired.{function}.{candidate.binary_name}")

    def construction_engine(self, function: str):
        """The catalogued engine function a constructible function reduces to, else None."""
        found = recombine.chain(function, CATALOG)
        return found[1] if found else None

    def construction_ready(self, function: str) -> bool:
        """True once: the engine is attached and no construction over it was formed yet (none to wait on)."""
        engine_function = self.construction_engine(function)
        engine = self.find_attached(engine_function) if engine_function else None
        if engine is None:
            return False
        return not any(m.provider.startswith("composed:")
                       and m.provenance.get("target_capability_id") == engine.capability_id
                       for m in self.registry.by_function(function))

    # -- restart: rebuild acquired adapters from retained provenance -------------
    def restore(self, *, record: bool = True):
        """Re-register formed capabilities; ``record=False`` (independent appraisal over a read-only
        ledger) applies the same pin and digest checks but writes nothing."""
        self._recording = record
        states = {}
        for event in self.journal.replay("capability."):
            data = event.payload
            if event.type == "greg.capability.registered" and data["manifest"]["provider"].startswith(FORMED):
                # a re-verified (repaired) capability starts again from its registration state
                states[data["manifest"]["capability_id"]] = (data, data.get("state", "VERIFIED"))
            elif event.type == "greg.capability.state" and data["capability_id"] in states:
                states[data["capability_id"]] = (states[data["capability_id"]][0], data["state"])
        for cid, (data, state) in states.items():
            manifest = CapabilityManifest.from_dict(data["manifest"])
            origin = data["origin"]
            if origin.get("kind") == "built":
                address = "sha256:" + origin["source_sha256"]
                path = self.objects.path(address)
                try:
                    self.objects.read(address)
                    intact = True
                except CapabilityError:
                    intact = False
                self.registry.register(manifest, builders.built_adapter(origin["contract"], path, origin["source_sha256"]),
                                       state=self._restored_state(cid, state, None if intact else
                                                                  "built source missing or changed since verification",
                                                                  [cid, "quarantine", origin["source_sha256"]]))
                continue
            if origin.get("kind") == "package":
                self._restore_package(cid, manifest, origin, state)
                continue
            if origin.get("kind") == "composed":
                self._restore_composed(cid, manifest, origin, state)
                continue
            if origin.get("kind") == "pipeline":
                self._restore_pipeline(cid, manifest, origin, state)
                continue
            binary = manifest.binaries[0]
            # the catalog's own candidate, so its companions (pdfimages beside pdftotext) run after a restart too;
            # the registration record keeps only the main binary's argv
            candidate = next((c for c in CATALOG.get(origin["function"], {}).get("candidates", ())
                              if isinstance(c, Candidate) and c.binary_name == origin["binary_name"]
                              and list(c.argv) == list(origin["argv"]) and c.parse == origin["parse"]),
                             Candidate(origin["binary_name"], tuple(origin["argv"]), origin["parse"]))
            pinned = [(binary, manifest.provenance.get("binary_sha256"))] + [
                (c.get("binary"), c.get("binary_sha256")) for c in (manifest.provenance.get("companions") or {}).values()
                if isinstance(c, dict)]
            intact = all(path and Path(path).exists() and hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
                         for path, digest in pinned)
            self.registry.register(manifest, catalog_adapter(origin["function"], candidate, binary,
                                                             spec=origin.get("contract")),
                                   state=self._restored_state(cid, state, None if intact else
                                                              "binary missing or changed since verification",
                                                              [cid, "quarantine", manifest.provenance.get("binary_sha256")]))
        if record:
            self._finish_attaches()

    def _finish_attaches(self):
        """Resolve the deficit of an auto-attach the body died inside (acceptance H.G7).

        ``_attach`` records two facts in turn: the capability ATTACHED, then its deficit resolved. A body killed
        between them restarts with the capability serving the mission and its deficit open for good, since a
        function with an attached capability is never resolved again (and the closure would not count as formed
        by genesis, greg/path.py). The second fact is completed from the first, dated when the attach happened."""
        resolved = {e.payload["deficit_id"] for e in self.journal.replay("deficit.resolved")}
        for event in self.journal.replay("capability.state"):
            data = event.payload
            if data.get("state") == "ATTACHED" and data.get("by") == AUTO_ATTACH and data.get("deficit_id") \
                    and data["deficit_id"] not in resolved:
                self.journal.record("deficit.resolved", {
                    "deficit_id": data["deficit_id"], "capability_id": data["capability_id"],
                    "mission_id": data["mission_id"], "resume": "original mission", "at": event.occurred_at,
                    "completed_at_restart": "the body stopped between the attach and this record"},
                    key=[data["deficit_id"], "resolved"])
                resolved.add(data["deficit_id"])
        self._resolve_founder_attached(at_restart=True)

    def founder_attached(self, capability_id: str, now=None) -> list[str]:
        """The founder's signed CAPABILITY_ATTACH of ``capability_id`` was just recorded at ``now`` (the Body's clock):
        resolve each open deficit it clears (board #96 packet G1). Returns the deficit ids it resolved."""
        return self._resolve_founder_attached(only=capability_id, now=now)

    def _resolve_founder_attached(self, *, only: str | None = None, at_restart: bool = False,
                                  now=None) -> list[str]:
        """Record ``deficit.resolved`` for each open deficit a founder attach cleared (section 11, behaviour 5).

        ``_attach`` records a resolution only for its own auto-attach. A capability formed for cognition, or one
        outside the mission's auto_attach scope, waits for the founder's signed attach. That attach resumes the
        mission, because ``resolve`` and ``serving`` see an attached capability, but it recorded no resolution, so
        the deficit stayed open for good. A deficit is resolved here when all of these hold:

        * it is open, was not requested by a goal (``goal_gravity`` resolves those itself), and its mission has not
          ended (achieved, abandoned or superseded), so there is an original mission to resume;
        * a capability that Genesis verified, offered or awaited for that deficit was attached by founder command
          after the deficit opened, and is still ATTACHED and usable (the latest such attach is the one recorded);
        * the deficit's need is now served (``serving``).

        The resolution is dated at the attach on the Body's clock, the clock its deficit opened on, and the
        ``[deficit_id, "resolved"]`` key keeps it to one record. A body killed between the attach and this record
        completes it at restart; the Body's clock at the attach is not recorded, so that record is dated by the attach
        record's emission time and says ``completed_at_restart`` (as ``_finish_attaches`` does)."""
        opened = {e.payload["deficit_id"]: e for e in self.journal.replay("deficit.opened")}
        resolved = {e.payload["deficit_id"] for e in self.journal.replay("deficit.resolved")}
        # a mission that ended (achieved, or abandoned or superseded by the founder) has no original mission to resume
        ended = {e.payload["mission_id"] for e in self.journal.replay("mission.achieved")} | {
            e.payload["mission_id"] for e in self.journal.replay("mission.lifecycle")
            if e.payload.get("state") in ("ABANDONED", "SUPERSEDED")}
        waiting = {did: e for did, e in opened.items()
                   if did not in resolved and not e.payload.get("requested_by_goal")
                   and e.payload["mission_id"] not in ended}
        if not waiting:
            return []
        attaches = [e for e in self.journal.replay("capability.state")
                    if e.payload.get("by") == "founder command" and e.payload.get("state") == "ATTACHED"
                    and (only is None or e.payload.get("capability_id") == only)
                    and self.registry.state.get(e.payload.get("capability_id")) == "ATTACHED"
                    and self.registry.usable(e.payload["capability_id"])[0]]
        if not attaches:
            return []
        candidates: dict[str, set] = {}
        for kind, field in (("deficit.awaiting_attach", "capability_id"), ("genesis.verified", "capability_id"),
                            ("deficit.candidates", "candidates")):
            for e in self.journal.replay(kind):
                did = e.payload.get("deficit_id")
                if did not in waiting or (kind == "genesis.verified" and e.payload.get("passed") is not True):
                    continue
                named = e.payload.get(field)
                candidates.setdefault(did, set()).update(named if isinstance(named, list) else [named])
        seq = {r.payload.get("event_id"): r.seq for r in self.journal.ledger.by_type("event")}
        done = []
        for did, opening in waiting.items():
            deficit = opening.payload
            attach = next((e for e in reversed(attaches) if e.payload["capability_id"] in candidates.get(did, ())
                           and seq.get(e.event_id, -1) > seq.get(opening.event_id, -1)), None)
            if attach is None or self.serving(deficit["mission_id"], deficit["function"]) is None:
                continue
            record = {"deficit_id": did, "capability_id": attach.payload["capability_id"],
                      "mission_id": deficit["mission_id"], "resume": "original mission",
                      "at": iso(now) if now is not None and not at_restart else attach.occurred_at,
                      "by": "founder command", "command_digest": attach.payload.get("command_digest")}
            if at_restart:
                record["completed_at_restart"] = "the body stopped between the founder's attach and this record"
            self.journal.record("deficit.resolved", record, key=[did, "resolved"])
            done.append(did)
        return done

    def _restored_state(self, cid, state, why, key):
        """The state a capability resumes in. Changed or missing pieces quarantine it, but never over the founder's
        own DETACHED: a detach is his decision and survives any restart (the adapter re-checks every pin before a
        run, so a later attach of a changed capability still refuses to serve it)."""
        if why is None or state == "DETACHED":
            return state
        if state != "QUARANTINED":
            self._restore_note({"capability_id": cid, "state": "QUARANTINED", "why": why}, key=key)
        return "QUARANTINED"

    def _restore_note(self, payload, key):
        if getattr(self, "_recording", True):
            self.journal.record("capability.state", payload, key=key)

    def _restore_package(self, cid, manifest, origin, state):
        """A qualified package is trusted again only if its pinned files and shared dependencies are unchanged."""
        candidate = next((c for c in CATALOG.get(origin["function"], {}).get("candidates", ())
                          if isinstance(c, PackageCandidate) and c.runner == origin["runner"]), None)
        why = None
        dist = mechanisms.installed(origin["distribution"])
        if candidate is None:
            why = "no package candidate with this runner in the catalog"
        elif dist is None or dist.version != manifest.provenance.get("version"):
            why = "package missing or a different version since qualification"
        else:
            try:
                if mechanisms.digest(dist, candidate.digest_paths)[0] != manifest.provenance.get("package_digest"):
                    why = "pinned package files changed since qualification"
                elif mechanisms.shared(candidate.common_mode) != manifest.provenance.get("common_mode"):
                    why = "a shared dependency changed since qualification"
            except CapabilityError as exc:
                why = str(exc)
        adapter = package_adapter(origin["function"], candidate) if candidate else _refusing_adapter(why)
        self.registry.register(manifest, adapter, state=self._restored_state(
            cid, state, why, [cid, "quarantine", manifest.provenance.get("package_digest"), why]))

    def _restore_composed(self, cid, manifest, origin, state):
        """A constructed capability is trusted again only with the same reduction code over the same engine."""
        found = recombine.chain(origin["function"], CATALOG)
        why = None
        if found is None or [r.reduction_id for r in found[0]] != origin["chain"]:
            why = "the reduction chain no longer resolves as qualified"
        elif recombine.chain_digest(found[0]) != origin["chain_digest"]:
            why = "reduction code changed since qualification"
        elif origin["target_capability_id"] not in self.registry.manifests:
            why = "the engine it was qualified over is no longer registered"
        elif not recombine.gate_current(manifest.provenance.get("qualification"), found[0][0]):
            why = "qualified without the emergence gate its reduction states now; requalification required"
        path = found[0] if found else []
        self.registry.register(manifest, recombine.composed_adapter(path, self.registry), state=self._restored_state(
            cid, state, why, [cid, "quarantine", origin["chain_digest"], why]))

    def _restore_pipeline(self, cid, manifest, origin, state):
        """A composition is trusted again only while every step is registered with the manifest it was qualified
        with; the adapter re-checks each step's digest and attach state on every run as well."""
        why = None
        for step in origin["steps"]:
            step_manifest = self.registry.manifests.get(step["capability_id"])
            if step_manifest is None:
                why = f"composed step {step['capability_id']} is no longer registered"
            elif step_manifest.digest() != step["manifest_digest"]:
                why = f"composed step {step['capability_id']} changed since qualification"
            if why:
                break
        self.registry.register(manifest, pipeline_adapter(origin["steps"], origin["output_field"], self.registry),
                               state=self._restored_state(cid, state, why,
                                                          [cid, "quarantine", origin["pipeline_digest"], why]))

    # -- the loop -------------------------------------------------------------------
    def _deficit_for(self, mission_id: str, function: str):
        """The open deficit for (mission, function), else the id of the next generation.

        Reusing an open deficit keeps a restart mid-search idempotent; a new generation
        after a resolved one lets the same function be lost and re-formed repeatedly."""
        opened = [e.payload for e in self.journal.replay("deficit.opened")
                  if e.payload["mission_id"] == mission_id and e.payload["function"] == function]
        resolved = {e.payload["deficit_id"] for e in self.journal.replay("deficit.resolved")}
        if opened and opened[-1]["deficit_id"] not in resolved:
            return opened[-1]["deficit_id"], opened[-1]
        seed = {"mission": mission_id, "function": function}
        if opened:
            seed["generation"] = len(opened)
        return "deficit-" + sha256_json(seed)[7:31], None

    def repair(self, *, mission, capability_id: str, failure: str, params: dict, now):
        """A formed capability failed in service: quarantine it with the evidence and re-form the function."""
        manifest = self.registry.manifests[capability_id]
        if not is_formed(manifest):
            return None
        incident = sha256_json({"capability_id": capability_id, "failure": failure})
        self.registry.set_state(capability_id, "QUARANTINED")
        self.journal.record("capability.state", {"capability_id": capability_id, "state": "QUARANTINED",
                                                 "why": "failed in service: " + failure[:300],
                                                 "by": "self-repair (repeated capability fault)",
                                                 "mission_id": mission.mission_id, "incident": incident,
                                                 "at": iso(now)},
                            key=[capability_id, "quarantine", incident])
        engine_id = manifest.provenance.get("target_capability_id") if manifest.provider.startswith("composed:") \
            else None
        if engine_id and f"composed engine {engine_id} faulted" in failure \
                and self.registry.state.get(engine_id) == "ATTACHED":
            # The fault was the engine's, observed through the constructed capability: the engine is
            # quarantined with the same evidence, so re-forming acquires a different provider for it.
            self.registry.set_state(engine_id, "QUARANTINED")
            self.journal.record("capability.state", {"capability_id": engine_id, "state": "QUARANTINED",
                                                     "why": "failed in service inside " + capability_id + ": "
                                                            + failure[:300],
                                                     "by": "self-repair (repeated capability fault)",
                                                     "mission_id": mission.mission_id, "incident": incident,
                                                     "at": iso(now)},
                                key=[engine_id, "quarantine", incident])
        self._record_failure_vector(mission, manifest, failure, params, incident, now)
        return self.resolve(mission=mission, function=manifest.function, now=now,
                            purpose=f"self-repair of {capability_id}",
                            repair={"capability_id": capability_id, "failure": failure[:300],
                                    "replay_path": params.get("path")})

    # -- failure corpus: every input that broke a formed capability binds its later candidates (S17.A1) --------
    def _record_failure_vector(self, mission, manifest, failure: str, params: dict, incident: str, now) -> None:
        """Keep the input that broke ``manifest`` as a permanent regression vector for its function.

        The bytes are copied into the body's content-addressed store at quarantine time, so the vector survives the
        file changing, moving or leaving the read roots, and every later candidate for the function, in any mission
        and after any restart, must run cleanly on it. Only the address and size enter the journal; the bytes never
        reach a builder or a model. An input that cannot be kept is recorded with the reason, never silently
        dropped."""
        fact = {"function": manifest.function, "capability_id": manifest.capability_id, "incident": incident,
                "failure": failure[:300], "mission_id": mission.mission_id, "at": iso(now)}
        raw = (params or {}).get("path")
        why = None
        if not isinstance(raw, str) or not raw:
            why = "the failing call named no input file"
        else:
            path = Path(raw).resolve()
            if not any(path == r or r in path.parents for r in self.read_roots) or not path.is_file():
                why = "the failing input is not a readable file inside the body's read roots"
            else:
                try:
                    data = ArtifactStore._read_file(path, self.objects.max_object_bytes)
                    address, _ = self.objects.put(data)
                except CapabilityError as exc:
                    why = f"the failing input could not be kept: {exc}"[:200]
                else:
                    fact.update({"input": address, "bytes": len(data)})
        if why is not None:
            fact.update({"input": None, "why_not_kept": why})
        self.journal.record("genesis.failure_vector", fact, key=[manifest.function, "failure_vector", incident])

    def failure_corpus(self, function: str) -> list[dict]:
        """The kept breaking inputs for ``function``, one per distinct input, oldest first.

        Each entry carries ``text`` (the bytes as the built harness reads them) and ``data`` (the raw bytes), or
        ``unavailable`` with the reason when the stored bytes are missing or disagree with their address."""
        corpus, seen = [], set()
        for event in self.journal.replay("genesis.failure_vector"):
            fact = event.payload
            if fact.get("function") != function or not fact.get("input") or fact["input"] in seen:
                continue
            seen.add(fact["input"])
            entry = {"input": fact["input"], "capability_id": fact["capability_id"], "incident": fact["incident"]}
            try:
                entry["data"] = self.objects.read(fact["input"])
                entry["text"] = entry["data"].decode("utf-8", errors="replace")
            except CapabilityError as exc:
                entry["unavailable"] = str(exc)[:200]
            corpus.append(entry)
        return corpus

    @staticmethod
    def _corpus_report(corpus: list[dict], failures: list[dict]) -> dict:
        return {"vectors": sum(1 for v in corpus if "unavailable" not in v),
                "failures": failures,
                "unavailable": [{"input": v["input"], "why": v["unavailable"]} for v in corpus if "unavailable" in v]}

    def _run_corpus_built(self, path: Path, corpus: list[dict]) -> list[dict]:
        """Run a built candidate on every kept breaking input; a vector it raises on is a failure."""
        failures, batch, size = [], [], 0
        runnable = [v for v in corpus if "text" in v]

        def flush():
            nonlocal batch, size
            if not batch:
                return
            try:
                results = builders.execute(path, [v["text"] for v in batch])
            except subprocess.TimeoutExpired as exc:
                builders.isolation_ready()      # raises (no verdict) only when the host cannot run either
                results = [{"ok": False, "error": f"did not finish within {exc.timeout}s on a kept failure input "
                                                  "while the host was healthy"}] * len(batch)
            except CapabilityError as exc:
                if exc.failure_class == "transient":
                    raise
                results = [{"ok": False, "error": str(exc)[:200]}] * len(batch)
            for vector, result in zip(batch, results):
                if not result.get("ok"):
                    failures.append({"input": vector["input"], "broke": vector["capability_id"],
                                     "error": str(result.get("error"))[:200]})
            batch, size = [], 0

        for vector in runnable:
            if size + len(vector["text"]) > builders.MAX_INPUT * 2:
                flush()
            batch.append(vector)
            size += len(vector["text"])
        flush()
        return failures

    # -- recovery: a quarantined capability earns back eligibility, never authority ------------
    def _quarantines(self, capability_id: str) -> list[dict]:
        return [e.payload for e in self.journal.replay("capability.state")
                if e.payload["capability_id"] == capability_id and e.payload["state"] == "QUARANTINED"]

    def recover(self, now) -> list[dict]:
        """Half-open recovery for capabilities quarantined by an in-service fault.

        Donor mechanism (opossum 10.0.0, analysed with REA and read in source): after a fixed reset
        timeout the breaker lets the next *live* call through; success closes it, failure re-opens it.
        Mutations: the probe runs in the sandbox on a fresh frozen-oracle seed, never on live work;
        success restores eligibility (VERIFIED), never authority (ATTACHED); the wait doubles with each
        failed probe and each prior quarantine; flapping stops recovery for the founder to decide;
        engines are probed before the constructions that depend on them. Identity-changing quarantines
        (pins, code, missing source) are never probed: the same identity cannot be re-earned."""
        results = []
        formed = [m for m in self.registry.manifests.values()
                  if is_formed(m) and self.registry.state.get(m.capability_id) == "QUARANTINED"]
        if not formed:                                     # every replay re-verifies the whole ledger chain:
            return results                                 # a healthy body pays nothing for recovery each tick
        probes = [e.payload for e in self.journal.replay("capability.probe")]
        stopped = {(e.payload["capability_id"], e.payload["incident"])
                   for e in self.journal.replay("capability.recovery_stopped")}
        for manifest in sorted(formed, key=lambda m: (m.provider.startswith("composed:"), m.capability_id)):
            cid = manifest.capability_id
            if self.registry.state.get(cid) != "QUARANTINED":
                continue
            history = self._quarantines(cid)
            last = history[-1] if history else {}
            if not str(last.get("why", "")).startswith(RECOVERABLE) or not last.get("incident"):
                continue                                   # identity changed, or quarantined before recovery existed
            incident = last["incident"]
            if (cid, incident) in stopped:
                continue
            failed = [p for p in probes if p["capability_id"] == cid and p["incident"] == incident and not p["passed"]]
            faults = [q for q in history if str(q.get("why", "")).startswith(RECOVERABLE)]
            # Outages deferring the current attempt: each doubles the wait, and a persistent one goes to the founder.
            deferred = [d for d in self.journal.replay("capability.deferred_probe")
                        if d.payload["capability_id"] == cid and d.payload["incident"] == incident]
            outages = [d for d in deferred if d.payload["attempt"] == len(failed) + 1]
            why_stop = ("flapping: quarantined in service %d times" % len(faults)
                        if len(faults) > RECOVERY_MAX_QUARANTINES
                        else "%d recovery probes failed" % len(failed) if len(failed) >= RECOVERY_MAX_FAILED_PROBES
                        else None)
            if why_stop:
                self.journal.record("capability.recovery_stopped", {
                    "capability_id": cid, "incident": incident, "why": why_stop,
                    "next": "the founder decides: re-attach, detach, or replace", "at": iso(now)},
                    key=[cid, incident, "recovery-stopped"])
                results.append({"capability_id": cid, "result": "stopped", "why": why_stop})
                continue
            wait = min(RECOVERY_BASE * 2 ** (len(failed) + len(faults) + len(outages) - 1), RECOVERY_CAP)
            since = datetime.fromisoformat(last["at"].replace("Z", "+00:00"))
            for latest in ([failed[-1]] if failed else []) + ([deferred[-1].payload] if deferred else []):
                since = max(since, datetime.fromisoformat(latest["at"].replace("Z", "+00:00")))
            if now < since + wait:
                continue
            attempt = len(failed) + 1
            seed = int(sha256_json({"probe": cid, "incident": incident, "attempt": attempt})[7:15], 16)
            try:
                outcome = self._probe(manifest, seed)
            except CapabilityError as exc:
                if exc.failure_class != "transient":
                    raise
                # The host could not run the probe (a runner timeout, isolation unavailable): no evidence
                # either way. Not a failed probe; the same attempt runs after a doubled wait (at most a day).
                # An outage never stops recovery: a QUARANTINED capability cannot be re-attached by hand.
                self.journal.record("capability.deferred_probe", {
                    "capability_id": cid, "incident": incident, "attempt": attempt, "why": str(exc)[:300],
                    "failure_class": exc.failure_class, "at": iso(now)},
                    key=[cid, incident, attempt, "deferred", len(deferred)])
                results.append({"capability_id": cid, "result": "probe deferred: host outage", "attempt": attempt})
                continue
            if outcome is None:                            # a dependency has not recovered yet: not a failure
                results.append({"capability_id": cid, "result": "waiting on its engine"})
                continue
            passed, report = outcome
            self.journal.record("capability.probe", {
                "capability_id": cid, "incident": incident, "attempt": attempt, "passed": passed, "report": report,
                "seed": seed, "waited_seconds": int(wait.total_seconds()), "at": iso(now),
                "mechanism": "half-open probe in the sandbox on a fresh frozen-oracle seed (opossum-derived, mutated)"},
                key=[cid, incident, attempt])
            if passed:
                self.registry.set_state(cid, "VERIFIED")
                self.journal.record("capability.state", {
                    "capability_id": cid, "state": "VERIFIED", "by": RECOVERED_BY, "incident": incident,
                    "at": iso(now), "authority": "eligibility only; attach still needs the founder or a signed "
                                                 "mission scope"}, key=[cid, "recovered", incident])
            results.append({"capability_id": cid, "result": "recovered" if passed else "probe failed",
                            "attempt": attempt})
        return results

    def _probe(self, manifest, seed: int):
        """The capability's own qualification, re-run in isolation. None: a dependency is not ready yet."""
        origin = next((e.payload["origin"] for e in reversed(self.journal.replay("capability.registered"))
                       if e.payload["manifest"]["capability_id"] == manifest.capability_id), {})
        prov = manifest.provenance
        if origin.get("kind") == "package":
            candidate = next((c for c in CATALOG.get(origin["function"], {}).get("candidates", ())
                              if isinstance(c, PackageCandidate) and c.runner == origin["runner"]), None)
            dist = mechanisms.installed(origin["distribution"]) if candidate else None
            if dist is None or dist.version != prov.get("version") \
                    or mechanisms.digest(dist, candidate.digest_paths)[0] != prov.get("package_digest"):
                return False, {"identity": "the pinned package is missing or changed; this identity cannot recover"}
            return qualify_package(origin["function"], candidate, mechanisms.card(candidate, origin["function"], dist),
                                   seed)
        if origin.get("kind") == "composed":
            found = recombine.chain(origin["function"], CATALOG)
            if found is None or recombine.chain_digest(found[0]) != origin["chain_digest"]:
                return False, {"identity": "the reduction code changed; this identity cannot recover"}
            engine_id = origin["target_capability_id"]
            if self.registry.state.get(engine_id) not in ("ATTACHED", "VERIFIED"):
                return None
            view = _ProbeView(self.registry, engine_id)    # the probe may call its own engine; service may not
            return recombine.qualify(found[0], recombine.composed_adapter(found[0], view), manifest, seed)
        return False, {"identity": "no recovery probe for this kind of formed capability yet"}

    def recovered_for(self, function: str) -> list[str]:
        """Recovery keys (capability@incident) of capabilities this function can be re-admitted through."""
        targets = {m.capability_id for m in self.registry.by_function(function)}
        engine = self.construction_engine(function)
        if engine:
            targets |= {m.capability_id for m in self.registry.by_function(engine)}
        if not any(self.registry.state.get(cid) == "VERIFIED" for cid in targets):
            return []                                      # nothing re-admittable; skip the full-ledger replay
        return [f"{e.payload['capability_id']}@{e.payload['incident']}" for e in self.journal.replay("capability.state")
                if e.payload["capability_id"] in targets and e.payload.get("by") == RECOVERED_BY
                and self.registry.state.get(e.payload["capability_id"]) == "VERIFIED"]

    def _attach_dependency(self, mission, manifest, dependent: str, now) -> bool:
        """Attach the exact engine a construction is pinned to, under the same signed scope, or ask."""
        if self._form_only:
            return False
        licensed = licensing.attach_check(manifest)[0]
        allowed = (licensed and mission.spec.get("auto_attach", {}).get("max_consequence_class") == "read_only"
                   and manifest.consequence_class == "read_only"
                   and mission.cone._capability_inside(manifest.capability_id))
        if not allowed:
            return False
        self.registry.set_state(manifest.capability_id, "ATTACHED")
        self.journal.record("capability.state", {"capability_id": manifest.capability_id, "state": "ATTACHED",
                                                 "by": "founder-signed mission auto_attach (read_only), engine of "
                                                       + dependent, "mission_id": mission.mission_id,
                                                 "at": iso(now)},
                            key=[manifest.capability_id, "attached", mission.mission_id, dependent])
        return True

    def attach_candidates(self, mission_id: str, function: str) -> list[str]:
        """Capabilities the latest search pass for a cognition (mission, function) offered, registered and still
        withheld (VERIFIED). They carry other function names than the deficit, so the mission's blocker and founder
        ask name them. A candidate an earlier pass offered and a later one excluded (frozen negative evidence that
        arrived since) is not offered again; one already attached is no longer a decision to ask for (and must not
        unblock a deficit it caused)."""
        if not is_cognition_deficit(function):
            return []
        opened = [e.payload["deficit_id"] for e in self.journal.replay("deficit.opened")
                  if e.payload["mission_id"] == mission_id and e.payload["function"] == function]
        if not opened:
            return []
        passes = [e.payload["candidates"] for e in self.journal.replay("deficit.candidates")
                  if e.payload["deficit_id"] == opened[-1]]
        offered = passes[-1] if passes else [   # a journal from before passes were recorded
            e.payload["capability_id"] for e in self.journal.replay("deficit.awaiting_attach")
            if e.payload["deficit_id"] == opened[-1]]
        return [cid for cid in dict.fromkeys(offered) if self.registry.state.get(cid) == "VERIFIED"]

    def serving(self, mission_id: str, function: str) -> str | None:
        """The capability that now serves this mission's need for ``function``, else None, by the rule that decides
        whether a mission arriving now with the same request has the need at all. A usable capability for the
        function itself serves it. A cognition residual is also served once a method the compiler found fitting the
        request can run (``compiler.runnable`` on the rows the latest search pass recorded), or once a mechanism
        Genesis formed for the residual is usable and is not one the compile already tried without a certified
        answer. Never only what was offered: a fitting method that was founder-detached, unregistered, quarantined or
        unavailable when the mission blocked serves it once usable, the same as for a mission arriving then."""
        found = self.find_attached(function)
        if found is not None:
            return found.capability_id
        if not is_cognition_deficit(function):
            return None
        opened = [e.payload for e in self.journal.replay("deficit.opened")
                  if e.payload["mission_id"] == mission_id and e.payload["function"] == function]
        if not opened:
            return None
        record = opened[-1].get("cognition") or cognition_record(function)
        passes = [e.payload for e in self.journal.replay("deficit.candidates")
                  if e.payload["deficit_id"] == opened[-1]["deficit_id"]]
        latest = passes[-1] if passes else {}
        from greg.cognition import compiler
        # a pass recorded before fits were: Genesis's own fit for the residual (the compiler's family rows)
        rows = latest["fitting"] if isinstance(latest.get("fitting"), list) else self._family_fitting(record)
        method = compiler.runnable(self.registry, rows)
        if method is not None:
            return method
        tried = {tuple(t) for t in latest.get("tried", ())}
        return next((m.capability_id for m in self._formed_for(record) if self.registry.usable(m.capability_id)[0]
                     and (m.capability_id, m.digest()) not in tried), None)

    def _formed_for(self, record: dict) -> list:
        """Every capability Genesis formed for a mechanism that serves this residual, in any state."""
        return [m for mechanism in residual_mechanisms(record) for m in self.registry.by_function(mechanism)
                if is_formed(m)]

    def _offer(self, deficit_id: str, offered: list, fitting: list | None = None, tried: list | None = None):
        """Record what one search pass found, when it differs from the previous pass: the attach candidates offered to
        the founder, the methods that fit the request (the compiler's own rows: any of them serves the need once it can
        run, offered or not) and the formed mechanisms the compile already tried (usable, yet no certified answer)."""
        offered = list(dict.fromkeys(offered))
        found = {"candidates": offered, "fitting": list(fitting or []), "tried": list(tried or [])}
        passes = [e.payload for e in self.journal.replay("deficit.candidates") if e.payload["deficit_id"] == deficit_id]
        if passes and all(passes[-1].get(k) == v for k, v in found.items()):
            return
        self.journal.record("deficit.candidates", {"deficit_id": deficit_id, **found, "pass": len(passes)},
                            key=[deficit_id, "candidates", len(passes)])

    def formable(self, function: str) -> bool:
        """True when Genesis can form ``function`` without a builder: a catalogued tool or package, or a
        certified reduction chain onto one (what a goal's plan may ask to have formed)."""
        return function in CATALOG or self.construction_engine(function) is not None

    def form_for_goal(self, *, goal_id: str, mission, function: str, purpose: str, now):
        """Form ``function`` because a founder-signed goal's plan requires it, under one of its signed missions.

        Formation only: every verified result waits for the founder's CAPABILITY_ATTACH (no mission
        auto_attach applies, no engine is attached for it) and no builder is commissioned, so no build
        budget is spent on a goal's behalf. Returns the attached manifest when one already serves. While a kill
        condition suspends formation, nothing is formed and the goal is offered it again at a later turn."""
        if self.expansion_hold is not None and self.expansion_hold() is not None:
            return self.find_attached(function)
        prior = self._form_only
        self._form_only = goal_id
        try:
            return self.resolve(mission=mission, function=function, purpose=purpose, now=now)
        finally:
            self._form_only = prior

    def resolve(self, *, mission, function: str, purpose: str, now, repair: dict | None = None,
                deficit: dict | None = None):
        found = self.find_attached(function)
        if found:
            return found
        held = self.expansion_hold() if self.expansion_hold is not None else None
        if held is not None:     # the constitution's kill condition (greg/kill_conditions.py): retried, never decided
            raise CapabilityError(f"new capability formation is suspended ({held['effect']}); lifted by "
                                  f"{held['lifted_by']}", failure_class="transient")
        if is_cognition_deficit(function):
            return self._resolve_cognition(mission, function, purpose, now, repair, deficit)
        deficit_id, existing = self._deficit_for(mission.mission_id, function)
        if existing is not None:
            repair = existing.get("repair") or repair
        if repair is None:  # a formed implementation was lost (quarantined at restart): this is a repair too
            lost = [m.capability_id for m in self.registry.by_function(function)
                    if is_formed(m) and self.registry.state[m.capability_id] == "QUARANTINED"]
            if lost:
                repair = {"capability_id": lost[-1], "failure": "quarantined: source or binary changed since "
                                                                "verification", "replay_path": None}
        spec = CATALOG.get(function)
        contract = next((c for c in mission.spec.get("capability_specs", []) if c["function"] == function), None)
        seed = int(sha256_json({"deficit": deficit_id})[7:15], 16)
        acceptance = {"oracle": function if spec else None, "seed": seed,
                      "vector_digest": sha256_json([{k: (v.hex() if isinstance(v, bytes) else v)
                                                     for k, v in c.items()} for c in spec["oracle"](seed)])
                      if spec else None}
        reduction = recombine.REDUCTIONS.get(function)
        if spec is None and reduction is not None:
            acceptance = {"oracle": f"reduction:{reduction.reduction_id}", "seed": seed,
                          "vector_digest": sha256_json(reduction.oracle(seed))}
        elif spec is None and contract is not None:
            acceptance = {"oracle": "founder-signed mission contract", "public_examples": len(contract["examples"]),
                          "held_out_vectors": len(contract["held_out"]),
                          "vector_digest": sha256_json([contract["examples"], contract["held_out"]])}
        # A deficit is VERIFIED only by three facts (mechanism from PR #70 capabilities/deficit.py):
        # something requires the function, resolving it failed, and no registered implementation can serve.
        examined = [{"capability_id": m.capability_id, "state": self.registry.state[m.capability_id],
                     "why_not": self.registry.usable(m.capability_id)[1]} for m in self.registry.by_function(function)]
        verification = {"required_by": {"mission_id": mission.mission_id, "purpose": purpose},
                        "failed": f"no ATTACHED, usable implementation of {function!r} resolved",
                        "unserviceable": examined or "no registered implementation of this function",
                        "verified": True}
        if existing is None:
            opened = {"deficit_id": deficit_id, "mission_id": mission.mission_id, "function": function,
                      "purpose": purpose, "acceptance": acceptance, "at": iso(now), "verification": verification,
                      "search_order": ["attached", "verified_detached", "installed_software", "builder", "founder"]}
            if spec and spec.get("kind") == "package":
                opened["search_order"] = ["attached", "verified_detached", "existing_project", "installed_package",
                                          "builder", "founder"]
            elif spec is None and reduction is not None:
                opened["search_order"] = ["attached", "verified_detached", "constructed", "builder", "founder"]
            elif spec is None and contract is not None:
                opened["search_order"] = ["attached", "verified_detached", "composition", "installed_software",
                                          "builder", "founder"]
            if repair is not None:
                opened["repair"] = repair
            if self._form_only:
                opened["requested_by_goal"] = self._form_only
            self.journal.record("deficit.opened", opened, key=deficit_id)

        # 2. registered but detached
        for manifest in self.registry.by_function(function):
            if self.registry.state[manifest.capability_id] == "VERIFIED":
                engine_id = manifest.provenance.get("target_capability_id") \
                    if manifest.provider.startswith("composed:") else None
                if engine_id and self.registry.state.get(engine_id) != "ATTACHED":
                    engine = self.registry.manifests.get(engine_id)
                    if engine is None or self.registry.state.get(engine_id) != "VERIFIED" \
                            or not self._attach_dependency(mission, engine, manifest.capability_id, now):
                        self._route(deficit_id, "verified_detached", f"its engine {engine_id} is not attached",
                                    manifest.capability_id)
                        continue
                self._route(deficit_id, "verified_detached", "found", manifest.capability_id)
                return self._attach(mission, manifest, deficit_id, now)
        self._route(deficit_id, "verified_detached", "none", None)

        if spec is None and reduction is not None:
            found = self._recombine_route(mission, function, deficit_id, seed, repair, now)
            if found is not False:
                return found
            self._note_alchemy_catalog(deficit_id, f"{function} {purpose}")
            return self._builder_route(mission, function, deficit_id, now, contract, repair)

        if spec is None:
            if contract is not None:
                found = self._composition_route(mission, function, contract, deficit_id, now)
                if found is not False:
                    return found
                found = self._discovery_route(mission, function, contract, deficit_id, now)
                if found is not False:
                    return found
            else:
                self._route(deficit_id, "installed_software", "no catalogued installed tool or oracle for this "
                            "function", None)
            self._note_alchemy_catalog(deficit_id, f"{function} {purpose}")
            return self._builder_route(mission, function, deficit_id, now, contract, repair)

        if spec.get("kind") == "package":
            found = self._package_route(mission, function, spec, deficit_id, seed, repair, now)
            if found is not False:
                return found
            return self._builder_route(mission, function, deficit_id, now, contract, repair)

        # 3. installed commodity software. A reader that already failed to measure is tried after the others.
        for candidate in self.acquired_reader_order(function, spec["candidates"]):
            binary = installed_binary(candidate.binary_name)
            if binary is None:
                self._route(deficit_id, "installed_software", f"{candidate.binary_name} not installed", None)
                continue
            manifest = self._manifest_for(function, candidate, binary, deficit_id)
            # A signed founder detachment is a choice about this identity, not a
            # missing implementation that discovery may silently re-register.
            if self.registry.state.get(manifest.capability_id) == "DETACHED":
                self._route(deficit_id, "installed_software", "founder-detached; explicit attach required",
                            manifest.capability_id)
                continue
            prior = self._recorded_qualification(deficit_id, manifest.capability_id)
            unregistered = prior is not None and prior["passed"] and manifest.capability_id not in self.registry.state
            if prior is not None and not unregistered:
                self._route(deficit_id, "installed_software", f"{candidate.binary_name} was verified earlier on this "
                            "deficit (recorded; not re-run)", manifest.capability_id)
                continue
            # Verified on this deficit but never registered (the body stopped between the two journal writes): the
            # record names no binary hash, so the frozen oracle runs again before this binary is registered.
            try:
                passed, report = self._verify(function, candidate, binary, seed, manifest)
            except CapabilityError as exc:
                if exc.failure_class == "transient":
                    self._route(deficit_id, "installed_software", f"{candidate.binary_name} not evaluated: host "
                                f"outage ({str(exc)[:200]})", None)
                raise
            if unregistered:
                # The re-verification is evidence about this exact binary: its own fact, keyed by the binary's hash,
                # so the registered binary cites it and a failed re-run supersedes the earlier pass.
                binary_sha256 = manifest.provenance["binary_sha256"]
                self.journal.record("genesis.verified", {"deficit_id": deficit_id,
                                                         "capability_id": manifest.capability_id,
                                                         "passed": passed, "report": report,
                                                         "binary_sha256": binary_sha256,
                                                         "reverified_after": "qualified but not registered "
                                                                             "(the body stopped between the writes)",
                                                         "verifier": "frozen oracle, independent of candidate"},
                                    key=[deficit_id, manifest.capability_id, "reverified", binary_sha256])
                self._route(deficit_id, "installed_software", f"{candidate.binary_name} was verified earlier on this "
                            f"deficit but not registered; re-verified: {'passed' if passed else 'failed'} "
                            f"({len(report.get('failures', []))} failures)", manifest.capability_id)
            else:
                self.journal.record("genesis.verified", {"deficit_id": deficit_id,
                                                         "capability_id": manifest.capability_id,
                                                         "passed": passed, "report": report,
                                                         "verifier": "frozen oracle, independent of candidate"},
                                    key=[deficit_id, manifest.capability_id])
            if not passed:
                self._route(deficit_id, "installed_software", f"{candidate.binary_name} failed verification", None)
                continue
            self.registry.register(manifest, catalog_adapter(function, candidate, binary), state="VERIFIED")
            self.journal.record("capability.registered", {
                "manifest": manifest.to_dict(), "state": "VERIFIED", "deficit_id": deficit_id,
                "origin": {"function": function, "binary_name": candidate.binary_name,
                           "argv": list(candidate.argv), "parse": candidate.parse}},
                key=[manifest.capability_id, manifest.digest()])
            self._route(deficit_id, "installed_software", "acquired", manifest.capability_id)
            return self._attach(mission, manifest, deficit_id, now)
        self._note_alchemy_catalog(deficit_id, f"{function} {purpose}")
        return self._builder_route(mission, function, deficit_id, now, contract, repair)

    def _resolve_cognition(self, mission, function, purpose, now, repair, deficit):
        """A residual geometry from the Competency Compiler: the registered repertoire, then installed open-source
        mechanisms, then a builder and the founder. Whatever is found waits for the founder's attach; the
        candidates this pass found are recorded as the ones the founder is offered."""
        deficit_id, existing = self._deficit_for(mission.mission_id, function)
        record = (existing or {}).get("cognition") or cognition_record(function, deficit)
        if existing is not None:
            repair = existing.get("repair") or repair
        mechanisms = residual_mechanisms(record)
        contract = next((c for c in mission.spec.get("capability_specs", []) if c["function"] == function), None)
        seed = int(sha256_json({"deficit": deficit_id})[7:15], 16)
        if existing is None:
            examined = [{"capability_id": m.capability_id, "state": self.registry.state[m.capability_id],
                         "why_not": self.registry.usable(m.capability_id)[1]} for m in self.registry.by_function(function)]
            failed = ((deficit or {}).get("verification") or {}).get("failed") if isinstance(deficit, dict) else None
            opened = {"deficit_id": deficit_id, "mission_id": mission.mission_id, "function": function,
                      "purpose": purpose, "at": iso(now), "search_order": COGNITION_SEARCH, "cognition": record,
                      "acceptance": {"oracle": {f: CATALOG[f]["oracle_kind"] for f in mechanisms} or None,
                                     "seed": seed,
                                     "vector_digest": sha256_json({f: CATALOG[f]["oracle"](seed) for f in mechanisms})
                                     if mechanisms else None},
                      "verification": {"required_by": {"mission_id": mission.mission_id, "purpose": purpose},
                                       "failed": str(failed or f"no ATTACHED, usable implementation of {function!r} "
                                                                "resolved")[:300],
                                       "unserviceable": examined or "no registered implementation of this function",
                                       "verified": True}}
            if repair is not None:
                opened["repair"] = repair
            self.journal.record("deficit.opened", opened, key=deficit_id)
        # what serves the need, as the compile that reported it saw the body: the rows the compiler found fitting
        # (else Genesis's own family fit), and the formed mechanisms it could already run and got no certified answer
        fitting = compiler_fitting(deficit)
        if fitting is None:
            fitting = self._family_fitting(record)
        # the formed mechanisms the compile ran with no certified answer (its deficit says which), else those usable
        # now, for a deficit recorded before compiles reported them
        tried = compiler_tried(deficit)
        if tried is None:
            tried = [[m.capability_id, m.digest()] for m in self._formed_for(record)
                     if self.registry.usable(m.capability_id)[0]]
        offered = []
        found = self._search_cognition(mission, function, deficit_id, record, mechanisms, contract, seed, repair, now,
                                       offered, fitting)
        self._offer(deficit_id, offered, fitting, tried)
        return found

    def _search_cognition(self, mission, function, deficit_id, record, matched, contract, seed, repair, now,
                          offered: list, fitting=()):
        for named in record["named_by_compiler"]:
            self._route(deficit_id, "frozen_evidence", f"the compiler names {named['mechanism']} (in place of "
                                                       f"{named['supersedes']}) from frozen held-out evidence", None)
        # 2. registered for this exact function and withheld: the founder attaches it
        for manifest in self.registry.by_function(function):
            if self.registry.state[manifest.capability_id] == "VERIFIED":
                self._route(deficit_id, "verified_detached", "found", manifest.capability_id)
                return self._attach(mission, manifest, deficit_id, now, offered)
        self._route(deficit_id, "verified_detached", "none", None)
        # 3. the registered repertoire: the simplest route is a family GREG already has
        offered += self._genome_library(deficit_id, record, fitting)
        if offered:
            self._route(deficit_id, "installed_package", "not searched: a registered intelligence fits this geometry; "
                                                         "attaching it is the simpler route", None)
            self._route(deficit_id, "founder", "escalated", None)
            return None
        # 4. installed open-source mechanisms that declare this geometry (DEPEND)
        if not record["inputs_known"]:
            self._route(deficit_id, "installed_package", "the deficit names no usable inputs, so no mechanism can be "
                                                         "matched to it", None)
        elif not matched:
            unnamed = record.get("unnamed_inputs")
            self._route(deficit_id, "installed_package", "no catalogued open-source mechanism serves this geometry "
                                                         f"with inputs {shown(record['required_inputs'])}"
                                                         + (f" and {unnamed} input(s) known only by digest, which no "
                                                            "mechanism reads" if unnamed else ""), None)
        for mechanism in matched:                 # formed for an earlier deficit and still awaiting the founder
            for manifest in self.registry.by_function(mechanism):
                if is_formed(manifest) and self.registry.state[manifest.capability_id] == "VERIFIED":
                    self._route(deficit_id, "installed_package", "qualified earlier; awaiting the founder's attach",
                                manifest.capability_id)
                    return self._attach(mission, manifest, deficit_id, now, offered)
        for mechanism in matched:
            found = self._package_route(mission, mechanism, CATALOG[mechanism], deficit_id, seed, repair, now,
                                        offered)
            if found is not False:
                return found
        self._note_alchemy_catalog(deficit_id, f"{function} {' '.join(matched)}".strip())
        return self._builder_route(mission, function, deficit_id, now, contract, repair, offered)

    def _genome_library(self, deficit_id: str, record: dict, fitting=()) -> list[str]:
        """Registered intelligences whose native geometry and inputs fit the residual; returns attach candidates.

        The rows and their verdicts are the Competency Compiler's own (``compiler.family_rows``: native epistemic
        class, every native input present, composition stage, frozen admission status, and a relaxation of a fuller
        fitting method), so Genesis offers exactly the families the compiler would route to once attached. A request
        in a one-part recipe's shape (``{"capacity_network": {...}}``) names only its part, whose inputs the residual
        does not carry: the compiler fitted families to the part, and its own fitting operation rows (``fitting``)
        that the family rows cannot see are offered the same way. A registered, withheld (VERIFIED) family is
        reported for the founder to attach; GREG never attaches it. Detached, quarantined or unregistered families
        are reported, not offered."""
        from greg.cognition import catalog, compiler
        from greg.cognition.genomes import library
        provided, declared = set(record["required_inputs"]), record["geometry"]
        fits = self._fits(record)
        if isinstance(fits, str):
            self._route(deficit_id, "genome_library", fits, None)
            return []
        found, noted = [], False
        for cid, own in sorted(fits.items()):
            row = next((r for r in own if not r["rejected"]), None)
            if row is None:
                self._route(deficit_id, "genome_library", f"{cid} fits but is not a candidate: {own[0]['rejected']}",
                            cid)
                noted = True
                continue
            why = self._not_offered(cid)
            if why:
                self._route(deficit_id, "genome_library", f"{cid} fits but is not a candidate: {why}", cid)
                noted = True
                continue
            found.append(cid)
            # a frozen status that persists from another version of the code (negative evidence awaiting a
            # re-admission) is labelled with the version it was measured at, never presented as this version's
            stale = row.get("stale_measurements") if not row.get("stale_evidence") else None
            at = {"admission_version": stale["version_measured"], "current_version": stale["version_current"]} \
                if stale else {}
            label = row["status"] + (f", measured at version {at['admission_version']}" if at else "")
            self._route(deficit_id, "genome_library", f"attach candidate: {cid} ({label}) fits by native class "
                                                      f"and inputs {row['inputs']}; registered and withheld; GREG "
                                                      "does not attach it", cid)
            self.journal.record("deficit.awaiting_attach", {
                "deficit_id": deficit_id, "capability_id": cid, "admission_status": row["status"], **at,
                "why": "a registered, withheld intelligence fits the residual geometry; attaching it is the "
                       "founder's decision"}, key=[deficit_id, "await", cid, row["status"]])
        # operation rows the compiler fitted to the request's one typed part: its row, not the residual's input names,
        # decides (the family rows above decide every family they see)
        for cid in dict.fromkeys(r["method"] for r in fitting or ()
                                 if r["kind"] == "operation" and r["method"] not in fits):
            why = self._not_offered(cid)
            if why:
                self._route(deficit_id, "genome_library", f"{cid} fits the request's part but is not a candidate: "
                                                          f"{why}", cid)
                noted = True
                continue
            found.append(cid)
            self._route(deficit_id, "genome_library", f"attach candidate: {cid} fits the request's one typed part by "
                                                      "the compiler's own row; registered and withheld; GREG does not "
                                                      "attach it", cid)
            self.journal.record("deficit.awaiting_attach", {
                "deficit_id": deficit_id, "capability_id": cid,
                "why": "a registered, withheld intelligence fits the request's part; attaching it is the founder's "
                       "decision"}, key=[deficit_id, "await", cid, "part"])
        near = []
        if declared:                    # reported, never offered: the same geometry, some of the inputs
            genomes = library.executables()
            for family, (_, operations, classes, _, _) in sorted(catalog.FAMILIES.items()):
                cid = "cognition." + family
                if declared not in classes or cid in fits or cid in found:
                    continue
                needs = ([tuple(genomes[family].genome.required_inputs)] if family in genomes
                         else [compiler.NATIVE_INPUTS[op] for op in operations if op in compiler.NATIVE_INPUTS])
                close = next((need for need in needs if set(need) & provided), None)
                if close:
                    near.append((cid, sorted(set(close) - provided)))
        for cid, missing in near[:5]:
            self._route(deficit_id, "genome_library", f"{cid} has this geometry but also needs inputs {missing}", cid)
        if not found and not noted and not near:
            self._route(deficit_id, "genome_library", "no registered intelligence fits: none "
                                                      f"{'of geometry ' + declared + ' ' if declared else ''}takes "
                                                      f"its native inputs from {shown(sorted(provided))}", None)
        return found

    def _not_offered(self, cid: str) -> str | None:
        """Why a fitting registered intelligence is not an attach candidate on this body, else None (withheld)."""
        state = self.registry.state.get(cid)
        return ("not registered on this body" if state is None
                else "founder-detached; explicit attach required" if state == "DETACHED"
                else f"attached ({self.registry.usable(cid)[1]})" if state == "ATTACHED"
                else f"state {state}" if state != "VERIFIED" else None)

    @staticmethod
    def _fits(record: dict):
        """The compiler's family rows for a residual, by method (``compiler.family_rows`` on its declared geometry and
        input names), or why none can be matched to it."""
        from greg.cognition import compiler
        declared = record["geometry"]
        if not record["inputs_known"]:
            return "the deficit names no usable inputs, so no registered intelligence can be matched to it"
        if declared and not is_epistemic_class(declared):
            return (f"the declared geometry {str(declared)[:80]!r} is not an epistemic class, so no registered "
                    "intelligence matches it (the compiler's own result)")
        rows = compiler.family_rows(set(record["required_inputs"]), compiler.CompetencyGeometry(geometry=declared),
                                    compiler.evidence_index())
        fits = {}
        for row in rows:
            if not declared or declared in row["epistemic_classes"]:   # else the compiler rejects it by geometry
                fits.setdefault(row["method"], []).append(row)
        return fits

    def _family_fitting(self, record: dict) -> list[dict]:
        """Genesis's own fit for a residual the compiler did not describe, in ``compiler.fitting``'s form: every family
        row the compiler would not reject for these inputs."""
        from greg.cognition import compiler
        fits = self._fits(record)
        return [] if isinstance(fits, str) else compiler.fitting(
            [row for own in fits.values() for row in own if not row["rejected"]])

    def _package_route(self, mission, function, spec, deficit_id, seed, repair, now, offered=None):
        """Existing project mechanisms first, then installed open-source packages (DEPEND).

        Returns the attached manifest, None when one awaits the founder's attach, or False
        when no package qualified (the caller continues to the builder route)."""
        noted = {cid for cid, _ in spec.get("project", ())}
        for cid, why_not in spec.get("project", ()):
            state = self.registry.state.get(cid) or "not registered on this body"
            self._route(deficit_id, "existing_project", f"{cid} ({state}): {why_not}", cid)
        # the body's own registry, queried by this function's input signature (acceptance C.G4): a registered
        # capability that reads the same inputs is named with what it serves; only a certified answer qualifies
        required = {k for k, kind in spec.get("inputs", {"edges": "list", "source": "str"}).items()
                    if not str(kind).endswith("?")}
        for genome in genomes_by_signature(self.registry.genomes, dict.fromkeys(required)):
            manifest = self.registry.manifests.get(genome.name)
            if manifest is None or genome.name in noted or manifest.function == function:
                continue
            self._route(deficit_id, "existing_project", f"{genome.name} ({self.registry.state[genome.name]}): "
                        f"registered with this function's inputs {sorted(required)} but serves {manifest.function}; "
                        f"only a certified {function} answer qualifies", genome.name)
        for name, why in spec.get("same_engine", ()):
            self._route(deficit_id, "installed_package", f"{name}: {why}", None)
        for candidate in spec["candidates"]:
            dist = mechanisms.installed(candidate.distribution)
            if dist is None:
                self._route(deficit_id, "installed_package", f"{candidate.distribution} not installed (GREG installs "
                                                             "nothing; you may)", None)
                continue
            try:
                card = mechanisms.card(candidate, function, dist)
            except CapabilityError as exc:
                self._route(deficit_id, "installed_package", f"{candidate.distribution} cannot be pinned: {exc}"[:300],
                            None)
                continue
            manifest = self._package_manifest(function, candidate, card, deficit_id)
            if self.registry.state.get(manifest.capability_id) == "DETACHED":
                self._route(deficit_id, "installed_package", "founder-detached; explicit attach required",
                            manifest.capability_id)
                continue
            if "signature" in spec and self.registry.state.get(manifest.capability_id) == "ATTACHED":
                # a cognition deficit despite this attached mechanism: the compiler's receipt says why; a
                # re-qualification here would silently withdraw the founder's attach
                self._route(deficit_id, "installed_package", "attached, yet the compiler obtained no certified answer "
                                                             "from it (its receipt records why)",
                            manifest.capability_id)
                continue
            if repair and repair.get("capability_id") == manifest.capability_id:
                self._route(deficit_id, "installed_package", "this package failed in service; a different provider is "
                                                             "preferred (the founder may re-attach it)",
                            manifest.capability_id)
                continue
            prior = self._recorded_qualification(deficit_id, manifest.capability_id, card["package_digest"])
            if prior is not None and not (prior["passed"] and manifest.capability_id not in self.registry.state):
                self._route(deficit_id, "installed_package", f"{candidate.distribution} "
                            f"{'qualified' if prior['passed'] else 'failed qualification'} earlier on this deficit "
                            "(recorded; not re-run)", manifest.capability_id)
                continue
            if prior is not None:
                # Qualified on this deficit with these exact pinned files, but never registered: the body stopped
                # between the two journal writes. The recorded qualification stands (same package digest), so the
                # package is registered from it, not skipped for a weaker candidate or the builder.
                passed, report = True, prior["report"]
                self._route(deficit_id, "installed_package", f"{candidate.distribution} qualified earlier on this "
                            "deficit but was not registered (recorded; not re-run)", manifest.capability_id)
            else:
                try:
                    passed, report = qualify_package(function, candidate, card, seed)
                except CapabilityError as exc:
                    if exc.failure_class == "transient":
                        self._route(deficit_id, "installed_package", f"{candidate.distribution} not evaluated: host "
                                    f"outage ({str(exc)[:200]})", None)
                    raise
                self.journal.record("genesis.verified", {"deficit_id": deficit_id,
                                                         "capability_id": manifest.capability_id,
                                                         "passed": passed, "report": report, "mechanism": card,
                                                         "verifier": "frozen oracle and GREG certificate, independent "
                                                                     "of the package"},
                                    key=[deficit_id, manifest.capability_id, card["package_digest"]])
            if not passed:
                self._route(deficit_id, "installed_package", f"{candidate.distribution} failed qualification", None)
                continue
            manifest = self._package_manifest(function, candidate, card, deficit_id, report)
            self.registry.register(manifest, package_adapter(function, candidate), state="VERIFIED")
            self.journal.record("capability.registered", {
                "manifest": manifest.to_dict(), "state": "VERIFIED", "deficit_id": deficit_id,
                "origin": {"kind": "package", "function": function, "distribution": candidate.distribution,
                           "module": candidate.module, "runner": candidate.runner}},
                key=[manifest.capability_id, manifest.digest()])
            self._route(deficit_id, "installed_package", "acquired", manifest.capability_id)
            return self._attach(mission, manifest, deficit_id, now, offered)
        return False

    def _recombine_route(self, mission, function, deficit_id, seed, repair, now):
        """Construct the function by certified reduction onto an engine GREG already trusts (RECOMBINE).

        Returns the attached manifest, None while it (or its engine) awaits the founder's attach,
        or False when no constructed capability qualified (the caller continues to the builder)."""
        found = recombine.chain(function, CATALOG)
        if found is None:
            self._route(deficit_id, "constructed", "no reduction chain ends at a catalogued engine", None)
            return False
        path, engine_function = found
        self._route(deficit_id, "constructed", "chain " + " -> ".join([r.function for r in path] + [engine_function]),
                    None)
        engine = self.find_attached(engine_function)
        if engine is None:
            # The engine is itself a deficit, searched by the same ladder and recorded with this lineage.
            engine = self.resolve(mission=mission, function=engine_function, now=now,
                                  purpose=f"engine for constructed {function} ({deficit_id})")
        if engine is None:
            self._route(deficit_id, "constructed", f"engine {engine_function} is not attached yet", None)
            return None
        manifest = self._composed_manifest(function, path, engine, deficit_id)
        if self.registry.state.get(manifest.capability_id) == "DETACHED":
            self._route(deficit_id, "constructed", "founder-detached; explicit attach required", manifest.capability_id)
            return False
        if repair and repair.get("capability_id") == manifest.capability_id:
            self._route(deficit_id, "constructed", "this construction failed in service; a different engine is "
                                                   "required (the founder may re-attach it)", manifest.capability_id)
            return False
        prior = self._recorded_qualification(deficit_id, manifest.capability_id)
        if prior is not None and not (prior["passed"] and manifest.capability_id not in self.registry.state):
            refusal = None if prior["passed"] else recombine.integration_refusal(prior.get("report"), earlier=True)
            verdict = "qualified" if prior["passed"] else "failed qualification"
            self._route(deficit_id, "constructed", refusal or f"{verdict} earlier on this deficit (recorded; not re-run)",
                        manifest.capability_id)
            return False
        adapter = recombine.composed_adapter(path, self.registry)
        try:
            passed, report = recombine.qualify(path, adapter, manifest, seed)
        except CapabilityError as exc:
            if exc.failure_class == "transient":
                self._route(deficit_id, "constructed", f"not evaluated: host outage ({str(exc)[:200]})",
                            manifest.capability_id)
            raise
        # Qualified on this deficit but never registered (the body stopped between the two journal writes): the
        # record does not name the engine it ran through, so the construction is qualified again through the engine
        # attached now, and that run is kept as its own evidence beside the first.
        requalified = prior is not None
        runs = sum(1 for e in self.journal.replay("genesis.verified")
                   if e.payload["deficit_id"] == deficit_id and e.payload["capability_id"] == manifest.capability_id)
        self.journal.record("genesis.verified", {"deficit_id": deficit_id, "capability_id": manifest.capability_id,
                                                 "passed": passed, "report": report,
                                                 "mechanism": [r.card | {"reduction_id": r.reduction_id}
                                                               for r in path],
                                                 "verifier": "frozen brute-force oracle of the constructed function "
                                                             "and GREG's problem-level certificate, independent of "
                                                             "the engine",
                                                 **({"requalified": "qualified earlier on this deficit, never "
                                                                    "registered; run again through engine "
                                                                    + engine.digest()} if requalified else {})},
                            key=[deficit_id, manifest.capability_id, manifest.provenance["chain_digest"],
                                 *(["requalified", runs] if requalified else [])])
        if not passed:
            self._route(deficit_id, "constructed", "failed qualification"
                        if (refusal := recombine.integration_refusal(report)) is None else refusal,
                        manifest.capability_id)
            return False
        manifest = self._composed_manifest(function, path, engine, deficit_id, report)
        self.registry.register(manifest, adapter, state="VERIFIED")
        self.journal.record("capability.registered", {
            "manifest": manifest.to_dict(), "state": "VERIFIED", "deficit_id": deficit_id,
            "origin": {"kind": "composed", "function": function, "chain": [r.reduction_id for r in path],
                       "chain_digest": manifest.provenance["chain_digest"],
                       "target_capability_id": engine.capability_id}},
            key=[manifest.capability_id, manifest.digest()])
        self._route(deficit_id, "constructed", "constructed and verified", manifest.capability_id)
        return self._attach(mission, manifest, deficit_id, now)

    def _composed_manifest(self, function, path, engine, deficit_id, report=None) -> CapabilityManifest:
        head, digest = path[0], recombine.chain_digest(path)
        if engine.consequence_class != "read_only":
            raise CapabilityError("a constructed capability may only compose read-only engines")
        return CapabilityManifest(
            capability_id=f"composed.{function}.{engine.capability_id.rsplit('.', 1)[-1]}.{digest[:10]}",
            version="1.0.0", provider="composed:" + "+".join(r.reduction_id for r in path), function=function,
            description=head.description[:300], route="internal", consequence_class="read_only", inputs=head.inputs,
            outputs={"certified": "bool", "certificate": "dict"}, target_prefix="cognition:", filesystem="none",
            retry_safe=True, tests=(f"frozen-oracle:{function}", "certificate:every-call"),
            strengthens=("capability_formation", "proof", "compounding"),
            provenance={"mode": "RECOMBINE", "chain": [r.reduction_id for r in path], "chain_digest": digest,
                        "source_digests": {r.reduction_id: recombine.source_digest(r) for r in path},
                        "target_capability_id": engine.capability_id, "target_manifest_digest": engine.digest(),
                        "engine_function": engine.function, "deficit_id": deficit_id,
                        "baseline": head.baseline, "cards": [r.card for r in path],
                        "builder": "none: constructed by certified reduction from GREG's reduction library",
                        "license": "GREG code; the engine keeps its own license (see its manifest)",
                        **({"qualification": report} if report else {})})

    def _recorded_qualification(self, deficit_id: str, capability_id: str, digest: str | None = None):
        """A qualification already recorded on this deficit is reused, never re-run: the ledger holds one
        fact per (deficit, candidate), and re-running it would only repeat the same evidence."""
        for event in reversed(self.journal.replay("genesis.verified")):
            p = event.payload
            if p["deficit_id"] == deficit_id and p["capability_id"] == capability_id and \
                    (digest is None or (p.get("mechanism") or {}).get("package_digest") == digest):
                return p
        return None

    def _package_manifest(self, function, candidate: PackageCandidate, card: dict, deficit_id: str,
                          report: dict | None = None) -> CapabilityManifest:
        spec = CATALOG[function]
        runner = spec["runners"][candidate.runner]
        return CapabilityManifest(
            capability_id=f"acquired.{function}.{candidate.distribution}", version="1.0.0",
            provider=f"installed:python:{candidate.distribution}=={card['version']}", function=function,
            description=spec["description"], route="internal", consequence_class="read_only",
            inputs=spec.get("inputs", {"edges": "list", "source": "str"}),
            outputs={spec["output_field"]: "bool", "certificate": "dict"},
            target_prefix="cognition:", filesystem="none", retry_safe=True,
            tests=(f"frozen-oracle:{function}", "certificate:every-call"), strengthens=("capability_formation", "proof"),
            provenance={**card, "deficit_id": deficit_id, "runner": candidate.runner,
                        "runner_sha256": hashlib.sha256(runner.encode()).hexdigest(),
                        "builder": "none: installed open-source package acquired by search",
                        **({"qualification": report} if report else {})})

    def _route(self, deficit_id, route, result, capability_id):
        self.journal.record("genesis.route", {"deficit_id": deficit_id, "route": route, "result": result,
                                              "capability_id": capability_id},
                            key=[deficit_id, route, result, capability_id])

    def _note_alchemy_catalog(self, deficit_id: str, query: str, *, limit: int = 5) -> list[dict]:
        """Read-only Mechanism Alchemy Catalog lookup emitted as advisory metadata.

        Recorded as ``genesis.alchemy_advice`` (never via ``_route()``) so it does not
        alter the ``genesis.route`` resolution order. Never attaches a capability,
        never executes catalog code, and never widens authority.
        """
        from greg.alchemy_catalog import DEFAULT_CATALOG_PATH, search_catalog

        hits = search_catalog(DEFAULT_CATALOG_PATH, query, limit=limit)
        if not hits:
            self.journal.record(
                "genesis.alchemy_advice",
                {
                    "deficit_id": deficit_id,
                    "source": "alchemy_catalog",
                    "result": "none",
                    "capability_id": None,
                    "authority_created": False,
                },
                key=[deficit_id, "alchemy_catalog", "none"],
            )
            return []
        ids = ",".join(str(hit.get("id", "unknown")) for hit in hits[:limit])
        result = f"advisory candidates (no authority): {ids}"
        self.journal.record(
            "genesis.alchemy_advice",
            {
                "deficit_id": deficit_id,
                "source": "alchemy_catalog",
                "result": result,
                "capability_id": None,
                "authority_created": False,
            },
            key=[deficit_id, "alchemy_catalog", result],
        )
        return hits

    def _replay_text(self, repair: dict | None):
        """The live input that broke the predecessor, read locally from the body's read roots."""
        path = (repair or {}).get("replay_path")
        if not path:
            return None
        path = Path(path).resolve()
        if not any(path == r or r in path.parents for r in self.read_roots) or not path.is_file():
            return None
        data = path.read_bytes()
        return data.decode("utf-8", errors="replace") if len(data) <= builders.MAX_INPUT else None

    def _discovery_route(self, mission, function, contract, deficit_id, now):
        """Installed software found by behaviour against the founder-signed contract (acceptance C.G3).

        Each installed template is screened on the contract's public examples; the first that answers all of them is
        qualified on examples and held-out vectors through the same adapter it will serve with, then registered and
        attached under the usual rules. Returns the attached manifest, None when a match waits for the founder, and
        False when nothing installed behaves as the contract says (the builder is next)."""
        public = [v for v in contract.get("examples", []) if isinstance(v.get("input_text"), str)]
        held = [v for v in contract.get("held_out", []) if isinstance(v.get("input_text"), str)]
        tried, unusable = [], {cid for cid, st in self.registry.state.items() if st in ("DETACHED", "QUARANTINED")}
        if not public or len(public) != len(contract.get("examples", [])) or not held \
                or len(held) != len(contract.get("held_out", [])) or not contract.get("output_field"):
            self._route(deficit_id, "installed_software", "the contract's vectors are not text inputs with a named "
                        "output field; no installed tool can be tried on them", None)
            return False
        spec = {"description": contract["description"], "output_field": contract["output_field"]}
        # what is installed, by content: a search that found nothing is not run again until this changes
        present = {}
        for name in dict.fromkeys(c.binary_name for c in DISCOVERY_TEMPLATES):
            found = installed_binary(name)
            if found:
                present[name] = hashlib.sha256(Path(found).read_bytes()).hexdigest()
        fingerprint = sha256_json({"installed": present, "unusable": sorted(unusable)})
        if any(e.payload["deficit_id"] == deficit_id and e.payload.get("selected") is None
               and e.payload.get("installed") == fingerprint for e in self.journal.replay("genesis.discovery")):
            self._route(deficit_id, "installed_software", "no installed tool behaves as the contract says (searched "
                        "earlier on this deficit; nothing installed has changed)", None)
            return False
        for candidate in DISCOVERY_TEMPLATES:
            entry = {"binary_name": candidate.binary_name, "argv": list(candidate.argv[1:]), "parse": candidate.parse}
            tried.append(entry)
            cid = f"acquired.{function}.{candidate.binary_name}"
            binary = installed_binary(candidate.binary_name)
            if binary is None:
                entry["result"] = "not installed"
                continue
            if cid in unusable:
                entry["result"] = f"{cid} is {self.registry.state[cid]}; not re-registered by discovery"
                continue
            try:
                miss = _screen(candidate, binary, public)
            except CapabilityError as exc:
                if exc.failure_class == "transient":
                    self._route(deficit_id, "installed_software", f"discovery not finished: host outage "
                                f"({str(exc)[:200]})", None)
                    raise
                miss = f"refused a public example: {str(exc)[:120]}"
            if miss:
                entry["result"] = miss
                continue
            manifest = self._manifest_for(function, candidate, binary, deficit_id, spec=spec)
            vectors = [{"name": f"case{i}.txt", "data": v["input_text"].encode(), "expected": v["expected"]}
                       for i, v in enumerate(public + held)]
            passed, report = self._verify(function, candidate, binary, None, manifest, vectors=vectors, spec=spec)
            self.journal.record("genesis.verified", {"deficit_id": deficit_id, "capability_id": manifest.capability_id,
                                                     "passed": passed, "report": report,
                                                     "verifier": "founder-signed contract: public examples and held-"
                                                                 "out vectors, through the serving adapter"},
                                key=[deficit_id, manifest.capability_id, " ".join(entry["argv"])])
            if not passed:
                entry["result"] = f"matched the public examples, failed {len(report['failures'])} of " \
                                  f"{report['cases']} contract vectors"
                continue
            entry["result"] = "qualified"
            self.journal.record("genesis.discovery", {"deficit_id": deficit_id, "function": function,
                                                      "tried": tried, "selected": manifest.capability_id,
                                                      "templates": len(DISCOVERY_TEMPLATES), "installed": fingerprint},
                                key=[deficit_id, "discovery", fingerprint])
            self.registry.register(manifest, catalog_adapter(function, candidate, binary, spec=spec), state="VERIFIED")
            self.journal.record("capability.registered", {
                "manifest": manifest.to_dict(), "state": "VERIFIED", "deficit_id": deficit_id,
                "origin": {"kind": "discovered", "function": function, "binary_name": candidate.binary_name,
                           "argv": list(candidate.argv), "parse": candidate.parse, "contract": spec}},
                key=[manifest.capability_id, manifest.digest()])
            self._route(deficit_id, "installed_software", "discovered by behaviour: " + " ".join(
                [candidate.binary_name, *entry["argv"]]), manifest.capability_id)
            return self._attach(mission, manifest, deficit_id, now)
        installed = sum(1 for e in tried if e["result"] != "not installed")
        self.journal.record("genesis.discovery", {"deficit_id": deficit_id, "function": function, "tried": tried,
                                                  "selected": None, "templates": len(DISCOVERY_TEMPLATES),
                                                  "installed": fingerprint},
                            key=[deficit_id, "discovery", fingerprint])
        self._route(deficit_id, "installed_software", f"no installed tool behaves as the contract says ({installed} "
                    f"of {len(DISCOVERY_TEMPLATES)} templates installed and tried)", None)
        return False

    def _composition_route(self, mission, function, contract, deficit_id, now):
        """Reconfigure or compose what the body already has (doctrine rung 2; acceptance C.G4).

        Queries the registry inventory and its GenomeRegistry for readers by signature (one required input,
        ``path``), keeps the ATTACHED, usable, read-only, network-free ones the mission's signed cone admits, and
        tries every single reader's output field, then every two-reader chain (the first's text handed to the second
        as a file), on the contract's public examples, the shortest first. The first that answers them is qualified on
        examples and held-out vectors through the adapter it will serve with, registered and attached under the usual
        rules. Returns the attached manifest, None when it waits for the founder, False when nothing composes."""
        public = [v for v in contract.get("examples", []) if isinstance(v.get("input_text"), str)]
        held = [v for v in contract.get("held_out", []) if isinstance(v.get("input_text"), str)]
        field = contract.get("output_field")
        if not public or len(public) != len(contract.get("examples", [])) or not held \
                or len(held) != len(contract.get("held_out", [])) or not field:
            self._route(deficit_id, "composition", "the contract's vectors are not text inputs with a named output "
                        "field; no composition can be tried on them", None)
            return False
        signature = {"path": "str"}
        genomes = [g.name for g in genomes_by_signature(self.registry.genomes, signature)]
        rows = {row["capability_id"]: row for row in self.registry.inventory()}
        examined, readers = [], []
        for cid in genomes:
            manifest, row = self.registry.manifests.get(cid), rows.get(cid)
            if manifest is None or row is None:
                continue
            why = (f"state {row['state']}" if row["state"] != "ATTACHED"
                   else "serves this function itself" if manifest.function == function
                   else "a composition itself" if manifest.provider.startswith(PIPELINE)
                   else "a cognition capability" if manifest.function.startswith("cognition.")
                   else f"consequence class {manifest.consequence_class}" if manifest.consequence_class != "read_only"
                   else f"network {manifest.network}" if manifest.network != "none" or manifest.credentials
                   else "outside the mission's signed light cone" if not mission.cone._capability_inside(cid)
                   else None if self.registry.usable(cid)[0] else self.registry.usable(cid)[1])
            examined.append({"capability_id": cid, "function": manifest.function, "state": row["state"],
                             "inputs": dict(manifest.inputs), "outputs": dict(manifest.outputs),
                             "manifest_digest": manifest.digest(), "eligible": why is None,
                             **({"why_not": why} if why else {})})
            if why is None and _reader_inputs(manifest) == set(signature):
                readers.append(manifest)
        readers = readers[:MAX_COMPOSE_READERS]
        fingerprint = sha256_json({"examined": examined, "contract": [contract["examples"], contract["held_out"]]})
        names = shown([r.capability_id for r in readers])
        if any(e.payload["deficit_id"] == deficit_id and e.payload.get("selected") is None
               and e.payload.get("inventory") == fingerprint for e in self.journal.replay("genesis.composition")):
            self._route(deficit_id, "composition", f"no composition of the {len(readers)} in-cone attached readers "
                        f"({', '.join(names) or 'none'}) answers the contract (searched earlier on this deficit; the "
                        "inventory has not changed)", None)
            return False
        tried, selected = [], None
        with tempfile.TemporaryDirectory(prefix="greg-compose-") as tmp:
            tmp = Path(tmp)
            cache = {}

            def run(manifest, text):
                key = (manifest.capability_id, text)
                if key not in cache:
                    path = tmp / f"in-{len(cache)}.txt"
                    path.write_text(text, encoding="utf-8")
                    ctx = InvocationContext(workspace=tmp, read_roots=(tmp,), secrets=None, manifest=manifest)
                    try:
                        out = self.registry.adapters[manifest.capability_id]({"path": str(path)}, ctx)
                        cache[key] = out if isinstance(out, dict) else {}
                    except CapabilityError as exc:
                        if exc.failure_class == "transient":
                            raise
                        cache[key] = {}
                    except Exception:  # a reader that fails on an input is evidence, not a crash
                        cache[key] = {}
                return cache[key]

            def answers(chain, vectors):
                for vector in vectors:
                    text = vector["input_text"]
                    for i, (manifest, out_field) in enumerate(chain):
                        value = run(manifest, text).get(out_field, _MISSING)
                        if value is _MISSING or (i < len(chain) - 1 and not isinstance(value, str)):
                            return False
                        text = value
                    if not _same(text, vector["expected"]):
                        return False
                return True

            def fields(manifest, text_only=False):
                out = run(manifest, public[0]["input_text"])
                return [k for k in sorted(out) if k != "path" and (not text_only or isinstance(out[k], str))]

            chains = [[(r, f)] for r in readers for f in fields(r)]
            chains += [[(a, fa), (b, fb)] for a in readers for fa in fields(a, text_only=True)
                       for b in readers for fb in fields(b)]
            for chain in chains:
                label = " -> ".join(f"{m.capability_id}[{f}]" for m, f in chain)
                if not answers(chain, public):
                    tried.append({"chain": label, "result": "missed a public example"})
                    continue
                if not answers(chain, held):
                    tried.append({"chain": label, "result": "answered the public examples, missed a held-out vector"})
                    continue
                tried.append({"chain": label, "result": "answers every contract vector"})
                selected = chain
                break
        record = {"deficit_id": deficit_id, "function": function, "signature": signature,
                  "genome_matches": len(genomes), "examined": examined,
                  "readers": [r.capability_id for r in readers], "tried": tried[-64:], "chains_tried": len(tried),
                  "inventory": fingerprint}
        if selected is None:
            self.journal.record("genesis.composition", {**record, "selected": None},
                                key=[deficit_id, "composition", fingerprint])
            self._route(deficit_id, "composition", f"no composition of the {len(readers)} in-cone attached readers "
                        f"({', '.join(names) or 'none'}) answers the contract ({len(tried)} chains tried; registry "
                        f"entries examined: {', '.join(shown([e['capability_id'] for e in examined])) or 'none'})",
                        None)
            return False
        steps = [{"capability_id": m.capability_id, "field": f, "manifest_digest": m.digest(),
                  "function": m.function} for m, f in selected]
        digest = sha256_json({"function": function, "steps": steps, "output_field": field})
        manifest = self._pipeline_manifest(function, contract, steps, digest, deficit_id)
        if self.registry.state.get(manifest.capability_id) in ("DETACHED", "QUARANTINED"):
            self.journal.record("genesis.composition", {**record, "selected": None},
                                key=[deficit_id, "composition", fingerprint])
            self._route(deficit_id, "composition", f"{manifest.capability_id} is "
                        f"{self.registry.state[manifest.capability_id]}; not re-registered by composition",
                        manifest.capability_id)
            return False
        adapter = pipeline_adapter(steps, field, self.registry)
        vectors = public + held
        failures = []
        with tempfile.TemporaryDirectory(prefix="greg-compose-") as tmp:   # the serving adapter, end to end
            tmp = Path(tmp)
            ctx = InvocationContext(workspace=tmp / "work", read_roots=(tmp,), secrets=None, manifest=manifest)
            for i, vector in enumerate(vectors):
                path = tmp / f"case{i}.txt"
                path.write_text(vector["input_text"], encoding="utf-8")
                try:
                    got = adapter({"path": str(path)}, ctx)[field]
                except CapabilityError as exc:
                    if exc.failure_class == "transient":
                        raise
                    failures.append({"case": i, "error": type(exc).__name__})
                    continue
                if not _same(got, vector["expected"]):
                    failures.append({"case": i, "got": str(got)[:80], "expected": str(vector["expected"])[:80]})
        report = {"cases": len(vectors), "failures": failures, "steps": [s["capability_id"] for s in steps]}
        passed = not failures
        self.journal.record("genesis.verified", {"deficit_id": deficit_id, "capability_id": manifest.capability_id,
                                                 "passed": passed, "report": report,
                                                 "verifier": "founder-signed contract: public examples and held-out "
                                                             "vectors, through the composed serving adapter"},
                            key=[deficit_id, manifest.capability_id, digest])
        self.journal.record("genesis.composition", {**record, "selected": manifest.capability_id if passed else None},
                            key=[deficit_id, "composition", fingerprint])
        if not passed:
            self._route(deficit_id, "composition", f"{manifest.capability_id} failed qualification", None)
            return False
        manifest = self._pipeline_manifest(function, contract, steps, digest, deficit_id, report)
        self.registry.register(manifest, adapter, state="VERIFIED")
        self.journal.record("capability.registered", {
            "manifest": manifest.to_dict(), "state": "VERIFIED", "deficit_id": deficit_id,
            "origin": {"kind": "pipeline", "function": function, "steps": steps, "output_field": field,
                       "pipeline_digest": digest}},
            key=[manifest.capability_id, manifest.digest()])
        kind = "reconfigured" if len(steps) == 1 else "composed"
        self._route(deficit_id, "composition", f"{kind} and verified: " + " -> ".join(
            f"{s['capability_id']}[{s['field']}]" for s in steps) + " (registry entries examined: "
            + ", ".join(shown([e["capability_id"] for e in examined])) + ")", manifest.capability_id)
        return self._attach(mission, manifest, deficit_id, now)

    def _pipeline_manifest(self, function, contract, steps, digest, deficit_id, report=None) -> CapabilityManifest:
        return CapabilityManifest(
            capability_id=f"composed.{function}.{digest[7:19]}", version="1.0.0",
            provider=PIPELINE + "+".join(s["capability_id"] for s in steps), function=function,
            description=contract["description"][:300], route="internal", consequence_class="read_only",
            inputs={"path": "str"}, outputs={contract["output_field"]: contract.get("returns", "value"),
                                             "path": "str"},
            target_prefix="fs:", filesystem="read-scoped", retry_safe=True, tests=(f"founder-oracle:{deficit_id}",),
            strengthens=("capability_formation", "proof", "compounding"),
            provenance={"mode": "COMPOSE" if len(steps) > 1 else "RECONFIGURE", "steps": steps,
                        "pipeline_digest": digest, "deficit_id": deficit_id,
                        "oracle": "founder-signed contract: public examples and held-out vectors",
                        "builder": "none: composed from attached capabilities found in the registry",
                        "license": "GREG code; each step keeps its own license (see its manifest)",
                        **({"qualification": report} if report else {})})

    def _builder_route(self, mission, function, deficit_id, now, contract=None, repair=None, offered=None):
        """Commission the residual capability against the founder-frozen contract, verify, register."""
        if not any(
            e.payload.get("deficit_id") == deficit_id and e.payload.get("source") == "alchemy_catalog"
            for e in self.journal.replay("genesis.alchemy_advice")
        ):
            self._note_alchemy_catalog(deficit_id, function)
        if self._form_only:
            self._route(deficit_id, "builder", f"goal {self._form_only[:23]} asked for formation: a goal never "
                                               "commissions a builder or spends a build budget", None)
            self._route(deficit_id, "founder", "escalated", None)
            return None
        if self.builder is None or contract is None:
            why = ("no builder attached (coding agent/human/model not connected)" if self.builder is None
                   else "the mission declares no contract for this function; nothing to build against")
            self._route(deficit_id, "builder", why, None)
            self._route(deficit_id, "founder", "escalated", None)
            return None
        # The signed build budget covers the function for the whole mission, across every repair
        # generation: a capability that keeps breaking cannot spend past what the founder signed.
        generations = {e.payload["deficit_id"] for e in self.journal.replay("deficit.opened")
                       if e.payload["mission_id"] == mission.mission_id and e.payload["function"] == function}
        # Spend: every reported bill (a candidate or none) and every build that started and never settled.
        spent = self._build_spend(generations | {deficit_id})
        # A paid candidate an outage left unjudged is judged first and never paid for again; judging costs
        # nothing, so it is judged even when its own bill used up the budget.
        pending = self._unjudged_builds(deficit_id)
        # A call that finished off the turn (greg.background.OffTurnBuilds) is already reserved and paid for: like an
        # unjudged candidate, it is taken even when its own reservation used up the budget.
        ready = self.off_turn is not None and self.off_turn.ready(deficit_id)
        # Every input that ever broke an implementation of this function binds this candidate (S17.A1). A repair
        # recorded before the corpus existed still replays its live file, read now, as before.
        corpus = self.failure_corpus(function)
        used = max([e.payload.get("attempt") or 0 for kind in ("genesis.built", "genesis.unbuilt", "genesis.build_failed")
                    for e in self.journal.replay(kind) if e.payload["deficit_id"] == deficit_id], default=0)
        # Before checking remaining budget or paying a builder: try this function's earlier rejected builds on this
        # mission's own contract (reuse costs $0.00, so it still runs when build_budget_usd == 0).
        reused, taught = None, []
        needs = {e.payload["deficit_id"] for e in self.journal.replay("deficit.opened")
                 if e.payload["function"] == function}
        already_registered = {(e.payload["manifest"].get("provenance") or {}).get("source_sha256")
                              for e in self.journal.replay("capability.registered")}
        already_rejected = {(e.payload["deficit_id"], e.payload["capability_id"])
                            for e in self.journal.replay("genesis.verified") if not e.payload["passed"]}
        has_earlier = any(
            e.payload.get("deficit_id") in needs
            and e.payload.get("source_sha256") not in already_registered
            and (e.payload.get("deficit_id"), f"built:{e.payload.get('source_sha256')}") in already_rejected
            for e in self.journal.replay("genesis.built")
        )
        if not pending and not ready and used < 2 and has_earlier:
            self.store.mkdir(parents=True, exist_ok=True)
            try:
                builders.isolation_ready()          # an outage defers here, before judging earlier builds
                reused, taught = self._earlier_builds(function, deficit_id, contract, corpus)
            except CapabilityError as exc:
                self._route(deficit_id, "builder", f"earlier builds not judged: host outage ({str(exc)[:160]})", None)
                raise
        if reused is not None:
            pending = [(reused, 0)]                # no attempt and no spend: nobody is asked for anything
        if not pending and not ready and (contract["build_budget_usd"] <= 0
                                          or round(contract["build_budget_usd"] - spent, 6) <= 0):
            self._route(deficit_id, "builder", "no founder-signed build budget remains", None)
            self._route(deficit_id, "founder", "escalated", None)
            return None
        # The build budget is carved from the light cone, which actions spend too: a build never takes more
        # than the cone has left (MissionBook books every build on it). What is left excludes every open
        # reservation too: an uncertain dispatch at its worst case and a build the body died inside.
        cone_left = mission.cone.budget_usd - getattr(mission, "committed_usd", getattr(mission, "spent_usd", 0.0))
        spent_at_entry = spent
        if not pending and not ready and cone_left <= 0:
            self._route(deficit_id, "builder", "the mission's light cone has no budget left for a build", None)
            self._route(deficit_id, "founder", "escalated", None)
            return None
        request = {"function": function, "description": contract["description"],
                   "returns": contract.get("returns", "a JSON value"), "examples": contract["examples"]}
        # Repair: the builder learns that and how the predecessor failed, never the live input itself.
        feedback = ([f"a previously verified implementation failed in service ({repair['failure'][:160]}); "
                     "it must handle arbitrary real input without raising"] if repair else None)
        replay = None if repair and any(v["capability_id"] == repair.get("capability_id") and "text" in v
                                        for v in corpus) else self._replay_text(repair)
        self.store.mkdir(parents=True, exist_ok=True)
        if not pending and not ready:
            try:
                builders.isolation_ready()          # an outage defers here, before any paid attempt
            except CapabilityError as exc:
                self._route(deficit_id, "builder", f"not attempted: host outage ({str(exc)[:200]})", None)
                raise
        feedback = (feedback or []) + taught or None
        slots = [a for _, a in pending] + list(range(used + 1, 3))   # never more than two attempts per deficit
        for attempt in slots:
            again = bool(pending)
            if again:
                built, attempt = pending.pop(0)
                source = built["source"]
                digest = hashlib.sha256(source.encode()).hexdigest()
            else:
                # A call that ran off the Body's turn (greg.background.OffTurnBuilds) and has finished is taken
                # first: it is this deficit's build in flight, already reserved, so no new build starts.
                done = self.off_turn.take(deficit_id) if self.off_turn is not None else None
                if done is not None:
                    build, attempt = done["build"], done["attempt"]
                    self._replay_route_effects(done)
                    # spent counted the unsettled reservation; the record below settles it at the reported cost
                    spent -= next((e.payload["reserved_usd"] for e in self.journal.replay("genesis.build_started")
                                   if e.payload["deficit_id"] == deficit_id and e.payload["build"] == build), 0.0)
                else:
                    remaining = round(min(contract["build_budget_usd"] - spent,
                                          cone_left - (spent - spent_at_entry)), 6)
                    if remaining <= 0:   # re-checked per attempt: every attempt is spend
                        self._route(deficit_id, "builder", "no founder-signed build budget remains", None)
                        break
                    ceiling = min(self.builder_cap, remaining) if self.builder_cap is not None else None
                    # Each builder call is its own fact, numbered per deficit, so a call made again after a restart is
                    # charged again and never collides with the call before it. Its start is recorded first, with
                    # the most it may spend: a call interrupted inside the builder never reports its cost, and
                    # _build_spend charges it at that ceiling instead of at zero (acceptance H.G7).
                    build = 1 + sum(1 for e in self.journal.replay("genesis.build_started")
                                    if e.payload["deficit_id"] == deficit_id)
                    self.journal.record("genesis.build_started", {
                        "deficit_id": deficit_id, "build": build, "attempt": attempt,
                        "builder": getattr(self.builder, "identity", type(self.builder).__name__),
                        "reserved_usd": ceiling if ceiling is not None else remaining,
                        "reserved_as": "the builder's per-call ceiling" if self.builder_cap is not None
                                       else "what remains of the signed build budget (the builder declares no "
                                            "ceiling)"},
                        key=[deficit_id, "build_started", build])
                    if self.off_turn is not None:
                        # Off the turn, missions build at once: each call gets its own copy of the builder carrying
                        # its own mission's ceiling, so one mission never runs under another's signed limit.
                        call_builder, effects = self._off_turn_builder(ceiling)
                        self.off_turn.start(mission_id=mission.mission_id, function=function, deficit_id=deficit_id,
                                            build=build, attempt=attempt, effects=effects,
                                            call=lambda b=call_builder: b.build(request, feedback))
                        raise BuildHandedOff(mission.mission_id, function, deficit_id, build)
                    if ceiling is not None:   # per attempt: this function's remaining signed budget
                        self.builder.max_budget_usd = ceiling
                try:
                    if done is None:
                        built = self.builder.build(request, feedback)
                    elif "error" in done:
                        raise done["error"]
                    else:
                        built = done["value"]
                except Exception as exc:  # the builder is untrusted; its failure is evidence
                    why = f"attempt {attempt} failed: {type(exc).__name__}: {exc}"[:300]
                    cost = getattr(exc, "cost_usd", None)
                    # The bill is recorded first and settles the call itself (genesis.unbuilt carries its build):
                    # recorded after genesis.build_failed, a kill between the two released the reservation at $0
                    # and the restarted body paid for another call (merge review of e410977, acceptance H.G7).
                    if cost:   # billed although no candidate came back (e.g. a withheld substituted answer)
                        self.journal.record("genesis.unbuilt", {"deficit_id": deficit_id, "build": build,
                                                                "attempt": attempt, "cost_usd": cost, "why": why,
                                                                "at": iso(now)})
                    self.journal.record("genesis.build_failed", {"deficit_id": deficit_id, "build": build,
                                                                 "attempt": attempt,
                                                                 "error": f"{type(exc).__name__}: {exc}"[:300]},
                                        key=[deficit_id, "build_failed", build])
                    self._route(deficit_id, "builder", why, None)
                    break
                spent += float(built.get("cost_usd") or 0.0)
                source = built["source"]
                digest = hashlib.sha256(source.encode()).hexdigest()
                self.journal.record("genesis.built", {
                    "deficit_id": deficit_id, "build": build, "attempt": attempt, "builder": built["builder"],
                    "prompt_sha256": built.get("prompt_sha256"), "source_sha256": digest,
                    "cost_usd": built.get("cost_usd"), "sees": "description, signature, public examples only",
                    "served_model": built.get("served_model"), "routes_tried": built.get("routes_tried"),
                    **({"model_digest": built["model_digest"]} if built.get("model_digest") else {}),
                    # the model identity evidence: what was asked for and whether another model answered
                    **{k: built[k] for k in ("requested_model", "substituted") if built.get(k) is not None}},
                    key=[deficit_id, "built", build])
            problems = builders.screen(source)
            path = self.objects.path("sha256:" + digest)
            if not problems:
                try:
                    self.objects.put(source.encode())
                except CapabilityError:
                    # Preserve the corrupt previous bytes as negative evidence,
                    # then restore only this candidate's independently screened bytes.
                    info = path.lstat()
                    if stat.S_ISLNK(info.st_mode):
                        actual = hashlib.sha256(os.readlink(path).encode()).hexdigest()
                    elif stat.S_ISREG(info.st_mode):
                        actual = hashlib.sha256(path.read_bytes()).hexdigest()
                    else:
                        raise CapabilityError("built-source path is not a regular file or symlink")
                    path.rename(path.with_name(f"{path.name}.unverified-{actual[:16]}"))
                    self.objects.put(source.encode())
            try:
                public_ok, public = (False, {}) if problems else builders.verify(path, contract["examples"])
                passed, report = (False, {"screen": problems}) if problems else builders.verify(
                    path, contract["examples"] + contract["held_out"])
            except CapabilityError as exc:      # a host outage: no verdict; the paid candidate is judged later
                self._route(deficit_id, "builder", f"attempt {attempt} not judged: host outage ({str(exc)[:160]})",
                            None)
                raise
            report = {"screen": problems, "public": public, "cases": report.get("cases"),
                      "failed_cases": len(report.get("failures", [])), "isolation": report.get("isolation"),
                      **({"reused_from": built["reused_from"]} if built.get("reused_from") else {})}
            if passed and replay is not None:  # must not repeat the predecessor's failure on the live input
                try:
                    replayed = builders.execute(path, [replay])[0]
                except subprocess.TimeoutExpired as exc:
                    builders.isolation_ready()       # raises (no verdict) only when the host cannot run either
                    replayed = {"ok": False, "error": f"did not finish within {exc.timeout}s on the live input "
                                                      "while the host was healthy"}
                except CapabilityError as exc:
                    if exc.failure_class == "transient":
                        raise
                    replayed = {"ok": False, "error": str(exc)[:200]}
                report["service_replay"] = {"passed": bool(replayed.get("ok")),
                                            "error": None if replayed.get("ok") else str(replayed.get("error"))[:200]}
                passed = passed and bool(replayed.get("ok"))
            if passed and corpus:
                corpus_failures = self._run_corpus_built(path, corpus)
                report["failure_corpus"] = self._corpus_report(corpus, corpus_failures)
                if repair and replay is None:
                    mine = [v for v in corpus if v["capability_id"] == repair.get("capability_id") and "text" in v]
                    if mine:
                        broke = [f for f in corpus_failures if f["input"] in {v["input"] for v in mine}]
                        report["service_replay"] = {"passed": not broke,
                                                    "error": broke[0]["error"] if broke else None}
                passed = passed and not corpus_failures
            if repair and "service_replay" not in report:
                report["service_replay"] = {"passed": None, "error": "live input not replayable inside read roots"}
            self.journal.record("genesis.verified", {"deficit_id": deficit_id, "capability_id": f"built:{digest}",
                                                     "passed": passed, "report": report,
                                                     "verifier": "founder-frozen held-out oracle; separate no-network "
                                                                 "interpreter; candidate never saw held-out vectors"},
                                key=[deficit_id, digest])
            if passed:
                manifest = self._built_manifest(function, contract, built, digest, deficit_id, report)
                if self.registry.state.get(manifest.capability_id) == "DETACHED":
                    self._route(deficit_id, "builder", "founder-detached; explicit attach required",
                                manifest.capability_id)
                    feedback = ["this identical implementation was detached by the founder; produce a different "
                                "implementation or escalate for explicit reattachment"]
                    continue
                origin = {"kind": "built", "function": function, "source_sha256": digest,
                          "contract": {"output_field": contract["output_field"]}}
                self.registry.register(manifest, builders.built_adapter(origin["contract"], path, digest),
                                       state="VERIFIED")
                self.journal.record("capability.registered", {"manifest": manifest.to_dict(), "state": "VERIFIED",
                                                              "deficit_id": deficit_id, "origin": origin},
                                    key=[manifest.capability_id, manifest.digest()])
                self._route(deficit_id, "builder", "built and verified" if not built.get("reused_from") else
                            "an earlier rejected build passes this mission's contract; no builder was paid",
                            manifest.capability_id)
                return self._attach(mission, manifest, deficit_id, now, offered)
            if (report.get("service_replay", {}).get("passed") is False
                    or (report.get("failure_corpus") or {}).get("failures")) \
                    and not problems and not public.get("failures"):
                kept = (report.get("failure_corpus") or {}).get("failures") or []
                error = (report.get("service_replay") or {}).get("error") or (kept[0]["error"] if kept else None)
                # the builder learns the error, never the input itself
                feedback = [f"your candidate passes the examples but raised on real input ({error}); handle "
                            "arbitrary text without raising"]
                self._route(deficit_id, "builder",
                            f"attempt {attempt} failed the service replay" if not kept else
                            f"attempt {attempt} failed {len(kept)} kept failure input(s) of this function", None)
                continue
            feedback = self._public_lessons(contract, problems, public)
            self._route(deficit_id, "builder", f"attempt {attempt} failed verification", None)
        self._route(deficit_id, "founder", "escalated", None)
        return None

    def settle_served_builds(self, mission_id: str, now) -> None:
        """Calls that finished off the turn for needs something else served meanwhile (another mission's build was
        attached first): record what each cost, so its reservation settles at the reported bill instead of staying
        charged at its ceiling. Such a candidate is not retained and never judged or attached: the need is served.
        A finished call whose need is still open is left for ``_builder_route`` to take. Called on the turn."""
        if self.off_turn is None:
            return
        opened = {e.payload["deficit_id"]: e.payload["function"] for e in self.journal.replay("deficit.opened")
                  if e.payload["mission_id"] == mission_id}
        for deficit_id in self.off_turn.ready_for(mission_id):
            found = self.find_attached(opened[deficit_id]) if deficit_id in opened else None
            if found is not None:
                self._settle_unused_build(deficit_id, opened[deficit_id], found.capability_id, now)

    def _off_turn_builder(self, ceiling):
        """A builder for one call off the Body's turn: its own copy, its own mission's ceiling, and no shared state.

        A builder that reaches models through a router (``ModelBuilder``) gets its own copy of the router too: the
        shared one keeps route health and the latest call's spend (``last``), and its ``record`` callback writes
        ``model.route`` to the journal (greg.model_keys.attach) and benches a refused key. Off the turn the copy only
        collects those events; the mission's next step, on the turn, replays them into the shared router
        (``_replay_route_effects``), so the journal is written and the route benched exactly as an inline call would,
        and one mission's error never reads another mission's spend."""
        call_builder = copy.copy(self.builder)
        if ceiling is not None:
            call_builder.max_budget_usd = ceiling
        effects: list = []
        router = getattr(self.builder, "router", None)
        if router is not None:
            private = copy.copy(router)
            for name in ("health", "routes"):
                if hasattr(router, name):
                    setattr(private, name, copy.deepcopy(getattr(router, name)) if name == "health"
                            else list(getattr(router, name)))
            if hasattr(router, "last"):
                private.last = None
            private.record = effects.append
            call_builder.router = private
        return call_builder, effects

    def _replay_route_effects(self, done: dict) -> None:
        """On the turn: what an off-turn call's router noted, applied to the shared router as the inline call did."""
        router = getattr(self.builder, "router", None)
        for event in done.get("effects") or ():
            if router is None:
                break
            if hasattr(router, "observe"):
                router.observe(event)
            if getattr(router, "record", None) is not None:
                router.record(event)

    def _settle_unused_build(self, deficit_id: str, function: str, served_by: str, now) -> None:
        done = self.off_turn.take(deficit_id)
        if done is None:
            return
        build, attempt = done["build"], done["attempt"]
        self._replay_route_effects(done)
        why = f"call {build} finished after {served_by} came to serve {function}; its candidate is not used"
        if "error" in done:
            exc = done["error"]
            # The bill first, as on the turn: it settles the call itself, so a kill before genesis.build_failed keeps
            # the call's spend booked (SETTLES_BUILD) instead of releasing its reservation at $0.
            if getattr(exc, "cost_usd", None):
                self.journal.record("genesis.unbuilt", {"deficit_id": deficit_id, "build": build, "attempt": attempt,
                                                        "cost_usd": exc.cost_usd, "why": why, "at": iso(now)})
            self.journal.record("genesis.build_failed", {"deficit_id": deficit_id, "build": build, "attempt": attempt,
                                                         "error": f"{type(exc).__name__}: {exc}"[:300]},
                                key=[deficit_id, "build_failed", build])
        else:
            built = done["value"]
            self.journal.record("genesis.built", {
                "deficit_id": deficit_id, "build": build, "attempt": attempt, "builder": built.get("builder"),
                "prompt_sha256": built.get("prompt_sha256"),
                "source_sha256": hashlib.sha256(str(built.get("source", "")).encode()).hexdigest(),
                "cost_usd": built.get("cost_usd"), "unused": why}, key=[deficit_id, "built", build])
        self._route(deficit_id, "builder", why, served_by)

    def _unjudged_builds(self, deficit_id: str) -> list[tuple[dict, int]]:
        """Paid candidates of this deficit that an outage left without a verdict, with their retained source."""
        judged = {e.payload["capability_id"] for e in self.journal.replay("genesis.verified")
                  if e.payload["deficit_id"] == deficit_id}
        out = []
        for event in self.journal.replay("genesis.built"):
            p = event.payload
            if p["deficit_id"] != deficit_id or f"built:{p['source_sha256']}" in judged:
                continue
            try:
                data = self.objects.read("sha256:" + p["source_sha256"])     # digest-checked, no symlinks
            except CapabilityError:
                continue                       # unretained or changed: never judged from other bytes
            out.append(({**p, "source": data.decode("utf-8", errors="replace")}, p["attempt"]))
        return out

    @staticmethod
    def _public_lessons(contract: dict, problems: list[str], public: dict) -> list[str]:
        """What a builder may be told of a failed candidate: the screen, and this contract's public examples."""
        return problems or [f"input {json.dumps(contract['examples'][f['case']]['input_text'])[:200]} expected "
                            f"{json.dumps(contract['examples'][f['case']]['expected'])} but got "
                            f"{f.get('got', f.get('error'))}" for f in public.get("failures", [])
                            if isinstance(f.get("case"), int)] or ["fails hidden acceptance cases; "
                                                                  "re-read the description precisely"]

    def _earlier_builds(self, function: str, deficit_id: str, contract: dict,
                        corpus: list[dict]) -> tuple[dict | None, list[str]]:
        """This function's retained rejected builds, run on this mission's contract: (one that passes, lessons).

        A rejection was a verdict under the contract of its day. The newest ``EARLIER_BUILDS`` are run again, for no
        spend, on this contract: one that passes everything, the kept failure inputs included, is judged and attached
        like any other candidate. Otherwise the lessons say how they fail this mission's public examples. Another
        mission's examples, its hidden cases and the kept inputs themselves are never repeated to a builder.

        A build this body registered is left out: it is offered, detached or quarantined under rules of its own. So
        is one rejected under this very deficit, except for its lessons: that verdict stands."""
        needs = {e.payload["deficit_id"] for e in self.journal.replay("deficit.opened")
                 if e.payload["function"] == function}
        registered = {(e.payload["manifest"].get("provenance") or {}).get("source_sha256")
                      for e in self.journal.replay("capability.registered")}
        rejected = {(e.payload["deficit_id"], e.payload["capability_id"]): e.payload["report"]
                    for e in self.journal.replay("genesis.verified") if not e.payload["passed"]}
        lessons, seen = [], set()
        for event in reversed(list(self.journal.replay("genesis.built"))):
            p = event.payload
            digest = p["source_sha256"]
            if (p["deficit_id"] not in needs or digest in seen or digest in registered
                    or (p["deficit_id"], f"built:{digest}") not in rejected):
                continue
            if len(seen) == EARLIER_BUILDS:
                break
            seen.add(digest)
            try:
                source = self.objects.read("sha256:" + digest).decode("utf-8", errors="replace")
            except CapabilityError:
                # A screened-out source is never stored and a changed one is never run: the recorded screen remains.
                lessons += [x for x in rejected[p["deficit_id"], f"built:{digest}"].get("screen") or []
                            if x not in lessons]
                continue
            path = self.objects.path("sha256:" + digest)
            problems = builders.screen(source)
            public_ok, public = (False, {}) if problems else builders.verify(path, contract["examples"])
            found = None
            if public_ok and builders.verify(path, contract["examples"] + contract["held_out"])[0]:
                broke = self._run_corpus_built(path, corpus)
                if not broke and (deficit_id, f"built:{digest}") not in rejected:
                    return {**p, "source": source, "cost_usd": 0.0, "reused_from": p["deficit_id"]}, []
                found = [REAL_INPUT.format(broke[0]["error"])] if broke else []
            found = self._public_lessons(contract, problems, public) if found is None else found
            lessons += [x for x in found if x not in lessons]
        return None, lessons[:EARLIER_LESSONS]

    def _build_spend(self, deficits: set) -> float:
        """What builds charged against the signed build budget of these deficits: each reported cost, and each
        build that started and never settled (the body died inside the builder's call) at its reserved ceiling. A
        billed failure (genesis.unbuilt) settles its call with its bill, before its genesis.build_failed."""
        settled = {(e.payload["deficit_id"], e.payload.get("build"))
                   for kind in SETTLES_BUILD for e in self.journal.replay(kind)}
        # Reported: every billed call, a candidate (genesis.built) or none (genesis.unbuilt: billed and failed).
        reported = sum(e.payload.get("cost_usd") or 0.0 for kind in ("genesis.built", "genesis.unbuilt")
                       for e in self.journal.replay(kind) if e.payload["deficit_id"] in deficits)
        return reported + sum(e.payload["reserved_usd"] for e in self.journal.replay("genesis.build_started")
                              if e.payload["deficit_id"] in deficits
                              and (e.payload["deficit_id"], e.payload["build"]) not in settled)

    def _built_manifest(self, function, contract, built, digest, deficit_id, report) -> CapabilityManifest:
        return CapabilityManifest(
            capability_id=f"built.{function}.{digest[:12]}", version="1.0.0", provider=f"built:{built['builder']}",
            function=function, description=contract["description"][:300], route="internal",
            consequence_class="read_only", inputs={"path": "str"},
            outputs={contract["output_field"]: contract.get("returns", "value"), "path": "str"},
            target_prefix="fs:", filesystem="read-scoped", retry_safe=True, tests=(f"founder-oracle:{deficit_id}",),
            strengthens=("capability_formation", "proof"),
            provenance={"source_sha256": digest, "builder": built["builder"], "prompt_sha256": built.get("prompt_sha256"),
                        **({"model_digest": built["model_digest"]} if built.get("model_digest") else {}),
                        "deficit_id": deficit_id, "oracle": "founder-signed held-out vectors",
                        "verification": report, "cost_usd": built.get("cost_usd"),
                        "license": "generated for this body by the named builder",
                        "runtime": "isolated interpreter per call; never in the body process"})

    def _manifest_for(self, function, candidate: Candidate, binary: str, deficit_id: str,
                      spec: dict | None = None) -> CapabilityManifest:
        # the probe is a run like any other: under the output and memory ceilings, its timeout typed transient
        with tempfile.TemporaryDirectory(prefix="greg-version-") as probe:
            try:
                _, out, err = _run_bounded([binary, "--version"], Path(probe), candidate.binary_name)
                version_text = [line[:VERSION_LINE] for line in
                                ((out.decode("utf-8", errors="replace") or err).splitlines()[:1])]
            except CapabilityError as exc:
                if exc.failure_class == "transient":
                    raise                                   # the host, not the binary: no verdict either way
                version_text = [f"unknown ({str(exc)[:VERSION_LINE]})"]   # identity is the hash, not this line
        manifest = CapabilityManifest(
            capability_id=f"acquired.{function}.{candidate.binary_name}", version="1.0.0",
            provider="installed:" + binary, function=function, description=(spec or CATALOG[function])["description"],
            route="cli", consequence_class="read_only", inputs={"path": "str"},
            outputs={(spec or CATALOG[function])["output_field"]: "value"}, target_prefix="fs:",
            filesystem="read-scoped", binaries=(binary,), retry_safe=True,
            tests=(f"founder-signed contract:{function}" if spec else f"frozen-oracle:{function}",),
            strengthens=("capability_formation", "proof"),
            provenance={"binary": binary, "binary_sha256": hashlib.sha256(Path(binary).read_bytes()).hexdigest(),
                        "version": version_text[0] if version_text else "unknown", "deficit_id": deficit_id,
                        **_binary_license(binary), "companions": _companions(candidate),
                        "builder": "none: existing installed software acquired by search",
                        **({"discovered_by": "behaviour against the founder-signed contract",
                            "argv": list(candidate.argv), "parse": candidate.parse} if spec else {})})
        # what this binary's terms permit for the use GREG actually makes of it, bound to the assessed facts
        manifest.provenance["use_qualification"] = licensing.capability_qualification(manifest)
        return manifest

    def _verify(self, function, candidate: Candidate, binary: str, seed, manifest, vectors=None,
                spec=None) -> tuple[bool, dict]:
        spec = spec or CATALOG[function]
        vectors = vectors if vectors is not None else spec["oracle"](seed)
        failures = []
        with tempfile.TemporaryDirectory(prefix="greg-genesis-") as tmp:
            tmp = Path(tmp)
            ctx = InvocationContext(workspace=tmp, read_roots=(tmp,), secrets=None, manifest=manifest)
            adapter = catalog_adapter(function, candidate, binary, spec=spec)
            for case in vectors:
                path = tmp / case["name"]
                path.write_bytes(case["data"])
                try:
                    output = adapter({"path": str(path)}, ctx)
                    got = output[spec["output_field"]]
                except subprocess.TimeoutExpired:   # the host, not the binary: no verdict either way
                    raise CapabilityError(f"verifying {candidate.binary_name} timed out",
                                          failure_class="transient") from None
                except Exception as exc:  # candidate failure is evidence, not a crash
                    if isinstance(exc, CapabilityError) and exc.failure_class == "transient":
                        raise
                    failures.append({"case": case["name"], "error": type(exc).__name__})
                    continue
                if got != case["expected"]:
                    failures.append({"case": case["name"], "got": str(got)[:80], "expected": str(case["expected"])[:80]})
                elif case.get("complete") is False and output.get("complete") is not False:
                    # a reader must say when it could not read everything (a page with no text layer, or an
                    # image); reporting less than it read only costs it proofs of absence, so that is allowed
                    failures.append({"case": case["name"], "complete": output.get("complete"),
                                     "expected_complete": case["complete"]})
            # Every input that broke an earlier implementation of this function must now run cleanly (S17.A1).
            # It has no expected answer, only the failure it once caused; raising on it again fails the candidate.
            corpus = self.failure_corpus(function)
            corpus_failures = []
            for index, vector in enumerate(v for v in corpus if "data" in v):
                path = tmp / f"failure-vector-{index}"
                path.write_bytes(vector["data"])
                try:
                    adapter({"path": str(path)}, ctx)
                except subprocess.TimeoutExpired:
                    raise CapabilityError(f"verifying {candidate.binary_name} timed out",
                                          failure_class="transient") from None
                except Exception as exc:  # the kept failure again: evidence, not a crash
                    if isinstance(exc, CapabilityError) and exc.failure_class == "transient":
                        raise
                    corpus_failures.append({"input": vector["input"], "broke": vector["capability_id"],
                                            "error": type(exc).__name__})
        extra = {"failure_corpus": self._corpus_report(corpus, corpus_failures)} if corpus else {}
        failures = failures + [{"case": "failure-vector:" + f["input"][7:19], "error": f["error"]}
                               for f in corpus_failures]
        return (not failures, {"cases": len(vectors), "failures": failures, "isolation": "no-network subprocess",
                               **extra,
                               "platform": sys.platform, "ceilings": ceilings(),
                               "companions": sorted((manifest.provenance.get("companions") or {}))})

    def _await_attach(self, deficit_id: str, capability_id: str, why: str) -> None:
        """One await per (deficit, capability): deficits are per (mission, function), so a second goal bound to the
        same mission, or the mission's own resolve after a goal's, meets the await already recorded, whatever its
        reason. The first reason stands; the capability still waits for one signed attach."""
        key = [deficit_id, "await", capability_id]
        if self.journal.retained("deficit.awaiting_attach", key) is None:
            self.journal.record("deficit.awaiting_attach", {"deficit_id": deficit_id, "capability_id": capability_id,
                                                            "why": why}, key=key)

    def _attach(self, mission, manifest: CapabilityManifest, deficit_id: str, now, offered: list | None = None):
        # Founder-signed pre-authorization only: read-only, and inside the cone. A capability formed for cognition
        # (directive section 24) is attached only by the founder's own command, never under a mission scope.
        # ``offered`` collects what a cognition search pass found for the founder. Never for a goal's request.
        if self._form_only:
            self._await_attach(deficit_id, manifest.capability_id,
                               f"formed because goal {self._form_only[:23]} requires {manifest.function}; attaching "
                               "is your signed CAPABILITY_ATTACH")
            if offered is not None:
                offered.append(manifest.capability_id)
            return None
        cognition = manifest.function.startswith("cognition.")
        # a package is legally qualified apart from technically: its license must permit attach without the founder
        licensed, license_why = licensing.attach_check(manifest)
        allowed = (not cognition and licensed
                   and mission.spec.get("auto_attach", {}).get("max_consequence_class") == "read_only"
                   and manifest.consequence_class == "read_only"
                   and mission.cone._capability_inside(manifest.capability_id))
        if not allowed:
            why = ("a capability formed for cognition is attached only by the founder's own command" if cognition
                   else f"its license needs your decision before any attach: {license_why}" if not licensed
                   else "mission scope does not pre-authorize this attach")
            self._await_attach(deficit_id, manifest.capability_id, why)
            if offered is not None:
                offered.append(manifest.capability_id)
            return None
        self.registry.set_state(manifest.capability_id, "ATTACHED")
        self.journal.record("capability.state", {"capability_id": manifest.capability_id, "state": "ATTACHED",
                                                 "by": AUTO_ATTACH,
                                                 "mission_id": mission.mission_id, "deficit_id": deficit_id},
                            key=[manifest.capability_id, "attached", mission.mission_id, deficit_id])
        self.journal.record("deficit.resolved", {"deficit_id": deficit_id, "capability_id": manifest.capability_id,
                                                 "mission_id": mission.mission_id, "resume": "original mission",
                                                 "at": iso(now)}, key=[deficit_id, "resolved"])
        return manifest


# ------------------------------------------------------------------ Wave 3: L4 stress escalation, DGM & synthesis gate
import math as _math  # noqa: E402
from dataclasses import dataclass as _dataclass  # noqa: E402
from datetime import datetime as _datetime, timezone as _timezone  # noqa: E402


@_dataclass(frozen=True)
class CapabilityDeficit:
    """Typed bottom-up stress-escalation record emitted when local residuals exceed ``tau_stress``."""

    deficit_id: str
    source_cell: str
    mission_id: str
    function: str
    cumulative_residual: float
    tau_stress: float
    failure_signature: str = ""
    parent_ids: tuple[str, ...] = ()
    evidence_tier: str = "LOCAL_TESTED"
    authority_ceiling: str = "NONE"
    authority_created: bool = False

    def __post_init__(self) -> None:
        if self.authority_ceiling != "NONE":
            raise ValueError("CapabilityDeficit authority_ceiling must remain 'NONE'")
        if self.authority_created is not False:
            raise ValueError("CapabilityDeficit never creates authority")

    def to_dict(self) -> dict:
        return {
            "deficit_id": self.deficit_id,
            "source_cell": self.source_cell,
            "mission_id": self.mission_id,
            "function": self.function,
            "cumulative_residual": self.cumulative_residual,
            "tau_stress": self.tau_stress,
            "failure_signature": self.failure_signature,
            "parent_ids": list(self.parent_ids),
            "evidence_tier": self.evidence_tier,
            "authority_ceiling": "NONE",
            "authority_created": False,
        }


def escalate_stress_to_deficit(
    *,
    source_cell: str,
    mission_id: str,
    function: str,
    residuals: list[float] | tuple[float, ...],
    tau_stress: float,
    failure_signature: str = "",
    parent_ids: tuple[str, ...] | list[str] = (),
) -> CapabilityDeficit | None:
    """Propagate local prediction residuals upward only when cumulative residual exceeds ``tau_stress``."""
    if not isinstance(source_cell, str) or not source_cell.strip():
        raise ValueError("source_cell must be a non-empty string")
    if not isinstance(mission_id, str) or not mission_id.strip():
        raise ValueError("mission_id must be a non-empty string")
    if not isinstance(function, str) or not function.strip():
        raise ValueError("function must be a non-empty string")
    if isinstance(tau_stress, bool) or not isinstance(tau_stress, (int, float)) or not _math.isfinite(tau_stress) or tau_stress <= 0:
        raise ValueError("tau_stress must be finite and > 0")
    total = 0.0
    for r in residuals:
        if isinstance(r, bool) or not isinstance(r, (int, float)) or not _math.isfinite(r) or r < 0:
            raise ValueError("residuals must contain finite nonnegative numbers")
        total += float(r)
    if total <= float(tau_stress):
        return None
    digest_material = json.dumps(
        {
            "source_cell": source_cell,
            "mission_id": mission_id,
            "function": function,
            "cumulative_residual": round(total, 12),
            "tau_stress": float(tau_stress),
            "failure_signature": failure_signature,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    deficit_id = "deficit:" + hashlib.sha256(digest_material).hexdigest()[:16]
    return CapabilityDeficit(
        deficit_id=deficit_id,
        source_cell=source_cell,
        mission_id=mission_id,
        function=function,
        cumulative_residual=total,
        tau_stress=float(tau_stress),
        failure_signature=failure_signature,
        parent_ids=tuple(str(p) for p in parent_ids),
    )


def dgm_novelty_score(perf: float, num_children: int) -> float:
    """Darwin-Godel-Machine novelty stepping-stone score: ``sigmoid(perf) / (1 + num_children)``."""
    if isinstance(perf, bool) or not isinstance(perf, (int, float)) or not _math.isfinite(perf):
        raise ValueError("perf must be a finite number")
    if isinstance(num_children, bool) or not isinstance(num_children, int) or num_children < 0:
        raise ValueError("num_children must be a nonnegative integer")
    x = float(perf)
    if x >= 0.0:
        sig = 1.0 / (1.0 + _math.exp(-x))
    else:
        ex = _math.exp(x)
        sig = ex / (1.0 + ex)
    return sig / (1.0 + num_children)


def build_dgm_stepping_stone(
    *,
    entry_id: str,
    title: str,
    source_sha256: str,
    perf: float,
    num_children: int,
    parent_ids: tuple[str, ...] | list[str] = (),
    recombination_tags: tuple[str, ...] | list[str] = (),
    repo: str = "uniimente-kernel",
    disposition: str = "CANARY_LOCAL_TESTED",
    evidence_tier: str = "LOCAL_TESTED",
    attach_stage: str = "CANARY",
    archived_utc: str | None = None,
) -> dict:
    """Build a ``MECHANISM_ALCHEMY_CATALOG.json``-compatible stepping-stone dict without mutating disk."""
    if not isinstance(entry_id, str) or not entry_id.strip():
        raise ValueError("entry_id must be a non-empty string")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("title must be a non-empty string")
    score = dgm_novelty_score(perf, num_children)
    ts = archived_utc or _datetime.now(_timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "id": entry_id,
        "title": title,
        "repo": repo,
        "commit_sha": source_sha256,
        "source_sha256": source_sha256,
        "pr_number": None,
        "archive_tag": f"dgm-canary/{entry_id}",
        "archived_utc": ts,
        "carried_by": "greg.genesis.evaluate_l4_synthesis_gate",
        "disposition": disposition,
        "recombination_tags": list(recombination_tags),
        "parent_ids": list(parent_ids),
        "perf": float(perf),
        "num_children": num_children,
        "dgm_novelty_score": score,
        "evidence_tier": evidence_tier,
        "attach_stage": attach_stage,
        "authority_ceiling": "NONE",
        "authority_created": False,
    }


def append_dgm_stepping_stone(catalog_path: Path, entry: dict) -> dict:
    """Zero-deletion append of one DGM stepping stone to an explicitly specified catalog JSON file."""
    path = Path(catalog_path)
    if path.exists():
        doc = json.loads(path.read_text(encoding="utf-8"))
    else:
        doc = {
            "schema_version": "mechanism-alchemy-catalog/1",
            "policy": "zero-deletion",
            "updated_utc": entry.get("archived_utc"),
            "entries": [],
        }
    entries = list(doc.get("entries", []))
    if any(e.get("id") == entry.get("id") for e in entries if isinstance(e, dict)):
        raise ValueError(f"zero-deletion catalog refuses overwriting existing id {entry.get('id')!r}")
    entries.append(dict(entry))
    doc["entries"] = entries
    doc["updated_utc"] = entry.get("archived_utc")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return dict(entry)


_L4_MAX_SEQ_LEN = 100_000
_L4_MAX_EXP = 1000
_L4_MAX_SHIFT = 1024
_L4_MAX_INT_BITS = 16_384
_L4_MAX_FACTORIAL = 1000
_L4_MAX_RE_PATTERN = 128
_L4_MAX_RE_TEXT = 10_000
_L4_MAX_RE_REPL = 64


def _l4_bounded_iter(iterable, limit: int = _L4_MAX_SEQ_LEN):
    count = 0
    for item in iterable:
        count += 1
        if count > limit:
            raise ValueError("iteration bound exceeded")
        yield item


def _l4_bounded_list(iterable, limit: int = _L4_MAX_SEQ_LEN) -> list:
    out: list = []
    for item in iterable:
        if len(out) >= limit:
            raise ValueError("iteration bound exceeded")
        out.append(item)
    return out


def _l4_safe_pow(base, exp, mod=None):
    if mod is None:
        if isinstance(exp, (int, float)) and (not _math.isfinite(exp) or abs(exp) > _L4_MAX_EXP):
            raise ValueError("exponent bound exceeded")
        if isinstance(base, int) and isinstance(exp, int) and exp > 0:
            if base.bit_length() * exp > _L4_MAX_INT_BITS:
                raise ValueError("integer magnitude bound exceeded")
        return pow(base, exp)
    if not isinstance(base, int) or not isinstance(exp, int) or not isinstance(mod, int) or mod == 0:
        raise ValueError("modular pow requires non-zero integer mod")
    if base.bit_length() > 4096 or exp.bit_length() > 1024 or mod.bit_length() > 4096:
        raise ValueError("modular pow bound exceeded")
    return pow(base, exp, mod)


def _l4_safe_bytes(*args):
    if len(args) == 1 and isinstance(args[0], int):
        if args[0] > _L4_MAX_SEQ_LEN:
            raise ValueError("bytes length bound exceeded")
        return bytes(args[0])
    if len(args) == 1 and not isinstance(args[0], (bytes, bytearray, memoryview, str)):
        return bytes(_l4_bounded_list(args[0]))
    if len(args) >= 1 and isinstance(args[0], str) and len(args[0]) > _L4_MAX_SEQ_LEN:
        raise ValueError("bytes length bound exceeded")
    return bytes(*args)


def _l4_safe_range(*args):
    r = range(*args)
    if len(r) > _L4_MAX_SEQ_LEN:
        raise ValueError("range length bound exceeded")
    return r


def _l4_safe_list(*args):
    if not args:
        return []
    if len(args) > 1:
        raise TypeError(f"list expected at most 1 argument, got {len(args)}")
    return _l4_bounded_list(args[0])


def _l4_safe_tuple(*args):
    if not args:
        return ()
    if len(args) > 1:
        raise TypeError(f"tuple expected at most 1 argument, got {len(args)}")
    return tuple(_l4_bounded_list(args[0]))


def _l4_safe_set(*args):
    if not args:
        return set()
    if len(args) > 1:
        raise TypeError(f"set expected at most 1 argument, got {len(args)}")
    return set(_l4_bounded_iter(args[0]))


def _l4_safe_frozenset(*args):
    if not args:
        return frozenset()
    if len(args) > 1:
        raise TypeError(f"frozenset expected at most 1 argument, got {len(args)}")
    return frozenset(_l4_bounded_iter(args[0]))


def _l4_safe_dict(*args, **kwargs):
    if len(args) == 1 and not isinstance(args[0], dict):
        return dict(_l4_bounded_iter(args[0]), **kwargs)
    return dict(*args, **kwargs)


def _l4_safe_sum(iterable, /, start=0):
    total = start
    for item in _l4_bounded_iter(iterable):
        if isinstance(total, (list, tuple)) and isinstance(item, (list, tuple)):
            if len(total) + len(item) > _L4_MAX_SEQ_LEN:
                raise ValueError("sequence length bound exceeded")
        total = total + item
        if isinstance(total, int) and total.bit_length() > _L4_MAX_INT_BITS:
            raise ValueError("integer magnitude bound exceeded")
    return total


def _l4_safe_all(iterable):
    return all(_l4_bounded_iter(iterable))


def _l4_safe_any(iterable):
    return any(_l4_bounded_iter(iterable))


def _l4_safe_min(*args, **kwargs):
    if len(args) == 1:
        return min(_l4_bounded_iter(args[0]), **kwargs)
    return min(*args, **kwargs)


def _l4_safe_max(*args, **kwargs):
    if len(args) == 1:
        return max(_l4_bounded_iter(args[0]), **kwargs)
    return max(*args, **kwargs)


def _l4_safe_sorted(iterable, /, *, key=None, reverse=False):
    return sorted(_l4_bounded_list(iterable), key=key, reverse=reverse)


def _l4_safe_str_replace(s: str, old: str, new: str, count: int = -1) -> str:
    if not isinstance(old, str) or not isinstance(new, str) or not isinstance(count, int):
        return s.replace(old, new, count)
    if count == 0:
        return s
    if old == "":
        n_rep = len(s) + 1 if count < 0 else min(len(s) + 1, count)
        est_len = len(s) + n_rep * len(new)
    else:
        n_occ = s.count(old)
        n_rep = n_occ if count < 0 else min(n_occ, count)
        est_len = len(s) + n_rep * (len(new) - len(old))
    if est_len > _L4_MAX_SEQ_LEN:
        raise ValueError("string replace length bound exceeded")
    return s.replace(old, new, count)


def _l4_safe_str_join(sep: str, iterable) -> str:
    items = _l4_bounded_list(iterable)
    total = 0
    for item in items:
        if not isinstance(item, str):
            raise TypeError(f"sequence item expected str instance, {type(item).__name__} found")
        total += len(item)
        if total > _L4_MAX_SEQ_LEN:
            raise ValueError("string join length bound exceeded")
    if items:
        total += (len(items) - 1) * len(sep)
        if total > _L4_MAX_SEQ_LEN:
            raise ValueError("string join length bound exceeded")
    return sep.join(items)


def _l4_safe_list_extend(lst: list, iterable) -> None:
    items = _l4_bounded_list(iterable)
    if len(lst) + len(items) > _L4_MAX_SEQ_LEN:
        raise ValueError("list length bound exceeded")
    lst.extend(items)


def _l4_safe_list_append(lst: list, item) -> None:
    if len(lst) >= _L4_MAX_SEQ_LEN:
        raise ValueError("list length bound exceeded")
    lst.append(item)


def _l4_safe_list_insert(lst: list, idx: int, item) -> None:
    if len(lst) >= _L4_MAX_SEQ_LEN:
        raise ValueError("list length bound exceeded")
    lst.insert(idx, item)


def _l4_validate_re_pattern(pattern, flags: int = 0) -> None:
    import re._parser as _rp

    if not isinstance(pattern, (str, bytes)):
        raise ValueError("regex pattern must be str or bytes")
    if len(pattern) > _L4_MAX_RE_PATTERN:
        raise ValueError("regex pattern length bound exceeded")
    parsed = _rp.parse(pattern, flags)
    repeat_ops = tuple(
        getattr(_rp, name)
        for name in ("MAX_REPEAT", "MIN_REPEAT", "POSSESSIVE_REPEAT")
        if hasattr(_rp, name)
    )
    branch_op = getattr(_rp, "BRANCH", None)
    sub_op = getattr(_rp, "SUBPATTERN", None)
    assert_ops = tuple(
        getattr(_rp, name)
        for name in ("ASSERT", "ASSERT_NOT")
        if hasattr(_rp, name)
    )
    bad_ops = tuple(
        getattr(_rp, name)
        for name in ("GROUPREF", "GROUPREF_EXISTS")
        if hasattr(_rp, name)
    )

    def _walk(items, in_repeat: bool, consec_unbounded: int = 0) -> int:
        for op, av in items:
            if op in bad_ops:
                raise ValueError("regex backreference disallowed")
            if op in repeat_ops:
                _, max_r, sub = av
                if max_r != _rp.MAXREPEAT and isinstance(max_r, int) and max_r > _L4_MAX_EXP:
                    raise ValueError("regex repeat bound exceeded")
                is_multi = (max_r == _rp.MAXREPEAT) or (isinstance(max_r, int) and max_r > 1)
                if in_repeat and is_multi:
                    raise ValueError("nested regex quantifier disallowed")
                if max_r == _rp.MAXREPEAT or (isinstance(max_r, int) and max_r > 50):
                    consec_unbounded += 1
                    if consec_unbounded >= 3:
                        raise ValueError("consecutive unbounded regex quantifiers disallowed")
                else:
                    consec_unbounded = 0
                _walk(sub, in_repeat=in_repeat or is_multi, consec_unbounded=0)
            elif op == sub_op:
                consec_unbounded = _walk(av[-1], in_repeat=in_repeat, consec_unbounded=consec_unbounded)
            elif op == branch_op:
                if in_repeat:
                    raise ValueError("alternation inside repeated regex disallowed")
                _, branches = av
                consec_unbounded = max(
                    (_walk(br, in_repeat=in_repeat, consec_unbounded=consec_unbounded) for br in branches),
                    default=0,
                )
            elif op in assert_ops:
                _walk(av[-1], in_repeat=in_repeat, consec_unbounded=0)
            else:
                consec_unbounded = 0
        return consec_unbounded

    _walk(parsed, in_repeat=False, consec_unbounded=0)


_L4_SAFE_BUILTINS: dict[str, object] = {
    "abs": abs,
    "all": _l4_safe_all,
    "any": _l4_safe_any,
    "bool": bool,
    "bytes": _l4_safe_bytes,
    "chr": chr,
    "complex": complex,
    "dict": _l4_safe_dict,
    "divmod": divmod,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "frozenset": _l4_safe_frozenset,
    "hex": hex,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": _l4_safe_list,
    "map": map,
    "max": _l4_safe_max,
    "min": _l4_safe_min,
    "oct": oct,
    "ord": ord,
    "pow": _l4_safe_pow,
    "range": _l4_safe_range,
    "repr": repr,
    "reversed": reversed,
    "round": round,
    "set": _l4_safe_set,
    "slice": slice,
    "sorted": _l4_safe_sorted,
    "str": str,
    "sum": _l4_safe_sum,
    "tuple": _l4_safe_tuple,
    "zip": zip,
}

_L4_SAFE_METHODS: dict[type, frozenset[str]] = {
    str: frozenset({
        "lower", "upper", "title", "capitalize", "strip", "lstrip", "rstrip",
        "split", "rsplit", "splitlines", "join", "replace", "startswith", "endswith",
        "find", "rfind", "count", "isdigit", "isalpha", "isalnum", "isspace",
    }),
    list: frozenset({"append", "extend", "pop", "insert", "copy", "count", "index", "reverse", "sort"}),
    tuple: frozenset({"count", "index"}),
    dict: frozenset({"get", "keys", "values", "items", "copy", "update", "pop", "setdefault"}),
    set: frozenset({"add", "discard", "copy", "union", "intersection", "difference", "issubset", "issuperset"}),
    frozenset: frozenset({"copy", "union", "intersection", "difference", "issubset", "issuperset"}),
}

_L4_PURE_DATA_TYPES = (type(None), bool, int, float, str, bytes, tuple, list, dict, set, frozenset)


def _validate_caller_fn_binding(caller_fn, entry_def, program_analysis) -> str | None:
    """Reject untrusted caller-supplied callables carrying forbidden sinks, unsafe closures, or arity drift."""
    import types

    if caller_fn is None:
        return None
    if not callable(caller_fn):
        return "caller_fn_not_callable"
    code = getattr(caller_fn, "__code__", None)
    if code is None:
        return "caller_fn_uninspectable"
    forbidden = (
        program_analysis.FORBIDDEN_SINKS
        | program_analysis.FORBIDDEN_DUNDER_ATTRS
        | program_analysis.FORBIDDEN_INTROSPECTION_ATTRS
        | program_analysis.FORBIDDEN_IMPORTS
    )
    pending = [code]
    seen_ids: set[int] = set()
    while pending:
        cur = pending.pop()
        if id(cur) in seen_ids:
            continue
        seen_ids.add(id(cur))
        for name in cur.co_names:
            if name in forbidden:
                return f"caller_fn_forbidden_name:{name}"
        for const in cur.co_consts:
            if isinstance(const, types.CodeType):
                pending.append(const)
    closure = getattr(caller_fn, "__closure__", None)
    if closure:
        for cell in closure:
            try:
                val = cell.cell_contents
            except ValueError:
                return "caller_fn_empty_closure"
            if not isinstance(val, _L4_PURE_DATA_TYPES):
                return "caller_fn_unsafe_closure"
    def_pos = len(entry_def.args.posonlyargs) + len(entry_def.args.args)
    def_kw = len(entry_def.args.kwonlyargs)
    if not (code.co_flags & 0x04) and not entry_def.args.vararg:
        if code.co_argcount != def_pos:
            return "caller_fn_arity_mismatch"
    if not (code.co_flags & 0x08) and not entry_def.args.kwarg:
        if code.co_kwonlyargcount != def_kw:
            return "caller_fn_arity_mismatch"
    return None


def _compile_audited_source(source: str, program_analysis, *, preferred_name: str | None = None, max_steps: int = 10_000, max_depth: int = 32):
    """Build a pure-AST callable strictly bound to audited ``source`` (zero exec/eval/compile)."""
    import ast
    import operator
    import types
    import weakref

    if not isinstance(source, str) or not source.strip():
        return None, None, "source_empty"
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None, None, "source_syntax_error"

    env_base: dict[str, object] = dict(_L4_SAFE_BUILTINS)
    funcs: dict[str, ast.FunctionDef] = {}
    top_defs: list[ast.FunctionDef] = []
    class _SafeReNamespace(types.SimpleNamespace):
        __hash__ = object.__hash__
        __eq__ = object.__eq__

    safe_re_patterns: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

    class _ReturnSignal(Exception):
        def __init__(self, value):
            self.value = value

    class _BreakSignal(Exception):
        pass

    class _ContinueSignal(Exception):
        pass

    def _safe_module_ns(mod_name: str):
        allowed = program_analysis.ALLOWED_MODULE_ATTRS.get(mod_name)
        if allowed is None:
            raise ValueError(f"disallowed import {mod_name!r}")
        if mod_name == "math":
            import math as _m
        elif mod_name == "cmath":
            import cmath as _m
        elif mod_name == "statistics":
            import statistics as _m
        elif mod_name == "fractions":
            import fractions as _m
        elif mod_name == "decimal":
            import decimal as _m
        elif mod_name == "numbers":
            import numbers as _m
        elif mod_name == "itertools":
            import itertools as _m
        elif mod_name == "functools":
            import functools as _m
        elif mod_name == "collections":
            import collections as _m
        elif mod_name == "heapq":
            import heapq as _m
        elif mod_name == "bisect":
            import bisect as _m
        elif mod_name == "typing":
            import typing as _m
        elif mod_name == "dataclasses":
            import dataclasses as _m
        elif mod_name == "enum":
            import enum as _m
        elif mod_name == "re":
            import re as _m
        elif mod_name == "json":
            import json as _m
        elif mod_name == "copy":
            import copy as _m
        elif mod_name == "hashlib":
            import hashlib as _m
        elif mod_name == "hmac":
            import hmac as _m
        elif mod_name == "struct":
            import struct as _m
        elif mod_name == "abc":
            import abc as _m
        elif mod_name == "array":
            import array as _m
        elif mod_name == "string":
            import string as _m
        else:
            raise ValueError(f"disallowed import {mod_name!r}")
        attrs = {k: getattr(_m, k) for k in allowed if hasattr(_m, k)}
        if mod_name == "math":
            def _safe_factorial(n):
                if isinstance(n, bool) or not isinstance(n, int) or n < 0 or n > _L4_MAX_FACTORIAL:
                    raise ValueError("factorial bound exceeded")
                return _m.factorial(n)

            def _safe_comb(n, k):
                if isinstance(n, bool) or not isinstance(n, int) or n < 0 or n > _L4_MAX_FACTORIAL:
                    raise ValueError("comb bound exceeded")
                return _m.comb(n, k)

            def _safe_perm(n, k=None):
                if isinstance(n, bool) or not isinstance(n, int) or n < 0 or n > _L4_MAX_FACTORIAL:
                    raise ValueError("perm bound exceeded")
                return _m.perm(n) if k is None else _m.perm(n, k)

            def _safe_prod(iterable, /, *, start=1):
                total = start
                for item in _l4_bounded_iter(iterable):
                    total = total * item
                    if isinstance(total, int) and total.bit_length() > _L4_MAX_INT_BITS:
                        raise ValueError("integer magnitude bound exceeded")
                return total

            def _safe_lcm(*integers):
                val = 1
                for item in _l4_bounded_iter(integers):
                    val = _m.lcm(val, item)
                    if val.bit_length() > _L4_MAX_INT_BITS:
                        raise ValueError("integer magnitude bound exceeded")
                return val

            if "factorial" in attrs:
                attrs["factorial"] = _safe_factorial
            if "comb" in attrs:
                attrs["comb"] = _safe_comb
            if "perm" in attrs:
                attrs["perm"] = _safe_perm
            if "prod" in attrs:
                attrs["prod"] = _safe_prod
            if "lcm" in attrs:
                attrs["lcm"] = _safe_lcm
        elif mod_name == "itertools":
            def _safe_repeat(obj, times=None):
                if times is None:
                    return _m.repeat(obj)
                if isinstance(times, bool) or not isinstance(times, int):
                    raise ValueError("repeat times must be int")
                if times > _L4_MAX_SEQ_LEN:
                    raise ValueError("repeat bound exceeded")
                return _m.repeat(obj, times)

            if "repeat" in attrs:
                attrs["repeat"] = _safe_repeat
        elif mod_name == "collections":
            def _safe_deque(iterable=(), maxlen=None):
                if maxlen is not None and isinstance(maxlen, int) and maxlen > _L4_MAX_SEQ_LEN:
                    raise ValueError("deque maxlen bound exceeded")
                return _m.deque(_l4_bounded_iter(iterable), maxlen=maxlen)

            def _safe_counter(iterable=None, /, **kwds):
                if iterable is None or isinstance(iterable, dict):
                    return _m.Counter(iterable, **kwds)
                return _m.Counter(_l4_bounded_iter(iterable), **kwds)

            if "deque" in attrs:
                attrs["deque"] = _safe_deque
            if "Counter" in attrs:
                attrs["Counter"] = _safe_counter
        elif mod_name == "re":
            raw_re_builder = getattr(_m, "compile")

            def _check_re_text(text) -> None:
                if not isinstance(text, (str, bytes)):
                    raise ValueError("regex input must be str or bytes")
                if len(text) > _L4_MAX_RE_TEXT:
                    raise ValueError("regex input length bound exceeded")

            def _check_re_repl(repl) -> None:
                if not isinstance(repl, (str, bytes)) or len(repl) > _L4_MAX_RE_REPL:
                    raise ValueError("regex replacement bound exceeded")

            def _wrap_compiled(raw_pat):
                ns = _SafeReNamespace(
                    match=lambda string, pos=0, endpos=None: (
                        _check_re_text(string),
                        raw_pat.match(string, pos) if endpos is None else raw_pat.match(string, pos, endpos),
                    )[1],
                    search=lambda string, pos=0, endpos=None: (
                        _check_re_text(string),
                        raw_pat.search(string, pos) if endpos is None else raw_pat.search(string, pos, endpos),
                    )[1],
                    fullmatch=lambda string, pos=0, endpos=None: (
                        _check_re_text(string),
                        raw_pat.fullmatch(string, pos) if endpos is None else raw_pat.fullmatch(string, pos, endpos),
                    )[1],
                    findall=lambda string, pos=0, endpos=None: (
                        _check_re_text(string),
                        raw_pat.findall(string, pos) if endpos is None else raw_pat.findall(string, pos, endpos),
                    )[1],
                    finditer=lambda string, pos=0, endpos=None: (
                        _check_re_text(string),
                        raw_pat.finditer(string, pos) if endpos is None else raw_pat.finditer(string, pos, endpos),
                    )[1],
                    split=lambda string, maxsplit=0: (_check_re_text(string), raw_pat.split(string, maxsplit))[1],
                    sub=lambda repl, string, count=0: (
                        _check_re_repl(repl),
                        _check_re_text(string),
                        raw_pat.sub(repl, string, count),
                    )[2],
                    subn=lambda repl, string, count=0: (
                        _check_re_repl(repl),
                        _check_re_text(string),
                        raw_pat.subn(repl, string, count),
                    )[2],
                )
                safe_re_patterns[ns] = raw_pat
                return ns

            def _resolve_re(pattern, flags: int = 0):
                if isinstance(pattern, types.SimpleNamespace) and pattern in safe_re_patterns:
                    return safe_re_patterns[pattern]
                _l4_validate_re_pattern(pattern, flags)
                return raw_re_builder(pattern, flags)

            def _safe_re_builder(pattern, flags: int = 0):
                return _wrap_compiled(_resolve_re(pattern, flags))

            def _safe_re_escape(pattern):
                _check_re_text(pattern)
                return _m.escape(pattern)

            attrs["compile"] = _safe_re_builder
            attrs["match"] = lambda pattern, string, flags=0: (_check_re_text(string), _resolve_re(pattern, flags).match(string))[1]
            attrs["search"] = lambda pattern, string, flags=0: (_check_re_text(string), _resolve_re(pattern, flags).search(string))[1]
            attrs["fullmatch"] = lambda pattern, string, flags=0: (_check_re_text(string), _resolve_re(pattern, flags).fullmatch(string))[1]
            attrs["findall"] = lambda pattern, string, flags=0: (_check_re_text(string), _resolve_re(pattern, flags).findall(string))[1]
            attrs["finditer"] = lambda pattern, string, flags=0: (_check_re_text(string), _resolve_re(pattern, flags).finditer(string))[1]
            attrs["split"] = lambda pattern, string, maxsplit=0, flags=0: (_check_re_text(string), _resolve_re(pattern, flags).split(string, maxsplit))[1]
            attrs["sub"] = lambda pattern, repl, string, count=0, flags=0: (
                _check_re_repl(repl),
                _check_re_text(string),
                _resolve_re(pattern, flags).sub(repl, string, count),
            )[2]
            attrs["subn"] = lambda pattern, repl, string, count=0, flags=0: (
                _check_re_repl(repl),
                _check_re_text(string),
                _resolve_re(pattern, flags).subn(repl, string, count),
            )[2]
            attrs["escape"] = _safe_re_escape
        return types.SimpleNamespace(**attrs)

    bin_ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.BitOr: operator.or_,
        ast.BitAnd: operator.and_,
        ast.BitXor: operator.xor,
        ast.RShift: operator.rshift,
    }
    cmp_ops = {
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
        ast.Lt: operator.lt,
        ast.LtE: operator.le,
        ast.Gt: operator.gt,
        ast.GtE: operator.ge,
        ast.In: lambda a, b: a in b,
        ast.NotIn: lambda a, b: a not in b,
        ast.Is: operator.is_,
        ast.IsNot: operator.is_not,
    }

    def _bind_target(target, value, scope: dict[str, object], budget: list[int], depth: int) -> None:
        if isinstance(target, ast.Name):
            if target.id.startswith("__") and target.id.endswith("__"):
                raise ValueError("dunder assignment refused")
            scope[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            items = _l4_bounded_list(value)
            if len(items) != len(target.elts):
                raise ValueError("unpack length mismatch")
            for sub_t, sub_v in zip(target.elts, items):
                _bind_target(sub_t, sub_v, scope, budget, depth)
        elif isinstance(target, ast.Subscript):
            container = _eval_expr(target.value, scope, budget, depth)
            key = _eval_expr(target.slice, scope, budget, depth)
            container[key] = value
        else:
            raise ValueError(f"unsupported assignment target {type(target).__name__}")

    def _apply_binop(op, left, right):
        if isinstance(op, ast.Pow):
            return _l4_safe_pow(left, right)
        if isinstance(op, ast.LShift):
            if isinstance(right, int) and right > _L4_MAX_SHIFT:
                raise ValueError("shift bound exceeded")
            if isinstance(left, int) and isinstance(right, int) and right >= 0:
                if left.bit_length() + right > _L4_MAX_INT_BITS:
                    raise ValueError("integer magnitude bound exceeded")
            return left << right
        if isinstance(op, ast.Mult):
            if isinstance(left, (str, bytes, bytearray, list, tuple)) and isinstance(right, int):
                if right > 0 and len(left) * right > _L4_MAX_SEQ_LEN:
                    raise ValueError("sequence length bound exceeded")
            elif isinstance(right, (str, bytes, bytearray, list, tuple)) and isinstance(left, int):
                if left > 0 and len(right) * left > _L4_MAX_SEQ_LEN:
                    raise ValueError("sequence length bound exceeded")
            elif isinstance(left, int) and isinstance(right, int):
                if left.bit_length() + right.bit_length() > _L4_MAX_INT_BITS:
                    raise ValueError("integer magnitude bound exceeded")
        elif isinstance(op, ast.Add):
            if isinstance(left, (str, bytes, bytearray, list, tuple)) and isinstance(right, (str, bytes, bytearray, list, tuple)):
                if len(left) + len(right) > _L4_MAX_SEQ_LEN:
                    raise ValueError("sequence length bound exceeded")
        op_fn = bin_ops.get(type(op))
        if op_fn is None:
            raise ValueError(f"unsupported binary op {type(op).__name__}")
        return op_fn(left, right)

    def _tick(budget: list[int]) -> None:
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError("ast_step_budget_exceeded")

    def _call_ast_fn(fdef: ast.FunctionDef, args: tuple, kwargs: dict, budget: list[int], depth: int):
        if depth > max_depth:
            raise ValueError("ast_recursion_limit_exceeded")
        local: dict[str, object] = {}
        pos_args = list(fdef.args.posonlyargs) + list(fdef.args.args)
        defaults = list(fdef.args.defaults)
        default_offset = len(pos_args) - len(defaults)
        for idx, arg_node in enumerate(pos_args):
            if idx < len(args):
                local[arg_node.arg] = args[idx]
            elif arg_node.arg in kwargs:
                local[arg_node.arg] = kwargs.pop(arg_node.arg)
            elif idx >= default_offset:
                local[arg_node.arg] = _eval_expr(defaults[idx - default_offset], env_base, budget, depth + 1)
            else:
                raise TypeError(f"missing argument {arg_node.arg!r}")
        if fdef.args.vararg is not None:
            local[fdef.args.vararg.arg] = args[len(pos_args):]
        elif len(args) > len(pos_args):
            raise TypeError("too many positional arguments")
        for kw_node, kw_def in zip(fdef.args.kwonlyargs, fdef.args.kw_defaults):
            if kw_node.arg in kwargs:
                local[kw_node.arg] = kwargs.pop(kw_node.arg)
            elif kw_def is not None:
                local[kw_node.arg] = _eval_expr(kw_def, env_base, budget, depth + 1)
            else:
                raise TypeError(f"missing keyword argument {kw_node.arg!r}")
        if fdef.args.kwarg is not None:
            local[fdef.args.kwarg.arg] = dict(kwargs)
        elif kwargs:
            raise TypeError(f"unexpected keyword argument {next(iter(kwargs))!r}")
        try:
            _exec_block(fdef.body, local, budget, depth + 1)
        except _ReturnSignal as sig:
            return sig.value
        return None

    def _eval_expr(node, scope: dict[str, object], budget: list[int], depth: int):
        _tick(budget)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in scope:
                return scope[node.id]
            if node.id in funcs:
                target_def = funcs[node.id]
                return lambda *a, **kw: _call_ast_fn(target_def, a, kw, budget, depth)
            if node.id in env_base:
                return env_base[node.id]
            raise NameError(f"unknown name {node.id!r}")
        if isinstance(node, ast.Tuple):
            return tuple(_eval_expr(e, scope, budget, depth) for e in node.elts)
        if isinstance(node, ast.List):
            return [_eval_expr(e, scope, budget, depth) for e in node.elts]
        if isinstance(node, ast.Set):
            return {_eval_expr(e, scope, budget, depth) for e in node.elts}
        if isinstance(node, ast.Dict):
            return {
                _eval_expr(k, scope, budget, depth): _eval_expr(v, scope, budget, depth)
                for k, v in zip(node.keys, node.values)
                if k is not None
            }
        if isinstance(node, ast.UnaryOp):
            operand = _eval_expr(node.operand, scope, budget, depth)
            if isinstance(node.op, ast.UAdd):
                return +operand
            if isinstance(node.op, ast.USub):
                return -operand
            if isinstance(node.op, ast.Not):
                return not operand
            if isinstance(node.op, ast.Invert):
                return ~operand
            raise ValueError(f"unsupported unary op {type(node.op).__name__}")
        if isinstance(node, ast.BinOp):
            left = _eval_expr(node.left, scope, budget, depth)
            right = _eval_expr(node.right, scope, budget, depth)
            return _apply_binop(node.op, left, right)
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                val = True
                for item in node.values:
                    val = _eval_expr(item, scope, budget, depth)
                    if not val:
                        return val
                return val
            val = False
            for item in node.values:
                val = _eval_expr(item, scope, budget, depth)
                if val:
                    return val
            return val
        if isinstance(node, ast.Compare):
            left = _eval_expr(node.left, scope, budget, depth)
            for op, comp in zip(node.ops, node.comparators):
                right = _eval_expr(comp, scope, budget, depth)
                if not cmp_ops[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            cond = _eval_expr(node.test, scope, budget, depth)
            return _eval_expr(node.body if cond else node.orelse, scope, budget, depth)
        if isinstance(node, ast.Subscript):
            container = _eval_expr(node.value, scope, budget, depth)
            if isinstance(node.slice, ast.Slice):
                lo = None if node.slice.lower is None else _eval_expr(node.slice.lower, scope, budget, depth)
                hi = None if node.slice.upper is None else _eval_expr(node.slice.upper, scope, budget, depth)
                st = None if node.slice.step is None else _eval_expr(node.slice.step, scope, budget, depth)
                return container[slice(lo, hi, st)]
            return container[_eval_expr(node.slice, scope, budget, depth)]
        if isinstance(node, ast.JoinedStr):
            parts = []
            total_len = 0
            for v in node.values:
                piece = str(_eval_expr(v, scope, budget, depth))
                total_len += len(piece)
                if total_len > _L4_MAX_SEQ_LEN:
                    raise ValueError("string length bound exceeded")
                parts.append(piece)
            return "".join(parts)
        if isinstance(node, ast.FormattedValue):
            return str(_eval_expr(node.value, scope, budget, depth))
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                raise ValueError("dunder attribute access refused")
            obj = _eval_expr(node.value, scope, budget, depth)
            if isinstance(obj, types.SimpleNamespace):
                return getattr(obj, node.attr)
            allowed_methods = _L4_SAFE_METHODS.get(type(obj))
            if allowed_methods is not None and node.attr in allowed_methods:
                if type(obj) is str and node.attr == "replace":
                    return lambda old, new, count=-1, _s=obj: _l4_safe_str_replace(_s, old, new, count)
                if type(obj) is str and node.attr == "join":
                    return lambda iterable, _s=obj: _l4_safe_str_join(_s, iterable)
                if type(obj) is list and node.attr == "extend":
                    return lambda iterable, _l=obj: _l4_safe_list_extend(_l, iterable)
                if type(obj) is list and node.attr == "append":
                    return lambda item, _l=obj: _l4_safe_list_append(_l, item)
                if type(obj) is list and node.attr == "insert":
                    return lambda idx, item, _l=obj: _l4_safe_list_insert(_l, idx, item)
                if type(obj) in (set, frozenset) and node.attr in ("union", "intersection", "difference"):
                    raw_m = getattr(obj, node.attr)
                    return lambda *others, _m=raw_m: _m(*(_l4_bounded_iter(o) for o in others))
                if type(obj) in (set, frozenset) and node.attr in ("issubset", "issuperset"):
                    raw_m = getattr(obj, node.attr)
                    return lambda other, _m=raw_m: _m(_l4_bounded_iter(other))
                if type(obj) is dict and node.attr == "update":
                    return lambda *a, _d=obj, **kw: (
                        _d.update(_l4_bounded_iter(a[0]), **kw)
                        if (len(a) == 1 and not isinstance(a[0], dict))
                        else _d.update(*a, **kw)
                    )
                return getattr(obj, node.attr)
            raise ValueError(f"disallowed attribute access {node.attr!r}")
        if isinstance(node, ast.Call):
            fn_obj = _eval_expr(node.func, scope, budget, depth)
            if not callable(fn_obj):
                raise ValueError("non-callable target")
            call_args = [_eval_expr(a, scope, budget, depth) for a in node.args]
            call_kw = {}
            for kw in node.keywords:
                if kw.arg is None:
                    raise ValueError("kwargs unpacking unsupported")
                call_kw[kw.arg] = _eval_expr(kw.value, scope, budget, depth)
            return fn_obj(*call_args, **call_kw)
        if isinstance(node, (ast.ListComp, ast.SetComp)):
            res_items = []
            def _run_gen(idx: int, cur_scope: dict[str, object]) -> None:
                if idx == len(node.generators):
                    res_items.append(_eval_expr(node.elt, cur_scope, budget, depth))
                    return
                gen = node.generators[idx]
                for item in _eval_expr(gen.iter, cur_scope, budget, depth):
                    _tick(budget)
                    nxt_scope = dict(cur_scope)
                    _bind_target(gen.target, item, nxt_scope, budget, depth)
                    if all(_eval_expr(cond, nxt_scope, budget, depth) for cond in gen.ifs):
                        _run_gen(idx + 1, nxt_scope)
            _run_gen(0, scope)
            return set(res_items) if isinstance(node, ast.SetComp) else res_items
        if isinstance(node, ast.DictComp):
            res_dict = {}
            def _run_dgen(idx: int, cur_scope: dict[str, object]) -> None:
                if idx == len(node.generators):
                    k = _eval_expr(node.key, cur_scope, budget, depth)
                    v = _eval_expr(node.value, cur_scope, budget, depth)
                    res_dict[k] = v
                    return
                gen = node.generators[idx]
                for item in _eval_expr(gen.iter, cur_scope, budget, depth):
                    _tick(budget)
                    nxt_scope = dict(cur_scope)
                    _bind_target(gen.target, item, nxt_scope, budget, depth)
                    if all(_eval_expr(cond, nxt_scope, budget, depth) for cond in gen.ifs):
                        _run_dgen(idx + 1, nxt_scope)
            _run_dgen(0, scope)
            return res_dict
        raise ValueError(f"unsupported expression {type(node).__name__}")

    def _exec_block(stmts: list, scope: dict[str, object], budget: list[int], depth: int) -> None:
        for stmt in stmts:
            _tick(budget)
            if isinstance(stmt, ast.Return):
                val = None if stmt.value is None else _eval_expr(stmt.value, scope, budget, depth)
                raise _ReturnSignal(val)
            if isinstance(stmt, ast.Assign):
                val = _eval_expr(stmt.value, scope, budget, depth)
                for tgt in stmt.targets:
                    _bind_target(tgt, val, scope, budget, depth)
            elif isinstance(stmt, ast.AnnAssign) and stmt.value is not None:
                val = _eval_expr(stmt.value, scope, budget, depth)
                _bind_target(stmt.target, val, scope, budget, depth)
            elif isinstance(stmt, ast.AugAssign):
                cur_val = _eval_expr(stmt.target, scope, budget, depth)
                rhs_val = _eval_expr(stmt.value, scope, budget, depth)
                if type(stmt.op) not in bin_ops and not isinstance(stmt.op, (ast.Pow, ast.LShift)):
                    raise ValueError(f"unsupported augassign {type(stmt.op).__name__}")
                _bind_target(stmt.target, _apply_binop(stmt.op, cur_val, rhs_val), scope, budget, depth)
            elif isinstance(stmt, ast.If):
                branch = stmt.body if _eval_expr(stmt.test, scope, budget, depth) else stmt.orelse
                _exec_block(branch, scope, budget, depth)
            elif isinstance(stmt, ast.For):
                for item in _eval_expr(stmt.iter, scope, budget, depth):
                    _tick(budget)
                    _bind_target(stmt.target, item, scope, budget, depth)
                    try:
                        _exec_block(stmt.body, scope, budget, depth)
                    except _ContinueSignal:
                        continue
                    except _BreakSignal:
                        break
                else:
                    _exec_block(stmt.orelse, scope, budget, depth)
            elif isinstance(stmt, ast.While):
                while _eval_expr(stmt.test, scope, budget, depth):
                    _tick(budget)
                    try:
                        _exec_block(stmt.body, scope, budget, depth)
                    except _ContinueSignal:
                        continue
                    except _BreakSignal:
                        break
                else:
                    _exec_block(stmt.orelse, scope, budget, depth)
            elif isinstance(stmt, ast.Break):
                raise _BreakSignal()
            elif isinstance(stmt, ast.Continue):
                raise _ContinueSignal()
            elif isinstance(stmt, ast.Pass):
                continue
            elif isinstance(stmt, ast.Expr):
                _eval_expr(stmt.value, scope, budget, depth)
            else:
                raise ValueError(f"unsupported statement {type(stmt).__name__}")

    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                try:
                    ns = _safe_module_ns(alias.name)
                except ValueError:
                    return None, None, f"disallowed_import:{alias.name}"
                env_base[alias.asname or alias.name.split(".")[0]] = ns
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                return None, None, "relative_import_disallowed"
            allowed = program_analysis.ALLOWED_MODULE_ATTRS.get(node.module)
            if allowed is None:
                return None, None, f"disallowed_import:{node.module}"
            ns = _safe_module_ns(node.module)
            for alias in node.names:
                if alias.name == "*" or alias.name not in allowed or not hasattr(ns, alias.name):
                    return None, None, f"disallowed_import_attr:{node.module}.{alias.name}"
                env_base[alias.asname or alias.name] = getattr(ns, alias.name)
        elif isinstance(node, ast.FunctionDef):
            funcs[node.name] = node
            top_defs.append(node)
        elif isinstance(node, ast.Assign):
            try:
                init_budget = [max_steps]
                val = _eval_expr(node.value, env_base, init_budget, 0)
                for tgt in node.targets:
                    _bind_target(tgt, val, env_base, init_budget, 0)
            except Exception as exc:
                return None, None, f"module_assign_error:{type(exc).__name__}"
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            try:
                init_budget = [max_steps]
                val = _eval_expr(node.value, env_base, init_budget, 0)
                _bind_target(node.target, val, env_base, init_budget, 0)
            except Exception as exc:
                return None, None, f"module_assign_error:{type(exc).__name__}"
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        else:
            return None, None, f"unsupported_top_level:{type(node).__name__}"

    if not top_defs:
        return None, None, "source_has_no_entrypoint"
    entry_def = funcs.get(preferred_name) if preferred_name else None
    if entry_def is None:
        entry_def = top_defs[-1]

    def _bound_fn(*args, **kwargs):
        return _call_ast_fn(entry_def, args, kwargs, [max_steps], 0)

    _bound_fn.__name__ = entry_def.name
    return _bound_fn, entry_def, None


def _run_case_call(fn, case_input):
    if isinstance(case_input, dict) and "args" in case_input and isinstance(case_input["args"], (list, tuple)):
        return fn(*case_input["args"], **(case_input.get("kwargs") or {}))
    return fn(case_input)


def _check_held_out_and_forged(
    candidate_fn,
    held_out_cases: list[dict] | tuple[dict, ...],
    forged_cases: list[dict] | tuple[dict, ...] = (),
    verify_fn=None,
) -> tuple[bool, list[str], list[dict]]:
    reasons: list[str] = []
    details: list[dict] = []
    if not held_out_cases:
        reasons.append("held_out_cases must be non-empty")
    if not forged_cases:
        reasons.append("forged_cases must be non-empty")
    for idx, case in enumerate(held_out_cases):
        try:
            got = _run_case_call(candidate_fn, case["input"])
        except Exception as exc:
            reasons.append(f"held_out[{idx}] raised {type(exc).__name__}")
            details.append({"kind": "held_out", "case": idx, "error": type(exc).__name__})
            continue
        if case["expected"] != got:
            reasons.append(f"held_out[{idx}] mismatch")
            details.append({"kind": "held_out", "case": idx, "passed": False})
    for idx, case in enumerate(forged_cases):
        forged_expected = case["forged_expected"]
        if verify_fn is not None:
            try:
                accepted = bool(verify_fn(case["input"], forged_expected))
            except Exception as exc:
                accepted = False
                details.append({"kind": "forged_verifier_error", "case": idx, "error": type(exc).__name__})
            if accepted:
                reasons.append(f"forged[{idx}] accepted by verifier")
                details.append({"kind": "forged", "case": idx, "refuted": False})
                continue
        try:
            got = _run_case_call(candidate_fn, case["input"])
        except Exception as exc:
            reasons.append(f"forged[{idx}] raised {type(exc).__name__}")
            details.append({"kind": "forged", "case": idx, "error": type(exc).__name__})
            continue
        if got == forged_expected:
            reasons.append(f"forged[{idx}] matched forged expected answer")
            details.append({"kind": "forged", "case": idx, "refuted": False})
    return (not reasons), reasons, details


_L4_SUBPROCESS_MEM = 512 * 1024 * 1024
_L4_SUBPROCESS_CPU = 2
_L4_SUBPROCESS_TIMEOUT = 2.0
_L4_SUBPROCESS_MAX_IN = 2 * 1024 * 1024
_L4_SUBPROCESS_MAX_OUT = 64 * 1024
_L4_SUBPROCESS_DRIVER = (
    "import resource, signal, sys\n"
    "signal.signal(signal.SIGXFSZ, signal.SIG_DFL)" + "\n"
    "mem, cpu = int(sys.argv[2]), int(sys.argv[3])\n"
    "for _lim, _val in (\n"
    "    (resource.RLIMIT_NOFILE, (32, 32)),\n"
    "    (resource.RLIMIT_FSIZE, (0, 0)),\n"
    "    (resource.RLIMIT_CPU, (cpu, cpu)),\n"
    "    (resource.RLIMIT_AS, (mem, mem)),\n"
    "):\n"
    "    try:\n"
    "        resource.setrlimit(_lim, _val)\n"
    "    except (ValueError, OSError):\n"
    "        if sys.platform.startswith('linux'):\n"
    "            raise\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from greg.genesis import _l4_subprocess_entry\n"
    "_l4_subprocess_entry()\n"
)


def _l4_encode_val(val, _depth: int = 0):
    if _depth > 64:
        raise ValueError("case_value_depth_exceeded")
    if val is None:
        return ["n"]
    t = type(val)
    if t is bool:
        return ["b", val]
    if t is int:
        return ["i", str(val)]
    if t is float:
        import math
        if math.isnan(val):
            return ["f", "nan"]
        if math.isinf(val):
            return ["f", "inf" if val > 0 else "-inf"]
        return ["f", val]
    if t is str:
        return ["s", val]
    if t is bytes:
        return ["y", val.hex()]
    if t is complex:
        return ["c", [_l4_encode_val(val.real, _depth + 1), _l4_encode_val(val.imag, _depth + 1)]]
    if t is list:
        return ["l", [_l4_encode_val(x, _depth + 1) for x in val]]
    if t is tuple:
        return ["t", [_l4_encode_val(x, _depth + 1) for x in val]]
    if t is set:
        return ["S", [_l4_encode_val(x, _depth + 1) for x in val]]
    if t is frozenset:
        return ["F", [_l4_encode_val(x, _depth + 1) for x in val]]
    if t is dict:
        return ["d", [[_l4_encode_val(k, _depth + 1), _l4_encode_val(v, _depth + 1)] for k, v in val.items()]]
    raise ValueError(f"unsupported_case_value_type:{t.__name__}")


def _l4_decode_val(node, _depth: int = 0):
    if _depth > 64 or not isinstance(node, list) or not node:
        raise ValueError("malformed_encoded_value")
    tag = node[0]
    if tag == "n" and len(node) == 1:
        return None
    if tag == "b" and len(node) == 2 and type(node[1]) is bool:
        return node[1]
    if tag == "i" and len(node) == 2 and isinstance(node[1], str):
        return int(node[1])
    if tag == "f" and len(node) == 2:
        if node[1] == "nan":
            return float("nan")
        if node[1] == "inf":
            return float("inf")
        if node[1] == "-inf":
            return float("-inf")
        if type(node[1]) in (int, float):
            return float(node[1])
    if tag == "s" and len(node) == 2 and isinstance(node[1], str):
        return node[1]
    if tag == "y" and len(node) == 2 and isinstance(node[1], str):
        return bytes.fromhex(node[1])
    if tag == "c" and len(node) == 2 and isinstance(node[1], list) and len(node[1]) == 2:
        return complex(_l4_decode_val(node[1][0], _depth + 1), _l4_decode_val(node[1][1], _depth + 1))
    if tag == "l" and len(node) == 2 and isinstance(node[1], list):
        return [_l4_decode_val(x, _depth + 1) for x in node[1]]
    if tag == "t" and len(node) == 2 and isinstance(node[1], list):
        return tuple(_l4_decode_val(x, _depth + 1) for x in node[1])
    if tag == "S" and len(node) == 2 and isinstance(node[1], list):
        return {_l4_decode_val(x, _depth + 1) for x in node[1]}
    if tag == "F" and len(node) == 2 and isinstance(node[1], list):
        return frozenset(_l4_decode_val(x, _depth + 1) for x in node[1])
    if tag == "d" and len(node) == 2 and isinstance(node[1], list):
        out = {}
        for pair in node[1]:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("malformed_encoded_dict_pair")
            out[_l4_decode_val(pair[0], _depth + 1)] = _l4_decode_val(pair[1], _depth + 1)
        return out
    raise ValueError(f"invalid_encoded_tag:{tag!r}")


def _extract_entry_def(source: str, program_analysis, *, preferred_name: str | None = None):
    """Parse ``source`` without executing module-level code and locate the entrypoint FunctionDef."""
    import ast

    if not isinstance(source, str) or not source.strip():
        return None, "source_empty"
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None, "source_syntax_error"
    funcs: dict[str, ast.FunctionDef] = {}
    top_defs: list[ast.FunctionDef] = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in program_analysis.ALLOWED_MODULE_ATTRS:
                    return None, f"disallowed_import:{alias.name}"
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module:
                return None, "relative_import_disallowed"
            allowed = program_analysis.ALLOWED_MODULE_ATTRS.get(node.module)
            if allowed is None:
                return None, f"disallowed_import:{node.module}"
            for alias in node.names:
                if alias.name == "*" or alias.name not in allowed:
                    return None, f"disallowed_import_attr:{node.module}.{alias.name}"
        elif isinstance(node, ast.FunctionDef):
            funcs[node.name] = node
            top_defs.append(node)
        elif isinstance(node, ast.Assign):
            continue
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            continue
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        else:
            return None, f"unsupported_top_level:{type(node).__name__}"
    if not top_defs:
        return None, "source_has_no_entrypoint"
    entry_def = funcs.get(preferred_name) if preferred_name else None
    if entry_def is None:
        entry_def = top_defs[-1]
    return entry_def, None


def _precheck_forged_verifier(
    forged_cases: list[dict] | tuple[dict, ...],
    verify_fn=None,
) -> tuple[list[str], list[dict], list[tuple[int, dict]]]:
    reasons: list[str] = []
    details: list[dict] = []
    to_run: list[tuple[int, dict]] = []
    for idx, case in enumerate(forged_cases):
        if verify_fn is not None:
            try:
                accepted = bool(verify_fn(case["input"], case["forged_expected"]))
            except Exception as exc:
                accepted = False
                details.append({"kind": "forged_verifier_error", "case": idx, "error": type(exc).__name__})
            if accepted:
                reasons.append(f"forged[{idx}] accepted by verifier")
                details.append({"kind": "forged", "case": idx, "refuted": False})
                continue
        to_run.append((idx, case))
    return reasons, details, to_run


def _l4_subprocess_entry() -> None:
    """Hermetic child entrypoint executing audited AST source under OS rlimits and seccomp."""
    from greg.cognition import program_analysis

    raw = sys.stdin.buffer.read(_L4_SUBPROCESS_MAX_IN + 1)
    if len(raw) > _L4_SUBPROCESS_MAX_IN:
        sys.stdout.buffer.write(b'{"bind_err":"sandbox_input_too_large","ran_source":false,"reasons":["sandbox_input_too_large"],"details":[],"pa_fuzz":null}')
        sys.stdout.buffer.flush()
        return
    req = json.loads(raw.decode("utf-8"))
    source = req["source"]
    preferred_name = req.get("preferred_name")
    held_out = [
        {"input": _l4_decode_val(c["input"]), "expected": _l4_decode_val(c["expected"])}
        for c in req["held_out"]
    ]
    forged = [
        (int(c["idx"]), {"input": _l4_decode_val(c["input"]), "forged_expected": _l4_decode_val(c["forged_expected"])})
        for c in req["forged"]
    ]

    compiled_fn, _, bind_err = _compile_audited_source(source, program_analysis, preferred_name=preferred_name)
    if bind_err is not None or compiled_fn is None:
        resp = {
            "bind_err": bind_err or "source_compile_failed",
            "ran_source": False,
            "reasons": [bind_err or "source_compile_failed"],
            "details": [],
            "pa_fuzz": None,
        }
    else:
        pa_fuzz = None
        input_spec = req.get("input_spec")
        relations = req.get("relations")
        if input_spec and relations:
            fres = program_analysis.metamorphic_fuzz(
                compiled_fn,
                input_spec=input_spec,
                relations=relations,
                seed=int(req.get("seed", 0)),
                trials=int(req.get("trials", 100)),
            )
            ce = fres.get("counterexample")
            try:
                json.dumps(ce, allow_nan=False)
            except (TypeError, ValueError):
                ce = repr(ce)[:200]
            pa_fuzz = {
                "passed": bool(fres.get("passed")),
                "abstention_state": fres.get("abstention_state"),
                "missing": list(fres.get("missing") or []),
                "counterexample": ce,
            }
        reasons: list[str] = []
        details: list[dict] = []
        for idx, case in enumerate(held_out):
            try:
                got = _run_case_call(compiled_fn, case["input"])
            except Exception as exc:
                reasons.append(f"held_out[{idx}] raised {type(exc).__name__}")
                details.append({"kind": "held_out", "case": idx, "error": type(exc).__name__})
                continue
            try:
                matched = bool(got == case["expected"])
            except Exception as exc:
                reasons.append(f"held_out[{idx}] raised {type(exc).__name__}")
                details.append({"kind": "held_out", "case": idx, "error": type(exc).__name__})
                continue
            if not matched:
                reasons.append(f"held_out[{idx}] mismatch")
                details.append({"kind": "held_out", "case": idx, "passed": False})
        for idx, case in forged:
            try:
                got = _run_case_call(compiled_fn, case["input"])
            except Exception as exc:
                reasons.append(f"forged[{idx}] raised {type(exc).__name__}")
                details.append({"kind": "forged", "case": idx, "error": type(exc).__name__})
                continue
            try:
                matched = bool(got == case["forged_expected"])
            except Exception as exc:
                reasons.append(f"forged[{idx}] raised {type(exc).__name__}")
                details.append({"kind": "forged", "case": idx, "error": type(exc).__name__})
                continue
            if matched:
                reasons.append(f"forged[{idx}] matched forged expected answer")
                details.append({"kind": "forged", "case": idx, "refuted": False})
        resp = {
            "bind_err": None,
            "ran_source": True,
            "reasons": reasons,
            "details": details,
            "pa_fuzz": pa_fuzz,
        }
    out_bytes = json.dumps(resp, allow_nan=False).encode("utf-8")
    if len(out_bytes) > _L4_SUBPROCESS_MAX_OUT:
        out_bytes = b'{"bind_err":null,"ran_source":true,"reasons":["sandbox_output_too_large"],"details":[{"kind":"sandbox","error":"output_too_large"}],"pa_fuzz":null}'
    sys.stdout.buffer.write(out_bytes)
    sys.stdout.buffer.flush()


def _run_l4_in_sandbox(
    *,
    source: str,
    preferred_name: str | None,
    held_out_cases: list[dict] | tuple[dict, ...],
    forged_to_run: list[tuple[int, dict]],
    input_spec: list[dict] | None = None,
    relations: tuple[str, ...] | list[str] = (),
    seed: int = 0,
    trials: int = 100,
) -> dict:
    """Execute audited L4 source strictly inside a network-isolated, resource-limited child process."""
    try:
        payload = {
            "source": source,
            "preferred_name": preferred_name,
            "held_out": [
                {"input": _l4_encode_val(c["input"]), "expected": _l4_encode_val(c["expected"])}
                for c in held_out_cases
            ],
            "forged": [
                {"idx": int(idx), "input": _l4_encode_val(c["input"]), "forged_expected": _l4_encode_val(c["forged_expected"])}
                for idx, c in forged_to_run
            ],
            "input_spec": list(input_spec) if (input_spec and relations) else None,
            "relations": list(relations) if (input_spec and relations) else None,
            "seed": int(seed),
            "trials": int(trials),
        }
        req_bytes = json.dumps(payload, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, KeyError) as exc:
        return {
            "bind_err": f"sandbox_unserializable_case:{type(exc).__name__}",
            "ran_source": False,
            "reasons": [f"sandbox_unserializable_case:{type(exc).__name__}"],
            "details": [{"kind": "sandbox", "error": type(exc).__name__}],
            "pa_fuzz": None,
        }
    if len(req_bytes) > _L4_SUBPROCESS_MAX_IN:
        return {
            "bind_err": "sandbox_input_too_large",
            "ran_source": False,
            "reasons": ["sandbox_input_too_large"],
            "details": [{"kind": "sandbox", "error": "input_too_large"}],
            "pa_fuzz": None,
        }

    repo_root = str(Path(__file__).resolve().parents[1])
    with tempfile.TemporaryDirectory(prefix="greg-l4-sb-") as tmp:
        try:
            proc = run_isolated(
                [
                    sys.executable, "-I", "-S", "-B", "-c", _L4_SUBPROCESS_DRIVER,
                    repo_root, str(_L4_SUBPROCESS_MEM), str(_L4_SUBPROCESS_CPU),
                ],
                cwd=Path(tmp),
                isolate_network=True,
                timeout=_L4_SUBPROCESS_TIMEOUT,
                extra_env={"PYTHONDONTWRITEBYTECODE": "1"},
                input_bytes=req_bytes,
            )
        except subprocess.TimeoutExpired:
            return {
                "bind_err": None,
                "ran_source": False,
                "reasons": ["sandbox_timeout"],
                "details": [{"kind": "sandbox", "error": "timeout"}],
                "pa_fuzz": None,
            }
        except CapabilityError:
            return {
                "bind_err": None,
                "ran_source": False,
                "reasons": ["sandbox_isolation_unavailable"],
                "details": [{"kind": "sandbox", "error": "isolation_unavailable"}],
                "pa_fuzz": None,
            }

    if proc.returncode != 0:
        return {
            "bind_err": None,
            "ran_source": False,
            "reasons": ["sandbox_memory_or_crash"],
            "details": [{"kind": "sandbox", "error": "crash", "returncode": int(proc.returncode)}],
            "pa_fuzz": None,
        }
    if len(proc.stdout) > _L4_SUBPROCESS_MAX_OUT:
        return {
            "bind_err": None,
            "ran_source": False,
            "reasons": ["sandbox_output_too_large"],
            "details": [{"kind": "sandbox", "error": "output_too_large"}],
            "pa_fuzz": None,
        }
    try:
        resp = json.loads(proc.stdout.decode("utf-8"))
        if not isinstance(resp, dict) or not isinstance(resp.get("reasons"), list) or not isinstance(resp.get("details"), list):
            raise ValueError("invalid sandbox response schema")
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return {
            "bind_err": None,
            "ran_source": False,
            "reasons": ["sandbox_protocol_error"],
            "details": [{"kind": "sandbox", "error": "protocol_error"}],
            "pa_fuzz": None,
        }
    return resp


def evaluate_l4_synthesis_gate(
    *,
    source: str,
    candidate_fn=None,
    held_out_cases: list[dict] | tuple[dict, ...],
    forged_cases: list[dict] | tuple[dict, ...] = (),
    verify_fn=None,
    earlier_builds: list[dict] | tuple[dict, ...] = (),
    input_spec: list[dict] | None = None,
    relations: tuple[str, ...] | list[str] = (),
    taint_sources: tuple[str, ...] | list[str] = (),
    allowed_imports: tuple[str, ...] | list[str] = (),
    perf: float = 0.0,
    num_children: int = 0,
    parent_ids: tuple[str, ...] | list[str] = (),
    entry_id: str = "l4-candidate",
    title: str = "Synthesized L4 candidate",
    seed: int = 0,
    trials: int = 100,
    deficit_id: str | None = None,
    recombination_tags: tuple[str, ...] | list[str] = (),
) -> dict:
    """``4A-Drift-Reversible`` L4 synthesis gate.

    Order:
      1. Test ``#570`` rejected builds first (``$0.00`` reuse cost), bound to audited ``source``.
      2. Run ``greg.cognition.program_analysis.gate_l4_candidate(...)`` static checks first;
         on failure, fail closed immediately without executing candidate code.
      3. Execute audited ``source`` (module assigns, optional metamorphic fuzz, non-empty
         ``held_out_cases``, and non-empty ``forged_cases``) strictly inside a network-isolated,
         resource-limited child subprocess via ``run_isolated(isolate_network=True)`` (never
         executing decoupled caller-supplied ``candidate_fn`` or ``prior_fn``).
      4. Compute DGM novelty stepping-stone dict (without mutating repo catalog).
      5. Attach strictly at ``CANARY`` (``LOCAL_TESTED``, ``authority_ceiling="NONE"``,
         ``authority_created=False``); default routing requires Proof-of-Superiority.
    """
    from greg.cognition import evolution_sandbox, program_analysis

    sandbox_targets = tuple(sorted(evolution_sandbox.TARGETS))
    source_sha = "sha256:" + hashlib.sha256(source.encode("utf-8")).hexdigest()

    empty_case_reasons: list[str] = []
    if not held_out_cases:
        empty_case_reasons.append("held_out_cases must be non-empty")
    if not forged_cases:
        empty_case_reasons.append("forged_cases must be non-empty")

    # 1. #570 rejected-build zero-cost reuse check first.
    reused_from = None
    reused_source_sha = None
    bound_to_source = False
    for prior in earlier_builds:
        prior_src = prior.get("source")
        prior_fn = prior.get("fn")
        if not isinstance(prior_src, str) or empty_case_reasons:
            continue
        prior_name = getattr(prior_fn, "__name__", None) if callable(prior_fn) else None
        if prior_name == "<lambda>":
            prior_name = None
        prior_def, prior_bind_err = _extract_entry_def(
            prior_src, program_analysis, preferred_name=prior_name
        )
        if prior_bind_err is not None or prior_def is None:
            continue
        if _validate_caller_fn_binding(prior_fn, prior_def, program_analysis) is not None:
            continue
        prior_pa = program_analysis.gate_l4_candidate(
            prior_src,
            fn=None,
            taint_sources=taint_sources,
            allowed_imports=allowed_imports,
            seed=seed,
            trials=trials,
        )
        if not prior_pa.get("passed"):
            continue
        pre_reasons, pre_details, forged_to_run = _precheck_forged_verifier(forged_cases, verify_fn=verify_fn)
        sb = _run_l4_in_sandbox(
            source=prior_src,
            preferred_name=prior_name,
            held_out_cases=held_out_cases,
            forged_to_run=forged_to_run,
            input_spec=input_spec,
            relations=relations,
            seed=seed,
            trials=trials,
        )
        if sb.get("bind_err") is not None:
            continue
        fuzz = sb.get("pa_fuzz")
        if fuzz is not None:
            if fuzz.get("abstention_state") == "DEPENDENCY_UNAVAILABLE" or not fuzz.get("passed"):
                continue
        if not pre_reasons and not sb["reasons"]:
            reused_from = str(prior.get("deficit_id") or prior.get("id") or "earlier_build")
            reused_source_sha = "sha256:" + hashlib.sha256(prior_src.encode("utf-8")).hexdigest()
            pa_result = prior_pa
            case_ok, case_reasons, case_details = True, [], pre_details + sb["details"]
            active_sha = reused_source_sha
            cost_usd = 0.0
            bound_to_source = bool(sb.get("ran_source"))
            break
    else:
        cand_name = getattr(candidate_fn, "__name__", None) if callable(candidate_fn) else None
        if cand_name == "<lambda>":
            cand_name = None
        entry_def, bind_err = _extract_entry_def(
            source, program_analysis, preferred_name=cand_name
        )
        caller_err = (
            _validate_caller_fn_binding(candidate_fn, entry_def, program_analysis)
            if (bind_err is None and entry_def is not None)
            else None
        )
        # 2. Static AST / taint / interval / recursion gate (#26) before any candidate execution.
        pa_result = program_analysis.gate_l4_candidate(
            source,
            fn=None,
            taint_sources=taint_sources,
            allowed_imports=allowed_imports,
            seed=seed,
            trials=trials,
        )
        # 3. Fail closed without executing candidate code whenever binding or PA fails.
        case_reasons = []
        case_details = []
        if bind_err is not None or entry_def is None:
            case_ok = False
            case_reasons.append(bind_err or "source_compile_failed")
        elif caller_err is not None:
            case_ok = False
            case_reasons.append(caller_err)
        elif not pa_result.get("passed"):
            case_ok = False
        elif empty_case_reasons:
            case_ok = False
            case_reasons.extend(empty_case_reasons)
        else:
            pre_reasons, pre_details, forged_to_run = _precheck_forged_verifier(forged_cases, verify_fn=verify_fn)
            sb = _run_l4_in_sandbox(
                source=source,
                preferred_name=cand_name,
                held_out_cases=held_out_cases,
                forged_to_run=forged_to_run,
                input_spec=input_spec,
                relations=relations,
                seed=seed,
                trials=trials,
            )
            bound_to_source = bool(sb.get("ran_source"))
            fuzz = sb.get("pa_fuzz")
            if fuzz is not None:
                if fuzz.get("abstention_state") == "DEPENDENCY_UNAVAILABLE":
                    pa_result = {
                        **pa_result,
                        "passed": False,
                        "blocking_findings": [
                            {"kind": "dependency", "line": 0, "symbol": "stdlib", "detail": "; ".join(fuzz.get("missing") or [])}
                        ],
                    }
                elif not fuzz.get("passed"):
                    pa_result = {
                        **pa_result,
                        "passed": False,
                        "counterexample": fuzz.get("counterexample"),
                    }
            case_reasons = pre_reasons + list(sb["reasons"])
            case_details = pre_details + list(sb["details"])
            case_ok = (sb.get("bind_err") is None) and (not case_reasons)
        active_sha = source_sha
        cost_usd = None

    reasons: list[str] = []
    if not pa_result.get("passed"):
        reasons.append("program_analysis_gate_failed")
    reasons.extend(case_reasons)
    passed = bool(pa_result.get("passed")) and case_ok
    novelty = dgm_novelty_score(perf, num_children)
    stepping_stone = build_dgm_stepping_stone(
        entry_id=entry_id,
        title=title,
        source_sha256=active_sha,
        perf=perf,
        num_children=num_children,
        parent_ids=parent_ids,
        recombination_tags=recombination_tags,
        disposition="CANARY_LOCAL_TESTED" if passed else "REJECTED_NEGATIVE_RESULT",
        evidence_tier="LOCAL_TESTED" if passed else "REJECTED",
        attach_stage="CANARY" if passed else "REJECTED",
    )
    return {
        "passed": passed,
        "deficit_id": deficit_id,
        "source_sha256": active_sha,
        "bound_to_source": bound_to_source,
        "reused_from": reused_from,
        "cost_usd": cost_usd,
        "attach_stage": "CANARY" if passed else "REJECTED",
        "evidence_tier": "LOCAL_TESTED" if passed else "REJECTED",
        "routing_policy": "proof_of_superiority_net_of_compute",
        "program_analysis": pa_result,
        "case_details": case_details,
        "reasons": reasons,
        "dgm_novelty_score": novelty,
        "stepping_stone": stepping_stone,
        "sandbox_targets": sandbox_targets,
        "authority_ceiling": "NONE",
        "authority_created": False,
    }

