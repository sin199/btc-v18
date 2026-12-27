import unittest
import numpy as np
from .train import inputs,outcomes,estimate,roster,DAY,MIN,START,training


def flat(n=90):
    return np.tile(np.array([100000,100000,100000,100000,50,25]),(n,1))


class TestInputs(unittest.TestCase):
    def test_cut_at_first_close(self):
        a=flat()
        a[19]=[100000,100100,99950,100100,500,375]
        i=np.array([19])
        x,ok=inputs(a[:20],i)
        self.assertTrue(ok[0])
        np.testing.assert_allclose(x[0],[0,0,10,.5,0,1,2.5])
        a[20:,:]=0
        v,usable=inputs(a,i)
        self.assertTrue(usable[0])
        np.testing.assert_array_equal(v,x)

    def test_quiet_boundary(self):
        a=flat()
        i=np.array([24])
        a[13,1]=100201
        a[14,1]=100200
        self.assertTrue(inputs(a,i)[1][0])
        a[14,1]+=1
        self.assertFalse(inputs(a,i)[1][0])
        a[14,1]-=1
        a[24,4:]=0
        self.assertFalse(inputs(a,i)[1][0])

    def test_first_is_not_endpoint(self):
        a=flat()
        i=np.array([5])
        a[8,1]=100200
        a[9,2]=99800
        a[38,0]=99000
        self.assertEqual(tuple(int(x[0]) for x in outcomes(a,i,3)),(-1,1,0))
        a[8,2]=99800
        self.assertEqual(tuple(int(x[0]) for x in outcomes(a,i,3)),(-1,0,1))

    def test_end_excluded(self):
        a=flat()
        i=np.array([1])
        a[37,:4]=100500
        self.assertEqual(tuple(int(x[0]) for x in outcomes(a,i,6)),(1,0,0))
        a[36,2]=99800
        self.assertEqual(tuple(int(x[0]) for x in outcomes(a,i,6)),(1,-1,0))

    def test_label_isolation(self):
        a=flat(153*1440)
        b=START+153*DAY
        tr,info=training(a,b,'H')
        self.assertEqual(info['excluded'],0)
        self.assertLessEqual(tr.t.max()+37*MIN,b-DAY)
        a[(tr.t.min()-START)//MIN+24,4:]=0
        revised,info=training(a,b,'H')
        self.assertEqual(info['excluded'],1)
        # The same zero-volume minute is inside the next clock's preceding 15 minutes.
        self.assertEqual(set(tr.t)-set(revised.t),{tr.t.min(),tr.t.min()+30*MIN})

    def test_lag_permutation(self):
        x=np.array([[-1,1],[1,-1],[0,1],[1,0]],dtype=float)
        y=np.array([[0,1],[0,0],[1,0],[1,1]])
        np.testing.assert_allclose(estimate(x,y),estimate(x,y[:,::-1]),atol=1e-8)

    def test_real_roster_without_market_outcomes(self):
        r=roster()
        self.assertEqual(len(r),2302)
        self.assertEqual(list(r.columns),['t','O','panel'])
