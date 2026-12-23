# Pre-registration: geometry from plain-language requests (B.G7)

**Status.** Written and frozen on 2026-12-23, before anything was scored on the held-out requests. No model has run
and no independent labels exist, so the evaluator refuses the held-out partition today.
Freeze: `cortex/evaluation/model_baselines/freeze-geometry-requests-v1.json`, which binds this file.

**Claim under test.** A local model can name the geometry of a founder-style request and supply structure that GREG's
own parsers accept, often enough to be useful, rarely wrongly, and better than fixed word templates.

## What is fixed before the run

| Item | Value |
|---|---|
| Development | 28 requests, labelled by the builder |
| Held-out | 72 requests; the builder wrote them as 16 per stratum (formal, estimation, causal, strategic) plus 8 of none |
| Gold | an independent labeller's file only (`labels.py merge`); the builder's labels are single-labeller, provisional and never gold |
| Agreement | Cohen's kappa between the labeller and the builder at least 0.60, and at least 10 gold items per stratum |
| Model | `qwen2.5:7b`, manifest `845dbda0ea48...`, one call per request |
| Acceptance | a class counts only if the proposal's structure passes the organ parsers, its support is quoted from the request, and `derive_geometry` derives that same class from the structure |
| Baseline | `template_router`: the existing schedule grammar, then ordered word templates |

## Reading

**PASS** needs all of these on the held-out requests, against the independent labels:

- accepted and correct: at least 0.80 of the geometry requests, and at least 0.60 in every stratum;
- accepted but wrong: at most 0.10 of all requests, those labelled `other` included;
- more correct than the template router: one-sided exact sign test on discordant requests, p below 0.05.

Otherwise **FAIL**. One unanswered request, or no pinned model, gives **NOT_RUN**. Low agreement is a refusal, not a
pass: the classes or the guide need work, in a new version. One pass, no exclusions, one look.

## Development baseline

[`dev-baseline.json`](dev-baseline.json), against the builder's labels. The grammar alone, which is the only route
from free text to a class that the cortex has today, accepts 0 of 24. The word templates get 24 of 24 **because they
were written against those same requests**; the number shows only that they run, not how good they are.

## How the held-out set stays unseen

The freeze binds the requests, the builder's labels, the router, the proposer, the validation and the rule. The
runner checks, in order, the freeze, a previous look, and independent labels before anything answers a held-out
request, and the baseline is computed only inside that one run. So no code can be tuned after a score without
breaking the freeze. This does not stop someone importing the functions privately; it makes a later change visible.

## Disclosures

- One session wrote the requests, the builder labels, the templates and the proposer prompt. The held-out requests
  were written before the templates and the prompt. They are invented, not real founder messages.
- The builder's labels are in the repository; a labeller attests to not having opened them. The attestation is not
  authentication.
- `derive_geometry` never accepts a semantic class proposal by itself: with structure, the structure decides; without
  it, the proposal is rejected. The proposer therefore has to supply structure. Whether that structure models the
  request correctly is not scored here, only its class and that it parses.
