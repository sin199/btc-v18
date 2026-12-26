import unittest
import numpy as np
import pandas as pd

from spot.prints.fit import summarize, design, MORE


class Features(unittest.TestCase):
    def fixture(self):
        f = pd.DataFrame(dict(t=[1, 2, 3], G=[1, -1, 1], previous=[200]*3))
        x = np.zeros((3, 90, 14), dtype='<i8')
        x[:, [0, 61], 4] = [201, 202]
        x[:, [0, 61], 5] = [30, 5]
        x[:, [0, 61], 6] = [10, 5]
        x[:, [0, 61], 7] = [2, 5]
        x[:, [0, 61], 8] = [1, 4]
        return f, x

    def test_count_gap(self):
        f, x = self.fixture()
        raw = summarize(f, x)
        self.assertTrue(raw.usable.eq(1).all())
        m = design(raw)
        self.assertTrue(np.allclose(m[MORE], [[-.5, .6]]*3))
        self.assertTrue(np.isnan(m.old_count_gap60[0]))
        self.assertEqual(m.old_count_gap60[1], -.5)

    def test_jump_cannot_revise_history(self):
        f, x = self.fixture()
        x[1, 89, 13] = 1
        raw = summarize(f, x)
        self.assertEqual(raw.usable.tolist(), [1, 0, 1])
        m = design(raw)
        self.assertTrue(np.isnan(m.count_gap60[1]))
        self.assertTrue(np.isnan(m.old_count_gap60[2]))
        self.assertTrue(np.isfinite(m.count_gap60[0]))

    def test_empty_segment(self):
        f, x = self.fixture()
        x[0, 60:] = 0
        self.assertEqual(summarize(f, x).usable.tolist(), [0, 1, 1])
        with self.assertRaises(ValueError):
            summarize(f, x[:, :89])


if __name__ == '__main__':
    unittest.main()
