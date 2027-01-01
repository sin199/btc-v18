"""Independent two-sided T9 replication from five-minute prices.

Run from t9, with that directory in PYTHONPATH if this script is external.
Checks the replication summary. side is the *new* call, not the old call.
spaced = greedy non-overlap on same-side reversals.
first = the first conflict in each distinct state.
g2_grid = all old issued votes sampled first, then restricted to the side.
flip_grid = all reversals sampled first, then restricted to the side.
Uses expiry closes, no funding, adverse 2bp fills, fee 5bp on each fill.
"""
import hashlib
import math

from prepare import HERE
import numpy as np
import pandas as pd

FIVE = 300000
MINUTE = 60000
PER_DAY = 288


def market(venue):
    name, width = ('okx.bin', 9) if venue=='okx' else ('binance.bin', 10)
    raw = np.fromfile(HERE.parents[2]/name, '<f8', count=275*PER_DAY*width).reshape(-1,width)
    assert (raw[:,5] > 0).all() and (np.diff(raw[:,0]) == FIVE).all()
    return pd.Series(raw[:,4],index=raw[:,0].astype('int64')+FIVE)


def select(times, indices, horizon):
    # Walk via binary search from each selected issue to the next eligible one.
    picks = []
    q = times[indices]
    pos = 0
    while pos < len(q):
        picks.append(indices[pos])
        pos = q.searchsorted(q[pos]+horizon*MINUTE,side='left')
    return np.asarray(picks,dtype=int)


def fee(start,end,action):
    if action==1:
        buy,sell=start,end
    else:
        buy,sell=end,start
    bought=buy*1.0002*1.0005
    sold=sell*.9998*.9995
    return (sold-bought)*10000/start


def stats(frame,px,h):
    t=frame.t.to_numpy()
    s=frame.t9.to_numpy()
    old=frame.g2.to_numpy()
    epoch=frame.started.to_numpy()
    assert np.all(np.diff(t)==FIVE)
    assert np.array_equal(t,px.index[215*PER_DAY+12:275*PER_DAY-13])
    assert np.array_equal(np.abs(old),np.abs(s))
    assert np.isin(old,(-1,0,1)).all()
    all_g2=select(t,np.flatnonzero(old),h)
    all_flip=select(t,np.flatnonzero(old!=s),h)
    for side in (-1,1):
        changed=(s==side)&(old==-side)
        pos=np.flatnonzero(changed)
        assert np.all((epoch[pos]>0)&(epoch[pos]<=t[pos]))
        assert np.all(frame.state.to_numpy()[pos]==side)
        _, first=np.unique(epoch[pos],return_index=True)
        grids=dict(all=pos,first=pos[first],spaced=select(t,pos,h),
                   g2_grid=all_g2[changed[all_g2]],flip_grid=all_flip[changed[all_flip]])
        for d in (0,5):
            row=dict(side=side,change='long_to_short' if side<0 else 'short_to_long',delay=d)
            for grid,idx in grids.items():
                prefix='' if grid=='all' else grid+'_'
                a=px.loc[t[idx]+d*MINUTE].to_numpy()
                b=px.loc[t[idx]+(d+h)*MINUTE].to_numpy()
                assert np.isfinite(a+b).all() and (np.minimum(a,b)>0).all()
                gain=side*(b-a)
                fixed=int((gain>0).sum())
                broken=int((gain<0).sum())
                n=len(a)
                vals=dict(n=n,fixed=fixed,broken=broken,net_hits=fixed-broken,
                          flat=n-fixed-broken,
                          net14=math.fsum(fee(a,b,side))/n if n else None,
                          old_net14=math.fsum(fee(a,b,-side))/n if n else None)
                row.update({prefix+k:v for k,v in vals.items()})
            yield row


def calculate():
    path=HERE/'early.csv.gz'
    expected=[line.split()[0] for line in (HERE/'EARLY.sha256').read_text().splitlines()
              if line.split()[1]==path.name]
    assert expected==[hashlib.sha256(path.read_bytes()).hexdigest()]
    data=pd.read_csv(path)
    assert len(data)==6*17255 and data.period.eq('early').all()
    for venue in ('bn','okx'):
        px=market(venue)
        for h in (30,45,60):
            frame=data[(data.venue==venue)&(data.h==h)]
            for row in stats(frame,px,h):
                yield dict(period='early',venue=venue,h=h,**row)


if __name__=='__main__':
    checks = pd.DataFrame(calculate()).rename(columns={'side':'to_t9'})
    summary = pd.read_csv(HERE/'replication'/'early_summary.csv')
    keys = ['venue','h','delay','to_t9']
    checks = checks.set_index(keys).sort_index()
    rows = summary[summary.delay.isin([0,5])].set_index(keys).sort_index()
    assert rows.index.equals(checks.index) and len(rows)==24
    for a,b in (('',''),('first_','first_'),('spaced_','spaced_'),('g2_grid_','board_spaced_')):
        for k in ('n','fixed','broken','net_hits','flat','net14','old_net14'):
            j={'net14':'t9_net14','old_net14':'g2_net14'}.get(k,k)
            np.testing.assert_allclose(rows[b+j],checks[a+k],rtol=0,atol=5.1e-9)
    print('24 earlier groups, 672 values verified')
