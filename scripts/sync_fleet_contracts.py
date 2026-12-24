#!/usr/bin/env python3
"""Generate and check synchronized AGENTS.md / CLAUDE.md / GEMINI.md entry contracts across all 14 repos."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unicodedata

FLEET_ROLES: dict[str, tuple[str, str]] = {
    "uniimente-kernel": (
        "Organism Core",
        "Golden Kernel, UCL Constitution, Consequence Gate, Evidence Spine, GREG Body, 5-Layer Mind/Cortex, Automation Loom, Regenerative Treasury, and Turnkey App backend.",
    ),
    "DALEOBANKS": (
        "Enterprise Organ 1",
        "Autonomous digital media, Rabbit Hole Engine, audience funnel, digital products, education, and brand (one persistent identity across hosts and languages). `LIVE=false` until graduated.",
    ),
    "WealthMachineIntelligence": (
        "Enterprise Organ 2",
        "Autonomous capital underwriting, 6 conservative critics, opportunity evaluation, and Digital Funnel Venture Cell spawner.",
    ),
    "RAILSCOUT": (
        "Enterprise Organ 3",
        "Autonomous digital market, opportunity, and regenerative infrastructure discovery and source-bound evidence refinery.",
    ),
    "PumpStation": (
        "Enterprise Organ 4",
        "Bilingual community work exchange, funded commitments, escrow, portable work proof, and coordination rails. Simulation/testnet default until graduated.",
    ),
    "RESEARCH-IN": (
        "Enterprise Organ 5",
        "Global open-research ingestion, search, and knowledge nexus funded by the shared Treasury R&D tier.",
    ),
    "VoiceStudio": (
        "GREG Capability Tool",
        "Local open-source voice cloning, design, dubbing, and transcription (646 languages) wrapped behind a governed MCP/WIT adapter.",
    ),
    "hyperframes": (
        "GREG Capability Tool",
        "Programmatic HTML-to-Video rendering built for agents, wrapped behind a governed MCP/WIT adapter for DALEOBANKS.",
    ),
    "gods-eye-view-EGGREGORE-TOOL": (
        "GREG Capability Tool",
        "3D geospatial OSINT globe and situational-awareness HUD exposed read-only to the GREG Cockpit.",
    ),
    "REA-Reverse-Engineering-Anything": (
        "GREG Capability Tool",
        "Agent-driven reverse engineering for mechanism extraction feeding Capability Genesis / Foundry (read-only sandbox).",
    ),
    "build-your-own-x": (
        "Mechanism Alchemy Atlas",
        "First-principles computer-science anatomy reference for Capability Genesis. Discovery atlas, not blind cloning.",
    ),
    "agent-skills": (
        "Skill Supply Chain",
        "Production-grade engineering skills qualified into GREG's Capability Genome registry.",
    ),
    "knowledge-work-plugins": (
        "Skill Supply Chain",
        "Knowledge-worker plugins indexed as reuse-first candidates in the Mechanism Alchemy Catalog.",
    ),
    "egregore": (
        "Org-Memory Substrate",
        "Shared intelligence layer and multi-agent runtime mechanism reference for recombination.",
    ),
}

KERNEL_DOCS = "https://github.com/dababiyoda/uniimente-kernel/blob/factory/wave1-alignment-and-ci"


def render_contract(repo_name: str) -> str:
    layer, role = FLEET_ROLES[repo_name]
    return f"""# UNIIMENTE / GREG — Fleet Agent Entry Contract (`{repo_name}`)

**Layer:** {layer}  
**Canonical Role:** {role}

> **Controlling Alignment (December 24, 2026)** — Supersedes conflicting legacy notes without deleting history.  
> Full public alignment: [`docs/FOUNDER_CANONICAL_ALIGNMENT.md`]({KERNEL_DOCS}/docs/FOUNDER_CANONICAL_ALIGNMENT.md)  
> 6-Station Production-Line SOP: [`docs/collaboration/PRODUCTION_LINE_SOP.md`]({KERNEL_DOCS}/docs/collaboration/PRODUCTION_LINE_SOP.md)  
> Private cross-model context (authorized workspaces only): `dababiyoda/uniimente-context`

## 60-Second Boot Protocol (Every Human & AI Session)

1. **Align to Dec 24 truth:**
   - Destination: **Turnkey downloadable GREG App ("Press Turn On")** on a dedicated, plugged-in, always-on machine with GREG's own accounts and governed Computer Use.
   - Autonomy: **Graduated Taste-Calibrated Autonomy (8 weeks → 8 months)** — dry runs → founder grading → Founder Quality Floor → 100% autonomous digital businesses + morphogenetic funnel expansion + user-feedback loops.
   - Metabolism: **Shared Regenerative Treasury + Per-Organ Metabolic Homeostasis** (`THRIVING → CONSERVING → HIBERNATING → APOPTOSIS`). Master `STOP` always wins.
   - **Hard Scope Boundary:** The **5 Enterprise Organs + 100% autonomous digital businesses** only. Founder's personal offline businesses are strictly separate and out of scope.
   - **Zero Deletion:** Never delete branches, experiments, or negative results. Tag under `archive/lineage/*` (treated as permanent under zero-deletion policy; note GitHub ruleset `30362853` does not yet enforce `refs/tags/archive/lineage/*` immutability) and index into `docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`.
