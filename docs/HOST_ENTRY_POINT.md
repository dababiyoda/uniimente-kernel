# Goal Gravity host entry point

Status: **draft PR #160, sixth increment.** Building this does not install it. Installing it would not activate it,
and activating it would grant no consequence authority. Nothing in this repository installs, enables or starts a
supervisor.

Decision record: `docs/decisions/ADR-GOAL-GRAVITY-005.md`. Code: `egregore/host.py`. Tests:
`tests/unit/test_goal_gravity_host.py`, `tests/integration/test_goal_gravity_host_restart.py`.

## What it is

`python -m egregore.host run-once` makes one bounded invocation of the Goal Gravity loop. It is **not** a scheduler, a
daemon or a supervisor. Founder-loop entry gate G5 (`docs/founder-loop-entry-gate.json`) reserves the choice of
trigger and supervision to its owner, and requires that an existing scheduler be selected and linked before anything
new is built. This module is the call that any of those candidates makes.

Each invocation does the following and then exits:

1. **Reopens canonical history.** It reads the head checkpoint (`<ledger>.head`) and opens the ledger. A torn tail is
   passed to `provenance.recovery.recover_torn_tail` with `expected_head` set to the checkpoint and **no acknowledged
   risk**, so the only tail repaired unattended is a plain `partial` append that wrote no stop. Every other tail stops
   for a person: `complete_record`, `stop_record`, `partial_unverified`, damage, or a refusal.
