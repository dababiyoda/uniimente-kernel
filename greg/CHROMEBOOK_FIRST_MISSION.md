# First founder body on Alfonso's Chromebook

The intended first body is the computer Alfonso actually owns. This is a
**developmental** run through ChromeOS's Linux environment (Crostini), not a
claim that it has been run on their Chromebook. The iPhone can become a remote
interface after its transport has been tested on these devices; it cannot
replace the persistent Linux process. No model key, paid API, public posting or
community data is required for this bounded local mission.
Alfonso may later choose a Mac or hardware GREG researches and recommends;
the first-body designation does not appoint that future hardware or authorize
a purchase or migration.

## 0. Check the only hardware prerequisite

On the Chromebook, open **Settings → About ChromeOS → Developers**. If **Linux
development environment** is offered, select **Set up**. If it is disabled by
an administrator or absent, stop: this path has no verified execution body.
Do not enable ChromeOS Developer Mode. Google's Linux setup instructions are
at <https://support.google.com/chromebook/answer/9145439>.

In the Linux Terminal, check `python3 --version` (at least 3.11) and
`git --version`. Debian in the Linux environment ships without the Python venv
package: install it with `sudo apt install python3-venv` (the doctor below reports
it as `python_venv_available`). ARM and Intel Chromebooks both work: every required compiled dependency publishes
Linux ARM64 and x86-64 wheels for Python 3.11 that Debian 12's glibc 2.36 accepts, so no compiler is needed
(re-checked against PyPI on 2026-10-28). One optional engine is the exception: the pinned Z3's only Linux ARM64
wheel needs glibc 2.38, so an ARM Chromebook on Debian 12 runs without Z3 (see the engines paragraph below).
Keep the repository and `~/.uniimente` **inside Linux
files**, not on a shared ChromeOS mount. After cloning below, before creating
any key or body, run `python3 -m greg doctor --chromebook` from the repository.
If it reports `ready_for_linux_service: false`, stop and use its `missing`
checks to diagnose the local runtime. The diagnostic creates no key or body.

## 1. Install the review branch and designate this body

**One command (recommended).** In the Linux terminal:

```bash
sudo apt install -y python3 python3-venv git          # once; skip if already installed
sudo apt install -y bubblewrap libseccomp2   # recommended: without them GREG's network runs unconfined and worker.commission refuses
mkdir -p ~/src && cd ~/src
git clone -b claude/greg-full-machine-completion-whgiee https://github.com/dababiyoda/uniimente-kernel
cd uniimente-kernel && bash greg/chromebook/install.sh
```

`install.sh` checks that this is ChromeOS Linux, picks Python 3.11+, builds the
venv, writes a `greg` command to `~/.local/bin`, runs the doctor, creates the
body, creates your key (you type the passphrase; the script never sees it),
enrolls it, enables `greg-body.service`, and asks you to sign the designation of
this machine as your first body. Re-running preserves your body, keys, enrollment
and accepted designation. It rewrites the command wrapper and default service
configuration; review any customized service before rerunning. Then skip to step
2. The manual steps below do the same thing by hand.

Keep the body home inside Linux files (the default is `~/.uniimente/greg`), never in a folder shared with ChromeOS
(`/mnt/chromeos`) or on a network drive. There, Linux can keep using its cached copy of the evidence ledger after
the other side replaces or deletes the file, so recorded evidence could vanish without notice. The installer stops
with code 15 when `--home` or `GREG_HOME` points at such a folder (9p, any FUSE filesystem including virtio-fs, NFS,
SMB or a cluster filesystem), and `greg init`, `greg run` and `greg foundry restore` refuse it too.

The installer derives the public key from your actual signing key and checks it
against any companion `.pub` file and the body's current enrollment. A mismatch
stops before service installation or designation; it keeps existing keys and
enrollment intact. To inspect your public key locally, use
`greg founder public --key ~/.greg-founder.pem` (GREG asks for the passphrase).
After an authorized key rotation, use the newly enrolled key. An enabled service
and a queued designation are setup states; inspect `greg status` before a mission.

