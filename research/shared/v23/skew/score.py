"""Score the complete locked calendar. Never choose the winners after looking at labels."""
import json
from scipy.stats import rankdata
from markets import (Path, sys, HERE, TIMING, D, H, STEP, np, pd, verify, read,
                     GROUPS, market)
VOTES = ['dual', 'prior', 'center', 'natural', 'equal']
RAW = ['raw', 'raw_prior', 'raw_center']
from grade import report, events
from model import outcomes
from settlement import settlement
from judge import path

F = HERE/'forecasts'


def legs_for(k, y, b, g):
    if y >= 2024:
        rates = settlement(k, b)
    else:
        funding = read(TIMING/'data/funding.csv')
        f = funding[(funding.venue == k) & funding.stamp.between(b.t.iat[0], b.t.iat[-1])]
        late = (f.stamp-f.time_ms).abs() > 1000
        for row in f[late].itertuples():
            assert not g.t.between(row.stamp-H*STEP, row.time_ms).any()
        on = f[~late].set_index('stamp')
        rates = (b.set_index('t').close.loc[on.index]*on.rate).to_dict()
    exits = outcomes(b)
    rows = []
    for r in g.itertuples():
        for s in (1, -1):
            v = path(s, r.j, r.t, b, exits, rates)
            move = s*(b.close.iat[r.j+H]-b.open.iat[r.j+2]) > 0
            rows.append(dict(venue=k, year=y, j=r.j, t=r.t, side=s, right60=move, **v))
    return pd.DataFrame(rows)


def paired(g, n_days):
    weeks = (n_days+6)//7
    a = g.equal.to_numpy()
    b = g.dual.to_numpy()
    truth = g.eligible15.values
    weekly = np.zeros((weeks, 4))
    rec = dict(n=len(g), flips=sum(a != b))
    for i, (name, s) in enumerate([('up', 1), ('down', -1)]):
        ok = truth == s
        change = (a == s).astype(int)-(b == s).astype(int)
        rec[name] = sum(ok)
        rec[name+'_gain'] = sum(ok & (change > 0))
        rec[name+'_loss'] = sum(ok & (change < 0))
        np.add.at(weekly[:, i*2:i*2+2], (g.j//D-275)//7, np.c_[ok, change*ok])
    draw = np.random.default_rng(2307).integers(weeks, size=(10000, weeks))
    n, u, m, d = weekly[draw].sum(axis=1).T
    valid = (n > 0) & (m > 0)
    tail = .00625 if n_days == 360 else .025
    lo, hi = np.quantile(.5*(u[valid]/n[valid]+d[valid]/m[valid]), [tail, 1-tail])
    def ba(pred):
        return np.mean([np.mean(pred[truth == s] == s) for s in [1, -1]])
    return dict(**rec, dual_ba=ba(b), equal_ba=ba(a), delta=ba(a)-ba(b),
                level=1-2*tail, low=lo, high=hi, discarded=sum(~valid))


def rank_total(scores, truth):
    # Only compare opposite labels from the same model fit.
    active = truth != 0
    u = sum(truth == 1)
    win = rankdata(scores[active])[truth[active] == 1].sum()-u*(u+1)/2
    return win, u*sum(truth == -1)


def describe(g, key):
    pure = key.removeprefix('bn_')
    for block, q in g.groupby('block'):
        k = 'bn' if key.startswith('bn_') else q.venue.iat[0]
        y = q.year.iat[0]
        model = json.loads((F/'weights'/f'{k}-{y}-{block}.json').read_text())
        head = model['flow' if pure in RAW else 'price']
        truth, side = q.eligible15.values, q[key].values
        u, d, longs = sum(truth == 1), sum(truth == -1), sum(side == 1)
        score = q[key+'_score'].values if key+'_score' in q else side
        wins, pairs = rank_total(score, truth)
        bias = head['bias'][0]-head['bias'][1]
        if pure in ('natural', 'equal'):
            bias = head[pure]['b']
        if pure not in VOTES+RAW:
            bias = np.nan
        fit_u, fit_d = head['counts']
        yield dict(block=block, rule=key, n=len(q), longs=longs,
                   n_train=head['n'], train_up=fit_u, train_down=fit_d,
                   prior=head['prior'], fitted_bias=bias, mean_score=score.mean(),
                   up=u, down=d, hit_up=sum((side == 1) & (truth == 1)),
                   hit_down=sum((side == -1) & (truth == -1)),
                   expected_up=u*longs/len(q), expected_down=d*(len(q)-longs)/len(q),
                   wins=wins, pairs=pairs)


def run(out):
    verify('FORECASTS')
    f = read(F/'calls.csv')
    alerts, paths, summary, pairs, blocks, metrics = [], [], [], [], [], []
    for k, y in GROUPS:
        meta = dict(venue=k, year=y)
        b, ticks, valid, _, _ = market(k, y)
        q = f[(f.venue == k) & (f.year == y)].reset_index(drop=True)
        np.testing.assert_array_equal(b.t.values[q.j], q.t)
        assert valid[q.j].all()
        g = events(q, ticks)
        ledger = legs_for(k, y, b, g)
        alerts.append(g)
        paths.append(ledger)
        pairs.append(dict(**meta, **paired(g, 90 if y == 2026 else 360)))
        keys = VOTES+['a1', 'hour', 'long', 'short']
        if y == 2026:
            keys += RAW
            if k == 'okx':
                keys += ['bn_'+key for key in VOTES+RAW]
        for key in keys:
            assert g[key].isin([1, -1]).all()
            recs = [dict(**meta, **r) for r in describe(g, key)]
            blocks.extend(recs)
            df = pd.DataFrame(recs).sum(numeric_only=True)
            side = g[key]
            rows = [r for r in report(g.assign(select=1), ledger, key) if r['scope'] == 'all']
            summary.extend(dict(**meta, **r) for r in rows)
            item = rows[0]
            assert item['hit'] == df.hit_up+df.hit_down
            metrics.append(dict(**meta, rule=key, n=len(g), longs=df.longs, up=df.up,
                 hit_up=df.hit_up, down=df.down, hit_down=df.hit_down, hit15=item['hit'],
                 hit89=item['hit89'], lost89=sum((side == g.eligible15) & (side != g.eligible89)),
                 new89=sum((side != g.eligible15) & (side == g.eligible89)),
                 ba=.5*(df.hit_up/df.up+df.hit_down/df.down), expected_up=df.expected_up,
                 expected_down=df.expected_down, wins=df.wins, pairs=df.pairs,
                 auc=df.wins/df.pairs, per_alert=item['per_alert'], funded=item['funded']))
        print(k, y, len(g), 'complete', flush=True)
    out.mkdir(exist_ok=False, parents=True)
    for name, rows in [('summary', summary), ('metrics', metrics), ('blocks', blocks), ('paired', pairs)]:
        pd.DataFrame(rows).to_csv(out/(name+'.csv'), index=False)
    for name, frames in [('alerts', alerts), ('ledger', paths)]:
        pd.concat(frames, ignore_index=True).to_csv(out/(name+'.csv.gz'), index=False,
                                                    compression={'method': 'gzip', 'mtime': 0})
    print(pd.DataFrame(pairs).round(4).to_string(index=False))


if __name__ == '__main__':
    run(Path(sys.argv[1]))
