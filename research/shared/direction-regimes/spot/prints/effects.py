"""No search over thresholds. Prespecified RG06 clocks, with side and coverage diagnostics."""
import numpy as np
import pandas as pd

from spot.judgment import MONTHS, SIDES, marks, totals, wave_responses
from spot.source import require
from spot.prints.quote import LAGS

CONTROLS = ['A', 'N', 'G', 'U', 'P', 'X', 'trend', 'fade', 'long_only', 'short_only']
MASTER = ['B'] + CONTROLS + ['trend_raw', 'fade_raw']
MAIN = [150, 330]


def arms(f):
    all_rows = np.ones(len(f), bool)
    z = {k: (np.sign(f[k].values), all_rows) for k in MASTER}
    for k in ['A', 'B', 'G', 'U', 'P', 'X']:
        z[k+'_keep'] = z[k][0], f[k+'_keep'].values == 1
    for k in ['G', 'A', 'B']:
        z[k+'_valid'] = z[k][0], f.usable.values == 1
    for k in ['G', 'A']:
        z[k+'_on_B'] = z[k][0], f.B_keep.values == 1
    return z


def side_terms(q, s):
    """Side-matched first trade within the same 10s window, no substitution on a timeout."""
    x = np.where(s > 0, q.start_buy, q.start_sell)
    y = np.where(s > 0, q.finish_sell, q.finish_buy)
    a = np.where(s > 0, q.start_buy_ms, q.start_sell_ms)
    b = np.where(s > 0, q.finish_sell_ms, q.finish_buy_ms)
    active = s != 0
    ok = (x > 0) & (y > 0) & active
    ratio = y/np.maximum(x, 1)
    gross = np.where(ok, 1.e4*s*(ratio-1), np.nan)
    fee = np.where(ok, q.funding_usdt.values*1.e6*s/np.maximum(x, 1), np.nan)
    net = gross - fee - 7*(1+ratio)
    stress = gross - fee - 15*(1+ratio)
    jump = np.where(s > 0, q.start_buy_jump | q.finish_sell_jump, q.start_sell_jump | q.finish_buy_jump)
    return dict(right=ok & (s*(y-x) > 0), priced=ok, missing=active & ~ok, abstain=~active,
                flat=ok & (x == y), entry_other=ok & (x != q.entry.values),
                end_other=ok & (y != q.end.values), gap_reference=active & (jump != 0),
                wait1s=ok & ((a-q.t.values >= q.lag.values*1000+1000) |
                             (b-q.t.values >= q.lag.values*1000+1801000)),
                gross_bp=gross, funding_bp=fee, net_bp=net, stress_bp=stress, positive=net > 0)


def breakdown(f, data, waves):
    t = f.t.values
    date = pd.to_datetime(t, unit='ms', utc=True).strftime('%Y-%m').values
    summaries, calendar, reach, sides, membership = [], [], [], [], []
    ref = {lag: data[(data.lag == lag) & data.t.isin(t)].reset_index(drop=True) for lag in LAGS}
    require(all(np.array_equal(o.t, t) for o in ref.values()), 'unmatched frame')
    scored = {}
    for k, (s, use) in arms(f).items():
        any_print = {d: marks(s, ref[d]) for d in LAGS}
        by_side = {d: side_terms(ref[d], s) for d in LAGS}
        for lag, raw in any_print.items():
            side = by_side[lag]
            q = ref[lag]
            early = lag if lag < 300 else lag-180
            late = early+180
            meta = dict(model=k, lag=lag)
            raw['dual'] = any_print[early]['right'] & any_print[late]['right']
            raw['early_dual'] = any_print[early]['early'] & any_print[late]['early']
            raw['path_has_jump'] = q.gap_path.values > 0
            raw['reference_jump'] = (q.gap_start.values + q.gap_end.values) > 0
            side['dual'] = by_side[early]['right'] & by_side[late]['right']
            side['lost'] = raw['right'] & ~side['right']
            side['gained'] = ~raw['right'] & side['right']
            scored[k, lag] = s, use, raw, side
            for name, z in SIDES:
                sel = use & (s == z) if z else use
                summaries.append(dict(**meta, side=name, **totals(raw, sel)))
                sides.append(dict(**meta, side=name, **totals(side, sel)))
            for month in MONTHS:
                sub = use & (date == month)
                calendar.append(dict(**meta, month=month, n=sub.sum(), sent=(sub & (s != 0)).sum(),
                                     long=(sub & (s > 0)).sum(), short=(sub & (s < 0)).sum(),
                                     right=raw['right'][sub].sum(), dual=raw['dual'][sub].sum(),
                                     early=raw['early'][sub].sum(), side_right=side['right'][sub].sum()))
            for shift in [0, 59]:
                matched = wave_responses(t, s, use, lag, waves, shift)
                real = waves.side.values
                for label, z in SIDES:
                    sub = (real == z) if z else np.ones(len(real), bool)
                    signal = matched[sub] * real[sub]
                    reach.append(dict(**meta, shift=shift, market=label, waves=len(signal),
                                      aligned=(signal > 0).sum(), opposite=(signal < 0).sum(),
                                      miss=(signal == 0).sum()))
            membership.append(pd.DataFrame(dict(**meta, t=t, sign=s, used=use.astype(int),
                right=raw['right']*1, early=raw['early']*1, side_right=side['right']*1)))
    return scored, dict(summary=pd.DataFrame(summaries), matched=pd.DataFrame(sides),
                        monthly=pd.DataFrame(calendar), recall=pd.DataFrame(reach),
                        ledger=pd.concat(membership, ignore_index=True))


