"""Synthetic boundaries for causality, OHLC ambiguity, funding and serial execution."""
import unittest
from exits22 import np, close_paths, serial, funding


def replay(changes=None,flips=()):
    b = np.full((40,5),100.)
    d = np.ones(len(b),int)
    # decision bar 0, entry bar 2. R=100 bp gives stop 99, target 102.
    for n,(o,h,l,c) in (changes or {}).items():
        b[n,1:5] = (o,h,l,c)
    d[list(flips)] = -1
    items = list(close_paths(b,d,np.array([0]),np.array([1]),5,np.array([100.])))
    return {key:tuple(v.item() for v in data[:4]) for key,*data in items}


class Boundaries(unittest.TestCase):
    def test_both(self):
        self.assertEqual(replay({2:(100,103,98,102)})['combo'],(3,99,1,1))

    def test_gap(self):
        self.assertEqual(replay({3:(97,103,96,100)})['combo'],(4,97,1,0))
        self.assertEqual(replay({3:(103,104,96,100)})['combo'],(4,102,2,0))

    def test_wait(self):
        self.assertEqual(replay(flips=[1,2])['combo'],(13,100,0,0))
        self.assertEqual(replay(flips=[2,3])['combo'],(5,100,3,0))
        self.assertEqual(replay({4:(100,103,100,102)},[2,3])['combo'],(5,102,2,0))
        self.assertEqual(replay({5:(100,104,98,102)},[2,3])['combo'],(5,100,3,0))
        self.assertEqual(replay({5:(98,104,97,102)},[2,3])['combo'],(5,98,1,0))
        self.assertEqual(replay(flips=[10,11])['combo'],(13,100,0,0))

    def test_cash(self):
        curve = np.full(400,np.nan)
        curve[96] = .01
        values,cross = funding(curve,np.array([95,96,95,190]),np.array([96,98,98,194]),
                               np.full(4,100.),np.array([1,1,-1,-1]))
        np.testing.assert_array_equal(cross,[True,False,True,True])
        np.testing.assert_allclose(values,[-1,0,1,np.nan],equal_nan=True)

    def test_single(self):
        np.testing.assert_array_equal(serial(np.array([4,7,11,12]),np.array([12,13,14,15])),
                                      [True,False,True,False])


if __name__=='__main__':
    unittest.main()