2. **Checks the checkpoint against the verified chain.** A checkpoint equal to the head, or exactly one record behind
   it (a crash between an append's fsync and its checkpoint), is normal. Two cases stop for a person: a checkpoint
   further behind (appends bypassed the checkpoint), and a checkpoint the chain does not contain (acknowledged history
   was truncated or forked).
3. **Replays an unfinished trigger.** A durable `egregore.host_trigger` record that has no turn record is replayed
   under the same trigger id and discovery time before anything new runs. The loop's per-trigger idempotence and its
   open-attempt guard then apply.
4. **Runs at most one due turn.** It reads `wake_schedule()`. If a goal is due, it appends a `host_trigger` record
   naming the trigger id, the clock, the due alternatives it considered and the budget, and then calls `turn()`.
5. **Passes no Consequence Gate, executor or grant.** No consequence can execute through this entry point.

## Exit codes (the supervisor contract)

| Exit | Status values | Meaning | Supervisor action |
|---|---|---|---|
| `0` | `ran`, `nothing_due`, `sealed`, `hibernating_by_budget` | the invocation completed | none; the next timer tick runs it again |
| `2` | `configuration_error` | the factory or the constitution could not be loaded | stop; a person fixes the deployment |
| `3` | `needs_person` | a state the host must not decide: a recovery that would need an acknowledged risk, missing or forked history, a checkpoint behind, a failing turn, wrong factory wiring | **do not restart**; read `<ledger>.escalation.json` |
| `75` | `busy`, `checkpoint_lost` | another writer holds the ledger, an interrupted recovery is resumable, or a checkpoint write failed after a durable append | retry later (`EX_TEMPFAIL`) |

An unchanged blocked state is the same escalation. Each later observation increments `observations` and
`last_observed_at` in the one escalation file and appends nothing to the ledger, so P5 holds: no duplicate escalation
and no ledger growth without a change. When the escalated state no longer blocks a run, the file is moved to
`<ledger>.escalation-resolved-<fingerprint>.json` and an `egregore.host_reopened` record with
`event: escalation_resolved` is chained.

## First run and adoption

- **A new ledger** (no file and no checkpoint) is created on the first run.
- **Existing history with no checkpoint** stops with `checkpoint_missing`. A person adopts it once with `--adopt`,
  which writes the checkpoint at the verified head. After that, every run is anchored.
- **A missing ledger with a checkpoint** stops with `history_missing`. The host never starts a fresh chain where
  checkpointed history used to be.

## Budget

`--max-model-calls` and `--max-cost-usd` default to `0`. A zero budget puts the `ResourceGovernor` in `HIBERNATE`,
which wakes nothing. A due goal under a zero budget is therefore reported as `hibernating_by_budget`, and nothing is
appended, rather than running an empty turn that would leave the goal due for every later firing.

## Linkage for each G5 candidate

These are linkages, not installations. Each one shows how the candidate would call the entry point, so the owner can
compare them on equal terms. Paths, users and intervals are placeholders.

### systemd service and timer

```ini
# goal-gravity-host.service  (placeholder paths)
[Unit]
Description=Goal Gravity host invocation (prepare-only)

[Service]
Type=oneshot
User=uniimente
WorkingDirectory=/srv/uniimente-kernel
ExecStart=/srv/uniimente-kernel/.venv/bin/python -m egregore.host run-once \
  --ledger /var/lib/uniimente/goal-gravity.jsonl \
  --factory deployment.loop:build \
  --host-id host:goal-gravity-1 --supervisor systemd-timer \
  --max-model-calls 2 --max-cost-usd 0.50
# Optional: restart a failed run before the next tick. Exit 3 must never restart.
Restart=on-failure
RestartSec=30s
RestartPreventExitStatus=3 2

# goal-gravity-host.timer
[Timer]
OnBootSec=2min
OnUnitInactiveSec=15min
Persistent=true

[Install]
WantedBy=timers.target
```

`systemd.service(5)` documents that `RestartPreventExitStatus=` "will prevent automatic service restarts, regardless
of the restart setting configured with Restart=". For `Type=oneshot` services the same page rejects `Restart=always`
and `Restart=on-success`, but not `on-failure`. Older systemd releases rejected every restart setting for oneshot
services; upstream pull request 7474 lifted that, and Debian buster's systemd still rejected it. Verify `Restart=` on
the target release. Without it, the timer's next tick is the restart, which is enough for P2 because every invocation
is idempotent.

Sources: [systemd.service(5), man7.org](https://man7.org/linux/man-pages/man5/systemd.service.5.html);
[Snapcraft forum, oneshot restart on buster](https://forum.snapcraft.io/t/restart-condition-not-respected-for-oneshot-systemd-service/);
[backport of "Allow restart for oneshot units"](https://git.almalinux.org/rpms/systemd/src/branch/c8/SOURCES/0782-Allow-restart-for-oneshot-units.patch).

### cron

```cron
*/15 * * * * cd /srv/uniimente-kernel && flock -n /var/lib/uniimente/host.cronlock .venv/bin/python -m egregore.host run-once --ledger /var/lib/uniimente/goal-gravity.jsonl --factory deployment.loop:build --host-id host:goal-gravity-1 --supervisor cron --max-model-calls 2 --max-cost-usd 0.50 >> /var/log/uniimente/host.jsonl 2>&1
```

cron has no restart and no exit-code policy. The next tick is the retry. An exit-3 state is re-observed and counted
each tick and never duplicated, so cron cannot turn a blocked state into repeated escalations. `flock -n` is a
courtesy: the ledger's own single-writer lock already turns a concurrent run into exit 75.

### APScheduler (DALEOBANKS already runs it)

```python
import subprocess
from apscheduler.schedulers.blocking import BlockingScheduler

CMD = [".venv/bin/python", "-m", "egregore.host", "run-once", "--ledger", "/var/lib/uniimente/goal-gravity.jsonl",
       "--factory", "deployment.loop:build", "--host-id", "host:goal-gravity-1", "--supervisor", "apscheduler",
       "--max-model-calls", "2", "--max-cost-usd", "0.50"]

def invoke():
    code = subprocess.run(CMD, cwd="/srv/uniimente-kernel").returncode
    if code == 3:
        scheduler.pause_job("goal-gravity-host")   # a person resumes it after reading the escalation file

scheduler = BlockingScheduler()
scheduler.add_job(invoke, "interval", minutes=15, id="goal-gravity-host", max_instances=1, coalesce=True,
                  misfire_grace_time=300)
scheduler.start()
```

`max_instances=1` prevents overlapping runs. `coalesce=True` rolls missed runs into one, per the APScheduler 3.x user
guide. Running the host as a subprocess keeps it out of the organ's process and credentials. Source:
[APScheduler 3.x `add_job`](https://apscheduler.readthedocs.io/en/3.x/modules/schedulers/base.html).

### Temporal

A Temporal workflow with a schedule calls one activity that runs the same subprocess. The activity's retry policy
lists the exit-3 outcome as a non-retryable error type, and exit 75 as retryable with backoff. Temporal adds a
server, a worker and its own durable history beside the Evidence Ledger. That is a second durable state store, and it
needs its own reconciliation rule (the ledger stays canonical). It is listed for completeness. The gate names existing
schedulers first.

## G5 selection memo (for the gate's owner; not a decision)

| Candidate | Restart without a human (P2) | Exit-code policy | New state store | Already in the organism | Cost |
|---|---|---|---|---|---|
| systemd timer and service | yes (timer tick; optional `Restart=on-failure`) | `RestartPreventExitStatus=3` | no | no | none on a Linux host |
| cron | yes (next tick) | none needed: exit 3 is idempotent | no | no | none |
| APScheduler job | yes (next interval) | in the job wrapper | no (in-memory job store) | yes: DALEOBANKS runs it organ-locally | a long-lived Python process |
| Temporal | yes (schedule plus retry) | non-retryable error types | **yes** | no | server and worker operations |

**Observation.** All four can call the entry point unchanged. Only Temporal adds a second durable history.

**Inference.** The simplest candidates that satisfy P1 and P2 are a systemd timer (on a host the founder operates) or
the APScheduler runner DALEOBANKS already operates (if the organ host is the intended site). Each is a configuration
change, not new architecture.

**What remains the owner's decision.**

1. Which candidate, and on which host.
2. Whether any supervisor may ever acknowledge a recovery risk (`unanchored`, `complete_record`, `stop_record`) on the
   founder's behalf. This entry point never does. Every such case escalates.
3. The budget a supervisor may pass (`--max-model-calls`, `--max-cost-usd`).
4. The delivery channel for `<ledger>.escalation.json`. Today it is a file that a person reads.
5. Whether the host's declared `--host-id` needs to become an authenticated workload identity. It is recorded as
   `recovered_by` and is unverified.

## Evidence tier

IMPLEMENTED, UNIT-TESTED and INTEGRATION-TESTED. A stand-in supervisor runs the CLI as a subprocess, and a real
SIGKILL is sent inside the `gravity_turn`, `intervention` and `host_trigger` appends. Each crash is followed by one
unattended restart that reopens the ledger, replays the same trigger once and closes it. A `no_newline` tear is
escalated with exit 3 and does not restart-loop.

Not SANDBOX-VERIFIED and not run under any real supervisor. No supervisor is installed, so P2 in full ("the chosen
supervisor restarts the process") still waits on the G5 selection.
