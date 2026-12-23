import unittest
from lock_paths import np,pd,labels,grid,D


class Cases(unittest.TestCase):
    def test_states_and_mirror(self):
        m = np.full((160*5,4),1000000000,dtype=np.int32)
        idx = np.arange(6)*13+1
        for i,end in enumerate([998500000,998500000,999999999,1000000000,1003000000,1003000000]):
            begin = (idx[i]+1)*5
            m[begin+59,:] = end
            if i==0:
                m[begin,1] = 1002000000
            if i==5:
                m[begin+54,:] = end
        q = pd.DataFrame(dict(j=idx,u=1,level=1002000000))
        expected = [-3,-2,-1,0,1,2]
        np.testing.assert_array_equal(labels(q,m),expected)
        mirror = 2000000000-m[:,[0,2,1,3]]
        np.testing.assert_array_equal(labels(q.assign(u=-1,level=998000000),mirror),expected)

    def test_anchor_and_lookahead(self):
        n = 277*D
        b = pd.DataFrame(np.tile([99.,99.1,98.9,99.,2.],(n,1)),columns=['open','high','low','close','volume'])
        x = pd.DataFrame(dict(ready=np.ones(n)))
        anchor = 275*D+144
        b.loc[anchor-100,'high'] = 100.
        b.loc[anchor-1,['open','high','low','close']] = [99.,99.4,99.,99.3]
        b.loc[anchor,['open','high','low','close']] = [99.3,99.9,99.2,99.85]
        a = grid('bn',2024,b,x,12)
        self.assertEqual(a.j.tolist(),[anchor])
        b.loc[anchor+1:,'high'] = 125.
        pd.testing.assert_frame_equal(a,grid('bn',2024,b,x,12))
        b.loc[anchor,'high'] = 100.
        self.assertTrue(grid('bn',2024,b,x,12).empty)


if __name__=='__main__':
    unittest.main()
