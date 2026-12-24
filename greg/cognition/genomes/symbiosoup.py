"""Layer 4 intelligence: a self-modifying program soup that learns a rule from examples (``develop_symbiosoup``).

The founder asked for "primitives that form a unique alien intelligence" (#350) and said "build the metaphors.
Mechanistically and literally in reality" (docs/intent/sources/EGREGORE-2026-09-25-source.md). The SymbioSoup lab
(``developmental/symbiosoup``, #353/#389) had the primitive and a test that kept it out of GREG. This is its path in.

Nobody writes the answer. A population of random 64-byte tapes in the CuBFF ``bff_noheads`` language lives in a soup:

* **Meet.** Tapes pair at random, are joined into one 128-byte tape and run. Either half can overwrite the other, so a
  tape can copy itself, take in part of its partner, or be destroyed (Agueera y Arcas et al. 2024, arXiv:2406.19108).
* **Mutate.** Each byte may change.
* **Feed.** A tape that turns the example inputs into outputs nearer the example outputs leaves more descendants.

It stops when one tape reproduces every example. That tape, the organism, is the answer, together with what it
predicts for the inputs it never saw. ``tape_culture`` puts earlier organisms into the starting soup, so what one
problem produced is raw material for the next.

Containment is by construction, not by distance: a tape can change only its own 128 bytes in memory. It has no file,
network, process, money or authority primitive, and the genome is read-only like every other. It is registered and
withheld until the founder attaches it.

What it is not: evidence of a mind or of consciousness, or proof that meeting beats ordinary evolution. ``ablation`` runs
the same population with crossover instead of meeting; the comparison and a direct per-cell solver that wins outright on
this task family are reported in docs/evidence/greg-symbiosoup-path/2026-12-24/README.md.
"""
from __future__ import annotations

import time

from .contract import Executable, GenomeError, IntelligenceGenome, answer, bounded_int

TAPE, PAIR, STEPS = 64, 128, 256
POPULATION, GENERATIONS, MUTATION = 512, 150, 1 / 64
MAX_CELLS, MAX_ROWS, MAX_CULTURE = 8, 16, 128
_KEYS = {"tape_examples", "tape_queries", "tape_culture"}


# ------------------------------------------------------------------ request
def _row(row, n, name):
    if not isinstance(row, list) or not 1 <= len(row) <= MAX_CELLS or n is not None and len(row) != n:
        raise GenomeError(f"{name}: a list of 1-{MAX_CELLS} bytes, the same length throughout")
    return [bounded_int(v, high=255, name=name) for v in row]


def _tape(text):
    try:
        tape = bytes.fromhex(text)
    except (TypeError, ValueError):
        tape = b""
    if len(tape) != TAPE:
        raise GenomeError(f"a tape is {TAPE} bytes in hex")
    return tape


def _parse(data):
    if not isinstance(data, dict) or not {"tape_examples", "tape_queries"} <= set(data) <= _KEYS:
        raise GenomeError("tape_examples and tape_queries required; tape_culture optional")
    examples, queries, culture = data["tape_examples"], data["tape_queries"], data.get("tape_culture", [])
    if not isinstance(examples, list) or not 2 <= len(examples) <= MAX_ROWS:
        raise GenomeError(f"tape_examples: 2-{MAX_ROWS} examples")
    if not isinstance(queries, list) or not 1 <= len(queries) <= MAX_ROWS:
        raise GenomeError(f"tape_queries: 1-{MAX_ROWS} inputs")
    if not isinstance(culture, list) or len(culture) > MAX_CULTURE:
        raise GenomeError(f"tape_culture: at most {MAX_CULTURE} tapes")
    if not all(isinstance(e, dict) and set(e) == {"in", "out"} for e in examples):
        raise GenomeError("an example is {in, out}")
    x = [_row(examples[0]["in"], None, "in")]
    n = len(x[0])
    x += [_row(e["in"], n, "in") for e in examples[1:]]
    return (x, [_row(e["out"], n, "out") for e in examples], [_row(q, n, "query") for q in queries],
            [_tape(t) for t in culture])


# ------------------------------------------------------------------ the soup
def _outputs(population, inputs):
    """Every tape on every input: (tapes, inputs, cells). The input sits in the last cells of the joined tape."""
    import numpy as np
    from developmental.symbiosoup.vector import run
    x = np.array(inputs, np.uint8)
    m, n = x.shape
    tapes = np.zeros((len(population) * m, PAIR), np.uint8)
    tapes[:, :TAPE] = np.repeat(population, m, 0)
    tapes[:, PAIR - n:] = np.tile(x, (len(population), 1))
    return run(tapes, STEPS)[:, PAIR - n:].reshape(len(population), m, n)


def _hunger(population, inputs, outputs):
    """Distance from the example outputs on the byte circle, capped per cell. 0 means every example is reproduced."""
    import numpy as np
    d = np.abs(_outputs(population, inputs).astype(int) - np.array(outputs, int)[None])
    return np.minimum(np.minimum(d, 256 - d), 16).sum((1, 2))


