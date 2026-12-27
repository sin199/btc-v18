"""Group by calendar month, source and signed vote before looking at score ranks."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from premium.files import check,csv
from premium.grade import calendar
from ..gate import ROOT,verify

METHODS=['W','A','V']
CONTRASTS={k:(k,None) for k in METHODS}
CONTRASTS.update({'W-V':('W','V'),'A-V':('A','V'),'W-A':('W','A')})
FIELDS=['activity','launch','early_both','end3','end6','if_launch']


def twice(score,yes):
    # Pairwise Mann-Whitney numerator. Integer ties carry one half.
    negative=np.sort(score[~yes])
    positive=score[yes]
    return int((np.searchsorted(negative,positive,'left')+np.searchsorted(negative,positive,'right')).sum())


def read():
    fixed=pd.read_csv(ROOT/'locked/states.csv.gz')
    z=pd.read_csv(ROOT/'results/events.csv.gz')
    fast=z[z.lag==180][['t','month','right','activity','launch','early_both','flag']].rename(columns={'right':'end3'})
    slow=z[z.lag==360][['t','right']].rename(columns={'right':'end6'})
    a=fixed.merge(fast,on='t',validate='one_to_one').merge(slow,on='t',validate='one_to_one')
    check(a.valid.eq(1).all() and len(a)==len(fixed)==1720,'complete score history')
    return a


def blocks(a):
    groups=[]
    for (w,month,src,d),base in a.groupby(['window','month','panel','O']):
        for sample in ['all','clean']:
            s=base if sample=='all' else base[~base.flag]
            for metric in FIELDS:
                q=s[s.launch] if metric=='if_launch' else s
                y=q.early_both.values if metric=='if_launch' else q[metric].values
                pairs=int(sum(y)*sum(~y))
                results={code:twice(q[code+'_score'].values,y) for code in METHODS}
                check(all(0<=v<=2*pairs for v in results.values()),'rank arithmetic')
                groups.append(dict(window=w,month=month,source=src,side='long' if d==1 else 'short',
                           sample=sample,metric=metric,n=len(q),positive=int(sum(y)),pairs=pairs,**results))
    return pd.DataFrame(groups)


def score(part,months,draws):
    z=part.groupby('month')[['pairs',*METHODS]].sum().reindex(months,fill_value=0)
    n=z.pairs.values
    used=int((part.pairs>0).sum())
    total=int(n.sum())
    info=dict(n=int(part.n.sum()),positive=int(part.positive.sum()),cells=len(part),
              paired_cells=used,paired_n=int(part.loc[part.pairs>0,'n'].sum()),pairs=total)
    if draws is not None:
        sample_n=n[draws].sum(axis=1)
        valid=sample_n>0
    output=[]
    for name,(lhs,rhs) in CONTRASTS.items():
        points=z[lhs].values-(0 if rhs is None else z[rhs].values)
        value=points.sum()/(2*total) if total else np.nan
        low=high=np.nan
        count=0
        if draws is not None:
            count=int(valid.sum())
            if count:
                dist=points[draws].sum(1)[valid]/(2*sample_n[valid])
                low,high=np.quantile(dist,[.025,.975])
        output.append(dict(**info,score=name,value=value,valid_draws=count,low=low,high=high))
    return output


def run(out):
    verify('LOCK','RANK_SCOPE','RANK_CODE','RESULTS')
    out.mkdir()
    rng=np.random.default_rng(27122617)
    groups=blocks(read())
    result=[]
    for w in ['primary','recent']:
        months=calendar(w)
        draws=rng.integers(0,len(months),(20000,len(months)))
        for (sample,metric),g in groups[groups.window==w].groupby(['sample','metric']):
            for category in ['all','H','P','long','short']:
                sub=g if category=='all' else g[(g.source==category)|(g.side==category)]
                rows=score(sub,months,draws if category=='all' else None)
                for record in rows:
                    result.append(dict(window=w,sample=sample,metric=metric,section=category,**record))
    table=pd.DataFrame(result)
    csv(groups,out/'cells.csv.gz')
    csv(table,out/'summary.csv')
    print(table.query("sample=='all' and section=='all' and score=='W'")[[
        'window','metric','n','paired_n','pairs','value','low','high']].round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
