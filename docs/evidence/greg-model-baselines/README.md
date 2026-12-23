# Model-gated evaluations (acceptance B.G1 and B.G7)

Status 2026-12-23: **pre-registered and frozen, NOT RUN.** No model was reachable where they were built, so there is
no result here, and neither gap is closed.

| Evaluation | Question | Pre-registration | Still needed |
|---|---|---|---|
| B.G1 cross-geometry v0.4 | Do `always_llm` or `tool_llm` match `routed_greg` on the formal, scheduling and estimation strata? | [2026-12-23-crossgeo-v0.4](2026-12-23-crossgeo-v0.4/PREREGISTRATION.md) | a run with the pinned local model |
| B.G7 geometry requests v1 | Can a model name a plain request's geometry with structure GREG can check? | [2026-12-23-geometry-requests-v1](2026-12-23-geometry-requests-v1/PREREGISTRATION.md) | an independent labeller, then the same run |

Code: `cortex/evaluation/model_baselines/`. Tests: `tests/unit/test_model_baselines.py`.

To run on GitHub (manual only; uses Actions minutes, no key and no paid model): Actions, "Model baselines", Run workflow, choose the
evaluation and the partition. Run `dev` first. Commit the uploaded `heldout-result.json` in the evaluation's folder,
whatever it says; from then on the runner refuses a second look.

To run on a machine with the pinned model in Ollama (`OLLAMA_CONTEXT_LENGTH=8192 ollama serve`):

```
export LLM_MODEL=qwen2.5:7b LLM_TIMEOUT_SECONDS=300 LLM_MAX_TOKENS=1024
python -m cortex.evaluation.model_baselines.crossgeo_v04 run --partition heldout --out heldout-result.json
python -m cortex.evaluation.model_baselines.geometry_requests run --partition heldout --out heldout-result.json
```

Labelling for B.G7: `cortex/evaluation/model_baselines/LABELLING-GUIDE.md`.
