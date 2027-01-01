"""Blind arithmetic review from locked votes (30m only). No production scorer imports."""
from pathlib import Path
import argparse
import numpy as np
import pandas as pd

MIN = 60_000
H = 30


def checked_clock(path, step):
    rows = pd.read_csv(path, float_precision='round_trip').set_index('t')
    if not (np.diff(rows.index) == step * MIN).all():
        raise ValueError(f'time grid mismatch: {path}')
    if not np.isfinite(rows.values).all():
        raise ValueError(f'invalid number: {path}')
    if 'volume' in rows and ((rows.volume < 0) | (rows.close <= 0)).any():
        raise ValueError(f'invalid trade price/size: {path}')
    return rows


def earlier(root, venue, t, delay):
    m = checked_clock(root/'inputs'/f'{venue}-1m.csv.gz', 1)
    bar = checked_clock(root/'inputs'/f'{venue}-5m.csv.gz', 5)
    rates = checked_clock(root/'inputs'/f'{venue}-funding.csv', 480)
    past, now = bar.reindex(t - 60*MIN), bar.loc[t]
    delta = past.close.to_numpy() - now.close.to_numpy()
    trend_ok = (past.volume.to_numpy() > 0) & (now.volume.to_numpy() > 0) & (delta != 0)
    base = np.where(trend_ok, np.sign(delta), 0).astype(int)
    entry = t + delay*MIN
    exit_at = entry + H*MIN
    a, b = m.loc[entry], m.loc[exit_at]
    p, q = a.close.to_numpy(), b.close.to_numpy()
    if rates.index[0] > min(entry) or rates.index[-1] < max(exit_at):
        raise ValueError('funding coverage')
    # Only the first funding event strictly after entry could fall inside the 30m hold.
    j = np.searchsorted(rates.index, entry, side='right')
    event = rates.iloc[j]
    debit = np.where(event.index.to_numpy() <= exit_at,
                     (event.rate * event.mark).to_numpy()*1e4/p, 0.)
    return base, p, q, debit, a.volume.to_numpy() <= 0, b.volume.to_numpy() <= 0


def ninety(old, prices, venue, t, delay):
    orig = old.loc[(old.venue == venue) & (old.period == '90d') & (old.h == H)].set_index('t')
    data = prices.loc[(prices.venue == venue) & (prices.period == '90d') &
                      (prices.h == H) & (prices.delay == delay)].set_index('t')
    for rows in (orig, data):
        if rows.index.has_duplicates or not np.array_equal(rows.index.sort_values(), t):
            raise ValueError('90d clock mismatch')
    base = orig.loc[t].w.to_numpy()
    a, b, debit = data.loc[t, ['entry', 'exit_px', 'fund_bp']].to_numpy().T
    assert np.isfinite(debit).all()
    return base, a, b, debit, ~(a > 0), ~(b > 0)


def net(side, p, q, debit, fee, slip):
    # Expand (1+-fee)*(1+-slip) to compute exact P&L without constructing separate orders.
    f, s = fee/1e4, slip/1e4
    gross = side * (q-p) * (1+f*s)
    both_legs = (q+p) * (f+s)
    return (gross-both_legs)*1e4/p - side*debit


def run(root, out):
    votes = pd.read_csv(root/'locked/calls.csv.gz', usecols=['era', 't', 'h', 'S', 'J'])
    old = pd.read_csv(root/'locked/old.csv.gz', usecols=['period', 'venue', 't', 'h', 'w'])
    prices = pd.read_csv(root.parent/'t9/results/ledger.csv.gz', float_precision='round_trip',
                         usecols=['period', 'venue', 't', 'h', 'delay', 'entry', 'exit_px', 'fund_bp'])
    summary = []
    for era in ('90d', 'prior'):
        g = votes[(votes.h == H) & (votes.era == era)].sort_values('t')
        t = g.t.to_numpy()
        assert np.all(np.diff(t) == 5*MIN)
        assert (g.J.eq(0) | g.J.eq(g.S)).all()
        assert g.S.isin([-1, 0, 1]).all()
        for venue in ('bn', 'okx'):
            for delay in (2, 5):
                arrays = (ninety(old, prices, venue, t, delay) if era == '90d'
                          else earlier(root, venue, t, delay))
                base, p, q, debit, miss_in, miss_out = arrays
                assert np.isin(base, [-1, 0, 1]).all()
                for name in ('S', 'J'):
                    proposed = g[name].to_numpy()
                    eligible = (base != 0) & (proposed != 0)
                    good = eligible & ~miss_in & ~miss_out
                    a, b, u, v, cost = [x[good] for x in (base, proposed, p, q, debit)]
                    before, after = a*(v-u) > 0, b*(v-u) > 0
                    fix = (~before & after).sum()
                    harm = (before & ~after).sum()
                    assert after.sum()-before.sum() == fix-harm
                    row = dict(era=era, venue=venue, h=H, delay=delay, candidate=name,
                               baseline='W' if era == '90d' else 'reverse60',
                               total=len(t), issued=(proposed != 0).sum(),
                               no_base=((proposed != 0) & (base == 0)).sum(), paired=eligible.sum(),
                               entry_missing=(eligible & miss_in & ~miss_out).sum(),
                               exit_missing=(eligible & ~miss_in & miss_out).sum(),
                               both_missing=(eligible & miss_in & miss_out).sum(),
                               n=good.sum(), flat=(u == v).sum(), flipped=(a != b).sum(),
                               fixed=fix, broken=harm, before=before.sum(), after=after.sum(),
                               acc_before=before.mean(), acc_after=after.mean(), funding_n=(cost != 0).sum())
                    for bp, fee, slip in [(14, 5, 2), (30, 10, 5)]:
                        row[f'old{bp}'] = net(a, u, v, cost, fee, slip).mean()
                        row[f'new{bp}'] = net(b, u, v, cost, fee, slip).mean()
                    summary.append(row)
    tbl = pd.DataFrame(summary)
    out.mkdir(exist_ok=True, parents=True)
    tbl.to_csv(out/'recount.csv', index=False, float_format='%.10f')
    print(tbl[tbl.candidate == 'S'].round(6).to_string(index=False))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    run(args.root, args.out)
