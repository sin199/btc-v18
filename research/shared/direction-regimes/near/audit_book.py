"""Separate decimal / event-stream check. Also produces the registered continuity flags."""
import csv
from collections import deque
from datetime import datetime, timezone
from decimal import Decimal
from io import TextIOWrapper
from math import fsum
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
import pandas as pd
from near.archive import HERE, check, inventory, fingerprint


def midnight(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())


FIRST = midnight('2026-01-01')
GAP = midnight('2026-05-31')


def records(path):
    with ZipFile(path) as z:
        with z.open(z.namelist()[0]) as by:
            table = csv.reader(TextIOWrapper(by, encoding='ascii'))
            next(table)
            yield from table


def integer(val, scale):
    x = Decimal(val)*scale
    check(int(x) == x, 'scale')
    return int(x)


def read_bars(cache):
    data = []
    for name,day,_,pin in inventory():
        if name!='perp':
            continue
        path=cache/(name+'-'+day+'.zip')
        check(fingerprint(path)==pin,day)
        for row in records(path):
            check(int(row[0])==1000*(FIRST+60*len(data)), 'non-contiguous clock')
            data.append([integer(v,100) for v in row[1:5]]+
                        [integer(row[5],1000),integer(row[9],1000),int(row[8])])
    return np.array(data,dtype=np.int64)


def stale(history,at,bid,ask):
    if history and at-history[-1][0]>90:
        history.clear()
    history.append((at,bid,ask))
    if len(history)<10:
        return False,False
    u,v = [len({v[j] for v in history}) for j in [1,2]]
    return u==1 and v>=4,v==1 and u>=4


def inside(cents_low,cents_high,near_bid,near_ask):
    # depth and notional share a decimal scale. Use integer cross-products.
    bq,bn=near_bid
    aq,an=near_ask
    return (int(cents_low)*9975*bq <= bn*1000000 <= int(cents_high)*10005*bq and
            int(cents_low)*9995*aq <= an*1000000 <= int(cents_high)*10025*aq)


def levels(path,day):
    # Rows for other radii still create a timestamp, including when a side is missing.
    groups={}
    count=0
    tags={'-1':0,'-1.00':0,'-0.20':1,'-0.2':1,'0.20':2,'0.2':2,'1':3,'1.00':3}
    if path is None:
        return count,groups
    for key,radius,q,v in records(path):
        count+=1
        if key not in groups:
            check(key[:10]==day and len(key)==19,day)
            groups[key]=[[],[],[],[]]
        if radius in tags:
            groups[key][tags[radius]].append((integer(q,10**8),integer(v,10**8)))
    return count,groups


