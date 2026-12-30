"""Offline invariants for frozen D5, split boundaries and paired scoring."""
import json
import unittest

from d5_model import (D, HORIZONS, HERE, d1, design, labels, cutoffs,
                      sides, np, pd)
from comparisons import recent, folds, positions
from develop import candidates
from fit import load, predict
from metrics import describe, gates, paired_intervals
from agreement import agreement


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = recent('okx')
        cls.model = load('okx')

    def test_causal_window(self):
        cutoff = 723
        before = self.b.iloc[:cutoff].copy()
        v = design(before).iloc[-1]
        future = self.b.copy()
        future.loc[cutoff:, ['open', 'low', 'high', 'close', 'volume']] *= 2
        np.testing.assert_array_equal(v, design(future).iloc[cutoff - 1])
        closed = before.tail(289).reset_index(drop=True)
        np.testing.assert_allclose(v, design(closed).iloc[-1], atol=1e-6, rtol=0)
        self.assertEqual(62, len(v))
        for key in ('open', 'high', 'low', 'volume'):
            invalid = closed.copy()
            invalid.loc[4, key] = -1
            with self.assertRaises(ValueError):
                predict(self.model, invalid)
        for key, value in [('t', closed.t.iat[2]), ('close', np.nan)]:
            invalid = closed.copy()
            invalid.loc[3, key] = value
            with self.assertRaises(ValueError):
                predict(self.model, invalid)
        for part in (closed.iloc[:-1], before):
            with self.assertRaises(ValueError):
                predict(self.model, part)
        closed.t += d1.CUTOFF - closed.t.iat[-1]
        with self.assertRaises(ValueError):
            predict(self.model, closed)

    def test_price_reflection(self):
        a = self.b.iloc[:289].copy()
        b = a.copy()
        for col in ('open', 'close', 'high', 'low'):
            source = {'high': 'low', 'low': 'high'}.get(col, col)
            b[col] = a.close.iat[-1] ** 2 / a[source]
        np.testing.assert_allclose(design(a).iloc[-1], -design(b).iloc[-1], atol=1e-6, rtol=0)
        first, other = predict(self.model, a), predict(self.model, b)
        np.testing.assert_allclose(first['scores'], -np.array(other['scores']), atol=1e-7, rtol=0)
        self.assertEqual(first['directions'], [-d for d in other['directions']])
        self.assertEqual(first['strong'], other['strong'])

    def test_time_splits_and_last_label(self):
        for begin, stop, count in ((365, 730, 12), (185, 365, 6)):
            periods = list(folds(begin, stop))
            self.assertEqual(count, len(periods))
            cursor = begin * D
            for train, start, end in periods:
                self.assertTrue(0 <= train < start < end <= stop*D)
                self.assertEqual(start, cursor)
                self.assertLessEqual(start - train, 365*D)
                ix, y = labels(np.arange(end), train, start)
                self.assertEqual(ix[0], train + D)
                self.assertEqual(ix[-1] + 12, start - 1)
                self.assertTrue((y == 1).all())
                evaluate = positions(start, end)
                self.assertEqual(start, evaluate[0])
                self.assertEqual(evaluate[-1] + 12, end - 1)
                cursor = end
            self.assertEqual(stop * D, cursor)
        with self.assertRaises(ValueError):
            labels(np.ones(D+12), 0, D+12)

    def test_training_ignores_unavailable_labels(self):
        cutoff = 10 * D
        x = design(self.b)
        price = self.b.close.to_numpy().copy()
        original = candidates(x, price, 0, cutoff)['recent']
        price[cutoff:] *= 1.2
        x.iloc[cutoff:] *= 2
        changed = candidates(x, price, 0, cutoff)['recent']
        np.testing.assert_array_equal(original, changed)
        with self.assertRaises(ValueError):
            cutoffs(np.ones((30 * D - 1, 3)))
        self.assertEqual(sides(np.array([-1., 0., 1.])).tolist(), [-1, -1, 1])
        with self.assertRaises(ValueError):
            sides(np.array([np.inf]))

    def test_flat_disagreement_and_empty(self):
        g = pd.DataFrame(dict(actual=[-1, 0, 1, 1, 1], d1=[1, 1, -1, 1, 1],
                               d5=[-1, -1, -1, -1, 1], trend=[0, 1, -1, 0, 1],
                               strong=[True, True, False, True, True]))
        r = describe(g, np.ones(5, dtype=bool))
        self.assertEqual([r[k] for k in ('n', 'flat', 'd5', 'd1', 'fixed', 'broken',
                                           'changes', 'trend', 'fade')], [5, 1, 2, 2, 1, 1, 3, 1, 1])
        self.assertEqual(agreement(g).tolist(), [False, False, False, False, True])
        self.assertTrue(np.isnan(describe(g, np.zeros(5, dtype=bool))['rate']))
        self.assertEqual(paired_intervals(g, np.zeros(5, dtype=bool), [0, 1, 1, 2, 2], 2),
                         {'draws': 0})

    def test_policy_requires_both_windows(self):
        for venue in ('okx', 'bn'):
            base = HERE / 'results' / venue
            rows = pd.read_csv(base / 'summary.csv')
            self.assertEqual(gates(rows), json.loads((base / 'gates.json').read_text())['decisions'])
            expected = [venue == 'okx'] * len(HORIZONS)
            self.assertEqual([v['primary'] for v in gates(rows)], expected)
            for field in ('delta', 'd5_up_recall', 'd5_down_recall'):
                bad = rows.copy()
                bad.loc[(bad.period == 'archive') & (bad.group == 'all'), field] = 0
                self.assertFalse(any(v['primary'] for v in gates(bad)))
            bad = rows.copy()
            bad.loc[bad.period == 'recent', 'delta'] = 0
            self.assertFalse(any(v['primary'] or v['emphasize'] for v in gates(bad)))
            with self.assertRaises(ValueError):
                gates(pd.concat([rows, rows]))


if __name__ == '__main__':
    unittest.main()