2. **Coordinate via Git-Native 6-Station Factory** (in `uniimente-kernel`):
   ```bash
   python3 scripts/factory_boot.py --status
   python3 scripts/factory_boot.py --next-task --station S2
   python3 scripts/alchemy_search.py "<topic>"
   ```
3. **Parallelism Rules:**
   - Claim ONE Work Order (`work_orders/WO-XXXX.yaml`) on branch `wo/<id>-<slug>`.
   - Never edit paths locked by another active `S2` Work Order.
   - Station independence is checked by CI on self-declared session names (not cryptographically proven): `author_session (S2) != red_team_session (S3) != verifier_session (S4)` for `Standard` and `Constitutional` work.
   - Search existing code & the Alchemy Catalog before inventing.
4. **Founder-Only Locks:** Never modify or merge `constitution/*`, `policy/consequence_gate.py`, set `LIVE=true`, commit secrets/credentials, spend real money, or publish externally without Alfonso's explicit authorization.
"""


BANNER_START = "<!-- UNIIMENTE-DEC24-CANONICAL-ALIGNMENT:START -->"
BANNER_END = "<!-- UNIIMENTE-DEC24-CANONICAL-ALIGNMENT:END -->"


def _validate_target_path(repo_dir: Path, repo_root_real: str, fn: str) -> Path:
    """Validate that `fn` is a safe repo-relative regular-file target with no symlinks."""
    if not isinstance(fn, str) or not fn:
        raise ValueError(f"invalid target filename: {fn!r}")
    if fn != fn.strip() or "\\" in fn or fn.startswith("/") or re.match(r"^[A-Za-z]:", fn):
        raise ValueError(f"{fn!r}: unsafe target filename refused")
    if any(ord(ch) < 32 or ord(ch) == 127 or unicodedata.category(ch) in ("Cc", "Cs") for ch in fn):
        raise ValueError(f"{fn!r}: control character or lone surrogate in target filename refused")
    parts = fn.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"{fn!r}: invalid path segment in target filename refused")

    # Reject symlinked or non-directory intermediate parent components.
    cur = repo_dir
    for part in parts[:-1]:
        cur = cur / part
        if os.path.lexists(cur):
            cst = os.lstat(cur)
            if stat.S_ISLNK(cst.st_mode):
                raise ValueError(f"{fn}: symlink parent directory '{cur.name}' refused")
            if not stat.S_ISDIR(cst.st_mode):
                raise ValueError(f"{fn}: parent component '{cur.name}' is not a directory")
        try:
            cur_real = os.path.realpath(cur)
            if os.path.commonpath([repo_root_real, cur_real]) != repo_root_real:
                raise ValueError(f"{fn}: parent directory escapes repository root")
        except ValueError as exc:
            if "escapes repository root" in str(exc):
                raise
            raise ValueError(f"{fn}: parent directory escapes repository root") from None

    p = repo_dir / fn
    if p.is_symlink():
        raise ValueError(f"{fn}: symlink target refused")
    if os.path.lexists(p):
        st = os.lstat(p)
        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f"{fn}: symlink target refused")
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{fn}: target exists and is not a regular file")
        if st.st_nlink > 1:
            raise ValueError(f"{fn}: hardlinked target refused (st_nlink={st.st_nlink})")
    elif p.exists() and not p.is_file():
        raise ValueError(f"{fn}: target exists and is not a regular file")
    try:
        p_real = os.path.realpath(p)
        if os.path.commonpath([repo_root_real, p_real]) != repo_root_real:
            raise ValueError(f"{fn}: target escapes repository root")
    except ValueError as exc:
        if "escapes repository root" in str(exc):
            raise
        raise ValueError(f"{fn}: target escapes repository root") from None
    return p


def _read_regular_bytes_nofollow(p: Path) -> tuple[bytes, int]:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(p, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError(f"{p.name}: target is not a regular file")
        if st.st_nlink > 1:
            raise ValueError(f"{p.name}: hardlinked target refused (st_nlink={st.st_nlink})")
        fh_fd = fd
        fd = -1
        with os.fdopen(fh_fd, "rb") as fh:
            data = fh.read()
            return data, stat.S_IMODE(st.st_mode)
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        raise


def _write_temp_file(parent_dir: Path, payload: bytes, mode: int) -> Path:
    fd, tmp_name = tempfile.mkstemp(prefix=".sync_fleet_", dir=str(parent_dir))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as fh:
            fd = -1
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        return tmp_path
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def sync_repo(repo_dir: Path, repo_name: str, *, filenames: tuple[str, ...] = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")) -> list[str]:
    if repo_name not in FLEET_ROLES:
        raise ValueError(f"Unknown repo '{repo_name}'. Known: {sorted(FLEET_ROLES)}")
    if not repo_dir.exists() or not repo_dir.is_dir():
        raise ValueError(f"Repository directory does not exist or is not a directory: {repo_dir}")
    repo_root_real = os.path.realpath(repo_dir)
    block = f"{BANNER_START}\n{render_contract(repo_name)}\n{BANNER_END}\n\n"
    unique_filenames = list(dict.fromkeys(filenames))
    planned: list[tuple[Path, str, bool, bytes | None, int, bytes]] = []

    # Pre-validate ALL targets, parent dirs, and writability before reading/staging any file.
    validated_targets = [(fn, _validate_target_path(repo_dir, repo_root_real, fn)) for fn in unique_filenames]
    for fn, p in validated_targets:
        parent = p.parent
        if not os.path.lexists(parent):
            raise FileNotFoundError(f"{fn}: parent directory does not exist: {parent}")
        if parent != repo_dir:
            pst = os.lstat(parent)
            if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
                raise ValueError(f"{fn}: parent directory must be a real non-symlink directory")
        elif not parent.is_dir():
            raise ValueError(f"{fn}: repository directory is not a directory: {parent}")
        if not os.access(parent, os.W_OK | os.X_OK):
            raise PermissionError(f"{fn}: parent directory is not writable: {parent}")
        if os.path.lexists(p) and not os.access(p, os.W_OK):
            raise PermissionError(f"{fn}: target file is not writable: {p}")

    for fn, p in validated_targets:
        if os.path.lexists(p):
            orig_bytes, orig_mode = _read_regular_bytes_nofollow(p)
            has_bom = orig_bytes.startswith(b"\xef\xbb\xbf")
            existing = orig_bytes.decode("utf-8")
            start_count = existing.count(BANNER_START)
            end_count = existing.count(BANNER_END)
            if start_count or end_count:
                if start_count != 1 or end_count != 1:
                    raise ValueError(
                        f"{p.name}: expected exactly one start/end alignment marker "
                        f"(found {start_count} start, {end_count} end)"
                    )
                start = existing.index(BANNER_START)
                end = existing.index(BANNER_END)
                if end < start + len(BANNER_START):
                    raise ValueError(f"{p.name}: reversed or overlapping alignment markers")
                # Replace only the managed banner, preserving everything before (incl. BOM) and after verbatim.
                pre = existing[:start]
                after = existing[end + len(BANNER_END):]
                new_text = f"{pre}{block.rstrip()}{after}"
            elif has_bom:
                # Preserve the single UTF-8 BOM at byte offset 0 before the prepended banner.
                new_text = f"\ufeff{block}---\n\n{existing[1:]}"
            else:
                new_text = f"{block}---\n\n{existing}"
            planned.append((p, fn, True, orig_bytes, orig_mode, new_text.encode("utf-8")))
        else:
            new_text = block.rstrip() + "\n"
            planned.append((p, fn, False, None, 0o644, new_text.encode("utf-8")))

    # Stage ALL temp files first inside each target's parent directory before replacing any target.
    staged: list[tuple[Path, Path, str, bool, bytes | None, int]] = []
    try:
        for p, fn, existed, orig_bytes, orig_mode, payload in planned:
            _validate_target_path(repo_dir, repo_root_real, fn)
            tmp_path = _write_temp_file(p.parent, payload, orig_mode)
            staged.append((tmp_path, p, fn, existed, orig_bytes, orig_mode))
    except Exception:
        for tmp_path, *_ in staged:
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise

    # Atomically replace each target, rolling back already-replaced files on any error.
    applied: list[tuple[Path, bool, bytes | None, int]] = []
    written: list[str] = []
    try:
        for tmp_path, p, fn, existed, orig_bytes, orig_mode in staged:
            _validate_target_path(repo_dir, repo_root_real, fn)
            os.replace(tmp_path, p)
            applied.append((p, existed, orig_bytes, orig_mode))
            written.append(fn)
    except Exception:
        for p, existed, orig_bytes, orig_mode in reversed(applied):
            rb_tmp: Path | None = None
            rb_replaced = False
            try:
                if existed and orig_bytes is not None:
                    rb_tmp = _write_temp_file(p.parent, orig_bytes, orig_mode)
                    os.replace(rb_tmp, p)
                    rb_replaced = True
                elif os.path.lexists(p):
                    p.unlink()
            except Exception as rb_exc:
                print(f"WARN: rollback failed for {p}: {rb_exc}", file=sys.stderr)
            finally:
                if rb_tmp is not None and not rb_replaced:
                    try:
                        rb_tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
        for rem_tmp, *_ in staged[len(applied):]:
            try:
                rem_tmp.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-dir", type=Path, required=True)
    parser.add_argument("--repo-name", required=True)
    args = parser.parse_args(argv)
    written = sync_repo(args.repo_dir, args.repo_name)
    print(f"Synced {args.repo_name}: {', '.join(written)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
