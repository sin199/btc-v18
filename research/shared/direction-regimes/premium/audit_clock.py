"""Rebuild both feature sets and timers from the original CSV members, without the signal generator."""
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile
import csv
import json
import sys
import numpy as np
import pandas as pd
from near.audit_fit import refit

ROOT=Path(__file__).resolve().parent
MS=60000
DAY=1440*MS
PRICE=['move15','flow15','move1','flow1']
NAMES=['a','b','c']


def check(test, msg):
    if not test:
        raise ArithmeticError(msg)


def epoch(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())*1000


LO=epoch('2021-07-01')
LEFT=epoch('2021-08-01')
CUT=[epoch(s) for s in ['2021-12-01','2022-06-01','2022-12-01','2023-06-01','2023-12-01',
                        '2024-06-01','2024-12-01','2025-06-01','2025-12-01','2026-06-01','2026-12-01']]


def raw_rows(cache,kinds):
    for path in [ROOT.parent/'sources.csv',ROOT/'premium.csv']:
        with path.open() as manifest:
            for row in csv.DictReader(manifest):
                tag,month=row['tag'],row['month']
                if tag not in kinds or not '2021-07'<=month<='2026-11':
                    continue
                src=cache/(tag+'-'+month+'.zip')
                check(sha256(src.read_bytes()).hexdigest()==row['sha256'],month)
                with ZipFile(src) as z, z.open(Path(row['url']).stem+'.csv') as fp:
                    for j,values in enumerate(csv.reader(TextIOWrapper(fp,encoding='ascii'))):
                        if not j and not values[0].isdigit():
                            continue
                        yield tag,values


def exact(v,scale):
    x=Decimal(v)*scale
    n=int(x)
    check(n==x,'decimal precision')
    return n


def parse(cache):
    count=(CUT[-1]-LO)//MS
    k=np.zeros((count,7),dtype=np.int64)
    p=np.full(count,np.nan)
    last={'perp':-1,'premium':-1}
    for tag,r in raw_rows(cache,last):
        stamp=int(r[0])
        i=(stamp-LO)//MS
        check(0<=i<count and i>last[tag] and i*MS+LO==stamp and int(r[6])+1==stamp+MS,'minute')
        last[tag]=i
        if tag=='perp':
            k[i]=[exact(v,100) for v in r[1:5]]+[exact(r[5],1000),exact(r[9],1000),int(r[8])]
        elif int(r[8])>0:
            p[i]=exact(r[4],10**8)
    check(np.all(k[:,0]>0),'price coverage')
    return k,p


