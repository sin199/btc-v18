"""Synthetic checks, no requests or research outcomes."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np

from feed import BEGIN, F, INDEX, M, PATH, START, TIMES, state
from score import TEST, boot, clean, draw, nearest


class ReboundTests(unittest.TestCase):
    def test_range_strict_boundary_and_prefix(self):
        x = np.zeros((INDEX[-1]+3, 6))
        x[:, 3] = 100
        i = INDEX[0]
        self.assertEqual(state(x)[0][0], 1)
        # Net 6, path 20. Exactly 0.30 must be outside the range.
        x[i-1:i+1, 3] = (113, 106)
        self.assertEqual(state(x)[0][0], 0)
        x[i+1, 3] = np.nan
        self.assertEqual(state(x)[0][:2].tolist(), [0, -1])
        x[i, 3] = 105
        self.assertEqual(state(x)[0][0], 1)

    def test_matching_ties_and_embargo(self):
        i = np.flatnonzero(TIMES == START+120*M)[0]
        x = np.zeros(len(TIMES))
        ix = nearest(i, np.ones(len(x), bool), x, x)
        self.assertEqual(len(ix), 20)
        self.assertEqual(ix[0], i-13)
        self.assertTrue(all(TIMES[j] % (24*60*M) < 360*M for j in ix))
        self.assertTrue(all(a-b >= 13 for a, b in zip(ix, ix[1:])))
        self.assertFalse(nearest(i, TIMES > START+55*M, x, x))

    def test_time_spacing(self):
        x = np.zeros(27, bool)
        x[[0, 5, 12, 13, 25, 26]] = True
        self.assertEqual(np.flatnonzero(clean(x)).tolist(), [0, 13, 26])

    def test_bootstrap(self):
        w = draw()
        self.assertEqual(w.shape, (10000, 180))
        self.assertTrue((w.sum(1) == 180).all())
        self.assertTrue((boot(np.ones(len(TEST)), TEST, w) == 1).all())
        self.assertTrue(np.isnan(boot(TEST, TEST & False, w)).all())

    def test_model_missing_data(self):
        history = sys.argv[1] if len(sys.argv) == 2 else None
        if not history:
            self.skipTest("pass the archived worktree to exercise JS")
        rows = [[BEGIN+i*F, a, a+10, a-5, a+2, 15, 15*a, a+1, a+1]
                for i, a in enumerate(20000+np.sin(np.arange(6500)/20)*100)]
        rows[6200][5] = None
        calls = json.loads(subprocess.check_output(["node", str(PATH/"calls.cjs"),
                           str(Path(history).resolve())], input=json.dumps([6100, rows]).encode()))
        self.assertEqual(len(calls), 400)
        self.assertNotIn(None, calls[:100])
        self.assertEqual(calls[100:], [None]*300)


if __name__ == "__main__":
    unittest.main(argv=sys.argv[:1])
