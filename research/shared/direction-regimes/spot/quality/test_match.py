"""Artificial market-data fault injection. These rows never enter the historical results."""
import unittest
import numpy as np
from spot.quality.reconcile import assess, minute


class Check(unittest.TestCase):
    def setUp(self):
        self.tick = np.arange(120)*1000
        a = self.a = np.zeros((120, 14), dtype='<i8')
        a[:, 0] = self.tick+1
        a[:, 1:5] = 10000
        a[:, 5:9] = [51, 37, 5, 3]
        a[:, 9] = self.tick+1
        a[:, 10] = 10000
        a[:, 11] = self.tick+2
        a[:, 12] = 10000
        self.ref = np.array([[0, 59999, *minute(a[:60])], [60000, 119999, *minute(a[60:])]])

    def probe(self, asof=120000):
        return assess(0, self.a, self.tick, self.ref, asof)

    def test_jumps_are_not_invented_missing_volume(self):
        self.a[[0, 50, 117], 13] = [1, 2, 1]
        self.assertEqual(self.probe(), 'ok')
        self.assertEqual(self.probe(119999), 'unfinished')

    def test_clock(self):
        self.tick[10] = 10003
        self.assertEqual(self.probe(), 'clock')
        self.tick[10] = 10000
        self.a[10, 9] = 11000
        self.assertEqual(self.probe(), 'trade_time')
        self.a = self.a[1:]
        self.assertEqual(self.probe(), 'clock')

    def test_official_fields(self):
        for j in range(2):
            for k in range(9):
                self.ref[j, k] += 1
                self.assertNotEqual(self.probe(), 'ok')
                self.ref[j, k] -= 1
        self.ref[0] = -1
        self.assertEqual(self.probe(), 'missing_minute')

    def test_second_minute_does_matter(self):
        self.a[110, 6] -= 1
        self.assertEqual(self.probe(), 'm2_volume')
        self.a[110, 6] += 1
        self.a[110, 7] += 1
        self.assertEqual(self.probe(), 'm2_count')
        self.a[70, 4] = 0
        self.assertEqual(self.probe(), 'price')

    def test_no_future(self):
        data = np.r_[self.a, np.ones((120, 14), dtype='int64')]
        check = lambda: assess(0, data[:120], self.tick, self.ref, 120000)
        self.assertEqual(check(), 'ok')
        data[120:] = -1
        self.assertEqual(check(), 'ok')
        self.assertEqual(assess(0, data, self.tick, self.ref, 120000), 'clock')


if __name__ == '__main__':
    unittest.main()
