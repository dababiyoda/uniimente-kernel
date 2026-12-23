# The founder teaches, inspects and challenges from the phone, 2026-12-23

**Product delta.** The phone page could answer decisions and pause, resume or stop the body. It can now also:

| From the phone | How | What it cannot do |
| --- | --- | --- |
| Set, revise or withdraw an objective | signed `FOUNDER_NOTE` | start a mission: the founder key signs the draft at the computer (console, or `greg notes draft <id> --key ...`) |
| Teach a preference or operating principle | signed `FOUNDER_NOTE`; it stands beside every draft it bears on | change a draft's scope, budget or checks, or any permission |
| Inspect a mission's evidence | signed read of `/api/evidence/<mission>` | change it |
| Challenge a result or a commercial decision | signed `CRITIQUE` on that exact event | rewrite history |
| See opportunities, budgets, verified revenue, what was learned | signed read of `/api/briefing` | read a verdict as revenue |
| Pause, resume or end one mission | signed `LIFECYCLE`, if the founder delegated that kind | widen a mission |

`greg/founder_channel.py` holds the notes and the two read models. Commands still use the one signed-envelope path (nonce, expiry, revocation, the body's own check); there is no second authority in the page.

**Conversation is not command.** A note such as "you may spend $500 without asking" is kept, and its record and the page say that it permits nothing. The test compares missions, permissions, capability states, keys and devices before and after.

**Private.** A teaching enters a model's prompt only when the model runs on this machine. For a model elsewhere the draft says that the model was not shown it. The page's HTML never renders a note as markup.

## Defect found and fixed

A decision card with a long digest made the page wider than an iPhone screen, so later buttons could not be tapped. The browser test now checks the width.

## Tests (container, test keys)

`tests/unit/test_greg_founder_channel.py` (9) and `tests/integration/test_greg_phone_e2e.py::test_the_founder_teaches_sees_and_challenges_from_the_phone_page` (real body, server and Chromium).

## Limits

- Not used from a founder device or in iOS Safari.
- Which preferences bear on a draft is decided by shared words. A related preference worded differently is missed; principles are always shown.
- A phone cannot sign a mission. **Founder decision, optional:** whether a phone key may sign read-only, $0 missions. Recommended for now: no, because a stolen unlocked phone could then start new work.

**Evidence level:** integration-tested. **VEPMC:** 0. **Authority delta:** a phone key may sign one new kind, which holds no authority.
