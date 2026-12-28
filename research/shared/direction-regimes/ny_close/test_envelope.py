"""Necessary conditions, tested on every second around both barriers and on walks."""
import unittest
import numpy as np

from .envelope import possible
from .design import LAGS


def ohlc(prices):
    a = prices.reshape(len(prices),37,60)
    actual = a[:,:,0]
    v = np.ones_like(actual)*60
    return np.stack([actual,a.max(axis=2),a.min(axis=2),a[:,:,-1],v,v//2,v],axis=2)


def compare(paths,ticks,signs,delay):
    late = delay+1800
    prior = np.full(len(signs),10000)
    out = possible(paths,prior,signs,delay)
    x = ticks[:,delay]
    u = (ticks[:,delay:late]-x[:,None])*signs[:,None]
    end = (ticks[:,late]-x)*signs>0
    first = (np.abs(u)*500>=x[:,None]).argmax(axis=1)
    touched = u[np.arange(len(x)),first]*500>=x
    before = (np.abs(ticks[:,:delay]-10000)<20).all(axis=1)
    early = before & touched & (first>=300)
    if ((end & (out["end"]==0))|(touched & (out["touch"]==0))).any():
        raise AssertionError("realizable gain excluded")
    if delay in (180,360):
        if (early & (out["advance"]==0)).any() or not np.array_equal(out["end"],end):
            raise AssertionError("aligned timestamp")
    return out


class Envelope(unittest.TestCase):
    def test_every_second(self):
        for delta in (-20,20):
            for k in LAGS:
                for a in range(0,1800,200):
                    time = np.arange(a,a+200)
                    prices = np.full((len(time),2220),10000)
                    prices[np.arange(len(time)),time+k] += delta
                    parts = ohlc(prices)
                    compare(parts,prices,np.full(len(time),int(np.sign(delta))),k)

    def test_paths(self):
        rng = np.random.default_rng(21451)
        for scale in (1,2,5,50):
            x = 10000+rng.integers(-scale,scale+1,(96,2220)).cumsum(axis=1)
            paths = ohlc(x)
            for d in (1,-1):
                for k in LAGS:
                    compare(paths,x,np.full(len(x),d),k)

    def test_unknown_and_minute_order(self):
        bars = ohlc(np.full((2,2220),10000))
        bars[0,9,2] = 9980
        bars[0,10,1] = 10020
        bars[1,9,2],bars[1,9,1] = 9980,10020
        result = possible(bars,[10000,10000],[1,1],180)
        self.assertEqual(result["touch"].tolist(),[0,1])
        self.assertEqual(result["advance"].tolist(),[0,1])
        bars[:,8,4] = 0
        bad = possible(bars,[10000,10000],[1,1],180)
        self.assertTrue(all((z==1).all() for z in bad.values()))

    def test_partial_opening_minute(self):
        a = np.full((1,2220),10000)
        a[0,64],a[0,97] = 9960,10020
        z = compare(ohlc(a),a,np.array([1]),90)
        self.assertEqual(z["touch"][0],1)
        self.assertEqual(z["advance"][0],-1)


if __name__=="__main__":
    unittest.main()
