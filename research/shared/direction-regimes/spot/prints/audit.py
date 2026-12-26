"""Independent accounting on raw executions. No imports from the primary RG06 implementation."""
from datetime import datetime, timezone
import json
from hashlib import sha256
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from spot.prints.readback import HERE, BASE
from spot.prints.rebuild import series, alternate_fit, compare_paths, verify_references, inspect_spot
from spot.verify_raw import CUT, TEST, START, M, find_waves, minute_inputs
from spot.verify_score import scalar, close, check_summary

OUT = HERE/'results'


def matched(s, r):
    long = s == 1
    a = r.start_buy if long else r.start_sell
    b = r.finish_sell if long else r.finish_buy
    ts0 = r.start_buy_ms if long else r.start_sell_ms
    ts1 = r.finish_sell_ms if long else r.finish_buy_ms
    jumps = (r.start_buy_jump+r.finish_sell_jump) if long else (r.start_sell_jump+r.finish_buy_jump)
    ok = bool(s and a and b)
    to_wait = max(ts0-r.t-1000*r.lag, ts1-r.t-1000*r.lag-1800000)
    gross = 10000*s*(b-a)/a if ok else np.nan
    fund = 1000000*s*r.funding_usdt/a if ok else np.nan
    net = gross-fund-7*(a+b)/a if ok else np.nan
    return dict(right=bool(ok and s*(b-a) > 0), abstain=s == 0, missing=(s != 0 and not ok),
                flat=ok and a == b, priced=ok, positive=net > 0, wait1s=ok and to_wait >= 1000,
                gap_reference=(s != 0 and jumps > 0), entry_other=ok and a != r.entry,
                end_other=ok and b != r.end, gross_bp=gross, funding_bp=fund, net_bp=net,
                stress_bp=gross-fund-15*(a+b)/a if ok else np.nan)


def masks(f, name):
    active = np.ones(len(f), bool)
    if name.endswith('_on_B'):
        active = f.B_keep.to_numpy(bool)
    if name.endswith('_valid'):
        active = f.usable.to_numpy(bool)
    if name.endswith('_keep'):
        active = f[name].to_numpy(bool)
    return np.sign(f[name if name in ('trend_raw', 'fade_raw', 'long_only', 'short_only')
                      else name.split('_')[0]].values), active


