"""Offline fixtures. Synthetic clocks and prices live only inside TemporaryDirectory."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import prospect as s
import proof
import verify_prospect as audit
from comparisons import recent


class Example(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lock = s.frozen()
        cls.weights = s.models()
        cls.t = s.SLOTS[0]
        cls.bars = recent('okx').iloc[:289].copy()
        cls.bars.t += cls.t-int(cls.bars.t.iloc[-1])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.now = self.t+4100
        self.q = dict(trade_id=450,t=self.t+4000,price=50000.,received=self.now)
        self.blocks = [patch.object(s.observe,'now',lambda:self.now),
            patch.object(s.feeds,'load_bars',return_value=self.bars),
            patch.object(s.feeds,'_clock',return_value=self.t+4020),
            patch.object(s.market,'quote',return_value=self.q)]
        for m in self.blocks:
            m.start()
            self.addCleanup(m.stop)

    def call(self,bar=None):
        return s.issue(self.folder,self.t if bar is None else bar,self.lock,self.weights)

    def test_schedule(self):
        self.assertEqual(len(s.SLOTS),240)
        self.assertEqual(s.SLOTS[-1],1798615500000)
        self.assertIsNone(self.call(self.t-s.STEP))
        self.assertIsNone(self.call(self.t+s.STEP))
        self.now = self.t+90_000
        self.assertIsNone(self.call())
        self.now = self.t+10_000
        self.assertIsNone(self.call())
        self.assertFalse((self.folder/'issues').exists())

    def test_immutable(self):
        row = self.call()
        self.assertIsNone(self.call())
        self.assertEqual([row],list(s.originals(self.folder,self.weights)))
        with self.assertRaises(FileExistsError):
            s.observe.create(s.source_path(self.folder,self.t),{})
        for edit in (lambda r:r.update(issued=self.t+90_000), lambda r:r.update(price=1),
                     lambda r:r.update(symbol='other'), lambda r:r['bars'].pop(11),
                     lambda r:r['bars'][-2].__setitem__(0,self.t),lambda r:r.update(lock='x'),
                     lambda r:r['d5']['strong'].__setitem__(1,not r['d5']['strong'][1]),
                     lambda r:r['d1']['scores'][0].__setitem__(0,0.0)):
            changed = copy.deepcopy(row)
            edit(changed)
            with self.assertRaises((ValueError,AssertionError)):
                s.validate(changed,self.lock,self.now,self.weights)

    def test_timings_gaps_and_audit(self):
        row = self.call()
        prior = {'commit':'a'*40}
        with self.assertRaisesRegex(ValueError,'premature'):
            proof.manifest(self.folder,{self.t:row},1,prior)
        self.now = s.STOP
        paths = proof.manifest(self.folder,{self.t:row},1,prior)
        self.assertEqual(len(paths),2)
        claims = json.loads(paths[0].read_bytes())['forecasts']
        self.assertEqual([r['bar'] for r in claims],list(s.SLOTS[:5]))
        self.assertEqual(sum(bool(r.get('missing')) for r in claims),4)
        for h,price in zip(s.HORIZONS,[51000.,50000.,49000.]):
            due = s.ledger.due(row,h)
            tick = dict(previous_t=due-1,t=due+3,previous_price=50005.,price=price,
                        previous_trade_id=h*1000,trade_id=h*1000+1,
                        received=due+7000,cross_received=due+8000)
            with patch.object(s.market,'first',return_value=tick):
                self.assertEqual(s.ledger.settle(self.folder,row,h),tick)
            for mismatch in (dict(previous_t=due),dict(t=due+15001),
                             dict(trade_id=1),dict(cross_received=due+500)):
                changed = dict(tick,**mismatch)
                answer = json.loads(s.ledger.answer_path(self.folder,row,h).read_bytes())
                with self.assertRaises((ValueError,s.feeds.FeedError)):
                    s.ledger.verify_answer(self.folder,row,h,dict(answer,trade=changed))
        s.check(self.folder,True)
        table = audit.table(self.folder,self.now,[],{})
        self.assertEqual(len(table),720)
        results = audit.summary(table)
        self.assertEqual(results['45']['all']['d1'],0)
        self.assertEqual(results['45']['all']['d5'],0)
        self.assertEqual(results['45']['all']['flat'],1)
        self.assertEqual(results['60']['missed'],239)
        js = json.loads(subprocess.check_output(['node',str(s.HERE/'audit_live.mjs'),str(self.folder)]))
        self.assertEqual(js['issues'],1)
        self.assertEqual(js['answers'],3)
        for val in js['totals']:
            data = results[str(val['h'])]['all']
            for key in ('d1','d5','fixed','broken','flat','up','down','trend','fade'):
                self.assertEqual(val[key],data[key])
        self.assertEqual(js['totals'][2]['marked'],0)

    def test_no_fallback_on_denial(self):
        def stopped():
            raise s.feeds.FeedError('HTTP 403')
        with self.assertRaisesRegex(s.feeds.FeedError,'403'):
            s.network(stopped)
        with self.assertRaisesRegex(ValueError,'not D5 evidence tree'):
            proof.guard(self.folder)


if __name__=='__main__':
    unittest.main()
