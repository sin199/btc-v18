import unittest
from select_oi import np,pd,clock,append_metrics,train_labels,STEP


class Cases(unittest.TestCase):
    def test_clock(self):
        n,j = 79240,79200
        for side in (-1,1):
            b = pd.DataFrame(dict(t=np.arange(1,n+1)*STEP,high=100.1,low=99.9,close=100.,volume=1.))
            ext = 'high' if side==-1 else 'low'
            b.loc[[j,j+5,j+6],ext] = [100-side*x for x in [.2,.3,.4]]
            m = np.full((5*n,4),1000000,dtype=np.int64)
            m[5*j+2,1 if side<0 else 2] -= side*2000
            v = np.ones(n-12,dtype=bool)
            q = clock(b,m,v)
            self.assertEqual(q.j.tolist(),[j,j+6])
            self.assertEqual(q.side.tolist(),[side,side])
            self.assertEqual(q.minute.iat[0],3)
            # The first unavailable future candle must not remove the time j.
            v[j-11:] = False
            self.assertEqual(clock(b,m,v).j.tolist(),[j])
            b.loc[j,['low','high']] = [99.7,100.3]
            self.assertTrue(clock(b,m,v).empty)

    def test_metrics(self):
        t = pd.DataFrame(dict(t=[20*STEP]))
        data = pd.DataFrame(dict(oi=np.arange(1,30),ratio=1.),index=STEP*np.arange(29))
        a = append_metrics(t.copy(),data)
        data.loc[20*STEP:,'oi']=1
        pd.testing.assert_frame_equal(a,append_metrics(t.copy(),data))
        self.assertAlmostEqual(a.oi_r15.item(),np.log(20/17))
        self.assertFalse(append_metrics(t.copy(),data.drop(10*STEP)).ready.item())

    def test_horizon(self):
        m = np.full((60,4),10000,dtype='int64')
        a = pd.DataFrame(dict(j=[0],side=[-1]))
        m[7:22,3] -= 1
        q = train_labels(a,m)
        self.assertTrue(q.hit.item())
        self.assertFalse(q.sustained.item())
        m[36,3] -= 1
        self.assertTrue(train_labels(a,m).sustained.item())
        m[21,3] += 1
        self.assertFalse(train_labels(a,m).hit.item())


if __name__=='__main__':
    unittest.main()
