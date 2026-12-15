# Body Zero: a GREG body that runs without a session

Date: 2026-12-12. Founder decision 2 in [the reality report](REALITY-REPORT-2026-12-12.md), prepared and verified
before asking. Nothing here is activated.

## What it is

[`.github/workflows/body-zero.yml`](../../.github/workflows/body-zero.yml) wakes GREG once an hour on a standard
GitHub-hosted runner of this public repository. Standard hosted runners are free and unlimited on public repositories
([GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)), so there is
no added spending. [`scripts/body_zero/cycle.py`](../../scripts/body_zero/cycle.py) restores the body from the
`greg-body-zero` branch and runs `greg run` for a bounded number of ticks. It then records the cycle and hands the
state back. The body's identity, ledger, missions, inbox and deliveries live on that branch. Its two private keys
live only in encrypted Actions secrets.

The body runs only what the founder signed. Nothing else is accepted: the body verifies every founder signature itself.

| Property | How | Evidence |
|---|---|---|
| Survives the session and the host | every cycle starts from an empty home; identity and missions come from the state branch | `test_mission_outlives_the_host_and_the_chain_continues` |
| Recovers from a kill | the state is written only after a cycle finishes; a killed cycle loses only its own work, and the next cycle continues the same verified chain | `test_a_cycle_killed_mid_run_loses_only_itself` (SIGKILL mid-run) |
| Dependable stop | `home/STOP` committed to the state branch: the next cycle runs nothing. Also: repository variable off, or disable the workflow | `test_a_committed_stop_stops_the_body` |
| A write never loses the founder's | The cycle records the state revision it read; `cycle.py persist` keeps a `home/STOP` or `home/inbox/` change committed while the cycle ran (a removed STOP stays removed) and refuses the whole write if anything else in the state moved. The push is a plain fast-forward | `test_a_stop_committed_mid_cycle_survives_the_write_and_stops_the_next_cycle`, `test_a_command_committed_mid_cycle_is_kept_and_a_removed_stop_stays_removed`, `test_a_stale_cycle_is_refused_when_the_bodys_own_state_moved` |
| Private keys never published | the driver refuses a state holding a `.pem`, `.key` or `secrets.json`, before and after the run; the workflow checks again before handing the state on, and the commit job checks a third time | `test_refuses_a_state_holding_a_private_key_and_a_host_without_keys` |
| The body holds no write token | the job that runs GREG has `contents: read`; a second job with write permission runs no GREG code and only commits the state | workflow permissions |
| Measured cost | each cycle records CPU seconds, wall seconds and ledger growth in `cycles.jsonl` | `cycles.jsonl` rows |
| Bootstrap at one path, run at another | read roots and the delivery folder are fixed at bootstrap, so the founder sees exactly what the body may read; a cycle never rewrites them | test fixture |

Live run in the container, with a test key (2026-12-12): a signed `engineering-brief --daily` mission read this
repository's checkout and the open pull requests from api.github.com, delivered a brief and closed `DONE` under the
independent appraiser. The brief itself is in [`docs/evidence/body-zero-2026-12-12/`](../evidence/body-zero-2026-12-12/).

## What running the body found and fixed

The first live brief listed eight pull requests as failing, among them #361, which was green. GitHub returns
one check run per check suite. Editing a pull request's description starts a new suite, so a check that failed and
was then re-run appears twice. The brief counted both runs. The brief now counts only the newest run of each (app,
name) pair (`greg/briefs.py` `_latest_runs`; `test_a_rerun_check_supersedes_the_failure_it_repeats` fails on the old
code). On the same live data, the items needing the founder's attention fell from 9 to 2, and the false failures fell
from 8 to 0. #360 is one checked case: its receipt check failed at 20:03:02 and passed at 20:04:18 on 2026-12-01.

## The founder's steps to activate (none taken)

Run on your own machine, from a checkout of the merged code:

```sh
# 1. Create the body once. Paths are the runner's; your founder key stays with you.
python scripts/body_zero/cycle.py bootstrap --state ./bz-state --home ./bz-home \
  --founder-pubkey "$(python -m greg founder public --key ~/greg/founder.pem)" \
  --read-root /home/runner/work/uniimente-kernel/uniimente-kernel/repos \
  --deliver-root /home/runner/greg-body/deliveries
# 2. Store the body's two private keys as secrets, then delete ./bz-home.
base64 -w0 bz-home/device_ed25519.pem | gh secret set GREG_BODY_DEVICE_KEY_B64
base64 -w0 bz-home/witness.key        | gh secret set GREG_BODY_WITNESS_KEY_B64
# 3. Publish the public state as the greg-body-zero branch (an orphan branch holding only bz-state).
# 4. Sign the first mission against the body's public body.json and commit the file into home/inbox:
python -m greg --home bz-state/home mission new engineering-brief --key ~/greg/founder.pem --daily \
  --preauthorize-delivery --github dababiyoda/uniimente-kernel \
  --local kernel=/home/runner/work/uniimente-kernel/uniimente-kernel/repos/uniimente-kernel
# 5. Turn it on:
gh variable set GREG_BODY_ZERO --body on
```

A signed command expires after 24 hours by default (`--ttl-hours`), so commit it to the inbox within that window.
Read the briefs under `home/deliveries/briefs` on the branch. To stop the body, commit `home/STOP`.

## Limits, stated

- The workflow runs only from the default branch, so the body cannot run until this code reaches `main`
  (founder decision 1). Merging alone still activates nothing.
- GitHub may delay scheduled runs under load. In a public repository it disables a schedule after 60 days with no
  repository activity, and a re-enable is one click. Hourly is the intent, not a guarantee; `greg presence` and
  `cycles.jsonl` measure what actually ran.
- The state branch is public: anything a mission delivers is published there. Missions over private data do not
  belong on this body.
- The container run used a test key. It moves no founder-tier metric (VEPMC stays 0) and proves nothing about the
  founder's own key custody.
- The workflow file itself has not run. Its first execution happens after activation, so the first `cycles.jsonl` row
  is its acceptance.

## Stop latency (open)

A STOP committed to the branch takes effect at the next scheduled cycle: up to about an hour, longer
if GitHub delays the schedule. A cycle already running finishes its bounded ticks (at most 6 x 5 s of
work, inside a 30-minute job limit). The founder's target is under sixty seconds from his action to
confirmed enforcement; this host does not meet it. Disabling the workflow or setting `GREG_BODY_ZERO`
off prevents the next cycle but does not cancel a running one (cancelling the run does). Nothing here
is a phone stop.
