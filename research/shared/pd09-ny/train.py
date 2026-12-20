"""Train only on 2020-24 NY slices. Test inputs stop at the decision close."""
from pathlib import Path
import sys,subprocess
H=Path(__file__).resolve().parent
P=H.parent/'pd08-timing'
sys.path.insert(0,str(H.parent/'pd07-touch'))
from first import tapes,fit,pd,np
F=300000
FEATURES=['ret60','ret15','position','range','volume','weekend','above_back','below_back']
BASE=['base','trend','reverse','long','short','prior']
ALL=['full']+BASE+['wick']


def check(*files):
    if not __debug__: raise RuntimeError('Assertions required')
    for f in ('INPUTS',*files):
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=H,check=True)


def read(file):
    return pd.read_csv(file,float_precision='round_trip')


def features(b,ms):
    assert b.shape==(16,6) and np.all(b[:,0]==ms+F*np.arange(-16,0))
    if not np.isfinite(b).all() or (b[:,5]<=0).any(): return [np.nan]*8
    _,o,h,l,c,v=b.T
    high,low=max(h[-12:]),min(l[-12:])
    last=c[-1]
    r=np.diff(np.log(c[-13:]))
    norm=np.linalg.norm(r)
    top,bottom=max(h[-15:-3]),min(l[-15:-3])
    return [r.sum()/norm if norm else 0,r[-3:].sum()/norm if norm else 0,
        (last-low)/(high-low) if high>low else 0,(high-low)/last,
        v[-3:].mean()/v[-15:-3].mean(),int(pd.Timestamp(ms,unit='ms').dayofweek>=5),
        int(max(h[-3:])>top>last),int(min(l[-3:])<bottom<last)]


def main(out):
    check()
    assert not out.exists()
    old=read(P/'history-js/primary.csv').query('hour==9 and common==1')
    candles=read(P/'archive/ny.csv.gz').set_index('t',drop=False)
    data=np.array([features(candles.loc[r.decision+F*np.arange(-16,0)].to_numpy(),r.decision) for r in old.itertuples()])
    good=np.isfinite(data).all(1)
    X=data[good]
    y=old.y15.to_numpy()[good]
    last=int(old.decision.max()+12*F)
    assert len(old)==1349 and len(X)>1300
    # Use only identifiers and the existing directional baseline on the recent grid.
    info=read(P/'results/ledger.csv').query('policy=="NY"')[['venue','start','decision_ms','i','touch']]
    temp=[]
    for v,t,b in tapes():
        block=info[(info.venue==v)&(info.start==t)].copy()
        for row in block.itertuples():
            j=row.i
            z=features(b[j-15:j+1],row.decision_ms)
            trend=int(np.sign(b[j,4]-b[j-12,4]))
            temp.append(dict(venue=v,start=t,i=j,decision_ms=row.decision_ms,prior=row.touch,trend=trend,
                             reverse=-trend,long=1,short=-1,**dict(zip(FEATURES,z))))
    calls=pd.DataFrame(temp)
    assert len(calls)==1079 and last<calls.decision_ms.min()
    calls['ready']=np.isfinite(calls[FEATURES]).all(axis=1)
    calls['wick']=(calls.below_back-calls.above_back).fillna(0).astype(int)
    calls.loc[~calls.ready,BASE]=0
    models=[]
    for name,n in [('base',6),('full',8)]:
        mu=X[:,:n].mean(0)
        sd=X[:,:n].std(0)
        sd[sd==0]=1
        def design(x):
            return np.column_stack([np.ones(len(x)),np.clip((x[:,:n]-mu)/sd,-5,5)])
        A=design(X)
        B=design(calls[FEATURES].to_numpy())
        scores=[]
        for side,label in [(1,'up'),(-1,'down')]:
            pos=(y==side).astype(float)
            coef=fit(A,pos)
            calls[name+'_'+label]=B@coef
            scores.append(A@coef)
            models.append(dict(model=name,side=side,n=len(A),positive=int(pos.sum()),last_end=last,
                 bias=coef[0],**dict(zip(FEATURES,coef[1:])),**{'mu_'+k:a for k,a in zip(FEATURES,mu)},
                 **{'sd_'+k:a for k,a in zip(FEATURES,sd)}))
        margin=calls[name+'_up']-calls[name+'_down']
        calls[name]=np.where(~calls.ready,0,np.where(margin==0,calls.reverse,np.sign(margin))).astype(int)
        if name=='full':
            cut=np.median(abs(scores[0]-scores[1]))
            calls['cut']=cut
            calls['keep']=calls.ready&(abs(margin)>=cut)
    out.mkdir()
    pd.DataFrame(models).to_csv(out/'coefficients.csv',index=False)
    calls.to_csv(out/'calls.csv',index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
