# Who can cause an outside effect, and whose decision it follows

A reading of seven repositories on 2026-12-23, for the founder's directive of the same day (sections 5 and 6). It is a
code reading, not a proof: a path nobody noticed is not listed.

## Every organ

| Repository | What can act outside | Whose decision | Consistent with one authority? | Next step |
|---|---|---|---|---|
| Kernel / GREG | `external_contact`, `financial` and `irreversible` capabilities | the Kernel Gate, a registered grant, a signed founder answer, and now the disclosure | yes | sign or reject the Gate bytes |
| DALEOBANKS | posts, replies and quotes to X, all through `services/publish_authority.py` | **its own** grants, minted by its admin API from an approved request; exact text, account and target; single use | no: strict, but a second decision maker that knows nothing of the five tiers | Kernel #480 supplies the replacement; adoption in DALEOBANKS is founder-only |
| WealthMachineIntelligence | none found: the treasury only plans, and approval and no-execution are hard-coded | not applicable | yes | keep its manifest ceiling at `internal_write` |
| RailScout | nothing: no executable code on `main` (drafts #9 and #13 add some) | not applicable | yes | declare consequences when code lands |
| PumpStation | a demo server that stores wallet logins; it moves no funds | not applicable | yes | drafts #16 and #23 repair the login |
| RESEARCH-IN | **three workflows set to deploy on merge**: Fly.io, Vercel production, `terraform apply` | whoever merged | **no**: a merge was meant to be a deployment | draft RESEARCH-IN #24 makes them manual. None has ever run, and as written each would start and then fail at setup, so the risk was latent |
| build-your-own-x | nothing: a reading library | not applicable | yes | none |

The Foundry, Venture Cells and Goal Gravity live in the Kernel and propose through the same engine. A model's proposed
move that does not say what it causes is now treated as permanent, so it reaches a person.

**What was not consolidated, and why.** DALEOBANKS' grant check stays. It is strict, it is tested, and removing it before
the Kernel decision is adopted there would leave a gap. It becomes an inner safeguard when #480's check is adopted.

## The ten steps, and the test that shows each

All of this ran in a sandbox. No step touched the outside world.

| Step | Evidence |
|---|---|
| 1. Recognize an objective | `test_one_machine_ten_steps.py`: a signed mission |
| 2. Plan | the same mission's plan and capability choice |
| 3. Identify consequential and irreversible steps | `test_consequence_disclosure.py`: five tiers |
| 4. Decide which need a person | `test_a_plain_approve_does_not_accept_a_permanent_consequence`; `test_a_recoverable_act_inside_the_signed_mission_is_not_held_up` |
| 5. Ask precisely | `test_a_permanent_act_is_disclosed_accepted_run_once_verified_and_remembered` |
| 6. Validate the authorization | expired, changed, revoked and replayed acceptances in `test_greg_informed_authorization.py` |
| 7. Execute through the authorized capability | the first informed-authorization test, once, through the Gate |
| 8. Detect deviation, staleness and replay | `test_a_change_made_between_ticks_is_seen_before_the_next_external_act`; `test_a_replayed_acceptance_runs_nothing_twice` |
| 9. Contain and recover | `test_greg_containment.py` |
| 10. Keep the causal record and learn | the ledger record names tier, disclosure, witness and outcome; `test_greg_learned_routing_gain.py` shows a verified result changing a later choice |

**The gap in step 10:** no test yet carries one *permanent* act's verified outcome into a later, different decision. The
two halves are proven separately.

## The next bottleneck

A disclosure is only as honest as the person or agent who wrote it. The system proves that the founder accepted these
exact words; it does not prove the words were complete. Everything above rests on that one weak point.

Two things already narrow it. GREG can only form read-only capabilities by itself, so every declaration of an outside
effect is one of three written in reviewed source. And `tests/unit/test_consequence_declarations_pinned.py` pins all
three, so softening one fails CI until someone reviews it. Neither shows that a declaration was complete to begin with.

**Smallest decisive test:** plant ten capabilities whose declarations understate what their code does (for example, code
that deletes, declared as reversible) among ten honest ones. A reviewer that reads the code and not the declaration must
flag at least nine of the ten and hold up none of the honest ones. If it cannot, undeclared-is-permanent should become
declared-by-the-builder-is-permanent until someone else confirms it.

**Update, same day: the fallback rule is now in force; the test above has not been run.** An external capability whose
declaration is not part of the reviewed source is shown with its builder's claims plus one permanent consequence:
nobody else confirmed the list. So it waits for the founder's explicit acceptance, however harmless it calls itself,
and then runs. Copying a built-in's name or provider does not help, and neither does softening one at run time. The
cost is that an honest new capability waits too, until a reviewer adds it to the source. Not covered: a capability that
understates its *class* (calls an outside effect internal). Genesis builds only `read_only` capabilities in a sandbox
without network, and registering any other is still a reviewed change, but no check compares a class with the code.
