#!/usr/bin/env python3
"""Validate Work Order YAML contracts and enforce collision-free S2..S6 file locks.

Supports both repository-wide validation (--verify-all) and PR-diff coverage
verification (--base-ref REF or --changed-files PATH [...], optionally scoped
by --branch BRANCH and --repo OWNER/REPO).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import subprocess
import sys
import tempfile
from typing import Any
import unicodedata

import yaml

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = (
    "id",
    "title",
    "milestone",
    "lane",
    "station",
    "repo",
    "base_ref",
    "branch",
    "owned_paths",
    "alchemy_checked",
    "authority_tier",
    "author_session",
    "red_team_session",
    "verifier_session",
    "product_delta",
    "acceptance_commands",
    "updated_utc",
    "expires_utc",
)
VALID_LANES = {"core", "organs", "tools", "mind", "app", "factory"}
STATION_RANK = {
    "S1": 1,
    "S2": 2,
    "S3": 3,
    "S4": 4,
    "S5": 5,
    "S6": 6,
    "DONE": 7,
}
VALID_STATIONS = set(STATION_RANK.keys())
ACTIVE_LOCK_STATIONS = {"S2", "S3", "S4", "S5", "S6"}
VALID_TIERS = {"Lightweight", "Standard", "Constitutional"}
GATE_PATH = "policy/consequence_gate.py"
# Full transitive local AST import closure of policy/consequence_gate.py
# (identity/__init__.py and identity/machine_passport.py are covered by "identity").
GATE_CLOSURE_PATHS = (
    GATE_PATH,
    "policy/__init__.py",
    "policy/engine.py",
    "compiler/__init__.py",
    "compiler/ucl_compiler.py",
    "compiler/ucl_parser.py",
    "provenance/__init__.py",
    "provenance/commit_witness.py",
    "provenance/digests.py",
    "provenance/ledger.py",
    "adapters/__init__.py",
    "adapters/contract_validation.py",
)
FOUNDER_ONLY_PATHS = (
    "constitution",
    "authority",
    "identity",
    *GATE_CLOSURE_PATHS,
    "governance/__init__.py",
    "governance/integrity/__init__.py",
    "governance/integrity/__main__.py",
    "governance/integrity/manifest.json",
    "governance/integrity/founder-keys.json",
    "contracts/capability-grant.schema.json",
    "scripts/ci/check_work_order_locks.py",
    "scripts/ci/check_station_gate.py",
    "scripts/ci/check_private_leaks.py",
    "scripts/ci/check_authority_singleton.py",
    ".github/workflows/pr-base-gate.yml",
    ".github/workflows/tier1-fast-pr.yml",
    ".github/workflows/tier2-merge-gate.yml",
    ".github/CODEOWNERS",
)
COMPILED_PYTHON_SUFFIXES = (".pyc", ".pyo", ".so", ".pyd")
CORE_CI_JUDGE_STEMS = frozenset({
    "check_work_order_locks",
    "check_station_gate",
    "check_private_leaks",
    "check_authority_singleton",
    "check_schema_refs",
    "select_tests_for_diff",
})
PROTECTED_ROOT_MODULES = (
    frozenset({"cryptography", "jsonschema", "yaml", "sitecustomize", "usercustomize"})
    | frozenset(sys.stdlib_module_names)
)
FOUNDER_ONLY_PY_PATHS = tuple(p for p in FOUNDER_ONLY_PATHS if p.endswith(".py"))
FOUNDER_KEYS_PATH = "governance/integrity/founder-keys.json"
MANIFEST_ARTIFACT_PATHS = frozenset({
    "constitution/constitution.ucl",
    "constitution/sovereignty.ucl",
    "constitution/shutdown-policy.ucl",
    "constitution/amendment-policy.ucl",
    "constitution/participant-rights.ucl",
    "authority/authority-matrix.yaml",
    "authority/legal-principals.yaml",
    "authority/reserved-matters.yaml",
    "identity/organ-registry.yaml",
    "identity/agent-registry.yaml",
    "identity/service-identities.yaml",
    GATE_PATH,
})
WATCHED_INTEGRITY_TREES = {
    "constitution": ".ucl",
    "authority": ".yaml",
    "identity": ".yaml",
}


INVISIBLE_FILLER_CHARS = frozenset({
    "\u034f",  # COMBINING GRAPHEME JOINER (Mn)
    "\u115f",  # HANGUL CHOSEONG FILLER (Lo)
    "\u1160",  # HANGUL JUNGSEONG FILLER (Lo)
    "\u17b4",  # KHMER VOWEL INHERENT AQ (Mn)
    "\u17b5",  # KHMER VOWEL INHERENT AA (Mn)
    "\u180b",  # MONGOLIAN FREE VARIATION SELECTOR ONE (Mn)
    "\u180c",  # MONGOLIAN FREE VARIATION SELECTOR TWO (Mn)
    "\u180d",  # MONGOLIAN FREE VARIATION SELECTOR THREE (Mn)
    "\u180e",  # MONGOLIAN VOWEL SEPARATOR (Cf)
    "\u180f",  # MONGOLIAN FREE VARIATION SELECTOR FOUR (Mn)
    "\u2800",  # BRAILLE PATTERN BLANK (So)
    "\u3164",  # HANGUL FILLER (Lo)
    "\uffa0",  # HALFWIDTH HANGUL FILLER (Lo)
    *(chr(cp) for cp in range(0xFE00, 0xFE10)),      # VARIATION SELECTORS (Mn)
    *(chr(cp) for cp in range(0xE0100, 0xE01F0)),    # VARIATION SELECTORS SUPPLEMENT (Mn)
})

REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*\Z", re.ASCII)
WO_ID_RE = re.compile(r"^WO-[A-Za-z0-9][A-Za-z0-9_-]*\Z", re.ASCII)
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]*\Z", re.ASCII)
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:", re.ASCII)
RFC3339_UTC_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d+))?(Z|([+-])(\d{2}):(\d{2}))\Z",
    re.ASCII,
)
BRANCH_FORBIDDEN_CHARS = frozenset("~^:?*[\\ ")


class UniqueKeySafeLoader(yaml.SafeLoader):
    """YAML SafeLoader that rejects duplicate or unhashable mapping keys."""


def _check_mapping_key(
    node: yaml.MappingNode,
    key_node: yaml.Node,
    key: Any,
    seen: dict[Any, Any],
) -> None:
    if isinstance(key, float) and math.isnan(key):
        raise yaml.constructor.ConstructorError(
            "while constructing a mapping",
            node.start_mark,
            "found NaN mapping key",
            key_node.start_mark,
        )
    try:
        hash(key)
    except TypeError as exc:
        raise yaml.constructor.ConstructorError(
            "while constructing a mapping",
            node.start_mark,
            f"found unhashable key ({exc})",
            key_node.start_mark,
        ) from None
    if key in seen:
        raise yaml.constructor.ConstructorError(
            "while constructing a mapping",
            node.start_mark,
            f"found duplicate key {key!r}",
            key_node.start_mark,
        )


def _construct_unique_mapping(
    loader: UniqueKeySafeLoader, node: yaml.MappingNode, deep: bool = False
) -> dict[Any, Any]:
    if not isinstance(node, yaml.MappingNode):
        raise yaml.constructor.ConstructorError(
            None,
            None,
            f"expected a mapping node, but found {node.id}",
            node.start_mark,
        )
    # Inspect raw pairs BEFORE flatten_mapping so multiple `<<:` merge keys and
    # pre-merge duplicate keys cannot be silently dropped by PyYAML.
    raw_seen: dict[Any, bool] = {}
    merge_count = 0
    for key_node, _ in node.value:
        if key_node.tag == "tag:yaml.org,2002:merge":
            merge_count += 1
            if merge_count > 1:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    "found multiple YAML merge ('<<') keys in mapping",
                    key_node.start_mark,
                )
            continue
        key = loader.construct_object(key_node, deep=deep)
        _check_mapping_key(node, key_node, key, raw_seen)
        raw_seen[key] = True

    loader.flatten_mapping(node)
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        _check_mapping_key(node, key_node, key, mapping)
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


def _construct_unique_set(loader: UniqueKeySafeLoader, node: yaml.MappingNode) -> set[Any]:
    mapping = _construct_unique_mapping(loader, node, deep=True)
    return set(mapping.keys())


UniqueKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)
UniqueKeySafeLoader.add_constructor(
    "tag:yaml.org,2002:set",
    _construct_unique_set,
)


def load_yaml_unique(text: str) -> Any:
    """Parse YAML text while failing closed on duplicate mapping/set keys, multiple merge keys, and NaN keys."""
    return yaml.load(text, Loader=UniqueKeySafeLoader)


def _has_control_or_surrogate(text: str) -> bool:
    return any(
        ord(ch) < 32
        or ord(ch) == 127
        or unicodedata.category(ch) in ("Cc", "Cs")
        for ch in text
    )


def _norm(path: str) -> str:
    """Normalize a path for founder-only alias detection only (NOT for ownership/diff matching)."""
    raw = str(path or "").strip().replace("\\", "/")
    stripped = raw.strip("/")
    if not stripped:
        return ""
    cleaned = [part for part in PurePosixPath(stripped).parts if part not in ("", ".")]
    return "/".join(cleaned)


def is_invalid_repo_path(path: Any) -> bool:
    """Validate a RAW repo-relative POSIX path before any normalization.

    Rejects non-strings, empty strings, leading/trailing whitespace, backslashes,
    leading '/', Windows drive prefixes (e.g. 'C:'), control chars (NUL, \\n, \\r,
    \\t, DEL, Unicode Cc), lone surrogates, and empty/'.'/'..' segments.
    """
    if not isinstance(path, str) or not path:
        return True
    if path != path.strip():
        return True
    if "\\" in path or path.startswith("/") or WINDOWS_DRIVE_RE.match(path):
        return True
    if _has_control_or_surrogate(path):
        return True
    return any(part in ("", ".", "..") for part in path.split("/"))


def is_valid_repo_slug(value: Any) -> bool:
    """Strict printable ASCII allowlist for OWNER/REPO slugs."""
    if not isinstance(value, str) or not value or not value.isascii():
        return False
    if REPO_SLUG_RE.fullmatch(value) is None:
        return False
    owner, name = value.split("/", 1)
    return owner not in (".", "..") and name not in (".", "..")


def is_valid_wo_id(value: Any) -> bool:
    """Strict printable ASCII allowlist for Work Order IDs (e.g. WO-0001, WO-0003a)."""
    return isinstance(value, str) and bool(value) and value.isascii() and WO_ID_RE.fullmatch(value) is not None


def is_valid_session_id(value: Any) -> bool:
    """Strict printable ASCII allowlist for non-empty self-declared session IDs."""
    return (
        isinstance(value, str)
        and bool(value)
        and value.isascii()
        and SESSION_ID_RE.fullmatch(value) is not None
    )


def is_valid_branch_name(value: Any) -> bool:
    """Strict printable ASCII git branch allowlist (non-empty, matches git check-ref-format --branch)."""
    if not isinstance(value, str) or not value or not value.isascii():
        return False
    if any(ord(ch) <= 32 or ord(ch) >= 127 or ch in BRANCH_FORBIDDEN_CHARS for ch in value):
        return False
    if value.startswith(("-", "/", ".")) or value.endswith(("/", ".")) or value in ("@", "HEAD"):
        return False
    if ".." in value or "@{" in value or "//" in value:
        return False
    for part in value.split("/"):
        if not part or part.startswith(".") or part.endswith(".") or part.endswith(".lock"):
            return False
    return True


def _is_nonempty_clean_str(value: Any) -> bool:
    """True iff `value` has no Cc/Cf/Cs/invisible-filler chars and >=1 visible L/N/P/S char."""
    if not isinstance(value, str) or not value:
        return False
    has_visible = False
    for ch in value:
        cat = unicodedata.category(ch)
        if ord(ch) < 32 or ord(ch) == 127 or cat in ("Cc", "Cf", "Cs") or ch in INVISIBLE_FILLER_CHARS:
            return False
        if cat[0] in ("L", "N", "P", "S") and not ch.isspace():
            has_visible = True
    return has_visible


def _norm_repo(value: Any) -> str:
    """Normalize a repository slug (OWNER/REPO) for case/invisible-insensitive collision checks."""
    return _norm_session(value)


def _norm_session(value: Any) -> str:
    """Normalize a self-declared session ID (NFKC, strip Cc/Cf/Mn/Zs/fillers, strip, casefold).

    Self-declared strings cannot cryptographically prove independent identity or
    defeat all Unicode homoglyphs; canonical allowlist checks (`is_valid_session_id`,
    `is_valid_wo_id`, `is_valid_repo_slug`) reject non-ASCII/invisible inputs outright,
    while this normalizer ensures collision checks catch case, whitespace, width,
    NFC/NFD, control/format/combining/variation-selector, and filler variants.
    """
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = "".join(
        ch for ch in text
        if unicodedata.category(ch) not in ("Cc", "Cf", "Mn", "Zs") and ch not in INVISIBLE_FILLER_CHARS
    )
    return text.strip().casefold()


def _norm_wo_id(value: Any) -> str:
    """Normalize a Work Order ID for case/whitespace/invisible-character collision checks."""
    return _norm_session(value)


def _s2_lock_expiry_issue(wo: dict[str, Any], now: datetime) -> str | None:
    """Return a description if an S2 Work Order has an invalid or expired expires_utc."""
    if str(wo.get("station") or "").strip() != "S2":
        return None
    raw_exp = wo.get("expires_utc")
    exp = parse_utc(raw_exp) if isinstance(raw_exp, str) else None
    if exp is None:
        return f"invalid expires_utc {raw_exp!r}"
    if exp < now:
        return f"expired at {raw_exp}"
    return None


def _norm_wo_path_parts(path: str) -> tuple[str, ...]:
    parts = tuple(path.split("/"))
    if parts and parts[0].casefold() == "work_orders":
        return tuple(p.casefold() for p in parts)
    return parts


def _segments_overlap(a: str, b: str) -> bool:
    """Segment-wise ancestor/equal check on pre-normalized POSIX paths (for founder-only matching)."""
    na = _norm(a)
    nb = _norm(b)
    if not na or not nb:
        return False
    ap = PurePosixPath(na).parts
    bp = PurePosixPath(nb).parts
    if ".." in ap or ".." in bp:
        return False
    return (
        (len(ap) >= len(bp) and ap[: len(bp)] == bp)
        or (len(bp) >= len(ap) and bp[: len(ap)] == ap)
    )


def resolve_repo_path_escape_and_target(repo_root: Path, rel_path: str) -> tuple[str | None, bool]:
    """Resolve symlinks for `rel_path` relative to `repo_root`.

    Returns `(resolved_repo_rel_or_none, escapes_root)`.
    Walks existing symlink segments (even dangling ones) so aliases like
    `my_pol -> policy` and `greg/link.py -> ../policy/consequence_gate.py`
    resolve to their target path. Symlinks escaping `repo_root` or raising
    OSError return `(None, True)`.
    """
    raw = str(rel_path or "")
    if not raw or "\0" in raw:
        return None, True
    try:
        root_real = Path(os.path.realpath(repo_root))
        real = Path(os.path.realpath(repo_root / raw, strict=False))
    except OSError:
        return None, True
    try:
        rel = real.relative_to(root_real).as_posix()
    except ValueError:
        return None, True
    return rel, False


def check_symlink_escape(repo_root: Path, rel_path: str) -> str | None:
    """Return an error message if `rel_path` resolves outside `repo_root`, else None."""
    _, escapes = resolve_repo_path_escape_and_target(repo_root, rel_path)
    if escapes:
        return f"SYMLINK ESCAPE REFUSED: '{rel_path}' resolves outside repository root"
    return None


def path_covered_by(changed_path: str, owned_path: str) -> bool:
    """True iff raw POSIX changed_path equals owned_path or lies under it as a path segment.

    Does NOT strip whitespace or convert backslashes. Work Order paths under
    `work_orders/` are compared case-folded to prevent case-collision hijacks.
    """
    if is_invalid_repo_path(changed_path) or is_invalid_repo_path(owned_path):
        return False
    c_parts = _norm_wo_path_parts(changed_path)
    o_parts = _norm_wo_path_parts(owned_path)
    return len(c_parts) >= len(o_parts) and c_parts[: len(o_parts)] == o_parts


def paths_overlap(a: str, b: str) -> bool:
    """True if two repo-relative paths are equal or one is a directory ancestor of the other."""
    return path_covered_by(a, b) or path_covered_by(b, a)


def shadows_gate_module(path: str) -> bool:
    """True if Python could load `path` instead of, or before, policy/consequence_gate.py.

    Covers a package of the same name, .so/.pyc/.pyd files, their __pycache__ copies and
    policy/__init__.*, in any letter case. The Gate file itself also matches.
    """
    parts = posixpath.normpath(_norm(path)).casefold().split("/")
    if parts[0] != "policy" or len(parts) < 2:
        return False
    name = parts[2] if parts[1] == "__pycache__" and len(parts) > 2 else parts[1]
    return name.split(".")[0] in {"consequence_gate", "__init__"}


def _shadows_engine_module(path: str) -> bool:
    """True if Python could load `path` instead of, or before, policy/engine.py."""
    parts = posixpath.normpath(_norm(path)).casefold().split("/")
    if parts[0] != "policy" or len(parts) < 2:
        return False
    name = parts[2] if parts[1] == "__pycache__" and len(parts) > 2 else parts[1]
    return name.split(".")[0] == "engine"


def _shadows_gate_closure_modules(path: str) -> list[str]:
    """Return Gate closure modules that Python could load `path` instead of, or before."""
    parts = posixpath.normpath(_norm(path)).casefold().split("/")
    if len(parts) < 2:
        return []
    pkg = parts[0]
    name = parts[2] if parts[1] == "__pycache__" and len(parts) > 2 else parts[1]
    stem = name.split(".")[0]
    hits: list[str] = []
    for mod_path in GATE_CLOSURE_PATHS:
        m_pkg, m_file = mod_path.split("/", 1)
        m_stem = m_file[:-3].casefold()
        if pkg == m_pkg.casefold() and stem in {m_stem, "__init__"}:
            # Parent package __init__ shadows every protected module inside pkg;
            # keep policy/sub/__init__.py excluded since len(parts) checked on parts[1].
            if stem == "__init__" and mod_path != f"{m_pkg}/__init__.py":
                continue
            hits.append(mod_path)
    return hits


def _is_compiled_python_artifact(path: str) -> bool:
    """True if normalized `path` has a `__pycache__` segment or ends in .pyc/.pyo/.so/.pyd (case-insensitive)."""
    np = _norm(path)
    if not np:
        return False
    for candidate in (np, posixpath.normpath(np)):
        parts = candidate.casefold().split("/")
        if any(part == "__pycache__" for part in parts):
            return True
        if parts and parts[-1].endswith(COMPILED_PYTHON_SUFFIXES):
            return True
    return False


def _ci_judge_script_stems(repo_root: Path | None = None) -> set[str]:
    """Return casefolded stems of all core and on-disk `scripts/ci/*.py` judge scripts."""
    stems = set(CORE_CI_JUDGE_STEMS)
    for base in (ROOT, repo_root):
        if base is None:
            continue
        ci_dir = base / "scripts/ci"
        try:
            if ci_dir.is_dir():
                for entry in ci_dir.glob("*.py"):
                    stems.add(entry.stem.casefold())
        except OSError:
            continue
    return stems


def _matched_ci_judge_dir_shadow(path: str, *, repo_root: Path | None = None) -> str | None:
    """Return judge script stem if `path` creates/modifies `scripts/ci/<stem>` or `scripts/ci/<stem>/...`."""
    np = _norm(path)
    if not np:
        return None
    judge_stems = _ci_judge_script_stems(repo_root)
    for candidate in (np, posixpath.normpath(np)):
        parts = candidate.casefold().split("/")
        if len(parts) >= 3 and parts[0] == "scripts" and parts[1] == "ci" and parts[2] in judge_stems:
            return parts[2]
    return None


def _shadows_root_dependency(path: str) -> bool:
    """True if `path` at repo root can shadow stdlib, Gate third-party libraries, or Python startup hooks."""
    np = _norm(path)
    if not np:
        return False
    for candidate in (np, posixpath.normpath(np)):
        parts = candidate.casefold().split("/")
        if not parts:
            continue
        top = parts[0]
        if len(parts) == 1:
            if top.endswith(".pth"):
                return True
            if top.endswith((".py", *COMPILED_PYTHON_SUFFIXES)) and top.split(".")[0] in PROTECTED_ROOT_MODULES:
                return True
        elif top in PROTECTED_ROOT_MODULES:
            return True
    return False


def _shadows_founder_py_modules(path: str) -> list[str]:
    """Return founder-only `.py` paths shadowed via case alias, package folder, compiled file, or `__pycache__`."""
    np = _norm(path)
    if not np:
        return []
    parts = posixpath.normpath(np).casefold().split("/")
    if len(parts) < 2:
        return []
    hits: list[str] = []
    for mod_path in FOUNDER_ONLY_PY_PATHS:
        m_dir, m_file = mod_path.rsplit("/", 1)
        dir_parts = m_dir.casefold().split("/")
        m_stem = m_file[:-3].casefold()
        if len(parts) <= len(dir_parts) or parts[: len(dir_parts)] != dir_parts:
            continue
        rest = parts[len(dir_parts) :]
        target_name = rest[1] if rest[0] == "__pycache__" and len(rest) >= 2 else rest[0]
        stem = target_name.split(".")[0]
        if stem == m_stem:
            hits.append(mod_path)
    return hits


def matched_founder_only_paths(path: str, *, repo_root: Path | None = None) -> list[str]:
    """Return founder-only paths equal to, inside, or enclosed by `path`.

    Applies Unicode `.casefold()` so mixed-case aliases (e.g., `Policy/Consequence_Gate.py`)
    are caught on all platforms, normalizes internal `..` segments via `posixpath.normpath`,
    treats repo-root selectors (`.`, `/`) as enclosing every founder-only path, blocks
    compiled/package shadows of founder-only `.py` modules (including `governance/integrity/*`
    and `scripts/ci/*`) and root-level dependency shadows (`jsonschema.py`, `yaml.py`,
    `cryptography.py`, stdlib, `sitecustomize.py`, `*.pth`), and resolves symlinks when
    `repo_root` is provided.
    """
    raw = str(path or "")
    raw_stripped = raw.strip()
    if not raw_stripped or "\0" in raw:
        return []
    np = _norm(raw)
    if not np:
        # Non-empty raw path normalizing to "" means ".", "/", "./", etc. (encloses repo root).
        return list(FOUNDER_ONLY_PATHS)

    def _collect_hits(candidate_path: str) -> None:
        cand_cf = candidate_path.casefold()
        cand_collapsed = posixpath.normpath(candidate_path)
        cand_collapsed_cf = cand_collapsed.casefold()
        if cand_collapsed_cf == ".":
            hit_set.update(FOUNDER_ONLY_PATHS)
            return
        for fp in FOUNDER_ONLY_PATHS:
            fp_cf = fp.casefold()
            if _segments_overlap(cand_cf, fp_cf) or _segments_overlap(cand_collapsed_cf, fp_cf):
                hit_set.add(fp)
        if shadows_gate_module(candidate_path):
            hit_set.add(GATE_PATH)
        if _shadows_engine_module(candidate_path):
            hit_set.add("policy/engine.py")
        hit_set.update(_shadows_gate_closure_modules(candidate_path))
        hit_set.update(_shadows_founder_py_modules(candidate_path))
        if _shadows_root_dependency(candidate_path):
            hit_set.add(GATE_PATH)

    hit_set: set[str] = set()
    np_collapsed = posixpath.normpath(np)
    _collect_hits(np)

    if repo_root is not None:
        candidate = raw if (raw and not raw.startswith("/") and ".." not in PurePosixPath(np).parts) else np_collapsed
        if candidate and not candidate.startswith(("/", "../")) and candidate != "..":
            resolved_rel, escapes = resolve_repo_path_escape_and_target(repo_root, candidate)
            if not escapes and resolved_rel is not None:
                _collect_hits(resolved_rel)

    return [fp for fp in FOUNDER_ONLY_PATHS if fp in hit_set]


def is_canonical_wo_filename(name: str) -> bool:
    """True iff `name` uses exact canonical ASCII `WO-*.yaml` casing."""
    return isinstance(name, str) and name.endswith(".yaml") and is_valid_wo_id(name[:-5])


def is_canonical_work_order_yaml_path(rel: str) -> bool:
    """True iff raw `rel` is a direct canonical `work_orders/WO-*.yaml` path."""
    if is_invalid_repo_path(rel):
        return False
    parts = rel.split("/")
    return len(parts) == 2 and parts[0] == "work_orders" and is_canonical_wo_filename(parts[1])


def is_work_order_yaml_path(rel: str) -> bool:
    """True iff raw `rel` is a direct `work_orders/WO-*.yaml` (or `.yml`) file, case-folded.

    Use strictly for collision/hijack detection; require `is_canonical_work_order_yaml_path`
    for self-cover and loading.
    """
    if is_invalid_repo_path(rel):
        return False
    parts = rel.split("/")
    if len(parts) != 2:
        return False
    parent_cf = parts[0].casefold()
    name_cf = parts[1].casefold()
    return parent_cf == "work_orders" and name_cf.startswith("wo-") and name_cf.endswith((".yaml", ".yml"))


def parse_utc(ts: str) -> datetime | None:
    """Parse strict RFC 3339 timestamp with explicit timezone (`Z` or `[+-]HH:MM`) as UTC."""
    if not ts or not isinstance(ts, str) or not ts.isascii():
        return None
    m = RFC3339_UTC_RE.fullmatch(ts)
    if m is None:
        return None
    off_h = m.group(10)
    off_m = m.group(11)
    if off_h is not None and off_m is not None:
        if not (0 <= int(off_h) <= 23 and 0 <= int(off_m) <= 59):
            return None
    try:
        dt = datetime.fromisoformat(ts[:-1] + "+00:00" if ts.endswith("Z") else ts)
        if dt.tzinfo is None or dt.utcoffset() is None:
            return None
        return dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None


def _check_work_orders_dir_root(root_dir: Path) -> None:
    """Reject case-colliding sibling directories or symlinked/non-dir `work_orders` under `root_dir`."""
    if not root_dir.exists() or not root_dir.is_dir():
        return
    for entry in sorted(root_dir.iterdir(), key=lambda x: x.name):
        name_cf = entry.name.casefold()
        if name_cf != "work_orders":
            continue
        if entry.name != "work_orders":
            raise ValueError(f"{entry.name}: case-colliding Work Orders directory refused")
        if entry.is_symlink():
            raise ValueError("work_orders: symlinked Work Orders directory refused")
        if not entry.is_dir():
            raise ValueError("work_orders: Work Orders entry must be a directory")


def _check_wo_dir_confinement(wo_dir: Path, *, repo_root: Path | None = None) -> None:
    """Reject symlinked `wo_dir`, non-canonical casing, intermediate symlink components, or sibling collisions."""
    if wo_dir.is_symlink():
        raise ValueError(f"{wo_dir.name}: symlinked Work Order directory refused")
    if wo_dir.name.casefold() == "work_orders" and wo_dir.name != "work_orders":
        raise ValueError(f"{wo_dir.name}: non-canonical Work Orders directory casing refused")
    if wo_dir.name.casefold() == "work_orders":
        _check_work_orders_dir_root(wo_dir.parent)
    if repo_root is not None:
        _check_work_orders_dir_root(repo_root)
        # Do NOT collapse `..` via os.path.abspath before walking intermediate segments:
        # otherwise `repo/sub/../work_orders` with symlinked `sub` skips the symlink check.
        root_norm_str = os.path.normpath(str(repo_root if repo_root.is_absolute() else (Path.cwd() / repo_root)))
        root_real = Path(os.path.realpath(repo_root))
        root_real_str = str(root_real)
        wo_raw_str = str(wo_dir if wo_dir.is_absolute() else os.path.join(os.getcwd(), str(wo_dir)))
        wo_parts_raw = [p for p in wo_raw_str.split(os.sep) if p not in ("", ".")]
        matched_base: Path | None = None
        rel_parts: list[str] | None = None
        for base_path, base_str in ((Path(root_norm_str), root_norm_str), (root_real, root_real_str)):
            base_parts = [p for p in base_str.split(os.sep) if p not in ("", ".")]
            if len(wo_parts_raw) >= len(base_parts) and wo_parts_raw[: len(base_parts)] == base_parts:
                matched_base = base_path
                rel_parts = wo_parts_raw[len(base_parts) :]
                break
        if matched_base is not None and rel_parts is not None:
            cur = matched_base
            for part in rel_parts:
                if part == "..":
                    raise ValueError(f"{wo_dir.name}: '..' segment in Work Orders directory path refused")
                cur = cur / part
                if cur.is_symlink():
                    raise ValueError(f"{cur.name}: symlinked path component in Work Orders directory refused")
            wo_real = Path(os.path.realpath(wo_dir))
            try:
                wo_real.relative_to(root_real)
            except ValueError:
                raise ValueError(f"{wo_dir.name}: Work Orders directory escapes repository root") from None
            if wo_dir.name.casefold() == "work_orders" and wo_real != root_real / "work_orders":
                raise ValueError(
                    f"{wo_dir.name}: Work Orders directory does not resolve to canonical repository work_orders/"
                )
        else:
            root_abs = Path(os.path.abspath(repo_root))
            wo_abs = Path(os.path.abspath(wo_dir))
            try:
                rel = wo_abs.relative_to(root_abs)
            except ValueError:
                rel = None
            if rel is not None:
                cur = root_abs
                for part in rel.parts:
                    cur = cur / part
                    if cur.is_symlink():
                        raise ValueError(f"{cur.name}: symlinked path component in Work Orders directory refused")
                wo_real = Path(os.path.realpath(wo_dir))
                try:
                    wo_real.relative_to(root_real)
                except ValueError:
                    raise ValueError(f"{wo_dir.name}: Work Orders directory escapes repository root") from None
                if wo_dir.name.casefold() == "work_orders" and wo_real != root_real / "work_orders":
                    raise ValueError(
                        f"{wo_dir.name}: Work Orders directory does not resolve to canonical repository work_orders/"
                    )


def load_work_orders(wo_dir: Path, *, repo_root: Path | None = None) -> list[tuple[Path, dict[str, Any]]]:
    items: list[tuple[Path, dict[str, Any]]] = []
    _check_wo_dir_confinement(wo_dir, repo_root=repo_root)
    if not os.path.lexists(wo_dir):
        return items
    if not wo_dir.is_dir():
        raise ValueError(f"{wo_dir.name}: Work Orders entry must be a directory")
    seen_all_cf: dict[str, str] = {}
    for p in sorted(wo_dir.iterdir(), key=lambda x: x.name):
        name_cf = p.name.casefold()
        if name_cf in seen_all_cf:
            raise ValueError(
                f"{p.name}: case-colliding Work Order entry with {seen_all_cf[name_cf]}"
            )
        seen_all_cf[name_cf] = p.name
        if not (name_cf.startswith("wo-") and name_cf.endswith((".yaml", ".yml"))):
            continue
        if p.is_symlink():
            raise ValueError(f"{p.name}: symlinked Work Order file refused")
        if not p.is_file():
            raise ValueError(f"{p.name}: Work Order entry must be a regular file")
        data = load_yaml_unique(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"{p.name}: expected YAML mapping")
        items.append((p, data))
    return items


def load_work_orders_from_git_ref(repo_root: Path, base_ref: str) -> dict[str, dict[str, Any]]:
    """Load pre-existing direct `work_orders/WO-*.yaml` mappings from `<base_ref>`."""
    # Inspect root tree (no trailing slash) to detect mode 120000 symlinked `work_orders`
    # and any case-colliding `WORK_ORDERS` sibling directory in the base ref.
    root_proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "-C",
            str(repo_root),
            "ls-tree",
            "-z",
            base_ref,
        ],
        capture_output=True,
        check=False,
    )
    if root_proc.returncode != 0:
        stderr = root_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git ls-tree -z {base_ref} failed (exit {root_proc.returncode}): {stderr}")
    root_raw = root_proc.stdout.decode("utf-8", errors="surrogateescape")
    has_wo_tree = False
    for entry in root_raw.split("\0"):
        if not entry:
            continue
        if "\t" not in entry:
            raise RuntimeError(f"unexpected git ls-tree entry for {base_ref}: {entry!r}")
        meta, name = entry.split("\t", 1)
        if name.casefold() != "work_orders":
            continue
        if name != "work_orders":
            raise RuntimeError(f"{base_ref}:{name}: case-colliding Work Orders directory refused")
        meta_parts = meta.split()
        mode = meta_parts[0] if meta_parts else ""
        obj_type = meta_parts[1] if len(meta_parts) > 1 else ""
        if mode == "120000":
            raise RuntimeError(f"{base_ref}:work_orders: symlinked Work Orders directory refused")
        if obj_type != "tree":
            raise RuntimeError(f"{base_ref}:work_orders: Work Orders entry must be a directory tree")
        has_wo_tree = True
    if not has_wo_tree:
        return {}

    # Explicitly check `work_orders` (no trailing slash) as well so symlink mode 120000 is always refused.
    wo_entry_proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "-C",
            str(repo_root),
            "ls-tree",
            "-z",
            base_ref,
            "--",
            "work_orders",
        ],
        capture_output=True,
        check=False,
    )
    if wo_entry_proc.returncode != 0:
        stderr = wo_entry_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"git ls-tree -z {base_ref} -- work_orders failed (exit {wo_entry_proc.returncode}): {stderr}"
        )
    for entry in wo_entry_proc.stdout.decode("utf-8", errors="surrogateescape").split("\0"):
        if not entry:
            continue
        if "\t" not in entry:
            raise RuntimeError(f"unexpected git ls-tree entry for {base_ref}: {entry!r}")
        meta, name = entry.split("\t", 1)
        mode = meta.split()[0] if meta.split() else ""
        if mode == "120000":
            raise RuntimeError(f"{base_ref}:{name}: symlinked Work Orders directory refused")

    proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "-C",
            str(repo_root),
            "ls-tree",
            "-z",
            base_ref,
            "--",
            "work_orders/",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"git ls-tree -z {base_ref} -- work_orders/ failed (exit {proc.returncode}): {stderr}"
        )
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    if not raw:
        return {}
    base_orders: dict[str, dict[str, Any]] = {}
    seen_base_cf: dict[str, str] = {}
    for entry in raw.split("\0"):
        if not entry:
            continue
        if "\t" not in entry:
            raise RuntimeError(f"unexpected git ls-tree entry for {base_ref}: {entry!r}")
        meta, raw_path = entry.split("\t", 1)
        path_cf = raw_path.casefold()
        if path_cf in seen_base_cf:
            raise RuntimeError(
                f"{base_ref}:{raw_path}: case-colliding Work Order path with {seen_base_cf[path_cf]}"
            )
        seen_base_cf[path_cf] = raw_path
        if not is_work_order_yaml_path(raw_path):
            continue
        meta_parts = meta.split()
        mode = meta_parts[0] if meta_parts else ""
        obj_type = meta_parts[1] if len(meta_parts) > 1 else ""
        if mode == "120000":
            raise RuntimeError(f"{base_ref}:{raw_path}: symlinked Work Order file refused")
        if obj_type != "blob":
            raise RuntimeError(f"{base_ref}:{raw_path}: Work Order entry must be a regular file blob")
        show = subprocess.run(
            ["git", "-c", "core.quotepath=false", "-C", str(repo_root), "show", f"{base_ref}:{raw_path}"],
            capture_output=True,
            check=False,
        )
        if show.returncode != 0:
            stderr = show.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"git show {base_ref}:{raw_path} failed (exit {show.returncode}): {stderr}")
        try:
            data = load_yaml_unique(show.stdout.decode("utf-8"))
        except Exception as exc:
            raise RuntimeError(f"{base_ref}:{raw_path}: failed to parse YAML: {exc}") from None
        if not isinstance(data, dict):
            raise RuntimeError(f"{base_ref}:{raw_path}: expected YAML mapping")
        base_orders[raw_path] = data
    return base_orders


def get_changed_file_statuses_raw_from_git(repo_root: Path, base_ref: str) -> list[tuple[str, str]]:
    """Return (status, raw_path) pairs from `git diff --name-status --no-renames -z <base_ref>...HEAD`.

    Preserves exact POSIX filename bytes (leading/trailing whitespace and literal backslashes)
    without calling `_norm()`. Refuses submodules: `.gitmodules` can set `ignore = all`,
    which hides them from a plain diff, and their content is never in the tree we judge.
    """
    tree = subprocess.run(
        ["git", "-c", "core.quotepath=false", "-C", str(repo_root), "ls-tree", "-r", "-z", "HEAD"],
        capture_output=True,
        check=False,
    )
    if tree.returncode != 0:
        raise RuntimeError(f"git ls-tree HEAD failed: {tree.stderr.decode('utf-8', errors='replace').strip()}")
    links = [e.split(b"\t", 1)[1].decode("utf-8", errors="replace")
             for e in tree.stdout.split(b"\0") if e.startswith(b"160000 ")]
    if links:
        raise RuntimeError(f"SUBMODULE REFUSED: gitlink entries {links!r}")
    proc = subprocess.run(
        [
            "git",
            "-c",
            "core.quotepath=false",
            "-C",
            str(repo_root),
            "diff",
            "--name-status",
            "--no-renames",
            "--ignore-submodules=none",
            "-z",
            f"{base_ref}...HEAD",
        ],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        stderr = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"git diff --name-status --no-renames -z {base_ref}...HEAD failed "
            f"(exit {proc.returncode}): {stderr}"
        )
    raw = proc.stdout.decode("utf-8", errors="surrogateescape")
    if not raw:
        return []
    tokens = raw.split("\0")
    if tokens and tokens[-1] == "":
        tokens.pop()
    if len(tokens) % 2 != 0:
        raise RuntimeError(
            f"unexpected odd token count ({len(tokens)}) from git diff --name-status --no-renames -z {base_ref}...HEAD"
        )
    pairs: list[tuple[str, str]] = []
    for i in range(0, len(tokens), 2):
        status = tokens[i].strip()
        path = tokens[i + 1]
        if path != "":
            pairs.append((status, path))
    return pairs


def get_changed_file_statuses_from_git(repo_root: Path, base_ref: str) -> list[tuple[str, str]]:
    """Return (status, raw_path) pairs from `git diff --name-status --no-renames -z <base_ref>...HEAD`."""
    return get_changed_file_statuses_raw_from_git(repo_root, base_ref)


def get_changed_files_from_git(repo_root: Path, base_ref: str) -> list[str]:
    """Return raw changed file paths from `git diff --name-only --no-renames -z <base_ref>...HEAD`."""
    return [path for _, path in get_changed_file_statuses_raw_from_git(repo_root, base_ref)]


def find_covering_work_orders(
    orders: list[tuple[Path, dict[str, Any]]],
    changed_path: str,
    *,
    allowed_stations: set[str],
    repo: str | None = None,
) -> list[tuple[Path, dict[str, Any]]]:
    """Return Work Orders in allowed_stations whose owned_paths cover changed_path."""
    matches: list[tuple[Path, dict[str, Any]]] = []
    for path, wo in orders:
        station = str(wo.get("station", "")).strip()
        if station not in allowed_stations:
            continue
        if repo is not None and _norm_repo(wo.get("repo")) != _norm_repo(repo):
            continue
        owned = wo.get("owned_paths")
        if not isinstance(owned, list) or not owned:
            continue
        if any(isinstance(op, str) and path_covered_by(changed_path, op) for op in owned):
            matches.append((path, wo))
    return matches


def check_duplicate_work_order_ids(orders: list[tuple[Path, dict[str, Any]]]) -> list[str]:
    """Validate Work Order ID canonical format and detect normalized duplicate IDs."""
    errors: list[str] = []
    seen_ids: dict[str, str] = {}
    for path, wo in orders:
        name = path.name
        if "id" not in wo:
            continue
        wid_raw = wo["id"]
        wid_norm = _norm_wo_id(wid_raw) if isinstance(wid_raw, str) else ""
        if not isinstance(wid_raw, str) or not wid_norm:
            errors.append(f"{name}: empty or invisible-only id {wid_raw!r}")
            continue
        if not is_valid_wo_id(wid_raw):
            errors.append(
                f"{name}: invalid id {wid_raw!r} (must match printable ASCII canonical pattern {WO_ID_RE.pattern})"
            )
        if wid_norm in seen_ids:
            errors.append(
                f"{name}: duplicate id {wid_raw} (normalized '{wid_norm}', also in {seen_ids[wid_norm]})"
            )
        else:
            seen_ids[wid_norm] = name
    return errors


def _validate_schema_fields(name: str, wo: dict[str, Any]) -> list[str]:
    """Validate field types and non-emptiness matching work_orders/SCHEMA.yaml."""
    errors: list[str] = []
    station_val = wo.get("station")
    is_active_station = isinstance(station_val, str) and station_val in ACTIVE_LOCK_STATIONS
    for key in ("title", "milestone", "base_ref", "product_delta"):
        if not _is_nonempty_clean_str(wo.get(key)):
            errors.append(f"{name}: '{key}' must be a non-empty string")
    branch_val = wo.get("branch")
    if not isinstance(branch_val, str):
        errors.append(f"{name}: 'branch' must be a string")
    elif branch_val == "":
        if is_active_station:
            errors.append(f"{name}: active {station_val} Work Order must declare non-empty 'branch'")
    elif not is_valid_branch_name(branch_val):
        errors.append(
            f"{name}: invalid 'branch' {branch_val!r} (must match strict printable ASCII git-ref allowlist)"
        )
    acc = wo.get("acceptance_commands")
    if not isinstance(acc, list) or not acc or not all(_is_nonempty_clean_str(x) for x in acc):
        errors.append(f"{name}: 'acceptance_commands' must be a non-empty list of non-empty strings")
    alch = wo.get("alchemy_checked")
    if not isinstance(alch, list) or not all(_is_nonempty_clean_str(x) for x in alch):
        errors.append(f"{name}: 'alchemy_checked' must be a list of non-empty strings")
    upd = wo.get("updated_utc")
    if not isinstance(upd, str) or parse_utc(upd) is None:
        errors.append(f"{name}: 'updated_utc' must be a valid RFC-3339 UTC timestamp string")
    exp = wo.get("expires_utc")
    if not isinstance(exp, str):
        errors.append(f"{name}: 'expires_utc' must be a string")
    elif exp and parse_utc(exp) is None:
        errors.append(f"{name}: 'expires_utc' must be empty (at S1) or a valid RFC-3339 UTC timestamp")
    repo_val = wo.get("repo")
    if not is_valid_repo_slug(repo_val):
        errors.append(
            f"{name}: invalid repo {repo_val!r} (must match printable ASCII OWNER/REPO allowlist)"
        )
    for skey in ("author_session", "red_team_session", "verifier_session"):
        sval = wo.get(skey)
        if not isinstance(sval, str):
            errors.append(f"{name}: '{skey}' must be a string")
        elif sval != "" and not is_valid_session_id(sval):
            errors.append(
                f"{name}: invalid {skey} {sval!r} (must be empty or match printable ASCII allowlist)"
            )
    return errors


def validate_wo_schema(
    name: str,
    wo: dict[str, Any],
    *,
    repo_root: Path | None = None,
    founder_authorized: set[str] | None = None,
) -> list[str]:
    """Validate a single Work Order mapping against SCHEMA.yaml, path safety, and active-lock invariants.

    Shared by `check_work_order_locks.py` (`--verify-all` and diff-only) and
    `check_station_gate.py` so standalone checks enforce identical fail-closed rules.
    Does NOT error on an expired (syntactically valid) S2 `expires_utc`; expiry policy
    (warn in `--verify-all`, error for diff coverage) is applied by callers.
    """
    errors: list[str] = []
    if not is_canonical_wo_filename(name):
        errors.append(f"{name}: Work Order filename must use canonical 'WO-*.yaml' casing")
    missing = [k for k in REQUIRED if k not in wo]
    if missing:
        errors.append(f"{name}: missing required fields: {', '.join(missing)}")

    if "id" in wo:
        wid_raw = wo.get("id")
        if not isinstance(wid_raw, str) or not _norm_wo_id(wid_raw):
            errors.append(f"{name}: empty or invisible-only id {wid_raw!r}")
        elif not is_valid_wo_id(wid_raw):
            errors.append(
                f"{name}: invalid id {wid_raw!r} (must match printable ASCII canonical pattern {WO_ID_RE.pattern})"
            )

    lane = wo.get("lane")
    if "lane" in wo and (not isinstance(lane, str) or lane not in VALID_LANES):
        errors.append(f"{name}: invalid lane {lane!r}")
    station = wo.get("station")
    station_valid = isinstance(station, str) and station in VALID_STATIONS
    if "station" in wo and not station_valid:
        errors.append(f"{name}: invalid station {station!r}")
    tier = wo.get("authority_tier")
    tier_valid = isinstance(tier, str) and tier in VALID_TIERS
    if "authority_tier" in wo and not tier_valid:
        errors.append(f"{name}: invalid authority_tier {tier!r}")

    errors.extend(_validate_schema_fields(name, wo))

    owned = wo.get("owned_paths")
    if "owned_paths" in wo:
        if not isinstance(owned, list) or not all(isinstance(x, str) for x in owned):
            errors.append(f"{name}: owned_paths must be a list of strings")
        else:
            bad_paths = [op for op in owned if is_invalid_repo_path(op)]
            if bad_paths:
                errors.append(
                    f"{name}: {station if isinstance(station, str) else '<unknown>'} Work Order has invalid owned_paths entries: {bad_paths!r}"
                )
            if repo_root is not None:
                for op in owned:
                    if not is_invalid_repo_path(op):
                        esc = check_symlink_escape(repo_root, op)
                        if esc:
                            errors.append(f"{name}: {esc}")
            for op in owned:
                if not is_invalid_repo_path(op):
                    if _is_compiled_python_artifact(op):
                        errors.append(
                            f"{name}: COMPILED PYTHON ARTIFACT REFUSED: '{op}' "
                            "(__pycache__, .pyc, .pyo, .so, and .pyd paths are forbidden)"
                        )
                    ci_dir_hit = _matched_ci_judge_dir_shadow(op, repo_root=repo_root)
                    if ci_dir_hit:
                        errors.append(
                            f"{name}: CI JUDGE SHADOW DIRECTORY REFUSED: '{op}' "
                            f"shadows 'scripts/ci/{ci_dir_hit}.py'"
                        )
                fo_hits = matched_founder_only_paths(op, repo_root=repo_root)
                norm_op = _norm_repo_path(op) if "_norm_repo_path" in globals() else posixpath.normpath(op.replace("\\", "/"))
                if fo_hits and norm_op not in (founder_authorized or set()):
                    errors.append(
                        f"{name}: {_founder_refusal_guidance(op, fo_hits, verb='touches or encloses protected path(s)')}"
                    )
            if station_valid and station in ACTIVE_LOCK_STATIONS and not owned:
                errors.append(
                    f"{name}: active {station} Work Order must declare valid non-empty "
                    f"owned_paths (invalid: {bad_paths!r})"
                )

    if station_valid and station in ACTIVE_LOCK_STATIONS:
        if not _norm_session(wo.get("author_session")):
            errors.append(f"{name}: active {station} Work Order must declare author_session")
        exp_raw = wo.get("expires_utc")
        if "expires_utc" in wo and (not isinstance(exp_raw, str) or parse_utc(exp_raw) is None):
            errors.append(f"{name}: active {station} Work Order has invalid expires_utc {exp_raw!r}")
    return errors


def validate_work_orders(
    wo_dir: Path,
    now: datetime | None = None,
    *,
    repo_root: Path | None = None,
    founder_authorized: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) across all Work Order YAML files."""
    now = now or datetime.now(timezone.utc)
    effective_root = repo_root if repo_root is not None else (wo_dir.parent if wo_dir.name == "work_orders" else None)
    errors: list[str] = []
    warnings: list[str] = []
    active_locks: list[tuple[str, str, list[str]]] = []

    try:
        orders = load_work_orders(wo_dir, repo_root=effective_root)
    except Exception as exc:
        return [f"parse error: {exc}"], []

    errors.extend(check_duplicate_work_order_ids(orders))

    for path, wo in orders:
        name = path.name
        errors.extend(validate_wo_schema(name, wo, repo_root=effective_root, founder_authorized=founder_authorized))
        missing = [k for k in REQUIRED if k not in wo]
        if missing:
            continue
        owned = wo["owned_paths"]
        if not isinstance(owned, list) or not all(isinstance(x, str) for x in owned):
            continue
        wid_raw = wo["id"]
        wid_display = (wid_raw.strip() if isinstance(wid_raw, str) else "") or name
        station = wo["station"]
        if isinstance(station, str) and station in ACTIVE_LOCK_STATIONS:
            exp_raw = wo["expires_utc"]
            exp = parse_utc(exp_raw) if isinstance(exp_raw, str) else None
            if station == "S2":
                if exp is not None and exp < now:
                    warnings.append(
                        f"{name}: S2 lock EXPIRED at {exp_raw} "
                        "(lock retained until explicitly released; ineligible to cover new PR diffs)"
                    )
                # Expired or invalid-expiry S2 WOs still hold pairwise lock collisions until explicitly released.
                active_locks.append((wid_display, _norm_repo(wo["repo"]), owned))
            else:
                # S3..S6 remain locked regardless of expires_utc so unmerged PRs cannot lose locks in review/merge.
                if exp is not None and exp < now:
                    warnings.append(
                        f"{name}: {station} lock past expires_utc ({exp_raw}); lock retained while unmerged"
                    )
                active_locks.append((wid_display, _norm_repo(wo["repo"]), owned))

    # Pairwise overlap check among active S2..S6 locks per normalized repository
    for i in range(len(active_locks)):
        id_a, repo_a, paths_a = active_locks[i]
        for j in range(i + 1, len(active_locks)):
            id_b, repo_b, paths_b = active_locks[j]
            if repo_a != repo_b:
                continue
            for pa in paths_a:
                for pb in paths_b:
                    if paths_overlap(pa, pb):
                        errors.append(
                            f"LOCK COLLISION in {repo_a}: {id_a} ('{pa}') overlaps {id_b} ('{pb}')"
                        )
    return errors, warnings


