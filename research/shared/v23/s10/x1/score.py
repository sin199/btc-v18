"""Paired development-only X1 metrics. Recompute prices and compare to legacy T9 endpoints."""
from x1 import np,pd,read,MIN,R
from hashlib import sha256
from pathlib import Path

def net(side,p,q,fee=5,friction=2):
    sell=np.where(side>0,q,p)*(1-friction/1e4)
    buy=np.where(side>0,p,q)*(1+friction/1e4)
    return (sell*(1-fee/1e4)-buy*(1+fee/1e4))*1e4/p

def greedy(t,issued,h):
    selected=np.zeros(len(t),bool)
    free=0
    for i in np.flatnonzero(issued):
        if t[i]>=free:
            selected[i]=True
            free=t[i]+h*MIN
    return selected

def ci(t,delta):
    day=(t//86400000)-(t.min()//86400000)
    assert day.max()==59
    sums=np.bincount(day,weights=delta,minlength=60)
    n=np.bincount(day,minlength=60)
    blocks=np.random.default_rng(23101).integers(0,60,(10000,60))
    return np.quantile(sums[blocks].sum(1)/n[blocks].sum(1),[.025,.975])

def metrics(g,p,q,delay,base):
    t=g.t.to_numpy()
    a=g[base].to_numpy()
    b=g.x1.to_numpy()
    p1=g.p1.to_numpy()
    h=g.h.iloc[0]
    active=a!=0
    usable=active&np.isfinite(p)&np.isfinite(q)
    keep=greedy(t,active,h)[usable]
    t,a,b,p,q,p1=[x[usable] for x in (t,a,b,p,q,p1)]
    y=np.sign(q-p)
    old=(y*a>0)
    new=(y*b>0)
    delta=new.astype(int)-old.astype(int)
    x0=g.x0.to_numpy()[usable]
    lower,upper=ci(t,delta)
    lo,hi=ci(t,new.astype(int)-(x0*y>0))
    pnl=net(b,p,q)
    best=net(np.where(y>0,1,-1),p,q)
    return dict(venue=g.venue.iloc[0],h=h,delay=delay,base=base,n=len(t),missing=active.sum()-len(t),
           coverage=active.mean(),old_correct=old.sum(),new_correct=new.sum(),corrected=(delta>0).sum(),
           damaged=(delta<0).sum(),gain=delta.sum(),old_acc=old.mean(),new_acc=new.mean(),
           old_net=net(a,p,q).mean(),new_net=pnl.mean(),new_stress=net(b,p,q,10,5).mean(),
           oracle_net=best.mean(),oracle_win=(best>0).mean(),
           new_up_recall=(b[y>0]>0).mean(),new_down_recall=(b[y<0]<0).mean(),up_share=(b>0).mean(),
           event_n=keep.sum(),event_old=old[keep].mean(),event_new=new[keep].mean(),
           event_gain=delta[keep].sum(),event_net=pnl[keep].mean(),
           delta_lo=lower,delta_hi=upper,x0_acc=(x0*y>0).mean(),x0_lo=lo,x0_hi=hi,
           brier=np.mean((p1[y!=0]-(y[y!=0]>0))**2),p70=(np.abs(p1-.5)>=.20).sum())

def run():
    for row in Path('pre-score.sha256').read_text().splitlines():
        expected,path=row.split()
        assert sha256(Path(path).read_bytes()).hexdigest()==expected
    locked=pd.read_csv('locked.csv.gz',float_precision='round_trip')
    legacy=pd.read_csv(R/'shared/v23/t9/replication/early_ledger.csv.gz')
    rows=[]
    for venue,f in locked.groupby('venue'):
        mm=read(venue)[1]
        for h,g in f.groupby('h'):
            t=g.t.to_numpy()
            for d in (2,5):
                p,q=mm.loc[t+d*MIN].to_numpy(),mm.loc[t+(d+h)*MIN].to_numpy()
                k=legacy[(legacy.venue==venue)&(legacy.h==h)&(legacy.delay==d)]
                assert np.array_equal(k.t,g.t)
                for x,y in [(p,k.entry),(q,k.exit_px),(np.where(g.g2==0,np.nan,net(g.g2,p,q)),k.g2_net14)]:
                    np.testing.assert_allclose(x,y,atol=1e-7,rtol=0,equal_nan=True)
                for base in ('g2','w','x0'):
                    rows.append(metrics(g,p,q,d,base))
    df=pd.DataFrame(rows)
    df.to_csv('summary.csv',index=False)
    cols='venue h delay base n missing old_acc new_acc corrected damaged gain delta_lo delta_hi event_gain old_net new_net oracle_net x0_acc p70'.split()
    print(df.loc[df.h==30,cols].round(5).to_string(index=False))
    print(df.loc[(df.h>30)&(df.base=='g2'),cols].round(5).to_string(index=False))

if __name__=='__main__': run()
