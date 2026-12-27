"""Keep all alerts. Treat every receipt on a flagged clock as potentially wrong."""
import sys
from pathlib import Path
import pandas as pd
import numpy as np
from premium.files import check,require_files,csv
from ..train import ROOT,OLD,verify
from ..bounds.count import analyze,limit,new_times,MONTHS
from ..delay.scan import LAGS,outcomes

PRICE=OLD/'premium'


def exposure(v,g):
    days=pd.read_csv(PRICE/'gaps/whole/days.csv',index_col='date')
    h=pd.read_csv(PRICE/'gaps/whole/H.csv',index_col='t')
    p=pd.read_csv(PRICE/'market/coverage.csv',index_col='t')
    local=pd.concat([h.wrong.gt(0)|h.missing|h.last_changed,p.disagreements.gt(0)])
    conf=v[['window','panel','t']].copy()
    stop=v.t+np.where(v.panel=='H',2170000,2220000)-1
    def flag(t):
        return days.loc[pd.to_datetime(t,unit='ms').dt.strftime('%Y-%m-%d'),'difference'].ne(0).values
    conf['calendar']=flag(v.t)|flag(stop)
    conf['minute']=local.loc[v.t].values
    conf['missing']=v.t.isin(g.loc[g.entry.le(0)|g.end.le(0),'t'])
    conf['flag']=conf[['calendar','minute','missing']].any(axis=1)
    return conf


def credit(y,d,suspect):
    hit=d[:,None]*y>0
    base=hit[~suspect].sum(0)
    return hit,hit.sum(0),base,base+int(suspect.sum())


def differences(y,o,j,flag):
    old,obs_o,min_o,max_o=credit(y,o,flag)
    new,obs_j,min_j,max_j=credit(y,j,flag)
    uncertain=int((flag&(o!=j)).sum())
    delta=min_j-min_o
    return dict(old=obs_o,old_lo=min_o,old_hi=max_o,trial=obs_j,trial_lo=min_j,trial_hi=max_j,
                diff=obs_j-obs_o,diff_lo=delta-uncertain,diff_hi=delta+uncertain)


def ceilings(y,suspect,m):
    n=len(y)
    count=int(suspect.sum())
    remains=y[~suspect]
    double,fast,slow,conflict,void=analyze(remains[:,0],remains[:,-1])
    stable=(y[:,0,None]==y).all(1)&(y[:,0]!=0)
    left=int(stable[~suspect].sum())
    result=dict(oracle=int(stable.sum()),oracle_lo=left,oracle_hi=left+count,retain=m,
                need=(7*m+9)//10)
    for kind,b in [('pess',double),('opt',double+count)]:
        result[kind+'_cap']=limit(b,fast,slow,conflict,m)
        result[kind+'_new']=new_times(b,fast,slow,conflict,n,m)
    return result


def run(out):
    verify('QUALITY_SCOPE','QUALITY_CODE','LOCK','DELAY_RESULTS','BOUND_RESULTS')
    require_files('WHOLE_RESULTS','MARKET','ARRIVAL_GRID')
    out.mkdir()
    v=pd.read_csv(ROOT/'locked/votes.csv.gz').sort_values('t').reset_index(drop=True)
    market=pd.read_csv(PRICE/'arrival/grid.csv.gz')
    g=market[market.t.isin(v.t)].sort_values(['t','lag'])
    check(np.array_equal(np.repeat(v.t,len(LAGS)),g.t) and
          np.array_equal(np.tile(LAGS,len(v)),g.lag),'all receipt seconds')
    risk=exposure(v,g)
    hourly=[]
    totals=[]
    for (w,p),f in v.groupby(['window','panel']):
        mask=risk.loc[f.index,'flag'].values
        t=g.loc[g.t.isin(f.t)]
        info=dict(window=w,panel=p,n=len(f),flagged=int(mask.sum()),
                  opposite_flagged=int(((f.J!=f.O).values&mask).sum()))
        for metric,target in outcomes(t).items():
            y=target.reshape(len(f),-1)
            delta=differences(y,f.O.to_numpy(),f.J.to_numpy(),mask)
            goal=20*MONTHS[w]
            absolute=ceilings(y,mask,goal)
            hourly.append(pd.DataFrame(dict(**info,metric=metric,lag=LAGS,**delta)))
            totals.append(dict(**info,metric=metric,**absolute,
                           certain_gain=int(sum(delta['diff_lo']>0)),
                           certain_loss=int(sum(delta['diff_hi']<0)),
                           uncertain=int(sum((delta['diff_lo']<=0)&(delta['diff_hi']>=0)))))
    csv(risk,out/'exposure.csv.gz')
    csv(pd.concat(hourly,ignore_index=True),out/'differences.csv.gz')
    summary=pd.DataFrame(totals)
    csv(summary,out/'ranges.csv')
    print(summary.to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
