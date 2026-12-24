# Memory of the trial-planning methods (measured 2026-12-24)

**Finding:** memory limits none of the four methods. The most any answer used was 24 MB, and the most any check used was
36 MB, on the largest problems accepted. A GREG solver may use 2 GB.

**Why this exists:** the founder's directive of 2026-12-15 asks for memory use beside quality and time. Admission runs v13,
v15 and v16 did not record it. This was measured afterwards and is not an input to any verdict.

## Peak memory of one call, in MB

"Development" is the median and maximum over seeds 0-9. "Largest" is the biggest problem the method accepts.

| Method | Development | Largest | Its check, largest | Greedy, largest | Its competitor, largest |
|---|---|---|---|---|---|
| `bandit_exact_dp` 1.1.0, 2 options and 38 trials | 1.7 / 3.6 | **23.8** | 35.6 | 9.3 | 10.1 |
| the same, 3 options and 17 trials | as above | 10.6 | 13.8 | 0.9 | 0.9 |
| `meta_active_inference_learning` 1.1.0, 2 options and 38 trials | 0.5 / 1.4 | 10.1 | 15.7 | 9.3 | 10.1 |
| the same, 3 options and 17 trials | as above | 0.7 | 1.4 | 0.9 | 0.9 |
| `bandit_gittins_next` 1.0.0, 64 options and 200 trials left | 0.5 / 0.9 | 11.0 | 0.9 | 0.02 | 12.6 |
| `meta_active_inference_probe` 1.0.0, 12 options, 32 causes, 1000 trials left | 0.4 / 0.4 | 0.03 | 0.02 | 0.02 | 1.2 |

- **The exact planner is the heaviest.** On its largest problem it uses 2.4 times its competitor's memory, because it
  records a choice for every possible state. The learning planner records only the states its plan can reach.
- The two next-trial methods replay 200 recorded campaigns in development, but answer one question in "largest". That is
  why a check can use more in development (up to 12.6 MB) than on the largest single question.

## How it was measured

`measure.py` runs each call in its own process, so no cache carries over, and records the peak of what Python and NumPy
allocated. The interpreter itself is not counted. All figures are in `memory.json`.

## Limits

- Synthetic problems. The largest ones have one set of priors each, not a sample.
- Measured by the author of the methods. Nobody else has reproduced it.
