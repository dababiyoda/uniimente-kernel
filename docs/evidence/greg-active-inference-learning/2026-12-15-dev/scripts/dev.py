import sys, time, json; sys.path.insert(0, ".")
from greg.cognition.genomes import active_inference_learning as g
ex = g.INTELLIGENCES[0]; ex.genome.validate()
arms = {"candidate": None, "baseline": g.baseline, "knowledge_gradient": g.knowledge_gradient, "bayes_lookahead2": g.bayes_lookahead2}
reg = {k: [] for k in arms}; rows = []; sizes = []; lat = []
for s in range(10):
    d, truth = g.instance(s)
    t0 = time.perf_counter(); res = g.solve(d, {"latency_s": 30}); lat.append(time.perf_counter()-t0)
    out = res["output"]; chk = g.verify(d, out, res["certificate"]); assert all(chk.values()), (s, chk)
    sizes.append(len(json.dumps(out)))
    q = {"candidate": g.score(d, truth, out)}
    for k, f in arms.items():
        if f: q[k] = g.score(d, truth, f(d))
    for k in arms:
        assert q[k]["category"] == "correct", (s, k, q[k]); reg[k].append(-q[k]["quality"])
    rows.append((s, g.subregion(d), d["horizon"], {k: round(-q[k]["quality"], 5) for k in arms}))
for r in rows: print(r)
mean = {k: round(sum(v)/10, 5) for k, v in reg.items()}; print("mean regret/T", mean)
for k in ("baseline", "knowledge_gradient", "bayes_lookahead2"):
    w = sum(1 for a, b in zip(reg["candidate"], reg[k]) if a < b - 1e-9); l = sum(1 for a, b in zip(reg["candidate"], reg[k]) if b < a - 1e-9)
    print(f"candidate vs {k}: {w}-{l}-{10-w-l}")
print("max output bytes", max(sizes), "max solve s", round(max(lat), 3))
