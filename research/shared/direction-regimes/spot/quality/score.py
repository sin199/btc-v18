"""Link the published RG07 decisions only to prices at 180 and 360 seconds."""
from hashlib import sha256
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from spot.source import HERE, ROOT, TEST, require
from spot.judgment import MONTHS, SIDES, WAVES, marks, totals, read_pinned, wave_responses
from spot.prints.effects import side_terms, boundary

LATE = [180, 360]
PACK = {'method': 'gzip', 'compresslevel': 7, 'mtime': 0}


def read(locked):
    for manifest in ('PRINT_LOCK', 'PRINT_RESULT', 'QA_LOCK'):
        for row in (HERE/(manifest+'.sha256')).read_text().splitlines():
            digest, path = row.split()
            loc = locked/Path(path).name if manifest == 'QA_LOCK' else HERE/path
            require(sha256(loc.read_bytes()).hexdigest() == digest, path)
    f = pd.read_csv(locked/'decisions.csv')
    old = pd.read_csv(HERE/'prints/locked/decisions.csv')
    require(f.t.equals(old.t) and len(f) == 665 and f.G.equals(old.G), 'clock')
    q = pd.read_csv(HERE/'prints/results/quote.csv.gz', float_precision='round_trip')
    q = {lag: q[(q.lag == lag) & (q.t >= TEST)].reset_index(drop=True) for lag in LATE+[150, 330]}
    require(all(frame.t.equals(f.t) for frame in q.values()), 'row alignment')
    w = read_pinned(ROOT/'observed/primary_waves.csv.gz', WAVES)
    return f, old, q, w[w.touch >= TEST]


def policies(f, old):
    all_rows = np.ones(len(f), bool)
    sel = f.B_keep.eq(1).values
    arms = {}
    for name in ('G', 'A', 'B'):
        s = np.sign(f[name].values)
        arms[name] = s, all_rows
        arms[name+'_on_B'] = s, sel
        for status in ('both', 'restored', 'dropped'):
            m = f.transition.eq(status).values
            if m.any():
                arms[name+'_'+status] = s, m
    arms['A_keep'] = arms['A'][0], f.A_keep.eq(1).values
    arms['old_keep'] = np.sign(old.B.values), old.B_keep.eq(1).values
    return arms


def summary(f, old, quotes, waves):
    t = f.t.values
    calendar = pd.to_datetime(t, unit='ms', utc=True).strftime('%Y-%m').values
    rows, monthly, recall, ledger, limits = [], [], [], [], []
    scored = {}
    for name, (s, use) in policies(f, old).items():
        raw = {d: marks(s, quotes[d]) for d in LATE}
        matched = {d: side_terms(quotes[d], s) for d in LATE}
        for ref, group in [('any', raw), ('side', matched)]:
            p, q = (group[d]['right'] for d in LATE)
            if name in ['G', 'A', 'B', 'A_keep', 'B_on_B', 'G_on_B']:
                limits.append(dict(model=name, reference=ref, **boundary(p[use], q[use], 480)))
            for d, obs in group.items():
                key = dict(model=name, lag=d, reference=ref)
                obs['dual'] = p & q
                if ref == 'any':
                    obs['early_dual'] = raw[180]['early'] & raw[360]['early']
                for label, side in SIDES:
                    mask = use if not side else use & (s == side)
                    rows.append(dict(**key, side=label, **totals(obs, mask)))
                for m in MONTHS:
                    mask = use & (calendar == m)
                    monthly.append(dict(**key, month=m, n=mask.sum(), sent=(mask & (s != 0)).sum(),
                                        right=(mask & obs['right']).sum(), dual=(mask & obs['dual']).sum(),
                                        long=(mask & (s == 1)).sum(), short=(mask & (s == -1)).sum()))
        for d in LATE:
            key = dict(model=name, lag=d)
            scored[name, d] = (s, use, raw[d], matched[d])
            for shift in (0, 59):
                alert = wave_responses(t, s, use, d, waves, shift)
                true = waves.side.values
                for label, side in SIDES:
                    m = (true == side) if side else np.ones(len(true), bool)
                    ok = (true*alert)[m]
                    recall.append(dict(**key, shift=shift, market=label, waves=len(ok),
                                       aligned=(ok > 0).sum(), opposite=(ok < 0).sum(), miss=(ok == 0).sum()))
            if name in ('G', 'A', 'B'):
                ledger.append(pd.DataFrame(dict(**key, t=t, sign=s, rank_B=f.B_keep, previous=old.usable,
                                                right=raw[d]['right'].astype(int), early=raw[d]['early'].astype(int),
                                                net_bp=raw[d]['net_bp'], side_right=matched[d]['right'].astype(int),
                                                side_net_bp=matched[d]['net_bp'])))
    return scored, dict(summary=pd.DataFrame(rows), monthly=pd.DataFrame(monthly), recall=pd.DataFrame(recall),
                        ledger=pd.concat(ledger, ignore_index=True), boundary=pd.DataFrame(limits))


