from evaluate import simulate, pd, HERE
import unittest


def test_bar(k=2, sign=1, delay=5, first=None, high=101, low=99.9):
    path = [(100,100.1,99.9,100)]*37
    if first:
        path[1] = first
    path[k]=(100,high,low,100)
    return simulate(path,100,sign,99.6,100.4,delay)


class Checks(unittest.TestCase):
    def test_lead(self):
        self.assertEqual(test_bar()['strict'],1)
        self.assertEqual(test_bar(k=1)['strict'],0)
        self.assertEqual(test_bar(k=24)['strict'],1)
        self.assertEqual(test_bar(k=24,delay=2)['strict'],0)
        self.assertEqual(test_bar(k=25)['strict'],0)
        self.assertEqual(test_bar(k=2,sign=-1,high=100.1,low=99)['strict'],1)
        r = test_bar(first=(100,100,99.55,100))
        self.assertEqual((r['state'],r['strict']),('target',0))

    def test_same_candle(self):
        r = test_bar(low=99)
        self.assertEqual((r['first'],r['state'],r['strict']),(2,'stop',0))
        r = test_bar(first=(99,100,98,99))
        self.assertEqual((r['exit'],r['strict']),(99,0))
        r = test_bar(k=0,delay=2,low=99)
        self.assertEqual((r['exit'],r['strict']),(99.5,0))

    def test_counts(self):
        r = pd.read_csv(HERE/'results/ledger.csv.gz')
        self.assertTrue((r.net.isna()==r.state.eq('expired')).all())
        self.assertTrue((r[r.strict.eq(1)].state=='target').all())
        self.assertTrue(r[r.strict.eq(1)].lead.ge(5).all())
        a = r[r.method!='Box']
        self.assertTrue(a.groupby(['period','venue','t','delay']).size().eq(3).all())
        self.assertTrue(a.groupby(['period','venue','t','delay']).entry.nunique().le(1).all())


if __name__=='__main__':
    unittest.main()