def reconstruct(k,p):
    ix=np.arange((LEFT-LO)//MS+7,len(k)-36,15)
    size=k[:,4]
    active=2*k[:,5]-size
    def roll(a,n):
        b=np.r_[0,np.cumsum(a)]
        return b[ix]-b[ix-n]
    def div(x,y):
        return x/np.maximum(y,1)
    quiet=np.array([int(500*(z[:,1].max()-z[:,2].min())<=z[:,2].min())
                    for z in (k[i-10:i] for i in ix)])
    flow=div(roll(active,15),roll(size,15))
    rec=dict(t=LO+MS*ix,prior_close=k[ix-1,3],quiet=quiet,
             before=((size[ix]>0)&(roll(size==0,15)==0))*1,
             move15=10000*(k[ix-1,3]-k[ix-15,0])/k[ix-15,0],flow15=flow,
             move1=10000*(k[ix,3]-k[ix,0])/k[ix,0],flow1=div(active[ix],size[ix]))
    # Integer sums and second moments of the 60 closes, no floating moving window.
    good=np.isfinite(p)
    a=np.nan_to_num(p).astype(np.int64)
    total=np.r_[0,np.cumsum(a)]
    missing=np.r_[0,np.cumsum(~good)]
    # Use local integer products to avoid cancellation from a long prefix sum.
    for delay,prefix in [(0,''),(5,'late_')]:
        j=ix-delay
        ok=(missing[j]==missing[j-60])
        s5=total[j]-total[j-5]
        s60=total[j]-total[j-60]
        x=(5*a[j-1]-s5)/50000
        b=(12*s5-s60)/600000
        squares=sum((a[j-i]**2) for i in range(1,61))
        variance=(60*squares-s60**2)/3600
        check((variance>=0).all() and np.max(abs(a))<49000000,'integer moments')
        z=b/(1+np.sqrt(variance)/10000)
        for key,v in zip(NAMES,[x,b,np.maximum(-3,np.minimum(3,z))*abs(flow)],strict=True):
            rec[prefix+key]=np.where(ok,v,np.nan)
    return pd.DataFrame(rec)


def new_labels(raw,k,b):
    start=(pd.Timestamp(b,unit='ms').to_period('M')-4).start_time.value//1000000
    q=raw[(raw.t>=start)&(raw.t+37*MS<=b-DAY)&(raw.before==1)&(raw.quiet==1)]
    out=[]
    for t in q.t:
        i=(t-LO)//MS
        idx=i+np.array([1,3,33,6,36])
        if k[idx,4].min()>0:
            _,a,x,c,y=k[idx,0]
            out.append((b,t,int(x>a and y>c),int(x<a and y<c)))
    return pd.DataFrame(out,columns=['block','t','up','down'])


def weights(data,labels,params):
    rows=labels.merge(data,on='t',validate='1:1')
    result={}
    error=0.
    for model,extra in [('P',[]),('C',[]),('D',NAMES)]:
        sel=rows if model=='P' else rows[rows.a.notna()]
        values=sel[PRICE+extra].to_numpy(float)
        calc,scale=refit(values,sel[['up','down']].to_numpy(float))
        saved=params[model]
        par=np.column_stack([saved['intercept'],saved['coef']])
        err=max(abs(par-calc).max(),abs(scale-saved['scale']).max(),abs(values.mean(0)-saved['mean']).max())
        check(err<1.e-8,'independent logistic coefficients')
        check(saved['rows']==len(sel) and saved['train_start']==sel.t.min()
              and saved['last_label_close']==sel.t.max()+37*MS-1,'fit dates')
        error=max(error,err)
        result[model]=(calc[0,1:]-calc[1,1:])/scale
    return result,error


def audit(cache,out):
    k,p=parse(cache)
    f=reconstruct(k,p)
    reference=pd.read_csv(ROOT/'inputs/rows.csv.gz',float_precision='round_trip')
    pd.testing.assert_frame_equal(f,reference,rtol=1.e-10,atol=1.e-9)
    stored=pd.read_csv(ROOT/'locked/actions.csv.gz')
    weights_saved=json.loads((ROOT/'locked/weights.json').read_text())
    last={}
    mismatch=0
    maxd=0
    fit_err=0.
    ys=[]
    examined=0
    for n,b in enumerate(CUT[:-1]):
        if n in (0,4,9):
            last={s:0 for s in 'PRMLV'}
        label=new_labels(f,k,b)
        ys.append(label)
        par,err=weights(f,label,weights_saved[str(b)])
        fit_err=max(fit_err,err)
        hi=CUT[n+1]-(37*MS-1 if n in (3,8,9) else 0)
        part=f[(f.t>=b-30*DAY)&(f.t<hi)]
        saved=stored[stored.block==b].reset_index(drop=True)
        want='early' if n<4 else ('recent' if n==9 else 'primary')
        check(saved.window.eq(want).all() and np.array_equal(part.t[part.t>=b],saved.t),'denominator')
        ids=part.t.to_numpy()
        valid=(part.before*part.quiet).to_numpy()>0
        idx=np.flatnonzero(ids>=b)
        for key,col in [('move1','move1'),('move15','move15'),('prior_close','prior_close'),
                        ('quiet','quiet'),('before','before'),('b','b')]:
            raw=part[col].fillna(0).to_numpy()[idx]
            exp=np.sign(raw) if col in ('move1','move15','b') else raw
            check(np.array_equal(exp,saved[key]),'control '+key)
        for col,src in [('ready','b'),('stale_ready','late_b')]:
            check(np.array_equal(part[src].notna().to_numpy()[idx],saved[col]),'presence')
        rawscore={}
        masks={}
        for m,key in [('P','P'),('C','M'),('D','R'),('L','L')]:
            z='D' if m=='L' else m
            cols=PRICE+([('late_' if m=='L' else '')+u for u in NAMES] if z=='D' else [])
            vals=part[cols].to_numpy()@par[z]
            if m!='P':
                vals=np.where(part[('late_' if m=='L' else '')+'a'].isna(),rawscore['P'],vals)
            rawscore[m]=vals
            v=np.round(np.where(valid,vals,0.)*1e8).astype(np.int64)
            diff=abs(v[idx]-saved[m].values)
            check(diff.max()<=1 and np.array_equal(np.sign(v[idx]),np.sign(saved[m])),'model sign')
            mismatch+=int((diff>0).sum())
            maxd=max(maxd,int(diff.max()))
            mag=abs(v)
            ns=np.zeros(len(idx),int)
            ls=ns.copy()
            for j,i in enumerate(idx):
                if mag[i]:
                    sub=mag[max(0,i-30*96):i]
                    ns[j]=np.count_nonzero(sub)
                    ls[j]=ns[j]-np.count_nonzero(sub>mag[i])
            check(np.array_equal(ns,saved[m+'_n']) and np.array_equal(ls,saved[m+'_le']),m+' ranks')
            masks[key]=(ns>=400)&(ls*100>=98*ns)
        masks['V']=masks['P']&((saved.D*1.0*saved.P)>0).to_numpy()
        for policy,eligible in masks.items():
            action=np.zeros(len(saved),int)
            by=action.copy()
            for j in np.flatnonzero(eligible):
                t=int(ids[idx[j]])
                if t-last[policy]>=3600000:
                    action[j]=1
                    last[policy]=t
                else:
                    action[j]=-1
                    by[j]=last[policy]
            check(np.array_equal(action,saved[policy+'_act']) and
                  np.array_equal(by,saved[policy+'_blocked_by']),'timer '+policy)
        examined+=len(saved)
    pd.testing.assert_frame_equal(pd.concat(ys,ignore_index=True),pd.read_csv(ROOT/'inputs/labels.csv.gz'))
    check(examined==len(stored),'unverified clocks')
    keep=stored[[k+'_act' for k in last]].eq(1).any(axis=1)
    pd.testing.assert_frame_equal(stored[keep].reset_index(drop=True),pd.read_csv(ROOT/'locked/selected.csv'))
    result=dict(input_rows=len(f),label_rows=sum(map(len,ys)),decisions=examined,union=int(keep.sum()),
                fits=60,max_parameter_error=fit_err,rounded_differences=mismatch,max_rounding_units=maxd,
                same_direction_rank_and_cooldown=True)
    print(result)
    with out.open('x') as fh:
        json.dump(result,fh,indent=2,sort_keys=True)
        fh.write('\n')


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
