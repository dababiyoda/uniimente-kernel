# Founder ruling, 2026-12-23: #445 may close its eight asks together

**Authority:** Alfonso Lopez, founder, in chat (session `session_01KucyfmCJx5if8GZ8bFqy1R`). This file records what was
written. It authenticates nothing: it is not a founder signature.

| | |
|---|---|
| **Rule kept** | One change closes at most five asks (`acceptance/directive.py`, `CLOSE_BUDGET = 5`). More is "the founder's decision at merge". The code is unchanged. |
| **Exception** | Pull request #445 only, and only these eight: `S6.A3`, `S11.A1`, `S27.A2`, `S31.A3`, `S34.A2`, `S34.A3`, `S43.A4`, `S54.A2`. |
| **Condition 1** | Each ask meets its own acceptance criteria. One that lacks evidence stays open; the others may still close. |
| **Condition 2** | The exact final commit proposed for merge is validated. |
| **Condition 3** | Review, merge and authority requirements are unchanged. This is not permission to merge unverified code. |
| **Not granted** | Any other pull request, a ninth ask, a changed limit, or a precedent for agents to grant themselves exceptions. |

**How the control behaves.** `directive-completion` stays red on #445. That is intended: nothing in the repository can
waive the limit, so a person merging past the red check must read this ruling. S30.A2 and S30.A3 are also built in #445
and stay open there, because the exception does not name them.

**Evidence per ask** is posted on #445 for the exact final commit. **Spent** when #445 merges; void if #445 is closed.

## The decision, verbatim

> 1. My decision on #445
>
> Yes. I approve a narrowly scoped exception to the five-ask closure limit, allowing all eight existing asks to be closed together when #445 is legitimately merged, provided each independently satisfies its acceptance criteria.
>
> Do not split a coherent implementation into three pull requests merely to satisfy an arbitrary numerical constraint when doing so creates unnecessary coordination costs, particularly with #484 already stacked on this work.
>
> However:
>
> * Record my decision through the existing authorized governance mechanism.
> * Preserve the five-ask limit as the general rule.
> * Do not disable the underlying control or establish a precedent for agents granting themselves exceptions.
> * Produce an individually inspectable evidence receipt for each of the eight asks.
> * Require validation of the exact final commit proposed for integration.
> * Preserve existing review, merge, authority, and constitutional requirements.
>
> This is authorization for the specific closure exception, not unconditional authorization to merge unverified code.
>
> If any individual ask lacks sufficient evidence, leave that ask open. I would rather have seven legitimate closures than eight artificial accomplishments.
