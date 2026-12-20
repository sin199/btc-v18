"""Check totals and intervals directly against the board archive, without the audit modules."""
import json
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
DATA = ROOT/'results'
BOARD = ROOT.parent/'v21-board/public'
if not __debug__:
    raise RuntimeError("Assertions required")


def near(x, y):
    np.testing.assert_allclose(x, y, atol=1e-7, rtol=0)


def interval_by_count(times, amounts):
    # Expand trades by how many sampled blocks cover each UTC day, not cumulative sums.
    days = pd.date_range('2022-01-01','2026-12-15',freq='D',tz='UTC')
    locs = days.get_indexer(pd.to_datetime(times.to_numpy(),unit='ms',utc=True).normalize())
    assert locs.min()>=0
    rng = np.random.default_rng(21000)
    starts = rng.integers(0, len(days), (10000, (len(days)+27)//28))
    means = []
    for batch in np.array_split(starts,100):
        ids = (batch[:,:,None]+np.arange(28)).reshape(len(batch),-1)[:,:len(days)] % len(days)
        counts = np.zeros((len(batch),len(days)),dtype=int)
        np.add.at(counts,(np.arange(len(batch))[:,None],ids),1)
        weights = counts[:,locs]
        active = weights.sum(axis=1)>0
        means.extend(np.average(np.tile(amounts,(active.sum(),1)),axis=1,weights=weights[active]))
    assert len(means)==10000
    return np.quantile(means,[.025,.975])


book = json.loads((BOARD/'history.json').read_text())
table = pd.read_csv(DATA/'summary.csv')
concentration = pd.read_csv(DATA/'concentration.csv')
ci = pd.read_csv(DATA/'intervals.csv')
grid = pd.read_csv(ROOT.parent/'v21-repeat/results/grid.csv.gz')
grid = grid[(grid['shift']==0) & (grid.period=='main')].set_index('t')
for venue in ['bn','by']:
    ordered = sorted((r for r in book if r['venue']==venue and r['s000']),key=lambda r:r['t'])
    raw = pd.DataFrame([dict(t=r['t'],side=r['side'],**r['early']) for r in ordered])
    assert len(raw)==124 and raw.t.is_unique
    assert set(raw.t)==set(grid[grid.chosen & (grid.prior>0) & (grid.window=='open')].index)
    for sample, block in [('all',raw),('long',raw[raw.side==1]),('short',raw[raw.side==-1])]:
        total = block.funded
        target = table[(table.venue==venue)&(table['sample']==sample)].set_index('mode')
        assert target.loc['net','n']==len(total) and target.loc['net','wins']==sum(total>0)
        near([total.mean(),total.sum(),total.median(),block.stress_funded.mean()],
             [target.loc['net','mean'],target.loc['net','total'],target.loc['net','median'],
              target.loc['stress','mean']])
        curve = [0.,*total.cumsum()]
        drawdown = min(value-max(curve[:i+1]) for i,value in enumerate(curve))
        near(-drawdown, target.loc['net','max_drawdown'])
        episode = Counter()
        for r in block.itertuples():
            episode[grid.at[r.t,'episode']] += r.funded
        best = dict(episode.most_common(2))
        keep = [r.funded for r in block.itertuples() if grid.at[r.t,'episode'] not in best]
        cut = concentration[(concentration.venue==venue)&(concentration['sample']==sample)].iloc[0]
        near([sum(best.values()),sum(keep),np.mean(keep),np.mean(sorted(total)[:-3])],
             [cut.best_two,cut.total_after,cut.mean_after,cut.drop3])
        if venue=='bn':
            row = ci[(ci.venue==venue)&(ci['sample']==sample)&(ci['mode']=='net')].iloc[0]
            near(interval_by_count(block.t,total.to_numpy()),[row.low,row.high])
print('Verified all six portfolio decompositions and all three Binance net intervals')