def check_base_work_order_protection(
    base_orders: dict[str, dict[str, Any]] | None,
    rel: str,
    *,
    branch_clean: str | None,
    repo: str | None = None,
    now: datetime | None = None,
    deleted: bool = False,
) -> list[str]:
    """Refuse deleting any base-ref Work Order, or changing an active one from another branch.

    `repo` and `now` are accepted for existing callers and deliberately ignored: an order for
    another repository, or an expired lock, is protected like any other.
    """
    if not base_orders:
        return []
    rel_cf = rel.casefold()
    matched_key = next((k for k in base_orders if k.casefold() == rel_cf), None)
    if matched_key is None:
        return []
    if matched_key != rel:
        return [
            f"BASE WORK ORDER CASE COLLISION: '{rel}' case-collides with base-ref Work Order '{matched_key}'"
        ]
    base_wo = base_orders[matched_key]
    base_station = str(base_wo.get("station") or "").strip()
    base_branch = base_wo.get("branch") if isinstance(base_wo.get("branch"), str) else ""
    base_id = str(base_wo.get("id") or PurePosixPath(rel).name)
    if base_station in ACTIVE_LOCK_STATIONS and branch_clean is not None and base_branch != branch_clean:
        # Expired S2 WOs retain base-ref lock protection until explicitly released.
        return [
            f"BASE WORK ORDER LOCK COLLISION: '{rel}' belonged to active {base_station} {base_id} "
            f"on branch '{base_branch or '<empty>'}' in base ref (PR branch is '{branch_clean}'); "
            "cannot modify, delete, or reassign it from another branch"
        ]
    if deleted:
        return [f"WORK ORDER DELETION REFUSED: '{rel}' ({base_id}) is a record; set station DONE instead"]
    return []


