"""No exchange data. All prices, masks and probabilities here are synthetic."""
from dataclasses import replace
from decimal import Decimal as D
import unittest

import numpy as np

import stats10 as s


def row(pa=.45, pb=.55, price="10020", entry="10000", alarm=True):
    return dict(state="SCORED", pa=pa, pb=pb, a=1 if pa >= .5 else -1,
                b=1 if pb >= .5 else -1, entry=entry, exit=price, alarm=alarm,
                regime="TREND_EXPAND")


class TestStats10(unittest.TestCase):
    def test_zero_cost_boundary_and_flat(self):
        # Equal nominal fees on the two *different* prices exactly erase this gain.
        up = s._pair(0, row(entry="9993", price="10007"))
        down = s._pair(1, row(entry="10007", price="9993"))
        self.assertEqual((up.b.net, down.a.net), (0, 0))
        self.assertEqual(s._summary([up], "b").wins, 0)
        self.assertIsNone(s._summary([up], "b").pf)
        self.assertEqual(s._summary([up], "a").pf, 0)
        self.assertEqual(s._summary([s._pair(2, row())], "b").pf, D("Infinity"))
        flat = s._pair(3, row(price="10000"))
        self.assertFalse(flat.a.hit or flat.b.hit or flat.large)
        self.assertEqual(flat.a.net, -14)
        self.assertIsNone(s._summary([flat], "b").brier)
        self.assertIsNone(s._summary([up, flat], "b").auc)

    def test_auc_brier_and_pf(self):
        self.assertEqual(s._auc([(.7, 1), (.7, 0), (.9, 1), (.8, 0)]), .625)
        bets = [s._pair(i, row(pb=.5, price=price))
                for i, price in enumerate(("10020", "9980", "10000"))]
        summary = s._summary(bets, "b")
        self.assertEqual((summary.n, summary.hits, summary.wins), (3, 1, 1))
        self.assertEqual((summary.auc, summary.brier), (.5, .25))
        self.assertEqual(summary.pf, D("5.986") / D("47.986"))
        self.assertEqual(summary.mean, -14)

    def test_independent_gates_paired_difference_and_alarm(self):
        rows = [row(price="10014"), row(.45, .5, "9986"), row(.54, .55, "10000"),
                row(.6, .4, "10020", alarm=False), {"state": "MISSING"}]
        report = s.render(rows, final=True)
        self.assertIn("共同入选 1 次，只 A 1 次，只 B 1 次", report)
        self.assertIn("改对 1 次，改错 2 次，非平价分歧 3 次", report)
        self.assertIn("配对方向胜率差为 -25.000", report)
        self.assertIn("捕获率 2/3", report)
        self.assertIn("虚警占预警比例 1/3", report)
        self.assertIn("B 20.00% 至 40.00%", report)
        self.assertIn("尚未终评", report)
        with self.assertRaises(ValueError):
            s.render([dict(row(), signal=-1)])

    def test_thresholds(self):
        b = s.Summary(1280, 704, 300, D("0.5"), D("1.2"), .55, .24)
        ci = (0.0001, .1)
        self.assertEqual(s._direction(b, 100, 703, ci, ci), "通过")
        self.assertEqual(s._direction(b, 100, 704, ci, ci), "未通过")
        self.assertEqual(s._direction(b, 100, 703, (0, .1), ci), "未通过")
        self.assertEqual(s._direction(b, 99, 703, ci, ci), "证据不足")
        self.assertEqual(s._direction(replace(b, n=1276), 100, 703, ci, ci), "证据不足")
        self.assertEqual(s._direction(replace(b, n=1277), 100, 703, ci, ci), "通过")
        self.assertEqual(s._direction(replace(b, auc=None), 100, 703, ci, ci), "证据不足")
        self.assertEqual(s._direction(replace(b, auc=.5499), 100, 703, ci, ci), "未通过")
        b = replace(b, n=200, hits=110)
        self.assertEqual(s._economics(b, ci), "通过")
        self.assertEqual(s._economics(b, (0, .01)), "未通过")
        self.assertEqual(s._economics(replace(b, n=199), ci), "证据不足")
        self.assertEqual(s._economics(replace(b, hits=109), ci), "未通过")
        self.assertEqual(s._economics(replace(b, pf=D("1.1999")), ci), "未通过")

    def test_resampling_cutoff(self):
        x = np.ones(10000)
        den = x.copy()
        den[:100] = 0
        band, count = s._interval(x, den)
        self.assertEqual(count, 9900)
        np.testing.assert_array_equal(band, [1, 1])
        den[100] = 0
        self.assertEqual(s._interval(x, den), (None, 9899))

    def test_circular_days_and_pooled_denominators(self):
        # First day has 24 disagreements. Each other day has one scored agreement.
        first = [s._pair(i, row()) for i in range(24)]
        rest = [s._pair(i*24, row(.51, .51)) for i in range(1, 56)]
        diff, hit, net = s._bootstrap(first + rest)
        starts = np.random.default_rng(2210).integers(0, 56, size=(10000, 8))
        copies = ((starts == 0) | (starts >= 50)).sum(axis=1)
        expected = 24 * copies / (56 + 23 * copies)
        np.testing.assert_allclose(diff[0], np.quantile(expected, [.025, .975]))
        np.testing.assert_array_equal(hit[0], [1, 1])
        self.assertEqual(net, (None, int((copies > 0).sum())))

    def test_final_only(self):
        self.assertIn("尚未终评", s.render([]))
        self.assertIn("证据不足", s.render([{"state": "GAP"}] * s.SLOTS, True))
        rows = [row(), row(.55, .45, "9980")] * 672
        self.assertNotIn("期末复核", s.render(rows))
        report = s.render(rows, True)
        self.assertIn("方向主检验为**通过**", report)
        self.assertIn("B 信号经济门槛为**通过**", report)
        self.assertEqual(report, s.render(rows, True))


if __name__ == "__main__":
    unittest.main()
