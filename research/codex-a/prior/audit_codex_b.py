"""Read-only review of sin199/btc-v18 PR #1 at 82c54b8. Run from research/codex-b.
Python 3.12 + ../requirements.txt. Output to a new local directory. No live calls.
Usage: python /path/to/audit_codex_b.py /path/to/new-audit
"""
import os, sys
from pathlib import Path
for name in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[name]='1'
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path.cwd()))
import run
import numpy as np
import pandas as pd
import evaluate as ev
import features as feat
from sklearn.metrics import average_precision_score
out=Path(sys.argv[1])
out.mkdir(parents=True,exist_ok=False)
alerts=pd.read_csv('results/alerts.csv')
events=pd.read_csv('results/events.csv')
summary=pd.read_csv('results/summary.csv')
rank=pd.read_csv('results/ranking.csv')
primary=summary[summary.side=='all']
assert len(primary)==62 and (primary.net_bp<0).all() and (primary.nonoverlap_net_bp<0).all()
overlap=[]; periods=[]; ablation=[]; shared=[]; misses=[]
for venue in ['bn','okx']:
    print(venue,flush=True)
    bars=feat.load(venue)
    # Check raw prices, 5-minute delayed cash flows and net cost for every row.
    ac=alerts.query("venue==@venue")
    i=ac.i.to_numpy(int); s=ac.side.to_numpy(int)
    entry=bars[i+2,1]; end=bars[i+12,4]
    np.testing.assert_allclose(entry,ac.entry)
    np.testing.assert_allclose(end,ac.exit)
    value=(s*(end-entry)*10000-2*(entry+end)-5*(entry+end+s*0.0002*(entry-end)))/entry
    np.testing.assert_allclose(value,ac.net_bp,rtol=1e-8,atol=1e-8)
    # Compare matched event IDs, not the number of alerts on coincident bars.
    p=ac[ac.method=='R15_Price']
    b=ac[(ac.method=='flow_event')&(ac.scope=='micro')]
    e=events[(events.venue==venue)&(events.method=='R15_Price')]
    f=events[(events.venue==venue)&(events.scope=='micro')&(events.method=='flow_event')]
    assert set(zip(e.i,e.side))==set(zip(f.i,f.side))
    for row in e.itertuples():
        erow=f[f.i==row.i].iloc[0]
        if erow.hit or row.hit:
            dt=pd.to_datetime(bars[row.i,0]+300000,unit='ms',utc=True).tz_convert('Asia/Shanghai')
            misses.append(dict(venue=venue,end_bjt=str(dt)[:16],side=int(row.side),
                      price_lead_min=row.lead_min,flow_event_lead_min=erow.lead_min))
    for side in (0,-1,1):
        old=p if not side else p[p.side==side]; new=b if not side else b[b.side==side]
        P=set(old.event_i.dropna()); B=set(new.event_i.dropna())
        overlap.append(dict(venue=venue,side=side,events=len(e) if not side else (e.side==side).sum(),
               price_alerts=len(old),flow_event_alerts=len(new),price_hits=len(P),flow_event_hits=len(B),
               both=len(B&P),extra=len(B-P),lost=len(P-B),price_correct=old.correct.sum(),
               flow_event_correct=new.correct.sum(),price_net_bp=old.net_bp.mean(),flow_event_net_bp=new.net_bp.mean()))
        for fold,x in new.groupby('fold'):
            periods.append(dict(venue=venue,side=side,fold=fold,alerts=len(x),correct=x.correct.sum(),
                  delayed_correct=x.delayed_correct.sum(),hits=x.hit.sum(),gross_bp=x.gross_bp.mean(),net_bp=x.net_bp.mean()))
    gross,target,all_events=ev.targets(bars)
    x,trend,vol,flow_mask=feat.matrices(venue,bars)
    valid=np.isfinite(x['price']).all(1)&flow_mask
    # Fix the event targets, model, training rows, calibration rows, decision times and trigger rules.
    # Change only the feature block. These are retrospective diagnostics.
    run.EVENT_METHODS['flow_only_event']='flow'
    methods=['price_event','flow_only_event','flow_event']
    tables={'decisions':[],'ranking':[],'folds':[]}
    run.walk(venue,'micro',range(275,365,30),valid,methods,x,gross,target,trend,vol,tables)
    decisions=pd.concat(tables['decisions'])
    ranks=pd.DataFrame(tables['ranking'])
    frozen=rank.query('venue==@venue and scope=="micro" and method=="flow_event"').sort_values(['side','fold'])
    np.testing.assert_allclose(ranks.query('method=="flow_event"').sort_values(['side','fold']).ap,frozen.ap,rtol=1e-8)
    for method in methods:
        rows=decisions[decisions.method==method]
        a=ev.ledger(venue,bars,rows[rows.side!=0].sort_values('i'))
        paired=ev.match(pd.concat([ev.events_in_range(all_events,day,day+30) for day in [275,305,335]]),a,bars)
        if method=='flow_event':
            assert list(zip(a.i,a.side,a.hit))==list(zip(b.i,b.side,b.hit))
        for side,label in [(-1,'short'),(1,'long')]:
            aa=a[a.side==side]
            rr=ranks[(ranks.method==method)&(ranks.side==label)].sort_values('fold')
            ap=rr.ap.to_list()
            ablation.append(dict(venue=venue,side=side,method=method,ap_first=ap[0],ap_second=ap[1],
                ap_third=ap[2],mean_ap=np.mean(ap),base=rr.prevalence.mean(),alerts=len(aa),
                hits=aa.hit.sum(),events=(paired.side==side).sum(),correct=aa.correct.sum(),
                delayed_correct=aa.delayed_correct.sum(),net_bp=aa.net_bp.mean()))
    # Isolate the price-only directional training target vs the exact same price features predicting events.
    base=rank.query('venue==@venue and scope=="micro" and method=="price_tree" and side=="short"')
    print('Directional baseline AP',base.ap.mean(),flush=True)
for n,values in [('overlap',overlap),('periods',periods),('ablation',ablation),('event_ids',misses)]:
    df=pd.DataFrame(values)
    df.to_csv(out/(n+'.csv'),index=False)
    if n=='ablation':print(df[df.side==-1].round(5).to_string(index=False))
print('PASS',len(alerts),'cash-flow checks, both frozen flow_event traces exactly matched')
