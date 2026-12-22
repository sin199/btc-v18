"""Conditional same-date count reference. It cannot be implemented as a live trading rule."""
import hashlib
from clocks_wave import (HERE, Path, sys, D, H, START, GROUPS, np, pd, pinned,
                         read, market, weights, tree, clocks, rate, PRICE)

N = 1000


def draw(seed, days, ready, original):
    rng = np.random.default_rng(seed)
    left = np.full(N, -D, dtype=int)
    parts = []
    for d in range(275, 275+days):
        n = int(sum(original//D == d))
        if n == 0:
            continue
        assert 1 <= n <= 3
        valid = np.flatnonzero(ready[d*D:(d+1)*D])+d*D
        # Constructively show that even a draw immediately before midnight can be followed.
        check = d*D-1
        for _ in range(n):
            check = valid[valid >= check+6][0]
        batch = np.empty((N, n), int)
        pending = np.arange(N)
        while len(pending):
            a = np.sort(rng.choice(valid, size=(len(pending), n)), axis=1)
            good = (a[:, 0]-left[pending] >= 6) & (np.diff(a, axis=1) >= 6).all(1)
            batch[pending[good]] = a[good]
            pending = pending[~good]
        left = batch[:, -1]
        parts.append(batch)
    matrix = np.column_stack(parts)
    np.testing.assert_array_equal(matrix//D, np.broadcast_to(original//D, matrix.shape))
    assert (np.diff(matrix, axis=1) >= 6).all() and ready[matrix].all()
    return matrix.astype('<i4')


def direction_grid(k, y, b, x, ready):
    side = np.zeros(len(x), dtype=int)
    for day in range(275, len(b)//D, 30):
        low = day*D
        j = np.flatnonzero(ready[low:low+30*D])+low
        m = weights(k, y, day)
        z = ((x[PRICE].values[j]-m['mean'])/m['scale']).clip(-5, 5)
        scores = z@np.array(m['coef']).T + m['bias']
        side[j] = np.sign(scores[:, 0]-scores[:, 1])
    tie = np.flatnonzero(ready & (side == 0))
    if len(tie):
        a = tree(k, y)
        ratio = rate(a, clocks(b, x).iloc[tie])/a['cuts']
        side[tie] = np.sign(ratio[:, 0]-ratio[:, 1])
        tie = tie[side[tie] == 0]
        side[tie] = np.where(x.ret12.values[tie] < 0, -1, 1)
    return side


def counts(table, selection, sides):
    # A single price origin maps to at most one signed wave. Repeated correct alerts count once.
    def unique(a):
        sorted_ids = np.sort(a, axis=1)
        use = sorted_ids != 0
        use[:, 1:] &= sorted_ids[:, 1:] != sorted_ids[:, :-1]
        return use.sum(axis=1)
    out = {}
    for delay in (15, 89):
        ids = np.zeros(len(sides), dtype=np.int64)
        take = table[f'valid{delay}']
        ids[table.j.values[take]] = table.wave.values[take]
        event = ids[selection]
        correct = np.where(np.sign(event) == sides[selection], event, 0)
        if delay == 15:
            out['up'] = unique(np.maximum(event, 0))
            out['down'] = unique(np.minimum(event, 0))
            out['covered'] = out['up']+out['down']
        out[f'hit{delay}'] = unique(correct)
        # Alternate check for each draw by sets of signed wave IDs.
        for i, (r, s) in enumerate(zip(event, sides[selection], strict=True)):
            j = r != 0
            u = set(r[j & (s == np.sign(r))].tolist())
            assert len(u) == out[f'hit{delay}'][i]
            if delay == 15:
                assert len(set(r[j].tolist())) == out['covered'][i]
    return pd.DataFrame(out)


def run(out):
    pinned('CALLS', 'RESULTS')
    calls = read(HERE/'calls.csv.gz')
    members = read(HERE/'results/members.csv.gz')
    rows, summaries, logs = [], [], []
    for i, (k, y) in enumerate(GROUPS):
        b, _, _, x = market(k, y)
        old = calls[(calls.venue == k) & (calls.year == y) & (calls.old == 'sent')]
        ready = np.isfinite(x.values).all(1)
        ready[:START] = False
        ready[-H:] = False
        if y in (2024, 2025):
            for d in [365, 455]:
                ready[d*D-H:d*D] = False
        original = old.j.to_numpy()
        assert ready[original].all()
        seed = 23090+i
        simulated = draw(seed, len(b)//D-275, ready, original)
        stamp = hashlib.sha256(simulated.tobytes()).hexdigest()
        # Schedule fixed. Only now join outcome labels and direction scores.
        votes = direction_grid(k, y, b, x, ready)
        np.testing.assert_array_equal(votes[original], old.dual)
        w = members[(members.venue == k) & (members.year == y)]
        df = counts(w, np.vstack([original, simulated]), votes)
        rows.append(df.assign(venue=k, year=y, draw=np.arange(N+1)))
        logs.append(dict(venue=k, year=y, seed=seed, draws=N, n=len(old), rejected_calendars=0,
                         sha256=stamp))
        print(k, y, df.covered.iat[0], df.covered.iloc[1:].mean(), flush=True)
    values = pd.concat(rows, ignore_index=True)
    for k in ('okx', 'bn'):
        f = values[values.venue == k]
        for y in [2022, 2023, 2024, 2025, 2026, 0]:
            h = f[f.year == y] if y else f[f.year < 2026]
            for key in ['covered', 'up', 'down', 'hit15', 'hit89']:
                total = h.groupby('draw')[key].sum()
                ref = total.iloc[1:]
                a, b = np.quantile(ref, [.025, .975])
                summaries.append(dict(venue=k, year=y, metric=key, actual=total.at[0],
                                      mean=ref.mean(), low=a, high=b))
    out.mkdir(exist_ok=False, parents=True)
    pd.DataFrame(logs).to_csv(out/'calendars.csv', index=False)
    pd.DataFrame(summaries).to_csv(out/'summary.csv', index=False)
    values.to_csv(out/'draws.csv.gz', index=False, compression=dict(method='gzip', mtime=0))


if __name__ == '__main__':
    run(Path(sys.argv[1]))
