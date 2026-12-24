#!/usr/bin/env python3
"""Generate and check synchronized AGENTS.md / CLAUDE.md / GEMINI.md entry contracts across all 14 repos."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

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
   - **Zero Deletion:** Never delete branches, experiments, or negative results. Permanently tag (`archive/lineage/*`) and index into `docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json`.
2. **Coordinate via Git-Native 6-Station Factory** (in `uniimente-kernel`):
   ```bash
   python3 scripts/factory_boot.py --status
   python3 scripts/factory_boot.py --next-task --station S2
   python3 scripts/alchemy_search.py "<topic>"
   ```
3. **Parallelism Rules:**
   - Claim ONE Work Order (`work_orders/WO-XXXX.yaml`) on branch `wo/<id>-<slug>`.
   - Never edit paths locked by another active `S2` Work Order.
   - Station independence is enforced by CI: `author_session (S2) != red_team_session (S3) != verifier_session (S4)` for `Standard` and `Constitutional` work.
   - Search existing code & the Alchemy Catalog before inventing.
4. **Founder-Only Locks:** Never modify or merge `constitution/*`, `policy/consequence_gate.py`, set `LIVE=true`, commit secrets/credentials, spend real money, or publish externally without Alfonso's explicit authorization.
"""


BANNER_START = "<!-- UNIIMENTE-DEC24-CANONICAL-ALIGNMENT:START -->"
BANNER_END = "<!-- UNIIMENTE-DEC24-CANONICAL-ALIGNMENT:END -->"


def sync_repo(repo_dir: Path, repo_name: str, *, filenames: tuple[str, ...] = ("AGENTS.md", "CLAUDE.md", "GEMINI.md")) -> list[str]:
    if repo_name not in FLEET_ROLES:
        raise ValueError(f"Unknown repo '{repo_name}'. Known: {sorted(FLEET_ROLES)}")
    block = f"{BANNER_START}\n{render_contract(repo_name)}\n{BANNER_END}\n\n"
    planned: list[tuple[Path, str, str]] = []
    for fn in filenames:
        p = repo_dir / fn
        if p.is_file():
            existing = p.read_text(encoding="utf-8")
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
                # Replace only the managed banner, preserving everything before and after verbatim.
                pre = existing[:start]
                after = existing[end + len(BANNER_END):]
                new_text = f"{pre}{block.rstrip()}{after}"
            else:
                new_text = f"{block}---\n\n{existing}"
        else:
            new_text = block.rstrip() + "\n"
        planned.append((p, fn, new_text))

    written: list[str] = []
    for p, fn, new_text in planned:
        p.write_text(new_text, encoding="utf-8")
        written.append(fn)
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
