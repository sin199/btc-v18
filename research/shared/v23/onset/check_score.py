"""Synthetic pairing and frozen-output invariants. Run with python3 -B check_score.py."""
import unittest
from score import pd, np, M, HERE, match, null, KEY, ledger, economics, SLOT


class Checks(unittest.TestCase):
    def test_consume(self):
        t = np.array([0,5,15,25,30])*M
        e = pd.DataFrame(dict(pivot=np.array([25,37,49])*M))
        np.testing.assert_equal(match(t,e),[0,-1,1,2,-1])
        np.testing.assert_equal(match(t[:1],e),[0])
        np.testing.assert_equal(match(np.array([-1,20])*M,e.iloc[:1]),[-1,0])

    def test_wrong_then_right(self):
        t = np.array([0,5,20,25,30])*M
        e = pd.DataFrame(dict(pivot=[25*M],cross=[35*M],side=[1]))
        s = np.array([-1,1,1,1,1])
        p = pd.DataFrame(dict(entry=[100]*5,end30=100,end60=100,fund30=0,fund60=0))
        r = ledger(t,s,s,5,e,p)
        self.assertEqual(r.state.tolist(),['wrong','other','follow','follow','other'])
        self.assertEqual(r.gross30.gt(0).sum(),0)
        np.testing.assert_allclose(r.net30,-14)
        for _,right,pairs in null(t,s,e,1,20):
            self.assertEqual((right[0],pairs[0]), (0,1))

    def test_settlement(self):
        a = np.array([SLOT-35*M,SLOT-5*M])
        c = pd.Series(100, index=np.arange(SLOT-30*M,SLOT+61*M,M))
        r = economics(c,pd.Series([.01],index=[SLOT]),a,5,'bn','recent')
        np.testing.assert_allclose(r.fund30,[1,0])

    def test_frozen(self):
        x = pd.read_csv(HERE/'results/alerts.csv.gz')
        self.assertTrue(x[KEY+['t']].duplicated().sum()==0)
        self.assertTrue((x.arrival==x.t+x.delay*M).all())
        k = x.state.isin(['wrong','hit'])
        self.assertTrue(x.loc[k,'lead'].between(5,25).all())
        self.assertFalse(x[k].duplicated(KEY+['pivot']).any())
        self.assertTrue(x.loc[x.state=='follow','lead'].le(0).all())
        self.assertTrue(x.loc[x.state=='hit','side'].eq(x.loc[x.state=='hit','wave']).all())
        a = pd.read_csv(HERE/'results/summary.csv')
        self.assertEqual(len(a),58)
        self.assertTrue((a.hits+a.wrong+a.miss == a.events).all())
        self.assertTrue((a.hits+a.wrong+a.follow+a.other == a.alerts).all())
        self.assertTrue((a.hits == a.up_hits+a.down_hits).all())
        self.assertTrue((a.hits+a.wrong == a.trend_hits+a.fade_hits+a.flat_trend).all())
        m = x[x.method.eq('O12')]
        self.assertTrue((m.groupby(KEY).t.diff().dropna()>=35*M).all())
        self.assertTrue((m[~m.gross30.isna()].shape[0]==len(m)))


if __name__ == '__main__':
    unittest.main()
