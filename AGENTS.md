<!-- dec24-canonical-alignment -->
> **CANONICAL ALIGNMENT (December 24, 2026 — Read First):**  
> Start with [`docs/FOUNDER_CANONICAL_ALIGNMENT.md`](docs/FOUNDER_CANONICAL_ALIGNMENT.md), [`docs/collaboration/PRODUCTION_LINE_SOP.md`](docs/collaboration/PRODUCTION_LINE_SOP.md), and [`BOARD.md`](BOARD.md). Private cross-model context lives in `dababiyoda/uniimente-context`.  
> **Quick Boot:** `python3 scripts/factory_boot.py --status` · **Alchemy Search:** `python3 scripts/alchemy_search.py "<topic>"`  
> Key Dec 24 rulings: (1) Turnkey downloadable GREG App ("Press Turn On") on always-on dedicated hardware + Computer Use is the build priority; (2) Graduated 8w–8m Dry-Run → Founder Grading Floor → 100% autonomous digital enterprise organs + morphogenetic funnel expansion; (3) Shared Regenerative Treasury + Per-Organ Metabolic Homeostasis; (4) **Hard separation:** personal offline businesses are out of scope; (5) **Zero deletion:** tag `archive/lineage/*` + catalog before closing any git-verified contained PR; (6) Git-native 6-Station Factory (`work_orders/*.yaml`, `S2 != S3 != S4`). Historical sections below are preserved unchanged for lineage.
<!-- /dec24-canonical-alignment -->

> **Team entry:** Before new or resumed work, read [the pinned founder Discussion](https://github.com/dababiyoda/uniimente-kernel/discussions/89), follow [START_HERE](docs/collaboration/START_HERE.md), and refresh [work claims and handoffs](https://github.com/dababiyoda/uniimente-kernel/issues/96). Check relevant open branches and PRs before editing; searching only `main` is insufficient. Record your actual session identity, bounded scope, base/head, overlap split, acceptance evidence and integration destination. A claim coordinates work; it grants no authority. From a cloud session, where the github.com page is unreachable and the GitHub connector has no Discussion tool, read it with `curl -sS https://api.github.com/repos/dababiyoda/uniimente-kernel/discussions/89` (public REST API, no credential).

> **Cognition continuity:** also read `docs/PROJECT_COGNITION_CONTINUITY.md` for continuous source ingestion, context checksum, repository registry, propagation receipts, and the anti-context-loss test.

# UNIIMENTE Agent Entry Contract

<!-- canonical-reading-order -->
## Canonical reading order

Six entry files (this one, `CLAUDE.md`, `README.md`, `CONTRIBUTING.md`,
`.github/copilot-instructions.md`, `docs/collaboration/START_HERE.md`) each had their own
"read first" list, in five different orders. This block consolidates them into one sequence.
It adds and removes no obligation. Every other entry file points here. If this order ever
disagrees with a founder record, the founder record wins: the latest explicit founder
instruction outranks everything else (`docs/PROJECT_SOURCE_CENSUS_2026-09-26.md`,
conflict-resolution hierarchy).

1. **Coordinate.** Discussion #89 (from a cloud session:
   `curl -sS https://api.github.com/repos/dababiyoda/uniimente-kernel/discussions/89`);
   `docs/collaboration/START_HERE.md`; the **newest** comments on work board #96 (the comment
   API pages oldest first); the open PRs for what you will touch. Work on the integration
   branch the board names, not `main`. Post a bounded claim before editing.
