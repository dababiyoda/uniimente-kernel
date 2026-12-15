# Collaboration receipt v2

Copy the block below into the existing PR body. Replace placeholders with facts;
never invent an owner, acknowledgment, source read or test. Keep exactly one block.
This version consolidates #95's checker and adds coordination declarations. V1
remains historical evidence; it does not satisfy the v2 check.

Read AGENTS.md at the current PR head after each push. Record the full commit
at which you actually read the guide (for example, your starting checkout) in both
its URL and read_set. The PR event's repository/base/head must
match. For file claims use exact repo-relative paths or clearly labeled directory
prefixes; list shared interfaces separately. Inspected refs must include relevant
open work and the board, even when the result is no overlap. `split` requires the
counterpart's real acknowledgment references; `blocked` cannot become non-draft.
Recheck UTC syntax is validated, but expiry is a worker responsibility and never
permits stealing another worker's files. An integration owner may be `unassigned`;
do not merge until the destination and applicable review are acknowledged.

````text
<!-- uniimente:receipt -->
```json
{
  "version": 2,
  "repository": "dababiyoda/<repo>",
  "base_sha": "<40-character current PR base SHA>",
  "head_sha": "<40-character current PR head SHA>",
  "protocol_ref": "https://github.com/dababiyoda/uniimente-kernel/blob/<40-character guide SHA>/docs/collaboration/START_HERE.md",
  "intent_refs": ["<intent ID or source>"],
  "read_set": [
    {"path": "AGENTS.md", "revision": "<current PR head SHA>"},
    {"path": "<same protocol_ref URL>", "revision": "<guide SHA>"}
  ],
  "scope": "<bounded outcome>",
  "classification": "lightweight",
  "deliberation_ref": null,
  "coordination": {
    "task_ref": "<existing issue/PR URL>",
    "session_id": "<actual opaque worker/session ID; shared GitHub login is insufficient>",
    "files": ["<repo-relative path or directory prefix>"],
    "interfaces": [],
    "recheck_at": "<next recheck in YYYY-MM-DDTHH:MM:SSZ>",
    "overlap": {
      "status": "clear",
      "inspected_refs": ["https://github.com/dababiyoda/uniimente-kernel/issues/96", "<relevant open work inspected>"],
      "acknowledgment_refs": []
    },
    "integration": {
      "repository": "dababiyoda/<repo>",
      "branch": "<agreed destination>",
      "base_sha": "<40-character destination SHA>",
      "owner": "unassigned"
    }
  },
  "validation": [{"command": "<actual command/check>", "result": "not_run", "evidence": "<result or reason>"}],
  "limitations": ["<unknown or unverified claim>"],
  "rollback": "<scoped reversible steps preserving evidence>",
  "handoff": {
    "owner": "unassigned",
    "next_action": "<specific next action>",
    "stop_condition": "<boundary>",
    "acknowledgment": {"status": "pending", "receiver_session": null, "reference": null}
  },
  "review": {"status": "pending", "reference": null}
}
```
<!-- /uniimente:receipt -->
````

