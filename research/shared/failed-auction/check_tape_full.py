"""Audit all five-minute histories and target brackets from the saved public data slices.

This reader only shares the independently checked monthly reader. It does not use
the production slice, selection or quote functions. It never emits new decisions.
"""
from collections import Counter, defaultdict
from decimal import Decimal
from functools import lru_cache
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile
import csv
import json
import sys
import numpy as np
import pandas as pd

from check_inputs import ROOT, M, series, utc

DAY=1440*M
START=utc('2021-11-01')
CUT=utc('2025-12-01')
FIELDS=['open','high','low','close','volume','buy']
RULES=['RX','RI','BX','BI']


def read_day(folder,info,requests):
    assert len(info)==365 and info.day.is_unique and (info.first_id.to_numpy()[1:]>info.last_id.to_numpy()[:-1]).all()
    @lru_cache(maxsize=2)
    def fetch(day):
        r=info.iloc[day-CUT//DAY]
        assert utc(r.day)==day*DAY
        with np.load(folder/(r.day+'.npz'),allow_pickle=False) as z:
            a=z['ticks']
            assert len(a)==r.saved and sha256(a.tobytes()).hexdigest()==r.slice_sha256
            assert (np.diff(a[:,0])>0).all() and (np.diff(a[:,1])>=0).all()
            assert len(requests[day])==r.requested
            np.testing.assert_array_equal(z['times'],sorted(requests[day]))
        assert r.first_id<=a[0,0]<=a[-1,0]<=r.last_id
        assert (abs(a[:,4])==1).all() and (a[:,2:4]>0).all()
        # Every print must lie in the precommitted minute mask.
        valid=np.zeros(1440,bool)
        valid[(np.array(sorted(requests[day]))-day*DAY)//M]=True
        assert day*DAY<=a[0,1]<=a[-1,1]<(day+1)*DAY
        assert valid[(a[:,1]-day*DAY)//M].all()
        return a
    return fetch


def sample_days(cache,info):
    rows=[]
    for key in ['2025-12-01','2026-10-27']:
        r=info.loc[info.day==key].iloc[0]
        archive=cache/'individual'/Path(r.url).name
        assert sha256(archive.read_bytes()).hexdigest()==r.sha256
        with np.load(cache/'fills'/(key+'.npz'),allow_pickle=False) as src:
            ref=src['ticks']
            needs=set(src['times']//M)
        i=n=gaps=0
        prev=None
        with ZipFile(archive) as zipfile:
            with zipfile.open(archive.stem+'.csv') as stream:
                table=csv.reader(TextIOWrapper(stream,encoding='ascii'))
                assert next(table)==['id','price','qty','quote_qty','time','is_buyer_maker']
                for fields in table:
                    n+=1
                    k=int(fields[0])
                    if prev is not None:
                        assert prev<k
                        gaps+=k!=prev+1
                    prev=k
                    t=int(fields[4])
                    if t//M not in needs:
                        continue
                    px=Decimal(fields[1])*100
                    qty=Decimal(fields[2])*1000000
                    sign={'true':-1,'false':1}[fields[5].lower()]
                    assert ref[i].tolist()==[k,t,px,qty,sign]
                    i+=1
        assert i==len(ref)==r.saved and n==r.rows and gaps==r.day_id_gaps
        rows.append(dict(day=key,scanned=n,selected=i,gaps=gaps))
    return rows


def window(fetch,a,b):
    day=a//DAY
    if day!=(b-1)//DAY:
        return np.vstack([window(fetch,a,(day+1)*DAY),window(fetch,(day+1)*DAY,b)])
    all_ticks=fetch(day)
    i,j=np.searchsorted(all_ticks[:,1],[a,b])
    return all_ticks[i:j]


def bar(x):
    price=x[:,2]
    vol=x[:,3].sum()
    return np.array([price[0],price.max(),price.min(),price[-1],vol,(vol+x[:,4]@x[:,3])//2])


def inspect_tape(f,t,candles,detail,source):
    tape=window(f,t-5*M,t)
    index=(t-START)//M
    bars=candles[index-5:index]
    target=np.rint(bars[:,[1,2,3,4,5,7]]*[100,100,100,100,10**6,10**6]).astype('int64')
    whole=target.sum(axis=0)
    whole[:4]=[target[0,0],target[:,1].max(),target[:,2].min(),target[-1,3]]
    slots=(tape[:,1]-(t-5*M))//M
    errors=np.zeros((6,8),dtype='int64')
    for i in range(6):
        data=tape[slots==i] if i<5 else tape
        if len(data):
            delta=bar(data)-(target[i] if i<5 else whole)
            errors[i]=[0,int(any(delta)),*delta]
        else:
            errors[i,:2]=1
    assert np.array_equal(errors,detail),(t,source)
    jumps=np.diff(tape[:,0])-1
    assert (jumps>=0).all()
    meta=dict(bars_bad=errors[:5,1].sum(),missing=errors[:5,0].sum(),whole_bad=errors[5,1],
              id_skips=jumps.sum(),id_gaps=np.count_nonzero(jumps),
              first_id=tape[0,0] if len(tape) else -1,last_id=tape[-1,0] if len(tape) else -1)
    for k,v in enumerate(FIELDS):
        meta[v+'_diffs']=np.count_nonzero(errors[:5,k+2])
    return tape,meta


def verify_selection(r,tape,ready,strict,last):
    assert r.raw_valid==ready and r.raw_strict==strict
    simple=active=False
    if ready:
        qty=tape[:,3]
        price=tape[:,2]
        away=(r.level_cents-price)*r.side>0
        early=tape[:,1]<r.t-2*M
        final=tape[:,1]>=r.t-M
        taker=away&early&(tape[:,4]==-r.side)
        cash=int(price[taker]@qty[taker])
        count=int(qty[taker].sum())
        a,b,c,d=map(int,[qty[early].sum(),qty[early&away].sum(),qty[final].sum(),qty[final&away].sum()])
        close=int(price[-1])
        assert (a,b,c,d,count,cash,close)==(r.early_total,r.early_out,r.last_total,r.last_out,
                                            r.early_active,r.early_cash,r.close_cents)
        simple=(10*b>=a and d<c-d and (close-r.level_cents)*r.side>0)
        active=simple and count>b-count and r.side*(close*count-cash)*2000>=cash
    for tag in RULES:
        eligible=(active if tag.endswith('X') else simple) and (strict or tag.startswith('B'))
        assert getattr(r,tag+'_ok')==int(eligible)
        if eligible and r.t-last[tag]>=60*M:
            last[tag]=r.t
        assert getattr(r,tag)==int(r.t==last[tag])


def verify_due(f,r,perp):
    minute=r.due//M*M
    tape=window(f,minute,minute+M)
    # Strict predecessor and first print equal to or after the requested time.
    prev=tape[tape[:,1]<r.due]
    after=tape[tape[:,1]>=r.due]
    a=prev[-1,:3].tolist() if len(prev) else [-1]*3
    b=after[0,:3].tolist() if len(after) else [-1]*3
    assert a+b==[r.prev_id,r.prev_ms,r.prev_cents,r.trade_id,r.ms,r.cents]
    p=perp[(minute-START)//M]
    if not len(prev) or not len(after):
        reason='unbracketed'
    elif a[0]+1!=b[0]:
        reason='gap'
    elif b[1]-r.due>5000:
        reason='late'
    elif p[5]<=0 or b[2]<round(p[3]*100) or b[2]>round(p[2]*100):
        reason='outside'
    else:
        reason='ok'
    assert reason==r.reason
    return reason


def check_arrivals(folder,evidence,times,mark,rates):
    verified=pd.read_csv(ROOT/folder/'arrival.csv.gz')
    assert not verified.duplicated(['t','delay']).any()
    assert len(verified)==len(times)*2
    quotes={r.due:r for r in evidence.itertuples()}
    for row in verified.itertuples():
        assert row.delay in (15,89) and row.t in times
        start=row.t+row.delay*1000
        a,b=quotes[start],quotes[start+30*M]
        assert (a.reason,b.reason)==(row.reason_in,row.reason_out)
        assert (a.ms-a.due,b.ms-b.due)==(row.wait_in,row.wait_out)
        for rec,px in [(a,row.entry),(b,row.exit)]:
            if rec.reason=='ok':
                assert px==rec.cents/100
            else:
                assert np.isnan(px)
        if a.reason!='ok' or b.reason!='ok':
            assert row.sign==row.paid==0 and np.isnan(row.gross) and np.isnan(row.fund)
            continue
        assert row.sign==np.sign(b.cents-a.cents)
        assert abs(row.gross-10000*(b.cents-a.cents)/a.cents)<1e-8
        i,j=np.searchsorted(rates[:,0],[a.ms,b.ms],side='right')
        assert row.paid==j-i
        amount=0
        for k in range(i,j):
            ts,rate=rates[k]
            idx=np.searchsorted(mark[:,0],ts)-1
            assert mark[idx,0]+M==ts
            amount+=mark[idx,1]*rate
        expected=amount*1000000/a.cents
        assert np.isclose(expected,row.fund,atol=1.e-10,rtol=0,equal_nan=True)
    return dict(rows=len(verified),funding=int(verified.paid.sum()),unknown=int(verified.gross.isna().sum()))


def main(cache):
    history=pd.read_csv(ROOT/'reconciled/lock.csv.gz')
    original=pd.read_csv(ROOT/'outside.csv')
    calls=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    calls=calls.loc[calls.t>=CUT]
    assert np.array_equal(calls.t,history.t) and np.array_equal(calls.t,original.t)
    assert np.array_equal(calls.level_cents,history.level_cents) and np.array_equal(-calls.s,history.side)
    details=pd.read_csv(ROOT/'reconciled/differences.csv.gz')
    req=defaultdict(set)
    planner=defaultdict(list)
    for item in history.itertuples():
        planner[item.t//DAY].append(item)
        for j in [-5,-4,-3,-2,-1,0,1,30,31]:
            x=item.t+j*M
            req[x//DAY].add(x)
    perp,mark,rates=[series(cache/'raw',tag) for tag in ['perp','mark','fee']]
    expected=sorted({int(t)+1000*lag+j*M for t in calls.t for lag in [15,89] for j in (0,30)})
    results={}
    for source,folder,manifest,out in [('agg','ticks','tick_sources.csv','arrival'),
                                      ('raw','fills','fill_sources.csv','raw_result')]:
        info=pd.read_csv(ROOT/manifest)
        read=read_day(cache/folder,info,req)
        table=details[details.source==source]
        assert np.array_equal(table.t,np.repeat(calls.t,6))
        assert np.array_equal(table.bar,np.tile(np.arange(1,7),len(calls)))
        delta=table[['empty','conflict',*FIELDS]].to_numpy().reshape(-1,6,8)
        proof=pd.read_csv(ROOT/out/'neighbors.csv.gz')
        assert proof.due.tolist()==expected
        by_day=defaultdict(list)
        for r in proof.itertuples():
            by_day[r.due//DAY].append(r)
        counts=Counter()
        last=dict.fromkeys(RULES,0)
        for day in sorted(req):
            for r in planner[day]:
                segment,meta=inspect_tape(read,r.t,perp,delta[r.Index],source)
                for key,value in meta.items():
                    assert getattr(r,source+'_'+key)==value
                ready=meta['bars_bad']==0
                strict=ready and meta['id_gaps']==0
                if source=='agg':
                    assert r.agg_valid==strict and (original.reason.iat[r.Index]=='valid')==strict
                else:
                    verify_selection(r,segment,ready,strict,last)
            for r in by_day[day]:
                counts[verify_due(read,r,perp)]+=1
        assert sum(counts.values())==len(expected)
        outcome=check_arrivals(out,proof,set(calls.t),mark,rates)
        results[source]=dict(daily_archives=len(req),raw_rows=int(info.rows.sum()),saved=int(info.saved.sum()),
                             windows=len(history),differences=len(table),targets=counts,**outcome)
        read.cache_clear()
        print(source,results[source],flush=True)
    results['constituent_samples']=sample_days(cache,info)
    results['selection']={k:int(history[k].sum()) for k in RULES}
    return results


if __name__=='__main__':
    assert __debug__
    result=main(Path(sys.argv[1]))
    with Path(sys.argv[2]).open('x') as fp:
        print(json.dumps(result,sort_keys=True,indent=2),file=fp)
