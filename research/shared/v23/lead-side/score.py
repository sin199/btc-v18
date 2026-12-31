"""LC02. Reprice each locked side with the RF01 feed and the LC01 lead rule."""
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'receipt-flow'))
from market import (CUTS, DAY, M, START, dump, minutes, np, pd, quotes, require, source)
from settle import tag, payment_times

LAGS = (2, 5)
HISTORY = HERE.parent / 'lead-clock/out/calls.csv'


def check_locked(folder):
    for item in (HERE/'LOCK.sha256').read_text().splitlines():
        expected, path = item.split()
        if path.startswith('out/'):
            with (folder / Path(path).name).open('rb') as f:
                require(hashlib.file_digest(f, 'sha256').hexdigest() == expected, path)


def directions(dest):
    check_locked(dest)
    q = pd.read_csv(dest/'calls.csv', float_precision='round_trip')
    old = pd.read_csv(HISTORY, usecols=['t', 'block', 'V', 'side', 'fade', 'd1'])
    fixed = old[old.V == 1].reset_index(drop=True)
    require(len(q) == 614 and (q.t.diff().iloc[1:] >= 60*M).all(), 'timeline')
    require(q[['t', 'block']].equals(fixed[['t', 'block']]), 'common schedule')
    for model in ('X', 'P'):
        s = q['score_'+model+'2'] + q['score_'+model+'5']
        require(np.array_equal(q[model], np.where(s >= 0, 1, -1)), 'wrong side')
    q['G'], q['R'], q['D1'], q['F'] = fixed.side, -fixed.side, fixed.d1, fixed.fade
    q['U'], q['D'] = 1, -1
    q['month'] = pd.to_datetime(q.t, unit='ms', utc=True).dt.strftime('%Y-%m')
    return q


def timing(item, tape, delay):
    first = item['first']
    if first != 5:
        return 'none' if first < 0 else ('early' if first < 5 else 'confirmed')
    key = (item['t']-CUTS[0])//M + item['lag']+5
    if delay[key] >= item['entry_ms']:
        return 'confirmed'
    if abs(int(tape[key, 0])-item['entry'])*500 >= item['entry']:
        return 'early'
    return 'uncertain'


def replay(q, tape, market, payments):
    records = []
    for model in ['X', 'P', 'G', 'R', 'D1', 'F', 'U', 'D']:
        require(q[model].isin([-1, 1]).all(), 'missing side')
        for row in q.itertuples():
            sign = getattr(row, model)
            pair = []
            for lag in LAGS:
                x = tag(row.t, lag, sign, tape, market, payments)
                clock = timing(x, tape, market[1])
                hit = int(x['actual'] == sign)
                first_hit = int(x['touch'] == sign)
                ok = hit and first_hit and x['fresh']
                x.update(model=model, side=sign, block=row.block, month=row.month,
                         timing=clock, hit=hit, first_hit=first_hit,
                         strict=int(ok and clock == 'confirmed'),
                         possible=int(ok and clock in ('confirmed', 'uncertain')))
                pair.append(x)
            for x in pair:
                x.update(both=pair[0]['hit']*pair[1]['hit'],
                         joint=pair[0]['strict']*pair[1]['strict'],
                         upper=pair[0]['possible']*pair[1]['possible'])
                records.append(x)
    return pd.DataFrame(records)


def metrics(u):
    return dict(n=len(u), hits=u.hit.sum(), both=u.both.sum(),
                first_hits=u.first_hit.sum(), strict=u.strict.sum(),
                possible=u.possible.sum(), joint=u.joint.sum(), joint_upper=u.upper.sum(),
                priced=u.gross.count(), events=u.events.sum(), gross=u.gross.mean(),
                funding=u.funding.mean(), net14=u.net14.mean(), net30=u.net30.mean(),
                profitable=(u.net14 > 0).sum(), timeout=(u['first'] == -1).sum(),
                unknown=(u['first'] == -2).sum(), double=((u['first'] >= 0) & (u.touch == 0)).sum(),
                early=(u.timing == 'early').sum(), uncertain=(u.timing == 'uncertain').sum(),
                fresh=u.fresh.sum())


