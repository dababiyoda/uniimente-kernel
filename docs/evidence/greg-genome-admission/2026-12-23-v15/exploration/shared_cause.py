import sys, numpy as np, math
LN=math.log(100); eps=1e-12
def H(p): return -(p*np.log(p+eps)).sum(-1)
def Hb(q): return -(q*np.log(q+eps)+(1-q)*np.log(1-q+eps))
# belief W (n,M), table Pm (n? shared) (K,M)
def parts(W,P): 
    m=W@P.T; mi=np.maximum(Hb(m)-W@Hb(P).T,0); return m,mi
def post(W,P):
    up=W[:,None,:]*P[None]; dn=W[:,None,:]*(1-P[None]); u=up/np.maximum(up.sum(-1,keepdims=True),eps); d=dn/np.maximum(dn.sum(-1,keepdims=True),eps); return u,d
def greedy(W,P,L,rs): return parts(W,P)[0]
def efe(f): 
    def g(W,P,L,rs): m,mi=parts(W,P); return m*LN+mi*f(L)
    return g
def kg(W,P,L,rs):
    m,_=parts(W,P); u,d=post(W,P); mu=(u@P.T).max(-1); md=(d@P.T).max(-1); return m+(L-1)*(m*mu+(1-m)*md-m.max(1,keepdims=True))
from math import comb
def kgstar(W,P,L,rs):
    # best over n in {1,2,4,8,16} repeats of arm k : (n*m + (L-n)*E max mean)/... total value, commit afterwards
    n,M=W.shape;K=P.shape[0]; m=W@P.T; best=np.full((n,K),-1e9)
    for r in (1,2,4,8,16):
        if r>=L: break
        s=np.arange(r+1); c=np.array([comb(r,i) for i in s])[:,None,None]
        lik=c*P[None]**s[:,None,None]*(1-P[None])**(r-s)[:,None,None]   # s,K,M
        v=np.zeros((n,K))
        for i in s: v+=np.einsum('nm,km,jm->nkj',W,lik[i],P).max(-1)
        best=np.maximum(best,r*m+(L-r)*v)
    return best
def ids(W,P,L,rs):
    # deterministic-ish IDS on (regret^2/info about A*), pair mix sampled
    n,M=W.shape;K=P.shape[0]; m=W@P.T; opt=P.argmax(0); rstar=W@P.max(0); D=np.maximum(rstar[:,None]-m,1e-9)
    A=np.zeros((M,K));A[np.arange(M),opt]=1; pa=W@A; joint=np.einsum('nm,ma,km->nka',W,A,P); cond=joint/np.maximum(pa[:,None,:],eps)
    g=np.maximum(Hb(m)-(pa[:,None,:]*Hb(cond)).sum(-1),1e-12)
    q=np.linspace(0,1,21)[None,None,None]; r=(q*D[:,:,None,None]+(1-q)*D[:,None,:,None])**2/(q*g[:,:,None,None]+(1-q)*g[:,None,:,None])
    f=r.reshape(n,-1).argmin(1); i,j,qi=np.unravel_index(f,(K,K,21)); pick=np.where(rs.random(n)<qi/20,i,j); o=np.zeros((n,K));o[np.arange(n),pick]=1; return o
def ts(W,P,L,rs):
    z=(W.cumsum(1)>rs.random((len(W),1))*W.sum(1,keepdims=True)).argmax(1); return P[:,z].T
def look2(W,P,L,rs):
    m,_=parts(W,P); 
    if L<2: return m
    u,d=post(W,P); return m+m*(u@P.T).max(-1)+(1-m)*(d@P.T).max(-1)
POL={'greedy':greedy,'kg':kg,'kg*':kgstar,'ids':ids,'ts':ts,'look2':look2,'efe1':efe(lambda L:1),'efeR':efe(math.sqrt),'efe2R':efe(lambda L:2*math.sqrt(L)),'efeL':efe(lambda L:L/4)}
def inst(r):
    M=int(r.integers(6,17));K=int(r.integers(4,9));T=int(r.integers(20,61)); P=r.beta(1.2,1.2,size=(K,M))*.8+.1
    probes=int(r.integers(1,3))
    for k in range(probes): P[k]=np.where(r.random(M)<.5,.05,r.uniform(.3,.45))   # informative, poorly paid
    W=r.dirichlet(np.full(M,2.)); return P,W,T
def run(f,P,W0,T,z,u,rs):
    n=len(z);W=np.repeat(W0[None],n,0);r=np.zeros(n);ix=np.arange(n)
    for t in range(T):
        k=f(W,P,T-t,rs).argmax(1);p=P[k,z];w=u[:,t]<p;r+=p;W=W*np.where(w[:,None],P[k],1-P[k]);W/=W.sum(1,keepdims=True)
    return r/T
if __name__=="__main__":
    w0=int(sys.argv[1]);n=1500
    for s in range(w0*5,w0*5+5):
        r=np.random.default_rng([17,s]);P,W,T=inst(r);z=r.choice(len(W),n,p=W);u=r.random((n,T));rs=np.random.default_rng(3)
        o={k:run(f,P,W,T,z,u,rs) for k,f in POL.items()};b=P.max(0)[z]
        print(s,P.shape,T,{k:(round(float((b-v).mean()),4),round(float((o['efeR']-v).std()/n**.5),4)) for k,v in o.items()},flush=True)
