# Decision package: integrate #196 into `main`

Prepared on 2026-12-15 for the founder's decision 2 ("prepare and recommend a pinned, fully verified #196 candidate").
This file recommends and prepares only. Nothing in it merges, pushes to `main`, changes a ruleset, or authorizes those actions.
All facts below were read on 2026-12-15 through read-only GitHub API calls and a local `git fetch`.

## Re-pinned on 2026-12-23

#196 moved after this package was written. These values replace the ones below; the reasoning and the options are unchanged.

| Item | Value on 2026-12-23 |
| --- | --- |
| `main` | `d64a6c931bb05aba4e3454847b665e73384bbdfa` (unchanged) |
| #196 head | `4227a8ac69a02b3c86268bee186aac38841b6746` |
| #196 head on 2026-12-23 | `7342c18f88944a2bb30ac00117128857c4168ac2`; its CI was still queued at 15:00 UTC, so **no candidate is verified at this head yet** |
| Ancestry | `main` is an ancestor; 2182 commits ahead (557 of them merges), 0 behind |
| Tree delta against `main` | 2547 files, none deleted |
| Checks on that head | 16 of 18 job runs green. `11 · Browser tests` failed: `tests/integration/test_greg_research_post_chain.py:282`, a mission ends BLOCKED instead of ACHIEVED. One stale `collaboration-receipt` run failed and a later one passed |
| Reviews | none |

**Cause and fix (same day).** The product is not broken. The test's stand-in for DALEOBANKS lacked `DecisionLedger.record`, which the real organ has and which `greg/daleobanks_bridge.py` has called since `d72c51eb`. The stand-in is corrected on #361's branch and the test passes there. #196's own head stays red until it takes that correction.

**Recommendation today: do not integrate this head yet.** Job 11 is a real test failure on it. Once it is green, option 1 (squash) stays the recommendation.

## Pinned refs (2026-12-15)

| Item | Value |
| --- | --- |
| `main` (recoverable previous ref) | `d64a6c931bb05aba4e3454847b665e73384bbdfa` |
| #196 head (`claude/greg-full-machine-completion-whgiee`) | `6cc647ac8f8162ec55dd30ec8087128ed5891594` |
| #196 PR base (not `main`) | `claude/greg-integration-178-184-20261021` at `397a38e3` |
| Ancestry | `main` is an ancestor of the #196 head; 1984 commits ahead, 0 behind |
| Commit shape | 1522 non-merge commits and 462 merge commits |
| Tree delta | 2471 files differ, 1 deleted; 796,167 additions and 4,813 deletions as GitHub counts #196 against its own base |

## The finding that decides the method

`main`'s active ruleset (`GET /rules/branches/main`) has the rules `deletion`, `non_fast_forward`, `required_linear_history`, `pull_request` and `copilot_code_review`.

- **A true fast-forward is refused.** The #196 history contains 462 merge commits, and `required_linear_history` rejects any update of `main` that introduces a merge commit. The `pull_request` rule also refuses a direct push. A fast-forward to `6cc647ac` is therefore impossible under the current rules, whoever performs it.
- **A rebase merge is not a fast-forward.** GitHub replays 1522 commits with new SHAs. Every SHA cited in the evidence records on the branch would then differ from what `main` holds, and replaying commits across 462 merges is likely to conflict.
- **A squash merge is permitted.** It puts one commit on `main` whose tree equals `6cc647ac`'s tree. The full history stays reachable through the PR and its branch ref, but SHAs cited in evidence records do not exist on `main`'s first-parent line.

## Options (the founder chooses)

1. **Recommended: squash-merge a PR from the pinned head into `main`, with the tree verified equal.** The rules already allow it. Requirements:
   - the PR head equals `6cc647ac` exactly;
   - its checks are green on that SHA;
   - a protective tag (for example `pre-196-main`) is placed on `d64a6c93` first.
   
   After the merge, check that `git rev-parse main^{tree}` equals `git rev-parse 6cc647ac^{tree}`. Cost: commit-level history on `main` is a single commit, and evidence SHAs resolve through the branch ref, which must not be deleted.
2. **The founder temporarily lifts `required_linear_history` and the `pull_request` rule, then fast-forwards.** This is the only way to put the exact commits on `main`. It is a protected-branch change that only the founder may make. It must be restored immediately afterwards and recorded.
3. **Do nothing yet.** #196 stays the integration line and `main` stays at `d64a6c93`.

## Gates not yet met (any option)

- **Checks on the pinned head are not green.** On 2026-12-15, `Canonical CI` and `Build frontier` were pending, and `collaboration-receipt` and `directive-completion` had been queued since 11:38 UTC with no runner. Required: every workflow completed and green on `6cc647ac` (or on a newer pinned head chosen in place of it).
- **There are no reviews.** #196 shows no review. `main` requires a pull request and Copilot code review.
- **The PR is not targeted at `main`.** #196's base is `claude/greg-integration-178-184-20261021`. A PR from the pinned head into `main` has to be opened, or #196 retargeted, by the founder or at the founder's instruction.

## Constitutional and authority artifacts changed relative to `main`

Each of these needs explicit founder review before integration:

- `constitution/README.md`.
- `governance/integrity/` (README, `__init__.py`, `__main__.py`, `authorizations.json`, `founder-keys.json`, `manifest.json`). This is the live constitutional-integrity check (CONTRADICTION-0002 Option A). `founder-keys.json` is empty by design: no founder key is enrolled, so no integrity authorization can exist until Alfonso enrolls his own key.
- `.github/workflows/`: `build-frontier`, `canonical-ci`, `collaboration-receipt`, `directive-completion`, `pr-close-extraction`, `repository-review`. Once on `main`, these run with `main`'s permissions. `repository-review.yml` becomes a weekly scheduled job; it is read-only by its own declaration.
- `contracts/`: about 15 schemas are new or changed, including `greg-mission`, `goal-*`, `cortex-*`, `capability-deficit`, `lawful-leverage` and `wire-opportunity-packet`. The wire protocol is a registered peripheral contract, and organ pins reference Kernel commits on branches, not `main`.
- Migrations: none. The only match is a test (`tests/unit/test_migration_spec_frozen.py`).

## PR effects

- Once `main` holds #196's tree, every draft PR stacked on #196 shows a smaller diff against `main`.
- Organ pins (DALEOBANKS #96, WealthMachineIntelligence #44 and the propagation branches) reference Kernel SHAs, not `main`. They are unaffected until the founder re-pins.
- `main`'s workflows begin to enforce the receipt and directive checks on every later PR.

## Verification after integration

1. `main^{tree}` equals the pinned head's tree (option 1), or `main` equals `6cc647ac` (option 2).
2. Re-run Canonical CI on `main` and require it to be green.
3. Run `python -m governance.integrity --check` on `main` and record its output (no key is enrolled; it must still detect unauthorized artifact changes).
4. Run the full suite with `UNIIMENTE_REQUIRE_ORGANS=1` against the organ checkouts.

## Rollback

- Before integrating, tag `d64a6c93` (founder action).
- Under option 1, revert with a revert PR of the squash commit. A force-push is refused by `non_fast_forward`, and lifting that rule is again founder-only.
- Under option 2, reset `main` to the tag with the rules lifted, then restore the rules.
- Evidence on the branch is unaffected either way.

## Recommendation

Option 1, once three things hold: green checks on the pinned head, a review, and the founder's explicit approval of the constitutional and authority artifacts listed above.

The founder decides one thing: **squash-merge (option 1) or lift the rules for an exact fast-forward (option 2).**