It also installs GREG's open-source reasoning engines (Z3, OR-Tools, SciPy, NetworkX,
SymPy; about 550 MB, binary wheels only), one at a time, and prints how many are present. If your
Chromebook has no wheel for one, the install still finishes with every other engine, and that one is
listed as missing with the reason (`greg doctor --chromebook`, `engines.engines[].why_missing`). On an ARM
Chromebook on Debian 12 that is Z3, whose functions then abstain and GREG asks before one is needed. Add
`--no-engines` to skip the step. N1 needs none of them.

**Manual install (equivalent):**

```bash
mkdir -p ~/src && cd ~/src
git clone https://github.com/dababiyoda/uniimente-kernel && cd uniimente-kernel
git checkout claude/greg-full-machine-completion-whgiee   # the review candidate named in greg/chromebook/REVIEW_BRANCH; use main once merged
python3 -m venv ~/.uniimente/venv
~/.uniimente/venv/bin/pip install -r requirements-dev.txt
~/.uniimente/venv/bin/pip install --only-binary=:all: -r requirements-cognition.txt   # optional engines; on an ARM
# Chromebook this one call fails as a whole (no Z3 wheel for glibc 2.36): install.sh installs them one at a time
alias greg='~/.uniimente/venv/bin/python -m greg'
greg doctor --chromebook                            # stop here if not ready
greg init --read-root ~/src --deliver-root ~/GREG
greg founder keygen --key ~/.greg-founder.pem
greg founder enroll --pubkey <paste the hex printed by keygen>
```

