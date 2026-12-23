"""Synthetic boundary checks without evaluation prices."""
import unittest
from reach_data import pd,np,features,outcomes,KEYS,LOCAL


class Tests(unittest.TestCase):
    def test_priority_and_mirror(self):
        for sign in (1,-1):
            x = pd.DataFrame(dict(j=[0,12,24,36],level=[10010]*4,u=[1]*4))
            m = np.full((245,4),10000,dtype=np.int64)
            m[6,1]=10010
            m[5+60+59,3]=9985
            m[5+120+54,3]=10011
            m[5+120+59,3]=10015
            m[5+180+2,1]=10010
            m[:,1]=m.max(axis=1)
            m[:,2]=m.min(axis=1)
            if sign<0:
                m = 20000-m[:,[0,2,1,3]]
                x['u'],x['level']=-1,9990
            code,side,rev = outcomes(x,m,2)
            np.testing.assert_array_equal(code,[0,1,2,3])
            np.testing.assert_array_equal(side,[0,-1,1,0])
            np.testing.assert_array_equal(rev,[False,True,False,False])
            self.assertEqual(outcomes(x,m,1)[0][0],3)

    def test_lag(self):
        q = pd.DataFrame([{c:1 for c in KEYS+LOCAL}])
        q['j'],q['t'],q['level']=300,300,10100
        b = pd.DataFrame(dict(t=np.arange(400),high=1.01,low=.99,close=1.))
        qty = np.tile([5.,3.],(400,1))
        a = features(q,b,qty)
        self.assertEqual(a.fraction.iat[0],1)
        self.assertAlmostEqual(a.flow.iat[0],.2)
        b.loc[301:,'close']=4
        qty[300:,:]=np.nan
        pd.testing.assert_frame_equal(a,features(q,b,qty))
        qty[299,:]=np.nan
        self.assertFalse(features(q,b,qty).ready.iat[0])


if __name__=='__main__':
    unittest.main()
