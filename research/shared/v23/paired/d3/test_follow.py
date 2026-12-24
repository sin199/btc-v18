"""Synthetic data only. No exchange queries, paper publication or writes outside a tempdir."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import follow
from follow import candidate, ledger, market, np, observe
from test_paired import sample, pair

T = follow.SLOTS[0]


class ProjectionTest(unittest.TestCase):
    def test_scale(self):
        s = candidate.sustained
        self.assertEqual(s(2, 1), 1)
        self.assertEqual(s(-2, -3), -2)
        self.assertEqual(s(-2, 2), 0)
        self.assertEqual(s(0, -3), 0)

    def test_mirror_and_windows(self):
        _, m, params = follow.models()
        b = sample()
        mirror = b.copy()
        for k in ('open','close','low','high','vwap','mark_px','index_px'):
            mirror[k] = 1e8/b[dict(high='low',low='high').get(k,k)]
        r = candidate.predict(b,m,[1]*3,params)
        rev = candidate.predict(mirror,m,[-1]*3,params)
        for k in ('directions','hours','logits','base','removed','added'):
            np.testing.assert_allclose(r[k],-np.array(rev[k]),rtol=0,atol=2e-6)
        steps = np.diff(1e4*np.log(b.close.to_numpy()))
        for v, a in zip(r['hours'], (steps[-12:], steps[-24:-12])):
            self.assertAlmostEqual(v, a.sum()/np.sqrt(max(12,sum(a*a))), places=5)


class FollowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name)/'parents'
        self.folder = Path(tmp.name)/'child'
        self.lock = follow.frozen()
        self.fitted = follow.models()

    def parent(self):
        b = sample()
        b.t += T - b.t.iat[-1]
        meta = dict(clock=T+3000, received={k:T+3200 for k in market.SOURCES})
        q = dict(trade_id=100,t=T+3900,price=10000.,received=T+3999)
        with patch.object(market,'snapshot',return_value=(b,meta)), \
             patch.object(market,'quote',return_value=q), patch.object(observe,'now',return_value=T+4000):
            return ledger.issue(self.source,self.fitted[:2],ledger.frozen())

    def issue(self, requested=T+4100, at=T+4400, **changes):
        q = dict(trade_id=101,t=T+4200,price=10001.,received=T+4399)
        q.update(changes)
        with patch.object(observe,'now',side_effect=[requested,requested,at]), \
             patch.object(market,'quote',return_value=q):
            return follow.issue(self.source,self.folder,T,self.fitted,self.lock)

    def test_boundaries(self):
        self.assertEqual(len(follow.SLOTS),214)
        self.assertEqual(T,1798093200000)
        self.assertEqual(follow.SLOTS[-1],1798157100000)
        self.assertIsNone(self.issue())  # no published parent
        self.parent()
        self.assertIsNone(self.issue(requested=T+90000))
        with self.assertRaises(ValueError):
            self.issue(at=T+90000)
        with self.assertRaises(ValueError):
            self.issue(at=T+9300)
        with self.assertRaises(ValueError):
            self.issue(trade_id=99)
        with self.assertRaises(ValueError):
            self.issue(trade_id=100)
        r = self.issue(trade_id=100,t=T+3900,price=10000.)
        self.assertEqual(r['price'],10000.)

    def test_immutable_and_separate_clock(self):
        src = self.parent()
        r = self.issue()
        self.assertIsNone(self.issue())
        self.assertNotEqual(r['price'],src['price'])
        self.assertEqual(r['source_issued'],src['issued'])
        self.assertEqual(ledger.due(r,30),T+4400+1800000)
        self.assertEqual(ledger.due(src,30),T+4000+1800000)
        with patch.object(observe,'now',return_value=T+7200000):
            self.assertEqual(list(follow.originals(self.source,self.folder,self.fitted)),[r])
            with patch.object(market,'first',return_value=pair(r,30)) as get:
                ledger.settle(self.folder,r,30)
                ledger.settle(self.folder,r,30)
                get.assert_called_once_with(T+4400+1800000)
        bad = deepcopy(r)
        bad['d3']['directions'][1] *= -1
        with self.assertRaises(ValueError):
            follow.validate(bad,self.lock,T+5000,self.source,self.fitted)
        bad = deepcopy(r)
        bad['d2']['directions'][2] *= -1
        with self.assertRaises(ValueError):
            follow.validate(bad,self.lock,T+5000,self.source)
        follow.path(self.source,T).write_text(follow.path(self.source,T).read_text()+'\n')
        with self.assertRaises(ValueError):
            follow.validate(r,self.lock,T+5000,self.source)


if __name__ == '__main__':
    unittest.main()
