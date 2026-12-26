"""No outcomes from the test period are read here."""
import unittest

import numpy as np
import pandas as pd

from spot.train import (classify, DAY, gate, labels_at, GAP, attributes, controls, SCALE,
                        ratio, STEP, TEST)


class Train(unittest.TestCase):
    def test_asof_rank(self):
        t = np.arange(43, dtype='int64') * DAY
        s = np.r_[-np.arange(1, 41), 10, 10, 0]
        r = gate(t, s)
        self.assertEqual(r[39, 2], 0)
        self.assertEqual(tuple(r[40]), (40, 10, 1))
        self.assertEqual(tuple(r[41]), (41, 11, 1))
        self.assertEqual(tuple(r[42]), (42, 0, 0))
        s[40] = 9
        self.assertEqual(gate(t, s)[40, 2], 0)
        t[-1] = 121 * DAY
        self.assertEqual(tuple(gate(t, s)[-1]), (41, 0, 0))
        s[1] = 0
        self.assertEqual(tuple(gate(t, s)[-1]), (40, 0, 0))

    def test_cutoff(self):
        times = [GAP - 36 * STEP, TEST]
        labels = pd.DataFrame(dict(t=times[:1], p2=10, p5=10, p32=10, p35=11))
        r = labels_at(times, labels, [2, 5, 32, 35])
        self.assertTrue(np.isnan(r[1]).all())
        self.assertEqual(tuple(r[0]), (0, 0))
        labels.p32 = 11
        self.assertEqual(tuple(labels_at(times, labels, [2, 5, 32, 35])[0]), (1, 0))
        labels.t += 1
        with self.assertRaises(ValueError):
            labels_at(labels.t, labels, [2, 5, 32, 35])
        x = pd.DataFrame(dict(t=[GAP-2140000], up=0, down=1))
        for d in [150, 330, 1950, 2130]:
            x[f'ms{d}'] = x.t + d*1000 + 9999
            x[f'p{d}'] = 3000 - d
        self.assertEqual(tuple(labels_at(x.t, x, [150, 330, 1950, 2130])[0]), (0, 1))
        x.ms2130 += 1
        with self.assertRaises(ValueError):
            labels_at(x.t, x, [150, 330, 1950, 2130])

    def test_symmetry_and_training(self):
        a = np.arange(20.) - 6.
        frame = pd.DataFrame(dict(x=np.r_[a, 1., -1., 0., np.nan]))
        mask = frame.index < 20
        y = np.c_[frame.x > 3, frame.x < -2].astype(float)
        result, model = classify(frame, y, mask)
        self.assertGreater(result[20], 0)
        self.assertEqual(result[20], -result[21])
        self.assertEqual(result[22:].tolist(), [0, 0])
        self.assertEqual(model['n'], 20)
        y[~mask] = 1.-y[~mask]
        v, m = classify(frame, y, mask)
        self.assertEqual(model, m)
        np.testing.assert_array_equal(result, v)
        zero, _ = classify(pd.DataFrame({'a': np.ones(len(y))}), y, mask, weight_sum=312)
        self.assertTrue((zero == 0).all())

    def test_no_confidence_leak(self):
        f = pd.DataFrame(dict(t=[1, 2], G=[-SCALE, SCALE], close60=100, close90=101, previous=99,
                              buy60=1, sell60=3, buy30=2, sell30=2, ready=1))
        s = pd.DataFrame(dict(t=f.t, open1=100, last60=100, last90=102, status=['ok', 'grid'],
                              buy60=3, sell60=1, buy30=4, sell30=0))
        z = attributes(f, s)
        self.assertTrue(np.isnan(z.old_gap90.iloc[0]))
        self.assertTrue(np.isnan(z.gap90.iloc[1]))
        self.assertEqual(z.gap_flow60.iloc[0], 1.)
        self.assertEqual(z.old_gap_flow60.iloc[1], 1.)
        self.assertEqual(controls(f, s)['buy'].tolist(), [1, 0])
        self.assertEqual(ratio(0, 0), 0.)


if __name__ == '__main__':
    unittest.main()
