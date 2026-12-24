import numpy as np, sys, math, json
from scipy.special import digamma, betaln, betaincinv
rng0=np.random.default_rng
LN100=math.log(100)
def ent(a,b): return betaln(a,b)-(a-1)*digamma(a)-(b-1)*digamma(b)+(a+b-2)*digamma(a+b)
def ig(a,b):
    m=a/(a+b); return ent(a,b)-m*ent(a+1,b)-(1-m)*ent(a,b+1)
_G={}
def gittins(N,grid=400):
    """index[a,b,left] a,b>=1 int, a+b+left<=N : finite-horizon index by lambda grid"""
    if N in _G: return _G[N]
    lam=np.linspace(0,1,grid+1)[:,None]
    G=np.zeros((N+1,N+1,N+1),np.float32)
    # V[left][a,b,lam]; iterate left up
    A,B=np.meshgrid(np.arange(N+2),np.arange(N+2),indexing='ij'); M=np.where(A+B>0,A/np.maximum(A+B,1),0)
    V=np.zeros((N+2,N+2,grid+1),np.float32); l=np.linspace(0,1,grid+1,dtype=np.float32)
    M=M.astype(np.float32)[:,:,None]
    for left in range(1,N-1):
        W=np.zeros_like(V); 
        W[:-1,:-1]=M[:-1,:-1]-l+M[:-1,:-1]*V[1:,:-1]+(1-M[:-1,:-1])*V[:-1,1:]
        cnt=(W>0).sum(-1)      # W decreasing in lam ; index ~ crossing, interpolate
        i=np.clip(cnt,1,grid); w0=np.take_along_axis(W,(i-1)[...,None],-1)[...,0]; w1=np.take_along_axis(W,i[...,None],-1)[...,0]
        idx=(i-1+np.clip(w0/np.maximum(w0-w1,1e-9),0,1))/grid
        G[:,:,left]=idx[:N+1,:N+1]
        V=np.maximum(W,0)
    _G[N]=G; return G
def kg(a,b,L):
    m=a/(a+b); s=np.sort(m,1); top=s[:,-1:];sec=s[:,-2:-1]; oth=np.where(m>=top,sec,top)
    g=m*np.maximum((a+1)/(a+b+1),oth)+(1-m)*np.maximum(a/(a+b+1),oth)-top
    return m+(L-1)*g
P={}
P['greedy']=lambda a,b,L,t:a/(a+b)
P['kg']=lambda a,b,L,t:kg(a,b,L)
P['bucb']=lambda a,b,L,t:betaincinv(a,b,1-1/(t+2))
P['efe1']=lambda a,b,L,t:a/(a+b)*LN100+ig(a,b)
P['efeL']=lambda a,b,L,t:a/(a+b)*LN100+ig(a,b)*np.sqrt(L)
P['efelog']=lambda a,b,L,t:a/(a+b)*LN100+ig(a,b)*np.log(L+1)*1.0
P['efeLn']=lambda a,b,L,t:a/(a+b)*LN100+ig(a,b)*L/(a+b)   # remaining pulls over evidence
def gi(a,b,L,t):
    return G[a.astype(int),b.astype(int),L]
P['gittins']=gi
def run(pol,pri,T,u,th):
    n,K=th.shape; a=np.tile(pri[:,0],(n,1)).astype(float); b=np.tile(pri[:,1],(n,1)).astype(float); r=np.zeros(n); ix=np.arange(n)
    for t in range(T):
        k=pol(a,b,T-t,t).argmax(1); w=th[ix,k]>u[ix,k,(a[ix,k]+b[ix,k]-pri[k].sum()).astype(int)] if False else u[ix,k,(a[ix,k]+b[ix,k]-pri[k,0]-pri[k,1]).astype(int)]<th[ix,k]
        r+=th[ix,k]; a[ix,k]+=w; b[ix,k]+=~w
    return r
if __name__=="__main__":
    n=4000; tot={p:[] for p in P}
    for s in range(12):
        r=rng0([15,s]); K=int(r.integers(4,11)); T=int(r.integers(40,101)); pri=r.choice([1,1,2,3],size=(K,2))
        G=gittins(110)
        th=r.beta(pri[:,0],pri[:,1],size=(n,K)); u=r.random((n,K,T),dtype=np.float32)
        out={p:run(f,pri,T,u,th) for p,f in P.items()}
        ref=out['gittins']; print(s,K,T,{p:(round(float((ref-v).mean()/T),4),round(float((ref-v).std()/T/n**.5),4)) for p,v in out.items()},flush=True)
        for p,v in out.items(): tot[p].append(float((ref-v).mean()/T))
    print({p:round(float(np.mean(v)),5) for p,v in tot.items()})
