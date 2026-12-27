"""Post-lock price, timing, wave and cost evidence. No selection by any outcome."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import pinned,check
from near.predict import protect
from near.outcomes import sweep
from near.price.inputs import TEST,START,END,MIN,ROOT,load,candles,csv,utc
from near.price.tape import paths
from spot.prints.quote import quotes,SETTLE
from spot.quality.reconcile import minute

LAGS=[120,180,300,360]


def charges(t,cache):
    data={'fee':[],'mark':[]}
    for tag,_,f in load(cache,data):
        data[tag].append(f)
    fee=pd.concat(data['fee'],ignore_index=True)
    mark=pd.concat(data['mark'],ignore_index=True)
    at=fee.calc_time.to_numpy()
    calendar=np.arange(START,END,SETTLE)
    check(len(at)==len(calendar) and (np.abs(at-calendar)<=1000).all(),'settlement schedule')
    check((fee.funding_interval_hours==8).all() and (abs(fee.last_funding_rate)<1).all(),'funding rates')
    gaps=utc('2024-08-12')+np.arange(602,604)*MIN
    check(np.array_equal(np.setdiff1d(np.arange(START,END,MIN),gaps),mark.open_time),'mark gap')
    check((mark.close_time==mark.open_time+MIN-1).all() and (mark.close>0).all(),'invalid marks')
    next_at=(t//SETTLE+1)*SETTLE
    hit=(t+min(LAGS)*1000<next_at)&(next_at<t+(max(LAGS)+1810)*1000)
    certain=(t+(max(LAGS)+10)*1000<=next_at)&(next_at<=t+(min(LAGS)+1800)*1000)
    check(np.array_equal(hit,certain),'ambiguous funding boundary')
    moment=next_at[hit]
    ix=np.searchsorted(calendar,moment)
    check((ix<len(calendar)).all() and np.array_equal(calendar[ix],moment),'unobserved fee')
    mark0=mark.set_index('open_time').close.reindex(moment-MIN).to_numpy()
    check(np.isfinite(mark0).all(),'missing required mark')
    rates=fee.last_funding_rate.to_numpy()[ix]
    amount=np.zeros(len(t))
    amount[hit]=mark0*rates
    return hit,amount,pd.DataFrame(dict(t=t[hit],boundary=moment,published_ms=at[ix],
                                        fee=rates,prev_mark=mark0,amount=amount[hit]))


def compare_minutes(clock,x,k):
    t=clock.t.to_numpy()
    start=(t-START)//MIN
    check(np.array_equal(k[start-1,3],clock.prior_close),'previous close')
    ids=start[:,None]+np.arange(37)
    bars=k[ids]
    rebuilt=np.stack([minute(s) for s in x.reshape((-1,60,14))]).reshape(bars.shape)
    differ=(rebuilt!=bars).any(axis=2)
    mismatch=np.argwhere(differ)
    bad=[]
    for i,j in mismatch:
        bad.append((t[i],j,START+ids[i,j]*MIN,*rebuilt[i,j],*bars[i,j]))
    cols=['open','high','low','close','size','buy','count']
    report=pd.DataFrame(bad,columns=['t','offset','at']+['tape_'+c for c in cols]+['official_'+c for c in cols])
    audit=pd.DataFrame(dict(t=t,checked=37,unmatched=differ.sum(1),
                       zero_official=(bars[:,:,4]==0).sum(1),empty_rebuild=(rebuilt[:,:,4]==0).sum(1),
                       input_unmatched=differ[:,:2].sum(1),trades=x[:,:,7].sum(1),jump_pairs=x[:,:,13].sum(1)))
    return audit,report


def rescan(k):
    """Independently rescan the inherited market clock, without using the alert list."""
    candidates=[]
    for a in range((TEST-START)//MIN,len(k)-30,5):
        ref=k[a,0]
        change=k[a+30,0]-ref
        if abs(change)*500<ref or not (k[a:a+31,4]>0).all():
            continue
        high=k[a:a+30,1]*500>=501*ref
        low=k[a:a+30,2]*500<=499*ref
        hits=np.flatnonzero(high|low)
        if len(hits) and hits[0]>=5:
            j=hits[0]
            side=int(high[j])-int(low[j])
            if side*change>0:
                candidates.append((a+j,a,side))
    next_allowed=-1
    out=[]
    for first,a,side in sorted(candidates):
        if first>=next_allowed:
            next_allowed=first+60
            out.append((START+a*MIN,side,START+first*MIN))
    # The last wave's refractory period covers the cut. A later anchor with
    # an endpoint beyond May could not contribute a further accepted touch.
    check(next_allowed>=len(k) and out[-1][-1]<END-30*MIN,'right edge is not closed')
    waves=pd.DataFrame(out,columns=['anchor','side','touch'])
    prior=pd.read_csv(pinned('observed/primary_waves.csv.gz'))
    pd.testing.assert_frame_equal(waves,prior[(prior.touch>=TEST)&(prior.touch<END)].reset_index(drop=True))
    return waves


def run(cache,trades,report,out):
    protect('PRICE_LOCK','EXTENSION_DATES','PRICE_INPUTS')
    out.mkdir()
    f,x=paths(trades,report)
    k=candles(cache)
    audit,diff=compare_minutes(f,x,k)
    t=f.t.to_numpy()
    event,amount,funding=charges(t,cache)
    q=quotes(t,x,f.prior_close.to_numpy(),event,amount)
    q=q[q.lag.isin(LAGS)].sort_values(['t','lag']).reset_index(drop=True)
    path=sweep(t,x)
    cols=['t','lag','entry','end']
    check(np.array_equal(q[q.lag.isin([180,360])][cols],path[path.lag.isin([180,360])][cols]),'lag audit')
    waves=rescan(k)
    for name,frame in [('quotes.csv.gz',q),('all_seconds.csv.gz',path),('waves.csv',waves),
                       ('minute_audit.csv',audit),('mismatches.csv',diff),('funding.csv',funding)]:
        csv(frame,out/name)
    meta=dict(stamps=len(t),quotes=len(q),missing=int(sum(q.valid==0)),
              waves=len(waves),funding=len(funding),mark_gaps=2,required_mark_gaps=0,
              minute_checks=int(audit.checked.sum()),unique_minutes=len(np.unique(t[:,None]+np.arange(37)*MIN)),
              unmatched=len(diff),input_unmatched=int(audit.input_unmatched.sum()),
              lag_rows=len(path),lag_missing=int(sum((path.entry==0)|(path.end==0))))
    (out/'quality.json').write_text(json.dumps(meta,indent=2,sort_keys=True)+'\n')
    print(meta)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
