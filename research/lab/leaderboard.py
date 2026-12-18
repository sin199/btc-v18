"""Compare only identical datasets/cohorts/rules; failed/insufficient runs remain visible."""
import numpy as np
from core import *
from registry import open_registration
def load_result(path):
    r=read(path);need(digest(canonical({k:v for k,v in r.items() if k!='result_id'}))==r['result_id'],'result hash')
    return r
def group(r):
    s=r['spec'];return digest(canonical(dict(dataset=r['dataset_id'],mode=s['mode'],start=s['start'],end=s['end'],venues=sorted(s['venues']),policy=r['policy'])))
def eligible(r):
    if r['spec']['mode']!='prospective':return 'HISTORICAL_ONLY'
    for v in r['venues'].values():
        q=v['quality'];m=v['metrics']
        if q['complete_days']<25 or q['bar_coverage']<.999 or q['coverage']<.98 or q['censored'] or m['alerts']<150 or m['events']<100:return 'INSUFFICIENT'
    return 'ELIGIBLE_RESEARCH'
def paired(a,b,block=7):
    need(group(a)==group(b),'incomparable cohort')
    out={}
    for k in a['spec']['venues']:
        x=a['venues'][k]['days'];y=b['venues'][k]['days'];n=len(x)
        need([r['day'] for r in x]==[r['day'] for r in y],'day mismatch')
        rng=np.random.default_rng(181702);ix=((rng.integers(0,n,(10000,(n+block-1)//block))[:,:,None]+np.arange(block))%n).reshape(10000,-1)[:,:n]
        def stats(d):
            z=np.array([[r[q] for q in ('alerts','events','hits','net_sum')] for r in d]);v=z[ix].sum(1)
            with np.errstate(divide='ignore',invalid='ignore'):return 2*v[:,2]/(v[:,0]+v[:,1]),v[:,3]/v[:,0]
        ax,ay=stats(x);bx,by=stats(y)
        def ci(q):
            q=q[np.isfinite(q)];return dict(valid=len(q),ci=np.quantile(q,[.00625,.99375]).tolist() if len(q)>=9900 else None)
        out[k]=dict(f1=ci(ax-bx),net_bp=ci(ay-by))
    return out
def board(results):
    by={}
    seen=set()
    for r in results:
        need(r['registration_id'] not in seen,'one result per registration per board');seen.add(r['registration_id'])
        vals=list(r['venues'].values());f=[x['metrics']['f1'] for x in vals];n=[x['metrics']['net_bp'] for x in vals];status=eligible(r)
        z=dict(experiment=r['spec']['experiment_id'],participant=r['spec']['participant'],model=r['spec']['model_id'],status=status,result_id=r['result_id'],
               f1_macro=sum(f)/len(f) if all(x is not None for x in f) else None,net_macro=sum(n)/len(n) if all(x is not None for x in n) else None,
               venues={k:dict(metrics=v['metrics'],quality=v['quality']) for k,v in r['venues'].items()})
        by.setdefault(group(r),[]).append(z)
    for rows in by.values():
        rows.sort(key=lambda x:(x['status'] not in ('ELIGIBLE_RESEARCH','HISTORICAL_ONLY'),-(x['f1_macro'] if x['f1_macro'] is not None else -1),x['experiment']))
        # Only sufficiently sampled prospective models receive a rank.
        rank=0
        for r in rows:
            if r['status']=='ELIGIBLE_RESEARCH':rank+=1;r['rank']=rank
            else:r['rank']=None
    return by
