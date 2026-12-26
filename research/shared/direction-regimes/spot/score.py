"""Score the locked RG05 clock once. Report both filtered and full-clock denominators."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd

from spot.judgment import (EARLIER, LAGS, MONTHS, RANKED, RIVALS, SIDES, SMALL, market,
                           marks, predictions, replay_signals, totals, wave_responses)
from spot.source import require

PACK = {'method': 'gzip', 'mtime': 0, 'compresslevel': 7}


def environment(f, prices, waves):
    t = f.t.values
    months = pd.to_datetime(t, unit='ms', utc=True).strftime('%Y-%m').values
    summaries, monthly, parts, recalls, ledger = [], [], [], [], []
    scored = {}
    for key, (s, use, lags) in replay_signals(f).items():
        tick = {d: marks(s, prices[d]) for d in lags}
        for d, obs in tick.items():
            meta = {'model': key, 'lag': d}
            a, b = LAGS if d in LAGS else EARLIER
            obs.update(dual=tick[a]['right'] & tick[b]['right'], early_dual=tick[a]['early'] & tick[b]['early'])
            scored[key, d] = (s, use, obs)
            for name, side in SIDES:
                mask = use & (s == side) if side else use
                summaries.append(dict(**meta, side=name, **totals(obs, mask)))
            for month in MONTHS:
                mask = use & (months == month)
                monthly.append(dict(**meta, month=month, long=int(np.sum(mask & (s > 0))),
                                    short=int(np.sum(mask & (s < 0))), **totals(obs, mask)))
            for h, end in enumerate((MONTHS[11], MONTHS[23])):
                sub = (months >= MONTHS[h*12]) & (months <= end) & use
                for name, side in SIDES:
                    mask = sub & (s == side) if side else sub
                    parts.append(dict(**meta, half=h+1, side=name, **totals(obs, mask)))
            for shift in [0, 59]:
                actions = wave_responses(t, s, use, d, waves, shift)
                for name, side in SIDES:
                    real = waves.side.values
                    group = (real == side) if side else np.ones(len(real), bool)
                    r = actions[group] * real[group]
                    recalls.append(dict(**meta, shift=shift, market=name, waves=len(r),
                                        aligned=int((r > 0).sum()), opposite=int((r < 0).sum()),
                                        miss=int((r == 0).sum())))
            rows = pd.DataFrame(dict(**meta, t=t, sign=s, used=use.astype(int)))
            for col in ('right', 'early', 'dual', 'early_dual', 'priced', 'net_bp', 'stress_bp'):
                rows[col] = np.where(use, obs[col], np.nan)
            ledger.append(rows)
    return scored, dict(summary=pd.DataFrame(summaries), monthly=pd.DataFrame(monthly),
                        halves=pd.DataFrame(parts), recall=pd.DataFrame(recalls),
                        ledger=pd.concat(ledger, ignore_index=True))


def compare(scored):
    rows, changes, selection = [], [], []

    def pair(old, d0, new, d1):
        a, m, x = scored[old, d0]
        b, n, y = scored[new, d1]
        root = dict(old=old, before=d0, new=new, after=d1)
        common = m & n
        flags = {'all': common, 'same': common & (a == b) & (a != 0),
                 'long_to_short': common & (a > 0) & (b < 0),
                 'short_to_long': common & (a < 0) & (b > 0),
                 'abstained_either': common & ((a == 0) | (b == 0))}
        require(np.array_equal(np.sum(list(flags.values())[1:], axis=0), common), 'unassigned change')
        for tag, subset in flags.items():
            prior = x['right'][subset]
            current = y['right'][subset]
            changes.append(dict(**root, revision=tag, n=len(prior), correct_before=prior.sum(),
                                correct_after=current.sum(), gained=(~prior & current).sum(),
                                lost=(prior & ~current).sum(), both=(prior & current).sum(),
                                neither=(~prior & ~current).sum()))

    for d in LAGS:
        for k in RIVALS:
            pair(k, d, 'X', d)
        for k in ['G', 'U', 'P']:
            pair(k+'_on_X', d, 'X_keep', d)
        pair('G', d-30, 'X', d)
        for name in ['G'] + SMALL:
            pair(name, d-30, name, d)
        for k in RANKED:
            s, _, x = scored[k, d]
            ss, use, y = scored[k+'_keep', d]
            g, _, z = scored['G', d]
            require(np.array_equal(s, ss), k)
            for label, side in SIDES:
                subset = (s == side) if side else np.ones(len(s), bool)
                for field, mask in [('retained', use), ('rejected', ~use)]:
                    m = mask & subset
                    selection.append(dict(model=k, lag=d, side=label, status=field,
                                          right_g=z['right'][m].sum(), **totals(x, m)))
        for name, reference in [('X_keep', 'G_keep'), ('X_keep', 'P_keep'), ('X_keep', 'G_book'),
                                ('G_keep', 'G_book')]:
            _, a, aa = scored[name, d]
            _, b, bb = scored[reference, d]
            for r, mask in [('both', a & b), ('left_only', a & ~b), ('right_only', b & ~a),
                            ('neither', ~a & ~b)]:
                rows.append(dict(left=name, right=reference, lag=d, membership=r, n=int(mask.sum()),
                                 left_correct=int(aa['right'][mask].sum()), right_correct=int(bb['right'][mask].sum())))
    for d in LAGS + EARLIER:
        for k in SMALL:
            pair('G', d, k, d)
        for a, b in [('small_um', 'small_cash'), ('broad_um', 'broad_cash'),
                     ('small_um', 'broad_um'), ('small_cash', 'broad_cash')]:
            pair(a, d, b, d)
    for key in RANKED + ['X_keep', 'G_book'] + SMALL:
        pair(key, 150, key, 330)
    return dict(flips=pd.DataFrame(changes), rejected=pd.DataFrame(selection), filters=pd.DataFrame(rows))


def intervals(monthly):
    draws = np.random.default_rng(26122690).integers(0, 24, size=(20000, 24))
    weights = np.vstack([np.ones(24, dtype=int)] + [np.bincount(v, minlength=24) for v in draws])
    report, stability = [], []
    rates = {}
    for (k, d), frame in monthly.groupby(['model', 'lag'], sort=True):
        require(frame.month.tolist() == MONTHS.tolist(), (k, d, 'months'))
        denominator = weights @ frame.n.values
        require((denominator > 0).all(), 'empty resample')
        r = (weights @ frame.right.values) / denominator
        rates[k, d] = r
        low, high = np.quantile(r[1:], [.025, .975])
        stable = (frame.n >= 20) & (frame.right * 10 >= frame.n * 7)
        stability.append(dict(model=k, lag=d, n=int(frame.n.sum()), n_per_month=frame.n.mean(),
                              min=int(frame.n.min()), max=int(frame.n.max()),
                              months20=int((frame.n >= 20).sum()), joint_months=int(stable.sum()),
                              rate=r[0], low95=low, high95=high,
                              goal=int(frame.n.sum() >= 480 and 10*frame.right.sum() >= 7*frame.n.sum())))
    for d in LAGS:
        leader = max(RIVALS, key=lambda k: rates[k, d][0])
        best = np.max([rates[k, d] for k in RIVALS], axis=0)
        pairs = [('X', 'P'), ('X', 'best'), ('X', 'U'), ('X', 'G'), ('X', 'Z'),
                 ('X_keep', 'G_on_X'), ('X_keep', 'P_on_X'), ('X_keep', 'G_keep'),
                 ('X_keep', 'P_keep'), ('X_keep', 'G_book'), ('X_keep', 'X'),
                 ('small_cash', 'small_um'), ('broad_cash', 'broad_um'),
                 ('broad_cash', 'small_cash'), ('broad_um', 'small_um'), ('broad_cash', 'G')]
        for k, control in pairs:
            delta = rates[k, d] - (best if control == 'best' else rates[control, d])
            primary = d == 150 and k == 'X' and control in ('P', 'best')
            tail = .0125 if primary else .025
            lo, hi = np.quantile(delta[1:], [tail, 1-tail])
            report.append(dict(model=k, lag=d, control=control, leader=leader if control == 'best' else control,
                               primary=int(primary), level=1-2*tail, delta=delta[0], low=lo, high=hi))
    return dict(intervals=pd.DataFrame(report), stability=pd.DataFrame(stability))


def run(lock, out):
    f = predictions(lock)
    quotes, waves = market(f.t.values)
    scored, reports = environment(f, quotes, waves)
    reports.update(compare(scored))
    reports.update(intervals(reports['monthly']))
    out.mkdir()
    for key, df in reports.items():
        ext = '.csv.gz' if key == 'ledger' else '.csv'
        df.to_csv(out/(key+ext), float_format='%.12g', compression=PACK if key == 'ledger' else None,
                  index=False, mode='x')
    summary = reports['summary']
    print(summary.loc[(summary.side == 'all') & (summary.lag == 150),
                      ['model', 'n', 'right', 'rate', 'dual', 'early', 'net_bp']].to_string(index=False))
    print(reports['intervals'].query('primary == 1').to_string(index=False))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