def is_own_release(
    base_orders: dict[str, dict[str, Any]] | None,
    wo: dict[str, Any] | None,
    rel: str,
    *,
    branch_clean: str | None,
) -> bool:
    """True when the owning branch only releases its own base-ref lock (to DONE, or back to S1).

    A released order is no longer active, so it cannot cover the edit that releases it. The
    base copy decides who owns the lock, and the scope must not change on the way out.
    """
    base_wo = (base_orders or {}).get(rel)
    if base_wo is None or wo is None or branch_clean is None:
        return False
    return (
        base_wo.get("station") in ACTIVE_LOCK_STATIONS
        and base_wo.get("branch") == branch_clean
        and wo.get("station") in {"S1", "DONE"}
        and all(wo.get(k) == base_wo.get(k) for k in ("id", "repo", "branch", "owned_paths", "authority_tier"))
    )


def check_base_lock_overlap(
    orders: list[tuple[Path, dict[str, Any]]],
    base_orders: dict[str, dict[str, Any]] | None,
    *,
    branch_clean: str | None,
) -> list[str]:
    """Refuse this branch's active orders where they overlap another branch's lock on the base.

    A merge ref can be older than the base, so the PR tree alone does not show every lock.
    """
    errors: list[str] = []
    if branch_clean is None:
        return errors
    for path, wo in orders:
        if wo.get("station") not in ACTIVE_LOCK_STATIONS or wo.get("branch") != branch_clean:
            continue
        for key, base_wo in (base_orders or {}).items():
            if (
                base_wo.get("station") not in ACTIVE_LOCK_STATIONS
                or base_wo.get("branch") == branch_clean
                or _norm_repo(base_wo.get("repo")) != _norm_repo(wo.get("repo"))
            ):
                continue
            for pa in wo.get("owned_paths") or []:
                for pb in base_wo.get("owned_paths") or []:
                    if isinstance(pa, str) and isinstance(pb, str) and paths_overlap(pa, pb):
                        errors.append(
                            f"BASE LOCK COLLISION: {path.name} ('{pa}') overlaps {base_wo.get('id') or key} "
                            f"('{pb}'), active on the base ref for branch '{base_wo.get('branch')}'"
                        )
    return errors


