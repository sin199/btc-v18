"""Freeze all forecasts before outcome scoring. Fit on labels ending strictly before the gap."""
from markets import (Path, sys, D, H, HOLD, GROUPS, np, pd, market, calendar,
                     HERE, read, verify)
from model_flow import PRICE, fit_model
from forecast import features, CORE, EXTRA
from model import save
from label import persistent
from scipy.special import logit, expit
from sklearn.linear_model import LogisticRegression

VOTES = ['dual', 'prior', 'center', 'natural', 'equal']
RAW = ['raw', 'raw_prior', 'raw_center']


def train(x, j, y, fields, conditional):
    m = fit_model(x[j], y)
    m.update(n=len(j), first=int(j.min()), last=int(j.max()), fields=fields)
    m['prior'] = float(np.diff(logit(np.array(m['counts'])[::-1]/len(j)))[0])
    if conditional:
        pos = y != 0
        z = ((x[j[pos]]-m['mean'])/m['scale']).clip(-5, 5)
        u = y[pos] == 1
        for name in ('natural', 'equal'):
            w = np.ones(len(u))
            if name == 'equal':
                w = len(u)/(2*np.where(u, u.sum(), (~u).sum()))
            clf = LogisticRegression(C=.005, max_iter=1000, tol=1e-9)
            clf.fit(z, u, sample_weight=w)
            assert max(clf.n_iter_) < 1000
            m[name] = dict(w=clf.coef_[0].tolist(), b=float(clf.intercept_[0]))
    return m


def fit(day, x, ticks, valid, arr):
    stop = (day-60)*D
    ix = np.arange((day-275)*D, stop-H)
    ix = ix[valid[ix] & np.isfinite(x[ix]).all(axis=1)]
    assert ix[-1]+H < stop
    y = persistent(ticks[:5*stop], ix)[0]
    m = {'day': int(day), 'price': train(x, ix, y, PRICE, True)}
    if arr:
        ok = np.isfinite(arr['raw'][ix]).all(1) & np.isfinite(arr['slowraw'][ix]).all(1)
        m['flow'] = train(arr['raw'], ix[ok], y[ok], CORE+EXTRA, False)
    return m


def emit(q, m, x, arr):
    j = q.j.values
    assert m['day']*D <= min(j) <= max(j) < (m['day']+30)*D
    out = q.copy()

    def vote(key, score):
        assert np.isfinite(score).all()
        out[key+'_score'] = score
        out[key] = np.where(score == 0, q.a1, np.sign(score)).astype(int)

    for label, names, a in [('price', VOTES, x), ('flow', RAW, arr.get('raw'))]:
        if label not in m:
            continue
        w = m[label]
        ok = np.isfinite(a[j]).all(axis=1)
        assert label == 'flow' or ok.all()
        z = ((a[j]-w['mean'])/w['scale']).clip(-5, 5)
        logits = z@np.array(w['coef']).T + w['bias']
        margin = logits[:, 0]-logits[:, 1]
        intercept = w['bias'][0]-w['bias'][1]
        for key, shift in zip(names[:3], (0, w['prior'], intercept), strict=True):
            score = margin-shift
            if not ok.all():
                score[~ok] = out.loc[~ok, 'dual_score']
            vote(key, score)
        if label == 'price':
            for key in names[3:]:
                vote(key, z@w[key]['w'] + w[key]['b'])
        else:
            out['flow_ok'] = ok
            out[['p_up', 'p_down']] = expit(logits)
    return out


def run(out):
    verify()
    weights = out/'weights'
    weights.mkdir(parents=True, exist_ok=False)
    pieces = []
    for k, y in GROUPS:
        b, ticks, valid, qty, table = market(k, y)
        q = calendar(k, y, b)
        x = table[PRICE].values
        arr = {} if qty is None else features(b, table, qty)
        if y == 2026 and k == 'bn':
            mirror = pieces[-1][['t', 'j', 'a1', 'block']].copy()
            np.testing.assert_array_equal(mirror.t, b.t.values[mirror.j])
        frames, cross = [], []
        for day, g in q.groupby('block'):
            m = fit(day, x, ticks, valid, arr)
            save(weights/f'{k}-{y}-{day}.json', m)
            frames.append(emit(g, m, x, arr))
            if k == 'bn':
                cross.append(emit(mirror[mirror.block == day], m, x, arr))
        f = pd.concat(frames, ignore_index=True)
        np.testing.assert_array_equal(f.t, q.t)
        np.testing.assert_array_equal(f.dual, q.original)
        if y == 2026 and k == 'okx':
            ref = read(HOLD/'forecasts/calls.csv').query("venue == 'okx' and year == 2026")
            np.testing.assert_array_equal(f[['t', 'a1', 'raw']], ref[['t', 'a1', 'raw']])
            np.testing.assert_allclose(f[['p_up', 'p_down']], ref[['raw_up', 'raw_down']],
                                       atol=1e-10, rtol=0)
        if cross:
            mirrored = pd.concat(cross, ignore_index=True)
            dest = pieces[-1]
            np.testing.assert_array_equal(dest.t, mirrored.t)
            for key in VOTES+RAW:
                dest['bn_'+key] = mirrored[key]
                dest['bn_'+key+'_score'] = mirrored[key+'_score']
            dest['bn_flow_ok'] = mirrored.flow_ok
        print(k, y, len(f), 'blocks', len(frames), 'long',
              f[VOTES].eq(1).sum().to_list(), flush=True)
        pieces.append(f)
    full = pd.concat(pieces, ignore_index=True)
    assert len(full) == 3184 and not full.duplicated(['venue', 't']).any()
    full.to_csv(out/'calls.csv', index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
