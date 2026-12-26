"""Artificial boundary checks, independent of any observed performance."""
import unittest
import numpy as np
import pandas as pd
from spot.judgment import marks, wave_responses, totals


class Judgment(unittest.TestCase):
    def sample(self):
        return pd.DataFrame(dict(entry=[10000]*10, end=[10020, 9980, 9999, 10000, 0, 10005,
                                                        9980, 10002, 10003, 9980],
                                 valid=[1, 1, 1, 1, 0, 1, 1, 1, 1, 1], full=1,
                                 hit_sec=[300, 1799, 350, 750, -1, 950, 299, -1, 900, 500],
                                 pre_sec=[-1]*9+[149], side=[1, -1, 1, 0, 0, -1, -1, 0, 1, -1],
                                 carry_bp=2.))

    def test_first_passage(self):
        s = np.array([1, -1, 1, 1, 1, 1, -1, 1, 0, -1])
        v = marks(s, self.sample())
        r = totals(v, np.ones(len(s), bool))
        self.assertEqual((r['early'], r['reversed'], r['tied'], r['previous']), (2, 1, 1, 1))
        self.assertEqual((r['missing'], r['flat'], r['abstain'], r['priced']), (1, 1, 1, 8))
        self.assertEqual((r['too_fast'], r['opposite'], r['untouched']), (1, 1, 1))
        self.assertEqual((r['right'], r['rate']), (6, .6))
        self.assertAlmostEqual(v['net_bp'][0], 20-2-7*2.002)
        self.assertAlmostEqual(v['stress_bp'][1], 20+2-15*1.998)
        self.assertTrue(np.isnan(v['net_bp'][4]) and np.isnan(v['net_bp'][8]))

    def test_coverage_edges(self):
        t = np.array([0, 3600000])
        s = np.array([-1, 1])
        use = np.array([True, True])
        times = np.array([299999, 300000, 1800000, 1800001, 4000000]) + 150000
        waves = pd.DataFrame(dict(touch=times))
        self.assertEqual(wave_responses(t, s, use, 150, waves).tolist(), [0, -1, -1, 0, 1])
        self.assertEqual(wave_responses(t, s, use, 150, waves, 59).tolist(), [-1, -1, 0, 0, 1])
        self.assertTrue((wave_responses(t, s, ~use, 150, waves) == 0).all())
        with self.assertRaises(ValueError):
            wave_responses(t//2, s, use, 150, waves)


if __name__ == '__main__':
    unittest.main()
