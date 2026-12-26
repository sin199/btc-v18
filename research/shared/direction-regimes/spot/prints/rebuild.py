"""Alternate reconstruction from dated seconds, independent of RG06 signal and quote code."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from spot.prints.readback import HERE, BASE, schedule
from spot.verify_fit import coefficients, net, ranking, truth
from spot.verify_raw import CUT, TEST, START, M, CYCLE, second_paths
from spot.verify_score import close


def series(cache, reference):
    manifest = pd.read_csv(HERE/'rollup.csv').set_index(['kind', 'date'])
    expected = pd.read_csv(HERE/'archives.csv').set_index(['kind', 'date'])
    grid, picked = schedule()
    assert list(manifest.index) == list(expected.index) == list(grid)
    fresh = pd.read_csv(reference).set_index(['kind', 'date'])
    assert set(fresh.index) == {(k, d) for d, _ in picked.values() for k in ['perp', 'spot']}
    pd.testing.assert_frame_equal(manifest.loc[fresh.index, fresh.columns], fresh)
    paths = defaultdict(list)
    for key, slots in grid.items():
        kind, day = key
        meta = manifest.loc[key]
        data = np.load(cache/(kind+'-'+day+'.npy'), allow_pickle=False)
        assert data.shape == (meta.selected_seconds, 14)
        assert expected.at[key, 'sha256'] == meta.zip_sha256
        assert sha256(data.tobytes()).hexdigest() == meta.array_sha256
        assert data[:, 7].sum() == meta.selected_records
        unit = 10**6 if kind == 'spot' and day >= '2025-01-01' else 1000
        offset = 0
        for lo, hi, t in slots:
            a = data[offset:offset+hi-lo]
            for j in [0, 9, 11]:
                live = a[:, j] > 0
                np.testing.assert_array_equal(a[live, j]//unit, np.arange(lo, hi)[live])
            assert (a[:, 8] <= a[:, 7]).all()
            assert ((a[:, 8] > 0) == (a[:, 5] > 0)).all()
            assert ((a[:, 7] > a[:, 8]) == (a[:, 6] > 0)).all()
            if kind == 'perp':
                paths[t].append(a)
            offset += hi-lo
        assert offset == len(data)
    t = np.array(sorted(paths))
    x = np.stack([np.concatenate(paths[k]) for k in t])
    assert x.shape == (980, 2170, 14)
    return t, x


def alternate_fit(t, x, prior):
    truth_df = pd.read_csv(BASE/'tape/results/quotes.csv.gz')
    alerts = pd.read_csv(BASE/'locked/calls.csv.gz').set_index('t').loc[t]
    assert (alerts.G_act == 1).all()
    train_y = truth(alerts, truth_df)
    clock = pd.read_csv(HERE/'locked/inputs.csv').set_index('t')
    weights = json.loads((HERE/'locked/coef.json').read_text())
    holdout = pd.read_csv(HERE/'locked/decisions.csv').set_index('t')
    y = []
    features = []
    use = []
    for ms, a, before in zip(t, x, prior, strict=True):
        q = clock.loc[ms]
        assert q.G == alerts.at[ms, 'G'] and q.previous == before
        active = a[:90, 7] > 0
        gaps = int(a[:90, 13].sum())
        valid = bool(active[:60].any() and active[60:].any() and not gaps)
        assert q.jumps == gaps and q.usable == int(valid)
        use.append(valid)
        p, v, extra = [], [], []
        for k, block in [('60', a[:60]), ('30', a[60:90])]:
            b = [row for row in block if row[7]]
            price = int(b[-1][4]) if b else 0
            qty_buy = sum(row[5] for row in b)
            qty_sell = sum(row[6] for row in b)
            count_buy = sum(row[8] for row in b)
            count_sell = sum(row[7]-row[8] for row in b)
            assert [q[col+k] for col in ['last', 'buy', 'sell', 'nb', 'ns']] == [
                price, qty_buy, qty_sell, count_buy, count_sell]
            if valid:
                p.append(price)
                v.append(net(qty_buy, qty_sell))
                extra.append(net(count_buy, count_sell)-v[-1])
        if valid:
            features.append([q.G/1.e8, np.sign(q.G), (p[1]/before-1)*1.e4, (p[1]/p[0]-1)*1.e4,
                             *v, *extra])
            y.append(np.sign(p[1]-before))
        else:
            features.append([np.nan]*8)
            y.append(0)
    now = np.array(features)
    old = np.r_[np.full((1, 2), np.nan), now[:-1, 6:]]
    test = t >= TEST
    np.testing.assert_array_equal(holdout.index, t[test])
    np.testing.assert_array_equal(np.array(y)[test], holdout.trend_raw)
    np.testing.assert_array_equal(np.array(use)[test], holdout.usable)
    np.testing.assert_array_equal(holdout.trend_raw, -holdout.fade_raw)
    report = {}
    for key, design in [('A', now[:, :6]), ('B', now), ('N', np.c_[now[:, :6], old])]:
        pred, exact, err = coefficients(key, design, train_y, t < CUT, weights[key])
        np.testing.assert_array_equal(np.sign(pred[test]), np.sign(holdout[key]))
        np.testing.assert_allclose(exact[test], holdout[key], rtol=0, atol=1)
        np.testing.assert_array_equal(ranking(t, exact, test),
                                      holdout[[key+'_n', key+'_le', key+'_keep']])
        np.testing.assert_array_equal(ranking(t, pred, test)[:, 2], holdout[key+'_keep'])
        report[key] = err
    assert (holdout.G == alerts.loc[holdout.index, 'G']).all()
    return holdout, report


def compare_paths(t, x, agg, results):
    z = second_paths(agg, t)
    compressed = pd.read_csv(results/'compare_seconds.csv.gz').set_index('t')
    for ms, u, v in zip(t, x, z, strict=True):
        w = compressed.loc[ms]
        different = u[:2160, :7] != v[:, :7]
        assert w.raw == u[:2160, 7].sum() and w.aggregated == v[:, 7].sum()
        assert w.changed == np.sum(np.logical_or.reduce(different, axis=1))
        assert w.changed_ms == np.count_nonzero(different[:, 0])
        assert w.changed_price == np.count_nonzero(np.sum(different[:, 1:5], axis=1))
        assert w.changed_volume == np.count_nonzero(np.sum(different[:, 5:7], axis=1))
        assert w.front_changed == np.count_nonzero(np.sum(different[:90], axis=1))
        assert w.front_jumps == u[:90, 13].sum() and w.jumps == u[:2160, 13].sum()
        for k, sl in [('60', slice(0, 60)), ('30', slice(60, 90))]:
            for name, j in [('buy', 5), ('sell', 6)]:
                assert w[name+k+'_delta'] == u[sl, j].sum() - v[sl, j].sum()


def at(x, start, j):
    for k in range(start, start+10):
        if x[k, j] > 0:
            return int(x[k, j]), int(x[k, j+1]), int(x[start:k+1, 13].sum() > 0)
    return 0, 0, int(x[start:start+10, 13].sum() > 0)


def verify_references(t, x, prior, fees, folder):
    quotes = pd.read_csv(folder/'quote.csv.gz').sort_values(['t', 'lag'])
    agg = pd.read_csv(BASE/'tape/results/quotes.csv.gz').set_index(['t', 'lag'])
    changes = pd.read_csv(folder/'compare_quotes.csv.gz').set_index(['t', 'lag'])
    assert len(quotes) == 5880 and len(changes) == 3920
    assert not quotes.duplicated(['t', 'lag']).any()
    for r in quotes.itertuples():
        i = np.searchsorted(t, r.t)
        assert t[i] == r.t
        bars = x[i]
        d = r.lag
        p, q, gap = at(bars, d, 0)
        u, v, other = at(bars, d+1800, 0)
        assert (p, q, u, v, gap, other) == (r.entry_ms, r.entry, r.end_ms, r.end, r.gap_start, r.gap_end)
        ok = bool(q and v)
        assert r.valid == r.full == int(ok)
        assert r.gap_path == int(bars[:d+1800, 13].sum() > 0)
        for target, j in [('start', d), ('finish', d+1800)]:
            for name, col in [('buy', 9), ('sell', 11)]:
                key = target+'_'+name
                assert at(bars, j, col) == (getattr(r, key+'_ms'), getattr(r, key), getattr(r, key+'_jump'))
        event = (r.t//CYCLE+1)*CYCLE
        assert r.events == int(r.t+1000*d < event <= r.t+1000*(d+1800))
        fund = float(fees[event]) if r.events else 0.
        close(fund, r.funding_usdt)
        close(fund*1.e6/q if ok else np.nan, r.carry_bp)
        for block, ref, target in [(bars[:d], prior[i], r.pre_sec),
                                   (bars[d:d+1800], q, r.hit_sec)]:
            top = (block[:, 7] > 0) & (block[:, 2]*500 >= 501*ref) & (ref > 0)
            bottom = (block[:, 7] > 0) & (block[:, 3]*500 <= 499*ref) & (ref > 0)
            idx = np.flatnonzero(top | bottom)
            assert (int(idx[0]) if len(idx) else -1) == target
        assert r.side == (int(top[idx[0]])-int(bottom[idx[0]]) if len(idx) else 0)
        if d in (120, 150, 300, 330):
            before = agg.loc[r.t, d]
            delta = changes.loc[r.t, d]
            for col in ('entry', 'end', 'entry_ms', 'end_ms', 'pre_sec', 'hit_sec', 'side'):
                assert getattr(r, col) - before[col] == delta[col+'_change']
            assert delta.before == np.sign(before.end-before.entry)*before.valid
            assert delta.after == np.sign(r.end-r.entry)*r.valid
    return quotes[quotes.t >= TEST].reset_index(drop=True)


def inspect_spot(cache):
    """Separate check of the 90-second features against the 36 fresh aggregate samples."""
    _, months = schedule()
    expected = pd.read_csv(HERE.parent/'features/cash.csv').set_index('t')
    cross = pd.read_csv(HERE/'results/spot_check.csv').set_index('t')
    changes = []
    for day, t in months.values():
        raw = np.load(cache/('spot-'+day+'.npy'), allow_pickle=False)
        assert len(raw) == 90
        first = raw[:60][raw[:60, 7] > 0]
        rest = raw[60:][raw[60:, 7] > 0]
        other = expected.loc[t]
        check = cross.loc[t]
        assert check.day == day and check.seconds == 90 and check.prints == raw[:, 7].sum()
        assert check.buy_diff_satoshi == raw[:, 5].sum()-other.buy60-other.buy30
        assert check.sell_diff_satoshi == raw[:, 6].sum()-other.sell60-other.sell30
        snapshot = [first[0, 1], first[:, 2].max(), first[:, 3].min(), first[-1, 4], rest[-1, 4],
                    *first[:, 5:7].sum(0), *rest[:, 5:7].sum(0)]
        differs = bool(np.any(other.iloc[:9].values != snapshot))
        if differs:
            assert check.changed_seconds > 0
            changes.append(int(t))
    return changes