def collect_work_order_founder_paths(wo_dir: Path, repo_root: Path | None) -> list[str]:
    """Return unique valid owned_paths entries across Work Orders that touch founder-only paths."""
    try:
        orders = load_work_orders(wo_dir, repo_root=repo_root)
    except Exception:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for _, wo in orders:
        owned = wo.get("owned_paths")
        if not isinstance(owned, list):
            continue
        for op in owned:
            if not isinstance(op, str) or is_invalid_repo_path(op) or op in seen:
                continue
            if matched_founder_only_paths(op, repo_root=repo_root):
                seen.add(op)
                out.append(op)
    return out


def _is_integrity_authorizable_path(path: str) -> bool:
    """True iff `python -m governance.integrity authorize` accepts `path`."""
    norm = posixpath.normpath(_norm(path))
    if norm in MANIFEST_ARTIFACT_PATHS:
        return True
    if norm in WATCHED_INTEGRITY_TREES:
        return True
    parts = norm.split("/")
    if len(parts) == 2 and parts[0] in WATCHED_INTEGRITY_TREES and parts[1].endswith(WATCHED_INTEGRITY_TREES[parts[0]]):
        return True
    return False


def _founder_refusal_guidance(rel: str, fo_hits: list[str], *, verb: str = "touches or shadows") -> str:
    """Return an accurate founder-only refusal message matching what integrity commands actually accept."""
    norm = posixpath.normpath(_norm(rel))
    if norm == FOUNDER_KEYS_PATH:
        return (
            f"FOUNDER-ONLY PATH REFUSED: '{rel}' {verb} {fo_hits}; it needs a founder signature "
            "(note: `python -m governance.integrity authorize` refuses founder-keys.json. "
            "For initial genesis enrollment, commit directly with founder override or set repo variable "
            "FOUNDER_GENESIS_KEY_ID=<ed25519:...> matching `python -m governance.integrity enroll`; "
            "for later rotations, append a signed INTEGRITY_KEYS record via `python -m governance.integrity keys`)"
        )
    if _is_integrity_authorizable_path(rel):
        return (
            f"FOUNDER-ONLY PATH REFUSED: '{rel}' {verb} {fo_hits}; it needs a founder signature "
            "over its exact bytes that verifies with the base ref's keys (python -m governance.integrity authorize)"
        )
    return (
        f"FOUNDER-ONLY PATH REFUSED: '{rel}' {verb} {fo_hits}; it needs a founder signature or direct founder merge "
        "(note: `python -m governance.integrity authorize` refuses non-manifest/non-watched paths; "
        "Alfonso must review and merge this path directly because record v1 has no authorize route for it)"
    )


