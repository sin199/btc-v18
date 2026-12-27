"""Independent reconstruction of receipt prices, first passage, funding and missed-wave inputs."""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..audit_clock import MS, DAY, LO, CUT, exact, raw_rows, check
from ..files import HERE, dump, require_files

PERIOD=8*60*MS
SEGMENTS=[('early',CUT[0],CUT[4]),('primary',CUT[4],CUT[9]),('recent',CUT[9],CUT[-1])]


def sources(cache):
    a=np.zeros(((CUT[-1]-LO)//MS,7),np.int64)
    mark={}
    rate={}
    for tag,r in raw_rows(cache,['perp','mark','fee']):
        t=int(r[0])
        if tag=='fee':
            b=(t+PERIOD//2)//PERIOD*PERIOD
            check(b not in rate and abs(t-b)<=1000 and int(r[1])==8,'funding boundary')
            rate[b]=(t,Decimal(r[2]))
        elif tag=='mark':
            if (t+MS)%PERIOD==0:
                check(t+MS not in mark,'duplicate mark')
                mark[t+MS]=Decimal(r[4])
        else:
            i=(t-LO)//MS
            check(LO+i*MS==t and a[i,0]==0,'UTC minute')
            a[i]=[*[exact(v,100) for v in r[1:5]],exact(r[5],1000),exact(r[9],1000),int(r[8])]
    check(np.min(a[:,0])>0 and len(rate)==len(range(LO,CUT[-1],PERIOD)),'monthly coverage')
    return a,mark,rate


def reference_waves(m):
    # Scan through each window, then accept the earliest unblocked first-touch minute.
    keep=[]
    for label,begin,end in SEGMENTS:
        by_time={}
        for j in range((begin-LO)//MS,(end-LO)//MS-30,5):
            close=m[j+30,0]
            p=m[j,0]
            if 500*abs(close-p)<p or not m[j:j+31,4].all():
                continue
            for q in range(j,j+30):
                hi,lo=m[q,1:3]
                up=(hi-p)*500>=p
                dn=(p-lo)*500>=p
                if not up and not dn:
                    continue
                if q-j>=5 and up!=dn and up==(close>p):
                    by_time.setdefault(q,(j,1 if up else -1))
                break
        prior=-100
        for q,(j,s) in sorted(by_time.items()):
            if q-prior>=60:
                keep.append((LO+j*MS,s,LO+q*MS,label))
                prior=q
    regenerated=pd.DataFrame(keep,columns=['anchor','side','touch','window'])
    pd.testing.assert_frame_equal(regenerated,pd.read_csv(HERE/'market/waves.csv.gz'))
    return len(keep)


def rebuild(cache,f,m):
    times=f.t.to_numpy()
    plan=defaultdict(set)
    for t in times:
        for off in range(37):
            at=t+off*MS
            plan[int(at//DAY*DAY)].add(int(at))
    manifests=pd.read_csv(HERE/'days.csv').set_index('date')
    reports=pd.read_csv(HERE/'tape.csv').set_index('date')
    check(len(reports)==len(plan)==len(manifests),'day count')
    data=np.empty((sum(map(len,plan.values())),60,14),np.int64)
    offsets={}
    cur=0
    for day in sorted(plan):
        key=datetime.fromtimestamp(day//1000,timezone.utc).date().isoformat()
        row=reports.loc[key]
        expected=manifests.loc[key]
        seq=sorted(plan[day])
        with np.load(cache/(key+'.npz'),allow_pickle=False) as z:
            x=z['x']
            note=json.loads(str(z['info']))
        n=len(seq)
        check(len(x)==n*60==row.seconds==expected.seconds,'split')
        check(note['sha256']==row.sha256==expected.sha256,'source')
        check(row.seconds_sha==row.decimal_sha==sha256(x.tobytes()).hexdigest(),'per-second digest')
        check(x[:,7].sum()==row.selected and row.backwards==0,'record count')
        view=x.reshape(n,60,14)
        for col in [0,9,11]:
            delta=view[:,:,col]-np.array(seq)[:,None]
            check(((view[:,:,col]==0)|(delta//1000==np.arange(60))).all(),'time alignment')
        data[cur:cur+n]=view
        offsets.update((v,cur+j) for j,v in enumerate(seq))
        cur+=n
    check(cur==len(data),'total')
    # Full-minute reductions independently of the first decoder.
    valid=data[:,:,7]>0
    live=valid.any(1)
    i=np.arange(len(data))
    first=valid.argmax(1)
    last=59-valid[:,::-1].argmax(1)
    floor=np.where(valid,data[:,:,3],np.iinfo('int64').max).min(1)
    bars=np.column_stack([data[i,first,1],data[:,:,2].max(1),np.where(live,floor,0),
                         data[i,last,4],(data[:,:,5]+data[:,:,6]).sum(1),data[:,:,5].sum(1),data[:,:,7].sum(1)])
    ref=np.fromiter(offsets.keys(),np.int64)
    raw=m[(ref-LO)//MS]
    wrong=(bars!=raw).any(1)
    bad=pd.read_csv(HERE/'market/mismatches.csv')
    check(np.array_equal(np.column_stack([ref[wrong],bars[wrong],raw[wrong]]),bad.to_numpy()),'bar discrepancies')
    check(np.array_equal(m[(times-LO)//MS-1,3],f.prior_close),'price control')
    check(all(offsets[t+36*MS]-offsets[t]==36 for t in times),'overlap')
    return data.reshape(-1,14),{t:i*60 for t,i in offsets.items()},len(bad)


def first_side(x,ref):
    if ref<=0:
        return -1,0
    hi=(x[:,2]-ref)*500>=ref
    lo=(ref-x[:,3])*500>=ref
    ids=np.where((hi|lo)&(x[:,7]!=0))[0]
    if not ids.size:
        return -1,0
    a=int(ids[0])
    return a,int(hi[a])-int(lo[a])


def point(x,start,col):
    for j in range(start,start+10):
        if x[j,col]!=0:
            return int(x[j,col]),int(x[j,col+1]),int(x[start:j+1,13].any())
    return 0,0,int(x[start:start+10,13].any())


def price_rows(f,data,ix,marks,rates):
    tested=0
    ledger=pd.read_csv(HERE/'market/quotes.csv.gz',float_precision='round_trip')
    funds=pd.read_csv(HERE/'market/funding.csv',float_precision='round_trip').set_index('t')
    prev=f.set_index('t').prior_close.to_dict()
    check(len(ledger)==4*len(f) and set(ledger.t)==set(prev) and set(ledger.lag)=={180,210,360,390}
          and not ledger.duplicated(['t','lag']).any(),'quote universe')
    fees=set()
    for row in ledger.itertuples(index=False):
        t,d=row.t,row.lag
        x=data[ix[t]:ix[t]+2220]
        for start,col,prefix in [(d,0,'entry'),(d+1800,0,'end'),(d,9,'start_buy'),(d,11,'start_sell'),
                                 (d+1800,9,'finish_buy'),(d+1800,11,'finish_sell')]:
            when,price,jump=point(x,start,col)
            field={ 'entry':'gap_start','end':'gap_end' }.get(prefix,prefix+'_jump')
            check((when,price,jump)==(getattr(row,prefix+'_ms'),getattr(row,prefix),getattr(row,field)),prefix)
            tested+=1
        check(row.pre_sec==first_side(x[:d],prev[t])[0] and
              (row.hit_sec,row.side)==first_side(x[d:1800+d],row.entry),'first hit')
        check(row.gap_path==int(x[:1800+d,13].any()) and row.valid==int(row.entry>0 and row.end>0),'gaps')
        boundary=((t+d*1000)//PERIOD+1)*PERIOD
        needed=boundary<=t+1000*(1800+d)
        check(needed==bool(row.events),'fee needed')
        charge=Decimal(0)
        if needed:
            fees.add(t)
            ms,r=rates[boundary]
            charge=r*marks[boundary]
            ent=funds.loc[t]
            check(ent.boundary==boundary and ent.event_ms==ms and abs(Decimal(str(ent.rate))-r)<Decimal('1e-12')
                  and abs(Decimal(str(ent.mark))-marks[boundary])<Decimal('1e-8'),'rate')
        check(abs(float(charge)-row.funding_usdt)<1e-9,'funding amount')
        if row.valid:
            check(abs(float(charge*10**6/row.entry)-row.carry_bp)<1e-8,'funding fraction')
    check(set(funds.index)==fees,'funding membership')
    return dict(checks=tested,receipts=len(ledger),fees=len(fees))


def run(cache,seconds,out):
    require_files('MARKET','DATES','LOCK','RECEIPTS')
    f=pd.read_csv(HERE/'locked/selected.csv')
    m,mark,rate=sources(cache)
    n=reference_waves(m)
    a,idx,bad=rebuild(seconds,f,m)
    result=price_rows(f,a,idx,mark,rate)
    result.update(reference_waves=n,unique_minutes=len(idx),minute_source_differences=bad)
    dump(result,out)
    print(result)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
