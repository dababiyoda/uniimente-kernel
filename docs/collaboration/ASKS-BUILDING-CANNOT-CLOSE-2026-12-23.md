# The 65 asks that building cannot close, each with its action

The directive register at `321f3aac` (`python -m acceptance check`):

| State | Asks | Who acts |
|---|---:|---|
| Met: a named test covers it (no test runs during the count, so this is a ceiling) | 83 | |
| Buildable, not built | 124 | the unit named on each ask in `acceptance/directive-sections.json`; claims on board #96 |
| The founder's | 32 | section 1 |
| Outside events | 20 | section 2 |
| Standing rules | 13 | section 3 |
| **All** | **272** | |

The classes do not overlap and nothing is unclassified. The founder's figure of 271 came from a session's rounded "about 122"
buildable plus 84, a count that already included one unmerged draft. 83 and 124 on the line, or 84 and 123 with that
draft, both give 272.

This page decides nothing, grants nothing and changes no count. `tests/unit/test_asks_building_cannot_close.py` fails
when an ask of these three classes is missing here or listed twice.

## 1. The founder's 32 asks come down to 12 decisions

The ready-to-act package for the first ones (commands, time, risk, how to undo) is on draft #542. The order is by how
much each unblocks.

| | Decision | Asks it opens | Recommended | Until you decide |
|---|---|---|---|---|
| F1 | Run GREG once on your Chromebook with your own key (about 30 minutes, no cost) | S4.A5, S24.A3, S26.A4, S57.A3 | Yes, once the candidate commit's CI is green | Every proof is signed with a test key |
| F2 | Keep using it for real goals over weeks. No new decision, only use | S2.A4, S16.A3, S19.A4, S27.A3, S29.A5, S30.A4, S40.A5, S58.A5, S72.A5, S75.A2, S77.A3 | Yes, after F1 passes | Nothing shows that GREG saves you time |
| F3 | Sign or reject the Consequence Gate change, #182 (about 15 minutes) | S36.A1 | Sign after F1, once you have read the one file | A risk raised after your approval may still run |
| F4 | Does a mission that ends in a truthful "this is blocked" count as a verified mission? | S57.A2 | No. Count it beside the metric, never in it | It is not counted |
| F5 | Pair your iPhone with Body 1 over a private network (a free Tailscale account) | S28.A7 | Yes, after F1 | The phone path is tested with test devices only |
| F6 | May a paired phone start a goal, or only decide, critique, pause and stop? | S28.A5 | Keep it to decisions until F5 has worked for some weeks. A lost phone could then start work | It cannot start a goal |
| F7 | One provider login and a small one-off spending cap for a trial with real AI workers | S21.A3, S38.A4, S39.A3 | After F1, with the cap you choose | Stand-in workers show the mechanics, not the quality |
| F8 | Which worker posture is yours: required isolation, or supervised with stated limits | S52.A3 | Required. Supervised only if the Chromebook cannot isolate, which F1 shows | Required |
| F9 | The first action with a real effect, and how much freedom to earn from it | S18.A3, S59.A3 | Decide after F2 shows accepted missions. Start with one reversible action | GREG prepares and recommends only |
| F10 | Real accounts, public posts and customers | S31.A7, S42.A4, S71.A4 | Not yet. One account and one approved post first, after F9 | Nothing is sent or published |
| F11 | Merge the matching changes in the organ repositories | S51.A3 | One at a time, each after an outside review, RailScout #9 first | The Kernel tests pinned drafts |
| F12 | Buy or rent hardware; allow a class of physical actions | S48.A4, S50.A5, S68.A5 | Not now. No current mission needs either | Refused |

## 2. The 20 outside asks: how each gets its evidence

"Does not count" is there because each of these has a tempting stand-in.

