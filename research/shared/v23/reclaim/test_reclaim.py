"""Hand-built inclusive clock, strict threshold, symmetry and missing-input checks."""
from issue_reclaim import paths, SCALE, np, pd


def sample():
    b = pd.DataFrame(dict(high=[101.]*15, low=[99.]*15, close=[100.]*15, volume=[1.]*15))
    m = np.full((75, 4), 100*SCALE, dtype=np.int32)
    return b, m


def run():
    b, m = sample()
    m[60, 1] = 101*SCALE
    m[60, 2] = 99*SCALE
    assert not paths(b, m, 0, 1)[-1].any()
    m[60, 1] += 1
    a = paths(b, m, 0, 1)[-1]
    assert a[0] == a[6] == 1 and a[7] == a[8] == 0 and a[-1] == -1
    m[62, 1] = m[62, 3] = 102*SCALE
    a = paths(b, m, 0, 1)[-1]
    assert a[1] == .5 and a[2] == -.5 and a[7] == 1/14 and a[8] == 1
    m[71:74, 1] = m[71:74, 3] = 102*SCALE
    a = paths(b, m, 0, 1)[-1]
    assert a[-1] == 1 and paths(b, m, 0, 2)[-1, -1] == 0
    rev = 200*SCALE-m[:, [0, 2, 1, 3]]
    r = paths(b, rev, 0, 1)[-1]
    np.testing.assert_array_equal(a[:12].reshape(2, 2, 3), r[:12].reshape(2, 2, 3)[:, ::-1])
    assert r[-1] == -1
    m[74] = 0
    np.testing.assert_array_equal(a, paths(b, m, 0, 1)[-1])
    m[72, 2] = 98*SCALE
    assert paths(b, m, 0, 1)[-1, -1] == 0
    b.at[8, 'volume'] = 0.
    assert np.isnan(paths(b, m, 0, 1)[-1]).all()
    print('PASS: equality, wick, failed break, hold, mixed, symmetry, lag, dual touch, gap')


if __name__ == '__main__':
    run()
