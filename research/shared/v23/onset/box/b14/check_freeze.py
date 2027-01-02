import unittest
from freeze14 import pressure, np, pd, old, labels, HERE, M


class Check(unittest.TestCase):
    def test_before_now(self):
        b = old.archive('bn',720)
        v = b.volume.to_numpy()*.61
        x,_ = pressure(b,v)
        v[600:] = 0
        y,_ = pressure(b,v)
        np.testing.assert_equal(x[:,:601],y[:,:601])
        self.assertFalse(np.array_equal(x[:,601],y[:,601]))
        v[600] = np.nan
        z,_ = pressure(b,v)
        self.assertFalse(np.isfinite(z[:,601:625]).all(axis=(0,2)).any())
        self.assertTrue(np.isfinite(z[:,625]).all())

    def test_double_and_expired(self):
        b = pd.DataFrame(dict(high=[100.2]*38,low=99.8,close=100))
        m = pd.DataFrame(dict(hi=[100.6],lo=[99.4]))
        b.loc[3,'high'] = 101
        win,active,loss = labels(b,m,np.array([0]))
        np.testing.assert_equal(win,[1,0])
        np.testing.assert_equal(loss,[0,1])
        b.loc[3,'low'] = 99
        win,_,loss = labels(b,m,np.array([0]))
        np.testing.assert_equal(loss,[1,1])
        self.assertFalse(win.any())
        b.loc[1,'low'] = 98
        self.assertFalse(labels(b,m,np.array([0]))[1].any())

    def test_clocks(self):
        g = pd.read_csv(HERE/'locked.csv.gz')
        for key in ('Flow','Price','Follow'):
            np.testing.assert_equal(g[key].abs().values,g.B13.abs().values)
        for name in ('Flow','Scout'):
            a = g[g[name]!=0]
            self.assertTrue(a.box.eq(1).all())
            self.assertTrue(a.groupby('venue').t.diff().dropna().ge(195*M).all())
        print(g[g.period!='context'].groupby(['period','venue'])[['B13','Scout']].agg(lambda x:x.ne(0).sum()))


if __name__=='__main__':
    unittest.main()
