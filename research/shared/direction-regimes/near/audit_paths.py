"""Rebuild the receipt paths from daily minute keys, without the coalescing or quote modules."""
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from hashlib import sha256
import json
import sys
from zipfile import ZipFile
import numpy as np
import pandas as pd

from near.archive import HERE,check,fingerprint,fetch,verified
from near.audit_book import records

MS=60000
JUNE=1782691200000
FILE='BTCUSDT-1m-2026-06-29.zip'
DAILY='https://data.binance.vision/data/futures/um/daily/markPriceKlines/BTCUSDT/1m/'+FILE
HASH='200e2ef30a86e9f91c011dae30d864f73c8480fddecc73ea227958596f6cd11c'


def complete_copy(cache):
    cache.mkdir(exist_ok=True,parents=True)
    path=cache/FILE
    if not path.exists():
        proof=fetch(DAILY+'.CHECKSUM').decode().split()
        check(proof[0]==HASH and proof[1].lstrip('*')==FILE,'June proof')
        data=fetch(DAILY)
        check(sha256(data).hexdigest()==HASH,'June ZIP')
        path.write_bytes(data)
    check(fingerprint(path)==HASH,'June archive')
    table=list(records(path))
    check([int(v[0]) for v in table]==list(range(JUNE,JUNE+86400000,MS)) and
          all(int(v[6])+1==int(v[0])+MS and Decimal(v[4])>0 for v in table),'day coverage')
    return [(int(v[0]),Decimal(v[4])) for v in table]


