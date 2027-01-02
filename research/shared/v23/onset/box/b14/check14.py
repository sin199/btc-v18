"""Historical invariants and a regression against the unchanged B13 ledger."""
import unittest
from score14 import pd, np, HERE, BOX, KEY, paired


class Results(unittest.TestCase):
    def setUp(self):
        self.a = pd.read_csv(HERE/'results/ledger.csv.gz')

    def test_original(self):
        b = pd.read_csv(BOX/'results/ledger.csv.gz')
        keys = KEY+['t','method']
        methods = ['Follow','B13']
        c = b[b.method.isin(methods)].set_index(keys).sort_index()
        d = self.a[self.a.method.isin(methods)].set_index(keys).sort_index()
        pd.testing.assert_frame_equal(c,d[c.columns],check_dtype=False,atol=1e-8,rtol=0)

    def test_count(self):
        z=self.a[self.a.method!='Scout']
        self.assertTrue(z.groupby(KEY+['t']).size().eq(4).all())
        self.assertTrue(z.groupby(KEY+['t']).entry.nunique().le(1).all())
        self.assertTrue(z.active.eq(1).all())
        self.assertTrue(z.net.isna().eq(z.state.eq('expired')).all())
        self.assertFalse(self.a.duplicated(KEY+['method','t']).any())
        self.assertTrue(self.a.loc[self.a.strict==1,'lead'].ge(5).all())

    def test_paired(self):
        stats=pd.read_csv(HERE/'results/changes.csv')
        for tags,g in self.a.groupby(KEY):
            p,v,d=tags
            for row in stats[(stats.period==p)&(stats.venue==v)&(stats.delay==d)].itertuples():
                a,b=g[g.method=='Flow'],g[g.method==row.baseline]
                self.assertEqual(a.correct30.sum()-b.correct30.sum(),row.corrected-row.damaged)
                self.assertEqual(a.strict.sum()-b.strict.sum(),row.gain-row.lost)
                self.assertAlmostEqual(a.net.mean()-b.net.mean(),row.net_diff,7)


if __name__=='__main__':
    unittest.main()
