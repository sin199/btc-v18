"""Direction-neutral outcomes for the precommitted BTC events and market-wide waves."""
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd
from market import read, MIN, ROOT, SPLITS, START, STOP
from events import integers, ZIP

BEGIN = SPLITS['test'][0]


def touch(price, high, low):
    return high*500 >= price*501, low*500 <= price*499


def first(entries, opens, high, low, active):
    j = entries[:, None]+np.arange(30)
    valid = active[j].all(1)
    up, dn = touch(opens[entries, None], high[j], low[j])
    found = up|dn
    hit = found.any(1)
    where = found.argmax(1)
    row = np.arange(len(where))
    both = up[row,where] & dn[row,where]
    # 3 unknown, 2 both sides in first minute, 0 neither.
    sign = np.select([~valid, ~hit, both, up[row, where]], [3, 0, 2, 1], default=-1)
    elapsed = np.where(valid & hit, where, -1)
    return sign, elapsed


def waves(opens, high, low, active):
    anchors = np.arange((BEGIN-START)//MIN, len(opens)-30, 5)
    frames = []
    for i in range(0,len(anchors),12000):
        at = anchors[i:i+12000]
        side, lead = first(at,opens,high,low,active)
        end = at + 30
        good = (abs(side)==1) & (lead>=5) & active[end]
        good &= side*(opens[end]-opens[at])*500 >= opens[at]
        frames.append(pd.DataFrame(dict(anchor=START+at[good]*MIN, side=side[good],
                                        touch=START+(at[good]+lead[good])*MIN)))
    all_rows = pd.concat(frames).sort_values(['touch','anchor'],kind='stable')
    keep = []
    free = -1
    for ts in all_rows.touch:
        ok = ts >= free
        if ok:
            free = ts + 60*MIN
        keep.append(ok)
    return all_rows[keep].reset_index(drop=True)


def observations(grid, perp, spot, marks, fees):
    op, hi, lo, close = integers(perp[:, 1:5], 100).T
    active = perp[:, 5] > 0
    any_bad = (~active) | ~(spot[:, 5] > 0) | ~np.isfinite(marks[:, 1])
    missing = np.r_[0, np.cumsum(any_bad)]
    t = grid.t.to_numpy()
    k = (t-START)//MIN
    assert (perp[k,0] == t).all() and (t >= BEGIN).all() and (t <= STOP-75*MIN).all()
    assert active[k-1].all()
    assert np.array_equal(fees[1:,0], marks[480::480,0])
    fts = fees[1:,0]
    cost = fees[1:,1]*marks[479:-1:480,1]
    prices = np.where(active,op/100,np.nan)
    values = []
    for delay in [1,5]:
        i = k + delay
        pre = k[:,None] + np.arange(delay)
        up,dn = touch(close[k-1,None],hi[pre],lo[pre])
        late = ((up|dn).any(1) & active[pre].all(1))
        sign, lead = first(i,op,hi,lo,active)
        ok = active[pre].all(1)
        sign[~ok], lead[~ok] = 3, -1
        opportunity = (abs(sign)==1) & (lead>=5) & ~late
        x = prices[i]
        frame = pd.DataFrame(dict(t=t, delay=delay, entry=x, late=late.astype(int), first=sign, lead=lead,
                                  opportunity=opportunity.astype(int),
                                  anomaly=(missing[k+66]!=missing[k-245]).astype(int)))
        for h in [15,30,60]:
            end = i+h
            y = prices[end]
            left = np.searchsorted(fts,perp[i,0],side='right')
            right = np.searchsorted(fts,perp[end,0],side='right')
            assert np.isin(right-left,[0,1]).all()
            paid = left < right
            cash = np.where(paid,np.r_[cost,0.][left],0.)
            frame['exit'+str(h)] = y
            frame['dir'+str(h)] = np.nan_to_num(np.sign(y-x)).astype(int)
            frame['cross'+str(h)] = paid.astype(int)
            frame['fund'+str(h)] = 10000*cash/x
            frame['gross'+str(h)] = 10000*(y-x)/x
        values.append(frame)
    return pd.concat(values, ignore_index=True), waves(op,hi,lo,active)


def run(cache,out):
    for f in ('INPUTS','MODELS','LOCK','INDEPENDENT'):
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=ROOT,check=True)
    grid = pd.read_csv(ROOT/'locked/decisions.csv.gz',usecols=['t'])
    rows, market = observations(grid, *(read(cache,k) for k in ('perp','spot','mark','fee')))
    out.mkdir(exist_ok=False)
    rows.to_csv(out/'prices.csv.gz',index=False,compression=ZIP)
    market.to_csv(out/'waves.csv',index=False)
    print('rows',len(rows),'independent market reference windows',len(market))
    print(rows.groupby('delay')[['late','anomaly','opportunity']].sum())


if __name__ == '__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
