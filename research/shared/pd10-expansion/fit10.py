"""PD-10. Only old windows contribute labels or threshold observations."""
from pathlib import Path
import sys,subprocess
import numpy as np
import pandas as pd
from scipy.special import expit
H=Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd03-clock'))
from clock03 import tapes
F=300000
keys=['rv','weekend','compression','flow','depth']


def check(*parts):
    if not __debug__: raise RuntimeError("Enable assertions")
    for part in ['INPUTS',*parts]:
        subprocess.run(['sha256sum','--quiet','-c',part+'.sha256'],cwd=H,check=True)


def read(file):
    return pd.read_csv(H/file,float_precision='round_trip')


def measure(b,t):
    assert len(b)==16 and np.all(b[:,0]==t+np.arange(-16,0)*F) and min(b[:,5])>0
    _,o,h,l,c,v=b.T
    a,z=max(h[-15:-3]),min(l[-15:-3])
    s=int(min(l[-3:])<z<c[-1])-int(max(h[-3:])>a>c[-1])
    returns=np.diff(np.log(c))
    def logrv(x):
        return np.log(max(1e-10,np.linalg.norm(x)))
    return dict(wick=s,rv=logrv(returns[-12:]),weekend=int(pd.Timestamp(t,unit='ms').weekday()>=5),
        compression=logrv(returns[-3:]/np.sqrt(3))-logrv(returns[:-3]/np.sqrt(12)),
        flow=np.log(v[-3:].mean()/v[:-3][-12:].mean()),depth=s*(c[-1]-(z if s==1 else a))/max(a-z,1e-10))


def model(train,test,y):
    mu=train.mean(0)
    sd=train.std(0)
    assert min(sd)>0
    def design(x):
        return np.c_[np.ones(len(x)),np.clip((x-mu)/sd,-5,5)]
    x=design(train)
    beta=np.zeros(x.shape[1])
    reg=np.diag([0]+[.1]*len(mu))
    for _ in range(50):
        p=expit(x@beta)
        g=x.T@(p-y)/len(x)+reg@beta
        if abs(g).max()<1e-12: break
        beta-=np.linalg.solve((x.T*(p*(1-p)))@x/len(x)+reg,g)
    assert abs(g).max()<1e-12
    return expit(design(test)@beta),np.median(p),beta,mu,sd


def main(out):
    check()
    assert not out.exists()
    stamps=read('../pd08-timing/history-js/primary.csv').query('hour==9 and common==1').decision
    archive=read('../pd08-timing/archive/ny.csv.gz').set_index('t',drop=False)
    rows=[]
    for t in stamps:
        x=measure(archive.loc[t+np.arange(-16,0)*F].to_numpy(),t)
        if x['wick']:
            ref=archive.loc[t-F,'c']
            seq=archive.loc[t+np.arange(12)*F,'c']
            rows.append(dict(t=t,**x,hit=int(max(abs(seq/ref-1))>=.005-1e-12)))
    old=pd.DataFrame(rows)
    grid=read('../pd09-ny/frozen/calls.csv').query('wick!=0')
    assert len(grid)==247 and max(stamps)+12*F<grid.decision_ms.min()
    rows=[]
    for v,a,b in tapes():
        for r in grid[(grid.venue==v)&(grid.start==a)].itertuples():
            x=measure(b[r.i-15:r.i+1],r.decision_ms)
            assert x['wick']==r.wick
            rows.append(dict(venue=v,start=a,i=r.i,t=r.decision_ms,trend=r.trend,**x))
    calls=pd.DataFrame(rows)
    params=[]
    for s in [1,-1]:
        sub=old[old.wick==s]
        mask=calls.wick==s
        calls.loc[mask,'rate']=sub.hit.mean()
        for name,cols in [('vol',keys[:1]),('full',keys)]:
            p,cut,w,mu,sd=model(sub[cols].to_numpy(),calls.loc[mask,cols].to_numpy(),sub.hit.to_numpy())
            calls.loc[mask,name]=p
            calls.loc[mask,name+'_send']=(p>=cut).astype(int)
            for f,u,d,k in zip(cols,mu,sd,w[1:]):
                params.append(dict(side=s,n=len(sub),hits=sub.hit.sum(),model=name,cut=cut,bias=w[0],feature=f,mu=u,std=d,weight=k))
    assert len(calls)==247 and not calls.isna().any().any()
    out.mkdir()
    old.to_csv(out/'history.csv',index=False)
    pd.DataFrame(params).to_csv(out/'models.csv',index=False)
    calls.to_csv(out/'calls.csv',index=False)
    print(calls.groupby('wick')[['vol_send','full_send']].sum())


if __name__=='__main__':
    main(Path(sys.argv[1]))