def _primordial(rng, shape):
    """Random bytes, half of them drawn from the language's own instructions."""
    import numpy as np
    from developmental.symbiosoup.vector import OPS
    ops = np.frombuffer(OPS + b"\0", np.uint8)
    return np.where(rng.random(shape) < 0.5, ops[rng.integers(0, len(ops), shape)],
                    rng.integers(0, 256, shape)).astype(np.uint8)


def _meet(rng, tapes):
    from developmental.symbiosoup.vector import run
    return run(tapes[rng.permutation(len(tapes))].reshape(-1, PAIR).copy(), STEPS).reshape(-1, TAPE)


def _crossover(rng, tapes):
    import numpy as np
    a, b = np.sort(rng.integers(0, TAPE + 1, (2, len(tapes))), 0)
    cells = np.arange(TAPE)
    return np.where((cells >= a[:, None]) & (cells < b[:, None]), tapes[rng.permutation(len(tapes))], tapes)


def evolve(inputs, outputs, culture=(), *, variation=_meet, seed=0, deadline=None):
    """(organism or None, generations run, why it stopped). ``variation=None`` is fresh random tapes every time."""
    import numpy as np
    rng = np.random.default_rng([0x5350, seed])
    soup = _primordial(rng, (POPULATION, TAPE))
    for i, tape in enumerate(culture):
        soup[i] = np.frombuffer(tape, np.uint8)
    hunger = _hunger(soup, inputs, outputs)
    for generation in range(GENERATIONS):
        if hunger.min() == 0:
            return soup[hunger.argmin()].tobytes(), generation, "found"
        if deadline is not None and time.monotonic() > deadline:
            return None, generation, "latency budget"
        if variation is None:
            soup = _primordial(rng, soup.shape)
            hunger = _hunger(soup, inputs, outputs)
            continue
        a, b = rng.integers(POPULATION, size=(2, POPULATION))
        young = variation(rng, soup[np.where(hunger[a] <= hunger[b], a, b)])
        young = np.where(rng.random(young.shape) < MUTATION, _primordial(rng, young.shape), young).astype(np.uint8)
        fed = _hunger(young, inputs, outputs)
        best, worst = hunger.argmin(), fed.argmax()
        young[worst], fed[worst] = soup[best], hunger[best]
        soup, hunger = young, fed
    return (soup[hunger.argmin()].tobytes(), GENERATIONS, "found") if hunger.min() == 0 else (
        None, GENERATIONS, "generation limit")


def _result(tape, queries):
    import numpy as np
    return {"organism": tape.hex(),
            "predictions": _outputs(np.frombuffer(tape, np.uint8)[None], queries)[0].tolist()}


def solve(data, budget):
    x, y, queries, culture = _parse(data)
    deadline = time.monotonic() + max(0.05, float((budget or {}).get("latency_s", 8.0)))
    tape, generations, why = evolve(x, y, culture, deadline=deadline)
    if tape is None:
        return answer(None, {"generations": generations, "stopped": why}, status="UNKNOWN",
                      missing=[f"no tape in the soup reproduced every example ({why})"])
    return answer(_result(tape, queries), {"generations": generations, "population": POPULATION, "steps": STEPS,
                                           "culture": len(culture)})


# ------------------------------------------------------------------ independent check: the slow reference interpreter
def _reference(tape, row):
    from developmental.symbiosoup import spec
    joined = bytearray(tape) + bytearray(PAIR - TAPE - len(row)) + bytearray(row)
    spec.evaluate(joined, STEPS)
    return list(joined[PAIR - len(row):])


def verify(data, output, certificate):
    x, y, queries, _ = _parse(data)
    names = ("organism_is_a_tape", "every_example_reproduced", "predictions_recomputed")
    try:
        tape = _tape(output["organism"])
        predictions = output["predictions"]
    except (GenomeError, KeyError, TypeError):
        return dict.fromkeys(names, False)
    return dict(zip(names, (set(output) == {"organism", "predictions"},
                            all(_reference(tape, a) == b for a, b in zip(x, y)),
                            predictions == [_reference(tape, q) for q in queries])))


# ------------------------------------------------------------------ arms, world and score
def random_baseline(data):
    """The same number of tapes, drawn fresh at random each time: no descent, no meeting."""
    x, y, queries, culture = _parse(data)
    tape = evolve(x, y, culture, variation=None)[0]
    return None if tape is None else _result(tape, queries)


def ablation(data):
    """The same soup with ordinary crossover in place of meeting."""
    x, y, queries, culture = _parse(data)
    tape = evolve(x, y, culture, variation=_crossover)[0]
    return None if tape is None else _result(tape, queries)


