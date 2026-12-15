# ADR: Sixth increment of the Goal Gravity loop — a host entry point for a selected supervisor, namespace isolation for qualification, and organ adapters with field-bound trust

- Decision ID: ADR-GOAL-GRAVITY-005
- Status: proposed (draft PR #160, sixth increment; adoption into `main` is a founder decision)
- Date: 2026-12-15
- Decision owner: Alfonso Lopez
- Deliberation level: Standard. The increment adds modules, adapters, a *proposed* contract version and tests. It
  changes no authority, no adopted contract, no organ and no installed component. Selecting and installing a
  supervisor (G5), adopting venture-assessment 1.2, and giving any supervisor the power to acknowledge a recovery
  risk are constitutional decisions and are not taken here.
- Founder intent references: `INTENT-20261013-GOAL-GRAVITY` (§25 "Restart continuity", §8 "NOTHING IS
  DISCONNECTED"), `INTENT-20261014-host-trigger-wake-schedule`, `INTENT-20261014-minimum-viable-continuous-loop`,
  `INTENT-20261014-competency-compiler` (blocked item: an isolation boundary for untrusted candidates),
  `SR001-FOUNDER-LOOP-ENTRY` (G5; proofs P1, P2, P5), `INTENT-0030`
- Deliberation record: `docs/collaboration/deliberation-goal-gravity-sixth-increment-2026-12-15.json` (validator exit 0)
- Review record: `tests/evidence/goal-gravity-20261013/review-increment-6.json`
- Operator guide: `docs/HOST_ENTRY_POINT.md`
- Supersedes: none (additive to ADR-GOAL-GRAVITY-001 to -004)
- Superseded by: none

## Problem

**Observations.**

- The fifth increment made a torn ledger reopenable through `recover_torn_tail`, but only for a caller who either
  supplies the writer's last acknowledged head or acknowledges `unanchored`. Nothing recorded that head. A
  supervisor restarting the loop would have had to acknowledge `unanchored` on the founder's behalf, which ADR-004's
  dissent rejects.
- Entry-gate proof P1 requires a bounded, host-owned trigger that records its identity, clock, priority alternatives
  and budget. `wake_schedule()` computed due times, but nothing recorded a trigger.
- P2 requires that a crash after durable acceptance is followed by a restart that reopens history with stable
  identity and no duplicate consequence. A trigger interrupted between its record and its turn had no replay rule.
- P5 requires that an unchanged blocked state causes no repeated invocation or duplicate escalation. Nothing bounded
  what a supervisor would do with a blocked state.
- G5 forbids building a new trigger or supervision component before an existing one is selected.
- `qualify()` ran candidate tests as a plain subprocess with network access and a writable checkout, and labelled
  itself "not an isolation boundary".
- DALEOBANKS perception (`ContextPacket`) and WMI validation plans, next actions and monetization paths had no
  adapter. The older organ routes bound `attributed` trust to the canonical id only, so a field altered after
  transport verification stayed attributed to the organ.

**Inference.** The residual deficits are narrow:

- a supervisor-neutral call that any G5 candidate can make, with an anchor for every crash;
- commodity isolation for qualification;
- adapters with declared loss, and trust bound to what the verified body actually said.

None of them is a scheduler.

## Decision

### 1. `egregore/host.py`: one bounded invocation

`python -m egregore.host run-once` (and `run_once()`):

1. **Brackets every append with a write-ahead checkpoint.** `CheckpointedLedger` writes `<ledger>.head` (temporary
   file, fsync, replace, directory fsync) twice per append: before the write it names the current head and the
   position about to be written (`in_flight`); after the record is durable it names the new head with nothing in
   flight. If the first write fails nothing is appended; if the second fails the record is durable, the process
   appends nothing more, and the run stops for a person (`checkpoint_unwritable`, exit 3). Every writer of a
   host-managed ledger must use this class, or its appends read as foreign.
2. **Reopens history under the writer lock.** It reads the checkpoint after the lock is held and compares it with
   the verified chain:

   | State at reopen | Outcome |
   |---|---|
   | checkpoint equals the head | normal |
   | one record past it, the one it named in flight | normal: this host's crash window; recorded as a restart |
   | one complete record past it that it did not name | accepted under its own name (`checkpoint_one_behind_foreign_append`) and recorded |
   | further past it | stop: `checkpoint_behind` (appends bypassed the checkpoint) |
   | checkpoint not in the chain | stop: `history_missing` (truncation or fork) |
   | checkpoint unreadable | stop: `checkpoint_unreadable`, with or without the ledger file |
   | checkpoint present, ledger file missing | stop: `history_missing`; never start a fresh chain there |
   | history present, no checkpoint | stop: `checkpoint_missing` until a person passes `--adopt-head <head>` |
   | torn tail this host named in flight at that position | `recover_torn_tail(expected_head=checkpoint, acknowledged_risks=())` |
   | torn tail no checkpoint names | stop: `torn_append_not_by_this_host` |
   | last record is a recovery that may have quarantined a stop | stop: `possible_stop_recovered` until the stop is re-issued or a person records `record_recovery_review` |

   Only a plain `partial` append that wrote no stop is repaired unattended. A recovery another process completed is
   an ordinary reopen; an interrupted one is retried once, then `recovery_apply_failing`. `--adopt-head` adopts only
   the head the person reviewed, once, and is written into history.
3. **Stops at a seal.** Any `seal` record in the chain ends the invocation before any append, replay, turn or
   escalation filing.
4. **Replays an unfinished trigger, bounded.** An `egregore.host_trigger` record with no turn record replays under
   the same id and discovery time before anything new, and only if this host's source wrote it, it was discovered no
   later than now, and its budget is lowered to this invocation's ceiling. A replay is that invocation's only turn.
   After three replays without a turn record it stops (`replay_not_completing`) and appends nothing.
5. **A replay writes only what the interrupted attempt did not.** Inside a replay, an append identical in type,
   payload and correction target to a record the interrupted attempt made durable after its trigger record returns
   that record; each durable record answers one append, and host records are never reused. After a SIGKILL at any of
   ten tear points the ledger holds exactly what one uninterrupted firing writes, plus the restart record and, for a
   torn record, the quarantine event.
6. **Runs at most one due turn**, after a durable `host_trigger` record: trigger id, clock, host-clock provenance,
   discovery and due times, the due alternatives considered, budget, and `execution: prepare_only`. A deferred
   founder ask is due once, not on every wall-clock firing.
7. **Passes no Consequence Gate, executor or grant to `turn()`.** The factory must return a plain
   `GoalGravityLoop` over the given ledger; the host calls the unbound `GoalGravityLoop.turn`; a turn reporting an
   executed move stops (`execution_through_host`).
8. **Exits with a supervisor contract.** `0` done; `2` configuration error (bad budget, host id outside `host:`,
   adopt head, an injected clock ahead of the wall clock); `3` needs a person; `75` retry later (another writer, a
   recovery race). An unchanged blocked state is one fingerprinted escalation file whose `observations` count rises
   and nothing is appended. The file is rebuilt only from a verified previous one; an unverified one is moved aside.
   When the state clears, the resolution is written into the ledger before the file is moved aside, never twice,
   and moved files are never overwritten.

### 2. `egregore/isolation.py`: commodity namespace isolation

`run_isolated(cmd, cwd, timeout_seconds)` uses util-linux `unshare`, `mount`, `pivot_root` and `setpriv`, with user,
network, PID, mount, IPC, UTS and cgroup namespaces. The first version was rebuilt after its review (findings
isolation-1 to -10):

- **A minimal read-only root.** A tmpfs root holds only the system paths, a few `/etc` files, `/etc/alternatives` and
  the working directory, bound read-only, `nosuid`, `nodev`; then `pivot_root` and a detached unmount of the old
  root. The host filesystem, its sockets and `/sys` are not inside. `/proc` is fresh, with masks on kernel state.
  Private tmpfs at `/tmp` and `/dev/shm`; a tmpfs `/dev` with only null, zero, full, random and urandom.
- **A candidate with no power over its boundary.** PID 1 is the trusted bootstrap. The candidate is forked from it
  and runs under `setpriv` with an empty bounding set, no inheritable or ambient capabilities and `no_new_privs`.
  For a root caller, a ctypes launcher maps namespace uid 0 to 0 and 65534 to 65534 and the candidate runs as 65534.
- **Facts from the boundary, not the candidate.** PID 1 verifies mountinfo (with octal unescape) and reports every
  writable mount outside the allowlist. It sends the profile, the candidate's exit status and the test report over
  a private pipe. It reads the report with `O_NOFOLLOW`, from a regular file owned by the candidate's uid.
- **No stdin, no survivors.** stdin is `/dev/null`; the run starts its own session; on timeout the namespace is
  killed and any survivor is counted and SIGKILLed after a three-second grace.
- **Limits.** Per-process rlimits on CPU, address space, file size, open files and core dumps, and `RLIMIT_NPROC`
  for a root caller. There is no aggregate memory bound without a delegated cgroup (isolation-9, partial).

`acceptable(profile)` requires the minimal read-only root, no writable mount outside the allowlist and every
namespace; `label(profile)` describes only what was applied. `qualify(isolation="auto"|"namespace"|"subprocess")`
refuses an unacceptable profile. A pass now needs exit 0 **and** a pytest junit report in which every requested node
passed (`OUTCOME_SOURCE`); candidate output is never ledgered. `namespace` refuses where namespaces are unavailable;
`auto` records the run as unisolated, with the reason. A namespace shares the host kernel: this is not the SR001
facility and not a microVM.

### 3. Organ adapters and field-bound trust

- `adapters/daleobanks_context_packet.py` and `organ_signals.context_packet_signal` / `context_gap_signal`:
  DALEOBANKS `ContextPacket` to the kernel `context-packet` contract, with declared information lost and added.
- `adapters/wealthmachine_venture_signals.py`, `contracts/venture-assessment-1.2.proposed.schema.json` and
  `organ_signals.venture_plan_signal`: WMI validation plans, next actions and monetization paths, typed by origin
  (WMI's fixed template steps versus specific steps). The 1.2 contract is **proposed, not adopted**. Plan fields
  reach the intersection detector and never reach retention.
- On every organ route, `attributed` trust covers only what the transport-verified body itself said:
  - verified bodies are parsed with `strict_json` (duplicate keys, NaN and Infinity refused);
  - each observation names the canonical fields it is drawn from; a field that differs from the body's own
    adaptation (supplied by a resolver, or altered after verification) is observed `untrusted`;
  - a changed subject, source or observation time untrusts every observation;
  - evidence references the body did not say never go on the envelope; they become untrusted observations;
  - a gap (`unresolved_signal`, `context_gap_signal`) must equal the body's own adaptation, and the context gap's
    producer must be DALEOBANKS;
  - `resolve()` returns a `Resolved` packet that remembers who answered each field; resolver answers are excluded
    from the organ's observations and `resolution_signals` emits them under the resolver's own identity, untrusted.
- `WorldModel.integrate`: a same-source reading at lower trust that disagrees no longer refreshes the belief; it is
  retained as an alternative and a contradiction (`lower_trust_reading_retained_not_refreshed`).

### 4. Smaller changes

- `provenance/recovery.py` classifies `egregore.host_trigger`, `egregore.host_reopened` and
  `ledger.recovery_reviewed` as non-stops. The test requiring every written record type to be classified enforces
  this.
- `.github/workflows/ade1-standing-cognition.yml` installs `rfc3339-validator`, which the organ adapters' date-time
  checks require (review finding tests-ci-minimal-deps).
- The torn-tail sweep test was flaky in 2 of 9 runs. It now computes its expectation exactly: visible hash digits
  can, by chance, begin the hash of the record's own corrects-candidate. It now passes 30 of 30 runs.

## Effect compilation

- **Founder expression.** "maintain them across sessions and interruptions"; §25 "Restart continuity — Interruption
  occurs during mission → resume without duplicate consequential action"; §8 "NOTHING IS DISCONNECTED"; the
  re-issued directive's acquisition ladder ("an isolation boundary for untrusted candidates" was named blocked).
- **Intended effect.**
  - Any supervisor the founder chooses can keep the loop alive without a human tick and without acknowledging a
    risk on the founder's behalf.
  - Untrusted qualification code cannot reach the network or write outside a private scratch area.
  - Organ perception reaches the kernel with honest attribution.
- **Literal requirements.** P1, P2 and P5 as the entry gate words them. Reuse an existing scheduler. Declared loss.
  No authority inflation.
- **Metaphor and aspiration.** "Alive", "nervous system" and "immune" compile to restartability, connection and
  containment. Nothing biological is simulated.
- **Simplest viable mechanisms (acquired, not invented).**
  - systemd timer and service, cron, the APScheduler runner DALEOBANKS already operates, or Temporal, for the clock
    and the restart;
  - util-linux `unshare`, `mount`, `pivot_root` and `setpriv` for isolation, with pytest's own junit report as the
    test outcome;
  - the existing `recover_torn_tail`, Gate idempotence and adapter pattern.

  The residual built here is the write-ahead checkpoint, the replay rules, the seal rule, the escalation discipline,
  the boundary's bootstrap and the field-bound trust rules.
- **Existing mechanisms searched.**
  - `schedule.py` (`wake_schedule`), `provenance/recovery.py`, the loop's per-trigger idempotence and open-attempt
    guard;
  - DALEOBANKS's APScheduler runner;
  - systemd `RestartPreventExitStatus=` (primary source quoted in `docs/HOST_ENTRY_POINT.md`);
  - bubblewrap and nsjail (not installed here or on CI runners), Docker, gVisor and Firecracker (no runtime or KVM
    here).
- **Falsification.** Any one of these would falsify the effect:
  - the host passes a Gate, executor or grant;
  - the host acknowledges a recovery risk;
  - the host appends after a seal;
  - an unchanged blocked state produces a second escalation or a ledger record;
  - a crash produces a duplicate turn or dispatch;
  - a run labelled isolated has network or host write access, or its candidate holds a capability or changes a mount;
  - a candidate's exit code or output alone passes qualification;
  - a replay writes a record the interrupted attempt already made durable;
  - an organ field the verified body did not say is observed as attributed.

## Alternatives

| Alternative | Benefits | Liabilities | Disposition |
|---|---|---|---|
| One bounded invocation plus linkage for each G5 candidate (selected) | works under every candidate; no standing acknowledgment; P5 by construction | a side file; declared host identity | EXPERIMENT |
| Do nothing | no new code | nothing for the G5 owner to link; misattribution persists; unisolated qualification | rejected |
| A kernel-built scheduler or daemon | self-contained | forbidden by G5 before selection; duplicates commodity tools | rejected; revive only if the G5 owner asks |
| Recovery acknowledging `unanchored` on restart (no checkpoint) | no side file | a standing acknowledgment on the founder's behalf (ADR-004 dissent) | rejected |
| Checkpoint inside `EvidenceLedger` | one file, one lock | changes the boundary package every organ pins | deferred to the ledger owner (dissent recorded) |
| Replay deduplication at each consumer (return report, measures) | no ledger-side state | every present and future consumer must repeat it; the ledger would still hold duplicates | rejected for `CheckpointedLedger.replaying` |
| Docker, gVisor or Firecracker for qualification | stronger boundary; microVMs have their own kernel | no runtime or KVM here or in CI | deferred to SR001 |
| bubblewrap or nsjail | seccomp, richer policy | not installed here or on runners | deferred; revive where present |
| Trust bound to the id only | simplest | attributes altered fields to the organ | rejected |

## Adversarial review of this increment

Five independent finders attacked the reviewed commit `97d92521` (host authority, host recovery, isolation, organ
trust, tests). Each finder's findings then went to an independent verifier told to refute every one with its own
probe. Record: `tests/evidence/goal-gravity-20261013/review-increment-6.json` (finding, scenario, probe, verdict,
verdict evidence, disposition and regression test for each).

| Area | Findings | Confirmed | Refuted | Disposition |
|---|---|---|---|---|
| Host authority | 9 | 9 | 0 | all fixed |
| Host recovery | 14 | 14 | 0 | 12 fixed; 04 and 06 bounded (three replays, then one counted escalation) |
| Isolation | 10 | 10 | 0 | 9 fixed (boundary rebuilt); 9 partial (no aggregate memory bound) |
| Organ trust | 10 | 9 | 1 | 9 fixed; 10 refuted, no change |
| Tests | 5 | 5 | 0 | all fixed |
| **Total** | **48** | **47** | **1** | 44 fixed, 2 bounded, 1 partial, 1 refuted |

The material ones:

- **The first boundary was not a boundary** (isolation-1, -2, blocking). Exec'd as PID 1 in the user namespace that
  owned its mounts, the candidate kept `CAP_SYS_ADMIN` and could remount everything writable; under a root caller it
  was host uid 0 and wrote `/proc/sys/kernel/core_pattern`. It also shared IPC, UTS and cgroup namespaces, reached
  host UNIX sockets, read the caller's stdin, survived a timeout by clearing its death signal, and could pass
  qualification by calling `os._exit(0)` before any test ran. The boundary was rebuilt as described in section 2,
  and each escape is now a test that runs from inside.
- **A founder seal did not stop the host** (host-authority-1, host-recovery-01, blocking). Its own restart and
  escalation records moved the seal off the head. Any seal now ends the invocation before any append.
- **A recovery could hide a stop** (host-recovery-02). A torn seal or revocation recovered as "possible stop" was
  followed by turns at once. The host now holds the body until the stop is re-issued or a person records a review.
- **A torn record was attributed by assumption** (host-recovery-14). The checkpoint became write-ahead, so only this
  host's own interrupted append is repaired unattended.
- **Replays had no bounds and wrote records twice** (host-authority-2, -4; host-recovery-04, -07, -08;
  tests-p2-replay-duplicates). A replay now needs this host's own trigger record, runs at the lower budget, stops after
  three attempts, and does not rewrite records the interrupted attempt made durable. Two reviewers found the
  duplication independently. Before the fix it inflated the return report's asks, deficits and classifications.
- **Organ trust covered fields but not their surroundings** (organ-trust-01 to -09). The gaps were evidence refs,
  gap reports, `raw_ref`, confidence, resolver answers attributed to DALEOBANKS, and a lower-trust same-source
  reading refreshing a trusted belief. All are closed as described in section 3.
- **organ-trust-10 was refuted.** The kernel's `evidence_state.confidence` is the declared field mapping, and it never
  raises trust or changes the method. A tightening was drafted and reverted, so the code and the declared mapping
  agree.

Pre-fix proof: the regression tests run against `97d92521` fail (`review-probes-host-prefix-increment-6.log`,
`review-probes-organs-isolation-prefix-increment-6.log`, `replay-dupes-prefix-increment-6.log`). The reviewers' probes
re-run after the fixes report refusals (`review-probes-organs-after-increment-6.log`).

## Evidence tier

IMPLEMENTED, UNIT-TESTED and INTEGRATION-TESTED.

- A stand-in supervisor runs the CLI as a subprocess. A real SIGKILL is sent at ten points of a firing. Each crash
  is followed by one unattended restart that closes the same trigger once and leaves exactly the records of an
  uninterrupted firing, plus the restart record and, for a torn record, the quarantine event.
- Isolation properties are tested from inside the boundary where unprivileged user namespaces are available, as root
  and as an unprivileged caller, and skipped with the reason where they are not.
- An independent adversarial review confirmed 47 of 48 findings; every one is disposed, and each fix has a
  regression test that fails on the reviewed commit.
- Organ adapters are tested on synthetic wire payloads.

Not SANDBOX-VERIFIED, not EXTERNALLY VERIFIED, not FOUNDER-ACCEPTED. No real supervisor has run the host. No live
organ transport exists. CMC, VDM and VEPMC remain 0.

## Not achievable in this increment (preserved targets with blocking dependency)

- **P2 in full (a chosen supervisor restarts the process).** Blocked on the G5 selection. The entry point and the
  linkage are ready.
- **Unattended acknowledgment of any recovery risk.** Never done here. Whether a supervisor may ever do it is part
  of the G5 decision.
- **A microVM tier for untrusted generated code.** Blocked on the SR001 isolated verification facility.
- **Authenticated host identity.** `--host-id` must match `host:<name>` but is declared, not authenticated. Blocked on
  G6 or a workload identity decision.
- **An aggregate memory bound for the isolation namespace.** Needs a delegated cgroup on the host that runs
  qualification.
- **Live DALEOBANKS and WMI transport.** Blocked on organ-side work: DALEOBANKS never serializes a `ContextPacket`,
  its manifest wrongly claims the context-packet contract, it has no CI, and `build_packet` never sets
  `recommended_action`.
- **Adoption of venture-assessment 1.2.** A constitutional contract decision.
- **Registration in the boundary allowlist.** Also a constitutional contract decision.
- **Escalation delivery to the founder.** Today it is a file a person reads. A founder channel decision is needed.

## Rollback and kill criteria

**Rollback.**

- Revert the sixth-increment commits.
- `<ledger>.head` and escalation files from any trial are side files. Read them, then delete them. Ledger records
  remain as evidence.
- `qualify()` falls back to the subprocess path.
- The organ adapters are additive.

**Kill criteria.** Kill the mechanism if any falsification condition above is ever observed, or if the founder rules
that no host may run the loop unattended.
