import unittest
from .select import Fill, MIN, DAY


class Pace(unittest.TestCase):
    def test_initial_period(self):
        f=Fill(True,1)
        self.assertEqual(f.consider(1,False),(0,'warmup',0))
        self.assertEqual(f.consider(2,True),(0,'send',0))
        self.assertEqual(f.consider(1+30*DAY,False),(1,'send',0))

    def test_trailing_boundaries(self):
        f=Fill(True,1)
        for k in range(20):
            f.consider(1+k*DAY,True)
        self.assertEqual(f.consider(1+30*DAY,False),(20,'sufficient',0))
        self.assertEqual(f.consider(2+30*DAY,False),(19,'send',0))

    def test_base_can_be_displaced(self):
        f=Fill(True,1)
        t=1+31*DAY
        self.assertEqual(f.consider(t,False),(0,'send',0))
        self.assertEqual(f.consider(t+15*MIN,True),(1,'cooldown',t))
        self.assertEqual(f.consider(t+60*MIN,True),(1,'send',0))

    def test_no_rewind(self):
        f=Fill(False,1)
        f.consider(1,False)
        with self.assertRaises(ValueError):
            f.consider(1,True)