def direct_competitor(data):
    """A person's answer to this task family: each output cell is one input cell plus a constant. Not a program."""
    x, y, queries, _ = _parse(data)
    n, rule = len(x[0]), []
    for c in range(n):
        fits = [(j, (y[0][c] - x[0][j]) % 256) for j in [c, *(k for k in range(n) if k != c)]
                if len({(b[c] - a[j]) % 256 for a, b in zip(x, y)}) == 1]
        if not fits:
            return None
        rule.append(fits[0])
    return {"organism": "", "predictions": [[(q[j] + k) % 256 for j, k in rule] for q in queries]}


def instance(seed):
    """A hidden rule over 2-4 cells (copy a cell, shift a cell, or both), 4 examples and 8 unseen inputs."""
    import numpy as np
    r = np.random.default_rng([0x5359, seed])
    n = int(r.integers(2, 5))
    source, shift = list(range(n)), [0] * n
    while source == list(range(n)) and not any(shift):
        source = [int(r.integers(n)) if r.random() < 0.35 else c for c in range(n)]
        shift = [int(r.integers(-3, 4)) if r.random() < 0.5 else 0 for _ in range(n)]
    rows = r.integers(136, 216, (12, n)).tolist()
    apply = [[row[s] + k for s, k in zip(source, shift)] for row in rows]
    return ({"tape_examples": [{"in": a, "out": b} for a, b in zip(rows[:4], apply[:4])], "tape_queries": rows[4:]},
            {"outputs": apply[4:], "source": source, "shift": shift})


def score(data, truth, output):
    if output is None:
        return {"quality": 0.0, "category": "abstain"}
    try:
        right = [a == b for a, b in zip(output["predictions"], truth["outputs"], strict=True)]
    except (KeyError, TypeError, ValueError):
        return {"quality": 0.0, "category": "wrong"}
    return {"quality": sum(right) / len(right), "category": "correct" if all(right) else "wrong"}


def subregion(data):
    return f"{len(data['tape_queries'][0])}_cells"


INTELLIGENCES = [
    Executable(
        genome=IntelligenceGenome(
            intelligence_id="developmental.symbiosoup", version="1.0.0", family="develop_symbiosoup", layer=4,
            operation="symbiosoup_learn", epistemic_class="prediction",
            subgeometry="an unknown rule from a few input/output examples over 1-8 byte cells",
            source_provenance="Agueera y Arcas et al. 2024, Computational Life (arXiv:2406.19108); CuBFF bff_noheads "
                              "(Apache-2.0, Google LLC, f212e849) as reimplemented in developmental/symbiosoup (#389); "
                              "tournament selection on examples is added here",
            buildability="BUILDABLE_NOW",
            native_representation="64-byte self-modifying tapes; code and data are the same bytes",
            required_inputs=("tape_examples", "tape_queries"),
            output_contract={"organism": "hex tape", "predictions": "[query][cell]"},
            algorithm_or_runtime="random tapes meet in pairs and rewrite each other, mutate, and leave descendants by "
                                 "how nearly they reproduce the examples; stops at the first exact tape",
            parameters={"population": POPULATION, "generations": GENERATIONS, "mutation": MUTATION, "steps": STEPS},
            memory_model="stateless; tape_culture carries earlier organisms in, chosen by the caller",
            learning_rule="selection over self-modifying programs within one call",
            composition_inputs=("tape_culture",), composition_outputs=("organism", "predictions"),
            evidence_type="heuristic_trace",
            verification_method="the slow reference interpreter re-runs the organism on every example and every query",
            confidence_semantics="reproducing the examples is checked; being right on unseen inputs is not promised",
            resource_profile="numpy only; one CPU; under 100 MB; no compiler",
            latency_profile="under a second to about eight seconds",
            known_strengths=("no hypothesis about the rule is written in advance",
                             "the answer is a runnable program, reusable as culture for later problems",
                             "abstains instead of returning a tape that misses an example"),
            known_failure_modes=(
                "a tape can fit every example and be wrong on an unseen input",
                "input bytes that are also instructions can be executed",
                "rules needing long loops or many cells are usually not found in the budget",
                "meeting has not been shown to beat ordinary crossover",
                "measured only on a simulated task family"),
            counterindications=("a rule whose form is already known: fit it directly", "numeric regression"),
            abstention_conditions=("no tape reproduces every example within the generation or latency budget",),
            benchmark_suite="simulated copy-and-shift rules over 2-4 byte cells, 4 examples and 8 unseen inputs; seeds "
                            "0-9 dev; 500-547 reported",
            baseline="the same number of fresh random tapes",
            competitor="direct per-cell fit (one source cell plus a constant), which knows the form of the rule",
            lineage=("docs/intent/sources/EGREGORE-2026-09-25-source.md", "#350", "#353", "#389",
                     "docs/intent/INTENT-CONFLICT-2026-12-24-literal-or-effect.md")),
        solve=solve, verify=verify, instance=instance, score=score, baseline=random_baseline,
        competitor=direct_competitor, subregion=subregion,
        notes={"admission": "not submitted; the direct competitor is expected to win this task family"}),
]
