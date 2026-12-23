# Mind contest: the simple table ties the adaptive compiler, 2026-12-23

**Product delta: none.** This is a measurement. It shows no advantage for the Competency Compiler or for a temporary team on these tasks.

## Result (held-out seeds 7000-7024, run once, 250 tasks, 88 of them unanswerable)

| Arm | Right | False answers | Missed | Median time |
| --- | --- | --- | --- | --- |
| Fixed hybrid (a table from input names to method) | 250 | 0 | 0 | 0.284 s |
| Competency Compiler (adaptive) | 250 | 0 | 0 | 0.298 s |
| Temporary team (both answer; disagreement abstains) | 250 | 0 | 0 | 0.577 s |
| Best single specialist, assuming perfect abstention elsewhere | 113 | - | - | - |
| Strong general model | NOT_RUN | | | |

**Decision, by the rule declared before the run:** neither the compiler nor the team is kept over the fixed hybrid. The simpler arm stays the default for problems of these kinds. The team doubles the time and adds nothing.

## What was compared

- Ten families: shortest path, integer optimum, constraint feasibility, treatment effect, zero-sum game, estimation, a four-step pilot decision, incomplete inputs, numbers with no question, and a question of values. Truth comes from brute force or closed forms in the script, which share no code with GREG's solvers.
- Same inputs and 20 s per task for each arm. The order of the two arms alternates. A crash counts as a miss.
- Rule, tasks and seeds were committed at `c054a42b` before the held-out run. Development used seeds 1-3.

## What this does not show

- **Ceiling.** Every arm that ran got everything right, so the contest cannot separate them. It shows that these kinds of problem are solved, not that the arms are equal on harder ones.
- **The baseline was improved in development.** It first read a bare list of numbers as an outlier question, its only wrong answers (3 of 30). That entry was removed before the freeze. An operator with a worse table would see the compiler win; this comparison is against a good table.
- **Not fully untyped.** Questions of values arrive marked as such for both arms. Recognising one from plain words was not tested.
- **Not covered:** written mathematical proof and software construction. Both need a model arm. Calibration was not scored, because the answers carry no stated probability.
- **Strong model: not run.** No model key is authorized for unattended use. Until it runs, nothing here says that GREG's Mind beats a strong model.
- Synthetic tasks. No founder decision used them. VEPMC 0.

Reproduce: `python scripts/greg_mind_contest.py --out FILE` (about a minute on 4 cores).