def _load_json_no_dups(raw: bytes) -> Any:
    """Parse JSON while rejecting duplicate object keys."""
    def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in items:
            if k in out:
                raise ValueError(f"duplicate JSON key {k!r}")
            out[k] = v
        return out

    return json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs)


def founder_authorized_paths(
    repo_root: Path,
    base_ref: str,
    changed: list[str],
    *,
    extra_paths: list[str] | None = None,
) -> set[str]:
    """Return founder-only paths whose exact HEAD bytes carry verified founder authorization.

    Nothing the PR writes can authorize itself: the baseline and the founder public keys
    are read from the base ref, and the verifier is `governance.integrity` beside this
    script. Only the signed records come from the PR, and they must extend the base's.
    `extra_paths` lets `--verify-all` validate current tree bytes for merged historical
    Work Orders whose `owned_paths` touch founder-only files.
    """
    changed_set = set(changed)
    wanted = [
        p
        for p in dict.fromkeys([*changed, *(extra_paths or ())])
        if matched_founder_only_paths(p, repo_root=repo_root)
    ]
    if not wanted:
        return set()
    if str(ROOT) not in sys.path:
        sys.path.append(str(ROOT))
    from governance import integrity

    def blob(ref: str, path: str) -> bytes:
        proc = subprocess.run(["git", "-C", str(repo_root), "cat-file", "blob", f"{ref}:{path}"],
                              capture_output=True, check=False)
        if proc.returncode != 0:
            raise ValueError(f"{ref}:{path} is not readable")
        return proc.stdout

    try:
        with tempfile.TemporaryDirectory() as base_dir:
            for record in integrity.RECORD_FILES:
                target = Path(base_dir) / record
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob(base_ref, record))
            manifest = integrity.load_manifest(base_dir)
            keys = integrity.load_founder_keys(base_dir)
            before = integrity.load_authorizations(base_dir)
            before_keys_raw = _load_json_no_dups(blob(base_ref, integrity.FOUNDER_KEYS))
        after = integrity.authorizations_from(_load_json_no_dups(blob("HEAD", integrity.AUTHORIZATIONS)))
        if after[: len(before)] != before:
            raise ValueError("the authorization record was rewritten instead of extended")
        state = integrity.authorized_state(manifest, keys, after)
    except ValueError as exc:  # IntegrityRecordError and JSON errors are ValueErrors
        print(f"NOTE: no founder authorization verifies ({exc})")
        return set()
    authorized: set[str] = set()
    for path in wanted:
        entry = subprocess.run(["git", "-C", str(repo_root), "ls-tree", "-z", "HEAD", "--", path],
                               capture_output=True, check=False).stdout
        # A signature covers the bytes of a regular file, never a symlink or a deletion.
        if not entry.startswith((b"100644 ", b"100755 ")):
            continue
        if path == integrity.FOUNDER_KEYS:
            try:
                before_raw_bytes = blob(base_ref, integrity.FOUNDER_KEYS)
                after_raw_bytes = blob("HEAD", integrity.FOUNDER_KEYS)
                after_keys_raw = _load_json_no_dups(after_raw_bytes)
                integrity.founder_keys_from(after_keys_raw)
                if (
                    set(after_keys_raw) != set(before_keys_raw)
                    or after_keys_raw.get("version") != before_keys_raw.get("version")
                    or after_keys_raw.get("purpose") != before_keys_raw.get("purpose")
                ):
                    raise ValueError("founder-keys.json metadata or keys schema changed")
                before_genesis = before_keys_raw["genesis"]
                after_genesis = after_keys_raw["genesis"]
                before_changes = before_keys_raw["changes"]
                after_changes = after_keys_raw["changes"]
                if after_genesis != before_genesis:
                    if not before_genesis and not before_changes and len(after_genesis) == 1 and not after_changes:
                        enrolled_kid = integrity.key_id(after_genesis[0]["public_key"])
                        expected_kid = os.environ.get("FOUNDER_GENESIS_KEY_ID", "").strip()
                        if expected_kid and enrolled_kid == expected_kid:
                            authorized.add(path)
                            continue
                        if expected_kid:
                            raise ValueError(
                                f"founder-keys.json genesis key_id {enrolled_kid} does not match "
                                f"FOUNDER_GENESIS_KEY_ID {expected_kid}"
                            )
                        raise ValueError(
                            "founder-keys.json initial genesis enrollment requires founder commit/override "
                            "or repo variable FOUNDER_GENESIS_KEY_ID matching the single enrolled key_id "
                            f"({enrolled_kid})"
                        )
                    raise ValueError("founder-keys.json genesis was modified")
                if after_changes[: len(before_changes)] != before_changes:
                    raise ValueError("founder-keys.json changes log was rewritten instead of extended")
                if path in changed_set and len(after_changes) <= len(before_changes):
                    raise ValueError("founder-keys.json changed without appending a signed INTEGRITY_KEYS record")
                if len(after_changes) > 0:
                    authorized.add(path)
                elif path not in changed_set and before_genesis and after_raw_bytes == before_raw_bytes:
                    authorized.add(path)
            except ValueError as exc:
                print(f"NOTE: founder-keys.json change refused ({exc})")
            continue
        if state.counts.get(path) and hashlib.sha256(blob("HEAD", path)).hexdigest() == state.digests[path]:
            authorized.add(path)
    return authorized


