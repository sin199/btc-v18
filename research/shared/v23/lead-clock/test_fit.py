"""Boundary, chronology, unit and clock regressions."""
import unittest

from fit import BASE, CUTS, M, features, np, strict_side


class Clock(unittest.TestCase):
    def setUp(self):
        self.bars = np.tile([10000,10000,10000,10000,2,1,10], (600,1)).astype('int64')
        self.bars = np.vstack([np.broadcast_to(self.bars[0],(BASE,7)),self.bars])
        self.price = np.full(600,10000)
        self.bad = np.zeros(600,bool)
        self.delay = np.zeros(600,int)
        self.t = np.array([CUTS[0]+300*M])

    def y(self):
        return strict_side(self.bars,(self.price,self.delay,self.bad),self.t,2)[0]

    def test_lookahead(self):
        x = features(self.bars,self.t)
        self.bars[BASE+300:] *= 10
        np.testing.assert_array_equal(features(self.bars,self.t),x)
        self.bars[BASE+299,4] = 0
        self.assertFalse(np.isfinite(features(self.bars,self.t)).all())

    def test_boundary(self):
        self.price[332] += 1
        self.bars[BASE+307,1] += 20
        self.delay[302] = 8
        self.assertEqual(self.y(),0)
        self.delay[307] = 8
        self.assertEqual(self.y(),1)
        self.bars[BASE+307,2] -= 20
        self.assertEqual(self.y(),0)

    def test_premove(self):
        self.price[332] -= 1
        self.bars[BASE+308,2] -= 20
        self.assertEqual(self.y(),-1)
        self.bars[BASE+301,1] += 20
        self.assertEqual(self.y(),0)
        self.bars[BASE+301,1] -= 20
        self.bad[331] = True
        self.assertEqual(self.y(),0)

    def test_maturity(self):
        self.bars[BASE+308,1] += 20
        self.assertEqual(self.y(),0)
        self.price[332] = 0
        self.assertEqual(self.y(),0)
        self.price[332] = 9999
        self.assertEqual(self.y(),0)


if __name__=='__main__':
    unittest.main()
