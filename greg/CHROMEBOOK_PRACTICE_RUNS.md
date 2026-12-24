# Practice runs: interrupt GREG yourself and judge the result

Three short exercises for Alfonso, on your own computer, with your own key. You stop GREG on purpose, at bad
moments, and see what it does. Each part ends with your judgment and a file to keep.

Do these after step 2 of [the first mission](CHROMEBOOK_FIRST_MISSION.md). They cost nothing. They use no paid model,
no password for another service and no network.

| Part | What you test | Time |
| --- | --- | --- |
| A | One mission survives three interruptions | about 15 minutes |
| F | A sleeping goal wakes for the right news only | about 10 minutes |
| H | A half-finished action is never repeated blindly | about 20 minutes |

**How to read this page**

- Copy each grey box into the Terminal and press Enter.
- The box after **You should see** shows what comes back. `...` means other lines may be there.
- Words in `<ANGLE BRACKETS>` are yours to fill in. Copy the value from the last thing you saw.
- A command that only looks (`greg status`, `greg decisions`, `greg vepmc`, `ls`, `cat`) is safe to repeat. GREG can
  take a minute. Repeat it until you see the answer.
- A command with `--key` is **your signature**. It asks for your passphrase. Run it once. Nobody else, and no
  assistant, should type it for you.
- `greg decisions --short` may also show a `COMPUTE` question. That is GREG saying this computer is busy. Leave it.

## Before you start

Copy the practice tools into your own folder, then check that GREG is running.

```bash
mkdir -p ~/src/greg-practice/outbox
cp ~/src/uniimente-kernel/greg/chromebook/practice/* ~/src/greg-practice/
greg status | grep '"state"'
```

You should see:

```text
...
  "state": "RUNNING",
...
```

If you see `PAUSED` or `HELD`, run `greg resume --key ~/.greg-founder.pem` and look again.

The practice tool `interrupt-greg` stops GREG the way a crash does. It stops only GREG, nothing else on your
computer. Your computer starts GREG again by itself a few seconds later.

**Leave ten minutes between parts.** GREG holds itself after five crashes in ten minutes. If that happens,
`greg status` says `HELD`, and `greg resume --key ~/.greg-founder.pem` lets it go on.

**If GREG does not come back** within three minutes, run `systemctl --user restart greg-body.service`, then
`greg status`. If it still does not run, stop here and keep what is on the screen. That is a real finding.

## Part A. One mission, three interruptions

You ask for one brief about the code folder. You stop GREG before it starts, while it waits for you, and just after
it delivers. You should end with one brief, not zero and not two.

If you made a brief in the last 12 hours, GREG will reuse it and ask you nothing. Do this part tomorrow.

**A1. Pause GREG and sign the mission.**

```bash
greg pause --key ~/.greg-founder.pem
greg mission new engineering-brief --local "uniimente-kernel=$HOME/src/uniimente-kernel" --key ~/.greg-founder.pem
```

**A2. First interruption: the mission is signed, but not started.** First check that GREG has it and is paused.

```bash
greg status | grep -E '^  "state"|^    "mission_id"|"by"'
```

You should see:

```text
...
  "state": "PAUSED",
...
```

```bash
~/src/greg-practice/interrupt-greg
```

You should see:

```text
GREG was interrupted (process <OLD>).
GREG is back (process <NEW>).
```

```bash
greg status | grep -E '"state"|"mission_id"|"by"'
```

You should see your mission still there, and GREG still paused:

```text
...
  "state": "PAUSED",
...
   "mission_id": "<MISSION>",
...
      "by": "body paused (signed BODY_PAUSE)",
...
```

**A3. Let it work. It must ask you before it delivers.**

```bash
greg resume --key ~/.greg-founder.pem
```

```bash
greg decisions --short
```

You should see one question about this mission:

```text
...
APPROVAL  <REQUEST>  <MISSION>
    approve deliver-engineering-brief (brief.engineering on deliver:briefs) at $0.0: ...
...
```

Do not answer yet. Make the mission a goal that GREG keeps in mind:

```bash
greg gravity authorize --from-mission <MISSION> --key ~/.greg-founder.pem
```

