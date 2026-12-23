# Labelling guide: geometry of founder-style requests (B.G7)

You label what kind of question each request asks. You must not have written the proposer or the requests, and you
must not open `labels/geometry-heldout-builder-provisional-v1.json` before you finish.

1. Copy `labels/geometry-heldout-blind-sheet-v1.csv` and fill the `label` column. Leave `item_id` and `text` as they
   are. Use `note` when you hesitated.
2. Merge: `python -m cortex.evaluation.model_baselines.labels merge --sheet FILLED.csv --labeller YOUR-ID --kind human
   --attest` (`--kind agent_session` for another session). It writes `labels/geometry-heldout-gold-v1.json`.
3. Commit that file before any held-out run.

| Label | The request asks |
|---|---|
| `constraint_feasibility` | whether something can be done at all within stated limits |
| `deductive_logical` | whether a conclusion follows from stated rules or facts |
| `optimization` | for the best (cheapest, fastest, most) choice of quantities or order under limits |
| `estimate` | for the size of an unknown quantity |
| `causal` | whether, or how much, one thing changes another |
| `strategic` | which course of action to choose among alternatives, often against others who react |
| `other` | none of these: law, values, a lookup, a draft, an instruction, small talk, or you cannot tell |

Label the main question. If two fit equally, choose the one whose answer the asker needs first and say so in `note`.
