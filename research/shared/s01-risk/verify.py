"""Independent audit. No imports from the candidate builder or study estimators."""
import argparse
import math
from pathlib import Path
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RESEARCH = HERE.parents[1]
B = RESEARCH / 'codex-b'
DAY, MS = 288, 300000
START, END = 275 * DAY, 365 * DAY
RULES = ['pass', 'veto_danger', 'veto_G', 'veto_Gplus']
equal = np.testing.assert_array_equal


def check_close(left, right):
    np.testing.assert_allclose(left, right, atol=1e-8, rtol=0, equal_nan=True)


def solve(x, y):
    # Newton updates of the penalized Bernoulli likelihood, C = 0.1.
    train = x[:len(y)]
    scale = np.std(train, axis=0)
    scale[scale == 0] = 1
    X = np.column_stack([np.ones(len(x)), (x-train.mean(axis=0))/scale])
    a = X[:len(y)]
    w = np.zeros(X.shape[1])
    penalty = np.diag([0.] + [10.] * (len(w)-1))
    for _ in range(50):
        p = 1/(1+np.exp(-a@w))
        h = (a.T * (p*(1-p))) @ a + penalty
        step = np.linalg.solve(h, a.T @ (p-y) + penalty@w)
        w -= step
        if np.linalg.norm(step) < 1e-10:
            return 1/(1+np.exp(-X[len(y):]@w))
    raise AssertionError('Newton solver did not converge')


def reconstruct(bars, raw, saved):
    c = bars[:, 4]
    equal(raw.valid, raw.side * (c[raw.i+1]-raw.limit) > 0)
    equal(raw.passed, raw.valid & (raw.direction > 0))
    prior = raw[raw.valid & (raw.i+6 < START)]
    recent = raw[raw.valid & (raw.i >= START) & (raw.i+6 < END)]
    equal(recent.i, saved.i)
    equal(recent.side, saved.side)
    equal(recent.passed, saved.passed)
    check_close(recent.limit, saved.limit)
    check_close(recent.danger, saved.danger)
    equal(saved.j, saved.i+1)
    equal(saved['at'], bars[saved.j, 0]+MS)
    design, first = [], []
    for r in pd.concat([prior, recent]).itertuples():
        i, s, line = r.i, r.side, r.limit
        j = i+1
        a = math.log(c[i]/line)*s*10000
        d = math.log(c[j]/line)*s*10000
        changes = np.log(c[j-287:j+1]/c[j-288:j])*10000
        short, long = [max(.1, np.linalg.norm(changes[-n:])/math.sqrt(n)) for n in (12,288)]
        m = max(-10., min(10., d/a-1))
        span = min(10., 10000*math.log(bars[j, 2]/bars[j, 3])/a)
        z = min(10., d/math.sqrt(5)/short)
        design.append([*map(math.log, (a,d,short,long)),m,abs(m),span,s,z,
                       math.erfc(z/math.sqrt(2)),r.danger])
        first.append(next((n for n in range(1,6) if s*(c[j+n]-line) <= 0),0))
    y = np.array(first[:len(prior)]) > 0
    equal(saved['first'], first[len(prior):])
    equal(saved.touched, saved['first'] > 0)
    equal(saved.right, (c[saved.j+5]-c[saved.j])*saved.side > 0)
    check_close(saved.base, y.mean())
    X = np.array(design)
    max_error = 0.
    for name, x in [('distance', X[:,8:10]), ('danger_only',X[:,10:]),
                    ('G', X[:,:10]), ('Gplus',X)]:
        delta = np.abs(solve(x, y) - saved[name].to_numpy())
        max_error = max(max_error, delta.max())
        assert delta.max() < 1e-6, (name, delta.max())
    return max_error


def independent_events(bars):
    c = bars[:, 4]
    moves = (c[12:]-c[:-12])/c[:-12]
    flags = np.zeros(len(c), int)
    flags[12:] = np.where(abs(moves) >= .01-1e-12, np.sign(moves), 0)
    for end in range(START+12, END):
        s = flags[end]
        if not s or s in flags[end-12:end]:
            continue
        eligible = []
        anchor = c[end-12]
        for j in range(end-12, end-1):
            if s*(c[j]-anchor) >= (.0025-1e-12)*anchor:
                break
            entry = bars[j+2, 1]
            if (s*(c[end]-c[j]) >= (.0075-1e-12)*c[j] and
                    s*(c[end]-entry) >= (.005-1e-12)*entry):
                eligible.append(j)
        yield end, s, eligible


def check_events(bars, q, grid, ev, original):
    expected = list(independent_events(bars))
    equal(grid.j, np.arange(START, END-12))
    equal(grid['at'], bars[grid.j,0]+MS)
    cut = q.base / (1-q.base) * np.exp(.32)
    veto = [q.i < 0, q.danger >= .32, q.G/(1-q.G) >= cut, q.Gplus/(1-q.Gplus) >= cut]
    for rule, mask in zip(RULES,veto):
        active = q[q.passed & ~mask & (q.j < END-12)]
        sent = dict(zip(active.j, active.side))
        equal(grid[rule], [sent.get(j,0) for j in grid.j])
        equal(q[rule], np.where(q.passed & ~mask, q.side, 0))
        results = ev[ev.rule == rule]
        assert len(results) == len(expected)
        paired = {}
        for row, (end, s, window) in zip(results.itertuples(), expected):
            assert (row.e,row.d) == (end,s)
            j = next((i for i in window if sent.get(i) == s and i not in paired),None)
            assert row.hit == (j is not None)
            if j is not None:
                assert row.hitT == bars[j,0]+MS
                paired[j] = bars[end,0]+MS
        check_close(q[rule+'_event'], [paired.get(j,np.nan) for j in q.j])
        if rule == 'pass':
            equal(active.j, original.i)
            equal(active.side, original.s)
            equal(original.hit, [j in paired for j in original.i])