def check_founder_only_diff(rel: str, fo_hits: list[str], founder_authorized: set[str] | None) -> list[str]:
    """Refuse a founder-only path unless its new bytes carry a verified founder signature.

    Station and session names are self-declared text, so they never unlock these paths.
    """
    if rel in (founder_authorized or set()):
        return []
    return [_founder_refusal_guidance(rel, fo_hits)]


def validate_new_work_order_self_cover(
    wo_dir: Path,
    orders: list[tuple[Path, dict[str, Any]]],
    rel: str,
    *,
    branch_clean: str | None,
    repo: str | None,
    now: datetime,
    repo_root: Path | None = None,
    founder_authorized: set[str] | None = None,
) -> tuple[list[str], list[str], tuple[Path, dict[str, Any]] | None]:
    """Validate a newly added (`A`) canonical `work_orders/WO-*.yaml` as self-covering."""
    if is_invalid_repo_path(rel):
        return [f"INVALID WORK ORDER PATH: {rel!r}"], [], None
    parts = rel.split("/")
    if len(parts) != 2 or parts[0] != "work_orders" or not is_canonical_wo_filename(parts[1]):
        return [
            f"{rel}: Work Order path must use canonical 'work_orders/WO-*.yaml' casing"
        ], [], None
    name = parts[1]
    name_cf = name.casefold()
    effective_root = repo_root if repo_root is not None else (wo_dir.parent if wo_dir.name == "work_orders" else None)
    try:
        _check_wo_dir_confinement(wo_dir, repo_root=effective_root)
    except ValueError as exc:
        return [f"{rel}: {exc}"], [], None
    if effective_root is not None:
        esc = check_symlink_escape(effective_root, rel)
        if esc:
            return [f"{name}: {esc}"], [], None
        if (effective_root / rel).is_symlink():
            return [f"{name}: SYMLINK WORK ORDER REFUSED: '{rel}' must be a regular file, not a symlink"], [], None
    target = wo_dir / name
    if target.is_symlink():
        return [f"{name}: SYMLINK WORK ORDER REFUSED: '{rel}' must be a regular file, not a symlink"], [], None
    if not target.is_file():
        return [f"UNOWNED DIFF FILE: newly added '{rel}' not found under {wo_dir}"], [], None
    errs, warns = validate_work_orders(wo_dir, now=now, repo_root=effective_root, founder_authorized=founder_authorized)
    match = next(((p, wo) for p, wo in orders if p.name == name), None)
    if match is None:
        return errs or [f"parse error: failed to load newly added '{rel}'"], warns, None
    _, wo = match
    wid_raw = wo.get("id")
    wid_norm = _norm_wo_id(wid_raw) if isinstance(wid_raw, str) else ""
    wid_display = (wid_raw.strip() if isinstance(wid_raw, str) else "") or name
    relevant_errs: list[str] = []

    def _add_err(msg: str) -> None:
        if msg not in relevant_errs:
            relevant_errs.append(msg)

    also_marker = f"(also in {name})"
    for e in errs:
        if e.startswith(f"{name}:") or e.startswith("parse error:") or also_marker in e:
            _add_err(e)
    relevant_warns = [w for w in warns if w.startswith(f"{name}:")]

    # Direct normalized duplicate-ID collision check independent of sort order or regex formatting.
    if wid_norm:
        for other_path, other_wo in orders:
            if other_path.name.casefold() == name_cf:
                continue
            other_wid_norm = _norm_wo_id(other_wo.get("id")) if isinstance(other_wo.get("id"), str) else ""
            if other_wid_norm and other_wid_norm == wid_norm:
                _add_err(
                    f"{name}: duplicate id {wid_raw!r} (normalized '{wid_norm}', also in {other_path.name})"
                )

    wo_station = str(wo.get("station") or "").strip()
    wo_repo_norm = _norm_repo(wo.get("repo"))
    wo_owned = wo.get("owned_paths") if isinstance(wo.get("owned_paths"), list) else []

    # Direct pairwise lock-collision check for this WO against every other active S2..S6 WO.
    if wo_station in ACTIVE_LOCK_STATIONS and wo_repo_norm:
        for other_path, other_wo in orders:
            if other_path.name.casefold() == name_cf:
                continue
            other_station = str(other_wo.get("station") or "").strip()
            if other_station not in ACTIVE_LOCK_STATIONS:
                continue
            if _norm_repo(other_wo.get("repo")) != wo_repo_norm:
                continue
            other_owned = other_wo.get("owned_paths") if isinstance(other_wo.get("owned_paths"), list) else []
            other_id = str(other_wo.get("id") or other_path.name)
            for pa in wo_owned:
                if not isinstance(pa, str):
                    continue
                for pb in other_owned:
                    if isinstance(pb, str) and paths_overlap(pa, pb):
                        _add_err(
                            f"LOCK COLLISION in {wo_repo_norm}: {wid_display} ('{pa}') overlaps {other_id} ('{pb}')"
                        )

    if wo_station == "S2":
        exp_issue = _s2_lock_expiry_issue(wo, now)
        if exp_issue:
            _add_err(f"EXPIRED S2 WORK ORDER: '{rel}' ({wid_display}) is {exp_issue}; renew or release lock")

    if repo is not None and _norm_repo(wo.get("repo")) != _norm_repo(repo):
        # Allow multi-repo backlog stubs only at S1; active S2..S6 locks must match --repo.
        if wo_station in ACTIVE_LOCK_STATIONS:
            _add_err(
                f"{name}: newly added active Work Order repo '{wo.get('repo')}' does not match '{repo}'"
            )
    if branch_clean is not None and wo_station in ACTIVE_LOCK_STATIONS:
        wo_branch = wo.get("branch") if isinstance(wo.get("branch"), str) else ""
        if wo_branch != branch_clean:
            _add_err(
                f"{name}: newly added active Work Order branch '{wo_branch or '<empty>'}' "
                f"does not match PR branch '{branch_clean}'"
            )
    # Ensure no *other* branch already actively locks this exact (case-folded) file path.
    covering = find_covering_work_orders(
        [(p, o) for p, o in orders if p.name.casefold() != name_cf],
        rel,
        allowed_stations=ACTIVE_LOCK_STATIONS,
        repo=repo,
    )
    for p, o in covering:
        o_branch = o.get("branch") if isinstance(o.get("branch"), str) else ""
        o_station = str(o.get("station") or "").strip()
        o_id = str(o.get("id") or p.name)
        if branch_clean is not None and o_branch != branch_clean:
            exp_note = ""
            if o_station == "S2":
                exp_issue = _s2_lock_expiry_issue(o, now)
                if exp_issue:
                    exp_note = f" ({exp_issue}; lock retained until explicitly released)"
            _add_err(
                f"BRANCH LOCK COLLISION: '{rel}' is actively locked at {o_station} by {o_id} "
                f"on branch '{o_branch or '<empty>'}' (PR branch is '{branch_clean}'){exp_note}"
            )
    return relevant_errs, relevant_warns, match


