"""X / I input. Only T-5 through T-1 minute slices. No delivery prices."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import ROOT, MIN, START, read
from freeze import cooled
from prints import Tape


def from_block(trades):
    px=trades[:,2]
    q=trades[:,3]
    return np.array([px[0], px.max(), px.min(), px[-1], q.sum(), q[trades[:,4]==1].sum()])


def measure(chunks, s, r, close):
    # All products are integer US cents times micro-BTC. Avoid floating-point gate comparisons.
    early=np.concatenate(chunks[:3])
    end=chunks[-1]
    outside=(early[:,2]-r)*s > 0
    active=outside & (early[:,4]==s)
    last_out=(end[:,2]-r)*s > 0
    first_total=int(early[:,3].sum())
    first_outside=int(early[outside,3].sum())
    first_active=int(early[active,3].sum())
    assert first_active*int(early[:,2].max()) < 2**63
    weight=int(early[active,2]@early[active,3])
    last_total=int(end[:,3].sum())
    last_outside=int(end[last_out,3].sum())
    inward=(r-close)*s > 0
    enough=first_outside*10 >= first_total and last_outside*2 < last_total
    control=int(inward and enough)
    active_leads=2*first_active > first_outside
    retreated=(weight-close*first_active)*s*10000 >= 5*weight
    main=int(control and active_leads and retreated)
    return dict(early_total=first_total,early_out=first_outside,early_active=first_active,
                early_cash=weight,last_total=last_total,last_out=last_outside,close_cents=close,
                X_ok=main,I_ok=control)


def inspect(a, tape, expected):
    row=dict(t=a.t,side=-a.s,level_cents=a.level_cents,X_ok=0,I_ok=0)
    chunks=[]
    for t in range(a.t-5*MIN,a.t,MIN):
        ticks=tape.minute(t)
        target=expected[(t-START)//MIN]
        if not len(ticks):
            return dict(row,reason='empty')
        if not np.array_equal(from_block(ticks),target):
            return dict(row,reason='bar_conflict')
        if int(ticks[-1,0]-ticks[0,0])+1 != len(ticks) or (chunks and ticks[0,0]!=chunks[-1][-1,0]+1):
            return dict(row,reason='sequence')
        chunks.append(ticks)
    assert chunks[0][0,1]>=a.t-5*MIN and chunks[-1][-1,1]<a.t
    row.update(reason='valid',first_id=int(chunks[0][0,0]), last_id=int(chunks[-1][-1,0]),
               **measure(chunks,int(a.s),int(a.level_cents),int(target[3])))
    return row


def make(grid,tape,perp):
    raw=perp[:,[1,2,3,4,5,7]]
    exact=np.rint(raw*[100,100,100,100,10**6,10**6]).astype(np.int64)
    np.testing.assert_allclose(raw,exact/[100,100,100,100,10**6,10**6],rtol=0,atol=1.e-9)
    items=[inspect(a,tape,exact) for a in grid.itertuples()]
    rows=pd.DataFrame(items,dtype=object)
    for c in rows.columns:
        if c!='reason':
            rows[c]=np.array([r.get(c, -1) for r in items],dtype=np.int64)
    for label in ('X','I'):
        rows[label]=cooled(rows.t.to_numpy(),rows[label+'_ok'].to_numpy())
    return rows


if __name__=='__main__':
    assert __debug__
    cache,folder,out=map(Path,sys.argv[1:])
    g=pd.read_csv(ROOT/'anchor/target.csv')
    frame=make(g,Tape(folder),read(cache,'perp'))
    print(frame.reason.value_counts().to_string())
    print(frame.groupby('side')[['X_ok','I_ok','X','I']].sum().to_string())
    frame.to_csv(out,index=False,mode='x')
