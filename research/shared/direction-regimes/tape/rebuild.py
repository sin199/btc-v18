"""Independent reconstruction. Intentionally has no dependency on prediction/score modules."""
from collections import defaultdict
import csv
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from hashlib import sha256
from io import TextIOWrapper
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
START0=pd.Timestamp('2023-12-01T00:00:00Z').value//10**6
END_TRAIN=pd.Timestamp('2024-11-30T00:00:00Z').value//10**6
TEST0=pd.Timestamp('2024-12-01T00:00:00Z').value//10**6
STEP=28_800_000


def original():
    a=pd.read_csv(ROOT/'locked/calls.csv.gz')
    subset=a[(a.t>=START0)&(a.G_act==1)][['t','G']].set_index('t')
    valid=pd.read_csv(ROOT/'delivery/selection.csv').query('screen==1').set_index('t').direction
    subset['direction']=valid.reindex(subset.index,fill_value=0)
    subset['screen']=(subset.direction!=0).astype(int)
    assert len(subset)==980 and subset.screen.sum()==737 and subset.index.is_monotonic_increasing
    return subset


def seconds(cache,locked,all_times):
    with (locked/'archives.csv').open() as f:
        meta={r['day']:r for r in csv.DictReader(f)}
    with (ROOT/'tape/sources.csv').open() as f:
        source={r['day']:r['sha256'] for r in csv.DictReader(f)}
    pieces=defaultdict(list)
    for ms in all_times:
        begin=datetime.fromtimestamp(ms/1000,timezone.utc)
        end=begin+timedelta(minutes=36)
        while begin<end:
            finish=min(end,begin.replace(hour=0,minute=0)+timedelta(days=1))
            day=str(begin.date())
            pieces[day].append((ms,int(begin.timestamp()),int((finish-begin).total_seconds())))
            begin=finish
    assert set(meta)==set(pieces)==set(source)
    output=defaultdict(list)
    for d,parts in pieces.items():
        m=meta[d]
        arr=np.load(cache/(d+'.npy'),allow_pickle=False)
        assert m['sha256']==source[d] and sha256(arr.tobytes()).hexdigest()==m['seconds_sha256']
        assert int(m['id_gaps'])==0 and int(m['seconds'])==len(arr)
        if m['status']=='ok':
            assert int(m['matched'])==len(arr) and int(m['prints'])==arr[:,7].sum()
        else:
            assert (arr==-1).all()
        offset=0
        for key,first,length in parts:
            data=arr[offset:offset+length]
            used=data[:,0]>0
            np.testing.assert_array_equal(data[used,0]//1000,np.arange(first,first+length)[used])
            assert (data[used,2]>=data[used,1]).all() and (data[used,3]<=data[used,1]).all()
            assert (data[used,2]>=data[used,4]).all() and (data[used,3]<=data[used,4]).all()
            assert ((data[used,5]+data[used,6])>0).all() and (data[used,7]>0).all()
            output[key].append(data)
            offset+=length
        assert offset==len(arr)
    series={k:np.vstack(v) for k,v in output.items()}
    assert all(a.shape==(2160,8) for a in series.values())
    return series


def market(cache,times):
    """Revisit the original monthly ZIPs directly and use exact decimals for fees."""
    needs={int(t)+d*60_000 for t in times for d in (-1,2,5,32,35)}
    events={(int(t)//STEP+1)*STEP for t in times if t%STEP>=STEP-1_800_000}
    marks={t-60_000 for t in events}
    prior,op,mark,rate={},{},{},{}
    with (ROOT/'sources.csv').open() as f:
        index=list(csv.DictReader(f))
    for row in index:
        k,m=row['tag'],row['month']
        if k not in ('perp','mark','fee') or m<'2023-11':
            continue
        zipfile=cache/(k+'-'+m+'.zip')
        assert sha256(zipfile.read_bytes()).hexdigest()==row['sha256']
        with ZipFile(zipfile) as z,z.open(z.namelist()[0]) as p,TextIOWrapper(p) as f:
            for text in f:
                prefix=text.partition(',')[0]
                if not prefix.isdigit():
                    continue
                ms=int(prefix)
                if k=='perp' and ms in needs:
                    v=text.split(',')
                    if Decimal(v[5])>0:
                        prior[ms]=int(Decimal(v[4])*100)
                        op[ms]=int(Decimal(v[1])*100)
                if k=='mark' and ms in marks:
                    mark[ms+60_000]=Decimal(text.split(',')[4])
                if k=='fee':
                    event=round(ms/STEP)*STEP
                    if event in events:
                        assert abs(ms-event)<1001
                        rate[event]=Decimal(text.split(',')[2])
    assert events==set(rate) and all(t-60000 in prior for t in times)
    return prior,op,{t:float(mark[t]*rate[t]) if t in mark else np.nan for t in events}


def quote(bars,index):
    xx=bars[index:index+10]
    assert len(xx)==10
    if min(xx[:,0])<0:
        return 0,0
    for z in xx:
        if z[7]>0:
            return int(z[0]),int(z[1])
    return 0,0


def fit_again(x,y):
    v=np.column_stack((np.ones(len(x)),x))
    diag=np.diag([0]+[10]*x.shape[1])
    b=np.zeros(v.shape[1])
    for j in range(80):
        p=1/(1+np.exp(-v@b))
        g=v.T@(p-y)+diag@b
        delta=np.linalg.solve(v.T@((p*(1-p))[:,None]*v)+diag,g)
        b=b-delta
        if max(abs(delta))<1e-12:
            return b
    raise ValueError('failed independent Newton check')


def verify_fit(folder,signals,paths,previous):
    source=pd.read_csv(folder/'inputs.csv').set_index('t')
    trained=pd.read_csv(folder/'train.csv').set_index('t')
    decisions=pd.read_csv(folder/'calls.csv').set_index('t')
    w=json.loads((folder/'weights.json').read_text())
    assert list(source.index)==list(signals.index)
    assert list(decisions.index)==list(signals.index[signals.index>=TEST0])
    design=[]
    fitted=[]
    for t,row in signals.iterrows():
        x=paths[t]
        u=source.loc[t]
        assert u.G==row.G and u.screen==row.screen and u.direction==row.direction
        a,b=x[:60],x[60:90]
        prior=previous[t-60_000]
        assert u.previous==prior
        usable=(a[:,7].max()>0 and b[:,7].max()>0 and x[:90,0].min()>=0)
        assert usable==bool(u.ready)
        if usable:
            p,q=[int(k[k[:,7]>0,4][-1]) for k in (a,b)]
            assert p==u.close60 and q==u.close90
            for part,z in [(a,'60'),(b,'30')]:
                assert sum(part[:,5])==u['buy'+z] and sum(part[:,6])==u['sell'+z]
            ratios=[2*part[:,5].sum()/part[:,5:7].sum()-1 for part in (a,b)]
            design.append([row.G/100000000,np.sign(row.G),1e4*(q/prior-1),1e4*(q/p-1),*ratios])
        else:
            design.append([0.]*6)
        if usable and t+2140000<=END_TRAIN:
            pairs=[quote(x,i) for i in [150,1950,330,2130]]
            if min(z[0] for z in pairs)>0:
                rec=trained.loc[t]
                assert pairs[-1][0]<END_TRAIN
                for (timestamp,price),i in zip(pairs,[150,1950,330,2130]):
                    assert timestamp==rec['ms'+str(i)] and price==rec['p'+str(i)]
                change=[np.sign(pairs[i+1][1]-pairs[i][1]) for i in [0,2]]
                assert rec.up==int(min(change)>0) and rec.down==int(max(change)<0)
                fitted.append(t)
    assert list(trained.index)==fitted and len(fitted)==w['training']
    ix=signals.index.get_indexer(fitted)
    post=signals.index.get_indexer(decisions.index)
    pred=decisions
    np.testing.assert_array_equal(pred[['G','direction','screen','ready']],source.loc[pred.index,['G','direction','screen','ready']])
    follow=np.where(pred.ready,np.sign(source.loc[pred.index,'close90']-source.loc[pred.index,'previous']),0)
    for k,v in [('follow',follow),('fade',-follow),('up',np.ones(len(post))),('down',-np.ones(len(post)))]:
        np.testing.assert_array_equal(pred[k],v)
    checks={}
    for k,n in [('C',4),('F',6)]:
        m=np.array(design)[:,:n]
        mu=m[ix].mean(axis=0)
        sd=np.sqrt(((m[ix]-mu)**2).mean(axis=0))
        sd[sd==0]=1
        np.testing.assert_allclose(w[k]['mean'],mu,atol=1e-9)
        np.testing.assert_allclose(w[k]['sd'],sd,atol=1e-9)
        z=(m-mu)/sd
        new=np.stack([fit_again(z[ix],trained[target].values) for target in ('up','down')])
        published=np.array(w[k]['coef'])
        error=float(abs(published-new).max())
        assert error<1e-5,error
        def projected(coeff):
            probs=1/(1+np.exp(-(np.c_[np.ones(len(post)),z[post]]@coeff.T)))
            return np.where(pred.ready,np.round(1e8*(probs[:,0]-probs[:,1])),0)
        base=projected(published)
        assert max(abs(base-pred[k]))<=1
        np.testing.assert_array_equal(np.sign(base),np.sign(pred[k]))
        candidate=projected(new)
        checks[k]=dict(max_coefficient_gap=error,sign_changes=int(np.sum(np.sign(candidate)!=np.sign(pred[k]))))
    return dict(fits=4,train=len(fitted),test=len(post),newton=checks),pred