def accounts(f, quotes, waves):
    ledger = pd.read_csv(OUT/'ledger.csv.gz')
    assert len(ledger) == 144*665 and not ledger.duplicated(['t', 'lag', 'model']).any()
    t = f.index.values
    month = np.array([datetime.fromtimestamp(v/1000, timezone.utc).strftime('%Y-%m') for v in t])
    prices = {d: list(table.itertuples()) for d, table in quotes.groupby('lag')}
    frames = {}
    for d, price in prices.items():
        assert np.array_equal(t, [o.t for o in price])
        for side in [-1, 0, 1]:
            aa = pd.DataFrame([scalar(side, q) for q in price])
            aa['path_has_jump'] = [q.gap_path for q in price]
            aa['reference_jump'] = [int(q.gap_start or q.gap_end) for q in price]
            bb = pd.DataFrame([matched(side, q) for q in price])
            bb['gained'] = (bb.right & ~aa.right.astype(bool)).astype(int)
            bb['lost'] = (~bb.right & aa.right.astype(bool)).astype(int)
            frames[d, side] = (aa, bb)
    arms = {}
    for (key, d), x in ledger.groupby(['model', 'lag']):
        s, sel = masks(f, key)
        np.testing.assert_array_equal(x.t, t)
        np.testing.assert_array_equal(x.sign, s)
        np.testing.assert_array_equal(x.used, sel)
        tables = []
        for j in [0, 1]:
            a = frames[d, 1][j].copy()
            for side in [0, -1]:
                a.loc[s == side] = frames[d, side][j].loc[s == side]
            tables.append(a)
        np.testing.assert_array_equal(x[['right', 'early']].values, tables[0][['right', 'early']].values)
        np.testing.assert_array_equal(x.side_right, tables[1].right)
        arms[key, d] = (s, sel, *tables)
    for (key, lag), (_, _, any_trade, side) in arms.items():
        other = arms[key, lag+180 if lag < 300 else lag-180]
        any_trade['dual'] = any_trade.right*other[2].right
        any_trade['early_dual'] = any_trade.early*other[2].early
        side['dual'] = (side.right & other[3].right).astype(int)
    for label, j in [('summary', 2), ('matched', 3)]:
        table = pd.read_csv(OUT/(label+'.csv'))
        assert len(table) == 432
        for r in table.itertuples():
            arm = arms[r.model, r.lag]
            s, use = arm[:2]
            if r.side != 'all':
                use = use & (s == (1 if r.side == 'long' else -1))
            check_summary(arm[j], use, r)
    rejected = pd.read_csv(OUT/'rejected.csv')
    for r in rejected.itertuples():
        s, keep, x, _ = arms[r.model+'_keep', r.lag]
        sel = {'sent': keep, 'no_direction': s == 0, 'below_rank': ~keep & (s != 0)}[r.status]
        assert r.right_G == arms['G', r.lag][2].right[sel].sum()
        check_summary(x, sel, r)
    months = pd.read_csv(OUT/'monthly.csv')
    assert len(months) == 144*24
    for (k, d), group in months.groupby(['model', 'lag']):
        s, use, raw, side = arms[k, d]
        for row in group.itertuples():
            m = use & (month == row.month)
            assert row.sent == np.sum(s[m] != 0) and row.n == m.sum()
            assert (row.long, row.short) == ((s[m] > 0).sum(), (s[m] < 0).sum())
            assert row.right == raw.right.values[m].sum() and row.early == raw.early.values[m].sum()
            assert row.dual == raw.dual.values[m].sum() and row.side_right == side.right.values[m].sum()
    reach = pd.read_csv(OUT/'recall.csv')
    assert len(reach) == 864
    for (k, d, move), group in reach.groupby(['model', 'lag', 'shift']):
        s, use = arms[k, d][:2]
        hit = waves.touch.values + move*1000
        prediction = np.zeros(len(hit), int)
        for stamp, v in zip(t[use]+d*1000, s[use]):
            j = np.searchsorted(hit, stamp+5*M)
            if j < len(hit) and hit[j] <= stamp+30*M:
                assert prediction[j] == 0
                prediction[j] = v
        for r in group.itertuples():
            real = waves.side.values
            flag = np.ones(len(real), bool) if r.market == 'all' else (real == (1 if r.market == 'long' else -1))
            count = prediction[flag]*real[flag]
            assert r.waves == len(count)
            assert [r.opposite, r.miss, r.aligned] == np.bincount(count+1, minlength=3).tolist()
    return arms, months


