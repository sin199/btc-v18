"""Second implementation from raw decimal bars to rolling histories and cooling states."""
import csv
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from near.archive import HERE,pinned,fingerprint,check
from near.audit_book import records,integer
from near.audit_fit import refit,Pool

BASE=HERE/'price'
MS=60000
DAY=1440*MS
FIELDS=['move15','flow15','move1','flow1','move2','flow2']


def epoch(s):
    return int(pd.Timestamp(s,tz='UTC').timestamp()*1000)


LO=epoch('2023-07-01')
BEGIN=epoch('2023-08-01')
BOUND=[epoch(s) for s in ['2023-12-01','2024-06-01','2024-12-01','2025-06-01','2025-12-01','2026-06-01']]


def sources(cache):
    with pinned('sources.csv').open() as f:
        for row in csv.DictReader(f):
            if '2023-07'<=row['month']<='2026-05' and row['tag'] in ['fee','mark','perp']:
                file=cache/(row['tag']+'-'+row['month']+'.zip')
                check(fingerprint(file)==row['sha256'],'raw source')
                yield row['tag'],row['month'],file


def read(cache):
    m=np.zeros(((BOUND[-1]-LO)//MS,6),dtype=np.int64)
    i=0
    for kind,month,path in sources(cache):
        if kind!='perp':
            continue
        for a in records(path):
            start=LO+i*MS
            check(int(a[0])==start and int(a[6])+1==start+MS,'clock')
            m[i,:]=[integer(a[j],100 if j<5 else 1000) for j in (1,2,3,4,5,9)]
            i+=1
    check(i==len(m),'minutes')
    return m


def flow(v,b):
    return 2*b/v-1 if v else 0.


def fields(m):
    rec=[]
    for j in range((BEGIN-LO)//MS+7,len(m)-36,15):
        h=m[j-15:j]
        hi=h[-10:,1].max()
        lo=h[-10:,2].min()
        v,b=h[:,4:].sum(0)
        o,top,bot,c,vol,buy=m[j]
        o2,h2,l2,c2,v2,b2=m[j+1]
        prev=h[-1,3]
        quiet=500*(hi-lo)<=lo
        good=h[:,4].min()>0 and vol>0
        stay=500*max(max(top,h2)-prev,prev-min(bot,l2))<prev
        rec.append((LO+j*MS,prev,int(quiet),int(good),int(v2>0),int(good and v2>0 and stay),
                1.e4*(prev-h[0,0])/h[0,0],flow(v,b),
                1.e4*(c-o)/o,flow(vol,buy),1.e4*(c2-o2)/o2,flow(v2,b2)))
    return pd.DataFrame(rec,columns=['t','prior_close','quiet','before','later','untouched']+FIELDS)


def labels(m,f,start):
    month=pd.Timestamp(start,unit='ms').to_period('M')-4
    left=month.start_time.value//10**6
    z=f[f.quiet.eq(1)&f.before.eq(1)&f.later.eq(1)&f.t.ge(left)&f.t.le(start-DAY-37*MS)]
    y=[]
    for t in z.t:
        i=(t-LO)//MS
        cell=m[[i+3,i+33,i+6,i+36]]
        if cell[:,4].min()<=0:
            continue
        a,b,c,d=cell[:,0]
        y.append((start,t,int(a<b and c<d),int(a>b and c>d)))
    return pd.DataFrame(y,columns=['block','t','up','down'])


def replay(f,train,params):
    """Fit from independent inputs, and separately use serialized inputs to check exact rounded scores."""
    fixed=pd.read_csv(BASE/'inputs/rows.csv.gz',float_precision='round_trip')
    pd.testing.assert_frame_equal(f.iloc[:,:6],fixed.iloc[:,:6])
    np.testing.assert_allclose(f[FIELDS],fixed[FIELDS],atol=5.e-11,rtol=1.e-12)
    gaps=0
    largest=0.
    chosen=[]
    wait={'P':0,'Q':0}
    assignments=pd.read_csv(BASE/'locked/actions.csv.gz').set_index('t')
    check(np.array_equal(assignments.index,f.loc[f.t>=BOUND[0],'t']),'population')
    for a,b in zip(BOUND[:-1],BOUND[1:],strict=True):
        tag=train.loc[train.block==a]
        rows=f.t.isin(tag.t)
        check(f.t[rows].tolist()==tag.t.tolist(),'training times')
        ix=(f.t>=a-30*DAY)&(f.t<b)
        g=f.loc[ix]
        series={}
        for model,cols in [('P',FIELDS[:4]),('J',FIELDS)]:
            par=params[str(a)][model]
            check(par['columns']==cols and par['rows']==len(tag) and par['train_start']==min(tag.t)
                  and par['last_label_close']==max(tag.t)+37*MS-1<a-DAY,'fit timestamps')
            w,sd=refit(f.loc[rows,cols].to_numpy(),tag[['up','down']].to_numpy())
            w0=np.column_stack((par['intercept'],par['coef']))
            largest=max(largest,float(np.abs(w-w0).max()))
            check(largest<1.e-8,'weights')
            avail=(g.before==1)&(g.quiet==1)
            if model=='J':
                avail&=g.later==1
            x=f.loc[ix,cols].to_numpy()
            x0=fixed.loc[ix,cols].to_numpy()
            direction=(x/sd)@(w[0,1:]-w[1,1:])
            serial=(x0/np.array(par['scale']))@(w0[0,1:]-w0[1,1:])
            u=np.rint(1.e8*np.where(avail,direction,0)).astype('int64')
            u0=np.rint(1.e8*np.where(avail,serial,0)).astype('int64')
            check(np.all(np.sign(u)==np.sign(u0)) and np.abs(u-u0).max()<=1,'score rounding')
            check(np.array_equal(u0[g.t>=a],assignments.loc[(assignments.index>=a)&
                                     (assignments.index<b),model]),'published scores')
            gaps+=int((u!=u0).sum())
            series[model]=u
        history=Pool()
        for v,p,j in zip(g.itertuples(),series['P'],series['J'],strict=True):
            n,le=history.add(v.t,p)
            if v.t<a:
                continue
            valid=p!=0 and n>=400 and le*100>=98*n
            same=(j!=0) and (np.sign(j)==np.sign(p))
            p_ok=valid
            q_ok=valid and same and v.untouched==1
            states=[]
            for k,ready in [('P',p_ok),('Q',q_ok)]:
                state=0
                if ready:
                    state=1 if v.t>=wait[k] else -1
                    if state==1:
                        wait[k]=v.t+3600000
                states.append(state)
            reason='sent'
            for cond,label in [(not v.before,'unavailable'),(not v.quiet,'active'),(not p,'zero'),
                  (n<400,'history'),(not valid,'rank'),(not v.later,'late_data'),(not j,'late_zero'),
                  (not same,'disagree'),(not v.untouched,'touched'),(states[1]<0,'cooldown')]:
                if cond:
                    reason=label
                    break
            chosen.append((v.t,a,v.prior_close,v.quiet,v.before,v.later,v.untouched,
                           int(np.sign(j or p)),n,le,*states,reason,int(np.sign(v.move15)),int(np.sign(v.move1))))
    actual=assignments.drop(columns=['P','J']).reset_index()
    independent=pd.DataFrame(chosen,columns=actual.columns)
    pd.testing.assert_frame_equal(independent,actual,check_exact=True)
    sent=assignments[(assignments.P_act==1)|(assignments.Q_act==1)].reset_index()
    pd.testing.assert_frame_equal(sent,pd.read_csv(BASE/'locked/selected.csv'),check_exact=True)
    return dict(max_coefficient_difference=largest,different_rounded_including_warmups=gaps,
                checked_clocks=len(actual),decisions_changed=0,selected=len(sent),fee_free_training=True)


def run(cache,out):
    m=read(cache)
    f=fields(m)
    train=pd.concat([labels(m,f,u) for u in BOUND[:-1]],ignore_index=True)
    pd.testing.assert_frame_equal(train,pd.read_csv(BASE/'inputs/train.csv.gz'),check_exact=True)
    result=replay(f,train,json.loads((BASE/'locked/coefficients.json').read_text()))
    result.update(minutes=len(m),zero_volume=int((m[:,4]==0).sum()),input_rows=len(f),
                  train_rows=len(train),blocks=5,individual_logit_fits=20)
    out.write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    print(result)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