def funding(bars, k):
    step = MS*96
    rates = pd.read_csv(B / f'data/{k}-funding.csv')
    last = pd.read_csv(B / 'versions/last-funding.csv')
    out = np.zeros(END)
    for row in pd.concat([rates,last[last.venue == k]]).itertuples():
        idx = int((round(row.ts_ms/step)*step - bars[0,0])/MS)-1
        if START <= idx < END:
            out[idx] = row.rate * (bars[idx,-1] if pd.isna(row.mark) else row.mark)
    return out

def check_costs(bars, q, policies, stress, k):
    rates = funding(bars, k)
    for row in policies.itertuples():
        horizon = row.minutes//5
        avail = q[q.j+horizon < END]
        if row.side != 'all':
            avail = avail[avail.side == (1 if row.side == 'long' else -1)]
        active = avail[avail[row.rule] != 0]
        j, s = active.j.to_numpy(), active.side.to_numpy()
        exit_price = bars[j+horizon,4]
        assert row.n == len(j)
        assert row.right == np.sum((exit_price-bars[j,4])*s > 0)
        assert row.touched == active.touched.sum()
        assert row.dropped == avail.passed.sum()-row.n
        if horizon == 12:
            hits = active[row.rule+'_event'].notna().sum()
            assert row.hits == hits and row.lost == avail.pass_event.notna().sum()-hits
            check_close(row.false_alarm, 1-hits/len(active))
            check_close(row.miss_rate, 1-hits/row.events)
        sub = stress[(stress.rule == row.rule) & (stress.side == row.side) &
                     (stress.minutes == row.minutes)]
        assert len(sub) == 12
        for case in sub.itertuples():
            ix = j+1+case.delay//5
            entry = bars[ix,1]
            r = exit_price/entry
            net = s*10000*(r-1)-case.slip*(r+1)-case.fee*(r+1+s*case.slip/10000*(1-r))
            check_close(case.net_bp, net.mean())
            if (case.delay, case.fee, case.slip) == (5,5,2):
                check_close(row.net_bp, net.mean())
                cash = np.array([rates[start:end+1].sum() for start,end in zip(ix,j+horizon)])
                check_close(row.funded_bp, np.mean(net-s*1e4*cash/entry))


def check_test(q, result):
    losses = (q.G-q.touched)**2-(q.Gplus-q.touched)**2
    check_close(result.delta, losses.mean())
    weights = np.zeros((10000,90))
    rng = np.random.default_rng(170103)
    for i, starts in enumerate(rng.integers(0,90,(10000,13))):
        indices = (np.repeat(starts,7)[:90] + np.arange(90)%7)%90
        weights[i] = np.bincount(indices,minlength=90)
    days = q.i.to_numpy()//DAY-275
    total = weights @ np.bincount(days,weights=losses,minlength=90)
    count = weights @ np.bincount(days,minlength=90)
    draws = total[count>0]/count[count>0]
    assert len(draws) == result.valid
    check_close([result.lo,result.hi],np.percentile(draws,[1.25,98.75]))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output', type=Path, default=HERE/'results')
    root = p.parse_args().output
    original = pd.read_csv(B/'versions/results/alerts.csv.gz')
    raw = pd.read_csv(HERE/'inputs/scores.csv.gz',float_precision='round_trip')
    bounds = pd.read_csv(HERE/'inputs/bounds.csv')
    assert (bounds.train_last_end < bounds.day*DAY).all()
    assert (bounds.test_first >= bounds.day*DAY).all()
    first = bounds[bounds.model == 'R15x']
    assert (first.train_last_end < first.cal_first).all()
    assert (first.cal_last_end < first.test_first).all()
    q = pd.read_csv(root/'candidates.csv.gz')
    tables = [pd.read_csv(root/name) for name in ['decisions.csv.gz','events.csv.gz',
              'policies.csv','stress.csv','tests.csv']]
    for k, width in [('bn',10),('okx',9)]:
        name = 'binance' if k == 'bn' else k
        bars = np.fromfile(RESEARCH/f'{name}.bin', dtype='<f8').reshape(END,width)
        for source in ['R17x','V17.1']:
            def local(frame):
                return frame[(frame.venue == k) & (frame.source == source)]
            scored = local(q)
            error = reconstruct(bars, local(raw), scored)
            grid, ev, policies, stress, tests = map(local, tables)
            reference = original[(original.venue == k) & (original.method == source)]
            check_events(bars, scored, grid, ev, reference)
            check_costs(bars, scored, policies, stress, k)
            check_test(scored, tests.iloc[0])
            print(k, source, len(scored), 'max probability error', error)
    print('PASS:', len(q), 'candidates,', *(len(t) for t in tables),
          'decision / event / policy / cost / interval rows')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Enable assertions')
    main()
