import unittest
from lock import archive, features, np, pd, cooldown, M, target, HERE


class Cases(unittest.TestCase):
    def test_prefix(self):
        b = archive('bn',1200)
        a,x = features(b)
        c,z = features(b.iloc[:900])
        pd.testing.assert_frame_equal(a.iloc[:900],c)
        np.testing.assert_array_equal(x[:,:900],z)

    def test_train_labels(self):
        b = pd.DataFrame(dict(high=[100.2]*38,low=99.8,close=100))
        b.loc[3,'high'] = 101
        meta = pd.DataFrame(dict(hi=[100.6],lo=[99.4]))
        def ok():
            return target(b,meta,np.array([0]),1)[0]
        self.assertTrue(ok())
        b.loc[3,'low'] = 99.5
        self.assertFalse(ok())
        b.loc[3,'low'] = 99.8
        for j in (1,2):
            b.loc[j,'high'] = 100.7
            self.assertFalse(ok())
            b.loc[j,'high'] = 100.2
        b.loc[3,'high'] = 100.1
        b.loc[26,'high'] = 101
        self.assertFalse(ok())

    def test_clock(self):
        t = np.arange(27)*15*M
        np.testing.assert_equal(np.flatnonzero(cooldown(t,np.ones(len(t),bool))),[0,13,26])
        a = pd.read_csv(HERE/'locked.csv.gz')
        for key in ('B13','Box'):
            s = a[a[key]!=0]
            self.assertTrue((s.box==1).all())
            self.assertTrue((s.groupby('venue').t.diff().dropna()>=195*M).all())
        self.assertTrue((a.B13.abs()==a.Fade.abs()).all())
        self.assertTrue((a.Fade==-a.Follow).all())


if __name__ == '__main__':
    unittest.main()
