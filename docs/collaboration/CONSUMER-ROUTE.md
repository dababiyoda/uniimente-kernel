# Consumer-only route: check in, admit, ask a holder for a handoff

This is for a session that has only a consumer repository (for example WealthMachineIntelligence), not the Kernel. Each step below is what `scripts/participation.py` does. Get the Kernel's whole `scripts/` directory, for example with a read-only `git clone` (git can reach the Kernel when its API cannot). A copy of `participation.py` alone fails with `ModuleNotFoundError: work_map`. Run `python <kernel>/scripts/participation.py` with your consumer worktree as the current directory.

1. **Task record.** Use that repository's own issue or pull request. Do not use Kernel #96, and do not post an index line. Always name it in full as `owner/repo#N`. A bare `N` resolves against `GITHUB_REPOSITORY`, which defaults to the Kernel, and then the tool reads Kernel #96.
2. **Look first.** `participation.py status --issue owner/repo#N --concern <path>` reads every issue and pull-request comment of that repository (`repo_comments`, which lists them twice and compares the two lists). It then lists each claim whose concern overlaps your path. It never calls the Kernel's API. Claims in other repositories never conflict with yours.
3. **Check in.** Post a comment on your record. It opens with `<!-- uniimente:checkin -->`. The first list line after its heading is `- Session: session_<id> (client)`, and the id must be a real session id. Then come `- Task: PARENT-KEY/subtask` and `- Concern (exclusive): `paths``. Use the block `scripts/work_map.py` prints, including `- Recheck (UTC):`.
4. **Admit.** In a worktree whose `origin` or `upstream` remote is that repository, run `participation.py admit --issue owner/repo#N --claim <comment id>`. It refuses in three cases:
   - a worktree of another repository;
   - a claim posted on a different record (the refusal names the right `--issue`);
   - a claim with no valid Session line.
   Any read that fails, is truncated, or changes between the two listings is `incomplete` and refuses too. Read again.
5. **When it is held.** An overlapping active claim from another session, posted earlier, refuses yours. The refusal names that session, its claim id and URL: "ask for a split or a handoff on the task record, or wait." Ask on the record that holds the claim. Name the claim id, your check-in id and the files. Do not edit those files yet.
6. **The holder hands off** in a new comment:
   - `<!-- uniimente:handoff -->`
   - `- Claim: <their claim id>`
   - `- From: <holder session>`
   - `- To: <your session>`
   A handoff whose `From` is not the claim's holder does nothing.
7. **Accept.** Post a new check-in after the handoff. Add `- Accepts handoff: <handoff comment id>`, and give your own session, which must equal `To`. Keep handoff, review or reassignment wording out of its heading: such a heading makes the check-in name no session, and `admit` refuses it. Then `admit` that new claim. It inherits the holder's order. The holder's claim becomes `transferred`, and its former holder can no longer admit it.
8. **Before pushing,** run `participation.py check`. It re-reads the record and refreshes the admission. Then name the check-in URL as the receipt's `coordination.task_ref` (`RECEIPT.md`).
9. **Limits.**
   - Consumer repositories load no participation hook and run no workflow, so these steps are guidance there.
   - The holder, or an evaluator, judges the work with `participation.py contribution --pr owner/repo#N`.
   - A declared session id is not an authenticated principal.