def snapshots(cache,minutes,folder):
    history=deque(maxlen=10)
    runs=[]
    blocks=[]
    extra=[]
    for name,day,_,pin in inventory():
        if name!='book':
            continue
        path=cache/(name+'-'+day+'.zip')
        if pin:
            check(fingerprint(path)==pin,day)
        else:
            check(not path.exists(),'missing date has file')
        count,bins=levels(path if pin else None,day)
        kept=[]
        stats=dict(missing=int(not pin),day=day,rows=count,stamps=len(bins),has_near=0,
                   absent_or_duplicate=0,numeric=0,nesting=0,ordering=0,complete=0)
        flag=dict(day=day,stale_buy=0,stale_sell=0,stale_included=0,outside_included=0,
                  first_near='',last_near='')
        start=midnight(day)
        for label,cell in sorted(bins.items()):
            t=start+int(label[11:13])*3600+int(label[14:16])*60+int(label[17:19])
            if cell[1] and cell[2]:
                stats['has_near']+=1
                if not flag['first_near']:
                    flag['first_near']=label
                flag['last_near']=label
            if len(cell[1])==len(cell[2])==1:
                buy,sell=stale(history,t,cell[1][0],cell[2][0])
                flag['stale_buy']+=int(buy)
                flag['stale_sell']+=int(sell)
            else:
                history.clear()
                buy=sell=False
            if any(len(group)!=1 for group in cell):
                stats['absent_or_duplicate']+=1
                continue
            a,b,c,d=[group[0] for group in cell]
            if min(*a,*b,*c,*d)<=0:
                stats['numeric']+=1
                continue
            if any(a[i]<b[i] or d[i]<c[i] for i in [0,1]):
                stats['nesting']+=1
                continue
            if not (a[1]*b[0]<=b[1]*a[0] and b[1]*c[0]<c[1]*b[0] and c[1]*d[0]<=d[1]*c[0]):
                stats['ordering']+=1
                continue
            stats['complete']+=1
            high,low=minutes[(t-FIRST)//60,1:3]
            bad = not inside(low,high,b,c)
            flag['stale_included']+=int(buy or sell)
            flag['outside_included']+=int(bad)
            kept.append([t,(a[0]-d[0])/(a[0]+d[0]),(b[0]-c[0])/(b[0]+c[0]),
                         (a[1]/a[0]+d[1]/d[0])/2,(b[1]/b[0]+c[1]/c[0])/2,buy or sell,bad])
        blocks.append(np.asarray(kept,dtype=float).reshape(-1,7))
        runs.append(stats)
        extra.append(flag)
    pd.testing.assert_frame_equal(pd.DataFrame(runs),pd.read_csv(HERE/'inputs/days.csv'))
    pd.DataFrame(extra).to_csv(folder/'health_days.csv',index=False)
    return np.vstack(blocks)


def details(stamps,t):
    a,b,c=stamps[:,0].searchsorted([t-120,t,t+60])
    old,new=stamps[a:b],stamps[b:c]
    def mean(x,j):
        return fsum(x[:,j])/len(x) if len(x) else float('nan')
    wide,near=mean(new,1),mean(new,2)
    delta=near-wide
    last=int(new[-1,0])-t if len(new) else -1
    prev=mean(old,1)
    return dict(ok=int(len(old)>=2 and last>=15),n_prior=len(old),n_now=len(new),last_s=last,
                i=wide,di=wide-prev,direct=near,mid=mean(new,3),extra=delta,
                dextra=delta-(mean(old,2)-prev),tilt=(mean(new,4)/mean(new,3)-1)*10000,
                stale=int(stamps[a:c,5].any()),outside=int(stamps[a:c,6].any()))


def verify(stamps,minutes,t):
    now=details(stamps,t)
    past=details(stamps,t-86400)
    now.update({'y_'+k:past[k] for k in ['ok','n_prior','n_now','last_s','extra','dextra','tilt']})
    j=(t-FIRST)//60
    a=minutes[j-15:j]
    b=minutes[j]
    low=min(a[-10:,2])
    quiet=int(10000*(max(a[-10:,1])-low)<=20*low)
    now.update(t=t*1000,quiet=quiet,valid=quiet*now['ok']*past['ok'],prior_close=a[-1,3],
               now_close=b[3],loc=10000*(now.pop('mid')*100/b[3]-1),
               move15=10000*(a[-1,3]-a[0,0])/a[0,0],flow15=(2*sum(a[:,5])-sum(a[:,4]))/sum(a[:,4]),
               move1=10000*(b[3]-b[0])/b[0],flow1=(2*b[5]-b[4])/b[4])
    return now


def review(cache,out):
    out.mkdir()
    minutes=read_bars(cache)
    stamps=snapshots(cache,minutes,out)
    print('accepted raw snapshots',len(stamps),flush=True)
    for kind in ['core','new']:
        base=pd.read_csv(HERE/'inputs'/(kind+'.csv.gz'))
        chk=pd.DataFrame(verify(stamps,minutes,t//1000) for t in base.t)
        for k in chk.columns:
            if k not in ('outside','stale'):
                np.testing.assert_allclose(chk[k],base[k],atol=2e-10,rtol=1e-12,equal_nan=True,err_msg=k)
        labels=pd.read_csv(HERE/'inputs'/(kind+'_train.csv.gz'))
        train=chk[(chk.valid==1)&(chk.t<=1000*(GAP-37*60))]
        check(labels.t.tolist()==train.t.tolist(), 'label cohort')
        for r in labels.itertuples():
            i=(r.t//1000-FIRST)//60
            changes=[int(minutes[i+k+30,0])-int(minutes[i+k,0]) for k in (3,6)]
            check(r.up==int(min(changes)>0) and r.down==int(max(changes)<0),'train direction')
        flags=chk[['t','stale','outside']].copy()
        flags['healthy']=((chk.ok==1)&(chk.stale==0)&(chk.outside==0)).astype(int)
        flags.to_csv(out/(kind+'.csv.gz'),index=False,compression=dict(method='gzip',mtime=0))
        print(kind,len(chk),'windows verified',len(train),'training labels verified',flush=True)


if __name__=='__main__':
    review(*map(Path,sys.argv[1:]))