def coverage(u, w, lag):
    # A 60-minute spacing means each wave matches at most one forecast.
    sent = u.t.to_numpy() + lag*M
    touch = w.touch.to_numpy()
    k = np.searchsorted(sent, touch-29*M)
    ok = k < np.searchsorted(sent, touch-5*M, side='right')
    idx = k[ok]
    right = u.side.to_numpy()[idx] == w.side.to_numpy()[ok]
    late = sent[idx] > w.anchor.to_numpy()[ok]
    return dict(waves=len(w), caught=right.sum(), late=(right & late).sum(),
                wrong=(~right).sum(), silent=(~ok).sum())


def changes(base, other, sign):
    require(np.array_equal(base.t, other.t), 'paired timeline')
    take = np.ones(len(base), bool) if sign == 0 else base.side.to_numpy() == sign
    flips = (base.side.to_numpy() != other.side.to_numpy()) & take
    answer = dict(n=take.sum(), flips=flips.sum())
    for key, prefix in [('hit', ''), ('first_hit', 'first_'), ('strict', 'strict_'),
                        ('joint', 'joint_')]:
        delta = other[key].to_numpy()-base[key].to_numpy()
        answer[prefix+'gained'] = ((delta > 0) & take).sum()
        answer[prefix+'lost'] = ((delta < 0) & take).sum()
        require((delta[~flips & take] == 0).all(), 'change without flip')
    answer['net'] = answer['gained']-answer['lost']
    return answer


def paired(paths):
    days = (CUTS[-1]-CUTS[4])//DAY
    rng = np.random.default_rng(2304)
    starts = rng.integers(days, size=(10000, (days+6)//7))
    rows = []
    for lag in LAGS:
        data = paths[paths.lag == lag].pivot(index='t', columns='model', values='hit')
        tick = (data.index.to_numpy()-CUTS[4])//DAY

        def draws(weights):
            daily = np.bincount(tick, weights=weights, minlength=days)
            cumulative = np.r_[0, np.cumsum(np.r_[daily, daily[:6]])]
            prev, last = starts[:, :-1], starts[:, -1]
            return ((cumulative[prev+7]-cumulative[prev]).sum(axis=1)
                    + cumulative[last+1+(days-1)%7]-cumulative[last])

        size = draws(np.ones(len(tick)))
        require((size > 0).all(), 'empty date sample')
        for model in ['X', 'G', 'P', 'R', 'D1', 'F']:
            weight = data.X if model == 'X' else data.X-data[model]
            lo, hi = np.quantile(draws(weight)/size, [.025, .975])
            rows.append(dict(lag=lag, model='X' if model == 'X' else 'X-'+model,
                             estimate=weight.mean(), lo=lo, hi=hi))
    return pd.DataFrame(rows)


def report(paths, waves):
    totals, recent, months, events, changed = [], [], [], [], []
    for (model, lag), u in paths.groupby(['model', 'lag'], sort=False):
        group = dict(model=model, lag=lag)
        base = paths[(paths.model == 'G') & (paths.lag == lag)]
        for sign in (0, 1, -1):
            rows = u if not sign else u[u.side == sign]
            event_side = waves if not sign else waves[waves.side == sign]
            totals.append(dict(**group, side=sign, **metrics(rows)))
            recent.append(dict(**group, side=sign, **metrics(rows[rows.block >= 10])))
            events.append(dict(**group, side=sign, **coverage(u, event_side, lag)))
            if model != 'G':
                changed.append(dict(**group, old_side=sign, **changes(base, u, sign)))
        for key, z in u.groupby('month'):
            months.append(dict(**group, month=key, longs=(z.side == 1).sum(),
                               shorts=(z.side == -1).sum(), **metrics(z)))
    return dict(paths=paths, summary=totals, recent=recent, month=months,
                changed=changed, paired=paired(paths), waves=events)


def main(folder, arc, dest):
    q = directions(dest)
    perp = minutes(folder, 'perp')
    paths = replay(q, perp[(CUTS[0]-START)//M:], quotes(arc, perp), payment_times(arc))
    w = pd.read_csv(source(arc, 'premium/market/waves.csv.gz'))
    w = w[(w.touch >= CUTS[4]) & (w.touch < CUTS[-1])]
    require(len(w) == 10314 and w.touch.is_unique, 'wave set')
    for name, frame in report(paths, w).items():
        dump(pd.DataFrame(frame), dest, name)


if __name__ == '__main__':
    main(*map(Path, sys.argv[1:]))