**Optional, before `greg init`:** if Ollama is already running inside this
Chromebook's Linux environment with a model downloaded locally, add
`--local-model '<name-from-ollama-list>'` to `greg init`. Disable Ollama's cloud
features before starting it; see [local cognition](README.md#optional-open-weight-local-cognition).
To let Capability Genesis use that route later, install the service with
`greg service install --platform linux --builder models` in place of the
default service-install command below. The initial repository brief still
works with `--no-model` and no Ollama at all. Do not install or download a
model merely to count the first closure.
After a body exists, use the founder-signed `greg model set --route ollama
--local-model '<downloaded-name>' --key ~/.greg-founder.pem` to replace a
model, or `greg model set --off --key ~/.greg-founder.pem` to detach cognition;
the open console refreshes before the next draft/sign action. Mission state
stays on the same ledger.

Choose your own passphrase; do not give the private key to an agent. Make sure
you recognize the new body ID and that this is the device you intend to use.
The next command queues a founder-signed **designation**, which the body must
accept before your first mission. It does not grant GREG new capabilities or
permissions. Because your key is protected by your passphrase, the same command
also queues a **founder-tier attestation**: the ledger's record that the holder of
the key signing your missions claims it is passphrase-protected. The `greg` commands
make that claim only after decrypting a protected key file, so a test key or a
`--no-passphrase` rehearsal never gets it by accident. It is a claim, not proof: the
body sees only your public key, and anything that can read an enrolled private key
could sign the same attestation itself. Keep your key file protected and never give
it to an agent. It grants nothing either. Without it, every closure,
your first one (N1) included, stays a *structural candidate* and never moves
`greg path`. If you rotate
your key, or your body was designated before this existed, run
`greg founder attest --key ~/.greg-founder.pem` once, before signing the missions
that should count.

```bash
greg service install --platform linux
systemctl --user daemon-reload
systemctl --user enable --now greg-body.service
greg body designate --key ~/.greg-founder.pem
greg status
```

The service restarts a crashed GREG process while the Linux VM is running.
ChromeOS does **not** automatically start that VM at login, and sleep can
interrupt work. After a Chromebook restart, open the Linux Terminal to start
the VM, then confirm `greg status`. Closing the Terminal need not close the
VM; test this on your actual machine. ChromeOS background, reboot and power
behavior remain unverified until this run. The official container lifecycle
description is at
<https://www.chromium.org/chromium-os/developer-library/guides/containers/containers-and-vms/>.

### A key you cannot open

The installer asks for your passphrase twice when it creates the key (an empty answer or two different answers are
refused), then once more to prove the key opens **before** it enrols it. A key that does not open is never enrolled:
the installer stops with `STOP` and exit 16, and running it again and typing the passphrase you chose continues. A
key without a passphrase stops it with exit 17 (only `--no-passphrase`, for tests, enrols one). Anywhere a `greg`
command signs, a wrong passphrase is one line, `greg: incorrect passphrase for the founder key ...; nothing was
signed`, and exit 2; nothing is signed.

If you cannot recall the passphrase:

A key always moves together with its public companion `~/.greg-founder.pem.pub` when that file exists; the
installer stops with exit 14, before creating anything, if it finds the companion without its key.

- **The key was never enrolled** (the installer stopped at the check): move it aside, never delete it,
  `mv ~/.greg-founder.pem ~/.greg-founder.pem.forgotten` (and, if it exists,
  `mv ~/.greg-founder.pem.pub ~/.greg-founder.pem.forgotten.pub`), and run the installer again to create a new key.
- **The key is enrolled, and the body holds no mission evidence** (`greg vepmc` lists no missions and `greg status`
  shows no mission): stop the body (`greg stop --local && systemctl --user stop greg-body.service`), then move the
  body, the key and its companion aside yourself, `mv ~/.uniimente/greg ~/.uniimente/greg.unusable-key`,
  `mv ~/.greg-founder.pem ~/.greg-founder.pem.forgotten` and
  `mv ~/.greg-founder.pem.pub ~/.greg-founder.pem.forgotten.pub`, and run the installer again. This is your
  explicit act; GREG and the installer never remove a body or a key.
- **The key is enrolled and the body holds mission evidence**: keep that body and its ledger unchanged. Only the
  enrolled key can sign a rotation, so this body can no longer take your commands; install a new body beside it
  by running `bash greg/chromebook/install.sh` with `--home` and `--key` naming a new body folder and a new key
  file (for example `~/.uniimente/greg-2` and `~/.greg-founder-2.pem`), and keep the old one as evidence.
- **The key is enrolled but has no passphrase** (an install from before empty passphrases were refused, or one run
  with `--no-passphrase`): the installer stops with exit 17 and keeps the key and the body. Nothing that key signs
  reaches the founder tier, but it opens without a passphrase, so it can sign its own replacement. Create a
  protected key, `greg founder keygen --key ~/.greg-founder.pem.protected` (a new passphrase, twice), have the
  enrolled key sign the rotation, `greg founder rotate --key ~/.greg-founder.pem --new-key
  ~/.greg-founder.pem.protected` (the new passphrase once more), and wait until `greg status` lists only the new
  key under `founder_keys_enrolled` (the running body accepts the rotation on its next tick; with `--no-service`,
  run `greg run` until it does). Then run the installer again with `--key ~/.greg-founder.pem.protected`: it signs
  the founder-tier attestation with the new key. Keep the old key file as evidence; it no longer signs.
- A rerun whose `--key` names a file that does not exist, on a body that already has an enrolled key, stops with
  exit 14 before creating any key file: point `--key` at the enrolled key.

## 2. Run and judge one bounded mission

```bash
greg console --key ~/.greg-founder.pem --no-model
```

Open the private link `greg console` prints (it works once) in the Chromebook's Chrome browser. ChromeOS
forwards local Linux ports into its browser. Ask **“Brief me on the state of my
repositories.”** Review the proposed read and delivery scope, sign it, then
close the browser tab and press Ctrl-C in the Terminal. The service should
continue. Its brief uses local Git and public GitHub PR data; connectivity is
needed for the latter. See
<https://developers.google.com/chromeos/app-development/develop/web-environment>.

Check `greg status`, note the body PID, and run `kill -9 <body PID>` from the
Terminal. Check again for a new PID and a recovery record. Reopen the console,
approve the **one waiting delivery**, inspect the brief in `~/GREG/briefs/`,
then choose **Accept result** or reject it truthfully. Run:

```bash
greg vepmc
greg morning
greg presence --hours 2
greg vepmc > ~/GREG/vepmc.json
```

Keep `vepmc.json` with the brief: its row for this mission is the N1 closure, with its `evidence_level`.
`greg acceptance` is for after step 4 (section 8): its properties judge the Founder's First Mission, so run
now it would read NOT_YET for a closure `greg vepmc` already counts (its `n1` field repeats the vepmc result).

If GitHub refused some reads (rate limit, or a private repository), the brief lists
those gaps and GREG asks **once** for access, with the evidence and a no-cost option.
To give it a read-only token: `greg secret set github_token` (you paste it at a hidden
prompt; it stays on this body, never in the ledger; `greg secret remove github_token`
takes it back). Keep the outputs and the brief for review. A ledger row with all nine
conditions is only a **structural candidate**: the ledger cannot prove this
Chromebook is Alfonso's or that Alfonso was physically present. A real founder
run and inspection are required before anyone reports an externally verified
VEPMC increase. A fixture with a test key never counts.

`greg vepmc` keeps `VEPMC` as the compatibility name of `structural_candidate_count`;
each row's `evidence_level` says `STRUCTURAL_CANDIDATE` or, when the mission was signed
with your attested key, `FOUNDER_TIER` (`founder_tier_count`). `greg path` leaves N1
only on a founder-tier closure; a `--no-passphrase` rehearsal that satisfies all nine
ledger checks stays at N1 with `structurally_met: true`. Neither level is an external
verification: the ledger still cannot prove this Chromebook or this key is yours, nor
that the key is protected (the founder tier records the key holder's claim), so your
inspection and acceptance remain the external check. This does not stop the
signed mission runtime or delete later capability nodes.

## After the first closure: the second node (N2), still without a model

If your first closure was signed at the founder tier, `greg path` now shows N2: a closure that
needed a capability GREG did not have. Put a file you
downloaded (with its published SHA-256) under `~/src`, then ask in the console:
**"Verify ~/src/<file> against sha256 <the 64 hex characters>"**. GREG has no hashing
capability, so it finds the installed `sha256sum`, checks it against a frozen oracle before
using it, and verifies the file. Filing the verification record stops for your approval, and
happens only if the digest matches. Interrupt it once with `kill -9` while it waits, approve,
accept the result, then run `greg path` again. A second closure on an unrelated function, e.g.
**"Confirm ~/src/<draft> is at most 1500 words"**, shows the acquisition is not a one-off.

The same route with an open-source engine, if the engines installed: ask
**"Maximize 40 chairs + 30 tables. 2 chairs + 3 tables <= 120. 4 chairs + 2 tables at most 160."**
GREG finds the installed LP engine, shows its version and license, and waits for your Attach.
It then returns the plan with the price of each limit, accepted only on its own duality
certificate.

## The third node (N3): one business case, with you doing every outward act

GREG can now carry one customer case through the Kernel's commercial order (offer, acceptance,
payment, delivery, the buyer's confirmation, settlement) as a mission you sign. Before anything
runs, the signed mission fixes the buyer, the price and the acceptance terms:

```bash
greg mission new business-case --case "lease review 01" --buyer "Acme Property LLC" \
  --offer "a reviewed lease summary" --price 250 --currency USD \
  --acceptance "summary delivered within 5 business days" --key ~/.greg-founder.pem
```

- GREG drafts `offer.md` in the case folder. It carries a case
  reference, for example `CASE-LEASE-REVIEW-01`, which the buyer puts on the payment.
- **You** send the offer, collect payment, deliver, and ask the buyer to confirm. Each step is
  one costed ask in the console and on your phone, naming the file to save and the folder to
  save it in. GREG contacts, charges and pays no one. An answer to these asks is only a record,
  and the ask stays until GREG sees the file, usually within a minute or two.
- You save the evidence into the case folder:
  - `acceptance.txt`: the buyer's written acceptance;
  - `statement.csv`: an export from your payment account. Its columns default to
    `description,amount,currency`; a different export can be mapped in the signed mission.
  - `delivery.txt`: the delivery record;
  - `outcome.txt`: the buyer's confirmation.

  Each file carries the reference.
- **Payment counts only when exactly one posting matches the signed amount and currency to the
  cent and carries the reference.** A short or duplicate payment never counts.
- The settlement record is written only after payment, delivery and the buyer's confirmation
  are all observed. The separate appraiser re-checks that order.

`greg path` measures N3 from the ledger: a founder-signed case on this body, payment reconciled,
every outward step done by a person and observed (a step the person declined does not count),
GREG's own actions internal only and never a write to a file a person's step is measured by (a
statement GREG wrote is not a payment), appraised VERIFIED and
accepted by you, signed with your key at the founder tier (a case signed with a test key or a
`--no-passphrase` rehearsal shows as `structurally_met` with `evidence_level: STRUCTURAL_CANDIDATE`
and never moves the path). Your acceptance is what attests the buyer is real; the ledger cannot prove it.
What no build session can supply: a real buyer and their consent, the legal operator, and your
payment account.

## The fourth node (N4): a procedure you ratify stops costing you attention

After GREG closes the same kind of mission three times (for example three `word-limit` checks),
it proposes a standard procedure. Nothing changes until you ratify it.

```bash
greg sop list                                   # proposals waiting for you, and their inputs
greg sop show <procedure-id>                    # the evidence, the workflow, what may be pre-approved
greg sop ratify <procedure-id> --pre-approve file-record --key ~/.greg-founder.pem
greg sop run <procedure-id> --set path="$HOME/src/drafts/essay.md" --set words=500 --key ~/.greg-founder.pem
greg sop trend                                  # before and after, per verified outcome
```

- **The workflow is learned only from what you signed.** It is rebuilt from the verified runs:
  - anything that differed between them becomes an input (above, the file and the limit);
  - checks, capabilities and the light cone must have matched in every run, or no procedure is
    proposed.
- **A run uses no model, and you still sign every run.**
- **`--pre-approve` is limited.** It applies only to steps you approved in every one of those
  runs, internal at most and free:
  - each run you sign names that one step as pre-approved, so it does not stop to ask you;
  - the cone itself is not widened, so every step you did not pre-approve still asks;
  - contact with the outside world and any spend always ask.
- **`greg path` measures N4 from the ledger.** It is met when three runs of the ratified
  procedure:
  - closed on this body, each appraised VERIFIED, none rejected or abandoned;
  - asked you less per verified outcome than the runs that taught it;
  - used no more model spend;
  - and every closure it rests on (the three that taught it and the three runs) was signed at the
    founder tier; otherwise it is a structural candidate only.

## The fifth node (N5): does a temporary team beat something simpler?

A team is worth keeping only if it beats one worker, the same workers one after another, and (from
three members) a smaller team, on the same work under the same budget. You describe one trial in a JSON
file; GREG writes its missions and you sign them all at once, before any of them runs:

```bash
greg organizations trial team-trial.json --print-only   # every mission, and the most it could spend
greg organizations trial team-trial.json --key ~/.greg-founder.pem
greg organizations list                                 # each trial's verdict and the form to keep
```

- **It needs at least five cases,** each with one piece of work per role that this body has never done.
  Fewer could never pass the test, so GREG refuses them.
- **A tie keeps the simpler form.** So does losing a case the simpler form got accepted, costing more than
  the ratio you signed, or asking you more often.
- **Trying again costs evidence:** the second trial of the same team must pass at half the threshold.
- A team that lost still runs if it is the only route you sign. Beside another route, it goes last.

`greg path --node N5` measures N5. It needs a trial the team won, every accepted closure signed at the
founder tier, and receipts showing that each team worked under your one grant and dissolved. `greg path`
stops at N8 (more than one body), which has no ledger predicate yet; `greg path --node N6` and `--node N7`
read a later node at any time.

## The seventh node (N7): a second venture, and books that pay obligations first

Name the venture on each case. If you want to approve GREG's own writes in a new business, add
`--approve-writes`:

```bash
greg mission new business-case --venture leases --approve-writes --case "lease review 01" ... --key ~/.greg-founder.pem
```

After three verified cases, ratify the procedure GREG proposes, pre-approving its two writes. Then
run it for a second venture:

```bash
greg sop ratify <procedure-id> --pre-approve draft-offer --pre-approve record-settlement --key ~/.greg-founder.pem
greg sop run <procedure-id> --venture audits --set reference=CASE-AUDIT-01 --set buyer="..." \
  --key ~/.greg-founder.pem
```

`greg sop list` shows each procedure's inputs. Only what differed between the cases that taught it
becomes an input. If those three cases shared one price, offer and acceptance, the procedure keeps
them fixed, and `--set price=...` is refused. Vary them across the teaching cases if the second
venture needs its own.

Sign what each venture owes before any surplus counts. Tier names come from
`capital/allocation-policy.yaml`:

```bash
greg treasury set --venture audits --currency USD \
  --tier taxes_and_binding_legal_obligations=120 \
  --tier emergency_liquidity_and_operating_reserves=80 --key ~/.greg-founder.pem
greg treasury books
```

- **Revenue counts only from cases that closed N3:** paid to the cent, people did every outward
  act, appraised VERIFIED and accepted by you.
- **Surplus is what remains** after every tier above reinvestment is fully funded.
- **GREG moves and allocates no money;** these are books.
- **`greg path --node N7` measures N7** wherever the path stops. It is met when a
  procedure taught by one venture made at least two closed cases in another cheaper or faster per
  outcome, and that venture's books show surplus, with every closure that rests on signed at the
  founder tier.
- **Your judgment remains:** whether the second venture could stand alone.

## The sixth node (N6): one piece of work with a named person

When work needs a person (a designer, a bookkeeper, a lawyer), sign a mission that names them, the
relationship you arrange and pay yourself (`contract` or `employment`), the deliverable and the
acceptance terms:

```bash
greg mission new shared-work --task "Design the GREG logo" --person "Dana Reyes" \
  --relationship contract --function human.design_logo --deliverable logo.png \
  --acceptance "a square PNG, 1024 px, two colors" \
  --ai-task "Collect three logo directions with the reasons for each" --ai-budget-usd 0.5 --key ~/.greg-founder.pem
```

- GREG writes `handoff.md` first, with the task, the terms, a reference such as
  `WORK-DESIGN-THE-GREG-LOGO` and the person's right to decline. **You** send it; GREG contacts,
  hires and pays no one.
- You save into the case folder, in order:
  - `consent.txt`: their written agreement, carrying the reference;
  - their deliverable;
  - `review.txt`: `ACCEPT <reference>`, or what to revise (the mission waits).

  GREG then writes `outcome.md`.
- **A refusal is honored.** If they decline, save `declined.txt` with the reference:
  - GREG withdraws its ask and never asks that step again;
  - it asks you to choose: name someone else in a new mission, do it yourself, or abandon.

`greg path --node N6` measures N6 from the ledger wherever the path stops. It needs:

- the handoff written before anything was asked;
- every step of the person's, and your review, observed;
- an AI worker's part of the work, accepted by a separate appraisal before the person was asked to build on
  it (add `--ai-task "..."`, and cap its spend with `--ai-budget-usd`; it starts only once the person agrees);
- GREG's own actions internal only, and none of them a write to a file the person's steps are
  measured by;
- the closure appraised VERIFIED and accepted by you;
- the mission signed with your key at the founder tier.

Your acceptance is what attests that the person is real and the relationship lawful; N6's gate stays
external evidence, and the ledger measures only its own side.

## 3. What "persistent" means on this Chromebook

ChromeOS stops the Linux environment when you sign out and, by Google's design,
does not start it again at sign-in; closing the lid suspends it. GREG's missions,
blockers and evidence survive all of that, and the service restarts a crashed
process while Linux runs, but GREG is **not working** while Linux is stopped or
asleep. It does not pretend otherwise:

- `greg presence` (and the first question of `greg morning`, `q0_was_i_present`)
  reports measured availability, every absence with its cause (`process_lost`,
  `os_stop_or_shutdown`, `host_suspended`, `deliberate_stop`) and the due mission
  observations that ran late because of it. Your deliberate stops are not counted
  against availability. The `kill -9` in step 2 appears as one `process_lost`
  absence bounded by the last heartbeat.
- If availability stays below 75% while missions run late, GREG raises **one**
  `BODY_AVAILABILITY` decision with no-spend options first (keep the Chromebook
  signed in and charging; match mission cadence) and, only after that, the option
  of researching always-on hardware you would own. It buys, rents or enrolls
  nothing, and argues from mission lateness, never from its own continuation.

Model cognition is open-source-first: with no selection GREG uses no model at all
(the repository brief needs none). A stored API key or an installed Claude Code
never turns on a paid model; only a route you name in a signed `greg model set`
does.

To stop: `greg stop --local`, then
`systemctl --user stop greg-body.service`. A deliberate stop remains stopped.

The original Mac instructions are retained in [`FIRST_MISSION.md`](FIRST_MISSION.md)
for other environments and historical evidence; no Mac is required here.

## 4. The Founder's First Mission in Mission Control

`greg console --key ~/.greg-founder.pem --no-model`, then open the private link it prints. The first page is
Mission Control. It answers what GREG is, what it can do on this body now, what it is doing, what you can
command and what needs your authority. Put the kernel checkout GREG should read under `~/src` (for example
`git clone https://github.com/dababiyoda/uniimente-kernel ~/src/uniimente-kernel`), then:

1. **Prepare the Founder's First Mission** with an effort budget (8 is a good start). Review exactly what
   signing allows: read-only survey, selection and composition; one private dossier into `~/GREG/first-mission/`;
   a private Foundry page; the dossier kept by digest. Budget $0. Sign.
2. GREG stops once and asks you to **Attach `cognition.dp_knapsack`**, its exact selection engine. That ask is
   the approval boundary: attaching is your decision. Attach it from the front page.
3. While it works, run `greg status`, note the PID and `kill -9 <PID>`. The service restarts the body. Nothing
   is repeated: every completed step is a retained receipt, and the next one binds its input from it.
4. When it closes, open the dossier from the front page. **Accept result** or reject it truthfully.

`greg vepmc` then shows whether this closure meets every condition on your designated body. Only you can judge
the dossier; GREG's appraisal only proves it re-derives from the sources.

## 5. Run it again (memory)

Run the First Mission a second time, after you or another agent change the repository. Its dossier gains
"What changed since last time" and the lesson retained by the first run. That comparison comes from the ledger,
so it survives restarts.

## 6. Ventures: the commerce rehearsal (FIXTURE)

In **Ventures**, prepare the commerce rehearsal. It sells your latest dossier through GREG's company loop to a
fixture buyer: offer, signed order, delivery, signed acceptance and books reconciled to the cent. The buyer is a
published test key and no payment rail is called. It shows the machinery cooperating; it is not evidence that
anyone would buy anything.

## 6a. Give GREG a tool you install (optional)

GREG can use tools from MCP servers you install, without anyone rebuilding them. A server runs with no network and a
read-only view of what the mission names, so nothing it does can change anything you own.

```bash
sudo apt install -y python3-venv
python3 -m venv ~/src/tools/git && ~/src/tools/git/bin/pip install mcp-server-git
```

In Mission Control, **Command → Tool servers you installed** now lists `git`; **List its tools** shows what it offers.
Then ask in words, for example *Use the git server to show the status of ~/src/uniimente-kernel*. Review the
proposal (read-only, nothing to approve beyond observing), sign it, and the answer appears under **Latest answers**,
marked as untrusted data with its receipt. Ask it to commit and GREG asks for the commit message, which it does not
guess from your words. A commit could not happen anyway: the repository is read-only to the server, and git's own
"Read-only file system" error is what a write gets. `greg mcp list --tools` shows the same in a terminal. A server that needs launch arguments (the filesystem server takes the folders it may serve) reads them
from a `greg-mcp.json` beside it: `{"args": ["/home/<you>/src/notes"], "readable": ["/home/<you>/src/notes"]}`.

A tool that changes something (writes a file, posts to a service) runs only as an `mcp.act` mission, and GREG
stops and asks you first. The request shows the folders it may write, the hosts it may reach through the relay
and the credential handles it receives (`greg secret set mcp:<name>`, or `--from-file <path>` for a server that
reads a key file, such as a service-account JSON); approve exactly that, or reject. To bind a credential to the
hosts it is for, add `--host api.example.com`, and `--expires 2027-03-31` to stop its use after that day: GREG then
refuses any use that can reach another host, whatever a request says. `greg secret uses` lists every use and refusal
this body made, never a value (a draft you ask for in the console calls its model without a line there). Everything
else stays read-only. For a change to a file, say it with the text in quotes, for example *Use the notes server to
append "call the broker" to ~/src/notes/plan.md*: GREG proposes the mission, asks before it runs, and closes it
only when it reads the file itself and finds the text. Words do not grant hosts or credentials; those missions are
signed by hand.

A hosted MCP server (a URL rather than something installed) works the same way, and every call to it waits for
you: the decision names the server, its one host and the credential handle. If the service signs in with OAuth,
run `greg mcp login <name> <url>` and approve GREG in your browser; if it gave you a token instead, run
`greg mcp token <name> <url>` and paste it at the hidden prompt. GREG keeps it only if the server accepts it, sends
it only to that server, and
Mission Control then lists the server and the tools it offered. Either way, grant only what the service lets you narrow, because an approved call can
do whatever the login permits. Then ask in words, naming a page that will show the change:
*Use the notes service to add "ship the wedge", then check https://notes.example.com/board*. GREG picks the tool
from the list the service gave at login, asks for your approval, and closes the mission only when it renders that
page and finds the text. Rendering a page needs Chromium inside the Linux container (`sudo apt install -y chromium`);
ChromeOS's own Chrome is outside it.

## 7. Founder control

From Mission Control, **Pause GREG (signed)** then **Resume**; prepare any mission and **Revoke** it before it
acts; **Stop GREG** writes the local stop file (`greg start --local` to run again). From the phone, the existing
channel stays the route: `greg serve` plus `tailscale serve --bg --https=443 http://127.0.0.1:8765`, with a
delegated, expiring device key (`greg device enroll`). The phone reads status and decisions and signs commands;
it never holds your founder key.

## 8. Record what actually happened

```bash
greg acceptance
```

It reads this body's own ledger (read-only) and reports each property as PASS or NOT_YET with the step above
that produces it, and keeps a copy in `~/GREG/acceptance/`. It says FOUNDER-DEVICE only when the mission ran on
your designated first body; a ledger still cannot prove who held the keyboard. Send that file with your
judgment of the dossier: that is the founder-device evidence nothing in a sandbox can supply.

```bash
greg acceptance --path              # every node of the path; --node N3 judges only that one
```

This runs each path node's own exit check on the same ledger and answers ACCEPTED, MET_AHEAD, AWAITING_EXTERNAL,
REFUSED (with why), NOT_YET (with what is missing) or NO_PREDICATE. A rehearsal body, a key that never attested its
passphrase, or a body you never designated is refused whatever its missions did. It exits 0 when every node asked
about is accepted, 1 when something is not there yet and 2 when it refuses.
