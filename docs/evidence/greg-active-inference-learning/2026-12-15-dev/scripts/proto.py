import random, sys, time
sys.path.insert(0, ".")
from greg.cognition.genomes import active_inference as ai

def weak(seed, lo, hi, cmin, cmax):
    r = random.Random(f"genome:{ai.FAMILY}:weak:{seed}")
    n, m = r.randint(4, 8), r.randint(6, 7)
    w = [r.gammavariate(0.7, 1.0) + 1e-3 for _ in range(n)]; s = sum(w)
    prior = [x/s for x in w]; prior[-1] = 1.0 - sum(prior[:-1])
    tests = []
    for j in range(m):
        probe = set(r.sample(range(n), r.randint(1, max(1, n//2))))
        cost, fp, fn = r.uniform(cmin, cmax), r.uniform(lo, hi), r.uniform(lo, hi)
        lik = [[fn, 1-fn] if h in probe else [1-fp, fp] for h in range(n)]
        lik = [[round(p, 12) for p in row] for row in lik]
        lik = [row[:-1] + [1.0 - sum(row[:-1])] for row in lik]
        tests.append({"name": f"probe-{j}", "cost": round(cost, 6), "likelihood": lik})
    L = round(r.uniform(60, 200), 6); E = round(r.uniform(0.25, 0.6)*L, 6)
    return {"fault_prior": prior, "fault_tests": tests, "misdiagnosis_loss": L, "escalation_cost": E}

for cfg in [(0.25,0.4,0.2,1.5),(0.3,0.42,0.2,1.5),(0.2,0.35,0.5,3)]:
    wins=loss=tie=0; rc=ra=rb=0
    for seed in range(10):
        d = weak(seed,*cfg); opt = ai.optimal_loss(d); L=d["misdiagnosis_loss"]
        a = ai.solve(d, {"latency_s": 60})["output"]["expected_loss"]
        c = ai.bayes_lookahead2(d)["expected_loss"]; b = ai.baseline(d)["expected_loss"]
        ra+=(a-opt)/L; rc+=(c-opt)/L; rb+=(b-opt)/L
        if a < c - 1e-9*L: wins+=1
        elif c < a - 1e-9*L: loss+=1
        else: tie+=1
    print(cfg, f"AI {wins}-{loss}-{tie} vs BL2; mean regret AI {ra/10:.4f} BL2 {rc/10:.4f} base {rb/10:.4f}")
