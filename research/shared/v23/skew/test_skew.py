"""Smoke tests on the delivery boundary, sign symmetry, quota ties and the training cutoff."""
import runpy
from markets import D, np, market, verify, HERE, read
from label import persistent
from swap import pick
# An older dependency imports its own module named predict. Load this CLI by absolute path.
cli = runpy.run_path(str(HERE / "predict.py"))
fit, features, PRICE = (cli[k] for k in ("fit", "features", "PRICE"))


def minute_edges():
    def classify(sign, at, delay, both=False):
        m = np.full((65, 4), 10000, dtype=np.int32)
        if sign > 0 or both:
            m[5+at, 1] += 25
        if sign < 0 or both:
            m[5+at, 2] -= 25
        m[19, 3] += 35*sign
        m[19, 1] = max(m[19, 3], 10000)
        m[19, 2] = min(m[19, 3], 10000)
        return persistent(m, np.array([0]), delay)[0][0]
    for s in (1, -1):
        for delay, first in [(15, 11), (89, 12)]:
            assert classify(s, first, delay) == s
            assert classify(s, first-1, delay) == 0
            assert classify(s, first, delay, True) == 0


def cutoff():
    b, ticks, valid, qty, x = market('okx', 2026)
    day = 275
    stop = (day-60)*D
    a = x[PRICE].values.copy()
    arr = features(b, x, qty)
    expected = fit(day, a, ticks, valid, arr)
    # Mutate *only in-memory copies* of the embargo and all later inputs.
    ticks, valid = ticks.copy(), valid.copy()
    ticks[stop*5:] = 0
    valid[stop:] = False
    a[stop:] = np.nan
    altered = {k: v.copy() for k, v in arr.items()}
    for z in altered.values():
        z[stop:] = np.nan
    assert expected == fit(day, a, ticks, valid, altered)


def old_ranking():
    f = read(HERE/'results/alerts.csv.gz')
    q = f[(f.venue == 'okx') & (f.year == 2026)]
    assert (q.raw == q.bn_raw).sum() == 183
    count = 0
    for _, block in q.groupby('block'):
        score = block.p_up-block.p_down
        up = score[block.eligible15 == 1].values[:, None]
        down = score[block.eligible15 == -1].values
        count += (up > down).sum()+.5*(up == down).sum()
    assert count == 103
    metrics = read(HERE/'results/metrics.csv')
    row = metrics[(metrics.venue == 'okx') & (metrics.year == 2026) & (metrics.rule == 'raw')].iloc[0]
    assert (row.wins, row.pairs) == (102, 233)


if __name__ == '__main__':
    verify('FORECASTS', 'RESULTS')
    minute_edges()
    for n in range(5):
        np.testing.assert_array_equal(pick(np.zeros(4), n), [1]*n+[-1]*(4-n))
    old_ranking()
    cutoff()
    print('PASS: 25/35 bp, 15/89s, ties, dual touches, legacy rank, cutoff')
