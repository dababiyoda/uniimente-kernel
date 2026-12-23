# Deliberation: a stop guard outside the Body, and the founder's phone channel (2026-12-23)

Scope: `greg/stopguard.py`, `greg/founder_channel.py`, `greg/pilot_domains.py` and their callers. Evidence: `docs/evidence/greg-stop-guard/`, `docs/evidence/greg-founder-channel/`, `docs/evidence/greg-pilot-transfer/` (each 2026-12-23). All five roles were written by one session; no independent reviewer has read this.

**Target effect.** The founder's signed STOP ends execution, measured at the processes, in under 60 seconds even when the Body is frozen. The founder can teach, inspect and challenge from a phone without that becoming permission. No metaphor is involved.

**Residual deficit.** The Body enforced its own STOP. Measured before the change: with the Body frozen, its worker was still writing 60 s after a signed STOP.

## Alternatives

| Option | Why not, or why |
| --- | --- |
| Do nothing | the measured 60 s failure stays |
| Simplest: a shorter tick and a check in each worker | a frozen or hostile Body runs neither |
| systemd or launchd stop | ends processes well, but authenticates no signed STOP and confirms nothing to the phone; still usable to supervise the guard |
| Strongest: a separate OS user, cgroup or VM owner of the kill switch | stronger against a hostile Body with the same user; needs administrator rights on the founder's computer. The upgrade path |
| **Chosen:** a separate process that signs a 10 s lease, authenticates the STOP itself and confirms when no process is left | needs no privilege, reversible, off until the founder turns it on |

## Five roles

- **Builder.** One small module owns the kill path; the Gate, keys and command format are unchanged.
- **Adversary.** A Body running as the same user could kill the guard or forge its files. A killed guard stops renewing the lease, so the Body stops acting. A process that leaves the workspace and changes its session is not found; the 'hostile' test covers ignored signals and detached children only.
- **Operator.** One more process to keep alive. If it dies GREG stops, which is the safe failure, and costs availability. macOS is untested.
- **Beneficiary.** The page says CONFIRMED only when nothing is left, and says that a note permits nothing. Teachings stay on this machine unless the model is local.
- **Constitutional.** Narrowing for execution. The one widening: a phone key may sign `FOUNDER_NOTE`, which holds no authority. STOP is lifted only at the computer; a restored backup does not lift it.

## Pass 1, structural inversion

- Advantage: an independent kill path. It reverses if the guard becomes a second authority. Bound: it can only end processes and withhold leases.
- Disadvantage: the guard is a single point of failure. Converted: its death is a stop.
- Advantage: teachings improve drafts. It reverses if a teaching is read as permission. Bound: the draft's scope is identical with and without it (tested).

## Pass 2, attacking the strengthened design

- A STOP refused because the inbox was full, or because the ledger was torn, was found and fixed: the guard takes it outside both.
- CONFIRMED was once reported while a detached grandchild ran. Fixed; tested.
- 17 single changes that each remove one guarantee are all caught (`scripts/ci/check_stop_guard_mutants.py`).
- An exported business file was believed too readily and produced losing proposals in development. PROPOSE now needs the buyer's confirmation.

## Unresolved dissent

Same OS user for guard and Body; macOS; the measured latencies are from a container, not the founder's phone and network. Kill condition: any case where CONFIRMED is shown while a process of the Body still runs.

**Rollback.** Do not start the guard: without `greg guard init` the Body behaves as before. **Decision:** experiment, draft only; activation is the founder's. **VEPMC:** 0.
