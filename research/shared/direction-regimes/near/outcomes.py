"""Outcome-only evidence. All prices are integer cents until funding and cost accounting."""
from pathlib import Path
import sys
import json

import numpy as np
import pandas as pd

from near.archive import HERE,pinned,verified,check
from near.inputs import START,END,TEST,MIN,bars,raw,csv
from near.predict import protect
from near.tape import data
from spot.prints.quote import quotes,SETTLE


def settlement(t,cache):
    tags={k:[] for k in ['fee','mark']}
    for k,_,f in verified(cache,tags):
        tags[k].append(raw(f))
    fee=pd.concat(tags['fee'],ignore_index=True)
    mark=pd.concat(tags['mark'],ignore_index=True)
    at=fee.calc_time.to_numpy()
    epoch=np.arange(START,END,SETTLE)
    check(len(at)==len(epoch) and (abs(at-epoch)<=1000).all(),'settlement clock')
    check((fee.funding_interval_hours==8).all() and (abs(fee.last_funding_rate)<1).all(),'rates')
    # First contiguous-grid precheck stopped at the documented June gap. See MARK_GAP.md.
    gap=pd.Timestamp('2026-06-29',tz='UTC').value//10**6
    missing=np.arange(gap,gap+1440*MIN,MIN)
    grid=np.setdiff1d(np.arange(START,END,MIN),missing)
    check(np.array_equal(mark.open_time,grid),'unanticipated mark gap')
    check((mark.close_time==mark.open_time+MIN-1).all() and (mark.close>0).all(),'mark close')
    times=(t//SETTLE+1)*SETTLE
    # A settlement cannot fall in either rolling 180-second sweep, including 10s of quote wait.
    active=(t+360000+10000<=times)&(times<=t+1980000)
    maybe=(t+180000<times)&(times<t+2170000)
    check(np.array_equal(active,maybe),'fee boundary ambiguous')
    index=np.searchsorted(epoch,times[active])
    check(np.array_equal(epoch[index],times[active]),'unobserved fee')
    amt=np.zeros(len(t))
    charge=fee.last_funding_rate.to_numpy()[index]
    keys=times[active]-MIN
    mark_index=np.searchsorted(grid,keys)
    check((mark_index<len(grid)).all() and np.array_equal(grid[mark_index],keys),'required mark absent')
    previous=mark.close.to_numpy()[mark_index]
    amt[active]=charge*previous
    return active,amt,pd.DataFrame(dict(t=t[active],boundary=times[active],
                    published_ms=at[index],fee=charge,prev_mark=previous,amount=amt[active]))


def reconcile(clock,x,k):
    """Separate original minute-source failures from disagreement in the observed receipt price."""
    tab=x.reshape((len(x),37,60,14))
    live=tab[:,:,:,7]>0
    first=live.argmax(2)
    last=59-live[:,:,::-1].argmax(2)
    rows=np.arange(len(x))[:,None]
    mins=np.arange(37)[None,:]
    rebuilt=np.stack((tab[rows,mins,first,1],tab[:,:,:,2].max(axis=2),
                      np.where(live,tab[:,:,:,3],np.iinfo(np.int64).max).min(2),
                      tab[rows,mins,last,4],tab[:,:,:,5:7].sum((2,3)),
                      tab[:,:,:,5].sum(2),tab[:,:,:,7].sum(2)),axis=2)
    rebuilt[~live.any(2)]=0
    t=clock.t.to_numpy()
    indices=(t-START)//MIN
    check(np.array_equal(k[indices-1,3],clock.prior_close),'earlier price')
    delta=(rebuilt!=k[indices[:,None]+mins]).any(axis=2)
    return pd.DataFrame(dict(t=t,checked=37,unmatched=delta.sum(1),first_unmatched=delta[:,0]*1,
                             trades=tab[:,:,:,7].sum((1,2)),jump_pairs=tab[:,:,:,13].sum((1,2))))


def sweep(t,x):
    """First trade >= the nominal second and strictly before second+10, even if a second is empty."""
    rows=np.arange(len(x))[:,None]
    delay=np.arange(180,361)
    def extract(add):
        base=delay+add
        hit=np.zeros((len(t),len(base)),dtype='int64')
        when=np.zeros_like(hit)
        for step in range(10):
            a=x[rows,base+step,0]
            use=(a>0)&(when==0)
            when[use]=a[use]
            hit[use]=x[rows,base+step,1][use]
        offset=when-(t[:,None]+1000*base)
        check(((when==0)|((offset>=0)&(offset<10000))).all(),'quote search')
        return hit.ravel(),np.where(when>0,offset,-1).ravel()
    a,u=extract(0)
    b,v=extract(1800)
    return pd.DataFrame(dict(t=np.repeat(t,len(delay)),lag=np.tile(delay,len(t)),entry=a,end=b,
                             entry_wait_ms=u,end_wait_ms=v))


def compare(q):
    info={}
    cohort=pd.read_csv(HERE/'locked/core.csv.gz')
    for phase,source in [(0,'spot/prints/results/quote.csv.gz'),(15,'spot/transfer/results/quotes.csv.gz')]:
        part=cohort.loc[cohort.phase==phase,'t']
        r=pd.read_csv(pinned(source),float_precision='round_trip')
        r=r[r.t.isin(part)&r.lag.isin([180,360])].set_index(['t','lag']).sort_index()
        a=q[q.t.isin(part)].set_index(['t','lag']).sort_index()
        check(len(r)==2*len(part) and r.index.equals(a.index),'prior price clocks')
        for k in a.columns:
            np.testing.assert_allclose(a[k],r[k],rtol=0,atol=1.e-9 if k in ('carry_bp','funding_usdt') else 0,
                                       equal_nan=True,err_msg=k)
        info[str(phase)]=len(r)
    return info


def rebuild_waves(k):
    """A 5-minute anchor has to touch a unique side and still have moved 20 bp at minute 30."""
    found=[]
    for a in range(0,len(k)-30,5):
        ref=k[a,0]
        side=1 if k[a+30,0]>ref else -1
        if abs(k[a+30,0]-ref)*500<ref:
            continue
        high=k[a:a+30,1]*500>=501*ref
        low=k[a:a+30,2]*500<=499*ref
        hits=np.flatnonzero(high|low)
        if len(hits) and hits[0]>=5:
            j=hits[0]
            if int(high[j])-int(low[j])==side:
                found.append((int(a+j),a,side))
    ready=0
    out=[]
    for h,a,s in sorted(found):
        if h>=ready:
            ready=h+60
            if START+h*MIN>=TEST:
                out.append((START+a*MIN,s,START+h*MIN))
    waves=pd.DataFrame(out,columns=['anchor','side','touch'])
    legacy=pd.read_csv(pinned('observed/primary_waves.csv.gz'))
    pd.testing.assert_frame_equal(waves,legacy[legacy.touch>=TEST].reset_index(drop=True))
    return waves


def run(cache,trades,report,out):
    protect('PREDICTIONS','TRADE_PINS')
    out.mkdir()
    clock,x=data(trades,HERE/'trades.csv',report)
    k=bars(cache)
    validation=reconcile(clock,x,k)
    t=clock.t.to_numpy()
    event,fee,evidence=settlement(t,cache)
    rawquotes=quotes(t,x,clock.prior_close.to_numpy(),event,fee)
    q=rawquotes[rawquotes.lag.isin([180,360])].copy()
    q=q.sort_values(['t','lag']).reset_index(drop=True)
    previous=compare(q)
    movement=sweep(t,x)
    anchor=movement[movement.lag.isin([180,360])]
    check(np.array_equal(q[['t','lag','entry','end']],anchor[['t','lag','entry','end']]),'sweep')
    waves=rebuild_waves(k)
    for name,result in [('anchors.csv.gz',q),('all_seconds.csv.gz',movement),('waves.csv',waves),
                        ('minute_checks.csv',validation),('funding.csv',evidence)]:
        csv(result,out/name)
    check(len(q)==2*len(t) and len(movement)==181*len(t),'row accounting')
    summary=dict(prior_rows=previous,anchors=len(t),minute_windows=len(t)*37,
                 minute_differences=int(validation.unmatched.sum()),boundary_count=len(evidence),
                 missing_anchor=int((q.valid==0).sum()),points=len(movement),
                 missing_points=int(((movement.entry==0)|(movement.end==0)).sum()),waves=len(waves))
    (out/'checks.json').write_text(json.dumps(summary,sort_keys=True,indent=2)+'\n')
    print(summary)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
