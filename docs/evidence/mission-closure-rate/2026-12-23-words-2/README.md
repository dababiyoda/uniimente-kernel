# Ordinary words, second set: the rule was not met

Scored once on 2026-12-23. The rule was written in [`PROTOCOL.md`](../../../../acceptance/closure_trial/PROTOCOL.md) and pushed
with the code (`7a85301d`) before the set was opened. The set's hash matches the one declared there. ("Author" and "reviewers" on this page are
AI agents started by the same session, not people.)

| 72 requests, one author who had read nothing | Understood, of 48 | Asked or no route | Misread |
| --- | --- | --- | --- |
| The line at `7342c18f`, no model | 8 | 61 | 3 |
| The line, with the free local model `qwen3.5:4b` | 8 | 61 | 3 |
| `greg/restate.py`, with the same model | **20** | 49 | 3 |

| Rule | Needed | Got | |
| --- | --- | --- | --- |
| Understands enough | 24 of 48 | 20 | **not met** |
| Better than the line with the same model | 12 more | 12 more | met |
| Rarely misreads | at most 3 of 72 | 3 | met |

All three had to hold. **This version is not good enough by its own rule**, and no later result changes that.

## Why, read afterwards

- **The checks refused right rewritings, about nine times.** "750 words ... lost half an hour", "should not have X or Y",
  "no rules about what goes first", "either one": each met a rule written for a different sentence. Those rules came from
  reviewers looking for misreadings; nothing measured what they cost on ordinary requests.
- **Right content in the wrong form, about five times**: "<= 80 hours", "spend at most", "against DIGEST".
- **The model was wrong or gave up** in the rest.
- **Misreadings.** `ask-8`: he did not say whether the phrase should be there, and GREG chose. `ask-20`: three jobs that each
  wait for the next in a circle, proposed instead of questioned. `ask-22`: a "brief thank you note" that mentions the
  storefront became an engineering brief; the line does the same.

The folders the requests pointed at were named after the arm (`new-with-model/phrasings-source`), and once the model took
those names for repositories. A later run should use a neutral folder.

## Correction, 2026-12-23: the second row had no working model

Ollama served the model with its default context of 4,096 tokens. The line's own model route sends about 6,800, so every call
failed at once and the row equals the first one. That is what anyone gets who follows the line's own `greg/README.md`, which does
not mention it, but it is not the line at its best: `OLLAMA_CONTEXT_LENGTH=16384` lets those calls run. So "12 more than the line
with the same model" was measured against a line without a working model. The rule was not met either way. The third set gives the
line that setting.

The same fault hit 10 of the 72 requests in the third row, where the new code handed on to that route: 3 of the 48 that could be
understood and 7 of the 24 that should get a question, which count as asked. Had all three been understood, 23 of 48, the rule would
still not have been met.

And 6,800 is this harness's figure. It gave the planner an empty list of capabilities; a real body gives it 182, which makes that prompt
about five times as long (111,715 characters against 23,039), more than 16,384 tokens can hold. An empty list also means that GREG
refuses most drafts from that route. The set is not rescored for this; the harness now passes the real list.