def recheck_fees(paths,extra,t):
    rates={}
    mark={}
    for tag,_,path in paths:
        if tag=='mark':
            for row in records(path):
                mark[int(row[0])]=Decimal(row[4])
        elif tag=='fee':
            for row in records(path):
                a=int(row[0])
                k=round(a/28800000)*28800000
                check(abs(a-k)<=1000 and int(row[1])==8 and k not in rates,'invalid settlement')
                rates[k]=Decimal(row[2])
    if extra:
        audit=complete_copy(extra)
        check(not set(mark).intersection(k for k,_ in audit),'unexpected overlap')
        sorted_marks=[v for _,v in sorted(list(mark.items())+audit)]
        check(len(sorted_marks)==480960,'repaired length')
    events={}
    for stamp in t:
        items=[k for k in rates if stamp+180000<k<=stamp+1980000]
        late=[k for k in rates if stamp+360000<k<=stamp+2160000]
        check(items==late and len(items)<=1,'interval timing')
        if items:
            ts=items[0]
            before=ts-MS
            check(before in mark,'required mark missing')
            if extra:
                check(sorted_marks[(before-min(mark))//MS]==mark[before],'independent indexing')
            events[stamp]=rates[ts]*mark[before]
    return events


def recovery(folder,clock,report):
    """Read the overlapping windows by absolute UTC minute, with no interpolation."""
    store={}
    timed={}
    for ms in clock:
        for minute in range(ms//MS,ms//MS+37):
            d=datetime.fromtimestamp(minute*60,timezone.utc).date().isoformat()
            timed.setdefault(d,set()).add(minute)
    frame=pd.read_csv(report)
    check(frame.date.tolist()==sorted(timed),'fresh day layout')
    for record in frame.itertuples():
        path=folder/('perp-'+record.date+'.npy')
        x=np.load(path,allow_pickle=False)
        check(sha256(x.tobytes()).hexdigest()==record.array_sha256,'daily extraction hash')
        minutes=sorted(timed[record.date])
        check(x.shape==(60*len(minutes),14),'minute count')
        for minute,table in zip(minutes,x.reshape(-1,60,14),strict=True):
            store[minute]=table
    for ms in clock:
        yield ms,np.concatenate([store[ms//MS+i] for i in range(37)])


def event_price(x,col,target):
    times=x[x[:,col]>0,col:col+2]
    if not len(times):
        return np.zeros_like(target),np.zeros_like(target)
    k=np.searchsorted(times[:,0],target)
    at=times[np.minimum(k,len(times)-1)]
    use=(k<len(times))&(at[:,0]<target+10000)
    return np.where(use,at[:,0],0),np.where(use,at[:,1],0)


def cross(seconds,reference):
    a=np.where((seconds[:,7]>0)&((seconds[:,2]-reference)*500>=reference))[0]
    b=np.where((seconds[:,7]>0)&((reference-seconds[:,3])*500>=reference))[0]
    if not len(a) and not len(b):
        return -1,0
    up=int(a[0]) if len(a) else len(seconds)
    down=int(b[0]) if len(b) else len(seconds)
    return min(up,down),int(up<down)-int(down<up)


def check_quotes(q,clock,price,folder,records_csv,events,delays,trace=None):
    q=q.set_index(['t','lag'])
    check(q.index.is_unique and len(q)==len(clock)*len(delays),'quote ledger')
    rolling=trace.set_index(['t','lag']) if trace is not None else None
    absent=[]
    slots=0
    for ms,tape in recovery(folder,clock,records_csv):
        bounds=np.array(delays+[d+1800 for d in delays])
        when=ms+bounds*1000
        for tag,col in [('any',0),('buy',9),('sell',11)]:
            ts,px=event_price(tape,col,when)
            for i,d in enumerate(delays):
                row=q.loc[ms,d]
                j=i+len(delays)
                keys=('entry','end') if not col else ('start_'+tag,'finish_'+tag)
                for k,z in zip(keys,[i,j]):
                    check(px[z]==row[k] and ts[z]==row[k+'_ms'],('tick',ms,d,k))
                if tag=='any':
                    check(int(px[i]>0 and px[j]>0)==row.valid,'price availability')
                    start,_=cross(tape[:d],price[ms])
                    check(row.pre_sec==start,'premature touch')
                    if px[i]>0:
                        hit,side=cross(tape[d:d+1800],int(px[i]))
                        check(row.hit_sec==hit and row.side==side,'barrier')
                    fee=events.get(ms,Decimal(0))
                    check(abs(float(fee)-row.funding_usdt)<1.e-9 and row.events==(ms in events),'fees')
                    if px[i] and px[j]:
                        check(abs(float(fee*1000000/Decimal(int(px[i])))-row.carry_bp)<1.e-8,'carry')
        if rolling is not None:
            panel=rolling.loc[ms]
            dt=np.arange(180,361)
            check(np.array_equal(dt,panel.index),'lags')
            for s,offset in [('entry',0),('end',1800)]:
                target=ms+(dt+offset)*1000
                ts,px=event_price(tape,0,target)
                check(np.array_equal(panel[s],px),'swept price')
                check(np.array_equal(panel[s+'_wait_ms'],np.where(ts>0,ts-target,-1)),'swept timestamp')
                absent.extend([[int(ms),int(z),s] for z in dt[ts==0]])
                slots+=len(dt)
    return dict(alerts=len(clock),checks=len(q)*6,settlements=len(events),
                swept_prices=slots,absent=absent)


def run(cache,extra,folder,out):
    paths=verified(cache,['fee','mark'])
    source=pd.concat([pd.read_csv(HERE/'locked/core.csv.gz'),pd.read_csv(HERE/'locked/selected.csv')])
    clock=sorted(source.t)
    price=dict(zip(source.t,source.prior_close,strict=True))
    events=recheck_fees(paths,extra,clock)
    q=pd.read_csv(HERE/'market/anchors.csv.gz')
    movement=pd.read_csv(HERE/'market/all_seconds.csv.gz')
    r=check_quotes(q,clock,price,folder,HERE/'rollup.csv',events,[180,360],movement)
    r.update(independent_daily_rows=1440,raw_sha256=HASH,missing_monthly_marks_used=0)
    out.write_text(json.dumps(r,indent=2,sort_keys=True)+'\n')
    print(r)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
