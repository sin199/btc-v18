"""Retrospective arithmetic only. No forecast selection or historical signal emission."""
import itertools
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ARMS = {'early': ('X', 2), 'wait': ('X', 3), 'response': ('Y', 3), 'before': ('B', 3)}


def pairs(paths):
    ledger = {}
    for name, (model, lag) in ARMS.items():
        a, b = [paths[(paths.model == model) & (paths.lag == n)].set_index('t').sort_index()
                for n in (lag, lag+3)]
        assert len(a) == 614 and a.index.is_unique and a.index.equals(b.index)
        assert a.side.equals(b.side) and a.joint.equals(b.joint)
        assert a.joint.equals(a.strict*b.strict)
        for v in (a,b):
            assert v.hit.eq(v.side.eq(v.actual).astype(int)).all()
        ledger[name] = a,b
    return ledger


def attribution(ledger):
    # Side bins are frozen at the earlier X recommendation, never the outcome.
    origin = ledger['early'][0].side
    rows = []
    for lag in [0,1]:
        for base, other in [('early','wait'), ('wait','response'), ('early','response')]:
            a, b = ledger[base][lag], ledger[other][lag]
            assert a.index.equals(b.index)
            for side in (0,1,-1):
                keep = (origin == side) if side else origin.ne(0)
                row = dict(delay=2+lag*3, source=base, target=other, original_side=side,
                           n=int(keep.sum()), flips=int((keep & a.side.ne(b.side)).sum()))
                for metric in ['hit','fresh','strict','both','joint']:
                    d = (b[metric]-a[metric])[keep]
                    row[metric+'_gained'] = int((d > 0).sum())
                    row[metric+'_lost'] = int((d < 0).sum())
                    row[metric+'_net'] = int(d.sum())
                rows.append(row)
    table = pd.DataFrame(rows)
    for _, triplet in table.groupby(['delay','original_side']):
        net = triplet.filter(regex='_net$').to_numpy()
        assert np.array_equal(net[0]+net[1], net[2])
    return table


def upper(rows):
    # Per slot, select ONE method common to both delays. Each can achieve
    # both, only fast, only slow, either (not both), or neither.
    both = fast = slow = either = neither = 0
    for choices in rows:
        if (1,1) in choices:
            both += 1
        elif (1,0) in choices and (0,1) in choices:
            either += 1
        elif (1,0) in choices:
            fast += 1
        elif (0,1) in choices:
            slow += 1
        else:
            neither += 1
    # Best possible weaker-clock hit count with all observations retained.
    balanced = both + max(min(fast+j, slow+either-j) for j in range(either+1))
    # Second calculation by dynamic programming. State for a given number
    # of fast hits stores the largest simultaneously possible slow total.
    states = {0: 0}
    for choices in rows:
        next_states = {}
        for x,y in choices:
            for u,v in states.items():
                next_states[u+x] = max(next_states.get(u+x,-1), v+y)
        states = next_states
    assert balanced == max(min(k,v) for k,v in states.items())
    return dict(both=both, fast_only=fast, slow_only=slow, either=either, neither=neither,
                fast_ceiling=both+fast+either, slow_ceiling=both+slow+either,
                max_weaker_hits=balanced, max_weaker_pct=round(100*balanced/len(rows),3),
                hits_needed=(7*len(rows)+9)//10)


def bounds(ledger):
    arms = [('early',), ('response',), ('wait','response'), ('early','response'),
            ('early','wait','response'), ('early','wait','response','before')]
    yields = []
    for names in arms:
        payoffs = [list(zip(ledger[k][0].hit, ledger[k][1].hit)) for k in names]
        outcomes = [set(r) for r in zip(*payoffs)]
        yields.append(dict(choices='+'.join(names), n=len(outcomes), **upper(outcomes)))
    return pd.DataFrame(yields)


if __name__ == '__main__':
    if not __debug__:
        raise ValueError('assertions required')
    for v in [({(1,0),(0,1)},)*3, ({(1,1)}, {(0,0)}, {(0,1),(1,0)})]:
        expected = max(min(map(sum, zip(*p))) for p in itertools.product(*v))
        assert upper(v)['max_weaker_hits'] == expected
    folder = Path(sys.argv[1])
    tables = pairs(pd.read_csv(folder/'paths.csv'))
    for name, frame in [('attribution',attribution(tables)), ('upper',bounds(tables))]:
        frame.to_csv(folder/(name+'.csv'), index=False, mode='x')