2. **Latest founder corrections and complete destination.** Read the top entries of
   `docs/FOUNDER_INTENT_LEDGER.md` (newest first), then
   [the current full-machine source route](docs/BACKCAST_GPS.md#source-route).
   It links the whole Body + Organs + Mind destination, all 55 Foundry obligations,
   the five-layer Mind and A–Y repertoire, and exact pending founder-source revisions.
   Pending #295 holds the November 11–12 direction outside this integration tree;
   read the pinned sources there rather than treating an older local ledger as complete.
   Refresh its head and later corrections before a material decision. A pending source
   is intent evidence, not proof of integration or runtime authorization.
3. **Procedure.** `docs/PROJECT_COGNITION_SOP.md`, `docs/PROJECT_COGNITION_CONTINUITY.md`,
   `docs/PROJECT_SOURCE_CENSUS_2026-09-26.md`.
4. **Doctrine.** `docs/FOUNDER_EFFECT_COMPILER.md`, the rest of
   `docs/FOUNDER_INTENT_LEDGER.md`, `docs/RECURSIVE_COLLABORATION_PROTOCOL.md`,
   `docs/UNIIMENTE_FINAL_BUILD_ORDER.md`, `docs/CANONICAL_EXECUTION_ORDER.md`.
5. **Your task.** Use the table below.

| If you will… | Read first |
|---|---|
| reconstruct the beginning-to-completion route | [BACKCAST_GPS.md § Current full-machine route](docs/BACKCAST_GPS.md#current-full-machine-route); this projects existing `greg/path.json`, including N0–N10, P0–P13 and preserved horizons |
| choose the next build or claim completion | `python -m greg path --build` beside `python -m greg path`; `acceptance/directive-sections.json`, `acceptance/directive-asks.pin.json`, and `foundry/completion.yaml`; recorded outcomes on the exact candidate, not static labels |
| work without access to the ChatGPT Project | [the eleven original project sources and hash manifest](docs/intent/sources/project-context-2026-11-12/README.md), the exact GitHub sources in the route above, and [source-access limits](docs/collaboration/CONTEXT-ROUTE-2026-11-12.md#source-access); the historical census is metadata, not universal raw-chat access |
| change any code | `docs/ARCHITECTURE.md` § Current module map, then the package `README.md` |
| touch the Constitution, authority, identity, the Gate or founder keys | `governance/integrity/README.md`; these need a founder signature |
| touch a frozen evaluation or evidence bundle | its `freeze*.json` and README; new runs get new paths |
| add a dependency or model | `docs/OPEN_SOURCE_STACK.md`, `docs/intent/INTENT-20260930-open-source-first.json` |
| open a PR | `.github/pull_request_template.md` and `docs/collaboration/RECEIPT.md` |
| find any document | `docs/README.md`; for collaboration records, `docs/collaboration/INDEX.md` |

**Working facts**

| Fact | Value |
|---|---|
| Tests | `python -m pytest` (deps `requirements-dev.txt`); about 90 minutes in full. Run the files that import what you changed first. Frozen-history tests need `git fetch --unshallow` |
| Constitutional integrity | `python -m governance.integrity --check` |
| Verifier | `python verifier/v2/verify.py` (V1–V5) |
| Before running tests | `python scripts/dev_env_check.py` names missing modules, a tmpfs `/tmp`, a shallow clone and missing bubblewrap, pdftotext or Playwright: failures that come from the machine, not the code |
| Land unfinished work (integrator) | the **intake queue** at the top of the newest `docs/collaboration/BRANCH-CATALOG-*.md`: open PRs that merge into the line with no conflict today, smallest first. Take from the top; a clean merge still needs its tests and review |
| Find a document, record or branch | `docs/CATALOG.md` (every file under `docs/`, by area, kind and date) and the newest `docs/collaboration/BRANCH-CATALOG-*.md` (every branch: finished or not, and which PR carries it) |
| Structural review | `python scripts/repo_review.py` (map, layering, mutation-gate liveness; `--lint` adds a ruff trend); cadence in `docs/REVIEW_CADENCE.md` |
| CI | `.github/workflows/canonical-ci.yml` (job 1 is the full suite; the mutation gates run in their own job; read the file for the current job list rather than trusting a count here), plus `directive-completion.yml`, `build-frontier.yml`, `collaboration-receipt.yml` |
| Live branch | the integration branch named on #96 (today `claude/greg-full-machine-completion-whgiee`, draft #196). `main` is behind it |
| Friction to report | `.github/ISSUE_TEMPLATE/contributor-friction.yml` |

The rest of this file is kept as written.

Current gate repair and source-coverage correction: read
`docs/collaboration/GREG-GATE-REPAIR-20260930.md` and
`docs/intent/INTENT-20260930-MASTER-BUILD-GATE.json` before claiming independent
closure verification or a successful first-body install. The 81-open-PR snapshot
is partial source coverage, and VEPMC remains externally unverified at zero.
A structurally complete VEPMC row moves `greg path` only at the founder tier
(`greg/metrics.py` `founder_tier`); that tier is not external verification.

**Foundry delivery scope (2026-09-27):** Read `docs/intent/INTENT-2026-09-27-FOUNDRY-55.json`. All 55 numbered systems remain binding build obligations, each with integrated executable behavior, meaningful tests and reproducible evidence. `foundry/arsenal.py` is a selection catalog, not completion proof. Bounded sequencing does not delete an item; removal/substitution needs Alfonso's explicit approval. Alfonso currently owns no Mac, so body hardware is undecided. No new deployment or consequence authority follows from this build order.

## Controlling founder correction — complete machine, 2026-10-01

**BODY + ORGANS + MIND = GREG / UNIIMENTE is the fixed completion boundary.**
Read `docs/intent/INTENT-20261001-FULL-MACHINE-COMPLETION.json` and its verbatim source.
A seed, experiment, sandbox, benchmark, PR, smallest falsifiable build or VEPMC milestone is an intermediate sequencing unit, never the project stopping condition. A narrow PR does not narrow the machine.

Reconstruct that whole boundary; select the highest-priority unfinished dependency; implement the smallest rigorous increment; verify and integrate it; **automatically resume the parent objective and the next unblocked requirement**. Continue until the currently achievable machine is executable and integrated, or an item has a precise founder-only action, genuine external dependency, or demonstrated technology limit. Finish unrelated achievable work while an item is blocked. Build the strongest defensible approximation and retain the backcast for technology limits. A registry, placeholder or prose cannot substitute for feasible executable machinery.

Founder-use evidence may remain pending. VEPMC remains an authentic body/use milestone; it does not forbid building the remaining machine before Alfonso's sustained use. Keep one canonical runtime, institutional memory and authority spine; implementation creates no deployment, activation, expenditure, publishing or contact authority. The existing signed gates, refusal, consent, welfare, pause/revocation and shutdown limits remain effective.

## Earlier founder correction — real product over laboratory output

Read `docs/intent/INTENT-2026-09-26-REAL-PRODUCT-METABOLISM.json` and its verbatim source **before choosing new work**.

The repository is developmental substrate for the real GREG product. Mine experiments, simulations, failures, duplicates and superseded architectures for mechanisms; then PRODUCTIZE, EXTRACT, RECOMBINE, RETAIN_AS_EVIDENCE, ARCHIVE, or KILL_ACTIVE_COMPLEXITY. Historical work does not earn canonical ownership from sunk cost.

A substantial coding session must answer: **What can the actual GREG now do that it could not do before?** Tests, sandboxes, simulations, benchmarks and documents verify product work; they are not the product milestone. Prioritize the verified embodied path while completing every currently achievable Body + Organs + Mind requirement; VEPMC does not gate unrelated reversible implementation.

Do not create another framework to implement this rule. Apply it to `greg/` and the existing canonical owners.


This repository is the canonical institutional control plane for **UNIIMENTE: Artificial Egregore**.

**Latest founder correction (2026-10-19):** Read [Universal Substrate Elevation](docs/intent/INTENT-20261019-UPWARD-ASCENT.md). Convergence must produce a demonstrated capability dividend, not stop at consolidation or archival. Apply Mechanism Recombination Foundry to material duplication and not-yet-elevated substrate; preserve the complete founder vision as the acceptance floor. This changes development requirements, not runtime authority.

Current product correction: `docs/intent/INTENT-GREG-EMBODIED-2026-09-11.md`.
GREG's interface belongs to a persistent operating layer above the founder's
computer OS. Background mission continuity and authorized computer use are core
requirements. Human collaborators and replaceable cloud mechanics remain valid.
Use verified embodied missions to test integration without making founder-use evidence a stopping gate for buildable machinery. Preserve
history while choosing one active semantic owner; autonomy never creates authority.

Before substantive work, read:

0. `docs/PROJECT_COGNITION_SOP.md`
0a. `docs/PROJECT_SOURCE_CENSUS_2026-09-26.md`

1. `docs/FOUNDER_EFFECT_COMPILER.md`
2. `docs/FOUNDER_INTENT_LEDGER.md`
3. `docs/RECURSIVE_COLLABORATION_PROTOCOL.md`
4. `docs/UNIIMENTE_FINAL_BUILD_ORDER.md`
5. `docs/CANONICAL_EXECUTION_ORDER.md`

For the first owned-computer body, persistent GREG product effect and its current experimental boundary, read `docs/intent/INTENT-2026-09-22-FIRST-BODY.json` and `docs/collaboration/FIRST_BODY_DECISION_2026-09-22.md`. A shell, host, agent or organ may not create a second authority plane.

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

## Developmental inheritance (founder correction 2026-09-30)

A founder correction reroutes; it does not delete. Before superseding, closing or archiving anything material, name the axis that changed (hardware, sequence, timing, provider, interface, implementation mechanism, scale, maturity, budget, authority, immediate priority, or final intended effect), answer the nine-question inheritance test, and place it on `greg/path.json` with one of ten classes in `docs/collaboration/DEVELOPMENTAL-INHERITANCE-2026-09-30.json`. Never use "outdated" as a terminal label. Not now is not never; wrong implementation is not wrong destination. Exactly one node is operationally primary (`greg path`). Enforced by `tests/unit/test_developmental_inheritance.py`; intent `docs/intent/INTENT-2026-09-30-DEVELOPMENTAL-INHERITANCE.json`.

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

## GREG body (2026-09-25)

Integration candidate (2026-10-22): the branch named on work board #96 (today `claude/greg-full-machine-completion-whgiee`, draft #196). It carries the 2026-09-30 converged path `claude/uniimente-greg-reconciliation-39syff` (#137) through #178 and its descendants; lineage dispositions in `docs/collaboration/GREG-RECONCILIATION-2026-09-30.md`. Stack new GREG work on the board's candidate, not on #137, #122 or the Chromebook line separately.

The product runtime is `greg/` (persistent body, signed founder commands, missions, Capability Genesis, morning tribunal) under `INTENT-2026-09-25-EGREGORE-ECOLOGY`. It composes the canonical Gate, ledger and spine and owns no policy. Read `greg/README.md` and `docs/collaboration/GREG-BODY-DECISION-2026-09-25.md` before changing it.
