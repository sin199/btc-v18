"""LC03. Retain anchor T throughout; use actual elapsed minutes in every row."""
from pathlib import Path
import hashlib
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'lead-side'))
from score import (CUTS, DAY, M, START, changes, coverage, dump, metrics, minutes,
                   np, payment_times, pd, quotes, require, source, tag, timing)

CLOCKS = [(m, (3, 6)) for m in ['Y', 'B', 'X', 'G', 'U', 'D']] + [('X', (2, 5))]


def fixed(folder):
    for line in (HERE/'LOCK.sha256').read_text().splitlines():
        digest, rel = line.split()
        buf = (folder/Path(rel).name).read_bytes()
        require(hashlib.sha256(buf).hexdigest() == digest, rel)
    calls = pd.read_csv(folder/'calls.csv')
    require(len(calls) == 614 and (calls.t.diff().dropna() >= 60*M).all(), 'timeline')
    require(calls[list('YBXGUD')].isin([-1, 1]).all().all(), 'directions')
    return calls.assign(month=pd.to_datetime(calls.t, unit='ms', utc=True).dt.strftime('%Y-%m'))


def replay(calls, bars, market, funds):
    for model, delays in CLOCKS:
        for row in calls.itertuples():
            side = getattr(row, model)
            pair = []
            for lag in delays:
                # Keep T as the origin of freshness even for post-minute forecasts.
                record = tag(row.t, lag, side, bars, market, funds)
                status = timing(record, bars, market[1])
                hit = int(record['actual'] == side)
                first_hit = int(record['touch'] == side)
                relevant = hit and first_hit and record['fresh']
                record.update(model=model, side=side, block=row.block, month=row.month,
                              timing=status, hit=hit, first_hit=first_hit,
                              strict=int(relevant and status == 'confirmed'),
                              possible=int(relevant and status in ('confirmed', 'uncertain')))
                pair.append(record)
            for record in pair:
                record.update(both=pair[0]['hit']*pair[1]['hit'],
                              joint=pair[0]['strict']*pair[1]['strict'],
                              upper=pair[0]['possible']*pair[1]['possible'])
                yield record


def interval(paths):
    days = (CUTS[-1]-CUTS[4])//DAY
    require(days == 730, 'calendar')
    starts = np.random.default_rng(2305).integers(days, size=(10000, (days+6)//7))
    for lag in (3, 6):
        data = paths[paths.lag == lag].pivot(index='t', columns='model', values='hit')
        old = paths[(paths.model == 'X') & (paths.lag == lag-1)].set_index('t')
        require(old.index.equals(data.index), 'different anchors')
        data['Xold'] = old.hit
        tick = (data.index.to_numpy()-CUTS[4])//DAY

        def sums(v):
            daily = np.bincount(tick, weights=v, minlength=days)
            prefix = np.r_[0, np.cumsum(np.r_[daily, daily[:6]])]
            left, last = starts[:, :-1], starts[:, -1]
            return ((prefix[left+7]-prefix[left]).sum(axis=1)
                    + prefix[last+(days-1)%7+1]-prefix[last])

        denom = sums(np.ones(len(tick)))
        require((denom > 0).all(), 'empty draw')
        for other in ('Y', 'B', 'X', 'Xold', 'G'):
            w = data.Y if other == 'Y' else data.Y-data[other]
            lo, hi = np.quantile(sums(w)/denom, [0.025, 0.975])
            yield dict(lag=lag, model='Y' if other == 'Y' else 'Y-'+other,
                       estimate=w.mean(), lo=lo, hi=hi)


def describe(calls, paths, waves):
    summary, recent, months, events, changed, agreement = [], [], [], [], [], []
    for (model, lag), u in paths.groupby(['model', 'lag'], sort=False):
        key = dict(model=model, lag=lag)
        require(np.array_equal(calls.t, u.t), 'reordered')
        for side in (0, 1, -1):
            v = u if not side else u[u.side == side]
            summary.append(dict(**key, side=side, **metrics(v)))
            recent.append(dict(**key, side=side, **metrics(v[v.block >= 10])))
            wave_side = waves if not side else waves[waves.side == side]
            events.append(dict(**key, side=side, **coverage(u, wave_side, lag)))
            if model == 'Y':
                for base in ('X', 'B'):
                    before = paths[(paths.model == base) & (paths.lag == lag)]
                    changed.append(dict(base=base, lag=lag, old_side=side, **changes(before, u, side)))
        for month, z in u.groupby('month'):
            months.append(dict(**key, month=month, longs=(z.side == 1).sum(),
                               shorts=(z.side == -1).sum(), **metrics(z)))
        for m in (0, 1):
            agreement.append(dict(**key, agree=m, **metrics(u[calls.agree.to_numpy() == m])))
    return dict(summary=summary, recent=recent, month=months, waves=events, agree=agreement,
                changed=changed, paired=list(interval(paths)))


def main(bars, arc, out):
    calls = fixed(out)
    perp = minutes(bars, 'perp')
    tape = perp[(CUTS[0]-START)//M:]
    paths = pd.DataFrame(replay(calls, tape, quotes(arc, perp), payment_times(arc)))
    require(len(paths) == 614*14, 'missing settlements')
    old = pd.read_csv(HERE.parent/'lead-side/out/paths.csv', float_precision='round_trip')
    a = old[old.model == 'X'].reset_index(drop=True)
    b = paths[paths.lag.isin([2,5])].reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b, check_exact=True)
    waves = pd.read_csv(source(arc, 'premium/market/waves.csv.gz'))
    waves = waves[(waves.touch >= CUTS[4]) & (waves.touch < CUTS[-1])]
    require(len(waves) == 10314 and waves.touch.is_unique, 'wave set')
    tables = describe(calls, paths, waves)
    dump(paths, out, 'paths')
    for key, rows in tables.items():
        dump(pd.DataFrame(rows), out, key)


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
