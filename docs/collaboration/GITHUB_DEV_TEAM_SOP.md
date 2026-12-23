# Dev-team SOP

For every person and coding agent working in `uniimente-kernel`, `DALEOBANKS`, `WealthMachineIntelligence` and `RAILSCOUT`. Set by the founder on 2026-12-23. It applies until #196 is on `main` or the founder ends it. A later instruction from the founder outranks it.

**The aim:** BODY + ORGANS + MIND = GREG / UNIIMENTE, doing real work for the founder. The number of branches, pull requests or tests is not progress.

## Before your first edit

1. Read the [Control Board](https://github.com/dababiyoda/uniimente-kernel/issues/554). It holds the one queue and its order. The session named at the top of the board keeps the order by hand; a daily job refreshes only the counts and lists below it. So read the pull request's current commit and state before you start: someone may have finished it.
2. Take work from the queue: repair a red pull request, resolve a conflict, or combine two that overlap. Do not open a new feature branch.
3. Say what you are taking, and your session, in a comment on [#96](https://github.com/dababiyoda/uniimente-kernel/issues/96). If another session has it, choose something else.
4. Deliver the repair in one of two ways:
   - **The pull request is yours, or its author agrees on #96:** push normal commits to its branch. Never force-push.
   - **Anything else** (no answer, or no author named): open one branch, `repair/<number>`, as a draft pull request *into that pull request's branch*. The author, or the integrator, takes it from there. This is the one kind of new branch allowed.
5. Check the locked paths below. A pull request that touches one waits for the founder.

## Where a pull request goes

- **Base it on `main`.** Do not stack it on another pull request, or on a branch that fails.
- **One exception, in `uniimente-kernel`:** GREG's code is not on `main` yet. It is on the integration line, `claude/greg-full-machine-completion-whgiee` (#196). Work on GREG is based on that line until it reaches `main`. [START_HERE](https://github.com/dababiyoda/uniimente-kernel/blob/claude/greg-full-machine-completion-whgiee/docs/collaboration/START_HERE.md) has the line's own rules.
- **Keep it a draft** until its checks pass and it merges cleanly.
- **Begin the description with the answer to:** *What can actual GREG or its connected organs do after this merge that they could not do before?* If the answer is "nothing, this is maintenance", say that.

## Draining without losing anything

- When two pull requests overlap, do not write a third. Move the strongest parts into one of them, and name in its description each pull request and commit a part came from.
- Leave the other one open until its content is in the merged one. Then its author may close it, naming where the content went. The branch stays. Anyone else asks the founder.
- Never delete a branch, force-push someone else's branch, or drop a failed result.
- Never skip or weaken a test to make a check pass.

## Labels

A daily job sets these from the real checks and real merges. Do not set them by hand.

| Label | Meaning | What to do |
|---|---|---|
| `alignment:green-ready` | Not a draft, based on `main` or the integration line, its tests ran and passed on this commit, no conflict, no locked path | Ready for merge review. Compare the commit on the board with the pull request before merging |
| `alignment:ci-fix-needed` | A check failed, or it conflicts with its own base: `main`, the integration line or another branch | Repair it before starting anything else |
| `alignment:stack-blocked` | A draft | Finish it, or mark it ready once its checks pass |
| | Based on another pull request's branch, or contains another open one | Land that one first. A `repair/<number>` is the exception: it goes into the branch it repairs first |
| `alignment:founder-gate` | Touches a locked path, or merging it would change one. Can stand beside another label | Wait for the founder |

No state label means its checks have not finished, or none have run. Wait; there is nothing to repair yet.

In the other three repositories the daily job can write labels only after the founder saves a token for it. Until then their labels are from 2026-12-23. The board is computed for all four either way.

## Who merges

- **Into `main`:** the founder.
- **Into the integration line:** the integrator named on [#196](https://github.com/dababiyoda/uniimente-kernel/pull/196). Three things first: a clean merge, passing tests on the merged result, and a review by someone who did not write the change. The pull request names that reviewer and links the findings. That the integrator merges here is existing practice; the outside review is now required. The founder's recorded permission covers `.github/` only.
- **A `.github/` change into the line:** the integrator may merge it too (founder, 2026-12-23), under the [collaboration protocol](../RECURSIVE_COLLABORATION_PROTOCOL.md). On top of the three things above, the pull request links its deliberation record: five roles, alternatives, exactly two passes, dissent, rollback. One record may cover several small edits if it names each.
- **Still the founder's, on every branch:** every other locked path. Also any change that removes or weakens a check, gives a workflow more permissions or a secret, or lets pull-request code run with a token that can write. A check is weakened when it can pass where it failed before, even if it still runs: a job, step, test path or gate that no longer runs, `continue-on-error`, `|| true`, a lower threshold, a narrower test selection. If the author and the reviewer disagree, the founder decides.
- **After the founder merges something into `main`,** the integrator merges `main` into the line and regenerates `docs/CATALOG.md`, so both carry the same rules.

The reasons and the dissent are in [the decision record](deliberation-line-merge-authority-20261223.json).

## The two accounts

- **`dababiyoda`** is the founder's. Almost every agent session works through it today, so GitHub cannot tell those agents from the founder.
- **`Artificial-Egregore-Uniimente`** is the egregore's own (founder, 2026-12-23). It contributes, and it proposes changes, including to the egregore itself. It does not approve or merge its own work. Any wider access is a separate founder decision.

GitHub enforces part of this (read on 2026-12-23): no branch can be deleted, `main` and the integration line cannot be force-pushed, and `main` changes only through a pull request. It does not enforce who merges. CODEOWNERS only asks for a review, and both accounts could merge into `main` today. That part relies on everyone keeping it.

## Only the founder

Merging into `main`. Approving a change to a locked path, apart from `.github/` on the line as above. Ratifying `constitution/constitution.ucl`. Changing `policy/consequence_gate.py`. Setting `LIVE=true`. Spending money. Credentials. Contacting anyone outside. Closing someone else's pull request. Deleting a branch.

Locked paths (`.github/CODEOWNERS`): `constitution/`, `authority/`, `policy/consequence_gate.py`, `.github/`, `AGENTS.md`, `CLAUDE.md`, this SOP, `scripts/github_alignment_engine.py` and `scripts/setup_github_pro_controls.sh`.

## What each repository is for

| Repository | Role |
|---|---|
| `uniimente-kernel` | Law, authority and evidence, and GREG's body and mind |
| `DALEOBANKS` | Public voice and signals. `LIVE=false` until the founder changes it |
| `WealthMachineIntelligence` | Finds and tests business opportunities |
| `RAILSCOUT` | Looks for recurring money held up by broken proof or settlement |
