"""Outcome-only archive reconstruction after decisions are fixed."""
from hashlib import sha256
from pathlib import Path
import numpy as np
import pandas as pd

from spot.source import HERE, STEP, require, TEST
from spot.build import minute_sources
from spot.prints.quote import quotes, SETTLE
from spot.quality.reconcile import minute
from spot.transfer.archive import FOLDER, LENGTH, clocks, load
from spot.mismatch.minutes import references
from spot.judgment import ROOT, read_pinned, WAVES

DELAYS = (180,360)


def settle(t, monthly):
    next_at = (t//SETTLE+1)*SETTLE
    one, two = [((t+d*1000 < next_at) & (t+(d+1800)*1000 >= next_at)) for d in DELAYS]
    require(np.array_equal(one,two) and np.all(next_at[one]-t[one] == 15*STEP),'unexpected fee offsets')
    want = set(next_at[one].tolist())
    fee, mark = {}, {}
    for _, tables in minute_sources(monthly,['mark','fee'],first='2024-12'):
        for field, mapping, offset in [('mark',mark,STEP),('fee',fee,0)]:
            a = tables[field]
            for stamp,value in a[np.isin(a[:,0]+offset,list(want)),:2]:
                key = int(stamp)+offset
                require(key not in mapping and np.isfinite(value),'duplicate or nonfinite funding data')
                mapping[key] = value
    require(want == set(fee) == set(mark), 'fee coverage')
    return one, np.array([fee[s]*mark[s] if yes else 0. for s, yes in zip(next_at,one,strict=True)])


def read(locked):
    for row in (HERE/'TRANSFER_LOCK.sha256').read_text().splitlines():
        digest, path = row.split()
        filename = locked/Path(path).name if '/locked/' in path else HERE/path
        require(sha256(filename.read_bytes()).hexdigest()==digest, filename)
    f = pd.read_csv(locked/'decisions.csv')
    base = clocks()
    raw = pd.read_csv(locked/'inputs.csv')
    require(f.t.equals(raw.t) and f.t.equals(base.t) and f.G.equals(base.G), 'clock changed')
    w = read_pinned(ROOT/'observed/primary_waves.csv.gz', WAVES)
    return f, raw, w[w.touch >= TEST].reset_index(drop=True)


def build(cache, monthly, locked):
    f, raw, _ = read(locked)
    t = f.t.values
    x = load(cache,FOLDER/'rollup.csv',LENGTH)
    st = t[:,None]+np.arange(LENGTH//60)*STEP
    ref = references(monthly,st.ravel()).to_numpy().reshape(len(t),37,7)
    actual = np.array([[minute(b) for b in w.reshape(37,60,14)] for w in x])
    bad = (actual != ref).any(2)
    require((~(f.usable.eq(1).values & bad[:,:2].any(1))).all(), 'initial minute mismatch')
    cost, amount = settle(t, monthly)
    table = quotes(t,x,raw.previous.values,cost,amount)
    table = table[table.lag.isin(DELAYS)].copy()
    table['window_mismatch'] = np.tile(bad.any(1), 2).astype(int)
    table['start_mismatch'] = np.concatenate([bad[:,d//60] for d in DELAYS]).astype(int)
    table['end_mismatch'] = np.concatenate([bad[:,d//60+30] for d in DELAYS]).astype(int)
    problems = []
    for i,j in np.argwhere(bad):
        problems.append([t[i],int(j),st[i,j],*(actual[i,j]-ref[i,j])])
    issue = pd.DataFrame(problems,columns='t minute ms open high low close volume taker_buy count'.split())
    return table, issue
