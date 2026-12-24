import sys; sys.path.insert(0,sys.argv[2]); import numpy as np, math
from independent_arms import *
NG=70; G=gittins(NG)
def gint(a,b,h):
    h=int(max(1,round(h))); lim=NG-h-2
    s=np.minimum(1,(lim-1)/(a+b)); a=np.maximum(a*s,1);b=np.maximum(b*s,1)
    i=a.astype(int);j=b.astype(int);x=a-i;y=b-j;g=G[:,:,h]
    return (1-x)*(1-y)*g[i,j]+x*(1-y)*g[i+1,j]+(1-x)*y*g[i,j+1]+x*y*g[i+1,j+1]
def thompson(rs): return lambda a,b,L,t,e: rs.beta(a,b)
P={'greedy':lambda a,b,L,t,e:a/(a+b),
 'kg':lambda a,b,L,t,e:kg(a,b,min(L,e)),
 'bucb':lambda a,b,L,t,e:betaincinv(a,b,1-1/(min(t,e)+2)),
 'bucb.8':lambda a,b,L,t,e:betaincinv(a,b,.8),
 'thompson':thompson(rng0(5)),
 'efe1':lambda a,b,L,t,e:a/(a+b)*LN100+ig(a,b),
 'efeR':lambda a,b,L,t,e:a/(a+b)*LN100+ig(a,b)*np.sqrt(min(L,e)),
 'git':lambda a,b,L,t,e:gint(a,b,min(L,e)),
 'git.5':lambda a,b,L,t,e:gint(a,b,min(L,e/2))}
def run(pol,pri,T,rho,u,TH):
    n,K,_=TH.shape; a0=pri[:,0][None].astype(float);b0=pri[:,1][None].astype(float); a=np.repeat(a0,n,0);b=np.repeat(b0,n,0);r=np.zeros(n);ix=np.arange(n); e=1/rho
    for t in range(T):
        k=pol(a,b,T-t,t,e).argmax(1); p=TH[ix,k,t]; w=u[ix,t]<p; r+=p; a[ix,k]+=w;b[ix,k]+=~w
        a=(1-rho)*a+rho*a0; b=(1-rho)*b+rho*b0
    return r
n=3000; tot={p:[] for p in P}; w0=int(sys.argv[1])
for s in range(w0*4,w0*4+4):
    r=rng0([16,s]);K=int(r.integers(3,9));T=int(r.integers(60,151));rho=float(r.choice([.02,.04,.08]));pri=r.choice([1,1,2,3],size=(K,2))
    TH=np.empty((n,K,T)); cur=r.beta(pri[:,0],pri[:,1],size=(n,K))
    for t in range(T):
        TH[:,:,t]=cur; sw=r.random((n,K))<rho; cur=np.where(sw,r.beta(pri[:,0],pri[:,1],size=(n,K)),cur)
    u=r.random((n,T)); out={p:run(f,pri,T,rho,u,TH)/T for p,f in P.items()}
    ref=out['efeR']; print(s,K,T,rho,{p:(round(float((v-ref).mean()),4),round(float((v-ref).std()/n**.5),4)) for p,v in out.items()},flush=True)