def _inspect_diff_path_security(
    effective_root: Path | None,
    rel: str,
    raw_candidates: list[str],
    typechanged_files: set[str],
) -> tuple[list[str], list[str]]:
    """Return (security_errors, founder_only_hits) for a changed raw POSIX path."""
    if is_invalid_repo_path(rel):
        return [f"INVALID DIFF PATH: {rel!r}"], []

    errors: list[str] = []
    fo_hits_set: set[str] = set()
    candidates = raw_candidates or [rel]
    symlink_fo_hit = False

    for raw_rel in candidates:
        if is_invalid_repo_path(raw_rel):
            errors.append(f"INVALID DIFF PATH: {raw_rel!r}")
            continue
        is_sym = False
        if effective_root is not None:
            esc = check_symlink_escape(effective_root, raw_rel)
            if esc:
                errors.append(esc)
                continue
            try:
                is_sym = (effective_root / raw_rel).is_symlink()
            except OSError as exc:
                errors.append(f"UNREADABLE PATH: '{rel}' ({type(exc).__name__})")
                continue
        if _is_compiled_python_artifact(raw_rel):
            errors.append(
                f"COMPILED PYTHON ARTIFACT REFUSED: '{rel}' "
                "(__pycache__, .pyc, .pyo, .so, and .pyd files are forbidden in PR diffs)"
            )
        ci_dir_hit = _matched_ci_judge_dir_shadow(raw_rel, repo_root=effective_root)
        if ci_dir_hit:
            errors.append(
                f"CI JUDGE SHADOW DIRECTORY REFUSED: '{rel}' shadows 'scripts/ci/{ci_dir_hit}.py'"
            )
        if effective_root is not None:
            resolved_rel, escapes = resolve_repo_path_escape_and_target(effective_root, raw_rel)
            if not escapes and resolved_rel is not None:
                if _is_compiled_python_artifact(resolved_rel) and not _is_compiled_python_artifact(raw_rel):
                    errors.append(
                        f"COMPILED PYTHON ARTIFACT REFUSED: symlink '{rel}' targets '{resolved_rel}' "
                        "(__pycache__, .pyc, .pyo, .so, and .pyd files are forbidden in PR diffs)"
                    )
                res_ci_dir = _matched_ci_judge_dir_shadow(resolved_rel, repo_root=effective_root)
                if res_ci_dir and res_ci_dir != ci_dir_hit:
                    errors.append(
                        f"CI JUDGE SHADOW DIRECTORY REFUSED: symlink '{rel}' targets '{resolved_rel}', "
                        f"shadowing 'scripts/ci/{res_ci_dir}.py'"
                    )
        hits = matched_founder_only_paths(raw_rel, repo_root=effective_root)
        if hits:
            fo_hits_set.update(hits)
            if is_sym:
                symlink_fo_hit = True
        elif rel in typechanged_files and is_sym:
            # Check resolved target explicitly for typechange symlink replacements.
            resolved_rel, escapes = resolve_repo_path_escape_and_target(effective_root, raw_rel) if effective_root else (None, False)
            if escapes:
                errors.append(f"SYMLINK ESCAPE REFUSED: '{rel}' resolves outside repository root")
            elif resolved_rel is not None:
                res_hits = matched_founder_only_paths(resolved_rel, repo_root=effective_root)
                if res_hits:
                    fo_hits_set.update(res_hits)
                    symlink_fo_hit = True

    ordered_fo = [fp for fp in FOUNDER_ONLY_PATHS if fp in fo_hits_set]
    if symlink_fo_hit:
        errors.append(
            f"FOUNDER-ONLY PATH REFUSED: symlink '{rel}' targets or encloses protected path(s) {ordered_fo}"
        )
    return errors, ordered_fo


