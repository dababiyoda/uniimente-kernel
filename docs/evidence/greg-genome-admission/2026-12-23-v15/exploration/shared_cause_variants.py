import sys; sys.path.insert(0,sys.argv[2])
from shared_cause import *
def gopt(W,P):
    n,M=W.shape;K=P.shape[0];m=W@P.T;A=np.zeros((M,K));A[np.arange(M),P.argmax(0)]=1;pa=W@A
    c=np.einsum('nm,ma,km->nka',W,A,P)/np.maximum(pa[:,None,:],eps); return m,np.maximum(Hb(m)-(pa[:,None,:]*Hb(c)).sum(-1),0)
def ego(f):
    def h(W,P,L,rs): m,g=gopt(W,P); return m*LN+g*f(L)
    return h
def dids(W,P,L,rs):
    m,g=gopt(W,P); D=np.maximum((W@P.max(0))[:,None]-m,1e-9); return -D*D/np.maximum(g,1e-12)
POL={'greedy':greedy,'kg':kg,'ids':ids,'dids':dids,'look2':look2}
for nme,f in {'1R':lambda L:L**.5,'2R':lambda L:2*L**.5,'L/8':lambda L:L/8,'L/4':lambda L:L/4,'L/2':lambda L:L/2,'L':lambda L:L}.items():
    POL['S'+nme]=efe(f);POL['O'+nme]=ego(f)
w=int(sys.argv[1]);n=1200
for s in range(100+w*10,110+w*10):
    r=np.random.default_rng([17,s]);P,W,T=inst(r);z=r.choice(len(W),n,p=W);u=r.random((n,T));b=P.max(0)[z]
    print({k:float((b-run(f,P,W,T,z,u,np.random.default_rng(3))).mean()) for k,f in POL.items()},flush=True)
