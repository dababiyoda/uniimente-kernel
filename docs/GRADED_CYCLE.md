# The graded practice cycle

One command reads new business signals, writes a short brief on each, and puts the briefs on the Grading Desk for you
to grade. Your grades can lead to a **suggested** better way to write briefs. Nothing changes unless you say so.

It is practice. It runs on a throwaway body with its own throwaway key. It cannot publish, spend or contact anyone.

## Run it

You need the three organ checkouts (RailScout, WealthMachineIntelligence, DALEOBANKS) and a folder of signals. Each
signal is a folder with a `manifest.json` and its source files, like RailScout's `examples/project-source-packet`.

```
python -m greg.cycle run --home ~/practice/body \
  --railscout PATH --wmi PATH --daleobanks PATH --daleobanks-python PATH/.venv/bin/python \
  --signals tests/fixtures/graded_cycle_signals --console 8766
```

`--home` must be a new, empty folder the first time. Use the same folder afterwards to continue. The signals above are
invented test text; every brief made from them says `SYNTHETIC TEST SIGNAL`.

DALEOBANKS checks every brief. Its checks do two different jobs here:

- **These block a brief:** a figure that is not in the source, text that looks like prompt injection, or too much
  length. The command prints the reason. Running it again gives the same answer; correct the signal or use a new
  `--home`.
- **These are only shown:** its word rules for public posts (for example "fraud", "something", or a missing call to
  action). The command prints them under the signal, the desk shows them under the brief, and the brief still goes to
  the desk. They still count in full
  before anything is published, which this command never does.

## Grade

1. Open the private link the command prints. It works once, on this computer.
2. Choose **Grading Desk** at the bottom of the page (or add `grading` to the end of the address, after the last `/`).
3. For each brief choose **Approve**, **Approve with edits** (say what to change) or **Reject** (say what is wrong), and
   confirm. *How to grade, and what the words mean* at the top explains the words in a brief.
4. The page says what you signed. Reload it: the grade is then listed under *Grades on the record*. A signed grade stays
   on the record. If you approved something by mistake, open *Changed your mind? Reject it* under it: your approval
   stays on the record and the reject counts once it is recorded. A reject cannot be turned back into an approval.

New signals usually get two briefs with the same facts, laid out differently. The desk does not say which layout is
which. A separate critic has already guessed your grade; its guess is not shown on the desk.

To stop everything, press Ctrl-C, use STOP in the console, or create a file named `STOP` in the `--home` folder. An
organ step that is already running may finish, and a later run starts no organ at all; no new step starts and nothing more reaches the desk.

If the computer or the command dies halfway, run the same command again. Finished work is kept. A step whose result
nobody knows, or whose time ran out, is never marked as done: it is signed again as a new try that names the one before,
at most three tries in all. A decision memo of an unfinished try is renamed to `...unfinished-try-...` and not used.
A crash during the very first setup can leave a hidden folder named `.HOME-setup-...` beside `--home`. Nothing uses it.

A signed grade is valid for 24 hours. If the desk's program was not running in that time, the desk says that your grade
was not recorded, and you sign it again.

## Read the result

After each grade the command says what your grades show, always with the counts. For example:

- *Too early* or *Waiting for your grades*: keep grading. The first 4 signals only choose which layout to test.
- *No proposal*: the later signals do not support a change yet.
- *Null result*: the other layout is not shown to be better. That is a normal, useful answer.
- *PROPOSAL ONLY*: on at least 5 later signals the other layout was rejected less often, and won so often that a coin
  toss would do as well at most once in 20 tries. It is a suggestion, not proof: because the counts are looked at after
  every signal, two equal layouts still gave a false suggestion 3 to 4 times in 100 when this was simulated.

- *SUGGESTION TO GO BACK*: the layout you changed to was rejected more often than the one before it, on at least 5
  later signals. This needs much less evidence than a new layout does, and it is often just chance; the printed line
  says how often a coin toss would do as well.

**To accept a proposal**, add `--form NAME` (the command prints it) to your next run. That puts the name inside the
mission that gets signed. **To refuse**, do nothing. After a change the old layout is tested against the new one, and the
command suggests going back if the new one is rejected more often. That easier rule undoes a new layout once; a layout you
already left must pass the full test again. `--form` with the old name also goes back at any time.
`--form` works only on a signal that has no brief yet. If there was none, the command says that nothing changed.

## What it will not do

- Start when `LIVE` is on or any platform credential is set.
- Use a signal marked private, because its text could not be removed afterwards.
- Count invented signals together with real ones, or count practice grades towards autonomy on your real body.
- Sign anything on your real body. If `--home` is a real body it only prints the mission for you to read and sign.
