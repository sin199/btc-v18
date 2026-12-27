"""Hand checks for ten-second availability, competing touches and independent wave coverage."""
import unittest
import numpy as np
import pandas as pd
from .evidence import quote,wave_clock,START
from .files import MIN
from spot.judgment import marks,wave_responses
from spot.prints.effects import side_terms


def example():
    x=np.zeros((1,2220,14),dtype=np.int64)
    def fill(i,px):
        ts=START+1000*i
        x[0,i]=[ts,px,px,px,px,1,1,2,1,ts,px+1,ts,px-1,0]
    fill(180,100000)
    fill(480,100200)
    fill(1980,100300)
    return x


def calc(x,funding=0.):
    return quote(np.array([START]),x,np.array([100000]),np.array([funding!=0.]),np.array([funding]),180)


class Pricing(unittest.TestCase):
    def test_funding_and_fees(self):
        q=calc(example(),1.)
        a=marks(np.array([1]),q)
        b=marks(np.array([-1]),q)
        self.assertAlmostEqual(a['gross_bp'][0],30)
        self.assertAlmostEqual(a['net_bp'][0],30-10-7*2.003)
        self.assertAlmostEqual(b['net_bp'][0],-30+10-7*2.003)
        self.assertAlmostEqual(a['stress_bp'][0],30-10-15*2.003)
        self.assertTrue(a['early'][0])

    def test_before_arrival_is_not_early(self):
        x=example()
        x[0,179]=x[0,480]
        q=calc(x)
        a=marks(np.ones(1),q)
        self.assertTrue(a['right'][0] and a['previous'][0])
        self.assertFalse(a['early'][0])

    def test_tie(self):
        x=example()
        x[0,480,3]=99800
        a=marks(np.ones(1),calc(x))
        self.assertTrue(a['tied'][0])
        self.assertFalse(a['early'][0])

    def test_window_is_half_open(self):
        x=example()
        x[0,190]=x[0,180]
        x[0,180]=0
        self.assertTrue(marks(np.ones(1),calc(x))['missing'][0])
        x[0,189]=x[0,190]
        x[0,189,0]=START+189999
        x[0,189,9]=x[0,189,11]=START+189999
        self.assertTrue(marks(np.ones(1),calc(x))['right'][0])

    def test_no_funding_no_net_claim(self):
        a=marks(np.ones(1),calc(example(),np.nan))
        self.assertTrue(a['right'][0] and not a['priced'][0])
        self.assertTrue(np.isnan(a['net_bp'][0]))

    def test_missing_ask_never_filled_from_other_side(self):
        x=example()
        x[0,180,9:11]=0
        q=calc(x)
        self.assertTrue(side_terms(q,np.ones(1))['missing'][0])
        self.assertTrue(side_terms(q,-np.ones(1))['priced'][0])

    def test_nominal_zero(self):
        x=example()
        x[0,1980,1]=100000
        out=marks(np.ones(1),calc(x))
        self.assertTrue(out['flat'][0] and not out['right'][0])

    def test_wave_deduplication(self):
        k=np.ones((95,7),int)*100000
        for t in [5,10,65]:
            k[t,1]+=250
            k[t+25,0]+=250
        f=wave_clock(k,START,START+len(k)*MIN)
        self.assertEqual(f.touch.tolist(),[START+5*MIN,START+65*MIN])

    def test_wave_endpoints(self):
        t=np.array([START])
        w=pd.DataFrame(dict(touch=START+MIN*np.array([7,8,33,34])))
        x=wave_responses(t,np.ones(1),np.ones(1,bool),180,w)
        self.assertEqual(x.tolist(),[0,1,1,0])
