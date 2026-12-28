"""Exercise first-print latency and the distinction between first progress and final direction."""
import unittest
import numpy as np
from onset_clock.audit_market import breach,seen
from .delivery import observe,measure,OFF


def stable(n):
    a = np.full((n,2220,5),100000,dtype=np.int64)
    a[:,:,0] = 1735603200000+np.arange(2220)*1000+999
    a[:,:,4] = 1
    return a


class Receipt(unittest.TestCase):
    def test_last_millisecond_and_timeout(self):
        a = stable(2)
        a[0,180:189] = 0
        a[1,180:190] = 0
        data = observe(a,np.full(2,100000))
        self.assertEqual(data[0,0,1],1735603200000+189999)
        self.assertEqual(data[1,0,1],0)
        self.assertNotEqual(data[1,1,1],0)
        r = measure(data,np.array([1,1]))
        self.assertTrue(r["missing"][1,0])
        self.assertFalse(r["first"][1,0])
        self.assertFalse(r["right"][1,0])

    def test_before_means_strictly_before(self):
        a = stable(1)
        a[0,180,3] = 99800
        q = observe(a,np.array([100000]))
        self.assertEqual(list(q[0,0,4:]),[-1,0,-1])
        self.assertEqual(list(q[0,1,4:]),[180,-1,0])

    def test_first_is_not_terminal(self):
        a = stable(5)
        a[:,480,2] = 100200
        a[1,480,3] = 99800
        a[2,479,3] = 99800
        a[3,479,2] = 100202
        a[4,179,2] = 100200
        a[:,1980,1] = 100030
        q = observe(a,np.full(5,100000))
        r = measure(q,np.array([1,1,-1,1,1]))
        self.assertEqual(list(r["first"][:,0]),[1,0,1,1,1])
        self.assertEqual(list(r["tie"][:,0]),[0,1,0,0,0])
        self.assertEqual(list(r["right"][:,0]),[1,1,0,1,1])
        self.assertEqual(list(r["early"][:,0]),[1,0,0,0,0])
        self.assertEqual(list(r["positive"][:,0]),[0]*5)

    def test_end_excluded_and_noninteger_barrier(self):
        a = stable(2)
        a[:,360,1:4] += 1
        a[0,2159,2] = 100201
        a[1,2159,2] = 100202
        a[:,2160,2] = 100500
        q = observe(a,np.array([100000,100000]))
        self.assertEqual(list(q[:,180,5]),[-1,1799])

    def test_vector_slab_and_scalar_reference(self):
        z = stable(2)
        rng = np.random.default_rng(1001)
        prices = 100000+np.cumsum(rng.integers(-20,21,(2,2220)),axis=1)
        z[:,:,1:4] = prices[:,:,None]
        z[rng.random((2,2220))<.15] = 0
        got = observe(z,np.full(2,100000))
        for i in range(2):
            a = np.zeros((2220,14),np.int64)
            a[:,[0,1,2,3,7]] = z[i]
            for j,d in enumerate(OFF):
                x,t,_ = seen(a,d,0)
                y,u,_ = seen(a,d+1800,0)
                pre = breach(a[:d],100000)[0]
                expected = [x,t,y,u,pre,*breach(a[d:d+1800],x)]
                self.assertEqual(list(got[i,j]),expected)


if __name__=="__main__":
    unittest.main()