def diagnostics(arms, months):
    flips = pd.read_csv(OUT/'flips.csv')
    for r in flips.itertuples():
        j = 2 if r.reference == 'any' else 3
        a, b = arms[r.old, r.before], arms[r.new, r.after]
        codes = 10*a[0]+b[0]
        mask = a[1] & b[1]
        if r.group != 'all':
            values = dict(long_to_short=[9], short_to_long=[-9], omitted=[-10, 10],
                          resumed=[-1, 1], unchanged=[-11, 0, 11])
            mask &= np.isin(codes, values[r.group])
        change = a[j].right.values[mask].astype(int)*2 + b[j].right.values[mask].astype(int)
        tally = np.bincount(change, minlength=4)
        assert [r.neither, r.gained, r.lost, r.both] == tally.tolist()
        assert r.n == mask.sum() and r.right_old == r.lost+r.both and r.right_new == r.gained+r.both
    border = pd.read_csv(OUT/'boundary.csv')
    for row in border.itertuples():
        j = 2 if row.reference == 'any' else 3
        s, saved = arms[row.model, 150][:2]
        sub = saved & (s != 0)
        a, b = [arms[row.model, d][j].right.to_numpy(bool)[sub] for d in [150, 330]]
        assert row.count == len(a) and row.both == (a & b).sum()
        assert row.first_only == (a & ~b).sum() and row.second_only == (b & ~a).sum()
        assert row.enough == (len(a) >= 480)
        if not row.enough:
            continue
        # Same-subset per-lag upper bound by enumerating possible allocations
        # between 150-only hits and 330-only hits. The common hits always come first.
        n = min(int(row.both), 480)
        possible = []
        for left in range(min(480-n, row.first_only)+1):
            right = min(row.second_only, 480-n-left)
            if 480-n-left-right <= (~a & ~b).sum():
                possible.append(min(n+left, n+right))
        assert max(possible) == row.max_weaker_separate
        assert row.max_first == min(480, a.sum()) and row.max_second == min(480, b.sum())
        assert row.max_joint == n and row.min_new_joint == max(0, 336-n)
        assert row.max_kept_joint70 == max(k for k in range(len(a)+1) if k*7 <= row.both*10)
    rates = {}
    idx = np.random.default_rng(26122691).integers(0, 24, size=(20000, 24))
    stable = pd.read_csv(OUT/'stability.csv').set_index(['model', 'lag'])
    for (k, lag), g in months.groupby(['model', 'lag']):
        v = g.sort_values('month')
        good, n = v.right.values, v.n.values
        raw = good[idx].sum(1)/n[idx].sum(1)
        rates[k, lag] = np.r_[sum(good)/sum(n), raw]
        r = stable.loc[k, lag]
        assert (r.sent, r['min'], r['max']) == (v.sent.sum(), v.sent.min(), v.sent.max())
        assert r.months20 == (v.sent >= 20).sum()
        assert r.joint_months == ((v.sent >= 20) & (good*10 >= n*7)).sum()
        assert r.achieved == (v.sent.sum() >= 480 and good.sum()*10 >= n.sum()*7)
        close([r.low95, r.high95], np.percentile(raw, [2.5, 97.5]))
    intervals = pd.read_csv(OUT/'intervals.csv')
    pool = 'A N G U P X trend fade long_only short_only'.split()
    for r in intervals.itertuples():
        base = np.maximum.reduce([rates[k, r.lag] for k in pool]) if r.control == 'best' else rates[r.control, r.lag]
        assert base[0] == rates[r.leader, r.lag][0]
        diff = rates[r.model, r.lag]-base
        tail = 1.25 if r.primary else 2.5
        close([r.delta, r.low, r.high], [diff[0], *np.percentile(diff[1:], [tail, 100-tail])])
    return dict(flips=len(flips), intervals=len(intervals), bound_rows=len(border))


def run(cache, second, minute, reference, out):
    if not __debug__:
        raise RuntimeError('normal Python required')
    for name in ['PRINT_LOCK', 'PRINT_RESULT']:
        for line in (HERE.parent/(name+'.sha256')).read_text().splitlines():
            h, file = line.split()
            assert sha256((HERE.parent/file).read_bytes()).hexdigest() == h
    t, x = series(cache, reference)
    g = pd.read_csv(BASE/'locked/calls.csv.gz')
    subset = ((g.common == 1) & (g.G != 0) & (g.t >= START) & (g.t + 36*M <= CUT)) | (
        (g.t >= TEST) & (g.G_act == 1))
    bars, fees, _, _ = minute_inputs(minute, g.loc[subset, ['t', 'G', 'G_act']].set_index('t'))
    waves = find_waves(bars)
    previous = bars[(t-START)//M-1, 3]
    holdout, errors = alternate_fit(t, x, previous)
    compare_paths(t, x, second, OUT)
    quotes = verify_references(t, x, previous, fees, OUT)
    print('verified models and 5880 references', flush=True)
    old = pd.read_csv(HERE.parent/'locked/decisions.csv').set_index('t')
    assert old.index.equals(holdout.index)
    f = old.join(holdout.drop(columns='G'))
    groups, monthly = accounts(f, quotes, waves)
    report = diagnostics(groups, monthly)
    report.update(sample_archives=72, spot_input_disagreements=inspect_spot(cache), seconds=int(x.shape[0]*x.shape[1]), quote_pairs=len(t)*6,
                  monthly=len(monthly), model_direction_checks=3*len(f), changed_directions=0,
                  executions_in_windows=int(x[:, :, 7].sum()), max_abs_weight_error=errors,
                  ledger_rows=len(groups)*len(f), coverage_rows=len(groups)*6, market_waves=len(waves))
    with out.open('x') as fd:
        json.dump(report, fd, indent=2, sort_keys=True)
        fd.write('\n')
    print(report)


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
