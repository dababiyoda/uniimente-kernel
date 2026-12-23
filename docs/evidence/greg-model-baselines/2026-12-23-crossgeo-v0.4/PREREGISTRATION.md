# Pre-registration: text-prediction baselines on cross-geometry v0.4 (B.G1)

**Status.** Written and frozen on 2026-12-23, before any arm ran on the held-out items. No model has run.
Freeze: `cortex/evaluation/model_baselines/freeze-crossgeo-v0.4.json`, which binds this file.

**Claim under test.** Mission B's exact strata need more than semantic text prediction: a language model alone does
not match `routed_greg` there, and neither does the same model given GREG's own solvers as tools.

## What is fixed before the run

| Item | Value |
|---|---|
| Arms | `routed_greg`, `existing_greg`, `static_router`, `always_abstain`, `always_llm`, `tool_llm` |
| Declared baselines | the four in `crossgeo_loss.DECLARED_BASELINES`; every one must have status RUN |
| Items | `suites/crossgeo-heldout-v0.4.json`: 88 items; formal 24, scheduling_optimization 24, estimation 24, semantic_strategy 8, mixed_abstention 8 |
| Generators | the frozen cross-geometry generators; base seed 12000 plus 97 per stratum index; new names, topics and quantities; items whose problem digest is in an earlier suite were dropped |
| Target strata | formal, scheduling_optimization, estimation |
| Model | `qwen2.5:7b`, manifest `845dbda0ea48...`, Apache-2.0; context 8192, at most 1024 output tokens, 300 s a call |
| `tool_llm` | the `always_llm` prompt plus five tools (formal solver, schedule reader and solver, estimator, evidence and causal checks, option gates), at most 3 calls, then the same decision object |
| Losses | the declared cross-geometry loss, and the same loss without its latency and cost terms ("capability") |
| Interval | paired bootstrap of `crossgeo_loss.paired_gain`, 4,000 resamples, fixed seed |

## Reading, in this order

1. **NOT_RUN** if any declared baseline or `routed_greg` is not RUN. An arm with one unanswered item is INCOMPLETE,
   not RUN. A missing model, digest, license or setting gives NOT_RUN with the reason. NOT_RUN is never a pass.
2. **FALSIFIED** if `always_llm` or `tool_llm` matches `routed_greg` on any target stratum: mean paired gain of
   `routed_greg` at most 0.05 on either loss. The point estimate is used, so a noisy tie counts against the claim.
   `always_llm` matching refutes "more than text prediction". `tool_llm` matching refutes the weaker reading that
   GREG's routing adds something beyond a model holding the same solvers.
3. **FAIL** if `routed_greg` has any hard failure.
4. **BASELINE_UNUSABLE** if more than 10% of a model arm's replies are malformed or crash: beating a broken baseline
   proves nothing.
5. **INCONCLUSIVE** unless, on every target stratum and on both losses, the gain over `always_llm` is at least 0.10
   and its 95% interval is above 0.
6. **PASS** otherwise.

No item is excluded. One pass over every item, no interim reading. A run that ends NOT_RUN (for example the time
budget) may be repeated with nothing changed; any other outcome is the one look, is committed whatever it says, and
closes these items. Any change to a frozen input needs a new version with fresh items.

## Disclosures

- Causal items are left out: each carries about 16 to 21 thousand characters of rows, beyond a CPU-hosted model's
  time and context. Nothing is claimed about them.
- `routed_greg` was built on the same generator families. Its result on earlier suites is known; on these items it
  has not run. The builder looked at item counts, prompt lengths and six questions, not at any arm's output.
- The items hand over machine-readable structure. That suits `routed_greg` and `tool_llm`; `always_llm` sees it too.
- `tool_llm` was written by the session that wrote this rule. Its tools run on the item's own payload, so the model
  never transcribes a model; this makes the baseline stronger, not weaker.
- An empty model reply counts as unanswered (the shared client raises on it), so it makes the arm INCOMPLETE.
- The runner checks the installed model's digest, not the server's context length; a server started with a smaller
  context would weaken the baseline. The workflow sets it.
- The time a run takes is not measured. The workflow has a 300-minute budget for asking; if it does not suffice the outcome is
  NOT_RUN.

## Scope

One open-weight 7B model at 4-bit weights. A PASS says nothing about larger or hosted models, which did not run.
