"""Cross-check native execution counts against all minutes of each available UM day."""
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import json
import sys
import pandas as pd
import numpy as np

from spot.prints.rebuild import series
from spot.prints.audit import matched
from spot.verify_score import scalar, check_summary, close, month_key
from spot.verify_fit import ranking, net
from spot.verify_raw import TEST, M

HERE = Path(__file__).resolve().parent
P = HERE.parent/'prints'
ROOT = HERE.parents[1]
SAVED = HERE/'results'


def check_archive(archive, clock):
    """Independent exact-decimal parser. Also audit whole-day record counts, not just alert windows."""
    counts, lines, amounts = defaultdict(int), defaultdict(int), {}
    want = {int(t+i*M) for t in clock for i in (0, 1)}
    sources = pd.read_csv(ROOT/'sources.csv')
    for r in sources.loc[(sources.tag == 'perp') & (sources.month >= '2023-12')].itertuples():
        zipfile = archive / ('perp-'+r.month+'.zip')
        assert sha256(zipfile.read_bytes()).hexdigest() == r.sha256
        with ZipFile(zipfile) as f, f.open(f.namelist()[0]) as stream:
            labels = stream.readline().decode().strip().split(',')
            assert labels[8:10] == ['count', 'taker_buy_volume']
            prior = -1
            for row in stream:
                v = row.split(b',')
                key = int(v[0])
                assert key > prior and key % M == 0 and int(v[6]) == key+M-1
                day = key//(M*1440)
                counts[day] += int(v[8])
                lines[day] += 1
                prior = key
                if key not in want:
                    continue
                block = [Decimal(v[j].decode())*k for j, k in
                         [(1,100), (2,100), (3,100), (4,100), (5,1000), (9,1000), (8,1)]]
                assert all(x == int(x) for x in block)
                amounts[key] = tuple(map(int, block))
    assert set(amounts) == want
    info = pd.read_csv(P/'rollup.csv').query("kind == 'perp'")
    days = []
    for r in info.itertuples():
        key = pd.Timestamp(r.date, tz='UTC').value//86400000000000
        days.append(dict(day=r.date, records=r.total_records, jumps=r.jump_pairs_day,
                         minute_bars=lines[key], minute_count=counts[key], delta=r.total_records-counts[key]))
    assert len(days) == 592
    return amounts, pd.DataFrame(days)


def reassess(clock, blocks, amounts):
    evidence = pd.read_csv(HERE/'locked/evidence.csv').set_index('t')
    assert list(clock) == list(evidence.index)
    raw = pd.read_csv(P/'locked/inputs.csv').set_index('t')
    names = 'open high low close volume taker_buy count'.split()
    alerts = pd.read_csv(ROOT/'locked/calls.csv.gz').set_index('t').loc[clock]
    scores = []
    for t, bar in zip(clock, blocks, strict=True):
        r = evidence.loc[t]
        assert r['asof'] == t+120000 and r.jump90 == sum(bar[:90, 13]) and r.jump120 == sum(bar[:120, 13])
        good = True
        for offset in (0, 60):
            k = 'm1_' if not offset else 'm2_'
            seen = [v for v in bar[offset:offset+60] if v[7]]
            wanted = amounts[t+offset*1000]
            got = (seen[0][1], max(a[2] for a in seen), min(a[3] for a in seen), seen[-1][4],
                   sum(a[5]+a[6] for a in seen), sum(a[5] for a in seen), sum(a[7] for a in seen))
            for name, supplied, observed in zip(names, wanted, got, strict=True):
                assert r[k+name] == supplied and r[k+'delta_'+name] == observed-supplied
            good &= wanted == got
        assert (r.status == 'ok') == good and good
        split = [bar[:60], bar[60:90]]
        qty, offset_count, close_px = [], [], []
        for segment in split:
            close_px.append(next(int(v[4]) for v in segment[::-1] if v[7]))
            buys = segment[:, 8].sum()
            sells = segment[:, 7].sum()-buys
            qty.append(net(*segment[:, 5:7].sum(axis=0)))
            offset_count.append(net(buys, sells)-qty[-1])
        margin = alerts.at[t, 'G']
        scores.append([margin/1.e8, np.sign(margin), 10000*(close_px[1]/raw.at[t, 'previous']-1),
                       10000*(close_px[1]/close_px[0]-1), *qty, *offset_count])
    x = np.array(scores)
    old = pd.read_csv(P/'locked/decisions.csv').set_index('t')
    weights = json.loads((P/'locked/coef.json').read_text())
    result = pd.read_csv(HERE/'locked/decisions.csv').set_index('t')
    use = clock >= TEST
    assert old.index.equals(result.index) and np.array_equal(clock[use], result.index)
    np.testing.assert_array_equal(result.before, old.usable)
    np.testing.assert_array_equal(result.transition, np.where(old.usable, 'both', 'restored'))
    np.testing.assert_array_equal(result.G, alerts.loc[use, 'G'])
    for k, n in [('A', 6), ('B', 8)]:
        m = weights[k]
        w = np.array(m['coef'])
        def logit(u):
            return ((u-m['mean'])/m['std']) @ w[:, 1:].T + w[:, 0]
        diff = logit(x[:, :n])-logit(-x[:, :n])
        values = np.rint(5.e7*(diff[:, 0]-diff[:, 1])).astype(int)
        np.testing.assert_allclose(values[use], result[k], rtol=0, atol=1)
        np.testing.assert_array_equal(np.sign(values[use]), np.sign(result[k]))
        np.testing.assert_array_equal(ranking(clock, values, use), result[[k+'_n', k+'_le', k+'_keep']])
        assert (result[k][old.usable == 1] == old[k][old.usable == 1]).all()
    return result, old


