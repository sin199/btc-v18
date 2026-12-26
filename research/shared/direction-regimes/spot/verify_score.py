"""Independent scalar checks of the entire 24-month post-lock ledger and summary tables."""
from datetime import datetime, timezone
import numpy as np
import pandas as pd

from spot.verify_raw import HERE, M, TEST

WHERE = HERE / 'results'
RIVALS = ('U', 'P', 'G', 'Z', 'trend', 'fade', 'cash', 'cash_fade',
          'buy', 'sell', 'long_only', 'short_only')


def close(actual, expected):
    np.testing.assert_allclose(actual, expected, equal_nan=True, atol=2.e-9, rtol=2.e-9)


def group(f, name):
    base = name
    keep = np.ones(len(f), bool)
    if name.endswith('_on_X'):
        base = name[0]
        keep = f.X_keep.values == 1
    elif name == 'G_book':
        base = 'G'
        keep = f.screen.values == 1
    elif name.endswith('_keep'):
        base = name[0]
        keep = f[name].to_numpy(bool)
    s = np.sign(f[base].to_numpy())
    return s, keep


def month_key(t):
    return datetime.fromtimestamp(t/1000, timezone.utc).strftime('%Y-%m')


def scalar(direction, r):
    # Full historical quote availability has been checked upstream.
    assert r.full and r.valid and r.entry and r.end
    s = int(direction)
    right = int(s * (int(r.end)-int(r.entry)) > 0)
    if not s:
        label = 'unknown'
    elif r.pre_sec != -1:
        label = 'previous'
    elif r.hit_sec == -1:
        label = 'untouched'
    elif r.hit_sec < 300:
        label = 'too_fast'
    elif not r.side:
        label = 'tied'
    elif s != r.side:
        label = 'opposite'
    elif not right:
        label = 'reversed'
    else:
        label = 'early'
    gross = s*10000*(r.end-r.entry)/r.entry if s else np.nan
    funding = s*r.carry_bp if s else np.nan
    net = gross - funding - (7*r.entry + 7*r.end)/r.entry
    stress = gross - funding - (15*r.entry + 15*r.end)/r.entry
    rec = dict(right=right, flat=int(r.end == r.entry), abstain=int(not s), priced=int(bool(s)),
               gross_bp=gross, funding_bp=funding, net_bp=net, stress_bp=stress, missing=0,
               positive=int(net > 0))
    for name in ['unknown', 'previous', 'untouched', 'too_fast', 'tied', 'opposite', 'reversed', 'early']:
        rec[name] = int(label == name)
    return rec


def check_summary(d, use, row):
    n = int(use.sum())
    assert row.n == n
    ints = [k for k in d if not k.endswith('_bp')]
    assert d.loc[use, ints].sum().to_list() == [getattr(row, k) for k in ints]
    floats = [k for k in d if k.endswith('_bp')]
    close(d.loc[use, floats].mean().to_numpy(), [getattr(row, k) for k in floats])
    close(d.loc[use, 'right'].mean(), row.rate)


