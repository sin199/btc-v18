"""Hand-constructed prices for first passage, timing and causality."""
import unittest
from leg import np,pd,DAY,MIN,first,design,samples
from lock_leg import route


class Tests(unittest.TestCase):
    def test_order(self):
        j = np.arange(7)*12
        m = np.full((450,4),10000,dtype=np.int64)
        start = 5*(j+1)+2
        m[start[0],1] = 10020
        m[start[0]+1,2] = 9980
        m[start[1],2] = 9980
        m[start[1]+1,1] = 10020
        m[start[2]+4,1:3] = [10020,9980]
        m[start[3]+30,1] = 10021
        m[start[4]+29,2] = 9980
        m[start[5]-1,1] = 10025
        m[start[6],1:3] = [10019,9981]
        _,s,p,up,dn = first(m,j,2,20)
        np.testing.assert_array_equal(s,[1,-1,2,0,-1,0,0])
        np.testing.assert_array_equal(p,[0,0,4,30,29,30,30])
        self.assertEqual(first(m,j,1,20)[1][5],1)
        np.testing.assert_array_equal([up[1],dn[0]],[1,1])

    def test_clock(self):
        ts = np.array([DAY-25*MIN,DAY,DAY+10*MIN,DAY+35*MIN,DAY+50*MIN,3*DAY])
        accepted,_ = route(ts,np.array([1,1,-1,-1,1,0]),np.ones(6),{1:1.,-1:1.})
        self.assertEqual(accepted,[0,3])

    def test_causality(self):
        n = 79240
        b = pd.DataFrame(dict(t=np.arange(1,n+1)*5*MIN,volume=np.ones(n)))
        m = np.full((n*5,4),450000000,dtype=np.int64)
        v = np.ones(n-12,dtype=bool)
        t = 79202
        rows = np.array([t])
        x = design(b,m,rows)
        v[t-11:]=False
        b.loc[t+1:,'volume']=0
        m[5*(t+1):]=0
        self.assertIn(t,samples(b,v))
        np.testing.assert_array_equal(design(b,m,rows),x)
        self.assertNotIn(t+1,samples(b,v))


if __name__=='__main__':
    unittest.main()
