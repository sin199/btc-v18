"""Each 181-second row represents one alert, never 181 independent observations."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..files import HERE,PARENT,check,csv,require_files
from .grid import SLOTS

NAMES=('P','F','R','H','K_R','K_P')


def summarize(t,s,first,terminal,priced,valid,tie,none):
    y=s[:,None]
    same=first==y
    wrong=first==-y
    right=terminal==y
    both=same[:,0]&same[:,-1]
    end_pair=right[:,0]&right[:,-1]
    steady=same.all(1)
    flips=both&wrong.any(1)
    remainder=both&~steady&~flips
    info=dict(t=t,direction=s,first_seconds=same.sum(1),opposite_seconds=wrong.sum(1),
              neutral_seconds=(first==0).sum(1),right_seconds=right.sum(1),
              both_first=both,always_first=steady,hidden_opposite=flips,hidden_unresolved=remainder,
              both_signed=same.any(1)&wrong.any(1),ever_first=same.any(1),ever_opposite=wrong.any(1),
              never_touched=none.all(1),any_entry_missing=~priced.all(1),
              any_pair_missing=~valid.all(1),both_end=end_pair,always_end=right.all(1),
              hidden_end=end_pair&~right.all(1),sometimes_end=right.any(1)&~right.all(1),
              never_correct=~right.any(1),stable_both=steady&right.all(1))
    check(np.array_equal(steady.astype(int)+flips+remainder,both),'decomposition')
    check(np.all(same.astype(int)+wrong+tie+none+~priced==1),'state coverage')
    traces=dict(lag=SLOTS,n=len(t),same=same.sum(0),opposite=wrong.sum(0),tie=tie.sum(0),
                none=none.sum(0),unknown=(~priced).sum(0),right=right.sum(0),missing=(~valid).sum(0))
    return pd.DataFrame(info),pd.DataFrame(traces)


def run(out):
    require_files('ARRIVAL_PLAN','ARRIVAL_GRID','FIRST_RESULTS')
    out.mkdir()
    points=pd.read_csv(HERE/'arrival/grid.csv.gz')
    check(np.array_equal(points.lag,np.tile(SLOTS,points.t.nunique())),'lag alignment')
    unique=points.t.unique()
    check(np.array_equal(points.t,np.repeat(unique,len(SLOTS))) and np.all(np.diff(unique)>0),'anchors')
    def matrix(col):
        return points[col].values.reshape(len(unique),len(SLOTS))
    entry=matrix('entry')
    close=matrix('end')
    ok=entry>0
    valid=ok&(close>0)
    answer=np.where(valid,np.sign(close-entry),0)
    side=matrix('side')
    tie=ok&(side==0)&(matrix('hit_sec')>=0)
    none=ok&(matrix('hit_sec')<0)
    fixed=pd.read_csv(HERE/'first/results/states.csv.gz')
    fixed=fixed[fixed.model.isin(NAMES)]
    tables=[]
    rows=[]
    records=[]
    for (w,m),g in fixed.groupby(['window','model']):
        base=g[g.lag==180].sort_values('t')
        t=base.t.values
        ids=np.searchsorted(unique,t)
        check(np.array_equal(unique[ids],t) and base.t.is_unique,'missing market')
        for d,label in [(0,'all'),(1,'long'),(-1,'short')]:
            active=np.ones(len(base),bool) if not d else base.direction.values==d
            k=ids[active]
            a,z=summarize(t[active],base.direction.values[active],side[k],answer[k],ok[k],valid[k],tie[k],none[k])
            if d==0:
                records.append(a.assign(window=w,model=m))
            tables.append(z.assign(window=w,model=m,side=label))
            sums=a.drop(columns=['t','direction']).sum()
            rows.append(dict(window=w,model=m,side=label,n=len(k),**sums,
                             stable_first_rate=sums.always_first/len(k),stable_end_rate=sums.always_end/len(k)))
    result=pd.DataFrame(rows)
    paths=pd.concat(records,ignore_index=True)
    traces=pd.concat(tables,ignore_index=True)
    prior=pd.read_csv(PARENT/'near/price/results/timing.csv')
    for name in ['all','long','short']:
        obs=result.query("window=='primary' and model=='P' and side==@name").iloc[0]
        checkrow=prior.query("model=='P' and path=='rolling' and side==@name").iloc[0]
        check((obs.n,obs.right_seconds,obs.always_end,obs.never_correct,obs.sometimes_end,obs.hidden_end)==
              (checkrow.n,checkrow.correct,checkrow.always,checkrow.never,checkrow.mixed,checkrow.hidden),'RG13')
    csv(result,out/'summary.csv')
    csv(paths,out/'detail.csv.gz')
    csv(traces,out/'trace.csv.gz')
    print(result.query("window=='primary' and side=='all'")[[
        'model','n','both_first','always_first','hidden_opposite','hidden_unresolved','both_signed',
        'always_end','hidden_end','stable_both']].to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
