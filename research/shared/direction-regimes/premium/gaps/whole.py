"""Conservative calendar-wide discrepancy bound. No feature or trade decision is made here."""
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..audit_clock import raw_rows,exact,DAY,MS
from ..files import check,HERE,PARENT,csv,dump,require_files
from near.archive import pinned
from spot.prints.collect import windows

NAMES=['P','F','R','H','K_R','K_P']


def date(ms):
    return datetime.fromtimestamp(int(ms)//1000,timezone.utc).date().isoformat()


def h_bars(cache,records):
    plan=pd.read_csv(PARENT/'delivery/selection.csv').query('screen==1')
    stamps,x=windows(cache,pinned('spot/prints/rollup.csv'),'perp',2170)
    i=np.searchsorted(stamps,plan.t)
    check(np.array_equal(np.asarray(stamps)[i],plan.t),'H access')
    y=x[i,:2160].reshape(-1,60,14)
    alive=y[:,:,7]!=0
    has=alive.any(1)
    idx=np.arange(len(y))
    left=alive.argmax(1)
    right=59-alive[:,::-1].argmax(1)
    rebuilt=np.column_stack([y[idx,left,1],y[:,:,2].max(1),
                         np.where(has,np.where(alive,y[:,:,3],np.iinfo('int64').max).min(1),0),
                         y[idx,right,4],y[:,:,5:7].sum(axis=(1,2)),y[:,:,5].sum(1),y[:,:,7].sum(1)])
    old=plan.t.values[:,None]+MS*np.arange(36)
    matching=np.array([records[k] for k in old.ravel()])
    different=(rebuilt!=matching).any(1)
    seen=np.zeros(len(i),int)
    for j,k in enumerate(i):
        cols=x[k,2160:,1]
        if np.any(cols>0):
            seen[j]=int(cols[np.flatnonzero(cols>0)[0]])
    end=np.array([records[t+MS*36][0] for t in plan.t])
    check(len(np.unique(old))==len(old)*36,'aliased windows')
    result=pd.DataFrame(dict(t=plan.t,wrong=different.reshape(-1,36).sum(1),missing=seen==0,
                             last_first=seen,official_open=end,last_changed=seen!=end))
    detail=pd.DataFrame(dict(minute=old.ravel()[different],official_open=matching[different,0],
                             actual_open=rebuilt[different,0],official_count=matching[different,6],
                             trades=rebuilt[different,6]))
    return result,detail


def original(cache,old_cache):
    h=pd.read_csv(PARENT/'delivery/selection.csv').query('screen==1')
    wanted=set(int(t)+MS*j for t in h.t for j in range(37))
    counts=Counter()
    minutes={}
    for _,r in raw_rows(cache,{'perp'}):
        ms=int(r[0])
        counts[ms//DAY]+=int(r[8])
        if ms in wanted:
            minutes[ms]=[*[exact(p,100) for p in r[1:5]],exact(r[5],1000),exact(r[9],1000),int(r[8])]
    check(set(minutes)==wanted,'minute availability')
    a,b=h_bars(old_cache,minutes)
    return {date(d*DAY):v for d,v in counts.items()},a,b


def days(counts):
    new=pd.read_csv(HERE/'gaps/registry/register.csv')
    old=pd.read_csv(pinned('spot/prints/rollup.csv')).query("kind=='perp'")
    data={}
    for r in old.itertuples():
        data[r.date]=(r.zip_sha256,r.total_records)
    for r in new.itertuples():
        v=r.sha256,r.records
        check(data.setdefault(r.date,v)==v and counts[r.date]==r.minute_records,'day cross-check')
    olds=set(old.date)
    news=set(new.date)
    rows=[(k,h,n,counts[k],n-counts[k],int(k in news),int(k in olds)) for k,(h,n) in sorted(data.items())]
    return pd.DataFrame(rows,columns=['date','sha256','trades','official','difference','new','old'])


def estimates(y):
    flag=y.any_problem
    n=len(y)
    left=int((y.right&~flag).sum())
    right=left+int(flag.sum())
    check(left<=y.right.sum()<=right,'bound')
    return dict(n=n,hits=int(y.right.sum()),calendar=int(y.day_diff.sum()),local=int(y.local_diff.sum()),
                no_price=int(y.missing.sum()),exposed=int(flag.sum()),floor=left,ceiling=right,
                lower_rate=left/n,upper_rate=right/n,possible=10*right>=7*n)


def run(cache,old_cache,out):
    require_files('REGISTRY','RESULTS','PACE_RESULTS','WHOLE_NOTE','H_CHECK')
    out.mkdir()
    counts,h,exceptions=original(cache,old_cache)
    full=days(counts)
    dayflag=dict(zip(full.date,full.difference.ne(0)))
    local=pd.read_csv(HERE/'market/coverage.csv')
    disagreement=dict(zip(local.t,local.disagreements>0))
    check(set(h.t).isdisjoint(disagreement),'different clocks')
    old=set(h.t)
    disagreement.update(zip(h.t,h.wrong.gt(0)|h.missing|h.last_changed))
    whole={t:dayflag[date(t)] or dayflag[date(t+(2170 if t in old else 2220)*1000-1)] for t in disagreement}
    led=pd.concat([pd.read_csv(HERE/p/'ledger.csv.gz') for p in ['results','pace/results']],ignore_index=True)
    select=led[(led.window=='primary')&led.model.isin(NAMES)&led.lag.isin([180,360])].copy()
    select['day_diff']=select.t.map(whole)
    select['local_diff']=select.t.map(disagreement)
    check(select.day_diff.notna().all() and select.local_diff.notna().all(),'checked windows')
    select['any_problem']=select.day_diff|select.local_diff|select.missing
    rows=[]
    for (model,lag),part in select.groupby(['model','lag']):
        for label,d in [('all',0),('long',1),('short',-1)]:
            sub=part if not d else part[part.direction==d]
            rows.append(dict(model=model,lag=lag,side=label,**estimates(sub)))
    bounds=pd.DataFrame(rows)
    cols=['model','t','direction','lag','day_diff','local_diff','missing','right']
    for name,d in [('days.csv',full),('H.csv',h),('H-exceptions.csv',exceptions),
                   ('exposed.csv',select.loc[select.any_problem,cols]),('ranges.csv',bounds)]:
        csv(d,out/name)
    summary=dict(all_dates=len(full),overlap=int((full.old*full.new).sum()),
                 flagged_dates=int(full.difference.ne(0).sum()),old_unique=len(h),
                 H_complete_minutes=36*len(h),H_disagreement_minutes=len(exceptions),
                 last_first_missing=int(h.missing.sum()),last_first_different=int(h.last_changed.sum()),
                 primary_comparisons=len(bounds),could_reach_70=int(bounds.possible.sum()))
    dump(summary,out/'audit.json')
    print(summary)
    print(bounds.query("side=='all' and lag==180").to_string(index=False))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
