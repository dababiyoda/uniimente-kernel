# UNIIMENTE Permanent Operating Order
> **Active Alignment & Merge-Drain Directive** (founder, 2026-12-23). In force until #196 is on `main` or the founder
> removes this notice.
>
> 1. Stop opening new feature branches. Work only from the queue on the
>    [Control Board](https://github.com/dababiyoda/uniimente-kernel/issues/554). Its order is kept by hand, so check the
>    pull request's current state before you start.
> 2. Do not stack on a failing or unmerged branch. GREG's code is not on `main` yet, so work on GREG is based on the
>    integration line `claude/greg-full-machine-completion-whgiee`, and on no other branch.
> 3. Repair or combine what is open before adding anything. Claim it on
>    [#96](https://github.com/dababiyoda/uniimente-kernel/issues/96) first. Push the repair to the pull request's own
>    branch if it is yours or its author agrees. If not, open one branch, `repair/<number>`, as a draft pull request into
>    that branch. Keep every branch, and name where each part came from.
> 4. Read the [dev-team SOP](docs/collaboration/GITHUB_DEV_TEAM_SOP.md) before your first edit.
> 5. Only the founder merges to `main`. A change to `constitution/`, `authority/`, `policy/consequence_gate.py`, this file
>    or another path in `.github/CODEOWNERS` waits for the founder on every branch. One exception: the integrator may
>    merge `.github/` changes into the integration line under the collaboration protocol, as the SOP describes.
> 6. This notice comes before older rules on where to start work: step 5 of `docs/CANONICAL_EXECUTION_ORDER.md`,
>    START_HERE on a new branch per work package, the intake queue in the branch catalog, and `greg path --build`.
>    All other rules stand.

Read and obey, in this order:

- @docs/FOUNDER_EFFECT_COMPILER.md
- @docs/FOUNDER_INTENT_LEDGER.md
- @docs/RECURSIVE_COLLABORATION_PROTOCOL.md
- @docs/UNIIMENTE_FINAL_BUILD_ORDER.md
- @docs/CANONICAL_EXECUTION_ORDER.md

## Founder-effect interpretation — mandatory

**Preserve the effect. Do not literalize the metaphor.**

Alfonso frequently expresses target capabilities through biological, institutional, mythic, or science-fiction metaphors: egregore, organism, morphogenesis, cells, tissues, organs, immune system, metabolism, healing, regeneration, nervous system, embodiment, omniscience, Jarvis, immortality, and related language.

Unless Alfonso explicitly requires the implementation itself to be literal, treat these as **outcome specifications and mechanism-discovery prompts**. Translate them into observable effects, then search for the simplest lawful, technically real mechanism that can produce those effects.

Before inventing architecture, check: existing UNIIMENTE capabilities -> composition/reconfiguration -> mature commodity infrastructure -> open source -> APIs/plugins/services -> authorized computer use -> small bounded utility -> coding agent/team -> OMNIMORPH if organization design is actually needed -> genuinely new architecture.

Do not silently shrink a science-fiction aspiration because current technology cannot realize its surface wording. Preserve the destination, identify the underlying effect, label the current capability gap honestly, and build the strongest real approximation or enabling mechanism.

**Canonical morphogenesis:** functional capability formation/reconfiguration in response to a verified discrepancy or CapabilityDeficit. It does not require digital cells, tissues, developmental fields, decentralized topology, or organizational self-assembly. Those are optional research mechanisms that must beat simpler baselines.

Historical literal-morphogenesis work is preserved as research, mechanisms, tests, counterevidence, and lineage. Its literal framing is not binding.

## Permanent rules

- Preserve every useful implementation, test, document, branch and proof record.
- Never destroy institutional memory to simplify architecture.
- Establish one canonical authority path while retaining multiple governed capability implementations.
- Connect disconnected systems through typed contracts, adapters, events,
  registries and capability composition.
- **Search for, acquire, adapt, or compose an existing mechanism before building missing technology. Build only the residual capability that remains missing.**
- Prefer mature commodity infrastructure and build UNIIMENTE's proprietary control,
  proof, memory, composition and evolution layers above it.
- Treat open-source projects and existing tools as mechanism sources and usable capabilities, not as things that must be recreated from scratch.
- Do not claim completion without executable evidence.
- Do not claim an effect because an internal simulation resembles the founder's metaphor.
- Continue until all unblocked work is implemented, tested, attacked, verified,
  documented, committed and handed off.
- Alfonso retains ultimate lawful authority.
- Intelligence never creates authority.
- No component may authorize its own promotion or expand its own sovereignty.
- Building software does not authorize installation; installation does not authorize activation; activation does not grant consequence authority.

## Working facts

- Test suite: `python -m pytest` from the repo root (deps: `requirements-dev.txt`).
- Canonical contracts live in `contracts/*.schema.json` (JSON Schema 2020-12).
  The DALEOBANKS↔WealthMachine wire protocol v1.1 is a registered peripheral
  contract (`contracts/wire-*.schema.json`), preserved and adapted — never deleted.
- Organ manifests live in `organs/*.manifest.yaml`; the linker (`linker/`) resolves
  cross-organ edges and reports unresolved fields instead of inventing them.
- Adapters (`adapters/`) declare field mappings, information lost/added and
  assumptions explicitly. No silent translation. No fabricated fields. No authority
  inflation.
