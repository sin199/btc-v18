"""Independent training labels, sklearn refits, calibration, routing and quota replay."""
from collections import Counter
from hashlib import sha256
from forecast import (HERE, WAVE, np, pd, GROUPS, START, D, STEP, H, MINUTE, json, sys, Path,
                      ProcessPoolExecutor, pin, read, clocks, market, weights, tree)
from audit_timing import eq, tree_prob, FIELDS, scan
from audit_wave import partition
from sklearn.ensemble import HistGradientBoostingClassifier


def historical(tape, valid, last):
    # Compute single-window facts for past anchors only. Never partition across a fit boundary.
    ids = np.flatnonzero(valid[:last-H])
    records = []
    for ix in np.array_split(ids, 5):
        _, first, sign, close, _ = scan(tape[:last*5], ix, 0, 15)
        select = (sign == close) & (sign != 0)
        j = ix[select]
        second = scan(tape[:last*5], j, 1, 15)[0]
        stamps = (j+1)*STEP+first[select]*MINUTE
        records.append(pd.DataFrame(dict(j=j, side=sign[select], touch=stamps, second=second)))
    return pd.concat(records, ignore_index=True)


def targets(windows, start, end, ids):
    part = windows[windows.j.between(start, end-H-1)]
    keys = partition(part, 30)
    head = {i: abs(k) for k, rows in keys.items() for i in rows}
    good = (part.j.map(head)-(part.j+1)*STEP >= MINUTE*10+15000) & part.side.eq(part.second)
    return part.loc[good].set_index('j').side.reindex(ids, fill_value=0).to_numpy()


def verify_quota(calls, year, clock):
    occupied = []
    daily = Counter()
    emitted, allowed = 0, 0
    for r in calls.itertuples():
        allowed += int(r.old)
        day = r.j//D
        state = 'none'
        if r.raw:
            if occupied and r.j < occupied[-1]+6:
                state = 'cooldown'
            elif daily[day] == 3:
                state = 'daily'
            elif clock == 'lead' and emitted >= allowed:
                state = 'budget'
            else:
                occupied.append(r.j)
                daily[day] += 1
                if year in [2024, 2025] and any(i*D-H <= r.j < i*D for i in [365, 455]):
                    state = 'boundary'
                else:
                    state = 'sent'
                    emitted += 1
        assert getattr(r, clock) == state
        assert clock == 'free' or emitted <= allowed
    return emitted


def check(group):
    k, y = group
    b, m, valid, x = market(k, y)
    a = clocks(b, x)
    ready = np.isfinite(a.values).all(axis=1)
    days = range(275, len(b)//D, 30)
    windows = historical(m, valid, (days[-1]-60)*D)
    issued = read(HERE/'predictions/calls.csv.gz')
    calls = issued[(issued.venue == k) & (issued.year == y)]
    original = read(WAVE/'calls.csv.gz')
    old = original[(original.venue == k) & (original.year == y) & (original.old == 'sent')]
    eq(calls.j[calls.old], old.j)
    eq(calls.t, b.t.values[calls.j])
    assert calls.j.is_monotonic_increasing and calls.j.is_unique and calls.j.min() >= START
    count = [verify_quota(calls, y, name) for name in ['lead', 'free']]
    out = []
    for day in days:
        rec = json.loads((HERE/'predictions/models'/f'{k}-{y}-{day}.json').read_text())
        start, end, now = (day-275)*D, (day-60)*D, day*D
        assert rec['features'] == list(a) and (rec['start'], rec['split'], rec['day']) == (start, end, day)
        j = np.arange(start, end-H)
        tr = j[ready[j] & valid[j]]
        ca = np.arange(end, now-H)
        ca = ca[ready[ca]]
        assert tr[0] == rec['first'] and tr[-1] == rec['last'] and tr[-1]+H+60*D < now
        assert ca[-1] == rec['last_cal'] and ca[-1]+H < now and len(ca) == rec['n_cal']
        truth = targets(windows, start, end, tr)
        encoded = np.array([tr, truth], dtype='<i4').T.tobytes(order='C')
        assert sha256(encoded).hexdigest() == rec['train_hash']
        ids = np.arange(now, min(len(a)-H, now+30*D))
        ids = ids[ready[ids]]
        z = a.values[np.r_[ca, ids]]
        votes = []
        errs = []
        for s in (1, -1):
            head = rec['heads'][str(s)]
            assert head['samples'] == len(tr) and head['positive'] == sum(truth == s)
            fitted = HistGradientBoostingClassifier(learning_rate=.06, max_depth=3, max_iter=80,
                        min_samples_leaf=100, l2_regularization=2, max_bins=63,
                        random_state=23, early_stopping=False).fit(a.values[tr], (truth == s).astype(int))
            rebuilt = fitted.predict_proba(z)[:, 1]
            alt = tree_prob(head, z)
            eq(alt, rebuilt)
            errs.append(float(abs(alt-rebuilt).max()))
            # Match the exported binary softmax at exact percentile ties.
            logit = fitted.decision_function(z)
            base = np.maximum(0., logit)
            num = np.exp(logit-base)
            stable = num/(np.exp(-base)+num)
            eq(alt, stable)
            votes.append(stable)
        p = np.array(votes).T
        cuts = np.percentile(p[:len(ca)], 98, axis=0)
        eq(cuts, rec['cuts'])
        score = p[len(ca):]
        u, v = (score/rec['cuts']).T
        chosen = ((u > v) & (u >= 1)) | ((v > u) & (v >= 1))
        part = calls[calls.j.between(now, now+30*D-1)]
        eq(ids[chosen], part.j[part.raw])
        eq(part.j, np.union1d(ids[chosen], old.j[old.j.between(now, now+30*D-1)]))
        assert part.block.eq(day).all()
        eq(score[np.searchsorted(ids, part.j)], part[['up','down']])
        m0 = weights(k, y, day)
        data = np.clip((x[FIELDS].values[part.j]-m0['mean'])/m0['scale'], -5, 5)
        margin = data@np.array(m0['coef']).T+m0['bias']
        older = np.sign(margin[:, 0]-margin[:, 1])
        h = np.where(x.ret12.values[part.j] < 0, -1, 1)
        eq(h, part.hour)
        if (older == 0).any():
            ref = tree(k, y)
            f = a.values[part.j]
            up, down = [tree_prob(ref['heads'][str(s)], f)/cut for s, cut in zip([1,-1], ref['cuts'])]
            older = np.where(older, older, np.where(up == down, h, np.sign(up-down)))
        eq(older, part.dual)
        eq(np.where(part.up == part.down, older, np.sign(part.up-part.down)), part.signal)
        out.append(dict(venue=k, year=y, day=day, n_train=len(tr), up=sum(truth == 1),
                    down=sum(truth == -1), n_cal=len(ca), ready=len(ids), raw=sum(chosen),
                    old=sum(part.old), lead=sum(part.lead == 'sent'), max_error=max(errs)))
    print(k, y, 'refit and quota checks OK', count, flush=True)
    return out


def run(out):
    pin('FORECASTS')
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows = [r for part in pool.map(check, GROUPS) for r in part]
    pd.DataFrame(rows).to_csv(out, index=False)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
