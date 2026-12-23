# UNIIMENTE Agent Entry Contract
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

This repository is the canonical institutional control plane for **UNIIMENTE: Artificial Egregore**.

Before substantive work, read:

1. `docs/FOUNDER_EFFECT_COMPILER.md`
2. `docs/FOUNDER_INTENT_LEDGER.md`
3. `docs/RECURSIVE_COLLABORATION_PROTOCOL.md`
4. `docs/UNIIMENTE_FINAL_BUILD_ORDER.md`
5. `docs/CANONICAL_EXECUTION_ORDER.md`

## Non-negotiable interpretation rule

> **Preserve the founder's intended effect. Do not literalize the metaphor.**

Alfonso's language may use biological, institutional, mythic, or science-fiction metaphors. Unless he explicitly specifies implementation form, translate that language into observable target effects and causal mechanisms.

Examples:

- `morphogenesis` -> resourcefully form/reconfigure capability to close a verified CapabilityDeficit;
- `self-healing` -> detect degradation, restore function, verify, reconcile, resume;
- `grow an organ` -> create/acquire a bounded reusable capability when repeated need justifies it;
- `immune system` -> identity, anomaly detection, least privilege, quarantine, revocation, rollback, recovery;
- `immortality` -> continuity across model/vendor/component/body replacement;
- `Jarvis` -> persistent founder-facing goal pursuit, tools, memory, escalation, verified outcomes;
- `embodiment` -> governed interfaces into software, devices, AR, robotics or physical operators.

The **capability aspiration is serious** even when the metaphor is not literal.

## Resourcefulness before architecture

For a missing function, search in this order unless evidence supports another route:

existing capability -> composition -> commodity infrastructure -> open source -> API/plugin/service -> authorized computer use -> small utility -> coding agent/team -> OMNIMORPH when organizational design is actually required -> new architecture.

Do not recreate commodity technology merely to imitate a metaphor. Use the Mechanism Recombination Foundry method when invention is required: extract causal primitives, discard branding/surface form, mutate mechanisms, recombine them, and verify the emergent effect.

## Morphogenesis correction

The canonical project meaning is **functional capability formation/reconfiguration in response to discrepancy**.

`developmental/`, `morphogenesis/`, MICA/CDPE, biological simulations, local-cell mechanisms, and organizational-morphogenesis experiments are preserved research and mechanism sources. They do not define the required implementation geometry.

OMNIMORPH is an optional organization-design/composition mechanism, not the meaning of morphogenesis itself.

## Evidence and authority

- Current code, simulation, aspiration, and externally verified reality must remain distinct.
- Never turn `not implemented` into `not intended`.
- Never turn simulation resemblance into proof of the target effect.
- Models reason. Agents propose. Humans and policies authorize. The Kernel controls consequences. Reality determines correctness.
- Alfonso is root human authority.
- No agent, organ, tool, model, generated capability, or descendant may manufacture authority.
- Building != installation != activation != consequence authority.
- Preserve failures, dissent, historical branches, and counterevidence.

For any material PR, explicitly state the target effect, metaphor/literal split, simplest viable mechanism, existing mechanisms searched, residual CapabilityDeficit, verification plan, and why added complexity is warranted.

## Open-source-first models and software

Current founder direction (2026-09-30): use locally served, freely licensed AI
models and mature free software across egregore and its connected organs.
Read `docs/OPEN_SOURCE_STACK.md` and
`docs/intent/INTENT-20260930-open-source-first.json` before adding model/tool
dependencies. Normal AI routing must not select a paid provider merely because
an API key exists. Search popular repositories, then verify the actual license,
maintainer activity, hardware fit and whether examples call paid backends.
Local model weights do not make rented hardware or exclusive data free.
This changes implementation selection, not Kernel consequence authority.
