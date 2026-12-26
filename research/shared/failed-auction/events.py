"""Time-ordered BTC sweep population. No labels or costs imported here."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from market import MIN, SPLITS, START, read

ZIP = dict(method='gzip', compresslevel=6, mtime=0)
PRICE = ['s', 'back', 'hold', 'log_age', 'range_bp', 'rms60', 'r15', 'r60', 'r240',
         'r5', 'last', 'tip', 'tip5', 'distance', 'location', 'sin', 'cos', 'weekend']
FLOW = ['repeat', 'repeat_s', 'aggr', 'after_aggr', 'before_aggr', 'relvol', 'after_vol',
        'vs_taker', 'no_taker', 'repeat_flow']
SPOT = ['spot_before', 'spot_hit', 'spot_after', 'spot_aggr', 'spot_after_aggr',
        'spot_tip', 'spot_distance', 'basis', 'ret_spread', 'flow_spread']
DESIGN = {'P': PRICE, 'F': PRICE+FLOW, 'S': PRICE+FLOW+SPOT}


def integers(x, scale):
    out = np.rint(np.nan_to_num(x)*scale).astype(np.int64)
    np.testing.assert_allclose(out/scale, np.nan_to_num(x), atol=1e-8, rtol=0)
    return out


def valid_windows(x, k):
    missing = np.r_[0, np.cumsum(~(x[:, 5] > 0))]
    return missing[k+5] == missing[k-240]


def boundaries(p, begin=START):
    """Use past rolling extrema, excluding the five decision minutes."""
    h, l = integers(p[:, 2:4], 100).T
    prev_hi = pd.Series(h).rolling(240).max().shift().fillna(0).to_numpy('int64')
    prev_lo = pd.Series(l).rolling(240).min().shift().fillna(0).to_numpy('int64')
    at = np.arange(240, len(p)-4)
    at = at[(at + 5)*MIN + begin >= SPLITS['fit'][0]]
    at = at[valid_windows(p, at)]
    # A new high or low must pierce by at least 1 bp. Last equal extreme is >=10m old.
    hi = h[at]*10000 >= prev_hi[at]*10001
    lo = l[at]*10000 <= prev_lo[at]*9999
    k = at[hi ^ lo]
    s = np.where(hi[hi ^ lo], 1, -1)
    prev9 = k[:, None] - np.arange(1, 10)
    last5 = k[:, None] + np.arange(5)
    ok_up = (h[prev9].max(1) < prev_hi[k]) & (l[last5].min(1) > prev_lo[k])
    ok_dn = (l[prev9].min(1) > prev_lo[k]) & (h[last5].max(1) < prev_hi[k])
    sel = np.where(s > 0, ok_up, ok_dn)
    k, s = k[sel], s[sel]
    return k, s, prev_hi[k], prev_lo[k]


def contacts(extremes, closes, s, level):
    """Find latest maximum/minimum and a distinct, separated near-equal test."""
    col = np.arange(240)
    main = 239 - (extremes[:, ::-1] == level[:, None]).argmax(axis=1)
    assert np.array_equal(extremes[np.arange(len(main)), main], level)
    assert (main <= 230).all()
    def offset(x):
        return s[:, None]*(level[:, None]-x)*10000
    near = offset(extremes) <= 5*level[:, None]
    away = offset(closes) >= 10*level[:, None]
    cum = np.column_stack((np.zeros(len(level), int), away.cumsum(1)))
    i = np.minimum(main[:, None], col)
    j = np.maximum(main[:, None], col)
    row = np.arange(len(level))[:, None]
    mid = cum[row, j] > cum[row, i+1]
    ok = near & mid & (j-i >= 20) & (col <= 230)
    second = np.where(ok, col, -1).max(1)
    return 240-main, np.where(second < 0, 0, 240-second)


def rel(a, b):
    return (a/b-1)*1e4


def imbalance(a, ix):
    return 2*a[ix, 7].sum(axis=1)/a[ix, 5].sum(axis=1)-1


def block(p, spot, k, s, high, low):
    """All array subscripts for input bars lie inside [k-240, k+4]."""
    prev = k[:, None] - np.arange(240, 0, -1)
    five = k[:, None] + np.arange(5)
    last = k+4
    t = p[k, 0].astype(np.int64) + 5*MIN
    row = np.arange(len(k))
    level = np.where(s > 0, high, low)
    up = s > 0
    side_col = np.where(up, 2, 3)
    old = integers(p[prev, side_col[:, None]], 100)
    age, other = contacts(old, integers(p[prev, 4], 100), s, level)
    newest = integers(p[five, 4], 100)
    tail = (newest[:, -2:] - level[:, None])*s[:, None]
    back, hold = (tail < 0).all(1), (tail > 0).all(1)
    tip = integers(p[five, side_col[:, None]], 100)
    far = s*(tip*s[:, None]).max(1)
    v, buy = integers(p[k][:, [5, 7]], 10**8).T
    directional = np.where(up, buy, v-buy)
    strong = directional*100 >= 55*v
    taker = np.where(up, p[k, 8], p[k, 6]-p[k, 8])
    assert (taker[directional>0] > 0).all()
    close = p[last, 4]
    price = np.divide(taker, directional/1e8, out=close.copy(), where=directional>0)
    hi5, lo5 = p[five, 2].max(1), p[five, 3].min(1)
    avg = p[prev, 5].mean(1)
    ang = (t//MIN % 1440) * (np.pi/720)
    r5 = rel(close, p[k, 1])
    aggr = 2*buy/v-1
    before = prev[:, -60:]
    repeat = (other > 0).astype(int)
    # Exact buckets for retrospective matching, including lower boundary.
    rb = sum((high-low)*10000 >= b*low for b in (50,100,200))
    db = sum(abs(newest[:, -1]-level)*10000 >= b*level for b in (5,15))
    out = pd.DataFrame(dict(
        t=t, s=s, level_cents=level, age=age, other_age=other,
        range_bin=rb, dist_bin=db, back=back.astype(int), hold=hold.astype(int),
        strong=strong.astype(int), log_age=np.log(age), range_bp=rel(high, low),
        rms60=np.sqrt(np.mean(rel(p[before, 4], p[before, 1])**2, axis=1)),
        r15=rel(p[k-1, 4], p[k-15, 1]), r60=rel(p[k-1, 4], p[k-60, 1]),
        r240=rel(p[k-1, 4], p[k-240, 1]), r5=r5, last=rel(close, p[last, 1]),
        tip=rel(tip[:, 0], level), tip5=rel(far, level), distance=rel(newest[:, -1], level),
        location=np.divide(close-lo5, hi5-lo5, out=np.full(len(t), .5), where=hi5>lo5),
        sin=np.sin(ang), cos=np.cos(ang), weekend=(((t//(1440*MIN)+3)%7) >= 5).astype(int),
        repeat=repeat, repeat_s=repeat*s, aggr=aggr, after_aggr=imbalance(p, five[:, 1:]),
        before_aggr=imbalance(p, prev[:, -15:]), relvol=np.log(p[k, 5]/avg),
        after_vol=np.log(p[five[:, 1:], 5].mean(1)/avg), vs_taker=rel(close, price),
        no_taker=(directional == 0).astype(int), repeat_flow=repeat*aggr,
        trend=np.sign(integers(close, 100)-integers(p[k-10, 1], 100)).astype(int),
        flow=np.sign(2*integers(p[five, 7], 10**8).sum(1) -
                     integers(p[five, 5], 10**8).sum(1)).astype(int)))
    assert np.isfinite(out.to_numpy()).all()
    ok = valid_windows(spot, k)
    out['common'] = ok.astype(int)
    k, last, prev, five, side_col, s = [a[ok] for a in (k, last, prev, five, side_col, s)]
    sl = s*(spot[prev, side_col[:, None]]*s[:, None]).max(1)
    den = spot[last, 4]
    shift = np.median(rel(p[prev, 4], spot[prev, 4]), axis=1)
    a = 2*spot[k, 7]/spot[k, 5]-1
    z = np.column_stack([
        rel(spot[k-1, 4], spot[k-15, 1]), rel(spot[k, 4], spot[k, 1]),
        rel(den, spot[k+1, 1]), a, imbalance(spot, five[:, 1:]),
        rel(spot[k, side_col], sl), rel(den, sl), rel(close[ok], den)-shift,
        r5[ok]-rel(den, spot[k, 1]), aggr[ok]-a])
    assert np.isfinite(z).all()
    out[SPOT] = np.nan
    out.loc[row[ok], SPOT] = z
    return out


def build(p, spot):
    assert np.array_equal(p[:, 0], spot[:, 0])
    candidates = boundaries(p)
    work = []
    for i in range(0, len(candidates[0]), 1024):
        work.append(block(p, spot, *(c[i:i+1024] for c in candidates)))
    frame = pd.concat(work, ignore_index=True)
    frame['period'] = ''
    for name, (begin, end) in SPLITS.items():
        frame.loc[frame.t.between(begin, end-75*MIN), 'period'] = name
    frame = frame[frame.period != ''].reset_index(drop=True)
    assert frame.t.is_unique and frame.t.is_monotonic_increasing
    return frame


if __name__ == '__main__':
    assert __debug__
    folder = Path(sys.argv[1])
    events = build(read(folder, 'perp'), read(folder, 'spot'))
    events.to_csv(sys.argv[2], index=False, mode='x', compression=ZIP, float_format='%.16g')
    print(events.assign(n=1).groupby(['period', 's'])[['n', 'back', 'hold', 'strong', 'repeat', 'common']].sum())