def validate_diff_coverage(
    wo_dir: Path,
    changed_files: list[str],
    *,
    branch: str | None = None,
    repo: str | None = None,
    now: datetime | None = None,
    added_files: set[str] | None = None,
    repo_root: Path | None = None,
    base_orders: dict[str, dict[str, Any]] | None = None,
    typechanged_files: set[str] | None = None,
    raw_paths_by_norm: dict[str, list[str]] | None = None,
    founder_authorized: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Verify every changed file is owned by an active/claimed Work Order (S2..S6).

    S1 Work Orders and empty owned_paths never cover code diffs. Newly added (`A`)
    schema-valid, non-colliding regular-file `work_orders/WO-*.yaml` files are
    self-covering when `added_files` is provided. Pre-existing active Work Orders
    loaded from `base_ref` (`base_orders`) cannot be modified, deleted, or evicted
    from another branch; the owning branch may release its own. Founder-only paths
    (case-insensitive, symlink-resolved, and anything that shadows the Gate) are refused
    unless they are in `founder_authorized`.
    """
    now = now or datetime.now(timezone.utc)
    effective_root = repo_root if repo_root is not None else (wo_dir.parent if wo_dir.name == "work_orders" else None)
    errors: list[str] = []
    warnings: list[str] = []
    raw_files = sorted(set(changed_files))
    if not raw_files:
        return errors, warnings

    try:
        orders = load_work_orders(wo_dir, repo_root=effective_root)
    except Exception as exc:
        return [f"parse error: {exc}"], []

    errors.extend(check_duplicate_work_order_ids(orders))

    branch_clean = (branch.strip() or None) if branch is not None else None
    errors.extend(check_base_lock_overlap(orders, base_orders, branch_clean=branch_clean))
    added_raw = set(added_files) if added_files is not None else set()
    tc_raw = set(typechanged_files) if typechanged_files is not None else set()
    validated_schema_paths: set[Path] = set()

    for rel in raw_files:
        raw_candidates = raw_paths_by_norm.get(rel, [rel]) if raw_paths_by_norm else [rel]
        sec_errs, fo_hits = _inspect_diff_path_security(effective_root, rel, raw_candidates, tc_raw)
        if sec_errs:
            errors.extend(sec_errs)
            continue

        if fo_hits:
            for target in dict.fromkeys([rel, *fo_hits]):
                for path, wo in find_covering_work_orders(
                    orders, target, allowed_stations=ACTIVE_LOCK_STATIONS | {"DONE"}, repo=repo
                ):
                    if path not in validated_schema_paths:
                        errors.extend(
                            validate_wo_schema(
                                path.name, wo, repo_root=effective_root, founder_authorized=founder_authorized
                            )
                        )
                        validated_schema_paths.add(path)
            fo_errs = check_founder_only_diff(rel, fo_hits, founder_authorized)
            if fo_errs:
                errors.extend(fo_errs)
                continue

        base_errs = check_base_work_order_protection(
            base_orders, rel, branch_clean=branch_clean, deleted=not (wo_dir / rel.split("/")[-1]).is_file()
        )
        if base_errs:
            errors.extend(base_errs)
            continue

        rel_parts = rel.split("/")
        if rel_parts and rel_parts[0].casefold() == "work_orders" and rel_parts[0] != "work_orders":
            errors.append(
                f"NON-CANONICAL WORK ORDERS PATH: '{rel}' must use canonical 'work_orders/' directory casing"
            )
            continue

        if rel in added_raw and is_work_order_yaml_path(rel):
            sc_errs, sc_warns, _ = validate_new_work_order_self_cover(
                wo_dir, orders, rel, branch_clean=branch_clean, repo=repo, now=now, repo_root=effective_root, founder_authorized=founder_authorized
            )
            errors.extend(sc_errs)
            warnings.extend(sc_warns)
            continue

        own = next((wo for p, wo in orders if f"work_orders/{p.name}" == rel), None)
        if is_own_release(base_orders, own, rel, branch_clean=branch_clean):
            errors.extend(validate_wo_schema(PurePosixPath(rel).name, own, repo_root=effective_root, founder_authorized=founder_authorized))
            continue

        if is_work_order_yaml_path(rel) and not is_canonical_work_order_yaml_path(rel):
            errors.append(
                f"NON-CANONICAL WORK ORDER PATH: '{rel}' must use canonical 'work_orders/WO-*.yaml' casing"
            )
            continue

        covering = find_covering_work_orders(
            orders, rel, allowed_stations=ACTIVE_LOCK_STATIONS, repo=repo
        )
        if not covering:
            errors.append(
                f"UNOWNED DIFF FILE: '{rel}' is not covered by owned_paths of any active/claimed Work Order (S2..S6)"
            )
            continue

        for path, wo in covering:
            if path not in validated_schema_paths:
                errors.extend(validate_wo_schema(path.name, wo, repo_root=effective_root, founder_authorized=founder_authorized))
                validated_schema_paths.add(path)

        if branch_clean:
            matching_branch: list[str] = []
            expired_same_branch = False
            other_branches: list[str] = []
            for path, wo in covering:
                wid = str(wo.get("id") or path.name)
                wo_branch = wo.get("branch") if isinstance(wo.get("branch"), str) else ""
                station = str(wo.get("station") or "").strip()
                exp_issue = _s2_lock_expiry_issue(wo, now)
                if wo_branch == branch_clean:
                    if exp_issue:
                        expired_same_branch = True
                        errors.append(
                            f"EXPIRED S2 WORK ORDER: '{rel}' cannot be covered by {wid} "
                            f"({exp_issue}; renew expires_utc or release lock)"
                        )
                    else:
                        matching_branch.append(wid)
                    continue
                other_branches.append(f"{wid}({wo_branch or '<empty>'})")
                exp_note = f" ({exp_issue}; lock retained until explicitly released)" if exp_issue else ""
                errors.append(
                    f"BRANCH LOCK COLLISION: '{rel}' is actively locked at {station} by {wid} "
                    f"on branch '{wo_branch or '<empty>'}' (PR branch is '{branch_clean}'){exp_note}"
                )
            if not matching_branch and not expired_same_branch:
                errors.append(
                    f"WRONG BRANCH CLAIM: '{rel}' is only claimed by {', '.join(other_branches)}, "
                    f"not PR branch '{branch_clean}'"
                )
        else:
            valid_covers = [wo for _, wo in covering if _s2_lock_expiry_issue(wo, now) is None]
            if not valid_covers:
                for path, wo in covering:
                    wid = str(wo.get("id") or path.name)
                    exp_issue = _s2_lock_expiry_issue(wo, now)
                    errors.append(
                        f"EXPIRED S2 WORK ORDER: '{rel}' cannot be covered by {wid} "
                        f"({exp_issue}; renew expires_utc or release lock)"
                    )

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=ROOT / "work_orders")
    parser.add_argument("--repo-root", type=Path, default=ROOT)
    parser.add_argument("--verify-all", action="store_true")
    parser.add_argument("--base-ref", default=None, help="Compare git diff --name-status --no-renames -z <REF>...HEAD against active Work Orders")
    parser.add_argument(
        "--changed-files",
        nargs="*",
        default=None,
        help="Explicit repo-relative changed file paths (overrides --base-ref)",
    )
    parser.add_argument("--branch", default=None, help="PR head branch name for ownership/collision verification")
    parser.add_argument("--repo", default=None, help="Optional OWNER/REPO filter for Work Orders")
    args = parser.parse_args(argv)

    diff_mode = args.base_ref is not None or args.changed_files is not None
    run_verify_all = args.verify_all or not diff_mode

    errors: list[str] = []
    warnings: list[str] = []

    if args.repo is not None and not is_valid_repo_slug(args.repo):
        print(f"ERROR: invalid --repo slug: {args.repo!r}")
        return 1

    founder_authorized: set[str] = set()
    wo_fo_paths: list[str] = []
    if args.base_ref is not None:
        if run_verify_all:
            wo_fo_paths = collect_work_order_founder_paths(args.dir, args.repo_root)
        try:
            _pre_changed = [
                raw_p
                for _st, raw_p in get_changed_file_statuses_raw_from_git(args.repo_root, args.base_ref)
            ] if args.changed_files is None else list(args.changed_files)
            founder_authorized = founder_authorized_paths(
                args.repo_root, args.base_ref, _pre_changed, extra_paths=wo_fo_paths
            )
        except RuntimeError:
            founder_authorized = set()

    if run_verify_all:
        ve, vw = validate_work_orders(args.dir, repo_root=args.repo_root, founder_authorized=founder_authorized)
        errors.extend(ve)
        warnings.extend(vw)

    changed_count: int | None = None
    if diff_mode:
        added_files: set[str] | None = None
        typechanged_files: set[str] = set()
        raw_paths_by_norm: dict[str, list[str]] = {}
        base_orders: dict[str, dict[str, Any]] | None = None
        if args.base_ref is not None:
            try:
                base_orders = load_work_orders_from_git_ref(args.repo_root, args.base_ref)
            except RuntimeError as exc:
                print(f"ERROR: {exc}")
                return 1
        if args.changed_files is not None:
            bad_changed = [f for f in args.changed_files if is_invalid_repo_path(f)]
            if bad_changed:
                for f in bad_changed:
                    print(f"ERROR: invalid --changed-files entry: {f!r}")
                return 1
            changed = list(args.changed_files)
            for f in args.changed_files:
                raw_paths_by_norm.setdefault(f, []).append(f)
        else:
            try:
                raw_statuses = get_changed_file_statuses_raw_from_git(args.repo_root, args.base_ref)
            except RuntimeError as exc:
                print(f"ERROR: {exc}")
                return 1
            changed = []
            added_files = set()
            for st, raw_path in raw_statuses:
                if is_invalid_repo_path(raw_path):
                    print(f"ERROR: invalid git diff path: {raw_path!r}")
                    return 1
                changed.append(raw_path)
                raw_paths_by_norm.setdefault(raw_path, []).append(raw_path)
                if st == "A":
                    added_files.add(raw_path)
                elif st == "T":
                    typechanged_files.add(raw_path)
        changed_count = len(changed)
        founder_authorized = (
            founder_authorized_paths(args.repo_root, args.base_ref, changed, extra_paths=wo_fo_paths)
            if args.base_ref is not None
            else set()
        )
        if not changed:
            print("NOTE: empty diff (0 changed files); diff lock coverage check satisfied")
        else:
            de, dw = validate_diff_coverage(
                args.dir,
                changed,
                branch=args.branch,
                repo=args.repo,
                added_files=added_files,
                repo_root=args.repo_root,
                base_orders=base_orders,
                typechanged_files=typechanged_files,
                raw_paths_by_norm=raw_paths_by_norm,
                founder_authorized=founder_authorized,
            )
            errors.extend(de)
            warnings.extend(dw)

    for w in warnings:
        print(f"WARN: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    if not errors:
        try:
            orders = load_work_orders(args.dir, repo_root=args.repo_root)
        except Exception as exc:
            print(f"ERROR: parse error: {exc}")
            return 1
        parts = []
        if run_verify_all:
            parts.append(f"{len(orders)} work orders validated, 0 active S2..S6 lock collisions")
        if changed_count is not None:
            parts.append(f"{changed_count} changed file(s) covered by active Work Orders")
        print(f"OK: {'; '.join(parts)} ({len(warnings)} warnings)")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