def verify_clock(f, quotes, waves):
    t = f.index.to_numpy()
    dates = np.array([month_key(v) for v in t])
    q = {lag: list(frame.itertuples()) for lag, frame in quotes[quotes.t >= TEST].groupby('lag')}
    ledger = pd.read_csv(WHERE/'ledger.csv.gz')
    assert len(ledger) == 60*665 and not ledger.duplicated(['model', 'lag', 't']).any()
    groups = {}
    for (k, d), sub in ledger.groupby(['model', 'lag']):
        assert np.array_equal(sub.t, t)
        s, keep = group(f, k)
        np.testing.assert_array_equal(s, sub.sign)
        np.testing.assert_array_equal(keep, sub.used)
        table = pd.DataFrame([scalar(v, r) for v, r in zip(s, q[d], strict=True)])
        b = pd.DataFrame([scalar(v, r) for v, r in zip(s, q[d+180 if d < 300 else d-180], strict=True)])
        for key, how in [('dual', 'right'), ('early_dual', 'early')]:
            table[key] = b[how]*table[how]
        cols = ['right', 'early', 'dual', 'early_dual', 'priced', 'net_bp', 'stress_bp']
        close(table.loc[keep, cols].values, sub.loc[keep, cols].values)
        assert sub.loc[~keep, cols].isna().all().all()
        groups[k, d] = (s, keep, table)
    assert len(groups) == 60
    monthly = pd.read_csv(WHERE/'monthly.csv')
    for file in ['summary', 'halves', 'monthly', 'rejected']:
        frame = pd.read_csv(WHERE/(file+'.csv'))
        for r in frame.itertuples():
            s, keep, d = groups[r.model, r.lag]
            use = keep.copy()
            if file == 'rejected':
                flag = groups[r.model+'_keep', r.lag][1]
                use = flag.copy() if r.status == 'retained' else ~flag
            if file != 'monthly' and r.side != 'all':
                use &= s == (1 if r.side == 'long' else -1)
            if file == 'monthly':
                use &= (dates == r.month)
                assert (r.long, r.short) == ((s[use] > 0).sum(), (s[use] < 0).sum())
            elif file == 'halves':
                use &= ((dates < '2025-12') if r.half == 1 else (dates >= '2025-12'))
            elif file == 'rejected':
                assert r.right_g == groups['G', r.lag][2].right.values[use].sum()
            check_summary(d, use, r)
    changes = pd.read_csv(WHERE/'flips.csv')
    for r in changes.itertuples():
        a, ma, p = groups[r.old, r.before]
        b, mb, z = groups[r.new, r.after]
        unique = {'all': True, 'same': (a == b) & (a != 0), 'long_to_short': (a == 1) & (b == -1),
                  'short_to_long': (a == -1) & (b == 1), 'abstained_either': (a == 0) | (b == 0)}
        sel = ma & mb & unique[r.revision]
        diff = p.right.values[sel]*2 + z.right.values[sel]
        neither, saved, lost, both = np.bincount(diff, minlength=4)
        assert (r.n, r.correct_before, r.correct_after, r.gained, r.lost, r.both, r.neither) == (
            sel.sum(), both+lost, both+saved, saved, lost, both, neither)
    filters = pd.read_csv(WHERE/'filters.csv')
    for r in filters.itertuples():
        _, ma, aa = groups[r.left, r.lag]
        _, mb, bb = groups[r.right, r.lag]
        both = ma.astype(int)*2+mb.astype(int)
        m = both == ['neither', 'right_only', 'left_only', 'both'].index(r.membership)
        assert (r.n, r.left_correct, r.right_correct) == (m.sum(), aa.right[m].sum(), bb.right[m].sum())
    recalls = pd.read_csv(WHERE/'recall.csv')
    # Forward search from each alert to independent touches. Never select an
    # alert in retrospect from the direction of the wave.
    for (k, lag, shift), frame in recalls.groupby(['model', 'lag', 'shift']):
        s, use, _ = groups[k, lag]
        hit = waves.touch.values + 1000*shift
        aligned = np.zeros(len(hit), int)
        for at, side in zip(t[use] + lag*1000, s[use], strict=True):
            j = np.searchsorted(hit, at + 5*M)
            if j < len(hit) and hit[j] <= at + 30*M:
                assert aligned[j] == 0
                aligned[j] = side
        for r in frame.itertuples():
            sel = (waves.side.values == 1 if r.market == 'long' else waves.side.values == -1
                   if r.market == 'short' else np.ones(len(hit), bool))
            outcome = aligned[sel] * waves.side.values[sel]
            assert [r.waves, r.aligned, r.opposite, r.miss] == [
                len(outcome), sum(outcome > 0), sum(outcome < 0), sum(outcome == 0)]
    return monthly, dict(ledger=len(ledger), pair_rows=len(changes), recall_rows=len(recalls),
                         months=len(monthly), filters=len(filters))


def bootstrap(monthly):
    draw = np.random.default_rng(26122690).integers(24, size=(20000, 24))
    rates = {}
    stable = pd.read_csv(WHERE/'stability.csv')
    for (k, d), x in monthly.groupby(['model', 'lag']):
        rows = x.sort_values('month')
        v = rows.n.to_numpy()
        h = rows.right.to_numpy()
        rate = h[draw].sum(axis=1) / v[draw].sum(axis=1)
        rates[k, d] = np.r_[h.sum()/v.sum(), rate]
        r = stable[(stable.model == k) & (stable.lag == d)].iloc[0]
        assert (r.n, r['min'], r['max'], r.months20, r.joint_months, r.goal) == (
            v.sum(), v.min(), v.max(), sum(v >= 20), sum((v >= 20) & (h*10 >= v*7)),
            int(v.sum() >= 480 and h.sum()*10 >= v.sum()*7))
        close([r.rate, r.n_per_month, r.low95, r.high95],
              [h.sum()/v.sum(), v.mean(), *np.percentile(rate, [2.5, 97.5])])
    intervals = pd.read_csv(WHERE/'intervals.csv')
    for r in intervals.itertuples():
        d = r.lag
        if r.control == 'best':
            ref = np.maximum.reduce([rates[k, d] for k in RIVALS])
            assert ref[0] == rates[r.leader, d][0]
        else:
            ref = rates[r.control, d]
        delta = rates[r.model, d] - ref
        level = 97.5 if r.primary else 95
        p = (100-level)/2
        close([r.delta, r.low, r.high, r.level],
              [delta[0], *np.percentile(delta[1:], [p, 100-p]), level/100])
    assert len(intervals) == 32 and intervals.primary.sum() == 2
    return len(intervals)
