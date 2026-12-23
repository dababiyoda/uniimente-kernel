# Dev-team SOP

For every person and coding agent working in `uniimente-kernel`, `DALEOBANKS`, `WealthMachineIntelligence` and
`RAILSCOUT`. Set by the founder on 2026-12-23. It applies until `main` is drained. A later instruction from the
founder outranks it.

**The aim:** BODY + ORGANS + MIND = GREG / UNIIMENTE, doing real work for the founder. The number of branches, pull
requests or tests is not progress.

## Before your first edit

1. Read the [Control Board](https://github.com/dababiyoda/uniimente-kernel/issues/554). It holds the one queue and its order.
2. Take work from the queue: repair a red pull request, resolve a conflict, or combine two that overlap. Do not open a
   new feature branch.
3. Say what you are taking, and your session, in a comment on [#96](https://github.com/dababiyoda/uniimente-kernel/issues/96). If another session has
   it, choose something else.
4. Push to the pull request's own branch if it is yours. If another session owns it, post the fix on that pull request
   or on #96. Do not push to it.
5. Check the locked paths below. A pull request that touches one waits for the founder.

## Where a pull request goes

- **Base it on `main`.** Do not stack it on another pull request, or on a branch that fails.
- **One exception, in `uniimente-kernel`:** GREG's code is not on `main` yet. It is on the integration line,
  `claude/greg-full-machine-completion-whgiee` (#196). Work on GREG is based on that line until it reaches `main`.
  [START_HERE](https://github.com/dababiyoda/uniimente-kernel/blob/claude/greg-full-machine-completion-whgiee/docs/collaboration/START_HERE.md)
  has the line's own rules.
- **Keep it a draft** until its checks pass and it merges cleanly.
- **Begin the description with the answer to:** *What can actual GREG or its connected organs do after this merge that
  they could not do before?* If the answer is "nothing, this is maintenance", say that.

## Draining without losing anything

- When two pull requests overlap, do not write a third. Move the strongest parts into one of them, and name in its
  description each pull request and commit a part came from.
- Leave the other one open until its content is in the merged one. Only the founder closes it.
- Never delete a branch, force-push someone else's branch, or drop a failed result.
- Never skip or weaken a test to make a check pass.

## Labels

A daily job sets these from the real checks and real merges. Do not set them by hand.

| Label | Meaning | What to do |
|---|---|---|
| `alignment:green-ready` | Checks pass, based on `main`, no locked path | The founder can review and merge it |
| `alignment:ci-fix-needed` | A check fails, or it conflicts with `main` | Repair it before starting anything else |
| `alignment:stack-blocked` | A draft, stacked on another branch, or contains another pull request | Land what it stands on first |
| `alignment:founder-gate` | Touches a locked path. Can stand beside another label | Wait for the founder |

## Only the founder

Merging. Ratifying `constitution/constitution.ucl`. Changing `policy/consequence_gate.py`. Setting `LIVE=true`.
Spending money. Credentials. Contacting anyone outside. Closing a pull request or deleting a branch.

Locked paths ([CODEOWNERS](../../.github/CODEOWNERS)): `constitution/`, `authority/`,
`policy/consequence_gate.py`, `.github/`, `AGENTS.md`, `CLAUDE.md`.

These rules rely on everyone keeping them. All agents share the founder's one GitHub account, so GitHub cannot tell an
agent from the founder, and CODEOWNERS only asks for a review.

## What each repository is for

| Repository | Role |
|---|---|
| `uniimente-kernel` | Law, authority and evidence, and GREG's body and mind |
| `DALEOBANKS` | Public voice and signals. `LIVE=false` until the founder changes it |
| `WealthMachineIntelligence` | Finds and tests business opportunities |
| `RAILSCOUT` | Looks for recurring money held up by broken proof or settlement |
