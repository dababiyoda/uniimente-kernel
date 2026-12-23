# STOP enforced and confirmed by a process that is not the Body, 2026-12-23

**Product delta.** The founder taps Stop on the phone page. A separate process, the stop guard (`greg guard run`), authenticates the command, ends the Body and everything the Body started, and confirms the STOP only when none of those processes exists. It works when the Body is frozen, killed, flooded or hostile. Before, a STOP took effect when the Body read its inbox, and nothing confirmed it.

## Measured

Container, test keys, real processes. Time runs from before the signature to confirmation; the limit is 60 s.

| Case | Before | After |
| --- | --- | --- |
| Running mission, its worker and the worker's detached child | not measured | 0.4 s |
| Body frozen (`SIGSTOP`), worker running | worker **still writing 60 s after STOP** | 8.4 s |
| Body killed, workers disconnected | not measured | 0.3 s |
| No model reachable, mission blocked | not measured | 0.4 s |
| Body that ignores `SIGTERM` and deletes the STOP | not measured | 8.3 s |
| Full command inbox, torn ledger line, frozen Body | refused by code (`429`) | 8.3 s |
| Seven stops, pauses and resumes at once | not measured | 0.4 s |
| Tap on the phone page in Chromium (iPhone profile), Body frozen; timed by the page | never confirmed | 8.6 s |

The 8 s cases are the grace period: a healthy Body gets 8 s to record what its workers did, then everything left is killed. The tests do not take the guard's word: the workers write a line every 50 ms, and each test checks that the lines stop and the processes are gone.

## How it works (`greg/stopguard.py`)

- **Lease.** The Body acts only under a lease the guard signs. It names one process of one home and lasts 10 s on the machine's own clock. No guard, no lease, no action: running workers are ended and nothing is dispatched.
- **Latch.** A STOP is recorded in the guard's directory, outside the body home. Only `greg start --local` on that machine lifts it. No signed command does, and a lifted STOP cannot be replayed.
- **Restored copies.** A backup of the home contains neither lease nor latch. Putting an older copy back does not bring back permission to run. The same copy in another folder gets no lease.
- **What already happened.** The record lists each dispatched action whose outcome is unknown, and any dispatch begun after the STOP (none in any test). After resumption the Body reconciles the unknown ones and repeats none.
- **Phone.** `/api/command` answers "received, not yet enforced". `/api/stop` says CONFIRMED, STOPPING, or UNCONFIRMED. The page tells the founder to go to the computer if 60 s pass.

## Defects found on the way, and fixed

- **A moved Body could never act again.** A Body restored on another machine kept the old machine's guard settings, and `greg guard init` refused a second guard. The restore now marks the guard as left behind: the Body still acts on nothing until that machine has its own guard and the founder has resumed it. In a test with real processes, a mission accepted on a lost machine finished once on the new one, and STOP works there.
- **A false confirmation.** The first version said CONFIRMED while a worker's detached grandchild was still writing: its parent had died between two looks. The Body now adopts its orphaned descendants, and what a killed Body leaves in its workspace is recognized.
- **The phone's STOP could be refused.** A full inbox returned 429. A Body frozen in the middle of a ledger line made the phone server fail to read the keys. A STOP now bypasses the inbox bound, and the reader leaves out an unfinished line.

## Tests

- `tests/integration/test_greg_stop_guard.py` and `tests/integration/test_greg_phone_e2e.py`.
- `scripts/ci/check_stop_guard_mutants.py` removes each safeguard in turn (19 safeguards; a rerun after the merge caught 18. The miss was `adopt_orphans`, which the tests had caught only when an orphan appeared between two looks; a test with no race now catches it, checked by hand); it is wired into Canonical CI.

## Limits

- Not run on a founder device or over a real phone network. The 60 s requirement is met in the container only.
- If the phone cannot reach the machine, no STOP arrives. `greg stop --local` and turning the machine off remain.
- The guard and the Body run as the same OS user. Code that fully controls that user could steal the guard's key.
- An effect already sent to another machine cannot be recalled. It is reported as unknown.
- Rolling back the whole disk, the guard's directory included, brings back what the disk held.
- macOS has no process adoption, so a detached child there can be missed. The macOS path has not been run.
- Body Zero (GitHub Actions) has no such guard and stays off.

**Evidence level:** integration-tested with real processes. **VEPMC:** 0. **Authority delta:** none; the guard can only withhold.

## Founder decision: turn it on for your own machine

- **Smallest action:** on that machine run `greg guard init`, then `greg service install --guard --platform linux` (or `macos`), load the unit it prints, and restart the body.
- **Why only you:** installing and loading a service on your computer is activation.
- **What it unlocks:** the first STOP timed from your real phone.
- **Risk:** if the guard is not running, the body does nothing until it is.
- **Cost:** $0.
- **Undo:** stop both units and delete `stop_guard` from `body.json`.
