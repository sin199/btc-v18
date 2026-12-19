"""Robustness accounting, per-trade bp. No model or parameter search."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd

from rebuild import DAY, PERIODS, rebuild

START, END = PERIODS['main']
LATE = int(pd.Timestamp('2025-01-01', tz='UTC').timestamp() * 1000)
MODES = ['net','stress','fixed','trail','m30','m60']


def stats(x, mode='net'):
    y = x.dropna(subset=[mode]).sort_values('t')
    z = y[mode].to_numpy()
    record = dict(n=len(y), missing=len(x)-len(y))
    if not len(z):
        return record
    losses = z[z<0]
    curve = np.r_[0., np.cumsum(z)]
    streak = longest = 0
    for ret in z:
        streak = streak+1 if ret<0 else 0
        longest = max(longest, streak)
    # Direction refers to the signed gross move before costs, only for timed exits.
    if mode in ('net', 'm30', 'm60'):
        gross = y['gross' if mode=='net' else mode+'_gross']
        assert np.isfinite(gross).all()
        record.update(right=int((gross>0).sum()), gross_mean=gross.mean())
    return dict(**record, wins=(z>0).sum(), win_pct=(z>0).mean()*100, mean=z.mean(),
                median=np.median(z), total=z.sum(), worst=z.min(), best=z.max(),
                max_drawdown=(np.maximum.accumulate(curve)-curve).max(),
                longest_loss_run=longest,
                pf=z[z>0].sum()/abs(losses.sum()) if len(losses) else np.nan)


def drop_best(x):
    by_segment = x.groupby('episode').net.sum().nlargest(2)
    remainder = x[~x.episode.isin(by_segment.index)]
    return dict(segments=x.episode.nunique(), winning_segments=(x.groupby('episode').net.sum()>0).sum(),
                best_two=by_segment.sum(), count_after=len(remainder), mean_after=remainder.net.mean(),
                total_after=remainder.net.sum(), drop3=x.net.sort_values().iloc[:-3].mean())


def intervals(x, seed=21000, reps=10000, block=28):
    # Resample complete calendar days with both UTC slots, including flat days.
    days = (END-START)//DAY
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, days, size=(reps, (days+block-1)//block))
    lengths = np.minimum(block, days-np.arange(starts.shape[1])*block)
    def sample(values):
        daily = np.bincount((x.t-START)//DAY, weights=values, minlength=days)
        prefix = np.r_[0., np.cumsum(np.r_[daily, daily[:block]])]
        return (prefix[starts+lengths]-prefix[starts]).sum(axis=1)
    n = sample(np.ones(len(x)))
    valid = n>0
    result = []
    for col in ['net', 'stress', 'fixed', 'trail', 'fixed_delta', 'trail_delta']:
        series = x[col] if not col.endswith('_delta') else x[col[:-6]] - x.net
        assert series.notna().all()
        z = sample(series)[valid]/n[valid]
        lo, hi = np.quantile(z, [.025, .975])
        result.append(dict(mode=col, mean=series.mean(), low=lo, high=hi,
                           valid=len(z), block=block, seed=seed))
    return result


def slices(x):
    yield 'all', x
    yield 'long', x[x.side>0]
    yield 'short', x[x.side<0]
    yield '2022-24', x[x.t<LATE]
    yield '2025+', x[x.t>=LATE]
    yield '90d', x[x.t>=END-90*DAY]
    for year in range(2022, 2027):
        yield str(year), x[x.utc.dt.year==year]


def review(ledger, out):
    out.mkdir(parents=True, exist_ok=False)
    def save(name, data):
        frame = pd.DataFrame(data)
        frame.to_csv(out/(name+'.csv'), index=False, float_format='%.9f')
        return frame

    records, filters, concentration, ci, segments = [], [], [], [], []
    selected = ledger.loc[ledger.enter].copy()
    save('trades', selected)
    for venue in ('bn', 'by'):
        base = ledger.loc[(ledger.period=='main') & (ledger.venue==venue)]
        x = base[base.enter]
        assert x.net.notna().all() and (x.t.diff().dropna()>0).all()
        for lab, chunk in [('trend',base),('trend_funding',base[base.chosen]),
                           ('first_only',base[base.chosen & (base.prior==0)]),('V21',x)]:
            filters.append(dict(venue=venue, rule=lab, **stats(chunk)))
        for k, g in x.groupby('episode'):
            segments.append(dict(venue=venue, episode=k, first=g.utc.min(),
                                 last=g.utc.max(), side=g.side.iat[0], **stats(g)))
        for label, sample in slices(x):
            for mode in MODES:
                records.append(dict(venue=venue, sample=label, mode=mode, **stats(sample,mode)))
            if label in ('all','short','long'):
                concentration.append(dict(venue=venue, sample=label, **drop_best(sample)))
        early = selected[(selected.period=='early') & (selected.venue==venue)]
        records.append(dict(venue=venue, sample='early', mode='net', **stats(early)))
        for lab, chunk in [('all',x),('long',x[x.side==1]),('short',x[x.side==-1])]:
            for item in intervals(chunk):
                ci.append(dict(venue=venue, sample=lab, **item))
        paired = x.dropna(subset=['m30','m60'])
        for mode in ['net','m30','m60']:
            records.append(dict(venue=venue, sample='same_quotes', mode=mode, **stats(paired,mode)))
    save('filters', filters)
    save('segments', segments)
    save('concentration', concentration)
    sums = save('summary', records)
    conf = save('intervals', ci)
    primary = sums[(sums.venue=='bn') & (sums['mode']=='net')].set_index('sample')
    print(primary[['n','wins','mean','total','max_drawdown']].round(2).to_string())
    lower = conf[(conf['mode']=='net') & (conf.venue=='bn') & (conf['sample']=='all')].iloc[0].low
    checks = dict(lower=lower, stress=selected[(selected.venue=='bn') & (selected.period=='main')].stress.mean(),
                  recent=primary.loc['2025+','mean'], after_two=concentration[0]['mean_after'])
    print('Main checks:',{k:round(float(v), 4) for k,v in checks.items()})
    print('PASS' if all(v>0 for v in checks.values()) else 'FAIL: insufficient evidence for stable use')


if __name__ == '__main__':
    parser = ArgumentParser()
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    review(rebuild(), args.output)
