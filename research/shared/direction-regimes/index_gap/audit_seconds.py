"""Independent bitmap assembly, running-extrema scan and Decimal verification per receipt."""
from collections import defaultdict
from datetime import datetime,timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .base import HERE,OLD,check,previous,verify,dump
from .audit_grade import rows,reprice

LAGS=np.arange(180,361)


def assemble(cache,t):
    """Use minute bitmaps of the earlier experiment instead of the research decoder schedule."""
    masks=defaultdict(lambda:np.zeros(1440,dtype=bool))
    earlier={int(v["t"]) for v in rows(OLD/"locked/selected.csv")}
    earlier.update(int(v["t"]) for v in rows(OLD/"locked/states.csv.gz") if v["reason"]=="cooldown")
    check(len(earlier)==2931,"old calendar")
    for stamp in earlier:
        day,m=divmod(stamp//60000,1440)
        masks[day][m:m+37]=True
        if m+37>1440:
            masks[day+1][:m+37-1440]=True
    pins={r["date"]:r for r in rows(OLD/"tape.csv")}
    hourly=np.repeat(t//1000,2220)+np.tile(np.arange(2220),len(t))
    check((np.diff(hourly)>0).all(),"overlap")
    frames=[]
    manifest=list(rows(HERE/"seconds-days.csv"))
    for d,r in zip(np.unique(hourly//86400),manifest,strict=True):
        date=datetime.fromtimestamp(int(d)*86400,timezone.utc).date().isoformat()
        old=pins[date]
        url="https://data.binance.vision/data/futures/um/daily/trades/BTCUSDT/BTCUSDT-trades-"+date+".zip"
        check(date==r["date"] and r["url"]==url and r["id_gaps"]==old["jumps"] and
              all(r[k]==old[k] for k in ["sha256","bytes","records","seconds","selected"]),"daily totals")
        a=np.load(cache/(date+".npy"),allow_pickle=False)
        check(sha256(a.tobytes()).hexdigest()==old["seconds_sha"]==old["decimal_sha"]==r["seconds_sha"],
              "reconstruction")
        positions=np.flatnonzero(masks[d].repeat(60))
        check(len(a)==len(positions),"bitmap length")
        start,stop=hourly.searchsorted([d*86400,(d+1)*86400])
        requested=hourly[start:stop]-d*86400
        idx=positions.searchsorted(requested)
        check(np.array_equal(positions[idx],requested),"missing time")
        frames.append(a[idx][:,[0,1,2,3,7,13]])
    return np.concatenate(frames).reshape(len(t),2220,6),manifest


def prices(raw,offset):
    filled=np.flatnonzero(raw[:,4]>0)
    targets=LAGS+offset
    order=filled.searchsorted(targets)
    idx=filled[np.minimum(order,len(filled)-1)]
    valid=(order<len(filled))&(idx<targets+10)
    return np.where(valid,raw[idx,0],0),np.where(valid,raw[idx,1],0)


def barriers(raw,prev,entry):
    # Every row here is for one reminder. Search the first time the running maximum
    # reaches an absolute integer-cent threshold, then do the same to negative lows.
    high=raw[:,2]
    minus_low=np.where(raw[:,4]>0,-raw[:,3],-10**12)
    hi=np.maximum.accumulate(high)
    lo=np.maximum.accumulate(minus_low)
    up=hi.searchsorted((501*prev+499)//500)
    down=lo.searchsorted(-(499*prev//500))
    pre=np.where(LAGS>min(up,down),min(up,down),-1)
    hits=[]
    signs=[]
    for j,p in zip(LAGS,entry,strict=True):
        tick=(p+499)//500
        a=np.maximum.accumulate(high[j:j+1800]).searchsorted(p+tick)
        b=np.maximum.accumulate(minus_low[j:j+1800]).searchsorted(tick-p)
        seen=p>0 and min(a,b)<1800
        hits.append(min(a,b) if seen else -1)
        signs.append((1 if a<b else -1 if a>b else 0) if seen else 0)
    return pre,hits,signs


def decimal_costs(paths):
    dat=list(rows(OLD/"settlements.csv"))
    events=[int(r["event_ms"]) for r in dat]
    amounts=[Decimal(r["rate"])*Decimal(r["mark"]) for r in dat]
    checks=0
    for row in paths.itertuples(index=False):
        q=dict(entry=row.entry,end=row.end,entry_ms=row.entry_ms,end_ms=row.end_ms)
        for sign,arm in ((1,"long"),(-1,"short")):
            v=reprice(q,sign,events,amounts,False)
            for metric,wanted in v.items():
                key=metric if metric in ("charged","priced") else arm+"_"+metric
                actual=getattr(row,key)
                ok=pd.isna(actual) if wanted is None else abs(actual-wanted)<1e-9
                check(ok,(row.t,row.lag,key))
            checks+=1
    return checks


def run(cache,folder,dest):
    verify("RECEIPT_DESIGN","RECEIPT_DAYS","LOCK")
    previous("tape.csv","locked/selected.csv","locked/states.csv.gz","timing/stability.csv.gz",
             "market/quality.csv.gz","market/quotes.csv.gz","settlements.csv")
    table=pd.read_csv(folder/"paths.csv.gz")
    calls=pd.read_csv(HERE/"locked/calls.csv")
    times=calls.t.to_numpy()
    check(len(times)==1701 and np.array_equal(table.t,np.repeat(times,181)) and
          np.array_equal(table.lag,np.tile(LAGS,1701)),"complete integer seconds")
    quality={int(r["t"]):int(r["prior_close"]) for r in rows(OLD/"market/quality.csv.gz")}
    raw,manifest=assemble(cache,times)
    reference=defaultdict(list)
    for r in rows(OLD/"timing/stability.csv.gz"):
        if r["method"] in ("C","V","K"):
            reference[int(r["t"])].append(r)
    checked=0
    values=table[["entry_ms","entry","end_ms","end","pre_sec","hit_sec","first_side"]].to_numpy()
    for i,(stamp,v,side) in enumerate(zip(times,raw,calls.old,strict=True)):
        a,p=prices(v,0)
        b,q=prices(v,1800)
        expect=np.column_stack([a,p,b,q,*barriers(v,quality[stamp],p)])
        check(np.array_equal(values[i*181:i*181+181],expect),("price or barrier",stamp))
        ok=(p>0)&(q>0)
        good=ok&((q-p)*side>0)
        check(len(reference[stamp])==len(calls.sources.iloc[i]),"unmatched alert sources")
        for r in reference[stamp]:
            endpoints=bool(good[0] and good[-1])
            expected=dict(direction=int(side),n_right=int(good.sum()),first_nonhit=-1 if good.all()
                          else int(LAGS[np.flatnonzero(~good)[0]]),both_endpoints=endpoints,
                          interior_error=bool(endpoints and not good.all()),
                          missing=int((~ok).sum()),flat=int((ok&(p==q)).sum()))
            check(all(r[k]==str(val) for k,val in expected.items()),("RG19 alignment",stamp))
            checked+=1
    prior=pd.read_csv(OLD/"market/quotes.csv.gz")
    original=prior[prior.t.isin(times)&prior.lag.between(180,360)]
    keys=["t","lag"]
    cols="entry end entry_ms end_ms pre_sec hit_sec first_side".split()
    pd.testing.assert_frame_equal(original.set_index(keys).sort_index()[cols],
      table[table.lag.isin(original.lag.unique())].set_index(keys).sort_index()[cols],check_exact=True)
    stats=dict(slots=len(times),grid=181,paths=len(values),priced=int(table.priced.sum()),
               checked_rows=len(original),days=len(manifest),bytes=sum(int(v["bytes"]) for v in manifest),
               public_rows=sum(int(v["records"]) for v in manifest),
               day_schedule_seconds=sum(int(v["seconds"]) for v in manifest),used_seconds=raw.shape[0]*2220,
               used_trades=int(raw[:,:,4].sum()),seconds_with_gap=int(np.count_nonzero(raw[:,:,5])),
               charged=int(table.charged.sum()),ties=int(((table.hit_sec>=0)&(table.first_side==0)).sum()))
    check(json.loads((folder/"facts.json").read_text())==stats,"market checks")
    info=dict(paths=len(table),days=len(manifest),costs=decimal_costs(table),earlier_votes=checked,
              four_anchors=len(original),errors=0)
    dump(info,dest)
    print(info)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
