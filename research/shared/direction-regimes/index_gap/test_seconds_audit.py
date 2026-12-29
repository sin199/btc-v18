"""Differential tests of prices, first arrival, path extremes and empty seconds."""
import unittest
import numpy as np

from .audit_seconds import barriers,prices
from .seconds import references,signs


class AuditSeconds(unittest.TestCase):
    def test_extrema_match_at_integer_price_boundaries(self):
        rng=np.random.default_rng(71007)
        bases=np.array([50_001,50_000,13_626_921,8_603_222,99_999,100_000])
        x=np.zeros((len(bases),2220,14),dtype=np.int64)
        x[:,:,0]=np.arange(2220)*1000+340
        x[:,:,1]=bases[:,None]+rng.integers(-3,4,size=x.shape[:2])
        x[:,:,2]=x[:,:,1]+rng.integers(0,12,size=x.shape[:2])
        x[:,:,3]=x[:,:,1]-rng.integers(0,12,size=x.shape[:2])
        x[:,:,7]=1
        x[:,400,2]+=bases//500
        x[:,501,3]-=bases//500
        x[:,1799,2]+=bases//499
        x[:,2000,3]-=bases//499
        x[1,180:190]=0
        x[2,209:245]=0
        x[3,1990:2000]=0
        x[4,1990,2:4]=[103000,97000]
        reduced=x[:,:,[0,1,2,3,7,13]]
        for offset in (0,1800):
            when,p=references(x,offset)
            for i,v in enumerate(reduced):
                a,b=prices(v,offset)
                np.testing.assert_array_equal(a,when[i])
                np.testing.assert_array_equal(b,p[i])
        entry=references(x,0)[1]
        actual=signs(x,bases,entry)
        for i,v in enumerate(reduced):
            expected=barriers(v,bases[i],entry[i])
            for a,b in zip(actual,expected,strict=True):
                np.testing.assert_array_equal(a[i],b)
