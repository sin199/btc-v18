"""Hindsight attribution and exact optimistic bound, never used as a filter or predictor."""
from score import np,pd,net,read,MIN,greedy

def bound(g,p,q,delay,key):
    t=g.t.to_numpy()
    h=g.h.iloc[0]
    a=g[key].to_numpy()
    issued=a!=0
    valid=issued&np.isfinite(p)&np.isfinite(q)
    for sampling in ('all','spaced'):
        valid=valid if sampling=='all' else valid&greedy(t,issued,h)
        s,r,z=a[valid],p[valid],q[valid]
        n=len(r)
        correct=s*(z-r)>0
        best_side=np.where(z>r,1,-1)
        best=net(best_side,r,z)
        worst=net(-best_side,r,z)
        # Ties are misses either way and never earn an accuracy count.
        gains=(best-worst)[z!=r]
        np.testing.assert_allclose(gains,2*(1+5e-4*2e-4)*1e4*np.abs(z-r)[z!=r]/r[z!=r],atol=1e-8)
        frontier=(worst.sum()+np.r_[0,np.cumsum(np.sort(gains)[::-1])])/n
        assert abs(frontier[-1]-best.mean())<1e-7
        m=int(np.ceil(.7*n))
        assert len(frontier)>m
        possible=np.flatnonzero(frontier>0)
        tradable=best>0
        yield dict(venue=g.venue.iloc[0],h=h,delay=delay,base=key,sampling=sampling,n=n,
          correct=correct.sum(),net=net(s,r,z).mean(),acc=correct.mean(),ties=(z==r).sum(),
          large_n=tradable.sum(),large_correct=correct[tradable].sum(),large_acc=correct[tradable].mean(),
          small_n=(~tradable).sum(),small_correct=correct[~tradable].sum(),small_acc=correct[~tradable].mean(),
          best_net=frontier[-1],hit_rate_floor=(possible[0]/n if len(possible) else np.nan),
          at70_max=frontier[m],at70_n=m,at_actual_max=frontier[correct.sum()],
          abs_mean=(1e4*np.abs(z-r)/r).mean(),abs_median=np.median(1e4*np.abs(z-r)/r))

if __name__=='__main__':
    rows=[]
    df=pd.read_csv('locked.csv.gz')
    for venue,b in df.groupby('venue'):
        mm=read(venue)[1]
        for h,g in b.groupby('h'):
            t=g.t.to_numpy()
            for delay in (2,5):
                p,q=mm.loc[t+delay*MIN].to_numpy(),mm.loc[t+(delay+h)*MIN].to_numpy()
                for key in ('g2','w'):
                    rows.extend(bound(g,p,q,delay,key))
    out=pd.DataFrame(rows)
    out.to_csv('diagnostic.csv',index=False)
    print(out.query("h==30 and base=='g2'").round(5).to_string(index=False))
