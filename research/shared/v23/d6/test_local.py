"""L1 feature, symmetry, cutoff and re-fit checks. No evaluation scores."""
import unittest

import numpy as np

import local
import train_d6 as d6


def reference(b):
    # Independent scalar calculation over the latest 13 records.
    u = np.rint(b[['open', 'high', 'low', 'close', 'volume']].to_numpy() * 1e6)
    o, h, l, c, v = u[-13:].T
    path = np.abs(np.diff(c))
    def div(a, b):
        return a / b if b else 0.
    x = []
    for n in (1, 2, 3, 6, 9, 12):
        move = c[-1] - c[-1-n]
        top, bottom = max(h[-n:]), min(l[-n:])
        z = div(move, sum(path))
        x.extend([div(move, sum(path[-n:])), div(2*c[-1]-top-bottom, top-bottom),
                  z, z * min(4., np.mean(v[-n:]) / np.mean(v[-12:]))])
    x.append(div(c[-1] - o[-1], h[-1] - l[-1]))
    return np.round(x, 8)


class LocalChecks(unittest.TestCase):
    def test_hour_only(self):
        for venue in local.SYMBOL:
            b = local.archive(venue, 1000)
            b.loc[400, 'volume'] = 1_000_000.
            m = local.load(venue)
            x = local.features(b)
            y = local.predict(b, m)
            self.assertEqual(x.shape, (1000, 25))
            self.assertEqual(y.shape, (1000, 3))
            self.assertTrue(np.isnan(y[:12]).all() and np.isfinite(y[12:]).all())
            for i in (12, 187, 399, 400, 999):
                w = b.iloc[i-12:i+1]
                np.testing.assert_array_equal(x[i], reference(w))
                np.testing.assert_array_equal(y[i], local.predict(w, m)[-1])

    def test_mirror_and_flat(self):
        b, m = local.archive('bn', 500), local.load('bn')
        r = b.assign(open=200000-b.open, close=200000-b.close,
                     high=200000-b.low, low=200000-b.high)
        np.testing.assert_array_equal(local.predict(r, m), -local.predict(b, m))
        b[['open', 'high', 'low', 'close']] = 50_000.
        np.testing.assert_array_equal(local.predict(b, m)[12:], 0.)

    def test_invalid_inputs(self):
        b, m = local.archive('okx', 500), local.load('okx')
        for bad in [b.iloc[:12], b.drop(index=5), b.assign(t=b.t+1),
                    b.assign(volume=0), b.assign(high=b.low-1)]:
            with self.assertRaises(ValueError):
                local.predict(bad, m)
        with self.assertRaises(ValueError):
            local.predict(b, d6.load('okx'))
        with self.assertRaises(ValueError):
            local.fit(b.assign(t=b.t-b.t.iloc[-1]+local.CUTOFF+local.STEP), 'okx')

    def test_frozen_refit(self):
        for venue in local.SYMBOL:
            b = local.archive(venue, local.END)
            m = local.load(venue)
            self.assertEqual(m['trained_through'], 1797379200000)
            self.assertEqual(m['rows'], d6.load(venue)['rows'])
            trained = local.fit(b, venue)
            np.testing.assert_allclose(trained['coef'], m['coef'], atol=1e-12, rtol=0)


if __name__ == '__main__':
    unittest.main()
