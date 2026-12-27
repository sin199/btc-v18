"""Price every previously committed candidate after the nominal delay, regardless of outcome."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .files import (check, require_files, utc, MIN, DAY, START, END, WINDOWS, LAGS,
                    bars, dense, csv, dump, PARENT)
from .tape import windows
from spot.prints.quote import barrier, next_price
from spot.quality.reconcile import minute

SETTLE=480*MIN


def fees(cache,t):
    f={'mark':[],'fee':[]}
    for r,data,_,_ in bars(cache,f):
        f[r.tag].append(data)
    marks=pd.concat(f['mark'],ignore_index=True)
    terms=pd.concat(f['fee'],ignore_index=True)
    times=np.arange(START,END,SETTLE)
    check(len(terms)==len(times) and terms.funding_interval_hours.eq(8).all(),'settlements')
    check((abs(terms.calc_time.to_numpy()-times)<=1000).all(),'funding times')
    check((abs(terms.last_funding_rate)<1).all() and (marks.close>0).all(),'rates or marks')
    settle=(t//SETTLE+1)*SETTLE
    possible=(t+min(LAGS)*1000<settle)&(settle<t+(max(LAGS)+1810)*1000)
    necessary=(t+(max(LAGS)+10)*1000<=settle)&(settle<=t+(min(LAGS)+1800)*1000)
    check(np.array_equal(possible,necessary),'settlement cannot change between lags')
    targets=settle[necessary]
    ix=np.searchsorted(times,targets)
    check(np.array_equal(times[ix],targets),'missing funding key')
    before=marks.set_index('open_time').close.reindex(targets-MIN).to_numpy()
    rates=terms.last_funding_rate.to_numpy()[ix]
    amt=np.zeros(len(t))
    amt[necessary]=rates*before
    table=pd.DataFrame(dict(t=t[necessary],boundary=targets,
                            event_ms=terms.calc_time.to_numpy()[ix],rate=rates,mark=before,amount=amt[necessary]))
    alltimes=marks.open_time.to_numpy()
    all_gaps=np.setdiff1d(np.arange(START,END,MIN),alltimes)
    return necessary,amt,table,all_gaps


def quote(t,x,prior,event,amount,d):
    check(0<d and d+1810<=x.shape[1] and len(x)==len(t),'path')
    previous=barrier(x[:,:d],prior)[0]
    tm,entry,g0=next_price(x,d,0)
    em,end,g1=next_price(x,d+1800,0)
    ok=(entry>0)&(end>0)
    hit,side=barrier(x[:,d:d+1800],entry)
    q=dict(t=t,lag=d,entry=entry,end=end,entry_ms=tm,end_ms=em,valid=ok*1,full=ok*1,
           pre_sec=previous,hit_sec=hit,side=side,events=event*1,
           carry_bp=np.where(ok,amount*1e6/np.maximum(entry,1),np.nan),
           funding_usdt=amount,gap_start=g0,gap_end=g1,
           gap_path=(x[:,:d+1800,13].sum(1)>0)*1)
    for key,m in [('start',d),('finish',d+1800)]:
        for label,k in [('buy',9),('sell',11)]:
            ts,px,jumps=next_price(x,m,k)
            tag=key+'_'+label
            check(np.all((px==0)|((ts>=t+1000*m)&(ts<t+1000*(m+10)))),'quote times')
            q[tag]=px
            q[tag+'_ms']=ts
            q[tag+'_jump']=jumps
    return pd.DataFrame(q)


def wave_clock(k,lo,hi):
    """Do not condition the reference market on model eligibility, availability or direction."""
    start=(lo-START)//MIN
    stop=(hi-START)//MIN
    a=np.arange(start,stop-30,5)
    ref=k[a,0]
    end=k[a+30,0]
    active=abs(end-ref)*500>=ref
    cand=[]
    for i in a[active]:
        path=k[i:i+31]
        if path[:,4].min()<=0:
            continue
        price=path[0,0]
        up=path[:-1,1]*500>=price*501
        down=path[:-1,2]*500<=price*499
        touch=np.flatnonzero(up|down)
        if len(touch) and touch[0]>=5:
            n=touch[0]
            s=int(up[n])-int(down[n])
            if s*(path[-1,0]-price)>0:
                cand.append((i+n,i,s))
    out=[]
    allowed=start
    for first,i,s in sorted(cand):
        if first>=allowed:
            out.append((START+i*MIN,s,START+first*MIN))
            allowed=first+60
    return pd.DataFrame(out,columns=['anchor','side','touch'])


def inspect(f,x,k):
    i=(f.t.to_numpy()-START)//MIN
    check(np.array_equal(k[i-1,3],f.prior_close.to_numpy()),'previous close')
    ids=i[:,None]+np.arange(37)
    flat=ids.ravel()
    uniq,first=np.unique(flat,return_index=True)
    observed=np.stack([minute(a) for a in x.reshape(-1,60,14)[first]])
    official=k[uniq]
    bad=(observed!=official).any(1)
    names=['open','high','low','close','size','buy','count']
    mismatch=pd.DataFrame(np.column_stack([START+uniq[bad]*MIN,observed[bad],official[bad]]),
                          columns=['at']+['trade_'+k for k in names]+['kline_'+k for k in names])
    flags=bad[np.searchsorted(uniq,ids)]
    detail=pd.DataFrame(dict(t=f.t,checked=37,disagreements=flags.sum(1),
                        at_feature=flags[:,0].astype(int),count=x[:,:,7].sum(1),
                        gaps=x[:,:,13].sum(1),zero=(k[ids,4]==0).sum(1)))
    return len(uniq),mismatch,detail


def previous_match(f,q,w):
    # Check the previous P cohort from the raw data instead of copying its labels.
    t=f.loc[(f.window=='primary')&(f.P_act==1),'t']
    d=PARENT/'near/price/market'
    old=pd.read_csv(d/'quotes.csv.gz',float_precision='round_trip')
    keys=['t','lag']
    def part(s):
        return s[s.t.isin(t)&s.lag.isin([180,360])].set_index(keys).sort_index()
    a,b=part(old),part(q)
    check(len(a)==len(b)==2*len(t),'all prior points')
    pd.testing.assert_frame_equal(a,b[a.columns],atol=1e-9,rtol=1e-10)
    pd.testing.assert_frame_equal(w.loc[w.window=='primary',['anchor','side','touch']].reset_index(drop=True),
                                  pd.read_csv(d/'waves.csv'))
    return len(a)


def build(cache,tape,out):
    require_files('SOURCE','LOCK','DATES','TAPE','PRICING')
    out.mkdir()
    f,x=windows(tape)
    k,_,_=dense(cache)
    t=f.t.to_numpy()
    use,amount,costs,gaps=fees(cache,t)
    n,bad,detail=inspect(f,x,k)
    q=pd.concat([quote(t,x,f.prior_close.to_numpy(),use,amount,d) for d in LAGS],
                ignore_index=True).sort_values(['t','lag']).reset_index(drop=True)
    w=pd.concat([wave_clock(k,*dims).assign(window=name) for name,dims in WINDOWS.items()],ignore_index=True)
    old=previous_match(f,q,w)
    for name,df in [('quotes.csv.gz',q),('waves.csv.gz',w),('mismatches.csv',bad),('coverage.csv',detail),
                    ('funding.csv',costs)]:
        csv(df,out/name)
    m=dict(alert_union=len(f),quote_pairs=len(q),missing=int((q.valid==0).sum()),
           distinct_minutes=n,minutes_including_repeats=37*len(f),unmatched=len(bad),
           first_minute_mismatch=int(detail.at_feature.sum()),settlements=len(costs),
           unique_fee_times=int(costs.boundary.nunique()),missing_fee=int(costs.amount.isna().sum()),
           absent_mark_minutes=len(gaps),waves={a:int(b) for a,b in w.window.value_counts().items()},
           prior_price_checks=old)
    dump(m,out/'quality.json')
    print(m)


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