def flips(scored, old, q):
    rows = []

    def record(label, d, a, b, take, before, after, ref='any'):
        for tag, within in [('all', take), ('short_to_long', take & (a < 0) & (b > 0)),
                            ('long_to_short', take & (a > 0) & (b < 0))]:
            former, current = before[within], after[within]
            rows.append(dict(pair=label, lag=d, reference=ref, group=tag, n=within.sum(),
                             old=former.sum(), new=current.sum(), gained=(~former & current).sum(),
                             lost=(former & ~current).sum(), both=(former & current).sum(),
                             neither=(~former & ~current).sum()))
    for d in LATE:
        for suffix in ['', '_on_B', '_restored', '_both']:
            for k in ['A', 'G']:
                a = scored[k+suffix, d]
                b = scored['B'+suffix, d]
                require(np.array_equal(a[1], b[1]), 'different basis')
                for ref, j in [('any', 2), ('side', 3)]:
                    record(k+'_to_B'+suffix, d, a[0], b[0], a[1], a[j]['right'], b[j]['right'], ref)
        # Score a faster clock only for G and the actual earlier, gap-screened B.
        for label, s, mask in [('G_wait', np.sign(old.G.to_numpy()), np.ones(len(old), bool)),
                               ('prior_B_wait', np.sign(old.B.to_numpy()), old.usable.eq(1).to_numpy()),
                               ('prior_keep_wait', np.sign(old.B.to_numpy()), old.B_keep.eq(1).to_numpy())]:
            record(label, d, s, s, mask, marks(s, q[d-30])['right'], marks(s, q[d])['right'])
        g = scored['G', d]
        b = scored['B', d]
        record('G_earlier_to_B', d, g[0], b[0], g[1], marks(g[0], q[d-30])['right'], b[2]['right'])
    return pd.DataFrame(rows)


def intervals(month):
    use = month[month.reference == 'any']
    draws = np.random.default_rng(26122692).integers(0, 24, (20000, 24))
    w = np.vstack([np.ones(24, int)] + [np.bincount(i, minlength=24) for i in draws])
    rates, stat, ci = {}, [], []
    for d in LATE:
        for k in ['B', 'A', 'G', 'B_on_B', 'A_on_B', 'G_on_B', 'A_keep']:
            z = use[(use.model == k) & (use.lag == d)]
            require(z.month.tolist() == MONTHS.tolist(), k)
            n = w @ z.n.values
            require(np.all(n > 0), 'empty resample')
            rates[k] = w @ z.right.values / n
            both = (z.sent >= 20) & (10*z.right >= 7*z.n)
            lower, upper = np.quantile(rates[k][1:], [.025, .975])
            stat.append(dict(model=k, lag=d, sent=z.sent.sum(), monthly=z.sent.mean(), minimum=z.sent.min(),
                             maximum=z.sent.max(), months20=(z.sent >= 20).sum(), joint_months=both.sum(),
                             goal=int(z.sent.sum() >= 480 and 10*z.right.sum() >= 7*z.n.sum()),
                             rate=rates[k][0], low=lower, high=upper))
        for control in ['A', 'G', 'A_on_B', 'G_on_B', 'A_keep']:
            candidate = 'B' if len(control) == 1 else 'B_on_B'
            change = rates[candidate]-rates[control]
            low, high = np.quantile(change[1:], [.025, .975])
            ci.append(dict(model=candidate, lag=d, control=control, delta=change[0], low=low, high=high))
    return pd.DataFrame(ci), pd.DataFrame(stat)


def run(locked, out):
    f, old, q, w = read(locked)
    scored, result = summary(f, old, q, w)
    result['revisions'] = flips(scored, old, q)
    result['intervals'], result['stability'] = intervals(result['monthly'])
    out.mkdir()
    for key, df in result.items():
        ext = '.csv.gz' if key == 'ledger' else '.csv'
        df.to_csv(out/(key+ext), index=False, mode='x', float_format='%.12g',
                  compression=PACK if key == 'ledger' else None)
    z = result['summary']
    print(z[(z.reference == 'any') & (z.side == 'all') & (z.lag == 180)][
        ['model', 'n', 'right', 'rate', 'dual', 'early', 'net_bp']].to_string(index=False))
    print(result['intervals'].to_string(index=False))


if __name__ == '__main__':
    run(*map(Path, sys.argv[1:]))
