"""Lock prior S near-misses and the final year's public market data queries without labels."""
from bisect import bisect_left, insort
from collections import defaultdict
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import MIN, ROOT, utc
HOUR = 60*MIN
DAY = 24*HOUR
CUT = utc('2025-12-01')


def build(g):
    g = g.copy()
    g['f_winner'] = g[['F_long','F_short']].max(axis=1)
    lookup = defaultdict(list)
    prior = []
    pairs = []
    for row in g.itertuples():
        key = (row.S_side,row.F_side,row.s,row.state,int(row.t//(6*HOUR)%4),row.range_bin)
        if not row.S_ok and row.common:
            lookup[key].append((row.t,row.f_winner))
        if not row.S:
            continue
        chosen = 0
        for t,score in reversed(lookup[key]):
            if row.t-t > 180*DAY:
                break
            if row.t-t < HOUR or abs(row.f_winner-score) > .02:
                continue
            at = bisect_left(prior,t)
            if at and prior[at-1] > t-HOUR:
                continue
            if at<len(prior) and prior[at] < t+HOUR:
                continue
            insort(prior,t)
            chosen=t
            break
        pairs.append([row.t,row.S_side,chosen])
    assert min(np.diff(prior)) >= HOUR
    return pd.DataFrame(pairs,columns=['t','side','control'])


def requests(g):
    frames=[]
    for i in (-5,-4,-3,-2,-1,0,1,30,31):
        frame=g[['t']].copy()
        frame['minute'] = frame.t+i*MIN
        frame['field'] = 'history' if i<0 else 'price'
        frames.append(frame)
    return pd.concat(frames).sort_values(['minute','t'],kind='stable')


if __name__ == '__main__':
    g=pd.read_csv(ROOT/'locked/decisions.csv.gz',float_precision='round_trip')
    out=Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    pairs=build(g)
    pairs.to_csv(out/'timing.csv',index=False)
    q=g.loc[g.t>=CUT,['t','level_cents','s']]
    q.to_csv(out/'target.csv',index=False)
    needed=requests(q)
    need=needed.groupby(needed.minute//DAY).minute.nunique()
    assert need.index.max()*DAY==utc('2026-11-30')
    need.rename('minutes').to_csv(out/'days.csv',index_label='day')
    print('timing matches', (pairs.control>0).sum(),'of',len(pairs))
    print(len(need),'days',need.sum(),'unique minutes')
