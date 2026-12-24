import sys, math
sys.path.insert(0, "."); sys.path.insert(0, sys.argv[1])
from greg.cognition.genomes import active_inference as ai
from proto import weak
orig = ai._test_g
def frontier(b, j, avail, tests, L, E, lam, h, epistemic, clock):
    # epistemic value only on the last planned step (h == 1), where the horizon truncates the future
    clock.check(); cost, lik = tests[j]; rest = tuple(x for x in avail if x != j)
    g = cost/lam; eh = 0.0
    for o in range(len(lik[0])):
        z, bo = ai._update(b, lik, o)
        if bo is None: continue
        eh += z*ai._entropy(bo); g += z*ai._efe(bo, rest, tests, L, E, lam, h-1, epistemic, clock)
    w = epistemic if h == 1 else 0.0
    return g - w*(ai._entropy(b)-eh)
def run(d):
    ai._test_g = frontier
    try: return ai.solve(d, {"latency_s": 120})["output"]["expected_loss"]
    finally: ai._test_g = orig
rows = {}
for name, gen in [("v10", lambda s: ai.instance(s)[0]), ("weak", lambda s: weak(s, 0.25, 0.4, 0.2, 1.5))]:
    w=l=t=0; rf=rc=0
    for s in range(10):
        d = gen(s); opt = ai.optimal_loss(d); L = d["misdiagnosis_loss"]
        f = run(d); c = ai.bayes_lookahead2(d)["expected_loss"]
        rf += (f-opt)/L; rc += (c-opt)/L
        if f < c-1e-9*L: w+=1
        elif c < f-1e-9*L: l+=1
        else: t+=1
    print(name, f"frontier-EFE {w}-{l}-{t} vs BL2; regret frontier {rf/10:.4f} BL2 {rc/10:.4f}")
