"""Declared before running: K arms Bernoulli, Beta(a,b) priors per arm drawn per seed, horizon T. Truth: Bayes-optimal
expected total reward by exact DP. Arms: greedy (posterior mean), BL2 (horizon-2 expected reward, truncated),
KG (knowledge gradient, Frazier/Powell finite-horizon form), EFE2 (horizon-2: risk = -reward/lam, minus parameter
information gain; lam = 1/ln 100, fixed). Seeds 0-9 only. One run."""
import math, random, functools, sys
sys.setrecursionlimit(10000)
from math import lgamma
def betaln(a,b): return lgamma(a)+lgamma(b)-lgamma(a+b)
def digamma(x):
    r=0.0
    while x<6: r-=1/x; x+=1
    f=1/(x*x); return r+math.log(x)-0.5/x-f*(1/12-f*(1/120-f/252))
LAM = 1/math.log(100)
def inst(seed):
    r = random.Random(f"bandit-long:{seed}")
    K = r.choice([2,2,3]); T = r.randint(20, 32) if K == 2 else r.randint(14, 18)
    pri = [(r.choice([1,1,2,3]), r.choice([1,1,2,3])) for _ in range(K)]
    return K, T, pri
def mean(a,b): return a/(a+b)
def h_beta(a,b):  # differential entropy of Beta(a,b)
    return betaln(a,b)-(a-1)*digamma(a)-(b-1)*digamma(b)+(a+b-2)*digamma(a+b)
def ig(a,b): m=mean(a,b); return h_beta(a,b)-(m*h_beta(a+1,b)+(1-m)*h_beta(a,b+1))
def run(K,T,pri,policy):
    @functools.lru_cache(None)
    def V(state,t):
        if t==T: return 0.0
        a = policy(state, T-t)
        x,y = state[a]; m = mean(x,y)
        up = list(state); up[a]=(x+1,y); dn=list(state); dn[a]=(x,y+1)
        return m*(1+V(tuple(up),t+1)) + (1-m)*V(tuple(dn),t+1)
    return V(tuple(pri),0)
def opt(K,T,pri):
    @functools.lru_cache(None)
    def V(state,t):
        if t==T: return 0.0
        best=-1
        for a,(x,y) in enumerate(state):
            m=mean(x,y); up=list(state); up[a]=(x+1,y); dn=list(state); dn[a]=(x,y+1)
            best=max(best, m*(1+V(tuple(up),t+1))+(1-m)*V(tuple(dn),t+1))
        return best
    return V(tuple(pri),0)
def greedy(s,rem): return max(range(len(s)), key=lambda a:(mean(*s[a]),-a))
def look(s,h,epi):
    # value (to maximise) of best action sequence over h steps: reward/lam + epi*IG
    if h==0: return 0.0
    best=-1e18
    for a,(x,y) in enumerate(s):
        m=mean(x,y); up=list(s); up[a]=(x+1,y); dn=list(s); dn[a]=(x,y+1)
        v = m/LAM + epi*ig(x,y) + m*look(tuple(up),h-1,epi)+(1-m)*look(tuple(dn),h-1,epi)
        best=max(best,v)
    return best
def lookpol(epi):
    def p(s,rem):
        h=min(2,rem); vals=[]
        for a,(x,y) in enumerate(s):
            m=mean(x,y); up=list(s); up[a]=(x+1,y); dn=list(s); dn[a]=(x,y+1)
            vals.append(m/LAM+epi*ig(x,y)+m*look(tuple(up),h-1,epi)+(1-m)*look(tuple(dn),h-1,epi))
        return max(range(len(s)), key=lambda a:(vals[a],-a))
    return p
def kg(s,rem):
    best_now=max(mean(*q) for q in s); vals=[]
    for a,(x,y) in enumerate(s):
        m=mean(x,y); others=max([mean(*s[b]) for b in range(len(s)) if b!=a] or [0])
        gain = m*max(mean(x+1,y),others)+(1-m)*max(mean(x,y+1),others)-best_now
        vals.append(m+(rem-1)*gain)
    return max(range(len(s)), key=lambda a:(vals[a],-a))
arms={"greedy":greedy,"BL2":lookpol(0.0),"KG":kg,"EFE2":lookpol(1.0)}
tot={k:0 for k in arms}; wl={k:[0,0,0] for k in arms}
for seed in range(10):
    K,T,pri=inst(seed); o=opt(K,T,pri); v={k:run(K,T,pri,p) for k,p in arms.items()}
    for k in arms: tot[k]+=(o-v[k])/T
    for k in arms:
        if k=="EFE2": continue
        d=v["EFE2"]-v[k]; wl[k][0 if d>1e-9 else 1 if d<-1e-9 else 2]+=1
    print(seed,K,T,{k:round((o-v[k])/T,4) for k in arms})
print("mean regret/T",{k:round(t/10,4) for k,t in tot.items()}); print("EFE2 W-L-T vs",{k:v for k,v in wl.items() if k!="EFE2"})
