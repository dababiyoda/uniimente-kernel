# Reality report, 2026-12-12 (Gate One, re-measured)

Directive: the 2026-12-12 "OPUS MAXIMUS ABSOLUTUM" founder message (chat; not yet stored under
`docs/intent/sources/`). This report states what was measured on that day, how, and what it implies.
It is evidence, not authority. It authorizes nothing.

## 1. Measurements (reproducible)

| Claim | Command / source | Result |
| --- | --- | --- |
| Directive coverage | `python -m acceptance directive` on `691935aa` (#196 head) | 77 sections: DONE 2, PARTIAL 53, OPEN 22. **82/272 asks met at the static ceiling (no test ran).** 125 open asks buildable. 655 listed lines answered by no ask. |
| Earlier audit's 272 / 82 / 125 | same | **Reproduced exactly.** |
| Integration line vs default branch | `git rev-list --count origin/main..#196` | #196 is 1,943 commits ahead of `main`; `main` is an ancestor (fast-forward possible). `main` last moved at #170. |
| Open pull requests | GitHub API | **213 open drafts** in uniimente-kernel. #196 targets `claude/greg-integration-178-184-20261021`, not `main`. |
| Consequence Gate touched by #196? | `git diff --stat origin/main #196 -- policy/consequence_gate.py` | No. A fast-forward of `main` needs no founder-signed `INTEGRITY_AUTHORIZE`. |
| CI on #196 head | check runs on `691935aa` | Red: job 1 (1 failure / 11,967 passed), job 9 (2 failures), one stale collaboration receipt (a later run of the same check passed). |
| Organ pins #196 depends on | DALEOBANKS #96, WealthMachineIntelligence #44 | Both open drafts, `mergeable_state=clean`, based on `main`. Open PRs: DALEOBANKS 33, WMI 28. |
| Persistent Body | Make executions, scenarios 7233193 (K1 Kernel), 7237847 (K3 Mind), 7238246 (K4 Pulse) | All runs fall in one 13-minute window on 2026-11-30, every one started by hand from a Claude session. **No run since.** Body Zero is not operating. |

## 2. CI repairs in this change

1. `test_holds_verification_near_the_state_cap_is_linear_not_quadratic`: the solve is setup, but it ran on
   the 5 s wall-clock latency budget and returned no output on a loaded runner, so the verifier
   assertion never ran. Setup now uses the file's existing `NATIVE_BUDGET`; the verifier is timed in
   CPU seconds. The guard still fails the 37 s quadratic fixpoint it was written against.
2. `docs/evidence/greg-data-exposure-ledger.json`: the ledger records the sha256 of
   `tests/unit/test_genomes_strategic.py`. `691935aa` edited that file without regenerating, so the
   committed ledger still held its parent's digest (`58b394d9…`). A rebuild against `691935aa` differed
   from the committed ledger **only** in those digest lines (`02fbbcdf…`), so this is drift, not
   nondeterminism. Repair 1 edits the file again, so the ledger is regenerated from this change's tree.
   Recurrence: any edit to that test file needs `scripts/data_exposure_ledger.py` re-run in the same
   commit; job 1 enforces it, as it did here.
3. Removed `orker-evidence-replay.py with the fallback tier in place of the constant policies#`: a
   27-byte stray file created by a shell quoting slip in `9ee9b612` (content: `POLICIES = ("fallback",)`).
   It is corrupted generated debris with no evidentiary value (Final Build Order §2); its full content
   is recorded here and in git history.

## 3. The structural cause of stagnation

The machine is not short of code: 11,967 passing tests, a whole-machine acceptance harness, a
directive-coverage ratchet. It is short of **integration and continuity**:

- Work branches off branches. 213 drafts stack on non-default bases; none reaches `main`, so every new
  session starts from a default branch 1,943 commits stale and rediscovers the line.
- No process runs between sessions. Every "Body" run to date was initiated by a session.
- Coverage is measured statically ("no test ran"), so 82/272 is a ceiling, not a verified count.

**Single Bottleneck Metric (proposed, unchanged in spirit from the directive):** independently verified
developmental mission closures per week by a process that no session started. Current value: **0**.

## 4. Founder decisions (at most three)

1. **Fast-forward `main` to #196 once CI is green.** Recommended. Alternative: keep integrating on the
   side branch (status quo; the default branch stays stale). Evidence: §1. Cost: none. Risk: low; a
   fast-forward is reversible by resetting `main` to `d64a6c93`. Default if you do nothing: nothing
   merges, and stagnation continues. Your action: approve on PR #196 after retargeting its base to `main`.
2. **Body Zero host.** Recommended: a free GitHub Actions `schedule` workflow on this repository runs
   `greg` against a committed ledger, so missions survive any session, with no added spending.
   Alternative: reactivate the Make K1–K4 scenarios (already built; they consume Make operations credits).
   **Prepared and verified since (same day):** [BODY-ZERO.md](BODY-ZERO.md): workflow, host driver, six tests
   (host loss, SIGKILL recovery, STOP, key leakage), and a live container run whose brief exposed and fixed a
   false-failure defect. Activation is five steps of yours, listed there.
   Default if you do nothing: no Body. Your action: say which.
3. **Where your OPUS MAXIMUS ABSOLUTUM directive is preserved.** It arrived three times (2026-12-12 twice,
   2026-12-14) and is the only current founder directive not in the repository (`docs/intent/SOURCE-COVERAGE.json`,
   checked by `tests/unit/test_founder_source_coverage.py`). The directive itself grants no public disclosure, and
   this repository is public, so it is held only in the session transcript. Recommended: allow it to be committed
   verbatim to `docs/intent/sources/` like every earlier directive, so a new session can rebuild it without you.
   Strongest alternative: keep it private and give agents a private copy, at the cost of each new session lacking it.
   Default if you do nothing: it stays out of the repository and future sessions cannot read it.
   Your action: say "publish it" or name the private place.

Queued behind these (not asked now): an open-PR triage rule for drafts already carried by #196.

No spending, publication, protected merge, deployment or constitutional change is made or implied here.
