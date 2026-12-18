import unittest
import numpy as np
import pandas as pd
from calibration import DAY, sequential, correct
from economics import decompose, fills


class GuardTests(unittest.TestCase):
    def setUp(self):
        i = 155*DAY
        ix = np.r_[i-60*DAY-1, i-60*DAY, np.arange(i-300, i-24, 8), i-13, i-12, i, i+7]
        self.bars = pd.DataFrame(dict(i=ix, venue="bn", cal=False, warm=False,
            p_path=.4, p_profit=.6, p_event=.2, profit=True, event=False, Neutral=-1))

    def test_maturity_and_lookback(self):
        row = sequential(self.bars).iloc[0]
        self.assertEqual(row.first_input, 95*DAY)
        self.assertEqual(row.last_label, row.i-1)
        self.assertLess(row.q_event, .2)
        self.assertGreater(row.q_profit, .6)

    def test_future_edits(self):
        row = sequential(self.bars).iloc[0]
        self.bars.loc[self.bars.i >= 155*DAY-12, ["profit","event"]] = [False, True]
        changed = sequential(self.bars).iloc[0]
        pd.testing.assert_series_equal(row, changed)

    def test_no_small_sample_fit(self):
        self.assertEqual(correct(.6, np.ones(29), np.zeros(29)), (0,.6))
        self.assertFalse(sequential(self.bars.tail(8)).high_event.any())

    def test_contamination(self):
        for name, value in (("venue", "okx"), ("warm", True), ("cal", True),
                            ("p_profit", 2.), ("Neutral", 0), ("i", 155*DAY)):
            x = self.bars.copy()
            x.loc[0, name] = value
            with self.assertRaises(ValueError):
                sequential(x)

    def test_fee_and_payoff(self):
        gross = np.array([100., -100., 100., -100.])
        x = decompose(gross, gross-10.)
        self.assertAlmostEqual(x["break_even"], .55)
        self.assertTrue(np.isnan(decompose(gross[:1], gross[:1]-10)["break_even"]))
        for side in (-1,1):
            g, n = fills(side, 100., 100.)
            self.assertAlmostEqual(g, 0)
            self.assertAlmostEqual(n, -14.)


if __name__ == "__main__":
    unittest.main()
