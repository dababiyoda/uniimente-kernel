import sys,time,statistics as st
sys.path.insert(0,'.')
from greg.cognition.genomes import bandits as b, active_inference_learning as ail
B={"latency_s":5.}
which=sys.argv[1]
S={'dp':(b.dp_instance,b.dp_solve,b.dp_verify,ail.score,{'greedy':ail.baseline,'efe':b.dp_competitor,'kg':ail.knowledge_gradient,'look2':ail.bayes_lookahead2}),
'ix':(b.index_instance,b.index_solve,b.index_verify,b.replay_score,{'greedy':b.index_greedy,'kg':b.index_knowledge_gradient,'efe':b.index_scaled_information,'ucb':b.index_bayes_ucb}),
'pr':(b.probe_instance,b.probe_solve,b.probe_verify,b.replay_score,{'greedy':b.probe_greedy,'kg':b.probe_knowledge_gradient,'look2':b.probe_lookahead2,'ids':b.probe_information_directed})}[which]
Q={}
for s in range(10):
    t=time.time();d,tr=S[0](s);ti=time.time()-t;t=time.time();o=S[1](d,B);ts=time.time()-t;t=time.time();c=S[2](d,o['output'],o['certificate']);tv=time.time()-t
    r={'cand':S[3](d,tr,o['output'])['quality'],**{k:S[3](d,tr,f(d))['quality'] for k,f in S[4].items()}}
    for k,v in r.items():Q.setdefault(k,[]).append(v)
    print(s,round(ti,2),round(ts,3),round(tv,3),all(c.values()) or c,{k:round(v,5) for k,v in r.items()},flush=True)
for k,v in Q.items(): print(which,k,round(st.mean(v),6),'cand W/L',sum(x>y+1e-9 for x,y in zip(Q['cand'],v)),sum(x<y-1e-9 for x,y in zip(Q['cand'],v)))
