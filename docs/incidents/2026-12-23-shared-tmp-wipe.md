# Incident 2026-12-23: a systemd experiment wiped the container's real `/tmp`

- **Who:** agent session `session_014DGns6jQrpMATXk1tm2fjR`, working on #499. **Where:** its own cloud container, which no other contributor shares.
- **Severity:** no canonical repository, branch, key or remote was damaged. Working files were destroyed.
- **Status:** closed by a tested safeguard. The real-wipe test has passed on throwaway CI runners, four times on 2026-12-23 (first at `a334271c`, latest at `8b465cb9`).

## What happened (UTC, from the session transcript)

| Time | Event |
|---|---|
| 13:52:38 | First boot of systemd under `unshare --pid --mount --cgroup --uts --ipc`. |
| 13:52:38 to 13:55:09 | systemd's cleanup (`systemd-tmpfiles`) emptied the real `/tmp`. The command timed out with no sign of it. |
| 13:55:57 | Next command fails: `sup/boot.sh: No such file or directory`. The missing file was noticed. Its cause was not. |
| 13:56:04 | The scripts are rewritten and systemd is booted **the same way again**. `/tmp` is emptied a second time. |
| 13:57:11 | Cause understood. A copy-on-write root replaces the shared one. |

## Cause

**The assumption that failed:** "private mount namespace" was read as "private filesystem". A mount namespace gives a private table of mounts. `/` in that table was still the machine's own disk, so every delete was real.

| Boundary | Private? |
|---|---|
| Process IDs, IPC, hostname, `/run`, cgroups | yes |
| **`/tmp`, `/var`, `/etc`, `/home`, `/root`** | **no: the machine's own** |
| `/dev`, raw disk included; root's full powers; network; environment, tokens included | no |

**Why it happened twice:** the first failure showed as a missing file, and the response was to recreate the file. Nothing required explaining the loss before running the same command again.

**The first repair was incomplete too.** The copy-on-write root of 13:57 still bound the host's whole `/dev` and kept root's powers, so the raw disk stayed reachable. No damage came from it. It was found while writing this record.

**Which controls should have caught it:**
- `greg/worker_isolation.py` and `greg/isolation.py` confine GREG's workers. Nothing applied that discipline to an agent's own experiments.
- `scripts/ci/probe_isolation.py` lists what a host offers. It does not test containment.
- No rule asked for proof of isolation before a destructive experiment.

## Loss

Checked against git's own metadata, which lives in the main repository and survived, and against every command this session ran on each copy after its last commit.

| Worktree | Commits | Unstaged or staged work |
|---|---|---|
| `abo`, `anc` | on GitHub | `git status` was clean after the last commit; later commands only fetched, pushed or compared |
| `black-start-recovery-20261121`, `founder-read-signed-not-before-20261113` | on GitHub | no command touched them after their last commit except a fetch and a comparison |
| `line` | on GitHub | **one uncommitted file, lost:** a regenerated `greg-data-exposure-ledger.json`. It is generated output, and the same fix was committed the same day |

**Also lost, and not rebuilt:** the session's scratch folder. It held helper scripts, drafts of comments already posted, and run logs. The receipt validator was extracted again from its workflow.

**What this cannot establish:** the transcript records this session's tool calls. A change made by something outside them would not appear. No such process is known, and none is claimed not to exist. This corrects the earlier report to the founder, which said it could not be known whether uncommitted edits existed.

The wipe also left small files under `/var/log/journal`, `/var/lib/systemd/timers` and `/var/cache/ldconfig`, and rewrote `/etc/ld.so.cache`. The container is temporary.

## Safeguards

1. **`scripts/disposable_host.py`** runs a destructive experiment on a copy-on-write view of the machine. Before each run it plants sentinel files outside and probes from inside: change the sentinels, open the disk, change kernel settings, reach a local service, read a secret. If anything is reached it does not start. The original fault, recreated, is refused (`tests/integration/test_disposable_host.py`).
2. **`scripts/checkpoint_work.py`** keeps every worktree's unfinished files as git objects outside the worktree. Secrets are left out and named.
3. **`docs/collaboration/START_HERE.md`** asks for both, and for the cause of any unexplained loss before a command is repeated.

**An agent that did not write the launcher then attacked it** and found what its tests had missed. Commands beside systemd ran without the limits. systemd inside used the machine's own control groups. A shared `/etc` was not noticed. Ending the launcher left the experiment running. Each is fixed, with a test. That review came from the same session's tools, so it is not an outside assessment.

**A second lesson, from building safeguard 1.** The agent's first draft would have run a real `rm -rf` inside the unproven launcher on this same container. The permission check stopped it. The probe now touches only its own sentinels, and the real wipe runs only on a throwaway CI runner.

## Limits

- `/etc` and `/var/lib` are readable inside as copies, so do not keep secrets there. `--network host` shares the machine's own services.
- The launcher shares the machine's kernel and root's user id. It contains careless experiments, not hostile code. Hostile code needs a virtual machine.
- Checkpoints live on the same machine until pushed. A lost container still loses an unpushed one.
- The conclusion falls if a sentinel is damaged in any run, or if the real-wipe test fails in CI.
