"""D6 mechanics only. No post-cutoff prices and no accuracy evaluation."""
import copy
import json
import unittest

import numpy as np

import train_d6 as d


class DirectionTests(unittest.TestCase):
    def test_mirror_and_flat(self):
        for venue in d.SYMBOL:
            m = d.load(venue)
            b = d.archive(venue, 700)
            mirror = b.copy()
            for k, reflected in [('open', 'open'), ('close', 'close'),
                                 ('high', 'low'), ('low', 'high')]:
                mirror[k] = 200_000 - b[reflected]
            np.testing.assert_array_equal(d.features(mirror), -d.features(b))
            np.testing.assert_array_equal(d.predict(mirror, m), -d.predict(b, m))
            b[['open', 'close', 'high', 'low']] = 50_000.
            np.testing.assert_array_equal(d.predict(b, m)[d.HISTORY:], 0.)

    def test_contiguous_and_causal(self):
        for venue in d.SYMBOL:
            b, m = d.archive(venue, 2500), d.load(venue)
            y = d.predict(b, m)
            self.assertEqual(y.shape, (len(b), 3))
            self.assertTrue(np.isnan(y[:d.HISTORY]).all())
            self.assertTrue(np.isfinite(y[d.HISTORY:]).all())
            for i in [288, 289, 1401, 2499]:
                w = b.iloc[i-288:i+1]
                np.testing.assert_array_equal(d.predict(w, m)[-1], y[i])
                self.assertEqual(d.features(w)[-1, -1],
                                 np.sign(b.close.iloc[i] - b.close.iloc[i-12]))
            for bad in [b.iloc[:288], b.drop(index=200),
                        b.assign(t=b.t + 1), b.assign(volume=0.)]:
                with self.assertRaises(ValueError):
                    d.predict(bad, m)
            bad = copy.deepcopy(m)
            bad['features'].reverse()
            with self.assertRaises(ValueError):
                d.predict(b, bad)

    def test_labels_and_cutoff(self):
        for minutes in d.HORIZONS:
            close = np.arange(500, dtype=float)
            h = minutes // 5
            close[288+h] = close[288]
            i, y = d.targets(close, minutes)
            self.assertNotIn(288, i)
            self.assertEqual(i[-1]+h, 499)
            np.testing.assert_array_equal(y, np.sign(close[i+h]-close[i]))
        b = d.archive('bn', 500)
        with self.assertRaises(ValueError):
            d.fit(b.assign(t=b.t - b.t.iloc[-1] + d.CUTOFF + d.STEP), 'bn')

    def test_frozen_refit_and_cuts(self):
        for venue in d.SYMBOL:
            b = d.archive(venue, d.END)
            self.assertEqual(b.t.iloc[-1], 1797379200000)
            model = d.load(venue)
            trained = json.loads(json.dumps(d.fit(b, venue), allow_nan=False))
            np.testing.assert_allclose(trained['coef'], model['coef'], atol=1e-12, rtol=0)
            scores = d.predict(b, model)
            for j, h in enumerate(d.HORIZONS):
                idx, _ = d.targets(b.close.to_numpy(), h)
                self.assertEqual(model['rows'][j], len(idx))
                self.assertGreater(model['cuts'][j], 0)
                self.assertEqual(model['cuts'][j], np.quantile(abs(scores[idx, j]), 0.60))


if __name__ == '__main__':
    unittest.main()
