"""Checks on adversarial artificial inputs, never scored or mixed into market rows."""
import unittest
from hashlib import sha256
from tempfile import TemporaryDirectory
from pathlib import Path
from zipfile import ZipFile
import numpy as np

from spot.build import aggregate, daily, visible
from spot.source import BASE, filename, stamps, by_day


def fixture(t, m):
    a = np.zeros((90, 12))
    a[:, 0] = (t + np.arange(90) * 1000) * m
    a[:, 6] = a[:, 0] + 1000*m - 1
    a[:, 1:5] = 1 + np.arange(90)[:, None]
    a[:, 5] = .0001
    a[:, 9] = .00001
    a[:, 8] = 1
    return a


class Validate(unittest.TestCase):
    def test_source(self):
        self.assertEqual(len(by_day()), 590)
        self.assertEqual(len(stamps()), 980)
        for d in ['2026-12-01', '2023-11-30', '2024-01-01/extra', 'invalid']:
            with self.assertRaises(ValueError):
                filename(d)

    def test_partial_empty_gap(self):
        t = stamps()[-1]
        a = fixture(t, 1000)
        self.assertEqual(aggregate(t, a[1:], 1000)['status'], 'grid')
        a[7, 6] -= 1
        self.assertEqual(aggregate(t, a, 1000)['status'], 'partial')
        a = fixture(t, 1000)
        a[60:, [5, 8, 9]] = 0
        self.assertEqual(aggregate(t, a, 1000)['status'], 'no_trades')
        a[60, 9] = 1
        with self.assertRaises(ValueError):
            aggregate(t, a, 1000)

    def test_extremes(self):
        t = stamps()[0]
        a = fixture(t, 1)
        a[[0, 59, 60, 89], 5:6] = 0
        a[[0, 59, 60, 89], 8:10] = 0
        r = aggregate(t, a, 1)
        self.assertEqual((r['open1'], r['last60'], r['last90']), (200, 5900, 8900))
        self.assertEqual((r['traded60'], r['traded30'], r['age90']), (58, 28, 1))
        self.assertEqual((r['buy60'], r['sell30']), (58000, 252000))

    def test_exclusive_cutoff_and_hash(self):
        d = list(by_day())[-1]
        t = by_day()[d][0]
        a = fixture(t, 1000)
        with TemporaryDirectory() as folder:
            file = Path(folder) / filename(d)
            r = dict(day=d, status='ok', url=BASE + file.name)
            results = []
            for extra in (0, 1):
                with ZipFile(file, 'w') as z:
                    block = np.vstack([a, fixture(t+90000, 1000)]) if extra else a
                    text = '\n'.join(','.join(f'{x:.0f}' if i in (0, 6, 8) else f'{x:.8f}' for i, x in enumerate(row)) for row in block)
                    z.writestr(file.stem + '.csv', text)
                with self.assertRaises(ValueError):
                    daily(file.parent, dict(r, sha256='0'*64), [t])
                r.update(sha256=sha256(file.read_bytes()).hexdigest(), size=file.stat().st_size)
                results.extend(daily(file.parent, r, [t]))
            self.assertEqual(results[0], results[1])
            self.assertEqual(results[0]['last90'], 9000)

    def test_minute_does_not_borrow(self):
        x = np.array([[0, 5, 9, 1, 7, 20, 100, 5, 25], [60000, 1, 1, 1, 1, 0, 0, 0, 0.]])
        m = {'perp': x, 'spot': x.copy()}
        saved = visible(m, np.array([0]))
        x[1, 1:] = np.nan
        np.testing.assert_array_equal(saved, visible(m, np.array([0])))


if __name__ == '__main__':
    unittest.main()