| | Asks | Evidence that closes it | First step, and who can take it | Does not count |
|---|---|---|---|---|
| E1 | S24.A2 | The worker-confinement step of Canonical CI green on the exact commit. It requires real isolation and fails on a skip | **No founder needed:** read that job when the queue reaches it. Provider network then remains the open half (I.I5) | This container, which has no bubblewrap |
| E2 | S25.A3 | The `launchd agent` job of `user-supervisor.yml` green on the exact commit. The runner is a real Mac | **No founder needed for the supervisor half.** Keychain and worker isolation on a Mac still have no test | A rendered configuration file |
| E3 | S36.A4 | A timestamp from a public authority over GREG's own ledger head, checked by someone who does not run GREG | After F1: allow one timestamp host, sign `ANCHOR_CONFIGURE` | A local or test authority |
| E4 | S47.A5, S49.A4 | A backup restored on a second machine; a second machine enrolled over a real network | A borrowed or rented machine for a day is enough (F12 only if bought) | Two folders or two processes on one computer |
| E5 | S1.A4, S17.A5, S64.A4 | Ten decisions with the forecast sealed first and the real outcome recorded later | F2. Forecast scoring is built; each mission of yours can add one | Simulated or replayed outcomes |
| E6 | S43.A5, S44.A3, S46.A4, S64.A3, S72.A4 | One real customer: an accepted offer, a payment that reconciles with the bank, a delivery, and what the customer says later | F10 with one offer. A free Stripe test account proves the mechanics before that | Test payments, your own purchases |
| E7 | S61.A3, S75.A3 | A second real venture that costs less, or fails less, than the first | After E6 has closed once | Two simulated ventures |
| E8 | S42.A3, S63.A3 | A measure agreed with participants before the start, taken again months later, with their consent | Choose the measure while preparing E6, so the "before" value exists | GREG's own opinion of the benefit |
| E9 | S41.A4 | One real person who accepts one task under a lawful agreement and is paid | After F9 | A session or a worker playing the person |
| E10 | S5.A3 | Your exported conversations and the organ histories, listed with a digest each | You export them and place them where Body 1 can read; GREG lists them. Parts that no longer exist are recorded as missing | A summary written from memory |
| E11 | S2.A5 | Nothing single: it names horizons (businesses, people, bodies, sensors) | Each part closes through E4, E6, E9 and F12. Keep it open until they do | Declaring the architecture ready |

## 3. The 13 standing rules: what keeps showing they hold

A rule is never finished. Each has a guard that runs on every change, and a place no guard looks. That second column is
the work left; a breach found there is a defect, whatever the count says.

| | Asks | What fails today when it is broken | Where nothing looks |
|---|---|---|---|
| P1 | S10.A3, S73.A2, S74.A2 (no inflated claims) | `tests/unit/test_directive_sections.py`, `tests/unit/test_acceptance_harness.py`, `tests/unit/test_greg_founder_tier.py` | Pull request texts, board comments and chat |
| P2 | S69.A7, S74.A1 (bad results are kept) | `tests/unit/test_greg_failure_closure.py`, `tests/unit/test_append_only_witness.py` | Results a session never records |
| P3 | S59.A2, S69.A11 (being capable gives no permission) | `tests/unit/test_greg_platform.py`, `tests/unit/test_autonomy.py`, `tests/unit/test_consequence_gate.py` | Effects that do not reach the Gate, such as a session's own tools |
| P4 | S69.A10 (nothing merges itself) | `tests/unit/test_greg_workers.py` | Other agents' git use. Branch protection on `main` is the outer guard |
| P5 | S31.A6 (never bypass the computer's protections) | `tests/unit/test_greg_worker_isolation.py` | Computer-use routes outside the worker path |
| P6 | S41.A3 (never manipulate people) | `tests/unit/test_greg_founder_asks.py` | Text handed to workers, and messages to people once F10 opens |
| P7 | S2.A3 (no claim to be conscious) | `tests/unit/test_greg_platform.py` | Anything GREG writes through a language model |
| P8 | S9.A3, S76.A3 (a metaphor is not a design) | `tests/unit/test_genomes_developmental.py`, `tests/unit/test_founder_effect_doctrine.py` | New designs; the deliberation record is the check there |

## What this changes in practice

- **Two of the 20 outside asks need no outside event for most of their evidence** (E1, E2): a CI job already produces it.
- **F1 opens the most.** F2, F3, F5, F7, E3 and E5 all wait for it. One 30-minute run is the bottleneck for more of
  this list than any other act.
- **Nothing here asks for all 12 decisions now.** F1 is the only one that is useful today.
