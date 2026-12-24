# The soup on GREG's path: what it does and what it does not show (2026-12-24)

`develop_symbiosoup` puts SymbioSoup's self-modifying tapes (CuBFF's `bff_noheads`) on GREG's one cognition path. Given
input and output tapes, a population of 512 programs rewrites itself until one turns every example input into its
output; GREG then runs that program on the queries and checks it again with a separate interpreter. The founder must
attach it before a mission can use it.

48 generated problems (seeds 500 to 547), one run each, on development data. This was not pre-registered and admits
nothing. Raw rows: `results.json`. Reproduce: `python scripts/symbiosoup_path_eval.py OUT.json`.

| Arm | Correct | Abstained | Wrong | Median generations | Mean CPU s |
|---|---|---|---|---|---|
| Soup: tapes meet and rewrite each other | 47 | 1 | 0 | 7 | 2.78 |
| Soup started from 9 programs it evolved earlier | 47 | 1 | 0 | 6 | 1.94 |
| Same, with ordinary crossover instead of meeting | 46 | 2 | 0 | 11 | 2.10 |
| Fresh random programs, no inheritance | 32 | 16 | 0 | 10 | 4.99 |
| Direct per-cell fit, no evolution | **48** | 0 | 0 | 0 | 0.00 |

**What it shows.** Inherited, evolving programs solve problems that random programs often do not (47 against 32).

**What it does not show.**
- That meeting matters: 47 against 46 for crossover is a tie. The soup's distinctive mechanism has no measured advantage.
- That this is the best way to solve these problems: a direct method solves all 48 in almost no time.
- A mind, understanding, or an alien intelligence. It is a real mechanism now reachable from GREG, not that result.

Next test that could change this: problems the direct fit cannot express, where one program must build on another.
