"""Track direction of first symmetric excursion and retain non-events in the denominator."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..files import HERE,check,csv,require_files
from ..grade import PRIMARY, SIDES

STATES=['unknown','none','tie','same','opposite']


def path_grade(g):
    x=g.sort_values(['t','lag']).reset_index(drop=True).copy()
    valid=(x.entry>0)&(x.direction!=0)
    hit=x.hit_sec>=0
    check((x.hit_sec<1800).all() and x.first_side.isin([-1,0,1]).all(),'outside observation')
    aligned=x.first_side*x.direction
    x['state']=np.select([~valid,~hit,aligned==0,aligned>0],STATES[:4],default='opposite')
    x['first_ok']=x.state.eq('same')
    x['first_bad']=x.state.eq('opposite')
    decided=x.first_ok|x.first_bad
    x['resolved']=decided
    x['waiting_ok']=x.first_ok&(x.pre_sec<0)&(x.hit_sec>=300)
    signed=x.direction*(x.end-x.entry)
    terminal=valid&(x.end>0)
    x['endpoint_ok']=terminal&(signed>0)
    x['endpoint_bad']=terminal&(signed<0)
    x['lost_direction']=x.first_ok&x.endpoint_bad
    x['recovered']=x.first_bad&x.endpoint_ok
    x['endpoint_flat']=terminal&(signed==0)
    x['endpoint_na']=~terminal
    x['first_and_last']=x.first_ok&x.endpoint_ok
    x['strict']=x.waiting_ok&x.endpoint_ok
    x['touched_before']=x.pre_sec>=0
    check(not (x.first_ok&x.first_bad).any(),'state')
    return x


def paired(z):
    check((z.lag.isin(PRIMARY)).all() and not z.duplicated(['t','lag']).any(),'pair clock')
    a=z[z.lag==180].set_index('t')
    b=z[z.lag==360].set_index('t')
    check(a.index.equals(b.index) and a.direction.equals(b.direction),'unstable list')
    return pd.DataFrame(dict(t=a.index,direction=a.direction.to_numpy(),fast=a.state.to_numpy(),
                             slow=b.state.to_numpy(),both_first=(a.first_ok&b.first_ok).to_numpy(),
                             both_resolved=(a.resolved&b.resolved).to_numpy(),
                             one_flip=(a.resolved&b.resolved&(a.first_ok!=b.first_ok)).to_numpy(),
                             both_late_enough=(a.waiting_ok&b.waiting_ok).to_numpy(),
                             both_terminals=(a.endpoint_ok&b.endpoint_ok).to_numpy()))


def stats(x):
    n=len(x)
    out={k:int(x.state.eq(k).sum()) for k in STATES}
    check(sum(out.values())==n,'exclusive classes')
    for col in ['resolved','waiting_ok','first_and_last','strict','lost_direction','recovered',
                'endpoint_ok','endpoint_bad','endpoint_flat','endpoint_na','touched_before']:
        out[col]=int(x[col].sum())
    out['n']=n
    for k,num,den in [('of_all','same','n'),('of_resolved','same','resolved'),
                      ('waiting_of_all','waiting_ok','n'),('endpoint_rate','endpoint_ok','n')]:
        out[k]=out[num]/out[den] if out[den] else np.nan
    return out


def receipts():
    items=[]
    cols=['window','model','t','lag','direction','entry','end','pre_sec','hit_sec','first_side','early','right']
    for folder in [HERE,HERE/'pace']:
        g=pd.read_csv(folder/'results/ledger.csv.gz',usecols=cols)
        items.append(g[g.lag.isin(PRIMARY)])
    data=pd.concat(items,ignore_index=True)
    check(not data.duplicated(['model','t','lag']).any(),'duplicates')
    return data


def test_controls(sub):
    # Every control uses the identical timestamps as its source.
    for name,side in [('always_up',1),('always_down',-1),('reverse',0)]:
        z=sub.copy()
        z['direction']=side if side else -z.direction
        yield name,z


def evaluate(data):
    s=[]
    pair=[]
    detail=[]
    table=[]
    for (w,m),f in data.groupby(['window','model']):
        for name,sub in [('original',f),*test_controls(f)]:
            x=path_grade(sub)
            h=paired(x)
            for direction,y in SIDES.items():
                use=h if not y else h[h.direction==y]
                if use.empty:
                    continue
                pair.append(dict(window=w,model=m,control=name,side=direction,n=len(use),
                                 **{k:int(use[k].sum()) for k in [
                                     'both_first','both_resolved','one_flip','both_late_enough','both_terminals']}))
                for d in PRIMARY:
                    sel=x[x.lag==d]
                    if y:
                        sel=sel[sel.direction==y]
                    s.append(dict(window=w,model=m,control=name,side=direction,lag=d,**stats(sel)))
            if name=='original':
                check((x.endpoint_ok==x.right).all() and (x.strict==x.early).all(),'fixed endpoint disagreement')
                detail.append(x)
                c=h.groupby(['fast','slow']).size().rename('n').reset_index()
                table.append(c.assign(window=w,model=m))
    return pd.DataFrame(s),pd.DataFrame(pair),pd.concat(detail),pd.concat(table)


def run(out):
    require_files('FIRST_PLAN','RESULTS','PACE_RESULTS')
    out.mkdir()
    summary,pairs,paths,groups=evaluate(receipts())
    csv(summary,out/'summary.csv')
    csv(pairs,out/'pairs.csv')
    csv(paths,out/'states.csv.gz')
    csv(groups,out/'transition.csv')
    main=summary.query("window=='primary' and side=='all' and control=='original' and lag==180")
    print(main[['model','n','same','opposite','none','tie','of_resolved','lost_direction','recovered']].to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
