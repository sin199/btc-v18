import unittest
from freeze import np, pd, emit, design, archive, D, M
from events import pivots, labels


def series(path):
    return pd.Series(path, index=M*np.arange(len(path)))


class Tests(unittest.TestCase):
    def test_edges(self):
        for side in (1, -1):
            p = np.zeros(86)
            p[:30] = 1
            p[75:85] = 50
            p[85] = 35
            q = series(10000+side*p)
            self.assertEqual(pivots(q).values.tolist(),
                             [[30*M,75*M,side,10000,10000+side*50,10000+side*35]])
            self.assertEqual(labels(q, np.array([0,20,21])*M)[0].tolist(), [side,side,0])
            q.iloc[-1] -= side
            self.assertTrue(pivots(q).empty)

    def test_invalidates(self):
        for bad in (9999, np.nan):
            p = series([10001]*10+[10000]*44+[bad]+[10050]*11)
            self.assertTrue(pivots(p).empty)
        with self.assertRaises(ValueError):
            pivots(p.drop(5*M))

    def test_spacing(self):
        s = np.ones((2, 16))
        s[0,0] = 2
        s[1,1:] = 2
        self.assertEqual(emit(s,2).tolist(), [1]+[0]*6+[-1]+[0]*6+[-1,0])
        self.assertFalse(emit(s,3).any())

    def test_asof(self):
        b = archive('bn', 22*D)
        x, _ = design(b)
        y, _ = design(b.iloc[:21*D])
        np.testing.assert_array_equal(x[:,:21*D], y)


if __name__ == '__main__':
    unittest.main()
