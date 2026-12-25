#!/usr/bin/env python3
"""Guard canonical public factory and product files against secret or private-context leaks.

Scans only canonical factory/entry/new-product surfaces (never modifying or failing on
preserved historical archives/intent records). No private personal business names or
regex fragments are stored in this public script; external private denylist regexes
may be supplied at runtime via UNIIMENTE_PRIVATE_DENYLIST_FILE or --denylist-file PATH
(kept inside PRIVATE dababiyoda/uniimente-context).
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.append(_SCRIPT_DIR)

from check_work_order_locks import get_changed_file_statuses_raw_from_git

ROOT = Path(__file__).resolve().parents[2]
DENYLIST_ENV_VAR = "UNIIMENTE_PRIVATE_DENYLIST_FILE"

SECRET_PATTERNS = (
    ("github_pat", re.compile(r"(?<![A-Za-z0-9])(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}(?![A-Za-z0-9])")),
    ("github_fine_pat", re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{20,}(?![A-Za-z0-9])")),
    ("openai_or_anthropic_key", re.compile(r"(?<![A-Za-z0-9])sk-(?:ant-)?[A-Za-z0-9_-]{20,}(?![A-Za-z0-9])")),
    ("aws_access_key", re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("private_key_block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
)

# Exact (repo-relative POSIX path, secret rule label, sha256(exact line without EOL/BOM))
# for verified non-secret literal PEM header checks and synthetic test fixture strings.
# Changing even one byte, moving the line to another file, or adding another secret on the
# same line invalidates the hash and triggers the leak guard normally.
ALLOWLISTED_NON_SECRET_LINE_HASHES: frozenset[tuple[str, str, str]] = frozenset({
    # greg/chromebook/install.sh:439 — PEM header comparison against encrypted key prefix
    ("greg/chromebook/install.sh", "private_key_block", "db4b65d12b8d2834e7e636ef480904a7717e755b46bd976b73c7e2792d352e84"),
    # greg/cli.py:399 — startswith() check for encrypted private key header
    ("greg/cli.py", "private_key_block", "09c2a82b2ce502ddef7f836d848a02559bbda659584bdf8e4836f98fa1fcf638"),
    # tests/integration/test_greg_confined_egress.py:335 — synthetic fixture token
    ("tests/integration/test_greg_confined_egress.py", "github_pat", "d710fc5d34a677ea6b7b16b0392c82ad1970d195c7857106999d6943b98eb2c7"),
    # tests/unit/test_greg_account_access.py:23 — synthetic TEST_ONLY fixture token
    ("tests/unit/test_greg_account_access.py", "github_fine_pat", "4e3be23a308e975f36d367428e917e4febb01ac92b3f686ab4fc404329f9bc21"),
    # tests/unit/test_greg_blockers.py:27 — synthetic planted test fixture token
    ("tests/unit/test_greg_blockers.py", "openai_or_anthropic_key", "bd27937963967a60e94e827b33dacb59ddc921d88b638a2f0ae89fe1662ff05c"),
    # tests/unit/test_greg_founder_key_errors.py:85 — synthetic malformed PEM test input
    ("tests/unit/test_greg_founder_key_errors.py", "private_key_block", "8e1d6c32ec0ec72311b92e90d9e3b94fef394bb64e42e55f640c5a60b1b4678f"),
    # tests/unit/test_greg_founder_key_errors.py:118 — synthetic malformed PEM test input
    ("tests/unit/test_greg_founder_key_errors.py", "private_key_block", "1ccaddbbd5c4c88dbf5fec6804307f26fa9030a6a13b4ae57cc930e50cec5b08"),
    # tests/unit/test_greg_founder_passphrase_prompt.py:68 — startswith() check for encrypted key header
    ("tests/unit/test_greg_founder_passphrase_prompt.py", "private_key_block", "d98cae5bbf0ea4339d658202ac69edaf461b58609b475307fcde4f22b0d7f052"),
    # tests/unit/test_greg_seed_consistency.py:306 — synthetic fake credential backup-redaction test input
    ("tests/unit/test_greg_seed_consistency.py", "private_key_block", "08c76ed7d11c2f89b6bf951bc7795971ca9cacd3ca270e8e3495a39c9512d973"),
})


def _is_allowlisted_secret_line(rel: str, label: str, line_scan: str) -> bool:
    """True iff exact (normalized rel path, rule label, line SHA-256) is allowlisted."""
    norm_rel = rel.replace("\\", "/")
    digest = hashlib.sha256(line_scan.encode("utf-8", "surrogateescape")).hexdigest()
    return (norm_rel, label, digest) in ALLOWLISTED_NON_SECRET_LINE_HASHES

DEFAULT_SCOPES = (
    "AGENTS.md",
    "CLAUDE.md",
    "GEMINI.md",
    "BOARD.md",
    "SECURITY.md",
    "CHANGELOG.md",
    "docs/API_AND_SCHEMAS.md",
    "docs/FOUNDER_CANONICAL_ALIGNMENT.md",
    "docs/collaboration/PRODUCTION_LINE_SOP.md",
    "work_orders",
    "docs/alchemy",
    "docs/factory",
    ".github/workflows/tier1-fast-pr.yml",
    ".github/workflows/tier2-merge-gate.yml",
    ".github/workflows/factory-retro.yml",
    "greg",
    "capital/metabolism.py",
    "apps",
    "deploy",
    "requirements.lock",
    "scripts",
    "scripts/generate_sbom.py",
    "scripts/founder_merge_queue.sh",
    "tests/unit/test_factory_os.py",
)

BINARY_SUFFIXES = {".png", ".jpg", ".pdf", ".zip", ".whl", ".tar", ".gz"}


def load_denylist(path: Path) -> list[tuple[str, re.Pattern[str]]]:
    """Load case-insensitive regex patterns from an external denylist file.

    Blank lines and lines starting with '#' are ignored. Raises FileNotFoundError
    if the path does not exist, and ValueError on invalid regex syntax without
    echoing the raw pattern text.
    """
    if not path.is_file():
        raise FileNotFoundError(f"external denylist file not found: {path}")
    patterns: list[tuple[str, re.Pattern[str]]] = []
    idx = 0
    for lineno, raw_line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        entry = raw_line.strip().lstrip("\ufeff").strip()
        if not entry or entry.startswith("#"):
            continue
        idx += 1
        try:
            compiled = re.compile(entry, re.IGNORECASE)
        except re.error:
            raise ValueError(
                f"invalid regex pattern in denylist file {path} on line {lineno} (term {idx})"
            ) from None
        patterns.append((f"external_denylist_term[{idx}]", compiled))
    return patterns


def _safe_ascii(text: str) -> str:
    """Return an ASCII-safe string that never raises UnicodeEncodeError on lone surrogates."""
    return text.encode("utf-8", "backslashreplace").decode("ascii", "backslashreplace")


def _path_digest(rel: str) -> str:
    return hashlib.sha256(rel.encode("utf-8", "surrogateescape")).hexdigest()[:12]


def _match_path_labels(
    rel: str, active_denylist: list[tuple[str, re.Pattern[str]]]
) -> list[tuple[str, str]]:
    """Match relative path, basename, cumulative directory prefixes, and segments against secrets and external denylist."""
    norm_rel = rel.replace("\\", "/")
    base_candidates: list[str] = [rel]
    if norm_rel != rel:
        base_candidates.append(norm_rel)
    basename = PurePosixPath(norm_rel).name
    if basename and basename not in base_candidates:
        base_candidates.append(basename)
    parts = [p for p in norm_rel.split("/") if p]
    for i in range(1, len(parts)):
        prefix = "/".join(parts[:i])
        if prefix and prefix not in base_candidates:
            base_candidates.append(prefix)
    for part in parts:
        if part and part not in base_candidates:
            base_candidates.append(part)
    # Include BOM-stripped variants so leading `\ufeff` cannot bypass `^`-anchored patterns.
    candidates: list[str] = []
    for cand in base_candidates:
        if cand not in candidates:
            candidates.append(cand)
        stripped = cand.lstrip("\ufeff")
        if stripped and stripped not in candidates:
            candidates.append(stripped)
    matched: list[tuple[str, str]] = []
    seen_labels: set[str] = set()
    for cand in candidates:
        for label, rx in SECRET_PATTERNS:
            if label not in seen_labels and rx.search(cand):
                seen_labels.add(label)
                matched.append(("secret", label))
        for label, rx in active_denylist:
            if label not in seen_labels and rx.search(cand):
                seen_labels.add(label)
                matched.append(("denylist", label))
    return matched


def _display_path(rel: str, active_denylist: list[tuple[str, re.Pattern[str]]]) -> str:
    """Return ASCII-safe display path, redacted when matching SECRET_PATTERNS or active_denylist."""
    if _match_path_labels(rel, active_denylist):
        return f"<redacted-path:{_path_digest(rel)}>"
    return _safe_ascii(rel)


def scan_paths(
    root: Path,
    targets: list[str],
    *,
    check_private_terms: bool = True,
    denylist_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
    fail_on_missing: set[str] | None = None,
) -> list[str]:
    """Scan target files/directories for secret patterns and optional external denylist matches.

    Matched private terms and matched paths are never echoed verbatim; findings report
    redacted ASCII-safe path tokens, line number (0 for path/symlink-target matches),
    and rule label (e.g. external_denylist_term[1]).
    Walks path components lexically before resolving `..` so escaping parent symlinks
    like `symdir/../in_repo.txt` or `sub/nonexist.md` fail closed. Uses
    `os.walk(..., onerror=..., followlinks=False)` so unreadable directories fail closed,
    directory names (including empty dirs) and valid in-repo symlink target strings are
    checked, and valid in-repo directory symlinks are queued with cycle protection.
    """
    findings: list[str] = []
    files: list[Path] = []
    seen_files: set[str] = set()
    seen_dirs_real: set[str] = set()
    seen_path_labels: dict[str, set[str]] = {}
    root_abs = Path(os.path.abspath(root))
    root_real = Path(os.path.realpath(root_abs))
    active_denylist = denylist_patterns if (check_private_terms and denylist_patterns) else []

    def _add_file(cand: Path) -> None:
        key = os.path.abspath(cand)
        if key not in seen_files:
            seen_files.add(key)
            files.append(cand)

    def _format_rel(cand: Path | str, fallback: str) -> str:
        cand_abs = Path(os.path.abspath(cand))
        try:
            return cand_abs.relative_to(root_abs).as_posix()
        except ValueError:
            try:
                return cand_abs.relative_to(root_real).as_posix()
            except ValueError:
                return str(cand) if cand else fallback

    def _emit_path_findings(rel_label: str) -> None:
        disp = _display_path(rel_label, active_denylist)
        seen = seen_path_labels.setdefault(rel_label, set())
        for kind, label in _match_path_labels(rel_label, active_denylist):
            if label in seen:
                continue
            seen.add(label)
            if kind == "secret":
                findings.append(f"{disp}:0: matched secret pattern '{label}' (path)")
            else:
                findings.append(f"{disp}:0: matched private/excluded scope term '{label}' (path)")

    def _check_symlink_target_str(link_path: Path, rel_label: str) -> None:
        try:
            raw_link = os.readlink(link_path)
        except OSError:
            return
        candidates = [raw_link]
        try:
            resolved_rel = Path(os.path.realpath(link_path)).relative_to(root_real).as_posix()
            if resolved_rel and resolved_rel not in candidates:
                candidates.append(resolved_rel)
        except (ValueError, OSError):
            pass
        disp = _display_path(rel_label, active_denylist)
        seen = seen_path_labels.setdefault(f"symlink-target:{rel_label}", set())
        for cand in candidates:
            for kind, label in _match_path_labels(cand, active_denylist):
                if label in seen:
                    continue
                seen.add(label)
                if kind == "secret":
                    findings.append(f"{disp}:0: matched secret pattern '{label}' (symlink target)")
                else:
                    findings.append(
                        f"{disp}:0: matched private/excluded scope term '{label}' (symlink target)"
                    )

    def _resolve_target_lexically(raw_target: str) -> tuple[Path | None, str, str | None, str | None]:
        """Walk raw components lexically without collapsing `symdir/..` before lstat checks."""
        if raw_target == "":
            return root_abs, ".", None, None
        root_abs_str = str(root_abs)
        root_real_str = str(root_real)
        if os.path.isabs(raw_target):
            if raw_target == root_abs_str:
                return root_abs, ".", None, None
            if raw_target == root_real_str:
                return root_real, ".", None, None
            if raw_target.startswith(root_abs_str + os.sep):
                rel_raw = raw_target[len(root_abs_str) + 1 :]
                base = root_abs
                base_real_mode = False
            elif raw_target.startswith(root_real_str + os.sep):
                rel_raw = raw_target[len(root_real_str) + 1 :]
                base = root_real
                base_real_mode = True
            else:
                return None, raw_target, "escape", None
        else:
            rel_raw = raw_target
            base = root_abs
            base_real_mode = False

        parts = [p for p in rel_raw.split("/") if p not in ("", ".")]
        if not parts:
            return base, ".", None, None

        cur = base
        depth = 0
        for idx, part in enumerate(parts):
            is_last = idx == len(parts) - 1
            if part == "..":
                if depth == 0:
                    return None, rel_raw, "escape", None
                cur = cur.parent
                depth -= 1
                continue
            cur = cur / part
            depth += 1
            try:
                is_link = cur.is_symlink()
                exists = cur.exists()
            except OSError as exc:
                return None, _format_rel(cur, rel_raw), "unreadable", type(exc).__name__
            if is_link:
                if is_last and not exists:
                    return None, _format_rel(cur, rel_raw), "broken", None
                try:
                    cur_real = Path(os.path.realpath(cur))
                    rel_to_real = cur_real.relative_to(root_real)
                except ValueError:
                    return None, _format_rel(cur, rel_raw), "escape", None
                except OSError as exc:
                    return None, _format_rel(cur, rel_raw), "unreadable", type(exc).__name__
                # Valid in-repo symlink: scan target string without echoing target.
                _check_symlink_target_str(cur, _format_rel(cur, rel_raw))
                if not is_last:
                    # Step into resolved directory so subsequent `..` follows POSIX semantics.
                    if not exists:
                        return None, _format_rel(cur, rel_raw), "broken", None
                    cur = cur_real
                    depth = len(rel_to_real.parts)
                    base_real_mode = True
        label = _format_rel(cur, rel_raw)
        if not base_real_mode and label == "":
            label = "."
        return cur, label, None, None

    def _walk_directory(start_dir: Path, fallback_label: str) -> None:
        walk_root_real = Path(os.path.realpath(start_dir))
        queue: list[Path] = [start_dir]
        while queue:
            cur_root = queue.pop(0)
            try:
                cur_root_real = os.path.realpath(cur_root)
                Path(cur_root_real).relative_to(root_real)
            except ValueError:
                findings.append(f"{_display_path(_format_rel(cur_root, fallback_label), active_denylist)}: ERROR: path escapes repository root")
                continue
            except OSError as exc:
                findings.append(f"{_display_path(_format_rel(cur_root, fallback_label), active_denylist)}: ERROR: unreadable path ({type(exc).__name__})")
                continue
            if cur_root_real in seen_dirs_real:
                continue
            seen_dirs_real.add(cur_root_real)

            def _on_walk_error(exc: OSError, _fallback: str = fallback_label) -> None:
                bad = exc.filename
                bad_rel = _format_rel(bad, _fallback) if bad is not None else _fallback
                findings.append(f"{_display_path(bad_rel, active_denylist)}: ERROR: unreadable path ({type(exc).__name__})")

            for dirpath, dirnames, filenames in os.walk(
                cur_root,
                topdown=True,
                onerror=_on_walk_error,
                followlinks=False,
            ):
                dirnames[:] = sorted(d for d in dirnames if d not in ("__pycache__", ".git"))
                dp = Path(dirpath)
                rel_dp = _format_rel(dp, fallback_label)
                if rel_dp and rel_dp != ".":
                    _emit_path_findings(rel_dp)
                for d in dirnames:
                    d_path = dp / d
                    rel_d = _format_rel(d_path, fallback_label)
                    _emit_path_findings(rel_d)
                    try:
                        if d_path.is_symlink():
                            if not d_path.exists():
                                findings.append(f"{_display_path(rel_d, active_denylist)}: ERROR: broken symlink")
                            else:
                                try:
                                    d_real = Path(os.path.realpath(d_path))
                                    d_rel_to_root = d_real.relative_to(root_real)
                                except ValueError:
                                    findings.append(f"{_display_path(rel_d, active_denylist)}: ERROR: path escapes repository root")
                                else:
                                    _check_symlink_target_str(d_path, rel_d)
                                    widens_above = (
                                        d_real != walk_root_real
                                        and walk_root_real.is_relative_to(d_real)
                                    )
                                    in_git_dir = ".git" in d_rel_to_root.parts
                                    if (
                                        not widens_above
                                        and not in_git_dir
                                        and str(d_real) not in seen_dirs_real
                                    ):
                                        queue.append(d_real)
                    except OSError as exc:
                        findings.append(f"{_display_path(rel_d, active_denylist)}: ERROR: unreadable path ({type(exc).__name__})")

                for fn in sorted(filenames):
                    x = dp / fn
                    rel_x = _format_rel(x, fallback_label)
                    try:
                        if x.is_symlink():
                            if not x.exists():
                                _emit_path_findings(rel_x)
                                findings.append(f"{_display_path(rel_x, active_denylist)}: ERROR: broken symlink")
                                continue
                            try:
                                Path(os.path.realpath(x)).relative_to(root_real)
                            except ValueError:
                                findings.append(f"{_display_path(rel_x, active_denylist)}: ERROR: path escapes repository root")
                                continue
                            _check_symlink_target_str(x, rel_x)
                        if x.is_file():
                            _add_file(x)
                        else:
                            # Non-regular entries (FIFOs, sockets, devices): check path name without opening.
                            _emit_path_findings(rel_x)
                    except OSError as exc:
                        findings.append(f"{_display_path(rel_x, active_denylist)}: ERROR: unreadable path ({type(exc).__name__})")

    for t in targets:
        p_abs, rel_t, err_kind, err_detail = _resolve_target_lexically(t)
        if err_kind == "escape":
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: path escapes repository root")
            continue
        if err_kind == "broken":
            _emit_path_findings(rel_t)
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: broken symlink")
            continue
        if err_kind == "unreadable":
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: unreadable path ({err_detail})")
            continue
        assert p_abs is not None

        try:
            is_link = p_abs.is_symlink()
            exists = p_abs.exists()
        except OSError as exc:
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: unreadable path ({type(exc).__name__})")
            continue

        if is_link and not exists:
            _emit_path_findings(rel_t)
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: broken symlink")
            continue
        if not exists:
            if fail_on_missing is not None and t in fail_on_missing:
                _emit_path_findings(rel_t)
                findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: missing changed file (expected from --base-ref)")
            continue

        try:
            Path(os.path.realpath(p_abs)).relative_to(root_real)
        except ValueError:
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: path escapes repository root")
            continue
        except OSError as exc:
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: unreadable path ({type(exc).__name__})")
            continue

        try:
            if p_abs.is_file():
                _add_file(p_abs)
            elif p_abs.is_dir():
                if rel_t and rel_t != ".":
                    _emit_path_findings(rel_t)
                _walk_directory(p_abs, rel_t)
            else:
                # Non-regular targets (FIFOs, sockets, devices): check path name without opening.
                if rel_t and rel_t != ".":
                    _emit_path_findings(rel_t)
        except OSError as exc:
            findings.append(f"{_display_path(rel_t, active_denylist)}: ERROR: unreadable path ({type(exc).__name__})")

    for f in files:
        try:
            rel = Path(os.path.abspath(f)).relative_to(root_abs).as_posix()
        except ValueError:
            try:
                rel = Path(os.path.abspath(f)).relative_to(root_real).as_posix()
            except ValueError:
                findings.append(f"{_display_path(str(f), active_denylist)}: ERROR: path escapes repository root")
                continue
        disp = _display_path(rel, active_denylist)
        try:
            Path(os.path.realpath(f)).relative_to(root_real)
        except ValueError:
            findings.append(f"{disp}: ERROR: path escapes repository root")
            continue
        except OSError as exc:
            findings.append(f"{disp}: ERROR: unreadable file ({type(exc).__name__})")
            continue

        # Scan relative path, basename, and segments against secrets and external denylist
        # (including binary filenames and renamed targets) without echoing matched terms.
        _emit_path_findings(rel)

        if f.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            raw_bytes = f.read_bytes()
        except OSError as exc:
            findings.append(f"{disp}: ERROR: unreadable file ({type(exc).__name__})")
            continue
        variants = _decode_text_variants(raw_bytes)
        emitted_line_hits: set[tuple[int, str, str]] = set()
        for text in variants:
            for lineno, line in enumerate(text.splitlines(), start=1):
                line_scan = line.lstrip("\ufeff")
                for label, rx in SECRET_PATTERNS:
                    if (
                        rx.search(line_scan)
                        and not _is_allowlisted_secret_line(rel, label, line_scan)
                        and (lineno, "secret", label) not in emitted_line_hits
                    ):
                        emitted_line_hits.add((lineno, "secret", label))
                        findings.append(f"{disp}:{lineno}: matched secret pattern '{label}'")
                for label, rx in active_denylist:
                    if rx.search(line_scan) and (lineno, "denylist", label) not in emitted_line_hits:
                        emitted_line_hits.add((lineno, "denylist", label))
                        findings.append(f"{disp}:{lineno}: matched private/excluded scope term '{label}'")
    return findings


def _decode_text_variants(raw: bytes) -> list[str]:
    """Decode raw bytes as UTF-8, plus UTF-32 / UTF-16 when BOMs or null-stride patterns appear."""
    # Check UTF-32 BOMs BEFORE UTF-16 BOMs because UTF-32-LE starts with b"\xff\xfe\x00\x00".
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        return [raw.decode("utf-32", errors="ignore").lstrip("\ufeff")]
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return [raw.decode("utf-16", errors="ignore").lstrip("\ufeff")]
    variants: list[str] = [raw.decode("utf-8-sig", errors="ignore").lstrip("\ufeff")]
    if b"\x00" in raw and len(raw) >= 4:
        # Handle UTF-32-LE/BE without BOM, including git diff chunks with leading leftover NUL bytes.
        if len(raw) >= 8:
            for offset in range(4):
                chunk = raw[offset:]
                if offset > 0 and any(b != 0 for b in raw[:offset]):
                    break
                if len(chunk) < 8:
                    continue
                lanes = [chunk[i::4] for i in range(4)]
                ratios = [lane.count(0) / len(lane) for lane in lanes]
                if ratios[0] < 0.1 and all(r >= 0.7 for r in ratios[1:]):
                    decoded = chunk.decode("utf-32-le", errors="ignore").lstrip("\ufeff")
                    if decoded and decoded not in variants:
                        variants.append(decoded)
                elif ratios[3] < 0.1 and all(r >= 0.7 for r in ratios[:3]):
                    decoded = chunk.decode("utf-32-be", errors="ignore").lstrip("\ufeff")
                    if decoded and decoded not in variants:
                        variants.append(decoded)
        # Handle UTF-16-LE/BE without BOM, including git diff chunks that may start with a lone NUL
        # leftover from the preceding UTF-16-LE newline (`0a 00`).
        candidates = [raw]
        if raw.startswith(b"\x00"):
            candidates.append(raw[1:])
        for chunk in candidates:
            if len(chunk) < 4:
                continue
            even = chunk[0::2]
            odd = chunk[1::2]
            even_nulls = even.count(0) / len(even)
            odd_nulls = odd.count(0) / len(odd)
            if odd_nulls >= 0.3 and even_nulls < 0.1:
                decoded = chunk.decode("utf-16-le", errors="ignore").lstrip("\ufeff")
                if decoded not in variants:
                    variants.append(decoded)
            elif even_nulls >= 0.3 and odd_nulls < 0.1:
                decoded = chunk.decode("utf-16-be", errors="ignore").lstrip("\ufeff")
                if decoded not in variants:
                    variants.append(decoded)
    return variants


def scan_commit_history(
    root: Path,
    base_ref: str,
    *,
    denylist_patterns: list[tuple[str, re.Pattern[str]]] | None = None,
) -> list[str]:
    """Scan every commit message and every line added by any commit in base_ref..HEAD.

    A secret added and removed again inside one PR is absent from the net diff but is still
    published and merged with the history. --text stops a .gitattributes `-diff` hiding a file.
    """
    proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "-C", str(root), "log", "-p", "-c", "-U0", "--text", "--no-color",
         "--no-ext-diff", "--no-textconv", "--no-renames", "--no-show-signature", "--format=commit %H",
         f"{base_ref}..HEAD"],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git log {base_ref}..HEAD failed: {proc.stderr.decode('utf-8', errors='replace').strip()}")
    msg_proc = subprocess.run(
        ["git", "-c", "core.quotepath=false", "-C", str(root), "log", "--no-show-signature",
         "--format=%x1e%H%x1f%B", f"{base_ref}..HEAD"],
        capture_output=True,
        check=False,
    )
    if msg_proc.returncode != 0:
        raise RuntimeError(
            f"git log messages {base_ref}..HEAD failed: {msg_proc.stderr.decode('utf-8', errors='replace').strip()}"
        )
    active = denylist_patterns or []
    findings: list[str] = []
    for rec in msg_proc.stdout.decode("utf-8", errors="replace").split("\x1e"):
        if not rec:
            continue
        full_hash, _, body = rec.partition("\x1f")
        commit_short = full_hash.strip()[:12]
        for lineno, line in enumerate(body.splitlines(), start=1):
            for label, rx in (*SECRET_PATTERNS, *active):
                if rx.search(line):
                    findings.append(
                        f"commit {commit_short} <commit-message>:{lineno}: matched '{label}' in commit message"
                    )
    commit = path = ""
    in_hunk = False
    combined_parents = 1
    for raw_line in proc.stdout.split(b"\n"):
        if raw_line.startswith(b"commit "):
            commit = raw_line[7:19].decode("ascii", errors="replace")
            in_hunk = False
            combined_parents = 1
            continue
        if raw_line.startswith((b"diff --git ", b"diff --cc ", b"diff --combined ")):
            in_hunk = False
            combined_parents = 1
            continue
        if raw_line.startswith(b"@@@ "):
            m = re.match(rb"^(@+) ", raw_line)
            combined_parents = max(len(m.group(1)) - 1, 2) if m else 2
            in_hunk = True
            continue
        if raw_line.startswith(b"@@ "):
            combined_parents = 1
            in_hunk = True
            continue
        if not in_hunk:
            if raw_line.startswith(b"+++ "):
                path = raw_line[4:].decode("utf-8", errors="replace").removeprefix("b/")
            continue
        # Inside a hunk: `+++ <rest>` is an added line starting with `++ `, never a header.
        if combined_parents > 1:
            prefix = raw_line[:combined_parents]
            if len(prefix) == combined_parents and b"+" in prefix and all(b in (ord(" "), ord("+")) for b in prefix):
                payload = raw_line[combined_parents:]
            else:
                continue
        elif raw_line.startswith(b"+"):
            payload = raw_line[1:]
        else:
            continue
        for text in _decode_text_variants(payload):
            line_scan = text.lstrip("\ufeff")
            for label, rx in (*SECRET_PATTERNS, *active):
                if rx.search(line_scan) and not _is_allowlisted_secret_line(path, label, line_scan):
                    findings.append(f"commit {commit} {_display_path(path, active)}: matched '{label}' in an added line")
    return list(dict.fromkeys(findings))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--paths", nargs="*", default=list(DEFAULT_SCOPES))
    parser.add_argument(
        "--base-ref",
        default=None,
        help="Also scan every line added by a commit in <REF>..HEAD and every non-deleted file in `git -c core.quotepath=false diff --name-status --no-renames -z <REF>...HEAD`",
    )
    parser.add_argument(
        "--denylist-file",
        type=Path,
        default=None,
        help=f"Optional path to external private regex denylist file (overrides {DENYLIST_ENV_VAR})",
    )
    args = parser.parse_args(argv)

    env_val = os.environ.get(DENYLIST_ENV_VAR, "").strip()
    denylist_path: Path | None = (
        args.denylist_file if args.denylist_file is not None else (Path(env_val) if env_val else None)
    )

    if denylist_path is not None:
        try:
            denylist_patterns = load_denylist(denylist_path)
        except (OSError, ValueError) as exc:
            print(f"ERROR: {_safe_ascii(str(exc))}", file=sys.stderr)
            return 1
    else:
        denylist_patterns = []
        print(f"note: {DENYLIST_ENV_VAR} unset; secret patterns scanned, 0 external denylist terms loaded")

    targets = list(args.paths)
    fail_on_missing: set[str] = set()
    if args.base_ref is not None:
        try:
            statuses = get_changed_file_statuses_raw_from_git(args.root, args.base_ref)
        except RuntimeError as exc:
            print(f"ERROR: {_safe_ascii(str(exc))}", file=sys.stderr)
            return 1
        seen_targets = set(targets)
        for st, raw_rel in statuses:
            if st == "D":
                continue
            fail_on_missing.add(raw_rel)
            if raw_rel not in seen_targets:
                seen_targets.add(raw_rel)
                targets.append(raw_rel)

    findings = scan_paths(
        args.root,
        targets,
        denylist_patterns=denylist_patterns,
        fail_on_missing=fail_on_missing,
    )
    if args.base_ref is not None:
        try:
            findings.extend(scan_commit_history(args.root, args.base_ref, denylist_patterns=denylist_patterns))
        except RuntimeError as exc:
            print(f"ERROR: {_safe_ascii(str(exc))}", file=sys.stderr)
            return 1
    for item in findings:
        print(f"ERROR: {_safe_ascii(item)}")
    if findings:
        return 1
    print(
        f"OK: scanned {len(targets)} canonical scope entries, "
        f"0 secret or private-context leaks ({len(denylist_patterns)} external denylist terms loaded)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
