"""X1 offline development prototype. All inputs bounded before last 90 days."""
import os
for key in ('OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[key]='1'
from pathlib import Path
import zipfile
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

R=Path(os.environ.get('X1_RESEARCH','/workspace/btc-v23-trade-desk/research'))
D,MIN,STEP=288,60000,300000
FIRST,TRAIN,END=1765843200000,215*D,275*D
AGE=184*D
UTC=FIRST+STEP*np.arange(1,END+1)

def prefix(path,member,rows):
    # avoid even loading the remaining rows into memory
    with zipfile.ZipFile(R/path) as z, z.open(member+'.npy') as s:
        assert np.lib.format.read_magic(s)==(1,0)
        shape,f,typ=np.lib.format.read_array_header_1_0(s)
        assert not f and typ==np.dtype('<f8') and rows<=shape[0]
        return np.frombuffer(s.read(int(rows*np.prod(shape[1:])*8)),dtype=typ).reshape(rows,*shape[1:])

def read(venue):
    path,width=('binance.bin',10) if venue=='bn' else ('okx.bin',9)
    a=np.fromfile(R/path,'<f8',count=END*width).reshape(END,width)
    assert (a[:,0]+STEP==UTC).all() and np.isfinite(a).all() and (a>0).all()
    o,h,l,c,v,quote=a[:,1:7].T
    assert (l<=np.minimum(o,c)).all() and (np.maximum(o,c)<=h).all()
    assert (l-.01<=quote/v).all() and (quote/v<=h+.01).all()
    if venue=='bn':
        cc,vv,buy=(prefix('minute.npz',k,END) for k in ['c','v','buy'])
        np.testing.assert_allclose(buy.sum(1),a[:,7],atol=1e-7,rtol=0)
        good=np.ones(END,dtype=bool)
    else:
        f=pd.read_csv(R/'shared/w05-absorption/history/minutes.csv.gz',float_precision='round_trip')
        assert np.array_equal(f.t,FIRST+np.arange(AGE*5)*MIN)
        first=f[['trades','first','last','o','h','l','c','sats','buy_sats']].to_numpy(float)
        first[:,7:9]/=1e8
        last=prefix('okx-minute.npz','a',END-AGE)[:,:,:9]
        m=np.concatenate([first.reshape(-1,5,9),last])
        count,start,end,oo,hh,ll,cc,vv,buy=(m[:,:,j] for j in range(9))
        good=np.isfinite(m).all(2)&(count>0)&(end-start+1==count)&(start==np.r_[start[0,0],end.ravel()[:-1]+1].reshape(-1,5))
        good[:AGE]&=f.consecutive.to_numpy().reshape(-1,5)==1
        good&=(ll>0)&(ll<=np.minimum(oo,cc))&(hh>=np.maximum(oo,cc))
        good=good.all(1)&(o==oo[:,0])&(h==hh.max(1))&(l==ll.min(1))
    good&=(np.isfinite(cc)&np.isfinite(vv)&np.isfinite(buy)&(vv>0)&(buy>=0)&(buy<=vv+1e-8)).all(1)
    good&=((cc>=l[:,None])&(cc<=h[:,None])).all(1)&(cc[:,4]==c)&np.isclose(vv.sum(1),v,atol=1e-8,rtol=0)
    print(venue,'quarantined',UTC[~good])
    if venue=='bn': assert good.all()
    bar=pd.DataFrame(dict(c=c,h=h,l=l,v=v,b=np.where(good,buy.sum(1),np.nan),idx=a[:,-2],mark=a[:,-1]))
    mm=pd.Series(np.where(good[:,None],cc,np.nan).ravel(),index=FIRST+MIN*np.arange(1,5*END+1))
    return bar,mm

def innovation(x):
    return (x-x.rolling(96).mean())/x.rolling(96).std().clip(lower=.5)

def design(b):
    c=np.log(b.c)*1e4
    vol=c.diff().abs().rolling(144).mean().clip(lower=1)
    basis=innovation(c-np.log(b.idx)*1e4)
    impulse=(c-np.log(b.mark)*1e4)
    local={'basis':basis.shift(),'impulse':impulse.shift()}
    lag={}
    for n in [1,3,12,36]:
        nvol=b.v.rolling(n).sum()
        p=(2*b.b.rolling(n).sum()/nvol-1).fillna(0)*np.sqrt(n)
        r=c.diff(n)/(vol*np.sqrt(n))
        hi,lo=b.h.rolling(n).max(),b.l.rolling(n).min()
        loc=(2*b.c-lo-hi)/(hi-lo).clip(lower=.1)
        q=np.log(nvol/n/b.v.rolling(144).mean()).clip(-3,3)
        z=basis.rolling(n).mean()
        lag[n]=tuple(x.shift() for x in [r,p,z,q,impulse.rolling(n).mean()])
        for name,x in dict(ret=r,loc=loc,pressure=p.shift(),pressure_q=(p*q).shift(),strength=r*q,level=z.shift()).items():
            local[f'{name}_{n}']=x
    return pd.DataFrame(local),lag

def cross(a,b):
    out={}
    for n in a:
        r,p,z,q,u=a[n]
        rb,pb,zb,qb,ub=b[n]
        diff=(q-qb).clip(-2,2)
        # Sign-symmetric features: if both prices and orderflow invert, each term inverts.
        for key,x in dict(excess=r-rb,flow=p-pb,spread=z-zb,mark=u-ub,
                          flow_vol=(p-pb)*diff,impact_vol=(r-rb)*diff,disperse=(r+rb)*(p-pb).abs(),
                          pressure_gap=(p+pb)*(z-zb).abs(),basis_gap=(z+zb)*(p-pb).abs(),
                          absorb=(p+pb)*(r-rb).abs(),agree=(r+rb)*np.sign(p*pb)).items():
            out[f'{key}_{n}']=x
    return pd.DataFrame(out)

def fit(x,c,h,ix):
    t=np.arange(2*D,TRAIN-1-h//5)
    y=np.sign(c[t+1+h//5]-c[t+1])
    assert t[-1]+1+h//5<TRAIN and ix[0]-t[-1]-1-h//5>=12
    keep=(y!=0)&np.isfinite(y)
    rms=np.sqrt(np.mean(x[t[keep]]**2,axis=0)).clip(1e-9)
    z=(x/rms).clip(-4,4)
    m=LogisticRegression(C=.0001,fit_intercept=False,max_iter=500,tol=1e-10)
    m.fit(z[t[keep]],y[keep])
    assert m.n_iter_.max()<500
    return m.predict_proba(z[ix])[:,1]

def main():
    old=pd.read_csv(R/'shared/v23/t9/early.csv.gz')
    pairs={venue:read(venue) for venue in ['bn','okx']}
    sets={k:design(b) for k,(b,mm) in pairs.items()}
    records=[]
    for venue,other in [('bn','okx'),('okx','bn')]:
        b,mm=pairs[venue]
        local,base=sets[venue]
        xtra=cross(base,sets[other][1])
        X=pd.concat([local,xtra],axis=1)
        assert np.isfinite(X.iloc[2*D:]).all().all()
        # Causality check on cropped histories.
        j=TRAIN+703
        part,ref=design(b.iloc[:j])
        rival=design(pairs[other][0].iloc[:j])[1]
        pd.testing.assert_frame_equal(pd.concat([part,cross(ref,rival)],axis=1),X.iloc[:j])
        ix=np.arange(TRAIN+12,END-13)
        assert len(ix)==17255
        for h in [30,45,60]:
            g=old[(old.venue==venue)&(old.h==h)][['venue','t','h','g2','w']].copy()
            assert (g.t.values==UTC[ix]).all()
            # Last 5m minute close if the whole 5m bucket passes reconciliation.
            c=mm.to_numpy().reshape(-1,5)[:,4]
            g['p0']=fit(local.to_numpy(),c,h,ix)
            g['p1']=fit(X.to_numpy(),c,h,ix)
            g['x0']=np.where(g.p0>=.5,1,-1)
            g['x1']=np.where(g.p1>=.5,1,-1)
            records.append(g)
    out=pd.concat(records)
    assert len(out)==2*3*17255
    out.to_csv('locked.csv.gz',index=False,compression={'method':'gzip','mtime':0})

if __name__=='__main__': main()