The outer text fence is explanatory; paste the markers and inner JSON fence only.
`integration.branch` names the destination the work is proposed into (a PR's base), not the branch
that carries the work; the PR's head branch already names that.
Standard/constitutional changes need a deliberation_ref and recorded completed
review before becoming non-draft. Review and receiver acknowledgment are separate:
a reviewer need not become the next implementer. A receiver may remain pending;
accepted requires another actual session and a verifiable acknowledgment reference.
No timestamp, review link or passed check authenticates the declaration.

For an unresolved collision, set overlap.status to `blocked`, retain the other
worker's task in inspected_refs, leave acknowledgment_refs empty, and make the
next action obtaining a split. Do not edit the contested files while waiting.
After the counterpart acknowledges, use `split`, link that acknowledgment, and
claim only the agreed files/interfaces. This acknowledgment is not code review.

For a handoff awaiting a receiver, keep acknowledgment.status `pending` and
reference null. Change to `accepted` only after another actual session has
acknowledged the exact source head; record its ID and acknowledgment reference.
If a source is unavailable, record the failed access in limitations/validation;
do not fabricate a read_set entry. Choose a real next recheck time, not a copied
timestamp from a prior receipt.

## Recording the route and the check-in (convention, 2026-11-13)

No field is added and the validator is unchanged. Three existing fields carry what a
reader needs to place your work on the route and find your check-in:

- `intent_refs`: besides the intent id, name what the work serves. Use
  `greg/path.json#N3` or `greg/path.json#P5` for a route node,
  `acceptance/directive-sections.json#WU-11` for a directive unit, and
  `greg/path.json#process` for coordination work with no product node.
- `read_set`: already records the guidance you read. The guide's entry is the commit
  at which you actually read it (for example, your starting checkout); that is the
  "Guidance read" line of the check-in. AGENTS.md is recorded at your head because
  the validator requires a reread after each push.
- `coordination.task_ref`: the URL of your check-in comment on the work board.

`python scripts/work_map.py` reads these to show which unit has an owner and which
files several sessions hold. A check-in is a notice, not a lock; the receipt records a
declaration, not a verified handoff.

Run the exact validator tests with:

```sh
python3 tests/unit/test_collaboration_receipt.py
```

No runtime dependencies or repository runtime import are needed. Tests execute
only the reviewed inline validator, which is the single implementation shared by
consumers. Old receipts and negative results remain inspectable in prior commits.

## What enforces participation, by client (2026-11-22, #346)

Each layer has a single job. A layer that is absent in a client is stated here, not assumed.

| Client | Before an edit | Before publishing | At contribution acceptance | Evidence |
|---|---|---|---|---|
| Claude Code, cloud, one repository | The PreToolUse hook withholds Edit, Write, MultiEdit and NotebookEdit until `participation.py admit` succeeds. Shell writes other than `git commit` and `git push` are not withheld | The hook withholds `git commit`, `git push` (by any path, after any global options), GitHub write tools, and `gh api` writes that publish code or a pull request; a push or such a write needs a `check` within 30 minutes. Shell text is matched, not parsed. Any hook error blocks (exit 2) | The `participation-contribution` workflow judges every commit against the task record | Trial 3 rounds 1 and 2: every gate log shows allow-after-admission. W2's denial before admission was a simulated Write, not a real one |
| Claude Code, cloud, several repositories, or a project thread | None. The repository's hooks do not load (Claude Code settings documentation) | None | The workflow, as above | The session that built this tool was ungated, and that is recorded on #346 |
| Claude Code, local CLI or IDE | The hook, if `.claude/settings.json` loads and the folder is trusted. Not tested | As above. Not tested | The workflow | none |
| Other clients (Codex, ChatGPT, people) | Guidance only | Guidance only | The workflow | none |
| A session in a consumer repository (no participation hook, no workflow) | Guidance only. Its task record is that repository's own issue or pull request; `admit --issue owner/repo#N` reads every comment of that repository and never needs the Kernel's API | Guidance only | No workflow runs there. The holder or an evaluator runs `participation.py contribution --pr owner/repo#N` | Trial 3, round 2: the consumer session could reach the Kernel only through git, and no admission was possible (scored 0). Round 3 is to test the repaired route |

**Assurance classes the workflow reports:**
- `admitted-current`: a claim held now covers every changed file.
- `admitted-historical`: a claim covered each commit when it was made, and has since ended. That includes a claim handed off and accepted.
- `legacy-declared`: a board #96 check-in with no Task line, or a PR with commits made before the participation rule began (2026-11-22). Such commits are judged by the coordination in force when they were made (directive §4). It is declared coordination, not an admission. Commits after the rule began still need a covering claim.
- `none`: no claim covered the work, or a numbered-earlier claim held the work's files when it was committed (`lost`).

**How a contribution is judged (round-3 repairs, 2026-12-01).** Each commit's files must be covered by a claim of the
citing session's lineage that was active at the commit's time. That claim must also have been admissible on the record
as it stood then: the comments created by that time, on the claim's record, the index, and the records an index line
created by that time names. A claim that a numbered-earlier claim then held is `lost`. Every finding names its commit.
The judge is the base branch's `scripts/participation.py`. The workflow runs on `pull_request_target`, so its own
definition also comes from the base. It checks out the base commit and never runs the PR's code, so a PR cannot change
how it is judged. A base without the judge does not judge its PRs. The PR that introduces the judge, #347, is judged by
hand and recorded on #346. Claims conflict only within one repository. A claim, and every claim of its lineage, must be
in the repository of the work it covers. A claim can be admitted only in a worktree whose GitHub remote is that
repository. Only a check-in on board #96 without a Task line is `legacy-declared`. Reads are incomplete, never clear, when a comment list changes while it is read: two listings of the same issue or
repository differ, or an issue's count disagrees with what was listed. Reads are also incomplete when a PR lists 250 commits or a
commit lists 300 files.

**What this check is not:**
- It is not authentication. Session ids are declared.
- It is not a lock. Two claims posted within the API's read-after-write window can both be admitted until the next `check`. The contribution check then refuses the later claim's work (`lost`). GitHub's actual lag was not measured. Round 3 is to test it with two near-simultaneous sessions.
- A forward-dated committer date can place work after a blocker's release. It is a stated limit.
- Stacking on another session's open PR branch without touching its files is not detected. The holder's claim refuses an overlapping claim only by file overlap. A receipt-holder rule awaits a founder ruling.
- Commit times are committer dates, which are declared values.
- The local admission record is a cooperative guard: a hand-written one passes the hook. The workflow is the enforcement point.

Until the integrator and the founder make the workflow a required check, it reports and enforces nothing.
