# GREG Mind coverage, Wave 4 delta of 2026-12-25

Successor to [`MIND-COVERAGE-2026-12-23-GRAVITY.md`](MIND-COVERAGE-2026-12-23-GRAVITY.md), which is unchanged (along with the 2026-10-21, 2026-12-18, and 2026-12-23 records). Built deterministically by `scripts/greg_mind_wave4_trace.py` from [the Wave 4 exercise trace](../evidence/greg-mind-exercise/2026-12-25-wave4/README.md). Machine-readable: [`MIND-COVERAGE-2026-12-25-WAVE4.json`](MIND-COVERAGE-2026-12-25-WAVE4.json).

EXERCISED means used inside a durable GREG mission on a temporary `Body` with a retained receipt. It says nothing about real-world benefit. Signed with a test key (`test_key`, not Alfonso); no founder use, `VEPMC == 0`, `authority_created == False`.

## Layer 1 & Layer 2 Delta

| Layer | Before (2026-12-23-GRAVITY) | After (2026-12-25-WAVE4) |
|---|---|---|
| Layer 1 | `EXERCISED: 0` | `EXERCISED: 19` (`ADMITTED: 2`, `BENCHMARKED: 2`) |
| Layer 2 | `EXERCISED: 0` | `EXERCISED: 7` (`ADMITTED: 1`) |

## Moved to EXERCISED (26)

| Item | Requirement | Step | Method |
|---|---|---|---|
| `L1.anomaly_response` | anomaly response | l1-breaker | `cognition.basal_breaker` |
| `L1.bounded_memory` | bounded memory | l1-breaker | `cognition.basal_breaker` |
| `L1.deterministic_reflexes` | deterministic reflexes | l1-micro | `cognition.micro` |
| `L1.eval.bandits` | evaluate lightweight bandits | l1-bandit | `cognition.basal_bandit` |
| `L1.eval.bayesian_filters` | evaluate simple Bayesian filters | l1-bayes-filter | `cognition.basal_bayes_filter` |
| `L1.eval.finite_state_control` | evaluate finite-state control | l1-breaker | `cognition.basal_breaker` |
| `L1.eval.kalman` | evaluate Kalman-family estimators | l1-kalman | `cognition.basal_kalman` |
| `L1.eval.pid` | evaluate PID | l1-pid | `cognition.basal_pid` |
| `L1.eval.small_local_learners` | evaluate small local learners | l1-nlms | `cognition.basal_nlms` |
| `L1.feedback_control` | feedback control | l1-pid | `cognition.basal_pid` |
| `L1.homeostatic_controllers` | homeostatic controllers | l1-pid | `cognition.basal_pid` |
| `L1.hysteresis` | hysteresis | l1-hysteresis | `cognition.basal_hysteresis` |
| `L1.local_error_correction` | local error correction | l1-hamming | `cognition.basal_hamming_correct` |
| `L1.local_sensing` | local sensing | l1-cusum | `cognition.basal_cusum_detect` |
| `L1.rate_control` | rate control | l1-token-bucket | `cognition.basal_token_bucket` |
| `L1.resource_regulation` | resource regulation | l1-bandit | `cognition.basal_bandit` |
| `L1.simple_adaptive_filters` | simple adaptive filters | l1-kalman | `cognition.basal_kalman` |
| `L1.state_machine` | state-machine intelligence | l1-breaker | `cognition.basal_breaker` |
| `L1.threshold_control` | threshold control | l1-hysteresis | `cognition.basal_hysteresis` |
| `L2.ant_stigmergy` | Ant / stigmergic intelligence (route search, exploration, workflow routing, path discovery) | l2-aco | `cognition.collective_aco` |
| `L2.ecological` | Ecological intelligence (diversity, niches, succession, extinction, rare-niche preservation) | l2-ecology | `cognition.collective_ecology_dynamics` |
| `L2.flock` | Flock / local-coordination intelligence | l2-flock | `cognition.collective_flock` |
| `L2.hive_quorum` | Hive / quorum intelligence (alternatives, evidence accumulation, recruitment, cross-inhibition, threshold) | l2-quorum | `cognition.collective_quorum` |
| `L2.immune` | Immune intelligence (recognition, tolerance, decoupling, quarantine, challenge, incident memory, recoupling) | l2-immune | `cognition.collective_immune` |
| `L2.market` | Market / resource-allocation intelligence | l2-market | `cognition.collective_market` |
| `L2.slime_mold` | Slime-mold / adaptive-network intelligence | l2-physarum | `cognition.collective_physarum` |

## Unmoved Layer 1 & Layer 2 (5)

| Item | Requirement | Why |
|---|---|---|
| `L1.associative_microcircuits` | associative microcircuits | BENCHMARKED only; Hopfield microcircuit not attached in this trace |
| `L1.eval.associative_networks` | evaluate associative networks | BENCHMARKED only; Hopfield microcircuit not attached in this trace |
| `L1.eval.exponential_smoothing` | evaluate exponential smoothing | ADMITTED; forecast_quantile was not executed in this L1 trace |
| `L1.rule_based_classification` | rule-based classification | ADMITTED; pattern/robust_pattern families were not executed in this L1 trace |
| `L2.human_collective` | Human collective intelligence (typed human sources, no majority vote) | ADMITTED; requires real typed human sources, not synthetic test votes |

## Still INTEGRATED (6)

| Item | Requirement | Why |
|---|---|---|
| `L3.semantic` | Semantic intelligence (LLM interpretation, hypotheses, translation, synthesis, ontology, qualitative) | needs a live language model; none is configured in this VM, and choosing or paying for one is the founder's |
| `L3.human_adjudication` | Human/expert adjudication: THIS REQUIRES QUALIFIED HUMAN JUDGMENT | only a test founder key ran in this trace; only a qualified person can adjudicate |
| `L4.organ_formation` | tissue/organ formation | only sandboxed CANARY synthesis is tested in unified-v1; no multi-stage persistent organ was formed and founder-attached |
| `L5.antifragility` | Section 21: resilience and evidence-gated antifragility | needs a real failure, a signed lesson and later improvement of the same capability; a staged failure would not be genuine |
| `L5.new_intelligence` | Section 24: generate new intelligence when necessary | scientific organs #19-#28 and alien substrates #29-#33 were authored by engineers, not invented autonomously inside a mission |
| `L5.interp.deterrence` | Section 2: lawful deterrence only | no real misconduct is in front of GREG; a staged case would not be a genuine use |
