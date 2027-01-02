"""Boundary cases using synthetic ticks only."""
import unittest

from blind import simulate, Tape, Bar, STEP, MIN, SLOT, D


def make():
    return Tape({j*STEP:Bar(10000,10020,9980,10000) for j in range(1,38)},
                {j*MIN:10000 for j in range(1,186)},{})


def result(x,d=5,s=1):
    return simulate(x,0,d,s,9960,10040)


class Examples(unittest.TestCase):
    def test_no_move(self):
        r,c=result(make())
        self.assertEqual(r,dict(state="timeout",strict=0,correct30=0))
        self.assertEqual((c["net"],c["stress"]),(D(-14),D(-30)))

    def test_range(self):
        for k in (2,3,24,25,26):
            x=make()
            x.bars[k*STEP]=Bar(10000,10100,9980,10000)
            for d in (2,5):
                r,c=result(x,d)
                self.assertEqual(r["state"],"target")
                self.assertEqual(r["strict"],int(3<=k<=24+int(d==5)))
        x=make()
        x.bars[STEP]=Bar(10000,10040,9960,10000)
        x.bars[3*STEP]=Bar(10000,10040,9900,10000)
        self.assertEqual(result(x,2,-1)[0]["strict"],1)
        x.bars[3*STEP]=Bar(10000,10041,9900,10000)
        self.assertEqual(result(x,5,-1)[0]["strict"],0)

    def test_expiry(self):
        x=make()
        x.bars[STEP]=Bar(10000,10100,9900,10000)
        self.assertEqual(result(x)[0]["state"],"expired")
        self.assertEqual(result(x,2)[0]["state"],"stop")
        x.closes[MIN]=10041
        self.assertEqual(result(x,2)[0]["state"],"expired")

    def test_gaps(self):
        x=make()
        x.bars[3*STEP]=Bar(9940,10100,9900,10000)
        r,c=result(x)
        self.assertEqual((r["state"],c["exit"]),("stop",D("99.40")))

    def test_funding(self):
        for offset,expected in ((5,0),(185,1),(190,0)):
            t=SLOT-offset*MIN
            x=make()
            z=Tape({k+t:v for k,v in x.bars.items()},{k+t:v for k,v in x.closes.items()},
                   {SLOT:D(".01")})
            _,c=simulate(z,t,5,1,9960,10040)
            self.assertEqual(c["charge"],expected)


if __name__=="__main__":
    unittest.main()
