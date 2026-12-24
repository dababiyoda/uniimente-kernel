# UNIIMENTE team entry and parallel-work routing

Status: bounded contributor-workflow experiment requested by Alfonso on 2026-10-21.
This guide routes existing SOPs and work; it grants no merge, deployment, spending,
publishing, credential or live-activation authority.

## Start every new or resumed session here

1. Read the [pinned founder Discussion](https://github.com/dababiyoda/uniimente-kernel/discussions/89), including its coding operating system section. From a cloud session the github.com page returns 403 through the egress proxy and the GitHub connector has no Discussion tool; the public REST API serves the same text without a credential: `curl -sS https://api.github.com/repos/dababiyoda/uniimente-kernel/discussions/89` (body field; comments at `.../discussions/89/comments`). Verified 2026-10-22 from a Claude Code cloud session.
2. Read repository AGENTS.md, CLAUDE.md when applicable, and instructions under the paths you will edit.
3. Read the [Founder Effect Compiler](../FOUNDER_EFFECT_COMPILER.md), [Founder Intent Ledger](../FOUNDER_INTENT_LEDGER.md), [Recursive Collaboration Protocol](../RECURSIVE_COLLABORATION_PROTOCOL.md), [Final Build Order](../UNIIMENTE_FINAL_BUILD_ORDER.md), and [Canonical Execution Order](../CANONICAL_EXECUTION_ORDER.md).
4. Open the [existing work control board](https://github.com/dababiyoda/uniimente-kernel/issues/96), its latest comments, relevant open PRs and their latest handoffs. Verify actual branch heads before choosing a base. Read the board's newest comments, not its first page: the GitHub connector's `issue_read` comment pages start with the oldest, so page 1 shows claims that may have expired hours ago. Take the issue's `comments` count from `curl -sS https://api.github.com/repos/dababiyoda/uniimente-kernel/issues/96` and read the last page of `.../issues/96/comments?per_page=100&page=N` (fresh-receiver report, #96 comment 6341046052).
5. Read the applicable [Project Cognition SOP at inspected candidate eb795c7d](https://github.com/dababiyoda/uniimente-kernel/blob/eb795c7dafd93c19306b9bf45f0d68ce3cc995e0/docs/PROJECT_COGNITION_SOP.md) and [continuity addendum](https://github.com/dababiyoda/uniimente-kernel/blob/eb795c7dafd93c19306b9bf45f0d68ce3cc995e0/docs/PROJECT_COGNITION_CONTINUITY.md). These pinned links provide discoverability while those files are absent from main; they do not adopt that candidate as the product trunk. Record the revision actually read and reconcile later authenticated corrections.
6. Follow the six SOPs below and use the [version-2 receipt](RECEIPT.md). They consolidate the inspected September bootstrap into this entry point. Prior #95 remains provenance, not a second install target.
7. Consult [repository routing and adoption](ROLLOUT.md); review pending pins and source-head intake before integration.

Completion boundary: **BODY + ORGANS + MIND = GREG / UNIIMENTE**.
A component, seed, benchmark, PR or founder-device milestone cannot silently narrow
that destination or block unrelated authorized work.

The Discussion is the human-facing front door. Versioned records preserve exact
SOP revisions. Issue #96 routes live assignments. A PR carries implementation
evidence. These are complementary surfaces, not competing policy authorities.
A file or Discussion does not automatically configure every external AI client.

## Before editing: establish a real work claim

Post one bounded claim on the existing relevant work item and link it from #96.
Do not write a new implementation before searching open branches and PRs for the
same intended effect; searching only main already caused a duplicate compiler.

Use this compact record:

- Task / intended observable outcome:
- Founder intent and Discussion reference:
- Implementer: actual agent/session identifier, not merely the shared GitHub login:
- Repository, branch, full base SHA and current head SHA:
- Files or interfaces owned for this task:
- Existing overlapping PRs inspected and agreed split:
- Acceptance behavior and evidence required:
- Claim recheck time, in UTC:
- Reviewer / integrator: named, or explicitly unassigned:
- Integration destination: explicit branch and pinned base; unconfirmed if disputed:
- Next action / blocker / stop condition:

A self-posted claim is a notice, not an atomic lock or a new source of authority.
Refresh competing claims immediately before an overlapping edit. Two simultaneous
claimants must acknowledge the split or get a maintainer decision before editing
the shared surface. Expiry alone never permits overwriting another worker.
Unrelated work continues.

## Work in parallel without creating parallel products

- Split by independent outcomes and interfaces; use a separate branch/worktree per work package.
- One implementer per overlapping live concern at a time. Shared mission, authority, spend, appraisal and confinement changes need an agreed split or serialized integration.
- Multiple PRs from one session may be an intentional stack. Record the stack and count sessions separately from PRs.
- Intentional competing experiments are permitted when explicitly declared, bounded and separately evaluated. They must not silently claim the same canonical implementation.
- Keep frozen evaluations identified by source commit, original path and digest. Use unique new run paths; never overwrite another lineage's frozen evidence.
- A useful duplicate is substrate: compare behavior, extract or recombine distinct mechanisms, preserve provenance and negative results, and integrate the justified result into one active owner. Do not delete evidence or keep a second authority plane.
- Keep unfinished work recoverable: `python scripts/checkpoint_work.py save` before a risky step and before you stop. It stores every worktree's unfinished files in git and changes nothing. Restoring brings back files, never a grant, approval or lease.
- Run anything that could delete, reboot or reconfigure a machine through `scripts/disposable_host.py`, never directly. If files or state vanish and you cannot say why, find the cause before you run the command again ([incident of 2026-12-23](../incidents/2026-12-23-shared-tmp-wipe.md)).
- Record a material experiment with: hypothesis, environment, baseline, change, expected and actual result, other explanations, limits, and what would overturn the conclusion. A queued job is not a pass, and a simulated platform is not that platform.
- Do not invent a fresh convergence trunk whenever a base moves. Use the acknowledged integration destination; unresolved ownership blocks only the affected merge.
- One branch, one open PR. When a branch's destination changes, open the PR to the new destination and, in the same session, close the old one with section 53's nine items recorded in `docs/collaboration/KERNEL-PR-PLACEMENTS.json` (or after confirming its head is on the line). Two open PRs on one head run CI twice on the same commit and report each route's failures on the other (#137 and #380, 2026-12-15). `scripts/branch_catalog.py` lists duplicate routes, and open PRs whose work is already on the line, under "Routes that need an owner's decision"; the weekly review publishes it. Closing someone else's PR stays its owner's or the founder's call.

## Integration and review

The integrator records source PR, exact source head, destination head, disposition
(merged, ported, pending or evidence-only), conflict decisions and verification.
An ancestor test alone cannot prove that a separately ported mechanism is absent.

Capture integration source heads before starting. If a producer moves, list its
new delta as pending; do not claim the candidate includes latest work. Recheck
heads and relevant claims before handoff. Producers keep preparing independent
changes; the integrator batches agreed snapshots instead of chasing moving heads
without a boundary. Do not force-push or alter another session's branch.

Independent review requires a different actual reviewer/session. One model using
five lenses is self-review and must be labelled that way. Material decisions keep
the existing five perspectives, alternatives, exactly two strengthening passes,
dissent, rollback and authority analysis. Keep small fixes proportionate.

## Handoff and resume

Before ending or changing scope, publish: what GREG can now do; exact base/head;
changed files and contracts; commands and actual results; first failures; remaining
risks; frozen evidence locations; integration disposition; next owner/action; claim
release or renewed recheck time. If no receiver acknowledged, say unassigned.

On resume, reread the board, heads and handoff. Do not treat a prior read receipt,
green CI on another commit, or a dated audit as current coordination truth.
Unknown execution outcomes require reconciliation, not blind retries.

## Adoption and a decisive process test

This routing change is draft until merged. Existing branches and organ entry
points must explicitly adopt its eventual immutable revision; do not claim
project-wide propagation from a Kernel PR. Clients that ignore repository
instructions need an explicit saved startup instruction pointing here.

First verify two fresh sessions can independently enter through normal instruction
files, find Discussion #89 and #96, identify an overlapping task and agree a split
before editing; then verify a receiver resumes one handoff without founder
reconstruction. Current results and limits are recorded in [VALIDATION.md](VALIDATION.md); a sandbox rehearsal does not prove adoption by existing Claude conversations.
No new agent runtime or scheduler is enabled.

For the first five completed coordinated PRs, use #96 to record duplicate-work
events, stale-base rework, successful handoffs and founder interventions. Simplify
the process if its burden exceeds the rework it prevents. Document counts and
self-declared reading are not proof of teamwork.


## Six SOPs

### SOP-01: Boot and establish inspection truth

**Trigger:** a new session, resumed session, changed base or material scope change.
**Owner:** the worker starting the task. **Input:** request, repo and known handoff.

Read the entry point and relevant sources above. Resolve repo, branch, full base
and head SHA; inspect status and preserve unrelated work. Inspect current open PRs
for the affected concern, not every file in every repo. State what was unavailable.

**Output:** the PR receipt's read_set and intent_refs, with actual revisions.
**Done:** the worker can explain the outcome, current owner, evidence gap and
stop condition without guessing. **Exception:** missing authority/source means
safe inspection or draft-only work, not silent permission. **Rollback:** no edits
made. **Review trigger:** ref change, contradiction or missing handoff.

### SOP-02: Claim one bounded work item

**Trigger:** before editing. **Owner:** assigned implementer; maintainer resolves
collisions. **Input:** boot record and issue/PR search.

Use an existing issue/PR when it covers the task. Record scope, touched interfaces,
branch/base, implementer, intended proof and an explicit claim expiry/recheck time.
A claim is a coordination notice, NOT a distributed lock or capability grant.
Recheck immediately before overlapping edits. If another worker owns the same
scope, contribute review or agree a split; never erase or force-push their work.

**Output:** one work-item link; a bounded claim comment and stop condition.
**Done:** ownership and the next action are legible. **Exception:** unresolved
collision stops overlapping edits, not all analysis. **Rollback:** release the
claim in a comment and preserve its evidence. **Review trigger:** expiry, handoff,
base movement or unexpected overlap. Do not create an issue for every tiny edit.

### SOP-03: Deliberate in proportion to consequences

**Trigger:** a design choice. **Owner:** implementer records; authorized human
rules on material authority and adoption. **Input:** scoped outcome and evidence.

For lightweight fixes, record intent, scope, checks and rollback; no five-role
ceremony. For standard or constitutional changes, use the existing protocol with
five explicit perspectives: Founder-Intent Steward, Systems Architect, Adversarial
Reviewer, Operator and Maintainer, Evidence and Welfare Guardian. These complement
the existing Builder/Adversary/Operator/Beneficiary/Constitutional labels; do not
lose any perspective by renaming it. One model using five lenses is NOT five
independent reviewers. Identify who actually reviewed or ran each test.

Compare baseline, do nothing, simplest viable alternative, strongest competitor
and reversible experiment. Perform EXACTLY TWO strengthening passes. Pass 2 must
account for every Pass-1 disadvantage. Preserve rejected alternatives, revival
criteria, dissent, residual risks, migration and rollback. New material evidence
creates a linked decision, not an invisible third pass.

**Output:** linked deliberation and one decision (RETAIN, REGRESS, KILL, DEFER,
EXPERIMENT or NEEDS_FOUNDER_DECISION). **Done:** evidence and authority support the
next bounded step. **Exception:** contested authority stays pending.
**Rollback:** keep the record and decline implementation. **Review trigger:** new
material evidence, changed scope or a recorded dissent threshold.

### SOP-04: Implement and prove the bounded change

**Trigger:** permitted implementation. **Owner:** implementer; a different reviewer
where independence is required. **Input:** task and appropriate decision.

Start from the verified intended base; use a dedicated branch. Reuse canonical
mechanisms. Keep governance, runtime migrations and deletion separate. Test the
smallest decisive behavior, negative cases and relevant regressions. Keep the
first failing result as well as the final result. Record command, environment,
revision, output location and limits. A fixture, unit test, model claim, sandbox,
real effect, independent verification and commercial result are different tiers.

**Output:** scoped diff and reproducible evidence. **Done:** declared checks have
actual results or explicit not_run reasons; unexpected failures are visible.
**Exception:** no environment or credentials means not_run, never invented success.
**Rollback:** close the draft or revert the scoped change while retaining evidence.
**Review trigger:** regression, authority change, dependency drift or new surface.

### SOP-05: Review, adopt and hand off

**Trigger:** ready for review or session ending. **Owner:** implementer for the
receipt; authorized human for adoption. **Input:** diff, test trail and dissent.

Keep unreviewed material work draft. Fill the receipt below with exact PR base/head
and guide revision. Link the decision, tests and next owner. The receipt check
validates metadata only; it neither proves reading nor grants permission. Required
reviews, protected branches and scoped credentials are separate controls.

**Output:** PR + durable handoff stating what changed, what did not, evidence,
remaining failures, owner, next action and stop condition. **Done:** another worker
can resume without asking the founder to reconstruct the session. **Exception:**
unknown outcome becomes a reconciliation task, never a blind retry.
**Rollback:** revert only the authorized adopted diff; preserve original records.
**Review trigger:** head/base movement, reviewer objection or a failed check.

### SOP-06: Improve the process without creating bureaucracy

**Trigger:** first five completed pilot PRs, or a material handoff failure.
**Owner:** maintaining reviewer, with Alfonso deciding changes to obligations.
**Input:** actual handoffs and review outcomes, not self-scored productivity.

Measure complete handoffs / all pilot PRs, stale-context rework, duplicate work,
time to a correct first action and founder interventions per accepted change.
Baseline is NOT_MEASURED. Compare against the prior lightweight workflow. Keep or
simplify the protocol based on evidence; a larger document count is not progress.

**Output:** one linked improvement decision using two passes if material.
**Done:** measurable improvement or an explicit rollback. **Exception:** noisy or
incomparable samples remain inconclusive. **Rollback:** remove the burden causing
harm, keep lineage and safe boundaries. **Review trigger:** five pilot completions,
more rework, lower comprehension, or a failed handoff. No recurring job is enabled.


## Client startup and unavailable sources

Claude Code enters through CLAUDE.md, other repository-aware workers through
AGENTS.md. Client-specific instructions may route to that same root contract;
never paste the full SOP into many files. For a client without discovery, save:

> Before new or resumed UNIIMENTE work, read this repository's AGENTS.md and its
> pinned guide. Open Discussion #89, board #96 and relevant open PRs. Resolve exact
> heads, existing task owner and previous handoff. Claim bounded files/interfaces,
> agree any overlap before editing, and retain evidence and the next owner.

Installing repo files does not modify a user's global Claude configuration,
local hooks, terminal sessions or another machine. If a required source cannot
be read, record the URL/path and reason, continue safe independent inspection,
and pause edits that depend on the unavailable coordination state. Do not treat
an unavailable Discussion as empty or silently substitute an old cached board.

## Lifecycle and integration contract

Use proposed -> claimed -> working -> review -> integration_pending -> integrated
for work status, or blocked/released with reason. These are work statuses, not
founder-intent lifecycle states. No worker may mark itself independently reviewed.
A transfer is pending until the named receiver acknowledges the exact source head;
receipt validation checks the declaration only. Recheck the assignment on resume.
For a stack, record one session identity and link dependent PRs; parallelism is
counted by independently scoped workers, not PR count.

The integrator owns one declared intake batch, not all ongoing development.
Record each source/head and its destination/head, intended acceptance behavior,
disposition and test result. Accept a new producer head only through a new intake
row. Preserve rejected deltas with reason and revival evidence. No cross-repo
claim silently transfers constitutional, runtime, contract or deployment ownership.

## Receipt check and rollout boundaries

The reusable workflow validates self-reported metadata without checking out code,
using secrets, making network calls, or executing text from the receipt. It cannot
lock files, authenticate acknowledgment links, detect every semantic duplicate,
prove reading, or force a running session to refresh. A contributor can change a
PR's workflow, so a green metadata check is not a tamper-proof enforcement gate.
Repository protections and authorized review remain separate. Base movement can
make prior results stale: refresh base/head and revalidate immediately at intake.

Adopt the kernel package first, then consumer pins. Preserve immutable source
commits or repin after squash/rebase. Never require a status name before observing
it on the adopted workflow. Rollback removes any newly required status rule before
removing the workflow, then reverts only this package. Preserve historical records,
failed tests and unrelated branch work. Stop this experiment if the process adds
more coordination burden than the first five completed PRs save.

Claude client verification: in the target Claude Code session, run `/context` and
check Memory files for this checkout's entry instructions. Confirm the actual
source pin and live claim in the session; text files provide context, not enforced
configuration. Official reference inspected 2026-10-21:
https://code.claude.com/docs/en/memory . This task does not modify global hooks.