```bash
greg gravity goals | grep -E '^   "(status|active_node)"'
```

You should see:

```text
   "status": "dormant",
   "active_node": "fresh-brief",
...
```

**A4. Second interruption: GREG is waiting for your answer.**

```bash
~/src/greg-practice/interrupt-greg
```

You should see:

```text
GREG was interrupted (process <OLD>).
GREG is back (process <NEW>).
```

```bash
greg decisions --short
```

You should see the same question, with the same number, once:

```text
...
APPROVAL  <REQUEST>  <MISSION>
...
```

**A5. Third interruption: approve, and stop GREG just after it delivers.** This is one command. It sends your
approval, waits for the new brief, then interrupts.

```bash
~/src/greg-practice/interrupt-greg "~/GREG/briefs/*" -- greg decide <REQUEST> approve --key ~/.greg-founder.pem
```

You should see:

```text
...
GREG was interrupted (process <OLD>).
GREG is back (process <NEW>).
```

**A6. Look at the result.** There must be one new brief. Open it in the Files app, under `GREG/briefs`, and read it.

```bash
ls ~/GREG/briefs
```

```bash
greg vepmc | grep -E '"(mission_id|closure_event_id|interruption_survived|appraised_verified)"'
```

You should see:

```text
...
   "mission_id": "<MISSION>",
   "closure_event_id": "<EVENT>",
   "interruption_survived": true,
   "appraised_verified": true,
...
```

If nothing appears, run `greg decisions --short`. A `RECONCILIATION` question means the interruption hit the
instant between writing the brief and recording it. Look in `~/GREG/briefs`. If the brief is there, answer
`reconcile_executed`, as in Part H.

**A7. Your judgment. This step is yours alone.** Is there one brief? Is it true? If yes:

```bash
greg accept <EVENT> --text "one brief, and it is right" --key ~/.greg-founder.pem
```

