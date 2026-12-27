import unittest
import numpy as np
import pandas as pd
from .paths import first_side, point
from .minutes import bins, endpoints
from .grades import blocks, merged_clock, money
from ..files import START,EDGES,MIN
from ..test_evidence import example


class Audit(unittest.TestCase):
    def test_clock_partition(self):
        x=np.asarray(EDGES[:-1])
        np.testing.assert_array_equal(blocks(x),x)
        np.testing.assert_array_equal(blocks(np.asarray(EDGES[1:])-1),x)

    def test_proposal_replay(self):
        self.assertEqual(merged_clock(),6874)

    def test_cut_points(self):
        self.assertEqual(bins(np.full(6,400),np.array([199,200,360,392,396,400])).tolist(),
                         ['00_50','50_90','90_98','98_99','99_100','99_100'])

    def test_missing_vs_flat(self):
        x=np.full(65,1234)
        x[33]=0
        t=np.array([START,START+MIN])
        a,b,y=endpoints(t,x,180)
        self.assertEqual(b.tolist(),[0,1234])
        self.assertEqual(y.tolist(),[0,0])

    def test_horizon(self):
        x=example()[0]
        self.assertEqual(first_side(x[180:1980],100000),(300,1))
        self.assertEqual(point(x,1980,0),(START+1980000,100300,0))
        self.assertEqual(point(x,1970,0),(0,0,0))
        self.assertEqual(point(x,1971,0),(START+1980000,100300,0))

    def test_currency_units(self):
        f=pd.DataFrame(dict(vote=[1,-1],entry=[100000]*2,end=[100300]*2,funding_usdt=[1,1]))
        a=money(f,False)
        np.testing.assert_allclose(a[4],[30-10-7*2.003,-30+10-7*2.003])
        np.testing.assert_allclose(a[5],[30-10-15*2.003,-30+10-15*2.003])
