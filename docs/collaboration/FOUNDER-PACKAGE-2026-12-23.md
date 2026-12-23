# Founder package, 2026-12-23

What only Alfonso can do, ready to act on. It updates [FOUNDER-ACTIONS-2026-10-22](FOUNDER-ACTIONS-2026-10-22.md) and points to the existing runbook and reviewer package; it does not replace them. Nothing here grants, signs, spends or merges anything.

**Order that unblocks the most:** 1 (device run), then 2 (#182 signature), then 3 (RailScout #9). The rest can wait.

| # | Item | Your time | Cost | Ready? |
|---|---|---|---|---|
| 1 | Run GREG on your Chromebook | about 30 min | $0 | when the candidate's CI is green |
| 2 | Sign or reject #182 | about 15 min | $0 | ready to review |
| 3 | Merge RailScout #9 | about 10 min | $0 | needs an independent review first |
| 4 | Worker lease (D.G7) | none | $0 | **you decided this on 2026-12-15** |
| 5 | Standing approvals (F.G4) | none yet | $0 | **you decided this on 2026-12-23**; the tests come to you first |
| 6 | Merge the line into `main` | later | $0 | **not recommended yet** |
| 7 | Credentials and spending | per item | mostly $0 | table below |
| 8 | Outside security review | a quote first | unknown | package ready |

## 1. The device run

**Use the Chromebook.** It is the path with an installer, a runbook and a rehearsal. The Mac path is not ready. In its first real run on a Mac runner (2026-12-23) GREG restarted and repeated nothing, but the run did not pass (H.G7).

**Candidate:** `8b465cb94be346c311d663c0dc7ebf5461a9ea81` on `claude/greg-full-machine-completion-whgiee`. Its integrator ran the full suite on it (14,224 passed, 0 failed). GitHub's own checks were still queued on 2026-12-23. **Do not install until they are green.** One release commit is being prepared (#96 comment 8013047953); it replaces this one here when it is ready.

**Requirements**
- A Chromebook with **Settings → About ChromeOS → Developers → Linux development environment**. ARM or Intel. Not Developer Mode. If the option is missing or blocked, stop and tell us: that is a result.
- Python 3.11 or newer and git, inside Linux. Internet access. No model, API key, account, subscription or other hardware.
- Disk: about 550 MB for the optional reasoning engines (`--no-engines` skips them) plus the repository and Python packages. We have **no measured minimum** for memory or disk on a Chromebook. Your run supplies it.
- **Verified so far:** a Linux container and CI runners. **Never verified:** any Chromebook.

**Install that exact commit**

Paste the whole block at once. Each step runs only if the one before it worked, so a problem stops it before anything is installed.

```bash
sudo apt install -y python3 python3-venv git bubblewrap libseccomp2 &&
mkdir -p ~/src &&
git clone -b claude/greg-full-machine-completion-whgiee https://github.com/dababiyoda/uniimente-kernel ~/src/uniimente-kernel &&
cd ~/src/uniimente-kernel &&
git reset -q --hard 8b465cb94be346c311d663c0dc7ebf5461a9ea81 &&
git rev-parse HEAD && git status --short &&
bash greg/chromebook/install.sh &&
export PATH="$HOME/.local/bin:$PATH"
```

It prints the commit before the installer starts; it must match. If it says the folder already exists, stop and tell us: do not delete it. The last line makes the `greg` command work in this window; a new window finds it by itself.

The commit hash covers every file in the repository. Python packages are not hash-pinned; pip checks them against PyPI over TLS. That is a known limit.

**Your key** is created on the Chromebook with a passphrase you type. Nobody needs the file or the passphrase: not an agent, a chat, or a repository. The body keeps only the public half. If something asks for either, stop.

**The experiment** is runbook section 2, one bounded and consequence-inert mission:

| Stage | What you do | What must be true |
|---|---|---|
| Identity and boundaries | After signing the designation: `greg setup`, then `greg status > ~/GREG/status.json && head -30 ~/GREG/status.json` | Steps 3, 4 and 10 are ticked. The second command shows this body's id, its process number (`pid`) and your key. No mission is signed yet, so there is nothing it may do |
| Authorized mission | In the console: "Brief me on the state of my repositories." Read the scope, sign | One mission, traceable to your signature |
| Useful work, evidence kept | Close the browser tab | The mission continues; it waits for one delivery approval |
| Interruption | `kill -9` and that `pid`; wait 15 seconds; `greg presence --hours 2` | It lists one `process_lost`, and the `pid` in `greg status` is a new one |
| No repeated work | `greg decisions` | Still one waiting delivery, not two |
| Result | Approve it, read `~/GREG/briefs/`, then accept or reject it **truthfully** | A separate appraiser gives its own verdict |
| What it kept | `greg morning > ~/GREG/morning.json`, `greg vepmc > ~/GREG/vepmc.json` | The first answers what it did, why, and when it was away |
| Stop | `greg stop --local`, wait two minutes, `greg presence --hours 2` | `state` is `STOPPED`, and it stays stopped |

**Pass:** every row holds. **Fail:** any row does not, and that is useful too. Send back `vepmc.json` and the brief; neither holds a secret, but the brief names your repositories.

**Limits during the trial.** It can read `~/src`, call the hosts you sign for, and write to `~/GREG` after you approve. It cannot spend, post, message, buy, or use a paid model. It does not work while Linux is closed or asleep. The service has no memory cap; if the Chromebook slows down, stop it.

**Emergency stop:** `greg stop --local`. This is the one that lasts: GREG stays stopped, even after Linux restarts.

- If GREG does not react: `systemctl --user disable --now greg-body.service`.
- If Linux itself is stuck: right-click Terminal → **Shut down Linux**. On its own this only pauses GREG; it starts again when you next open Linux. Run `greg stop --local` then.

**Start again:** `greg start --local`, then `systemctl --user enable --now greg-body.service`, then `systemctl --user restart greg-body.service`.

**Look inside:** `greg status`, `greg doctor --chromebook`, `journalctl --user -u greg-body.service -n 100`.

**Uninstall:** `greg stop --local`, then `systemctl --user disable --now greg-body.service`. Your evidence and key stay in `~/.uniimente/greg` and `~/.greg-founder.pem`; keep both if the run counts. Removing the Linux environment in ChromeOS settings erases everything, key included. **Roll back:** ask us for the commit first. We have not tested older code on a newer history, so the safe rollback today is to stop GREG and leave it stopped.

**Harsh faults stay off your device.** They are tested in sandboxes:

| Fault | Where it is shown |
|---|---|
| All stages above, as one rehearsal | `tests/integration/test_greg_chromebook_rehearsal.py` (2 passed on the candidate, 2026-12-23) |
| Supervisor killed; two processes want one body | `test_greg_supervisor_kill_process.py`; systemd cases in #499 |
| Authorization expires during work | `test_greg_lease_governs_worker.py` |
| A dependency is down, then returns | `test_greg_capability_recovery.py` |
| Unsigned or forged commands | `test_an_unsigned_answer_written_to_the_ledger_never_moves_a_mission`, `test_a_forged_command_acceptance_signed_by_an_unenrolled_key_is_refuted` |

**What a pass proves:** GREG kept one authorized mission going through a crash, on your hardware, under your key. It does not prove readiness for unattended or real-world action, and it graduates nothing.

**Next runs, each harder, only after this one:** a reboot and a night asleep; a mission that needs a capability GREG lacks; two organs in one mission; a swapped model; five accepted missions with less of your time on each.

## 2. #182: the Consequence Gate

- **What you would sign:** one file, `policy/consequence_gate.py`, at sha256 `732607ba97130fc9a95d842ada22b276138151884dda8434219e070ae482ef61`. Today's file is `1c189be5…6f2e`. Both digests were recomputed on 2026-12-23. The branch conflicts with the line (`8b465cb9`) in one test file, `tests/unit/test_consequence_gate.py`, not in the file you would sign; its owner resolves that before the merge.
- **What changes:** the gate only refuses more. An action whose risk is raised after approval no longer runs without a person. A delegated grant can no longer exceed or outlive its parent. Evidence freshness can be checked, but that part is **not switched on anywhere yet**.
- **What it allows:** those bytes, in that file. No action, spending or merge. It has no expiry: it holds until you authorize a different digest.
- **Risk:** something the old gate allowed may now be refused. **Undo:** authorize the old digest again.
- **Not done:** no reviewer outside the building agents has read it. Its CI ran on an older base: 6 of 7 jobs passed, and job 3 is red by design until you sign.
- **How:** the four commands are in #182 under "How Alfonso authorizes or rejects". They run on your own device. **To reject,** close #182.

**Recommendation:** sign after item 1, with the same key, once you have read the file's diff.

## 3. RailScout #9

- **Commit:** `232f72421e5dbbf4ded6cc58ce5b4fd61cfbbf50` into `main` (`017d9f32`): 15 files, +845 −5, merges cleanly.
- **Effect:** RailScout gains a working tool that checks claims against exact source text. It does not check that a source is true.
- **Unblocks:** L.G2, and the three-organ tests can follow RailScout's `main` instead of a pinned draft.
- **Missing:** RailScout has **no CI workflow**, and there is **no independent review**. The Kernel's `railscout-consumer` workflow is the only automatic check of this commit.
- **Undo:** revert the merge commit. Nothing deploys from it.

**Recommendation:** merge after one reviewer who did not build it has read it.

## 4. Worker lease (D.G7): already decided

On 2026-12-15 you ruled: "The lease governs the worker. The worker does not govern the lease." It is built (#473) and on the line. Asking you again on 2026-12-23 was our mistake.

| Case | What happens now |
|---|---|
| Work needs longer than the lease | It fits, splits, asks for a longer lease, or declines. It never extends itself |
| Lease ends | The worker's whole process tree is killed; nothing it did is committed; a late result is kept only as quarantined evidence |
| The clock jumps | Elapsed time is measured separately, so a jump cannot extend a lease |
| Crash, unknown outcome | Marked uncertain. You are asked before anything repeats |
| Two owners | One process holds the ledger; the other waits |
| Network partition | A remote action whose end is unknown is reconciled before anything repeats |

**Known limit:** a process that hides its origin and leaves the tree can escape the kill where bubblewrap is absent. On macOS the kill has not been tested.

## 5. Standing approvals (F.G4): decided, not in effect yet

You answered on 2026-12-23 ("Yes to all"; the records are `INTENT-20261223-REPEAT-APPROVAL-LIMITS` and `INTENT-20261223-NO-BLIND-REPEAT` in draft #515).

| Class | May one approval cover repeats? | Ends at the first of |
|---|---|---|
| Read-only and reversible local work, same exact scope | Yes | 7 days, 20 runs, or one failure |
| Money, publishing, messages, credentials, anything irreversible | **Never** | — |
| Everything else | No: one approval, one run | — |

- **Unreadable results:** if GREG cannot read whether an outside action worked, it does not do it again. It asks you.
- **Today, until the change is in:** an unpaid approval stands until the mission ends, its deadline passes or a run under it fails, whatever its class. A paid one already covers one run.
- **Being built:** the limits by one session (#96 comment 8012014481), the no-repeat rule by another (8011671283). The limits stay out of the line until you have seen their tests.
- **The tests you should see:** a one-character change of target; a risk class raised after approval; run 21; the first run after 7 days; the clock set back; a restart after you revoke; a restored backup; a paid step hidden in an unpaid plan.
- **You can end an approval at once** by revoking, pausing or stopping.

**Your part:** nothing now. When the tests are ready you say whether the limits take effect.

## 6. The line into `main`

**Do not approve this yet.** At `8b465cb9` the line is 2,963 commits and 2,839 files ahead of `main`. One yes would cover changes nobody could review together, and its latest CI has not run. #316 prepares the cutover. The sequence: green CI on one commit, your device run on that commit, an independent review, then a decision on it alone. Drafts go into the line through its integrator, not through you.

## 7. Credentials and spending

| Blocked | Needs | Cheapest route | Can a stand-in show it? |
|---|---|---|---|
| B.G1, B.G7, C.G2: comparison with a language model | A model runtime | **$0:** a small open model on a CI runner. In this container, allow `ollama.com` and `huggingface.co` | No. The comparison needs a real model |
| D.G9: several real AI workers | A provider login and your signed spending limit | A small one-off cap that you set. The harness already works with a stub at $0 | The mechanics yes, the quality no |
| G.G7: payments | Stripe **test** key, free, from your account | **$0** in test mode. Live keys stay refused | Partly. An emulated rail shows the loop, not Stripe |
| G.G7: real demand | Your authorization of a real offer | Decide after the device run | No |
| I.G3: outside review | A reviewer | Item 8 | No |

Nothing will be bought, signed up for or requested without a yes to that one line.

## 8. Outside security review

**Ready:** `tools/redteam/` holds the threat model (7 assets, 6 trust boundaries, 14 attack classes with their tests), rules of engagement and a one-command baseline.

**Known weak spots to hand the reviewer**
1. The Consequence Gate holes that #182 fixes are still on the line.
2. The founder tier trusts the first enrolled key: whoever controls the machine at install controls it.
3. Without bubblewrap, workers share the body's user and network.
4. Python packages are not hash-pinned.
5. The evidence-freshness register is not switched on.
6. No supervisor test has passed on macOS yet. macOS also has no equivalent of the Linux file sandbox, so GREG never accepts a worker's code there by itself, and no answer of yours can accept it yet: a mission that changes code cannot close on a Mac.
7. The same holds on a Chromebook whose Linux lacks that sandbox. We do not know if yours has it; after step 1 the installer warns you if not. Other missions are unaffected.

**Ask first:** Can anything act without a valid signature? Can a worker reach the key, the ledger or the network? Does a revocation survive restart, restore and clock changes? Can the ledger be rewritten without the appraiser noticing?

**Your part:** choose a reviewer and approve a price. We have no quote. Agent reviews, including this one, do not count as independent.

## The numbers: 83 or 91 of 272

**83 is right for the shared line.** It has never been higher there: 77, then 82 (November 5), then 83 (December 15 to now). It has not fallen.

91 came from an unmerged draft branch, reported on 2026-12-16 (#96 comment 7782985274: "84 → 91"). Other drafts reported 84, 85, 86 and 92 the same way. Each counts itself plus 83, and they cannot be added up. The figures were true for their branches and were repeated without saying so.

| Measure, at `8b465cb9` | Value |
|---|---|
| Directive sections | 2 done, 54 partial, 21 open, of 77 |
| Directive asks met | 83 of 272 |
| Acceptance gaps open | 24 (26 at `4227a8ac`; the line has since closed two) |
| Missions on your device with your key | 0 |

**Rule from now on:** quote the count only with its commit, from `python -m acceptance check` on the line. "Met" there means a named test covers the ask. No test runs during the count, so 83 is a ceiling.

## Recovery across the organs

One set of rules, owned by the Kernel. Organs keep their own knowledge and never their own copy of recovery, identity or authority.

| Organ | Must survive | Must never repeat or revive | Today |
|---|---|---|---|
| DALEOBANKS | Identity, commitments, history | A post or message | Each publish attempt is bound to its Kernel mission and grant in a draft (DALEOBANKS #107) |
| WealthMachine | Venture research and evaluations | A transaction | Each requested assessment is recorded on its side in a draft (WMI #51) |
| RailScout | Sources, contradictions, open questions | Nothing external | Receipts can be recomputed (#9); a run is not yet resumable |
| Foundry, Venture Cells | Failed experiments; the books | A settlement | On the Kernel's own ledger |

**Shared already:** unknown outcomes are reconciled before a retry; restored bodies do not regain revoked authority; one writer per ledger. **Next step:** kill each organ in the middle of a signed exchange and show the Kernel reconciles it. That needs DALEOBANKS #107, WMI #51 and RailScout #9 merged or pinned.
