# Correcting a receipt

A receipt says which sources a session read and which checks it ran. If one of those claims was wrong, post a
correction. Editing the PR body alone hides what was claimed.

A correction is a new comment on the PR. It names the receipt by digest and repeats the claim it corrects, so the
original stays on record even after the PR body changes. Never edit a posted correction: an edited one no longer counts.
Post another.

## How

```sh
# Save the PR body to body.md first, before you change it
python scripts/receipt_corrections.py digest --body body.md
python scripts/receipt_corrections.py check --body body.md --correction comment.md
# After posting: the claims as they stand, with every correction
python scripts/receipt_corrections.py show --pr 123
```

If the PR body also needs the right value, post the correction first and then edit the body.

## The comment

<!-- uniimente:receipt-correction -->
```json
{
 "version": 1,
 "receipt": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
 "session_id": "session_example",
 "reason": "I wrote the result before the run finished",
 "corrections": [
  {"op": "basis", "path": "greg/missions.py", "was": "read", "now": "summarized"},
  {"op": "changed", "path": "AGENTS.md", "was": "1111111111111111111111111111111111111111", "now": "2222222222222222222222222222222222222222"},
  {"op": "correct", "pointer": "/validation/0/result", "was": "pass", "now": "fail"},
  {"op": "withdraw", "pointer": "/limitations/0", "was": "Not run on macOS"}
 ]
}
```
<!-- /uniimente:receipt-correction -->

| Operation | Use it when |
|---|---|
| `basis` | A source in `read_set` was not really read. Say what the claim rested on. |
| `changed` | The source was read, and has changed since. The read still stands for its own revision. |
| `correct` | Another claim was wrong, or a source was read at a different revision (`/read_set/1/revision`). |
| `withdraw` | A claim should not have been made. Its place is kept, marked withdrawn. |

| Basis | Meaning |
|---|---|
| `read` | The content was opened at that revision. Every `read_set` entry claims this. |
| `summarized` | Another model or document described it. |
| `inferred` | Its content was guessed from other evidence. |
| `linked` | Only a reference to it was seen. |
| `present` | It was in the checkout and not opened. |

## Rules

- `was` must repeat the claim as it stands now. If one item does not hold, none of that correction applies.
- A correction cannot turn a source into one that was read. Read it and write a new receipt.
- The receipt's revisions and repository are its identity. Changing them needs a new receipt.
- Only the session that wrote the receipt corrects it. Another session's correction is listed as a dispute and changes
  nothing.
- A correction that does not apply is always listed with its reason.

## Limits

- This is not a required check. Nothing stops a session from editing the PR body and saying nothing.
- It records what a session says about itself. It does not prove that anything was read, and it grants no authority.
- One GitHub login posts for every session, so the session name is declared, not proven.
