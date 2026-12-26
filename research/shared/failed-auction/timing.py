"""Secondary only. Locked prior controls, and price ranges bounding each second clock."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import read,ROOT,START,MIN,STOP,SPLITS
from anchor import DAY
from report import score,stats,groups,changes,compare,N


def bounds(p,g):
    hi,lo=np.rint(p[:,2:4]*100).astype(np.int64).T
    active=p[:,5]>0
    rows=[]
    for r in ('FA01','S'):
        picked=g[g[r]==1].copy()
        picked['side']=picked[r+'_side']
        for direction,part in groups(picked):
            t=part.t.to_numpy()
            side=part.side.to_numpy()
            for sec in (15,89):
                i=(t+1000*sec-START)//MIN
                j=i+30
                valid=active[i]&active[j]
                certain=np.where(side==1,lo[j]>hi[i],hi[j]<lo[i]) & valid
                possible=np.where(side==1,hi[j]>lo[i],lo[j]<hi[i]) | ~valid
                assert np.all(~certain|possible)
                rows.append(dict(rule=r,delay_sec=sec,side=direction,n=len(part),unknown=int((~valid).sum()),
                                 certain=int(certain.sum()),possible=int(possible.sum()),
                                 lower=certain.mean(),upper=possible.mean()))
    return pd.DataFrame(rows)


def tables(cache):
    g=pd.read_csv(ROOT/'locked/decisions.csv.gz')
    prices=pd.read_csv(ROOT/'valuation/prices.csv.gz')
    controls=pd.read_csv(ROOT/'anchor/timing.csv')
    b=bounds(read(cache,'perp'),g)
    rng=np.random.default_rng(261230)
    picks=rng.integers(0,N,(10000,N))
    repeats=np.array([np.bincount(row,minlength=N) for row in picks])
    out=[]
    sub=[]
    for delay in (1,5):
        a=g.merge(prices[prices.delay==delay],on='t',validate='one_to_one')
        full=score(a.assign(side=a.S_side),30).set_index('t',drop=False)
        match=controls[controls.control>0]
        m=full.loc[match.t].reset_index(drop=True)
        o=full.loc[match.control].reset_index(drop=True)
        assert (m.S==1).all() and (o.S_ok==0).all() and (m.side==o.side).all()
        for side,x in groups(m):
            y=o.loc[x.index]
            diff=compare(x,repeats,['near'],[y.won])
            missed=full.loc[controls[controls.control==0].t]
            if side:
                missed=missed[missed.side==side]
            out.append(dict(delay=delay,side=side,**diff,
                            pair_only=changes(x,y.won)['only_rule'],near_only=changes(x,y.won)['only_control'],
                            net=x.net.mean(),control_net=y.net.mean(),
                            unmatched=len(missed),unmatched_right=missed.won.sum(),unmatched_net=missed.net.mean()))
        for name,other in [('S','F'),('F','S')]:
            all_rows=score(a.assign(side=a[name+'_side']),30)
            for tag,mask in [('shared',a[other]==1),('exclusive',a[other]==0)]:
                z=all_rows[(a[name]==1)&mask]
                for side,f in groups(z):
                    sub.append(dict(delay=delay,rule=name,subset=tag,side=side,
                                    disagreements=(f.side!=f[other+'_side']).sum(),**stats(f)))
    return {'timing':pd.DataFrame(out),'parts':pd.DataFrame(sub),'bounds':b}


if __name__ == '__main__':
    folder=Path(sys.argv[2])
    results=tables(Path(sys.argv[1]))
    folder.mkdir(exist_ok=False)
    for name,table in results.items():
        table.to_csv(folder/(name+'.csv'),index=False)
        print(name,table[table.side==0].iloc[:,:13].to_string(index=False))
