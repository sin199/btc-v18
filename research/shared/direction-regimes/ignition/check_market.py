"""Independent physical-path check and reconstruction of each event and control direction."""
import sys
from pathlib import Path
from datetime import datetime,timezone
from math import isclose
import numpy as np
import pandas as pd
from premium.files import check,dump
from first_move.verify_market import collect,MARKET
from .gate import ROOT,verify

BASES='long short move1 move15 reverse1 reverse15'.split()


def settlement(row,d):
    a,b=row.entry,row.end
    check(a>0 and b>0,'fixed primary and recent receipts are complete')
    gross=d*(b-a)*10000/a
    funding=d*1e6*row.amount/a
    net=gross-funding-7*(a+b)/a
    return dict(gross_bp=gross,funding_bp=funding,net_bp=net,stress_bp=net-8*(a+b)/a,positive=net>0)


def mark(row,d):
    a,b=row.entry,row.end
    endpoint=int(b>a)-int(b<a)
    first=row.first_side
    launch=first if row.pre_sec<0 and 300<=row.hit_sec<1800 and first==endpoint else 0
    return dict(right=d==endpoint,flat=endpoint==0,missing=False,priced=True,
           abstain=False,early=launch==d,same=first==d,opposite=first==-d,none=row.hit_sec<0,
           tie=row.hit_sec>=0 and first==0,no_entry=False,first_last=d==first==endpoint,
           recover=first==-d and endpoint==d,reverse=first==d and endpoint==-d),launch,endpoint


def audit(cache,out):
    verify('RESULTS','LOCK')
    p=ROOT.parent/'first_move'
    pairs=collect(cache)
    fixed=pd.read_csv(p/'locked/votes.csv.gz').set_index('t')
    exposure=pd.read_csv(p/'quality/results/exposure.csv.gz').set_index('t')
    states=pd.read_csv(ROOT/'locked/states.csv.gz').set_index('t')
    feed=pd.read_csv(ROOT/'results/events.csv.gz')
    check(feed[['t','lag']].drop_duplicates().shape[0]==len(feed)==2*len(states),'one per lag')
    check(set(feed.t)==set(states.index),'full candidate set')
    errors=0.
    funded=0
    for t,rows in feed.groupby('t'):
        vote=fixed.loc[t]
        d=vote.O
        trial=states.loc[t]
        month=datetime.fromtimestamp(t/1000,timezone.utc).strftime('%Y-%m')
        known={}
        for r in rows.itertuples():
            q=pairs.loc[(t,r.lag)]
            check([getattr(r,k) for k in MARKET]==q[MARKET].tolist(),'physical inputs')
            check((r.window,r.panel,r.model,r.direction,r.month,r.flag)==
                  (vote.window,vote.panel,'O',d,month,exposure.at[t,'flag']),'metadata')
            check(all(getattr(r,s+'_state')==trial[s+'_state'] for s in 'WAVUBH'),'states')
            expected,launch,endpoint=mark(q,d)
            funded+=int(q.settled)
            amounts=settlement(q,d)
            expected['positive']=amounts.pop('positive')
            for k,f in amounts.items():
                errors=max(errors,abs(getattr(r,k)-float(f)))
                check(isclose(getattr(r,k),f,abs_tol=1e-9,rel_tol=1e-11),'reprice '+k)
            for base in BASES:
                expected[base]=endpoint!=0 and vote[base]==endpoint
            for k,v in expected.items():
                check(getattr(r,k)==v,'single delay '+k)
            known[r.lag]=launch,endpoint,q.first_side
        (a,e,f),(b,z,h)=known[180],known[360]
        launch=a if a==b else 0
        for k,v in dict(launch=launch!=0,up_launch=launch==1,down_launch=launch==-1,
                     early_both=launch==d,wrong_launch=launch==-d,activity=f!=0 and h!=0,
                     both_first=f==h==d,both_end=e==z==d).items():
            check((rows[k]==v).all(),'joint '+k)
    info=dict(anchors=len(states),receipts=len(feed),funded=funded,control_labels=6*len(feed),max_cost_error_bp=errors)
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