def analyze(new, old):
    prices = pd.read_csv(P/'results/quote.csv.gz')
    ref = {k: list(x.itertuples()) for k, x in prices[prices.t >= TEST].groupby('lag')}
    arms, results = {}, {}
    all_rows = np.ones(len(old), bool)
    for k in ['A', 'B', 'G']:
        direction = np.sign(new[k].values)
        for field, take in [('', all_rows), ('_on_B', new.B_keep == 1), ('_both', old.usable == 1),
                            ('_restored', old.usable == 0)]:
            arms[k+field] = direction, np.asarray(take)
    arms['A_keep'] = np.sign(new.A.values), new.A_keep.to_numpy(bool)
    arms['old_keep'] = np.sign(old.B.values), old.B_keep.to_numpy(bool)
    for (name, (s, use)) in arms.items():
        for lag in [180, 360]:
            for key, func in [('any', scalar), ('side', matched)]:
                val = pd.DataFrame([func(int(z), row) for z, row in zip(s, ref[lag], strict=True)])
                results[name, lag, key] = val
        for lag in [180, 360]:
            for key in ['any', 'side']:
                left, right = [results[name, d, key] for d in (lag, 540-lag)]
                left['dual'] = left.right*right.right
                if key == 'any':
                    left['early_dual'] = left.early*right.early
    summary = pd.read_csv(SAVED/'summary.csv')
    assert len(summary) == 3*len(results)
    for r in summary.itertuples():
        s, mask = arms[r.model]
        if r.side != 'all':
            mask = mask & (s == (1 if r.side == 'long' else -1))
        check_summary(results[r.model, r.lag, r.reference], mask, r)
    detail = pd.read_csv(SAVED/'ledger.csv.gz')
    for (k, lag), block in detail.groupby(['model', 'lag']):
        left, right = results[k, lag, 'any'], results[k, lag, 'side']
        np.testing.assert_array_equal(block.t, new.index)
        np.testing.assert_array_equal(block.sign, arms[k][0])
        np.testing.assert_array_equal(block.rank_B, new.B_keep)
        np.testing.assert_array_equal(block.previous, old.usable)
        np.testing.assert_array_equal(block.right, left.right)
        np.testing.assert_array_equal(block.side_right, right.right)
        np.testing.assert_array_equal(block.early, left.early)
        close(block.net_bp, left.net_bp)
        close(block.side_net_bp, right.net_bp)
    recall = pd.read_csv(SAVED/'recall.csv')
    waves = pd.read_csv(ROOT/'observed/primary_waves.csv.gz')
    waves = waves[waves.touch >= TEST]
    for (k, lag, shift), frame in recall.groupby(['model', 'lag', 'shift']):
        s, mask = arms[k]
        at = waves.touch.values+shift*1000
        decision = np.zeros(len(waves), int)
        for t0, signal in zip(new.index[mask], s[mask], strict=True):
            j = np.searchsorted(at, t0+lag*1000+5*M)
            if j < len(at) and at[j] <= t0+lag*1000+30*M:
                decision[j] = signal
        for r in frame.itertuples():
            target = waves.side.values
            scope = target != 0 if r.market == 'all' else target == (1 if r.market == 'long' else -1)
            event = (target*decision)[scope]
            assert (r.waves, r.aligned, r.opposite, r.miss) == (
                len(event), (event > 0).sum(), (event < 0).sum(), (event == 0).sum())
    month = np.array([month_key(t) for t in new.index])
    monthly = pd.read_csv(SAVED/'monthly.csv')
    for r in monthly.itertuples():
        s, mask = arms[r.model]
        ok = mask & (month == r.month)
        frame = results[r.model, r.lag, r.reference]
        assert r.n == ok.sum() and r.right == frame.right.values[ok].sum() and r.dual == frame.dual.values[ok].sum()
        assert r.sent == (s[ok] != 0).sum() and r.long == (s[ok] == 1).sum() and r.short == (s[ok] == -1).sum()
    draw = np.random.default_rng(26122692).integers(24, size=(20000, 24))
    rate = {}
    for r in pd.read_csv(SAVED/'stability.csv').itertuples():
        v = monthly[(monthly.model == r.model) & (monthly.lag == r.lag) & (monthly.reference == 'any')]
        n, good = v.n.values, v.right.values
        rates = good[draw].sum(1)/n[draw].sum(1)
        rate[r.model, r.lag] = np.r_[good.sum()/n.sum(), rates]
        close([r.rate, r.low, r.high], [good.sum()/n.sum(), *np.percentile(rates, [2.5, 97.5])])
        assert r.months20 == (v.sent >= 20).sum() and r.joint_months == ((v.sent >= 20) & (10*good >= 7*n)).sum()
        assert (r.minimum, r.maximum, r.sent) == (v.sent.min(), v.sent.max(), v.sent.sum())
    intervals = pd.read_csv(SAVED/'intervals.csv')
    for r in intervals.itertuples():
        delta = rate[r.model, r.lag]-rate[r.control, r.lag]
        close([r.delta, r.low, r.high], [delta[0], *np.percentile(delta[1:], [2.5, 97.5])])
    revisions = pd.read_csv(SAVED/'revisions.csv')
    for r in revisions.itertuples():
        if r.pair in ('G_wait', 'G_earlier_to_B', 'prior_B_wait', 'prior_keep_wait'):
            a = 'G' if r.pair.startswith('G') else 'old_keep'
            sign, mask = arms[a]
            if r.pair == 'prior_B_wait':
                mask = old.usable.eq(1).values
            prior = np.array([sign[j]*(v.end-v.entry) > 0 for j, v in enumerate(ref[r.lag-30])])
            b = 'B' if r.pair == 'G_earlier_to_B' else a
        else:
            k, tail = r.pair.split('_to_B')
            a, b = k+tail, 'B'+tail
            sign, mask = arms[a]
            prior = results[a, r.lag, r.reference].right.values.astype(bool)
        later = results[b, r.lag, r.reference].right.values.astype(bool)
        if r.group != 'all':
            side = -1 if r.group == 'short_to_long' else 1
            mask = mask & (sign == side) & (arms[b][0] == -side)
        both, earlier, now = sum(mask & prior & later), sum(mask & prior), sum(mask & later)
        assert (r.n, r.old, r.new, r.gained, r.lost, r.both, r.neither) == (
            sum(mask), earlier, now, now-both, earlier-both, both, sum(mask)-now-earlier+both)
    limits = pd.read_csv(SAVED/'boundary.csv')
    for r in limits.itertuples():
        mask = arms[r.model][1]
        a, b = [results[r.model, d, r.reference].right.values[mask] for d in (180, 360)]
        joint, first, second = sum(a*b), sum(a), sum(b)
        assert (r.count, r.both, r.first_only, r.second_only, r.neither) == (
            len(a), joint, first-joint, second-joint, len(a)+joint-first-second)
        # Reconstruct the strongest possible weaker score by enumerating feasible counts.
        max_shared = min(480, joint)
        best = max(min(max_shared+i, max_shared+min(second-joint, 480-max_shared-i))
                   for i in range(min(first-joint, 480-max_shared)+1))
        upper = max(k for k in range(len(a)+1) if 10*min(k, joint) >= 7*k)
        assert (r.enough, r.kept, r.need, r.max_first, r.max_second, r.max_weaker_separate,
                r.max_joint, r.min_new_joint, r.max_kept_joint70) == (
                    1, 480, 336, min(first,480), min(second,480), best, max_shared,
                    max(0,336-max_shared), upper)
    return dict(accounts=len(detail), revisions=len(revisions), boundaries=len(limits),
                groups=len(summary), months=len(monthly), recalls=len(recall),
                resampled_intervals=len(intervals))


def run(cache, minute, out):
    if not __debug__:
        raise RuntimeError('checks disabled')
    for label in ['QA_LOCK', 'QA_RESULT']:
        for line in (HERE.parent/(label+'.sha256')).read_text().splitlines():
            h, name = line.split()
            assert sha256((HERE.parent/name).read_bytes()).hexdigest() == h
    t, x = series(cache, P/'readback.csv')
    amounts, stats = check_archive(minute, t)
    new, old = reassess(t, x, amounts)
    check = analyze(new, old)
    check.update(days=len(stats), minutes_of_alerts=len(amounts), all_day_count_disagreements=int((stats.delta != 0).sum()),
                 all_day_record_count=int(stats.records.sum()), all_day_minutes=int(stats.minute_bars.sum()),
                 usable_before=int(old.usable.sum()), usable_after=int(new.usable.sum()),
                 jumps_in_all_days=int(stats.jumps.sum()), directions_checked=len(new)*2)
    out.mkdir()
    stats.to_csv(out/'by_day.csv', index=False)
    (out/'audit.json').write_text(json.dumps(check, indent=2, sort_keys=True)+'\n')
    print(check)


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
