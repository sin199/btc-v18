"""Independent time scans, L2 optimality checks and score thresholds. No training imports."""
from pathlib import Path
import argparse
import json
import math

from feed import HERE, PREV, SCALE, D, H, END, WINDOWS, SIDES, check, pinned, verify, np, pd, bars, minute, inputs
from verify_basis import raw_row


def scan(m,idx,offset,delay):
    # One vector per minute instead of a window matrix. Ratios compared in tick units.
    start=(idx+1)*5
    ref=m[start+offset,0] if offset else m[start-1,3]
    ref=ref.astype('int64')
    first=np.full(len(idx),-1)
    touch=np.zeros_like(first)
    side=np.zeros_like(first)
    close=np.zeros_like(first)
    for j in range(offset,60):
        pos=start+j
        up=(m[pos,1]-ref)*10000>=25*ref
        dn=(ref-m[pos,2])*10000>=25*ref
        take=(first<0)&(up|dn)
        first[take]=j
        touch[take]=up[take].astype(int)-dn[take].astype(int)
        if (j+1)%5==0:
            gap=m[pos,3]-ref
            new=(side==0)&(abs(gap)*10000>=35*ref)
            side[new]=np.sign(gap[new])
            close[new]=(j+1)//5
    valid=(first*60>=600+max(offset*60,delay))&(touch==side)
    return np.where(valid,side,0),first,touch,side,close


def coarse(b,idx):
    ref=b.close.to_numpy()[idx]
    touch=np.zeros(len(idx),int)
    first=np.zeros(len(idx),int)
    close=np.zeros(len(idx),int)
    for j in range(1,H+1):
        hi=b.high.to_numpy()[idx+j]-ref>=.0025*ref-1e-8
        lo=ref-b.low.to_numpy()[idx+j]>=.0025*ref-1e-8
        take=(first==0)&(hi|lo)
        first[take]=j
        touch[take]=hi[take].astype(int)-lo[take].astype(int)
        gap=b.close.to_numpy()[idx+j]-ref
        take=(close==0)&(np.abs(gap)>=.0035*ref-1e-8)
        close[take]=np.sign(gap[take])
    return np.where((first>=4)&(close==touch),close,0)


def quantile(a):
    a=sorted(a)
    position=.30*(len(a)-1)
    j=int(position)
    return a[j]+(position-j)*(a[j+1]-a[j])


def audit(k,f,history):
    b=bars(k)
    z=minute(k,b)
    cutoff=max(json.loads(p.read_text())['start'] for p in (HERE/'weights').glob(k+'-*.json'))-60*D
    idx=np.arange(cutoff-H)
    first=scan(z,idx,0,15)[0]
    second=scan(z,idx,1,15)[0]
    y=np.where(first==second,first,0)
    old=coarse(b,idx)
    bad=pd.read_csv(HERE/'prices/exclusions.csv')
    bad=set(bad[bad.venue==k].idx)|set(np.flatnonzero(b.volume.values<=0))
    excluded=set(i-j for i in bad for j in range(13))
    fields=[f'ret{n}' for n in (1,3,12,36,72,288)]
    fields+=[f'{n}{q}' for q in (3,12,72) for n in ('loc','rms','volume')]+['day_sin','day_cos']
    features=inputs(b)[fields].values
    valid=np.isfinite(features).all(1)
    for i in excluded:
        if i>=0:
            valid[i]=False
    # Verify every feature used in an issued or calibration record via trailing windows.
    for i in history.j.unique():
        vals=raw_row(b,b,i,1)
        assert max(abs(features[i]-np.array([vals[c] for c in fields])))<=1.1e-6
    for name,g in f.groupby('block'):
        m=json.loads((HERE/'weights'/(name+'.json')).read_text())
        year=g.year.iat[0]
        lo=WINDOWS[g.window.iat[0]][0]
        days=g.i//D
        reset=lo+30*((days.min()-lo)//30)
        start=(year-2024)*END+D*reset
        assert days.max()<reset+30 and start==m['start'] and m['fields']==fields
        train=idx[(idx>=start-275*D)&(idx+H<start-60*D)&valid[idx]]
        assert (len(train),train[0],train[-1])==(m['n'],m['first'],m['last'])
        cal=history[(history.year==year)&(history.j>=start-60*D)&(history.j+H<start)]
        assert train[-1]+H<cal.j.min() and cal.j.max()+H<g.j.min()
        mean=features[train].mean(0)
        scale=features[train].std(0)
        np.testing.assert_allclose(mean,m['mean'],atol=1e-8)
        np.testing.assert_allclose(scale,m['scale'],atol=1e-8)
        coef=np.array(m['coef'])
        def x(ix):
            return np.maximum(-5,np.minimum(5,(features[ix]-mean)/scale))
        def rates(ix):
            return 1/(1+np.exp(-x(ix)@coef.T-np.array(m['bias'])))
        truth=np.stack([y[train]==a for a in [1,-1,0]]+[old[train]==s for s in [1,-1]],axis=1)
        assert truth.sum(0).tolist()==m['counts']
        residual=rates(train)-truth
        grad=(residual.T@x(train)+coef/.005)/len(train)
        err=max(np.max(np.abs(grad)),np.max(np.abs(residual.mean(0))))
        assert err<1e-6,(name,err)
        qc=rates(cal.j.values)[:,:3]
        dominant=qc[:,0]>qc[:,1]
        strength=np.max(qc[:,:2],axis=1)/qc.sum(1)
        cuts=[quantile(a if len(a)>=20 else strength) for a in (strength[dominant],strength[~dominant])]
        np.testing.assert_allclose(cuts,m['cuts'],rtol=0,atol=1e-9)
        q=rates(g.j.values)
        probs=q[:,:3]/q[:,:3].sum(1)[:,None]
        np.testing.assert_allclose(probs,g[['up','down','other']],atol=1e-9,rtol=0)
        new=np.where(q[:,0]>q[:,1],1,-1)
        limits=np.where(new==1,*cuts)
        np.testing.assert_allclose(g.cut,limits,atol=1e-9,rtol=0)
        np.testing.assert_array_equal(g['all'],new)
        np.testing.assert_array_equal(g.fresh,np.where(q[:,3]>q[:,4],1,-1))
        np.testing.assert_array_equal(g['select'],new*(np.max(probs[:,:2],axis=1)>=limits))
        yield dict(block=name,train=len(train),cal=len(cal),test=len(g),grad_max=round(float(err),11))


def run(out):
    pinned()
    for tag in ('FEED','WEIGHTS','CALLS'):
        verify(tag)
    calls=pd.read_csv(HERE/'forecasts/calls.csv',float_precision='round_trip')
    context=pd.read_csv(PREV/'forecasts/context.csv')
    old=pd.read_csv(PREV/'forecasts/calls.csv')
    fields=['venue','t','i','year','window','hour','long','short','v23','price']
    order=lambda f:f[fields].sort_values(['venue','t']).reset_index(drop=True)
    pd.testing.assert_frame_equal(order(calls),order(old))
    both=pd.concat([old,context])
    both['j']=both.i+(both.year-2024)*END
    records=[]
    for k,g in calls.groupby('venue'):
        records.extend(audit(k,g,both[both.venue==k]))
    frame=pd.DataFrame(records)
    assert len(frame)==54 and frame.test.sum()==3068
    frame.to_csv(out,mode='x',index=False)
    print('fits',5*len(frame),'maximum normalized gradient',frame.grad_max.max())


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
