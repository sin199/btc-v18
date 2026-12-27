"""Compare all opposite-label pairs directly from fixed clocks, independently of score ranks."""
from collections import defaultdict
from itertools import product
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from premium.files import check,dump
from first_move.verify_counts import compare
from ..gate import ROOT,verify

DIR=ROOT/'ranking/results'


def labels():
    first=ROOT.parent/'first_move'
    states=pd.read_csv(first/'results/ledger.csv.gz').query("model=='O'").set_index(['t','lag'])
    flags=pd.read_csv(first/'quality/results/exposure.csv.gz').set_index('t').flag
    grouped=defaultdict(list)
    for row in pd.read_csv(ROOT/'locked/states.csv.gz').itertuples():
        a,b=[states.loc[(row.t,s)] for s in [180,360]]
        event=bool(a.first_side and a.first_side==b.first_side and
                   all(r.pre_sec<0 and 300<=r.hit_sec<1800 and (r.end-r.entry)*r.first_side>0 for r in (a,b)))
        outcomes=dict(activity=bool(a.first_side and b.first_side),launch=event,
                      early_both=event and a.first_side==row.O,end3=a.right,end6=b.right,
                      if_launch=(row.O==a.first_side if event else None))
        key=row.window,a.month,row.panel,('long' if row.O>0 else 'short')
        grouped[key].append((row,flags[row.t],outcomes))
    items=[]
    for (w,m,h,d),all_rows in grouped.items():
        for section in ['clean','all']:
            data=[r for r in all_rows if section=='all' or not r[1]]
            for metric in all_rows[0][2]:
                yes=[row for row,_,y in data if y[metric]]
                no=[row for row,_,y in data if y[metric] is not None and not y[metric]]
                pts=dict.fromkeys('WAV',0)
                for a,b in product(yes,no):
                    for code in pts:
                        u=getattr(a,code+'_score')
                        v=getattr(b,code+'_score')
                        pts[code]+=(u>=v)+(u>v)
                items.append(dict(window=w,month=m,source=h,side=d,sample=section,metric=metric,
                             n=len(yes)+len(no),positive=len(yes),pairs=len(yes)*len(no),**pts))
    return items


def audit(out):
    verify('RANK_RESULTS','LOCK')
    data=labels()
    cell_count=compare(pd.read_csv(DIR/'cells.csv.gz'),data,['window','month','source','side','sample','metric'])
    summary=[]
    rng=np.random.default_rng(27122617)
    for w in ['primary','recent']:
        n=30 if w=='primary' else 6
        indexed=sorted({r['month'] for r in data if r['window']==w})
        check(n==len(indexed),'months')
        weights=np.stack([np.bincount(rng.choice(n,n),minlength=n) for _ in range(20000)])
        for scope in ['all','clean']:
            for metric in sorted({r['metric'] for r in data}):
                z=[r for r in data if r['metric']==metric and r['sample']==scope and r['window']==w]
                for label in ['H','P','long','short','all']:
                    b=[r for r in z if label=='all' or label in (r['source'],r['side'])]
                    rows=np.zeros((n,4),dtype='int64')
                    for r in b:
                        rows[indexed.index(r['month'])]+=[2*r['pairs'],r['W'],r['A'],r['V']]
                    x=rows.sum(axis=0)
                    totals=weights@rows if label=='all' else np.zeros((0,4),dtype=int)
                    good=totals[totals[:,0]!=0]
                    for name in ('W','A','V','W-A','W-V','A-V'):
                        col=' WAV'.index(name[0])
                        other=' WAV'.index(name[-1]) if len(name)>1 else 0
                        delta=lambda q:q[...,col]-(q[...,other] if other else 0)
                        val=delta(x)/x[0] if x[0] else np.nan
                        low=high=np.nan
                        if len(good):
                            low,high=pd.Series(delta(good)/good[:,0]).quantile([.025,.975])
                        summary.append(dict(window=w,sample=scope,metric=metric,section=label,score=name,
                              n=sum(r['n'] for r in b),positive=sum(r['positive'] for r in b),
                              cells=len(b),paired_cells=sum(r['pairs']>0 for r in b),
                              paired_n=sum(r['n'] for r in b if r['pairs']),pairs=x[0]//2,value=val,
                              valid_draws=len(good),low=low,high=high))
    num=compare(pd.read_csv(DIR/'summary.csv'),summary,['window','sample','metric','section','score'])
    info=dict(cells=cell_count,summary=num,distributions=sum(r['valid_draws']>0 for r in summary),
              paired_instances=sum(r['pairs'] for r in data))
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(Path(sys.argv[1]))