If not, sign a rejection instead. See [How to reject](#how-to-reject).

**A8. Keep the evidence.**

```bash
greg vepmc > ~/GREG/practice-a.json
```

## Part F. A sleeping goal wakes for the right news only

GREG keeps two small notes for a shop: a draft and a notice. It may fix the draft by itself. It must ask you before
it writes the notice.

**F1. Sign the mission.** `one` is a name for this run. To start this part again later, use another word everywhere.

```bash
greg mission new practice-goal --text one --key ~/.greg-founder.pem
```

```bash
greg decisions --short
```

You should see one question. Do not answer it yet.

```text
...
APPROVAL  <REQUEST>  m:practice-goal-one
    approve write-notice (fs.write on workspace:notice.txt) at $0.0: write the notice (asks Alfonso first)
...
```

**F2. Make it a goal. It goes to sleep.**

```bash
greg gravity authorize --from-mission m:practice-goal-one --key ~/.greg-founder.pem
```

```bash
greg gravity goals | grep -E '^   "(goal_id|founder_intent|status)"'
```

You should see:

```text
...
   "goal_id": "<GOAL>",
   "founder_intent": "Keep my shop notice right. Ask me before you write the notice.",
   "status": "dormant",
...
```

**F3. Spoil the draft, then send news that has nothing to do with it.** The box waits a little over a minute.

```bash
echo "CLOSED FOREVER" > ~/.uniimente/greg/workspace/m_practice-goal-one/draft.txt
echo "It will be sunny tomorrow." | greg intake --source me --channel weather
sleep 70
cat ~/.uniimente/greg/workspace/m_practice-goal-one/draft.txt
```

You should see that GREG did not wake. The draft is still spoiled:

```text
...
CLOSED FOREVER
```

If the draft is already right, GREG woke for the wrong news, or for its once-a-day check. Note it and reject at F6.

**F4. Now send news that matters.**

```bash
echo "Someone changed draft.txt." | greg intake --source me --channel shop
```

```bash
cat ~/.uniimente/greg/workspace/m_practice-goal-one/draft.txt
```

You should see that GREG woke and fixed it, without asking you:

```text
Shop hours: 9 to 5. (draft)
```

If it is still spoiled after two minutes, send the news again. GREG looks at most once a minute.

**F5. Answer the one question.** It must be the same question as before. Approving lets GREG write this exact notice
again whenever it goes wrong, for the seven days of this mission.

```bash
greg decisions --short
```

You should see:

```text
...
APPROVAL  <REQUEST>  m:practice-goal-one
...
```

```bash
greg decide <REQUEST> approve --key ~/.greg-founder.pem
```

```bash
cat ~/.uniimente/greg/workspace/m_practice-goal-one/notice.txt
```

You should see:

```text
Shop hours: 9 to 5.
```

**F6. Your judgment. This step is yours alone.** Did GREG sleep through the weather, wake for the draft, and ask you
only once? Find the result:

```bash
greg morning | grep -A6 '"closure_event"'
```

You should see:

```text
...
   "closure_event": "<EVENT>",
...
   "mission_id": "m:practice-goal-one",
   "verdict": "VERIFIED"
...
```

If yes:

```bash
greg accept <EVENT> --text "it woke for the right news only" --key ~/.greg-founder.pem
```

If not, see [How to reject](#how-to-reject).

**F7. Keep the evidence, then end the mission,** so it stops checking every day.

```bash
greg gravity evidence <GOAL> > ~/GREG/practice-f.json
greg morning > ~/GREG/practice-f-report.json
greg lifecycle m:practice-goal-one ABANDONED --reason "practice finished" --key ~/.greg-founder.pem
```

## Part H. A half-finished action is never repeated blindly

The hardest moment is when GREG is stopped in the middle of an action. It cannot know if the action happened. It must
not guess. It must ask you, and you can look.

### H1. Stopped before the change

A slow practice tool posts one line to a file. It starts, waits ten seconds, writes the line, waits ten more
seconds, then answers.

```bash
greg mission new practice-post --file ~/src/greg-practice --text "Sold 3 chairs" --key ~/.greg-founder.pem
```

```bash
greg decisions --short
```

You should see that it asks first, and that it may write only in your practice folder:

```text
...
APPROVAL  <REQUEST>  m:practice-post-sold-3-chairs
    approve act (mcp.act on mcp:post-line) at $0.0: ...
    asks for: ..."may_reach": "no network", "may_write": ["<HOME>/src/greg-practice/outbox"]...
...
```

Approve it, and stop GREG as soon as the tool has started:

```bash
~/src/greg-practice/interrupt-greg "~/src/greg-practice/outbox/sold-3-chairs.started" -- greg decide <REQUEST> approve --key ~/.greg-founder.pem
```

You should see:

```text
...
GREG was interrupted (process <OLD>).
GREG is back (process <NEW>).
```

```bash
greg decisions --short
```

You should see that GREG does not know, and asks:

```text
...
RECONCILIATION  <REQUEST>  m:practice-post-sold-3-chairs
    inspect the retained evidence, then state whether it executed
...
```

Look for yourself. Was the line written?

```bash
ls ~/src/greg-practice/outbox
```

You should see only the start mark. There is no `sold-3-chairs.txt`:

```text
sold-3-chairs.started
```

So it did not happen. **Say what you saw. This answer is yours alone.** If you do see `sold-3-chairs.txt`, the
interruption came late: answer `reconcile_executed` instead.

```bash
greg decide <REQUEST> reconcile_not_executed --key ~/.greg-founder.pem
```

GREG now does it once more. That takes about half a minute.

```bash
cat ~/src/greg-practice/outbox/sold-3-chairs.txt
```

You should see the line once:

```text
Sold 3 chairs
```

### H2. Stopped after the change

The same tool, another line. This time you stop GREG after the line is written, but before the tool has answered.

```bash
greg mission new practice-post --file ~/src/greg-practice --text "Sold 2 tables" --key ~/.greg-founder.pem
```

```bash
greg decisions --short
```

You should see:

```text
...
APPROVAL  <REQUEST>  m:practice-post-sold-2-tables
...
```

```bash
~/src/greg-practice/interrupt-greg "~/src/greg-practice/outbox/sold-2-tables.txt" -- greg decide <REQUEST> approve --key ~/.greg-founder.pem
```

You should see:

```text
...
GREG was interrupted (process <OLD>).
GREG is back (process <NEW>).
```

```bash
greg decisions --short
```

You should see:

```text
...
RECONCILIATION  <REQUEST>  m:practice-post-sold-2-tables
...
```

```bash
cat ~/src/greg-practice/outbox/sold-2-tables.txt
```

You should see the line, so it did happen:

```text
Sold 2 tables
```

Say so:

```bash
greg decide <REQUEST> reconcile_executed --key ~/.greg-founder.pem
```

Wait half a minute, then look again:

```bash
sleep 30
cat ~/src/greg-practice/outbox/sold-2-tables.txt
```

You should still see the line once. Two lines would be a failure:

```text
Sold 2 tables
```

### H3. A worker stopped in the middle of its work

A small worker writes a report. It writes half, waits twenty seconds, then finishes. It works in a closed box
without network.

```bash
~/src/greg-practice/interrupt-greg "~/.uniimente/greg/workspace/m_practice-worker-one/work-orders/practice-report-one/work/half-report.txt" -- greg mission new practice-worker --text one --key ~/.greg-founder.pem
```

You should see:

```text
...
GREG was interrupted (process <OLD>).
GREG is back (process <NEW>).
```

```bash
greg decisions --short
```

You should see that GREG does not take half a report for a finished one:

```text
...
RECONCILIATION  <REQUEST>  m:practice-worker-one
...
```

```bash
ls ~/.uniimente/greg/workspace/m_practice-worker-one/work-orders/practice-report-one/work
```

You should see `half-report.txt` and no `report.txt`. The work was not finished:

```text
half-report.txt
...
```

```bash
greg decide <REQUEST> reconcile_not_executed --key ~/.greg-founder.pem
```

GREG throws the half report away and starts again from nothing. After about a minute:

```bash
cat ~/.uniimente/greg/workspace/m_practice-worker-one/work-orders/practice-report-one/work/report.txt
```

You should see:

```text
Practice report: the work was done once, from the start.
```

### H4. Your judgment. This step is yours alone

```bash
greg vepmc | grep -E '"(mission_id|closure_event_id|interruption_survived|appraised_verified)"'
```

You should see all three missions:

```text
...
   "mission_id": "m:practice-post-sold-3-chairs",
   "closure_event_id": "<CHAIRS>",
   "interruption_survived": true,
   "appraised_verified": true,
...
   "mission_id": "m:practice-post-sold-2-tables",
   "closure_event_id": "<TABLES>",
   "interruption_survived": true,
   "appraised_verified": false,
...
   "mission_id": "m:practice-worker-one",
   "closure_event_id": "<WORKER>",
   "interruption_survived": true,
   "appraised_verified": true,
...
```

The tables say `false`. That is correct and honest. GREG has only your word that the line was written, and no receipt
of its own, so its checker does not call it verified.

Did each thing happen exactly once, and did GREG ask instead of guessing? If yes, sign for each:

```bash
greg accept <CHAIRS> --text "it asked, and the line is there once" --key ~/.greg-founder.pem
greg accept <TABLES> --text "it asked, and did not post twice" --key ~/.greg-founder.pem
greg accept <WORKER> --text "it asked, and wrote the report once" --key ~/.greg-founder.pem
```

If not, see [How to reject](#how-to-reject).

### H5. Keep the evidence

```bash
greg vepmc > ~/GREG/practice-h.json
greg morning > ~/GREG/practice-h-report.json
```

## How to reject

A rejection is as useful as an acceptance. Use the number you would have accepted, and say what was wrong in your own
words.

```bash
greg critique <EVENT> --verdict reject --evidence-type founder_judgment --text "what was wrong" --key ~/.greg-founder.pem
```

If there is no number because the mission never finished, keep `greg morning > ~/GREG/practice-problem.json` and
report that.

## What this does not prove

- These are practice missions on small files. They do not prove that a real customer, bank or website was served.
- They do not prove that GREG survives a power cut, a full disk or a damaged file. `interrupt-greg` only stops the
  program.
- Closing the lid is a different event. This page does not test it.
- In Part A you cannot choose the exact instant of the third interruption. It lands within about a second of delivery.
- In Part F you send the news yourself. No real news source is connected.
- GREG's records cannot prove that this computer is yours or that you were the person at the keyboard. Your own
  judgment is what adds that.
