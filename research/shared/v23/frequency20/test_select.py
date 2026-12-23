import unittest
from select20 import rolling,crosses,np


class HistoricalOnly(unittest.TestCase):
    def test_no_same_day(self):
        a = np.arange(109,dtype=float)
        c = rolling(a,33)
        self.assertEqual(c[0],57)
        for i in range(19):
            b = a.copy()
            b[90+i:] = 1e6
            self.assertEqual(rolling(b,33)[i],c[i])

    def test_empty_and_tie(self):
        a = np.full(91,-np.inf)
        a[:32] = .2
        self.assertEqual(rolling(a,33)[0],np.inf)
        a[32] = .2
        self.assertEqual(rolling(a,33)[0],.2)
        np.testing.assert_array_equal(crosses(np.array([1,1,1,2,3,3]),np.array([.1,.2,.9,np.nan,.4,.2]),.2),
                                      [False,True,False,False,True,False])


if __name__=='__main__':
    unittest.main()
