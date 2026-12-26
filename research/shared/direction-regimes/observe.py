"""Outcome module for locked clocks. No scoring or selection logic."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import ROOT, START, MIN, STOP, read, sha
from inputs import EARLY, PRIMARY, PACK, cents

WAVE_SHA = 'd4abd22e98f25bb122050da2c2dca26f158c7bd18d78d62483407301f7144203'
LOCKED_CALLS = 'a10a923c5a36122eb73b97769a33babb1ad5805197788a662c9d7c6bb9237173'


def first_passage(ref, hi, lo):
    """Use exact cents. On the first hit, two sides touching in one bar means unknown order."""
    upper = hi*500 >= ref[:,None]*501
    lower = lo*500 <= ref[:,None]*499
    both = lower | upper
    step = np.argmax(both, axis=1)
    rows = np.arange(len(step))
    side = upper[rows, step].astype(int)-lower[rows, step].astype(int)
    step[~both.any(1)] = -1
    return step, side


def wave_list(o, high, low, traded, lo, hi):
    """Build a clock without reference to any prediction, blocked separately for each period."""
    anchors = np.arange((lo-START)//MIN, (hi-START)//MIN-30, 5)
    rows = []
    for a in np.array_split(anchors, 40):
        index = a[:,None]+np.arange(30)
        delay, direction = first_passage(o[a], high[index], low[index])
        eligible = (delay >= 5) & (direction*(o[a+30]-o[a])*500 >= o[a])
        eligible &= traded[index].all(axis=1) & traded[a+30]
        rows.append(np.column_stack([a+delay, a, direction])[eligible])
    found = np.concatenate(rows)
    selected = []
    next_time = -1
    for hit, anchor, side in found[np.lexsort((found[:,1], found[:,0]))]:
        if hit >= next_time:
            selected.append((START+anchor*MIN, side, START+hit*MIN))
            next_time = hit+60
    return pd.DataFrame(selected, columns=['anchor','side','touch'])


def carrying(start, end, principal, fee, mark):
    """Funding (entry, exit], using the last complete minute's mark and archived rate."""
    dates = fee[1:,0]
    assert np.array_equal(dates, mark[480::480,0])
    amount = np.r_[mark[479:-1:480,1] * fee[1:,1], 0.]
    begin = np.searchsorted(dates, start, side='right')
    finish = np.searchsorted(dates, end, side='right')
    count = finish-begin
    assert np.isin(count, [0, 1]).all()
    # principal is in cents, while amount is in USDT.
    return count, np.where(count==0, 0., amount[begin]*1e6/principal)


def outcomes(calls, p, mark, fee, out):
    o, h, l, c = cents(p[:,1:5]).T
    trade = p[:,5] > 0
    k = calls.i.to_numpy()
    np.testing.assert_array_equal(calls.t, p[k,0])
    for label, low, high in [('early', EARLY, PRIMARY), ('primary', PRIMARY, STOP)]:
        waves = wave_list(o, h, l, trade, low, high)
        if label == 'primary':
            assert len(waves) == 15897 and sha(waves.to_csv(index=False).encode()) == WAVE_SHA
        waves.to_csv(out/(label+'_waves.csv.gz'), index=False, compression=PACK)
        print(label, len(waves), 'independent waves')
    frames = []
    for d in [1,2,5]:
        left = k+d
        right = left+30
        pre = k[:,None]+np.arange(d)
        post = left[:,None]+np.arange(30)
        ok = trade[left] & trade[right]
        full = trade[pre].all(1) & trade[post].all(1) & ok
        race = first_passage(c[k-1], h[pre], l[pre])[0]
        step, side = first_passage(o[left], h[post], l[post])
        count, cost = carrying(p[left,0], p[right,0], o[left], fee, mark)
        frame = pd.DataFrame(dict(t=calls.t, lag=d, entry=np.where(trade[left],o[left],0),
                             end=np.where(trade[right],o[right],0), valid=ok.astype(int),
                             full=full.astype(int), prior_minute=race, minute=step, side=side,
                             settlements=count, funding_bp=cost))
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def run(cache, locked, out):
    assert __debug__
    path = locked/'calls.csv.gz'
    assert sha(path.read_bytes()) == LOCKED_CALLS
    calls = pd.read_csv(path)
    assert calls.t.min() >= EARLY and calls.t.max() < STOP-36*MIN
    out.mkdir(exist_ok=False)
    table = outcomes(calls, *(read(cache, tag) for tag in ['perp','mark','fee']), out)
    table.to_csv(out/'outcomes.csv.gz', index=False, compression=PACK)
    print(table.groupby('lag').agg({'valid':'sum','full':'sum','funding_bp':'count','settlements':'sum'}))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
