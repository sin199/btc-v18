"""Small deterministic adversarial cases around alignment and missing data."""
from unittest import TestCase
import numpy as np
import pandas as pd

from near.inputs import BEGIN, START, LIMIT, MIN, DAY, unpack, windows, average, candidate, labels


def one(day='2026-02-02',second=1):
    return pd.DataFrame([(f'{day} 00:00:{second:02}',i,q,q*v)
                         for i,q,v in [(-1.,10,90),(-.2,3,99),(.2,2,101),(1.,8,110)]],
                        columns=['timestamp','percentage','depth','notional'])


class TestInputs(TestCase):
    def test_levels(self):
        meta,t,x = unpack(one().iloc[::-1],'2026-02-02')
        self.assertEqual(meta['complete'],1)
        np.testing.assert_allclose(x[0],[1/9,1/5,100,100])
        self.assertEqual(t[0],BEGIN+DAY+1000)

    def test_two_partial_snapshots(self):
        f=pd.concat([one()[:2],one(second=2)[2:]])
        self.assertEqual(unpack(f,'2026-02-02')[0]['complete'],0)

    def test_duplicate_and_missing(self):
        f=one()
        for g in (pd.concat([f,f.head(1)]),f.iloc[1:],f.iloc[:0]):
            self.assertEqual(unpack(g,'2026-02-02')[0]['complete'],0)

    def test_tangled_book_and_bad_number(self):
        for i,name,v,reason in [(2,'notional',190,'ordering'),(1,'depth',11,'nesting'),
                                (3,'notional',float('nan'),'numeric'),(0,'depth',0,'numeric')]:
            f=one()
            f.loc[i,name]=v
            self.assertEqual(unpack(f,'2026-02-02')[0][reason],1)

    def test_date_guard(self):
        with self.assertRaises(ValueError):
            unpack(one(),'2026-02-03')

    def test_half_open_average(self):
        times=np.array([0,1,2,3])
        x=np.arange(8,dtype=float).reshape(-1,2)
        lo=np.array([-2,0,1,3,4])
        n,last,v=average(times,x,lo,lo+2)
        np.testing.assert_array_equal(n,[0,2,2,1,0])
        np.testing.assert_array_equal(last,[-1,1,2,3,-1])
        np.testing.assert_array_equal(v[1:4],[[1,2],[3,4],[6,7]])
        self.assertTrue(np.isnan(v[[0,4]]).all())

    def test_window_at_midnight(self):
        for delta,ok in [(14999,False),(15000,True),(59999,True),(60000,False)]:
            stamps=BEGIN+np.array([-120000,-1000,delta])
            got=windows(stamps,np.ones((3,4)),np.array([BEGIN]))
            self.assertEqual(got['n_prior'][0],2)
            self.assertEqual(got['ok'][0],ok)

    def test_label_gap(self):
        with self.assertRaises(ValueError):
            labels(pd.DataFrame({'t':[LIMIT-37*MIN+1]}),None)

    def test_excluded_future_and_previous_day(self):
        tt=np.array([BEGIN])
        k=np.tile([10000,10010,9990,10000,10,6,2],((BEGIN-START)//MIN+3,1))
        times=BEGIN+np.array([-120000,-1000,15000,60000])
        x=np.tile([.1,.2,100.,100.1],(4,1))
        t=np.r_[times-DAY,times]
        xx=np.vstack([x,x])
        a=candidate(tt,k,t,xx)
        self.assertEqual(a.valid[0],0)  # 20 cents on a 99.90 low exceeds 20 bp.
        k[:,1]=10009
        a=candidate(tt,k,t,xx)
        self.assertEqual(a.valid[0],1)
        self.assertAlmostEqual(a['tilt'][0],10.)
        self.assertAlmostEqual(a['loc'][0],0.)
        k[-2:,0:6]=50000
        xx[3,:]=xx[-1,:]=777.
        pd.testing.assert_frame_equal(a,candidate(tt,k,t,xx))
        self.assertEqual(candidate(tt,k,t[4:],xx[4:]).valid[0],0)