def revisions(scored):
    changes, rejected = [], []

    def compare(old, lo, new, hi, view=2):
        a, ma = scored[old, lo][:2]
        b, mb = scored[new, hi][:2]
        former = scored[old, lo][view]['right']
        latter = scored[new, hi][view]['right']
        base = ma & mb
        segments = {'all': base, 'long_to_short': base & (a > 0) & (b < 0),
                    'short_to_long': base & (a < 0) & (b > 0), 'omitted': base & (a != 0) & (b == 0),
                    'resumed': base & (a == 0) & (b != 0), 'unchanged': base & (a == b)}
        for key, sel in segments.items():
            u, v = former[sel], latter[sel]
            changes.append(dict(reference='any' if view == 2 else 'side', old=old, before=lo,
                                new=new, after=hi, group=key, n=len(u), right_old=u.sum(), right_new=v.sum(),
                                gained=(v & ~u).sum(), lost=(u & ~v).sum(),
                                both=(u & v).sum(), neither=(~u & ~v).sum()))
    for d in MAIN:
        for k in CONTROLS:
            for view in (2, 3):
                compare(k, d, 'B', d, view)
        for k in ('G', 'A'):
            compare(k+'_on_B', d, 'B_keep', d)
            compare(k+'_valid', d, 'B_valid', d)
        for k in ['X', 'P']:
            compare('G', d, k, d)
            compare('G', d, k, d, 3)
        for k in ['G', 'A', 'B', 'U', 'P', 'X', 'X_keep', 'B_keep']:
            compare(k, d-30, k, d)
            compare(k, d, k, d+30)
        for k in ['A', 'B', 'G', 'U', 'P', 'X']:
            s, keep, obs, _ = scored[k+'_keep', d]
            for label, m in [('sent', keep), ('below_rank', ~keep & (s != 0)), ('no_direction', s == 0)]:
                rejected.append(dict(model=k, lag=d, status=label, right_G=scored['G', d][2]['right'][m].sum(),
                                     **totals(obs, m)))
    return pd.DataFrame(changes), pd.DataFrame(rejected)


def resample(calendar):
    rng = np.random.default_rng(26122691)
    ids = rng.integers(24, size=(20000, 24))
    weights = np.vstack([np.ones(24, dtype=int)]+[np.bincount(v, minlength=24) for v in ids])
    rates = {}
    rows, stats = [], []
    for (k, d), frame in calendar.groupby(['model', 'lag']):
        require(frame.month.tolist() == MONTHS.tolist(), 'missing month')
        n = weights @ frame.n.values
        require((n > 0).all(), 'insufficient calendar coverage')
        r = (weights @ frame.right.values) / n
        rates[k, d] = r
        valid = frame.sent >= 20
        achieved = valid & (10*frame.right >= 7*frame.n)
        a, b = np.quantile(r[1:], [.025, .975])
        stats.append(dict(model=k, lag=d, monthly=frame.sent.mean(), min=frame.sent.min(), max=frame.sent.max(),
                          sent=frame.sent.sum(), months20=valid.sum(), joint_months=achieved.sum(),
                          achieved=int(frame.sent.sum() >= 480 and 10*frame.right.sum() >= 7*frame.n.sum()),
                          rate=r[0], low95=a, high95=b))
    for lag in MAIN:
        pool = [rates[k, lag] for k in CONTROLS]
        leader = CONTROLS[int(np.argmax([x[0] for x in pool]))]
        best = np.maximum.reduce(pool)
        for k, opponent in [('B', 'A'), ('B', 'best'), ('B', 'G'), ('B', 'N'), ('X', 'G'),
                            ('B_valid', 'A_valid'), ('B_valid', 'G_valid'), ('B_keep', 'A_on_B'),
                            ('B_keep', 'G_on_B'), ('B_keep', 'A_keep'), ('B_keep', 'G_keep')]:
            main = (lag == 150 and k == 'B' and opponent in ('A', 'best'))
            delta = rates[k, lag] - (best if opponent == 'best' else rates[opponent, lag])
            p = .0125 if main else .025
            a, b = np.quantile(delta[1:], [p, 1-p])
            rows.append(dict(model=k, lag=lag, control=opponent, primary=int(main),
                             leader=leader if opponent == 'best' else opponent, level=1-2*p,
                             delta=delta[0], low=a, high=b))
    return pd.DataFrame(rows), pd.DataFrame(stats)


def boundary(pair1, pair2, size):
    """Oracle counts only. Does not pick or return trades. Same subset under both delays."""
    n = len(pair1)
    common = int((pair1 & pair2).sum())
    one = int(pair1.sum())-common
    two = int(pair2.sum())-common
    if n < size:
        return dict(count=n, both=common, first_only=one, second_only=two, enough=0)
    overlap = min(size, common)
    weaker = overlap + min(one, two, (size-overlap)//2)
    target = (7*size+9)//10
    return dict(count=n, both=common, first_only=one, second_only=two, neither=n-common-one-two,
                enough=1, kept=size, need=target, max_first=min(common+one, size),
                max_second=min(common+two, size), max_weaker_separate=weaker,
                max_joint=overlap, min_new_joint=max(0, target-overlap),
                max_kept_joint70=min(n, common*10//7))


def limits(scored):
    rows = []
    for k in ['G', 'U', 'P', 'X', 'A', 'B', 'B_valid', 'A_keep', 'B_keep', 'G_keep', 'P_keep', 'X_keep']:
        for j, ref in [(2, 'any'), (3, 'side')]:
            s, use = scored[k, 150][:2]
            mask = use & (s != 0)
            p, q = [scored[k, d][j]['right'][mask] for d in MAIN]
            rows.append(dict(model=k, reference=ref, **boundary(p, q, 480)))
    return pd.DataFrame(rows)
