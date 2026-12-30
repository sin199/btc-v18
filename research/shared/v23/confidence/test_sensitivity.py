import unittest
import numpy as np
from sensitivity import path, guard_limit, checked_minute, control, compare


class Execution(unittest.TestCase):
    def test_basics(self):
        previous = np.tile([100., 100.075, 99.925, 100.], (12, 1))
        self.assertEqual(guard_limit(previous), 15)
        for s in [-1, 1]:
            t = {'side': s, 'reference': 100, 'stop': 100-s*.15}
            self.assertEqual(control(t, previous)[:2], (s, 100))
        wide = np.tile([100., 102., 99., 100.], (12, 1))
        self.assertEqual(guard_limit(wide), 45)

    def test_paths_and_timing(self):
        for s in (1, -1):
            args = (s, 100., 100.-s*.3, 15.)
            bad, good = (2, 1) if s == 1 else (1, 2)
            a = np.tile([100., 100.05, 99.95, 100.], (60, 1))
            self.assertAlmostEqual(path(a, *args)['net'], -14)
            a[4, bad] = 100.-s*.15
            self.assertEqual(path(a, *args, protection=True)['state'], 'guard_touch')
            self.assertEqual(path(a, *args)['state'], 'filled')
            a[4, bad] = 100.-s*.05
            a[5, good] = 100.+s*.45
            self.assertEqual(path(a, *args)['reason'], 'target')
            self.assertEqual(path(a, *args, delay=6)['reason'], 'expiry')
            a[5, bad] = 100.-s*.3
            self.assertEqual(path(a, *args)['reason'], 'stop')
            self.assertEqual(path(a, *args, delay=6)['state'], 'wait_stop')
            a[5, 0] = 100.+s*.16
            self.assertEqual(path(a, *args)['state'], 'deviation')
            a[5, 0] = 100.-s*.31
            self.assertEqual(path(a, *args)['state'], 'open_stop')
            with self.assertRaises(ValueError):
                path(a[:12], *args, delay=6)

    def test_minute_integrity(self):
        ar = np.ones((12, 5, 12))
        ar[:, :, 1] = ar[:, :, 2] = np.arange(1, 61).reshape(12, 5)
        five = np.ones((12, 6))
        five[:, 5] = 5
        self.assertEqual(checked_minute(ar, five), 'ok')
        ar[1, 0, 1] = ar[1, 0, 2] = 13
        self.assertEqual(checked_minute(ar, five), 'trade_ids')
        ar[1, 0, 1] = ar[1, 0, 2] = 6
        ar[1, 0, 4] = 2
        self.assertEqual(checked_minute(ar, five), 'five_minute_mismatch')
        ar[1, 0, 4] = np.nan
        self.assertEqual(checked_minute(ar, five), 'missing')

    def test_empty_window(self):
        result = compare([{'check': 'before_archive'}])
        self.assertEqual(result['paired']['fills'], 0)
        self.assertIsNone(result['paired']['mean_delta'])


if __name__ == '__main__':
    unittest.main()
