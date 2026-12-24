import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from copy import deepcopy

import capture as c
from capture import market, ledger, observe, SLOTS
from test_paired import sample, pair
import result

T = SLOTS[0]


class Capture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.models = c.follow.models()
        self.lock = c.frozen()

    def issue(self,price=10000.,age=300,end=T+4600):
        b = sample()
        b.t += T-b.t.iat[-1]
        q = dict(price=price,trade_id=200,t=end-age,received=end-1)
        meta = dict(clock=T+3000,received={k:T+3400 for k in market.SOURCES})
        with patch.object(market,'snapshot',return_value=(b,meta)), \
             patch.object(market,'quote',return_value=q), \
             patch.object(observe,'now',side_effect=[T+3500,T+4000,end]):
            return c.issue(self.folder,T,self.lock,self.models)

    def test_slots(self):
        self.assertEqual((len(SLOTS),T,SLOTS[-1]),(48,1798161000000,1798175100000))
        self.assertGreater(T,ledger.LAST+90000+3600000+15000)
        for when in (T-1,T+90000):
            with patch.object(observe,'now',return_value=when), patch.object(market,'snapshot') as req:
                self.assertIsNone(c.issue(self.folder,T,self.lock,self.models))
                req.assert_not_called()
        for change in (dict(age=5001,end=T+8000),dict(price=0),dict(end=T+90000),dict(age=-1)):
            with self.assertRaises(ValueError):
                self.issue(**change)

    def test_shared_clock(self):
        r = self.issue()
        self.assertIsNone(self.issue())
        for k in c.MODELS:
            bad = deepcopy(r)
            bad[k]['directions'][0] *= -1
            with self.assertRaises(ValueError):
                c.validate(bad,self.lock,T+5000,self.models)
        with patch.object(observe,'now',return_value=c.END):
            for h in c.H:
                with patch.object(market,'first',return_value=pair(r,h)) as fetch:
                    ledger.settle(self.folder,r,h)
                    ledger.settle(self.folder,r,h)
                    fetch.assert_called_once_with(T+4600+h*60000)
            data = result.collect(self.folder,replay=True)
            summary = result.report(data,True)
            for h in c.H:
                x = summary[str(h)]
                self.assertEqual((x['issued'],x['missed'],x['verified']),(1,47,1))
                self.assertEqual(x['strict']['verified'],0)
            self.assertFalse(summary['60']['improvement'])
            # Complete synthetic trial with 47 explicit gaps and one pre-expiry publication.
            pins = [dict(bar=t,status='missed') for t in SLOTS]
            pins[0].update(status='issued',issued=r['issued'],sha256=c.d1.digest(c.source_path(self.folder,T)),
                           committed=T+6000,confirmed=T+7300,http_date=T+7000)
            result.csv_save(self.folder/'publication.csv',pins)
            with patch('builtins.print'):
                result.run(self.folder,self.folder/'publication.csv',self.folder/'results',False)
            ref = json.loads((self.folder/'results/summary.json').read_text())
            self.assertEqual(ref['60']['strict']['verified'],1)
            self.assertEqual(len((self.folder/'results/paired.csv').read_text().splitlines()),145)
            path = ledger.answer_path(self.folder,r,60)
            a = json.loads(path.read_text())
            a['trade']['previous_t'] = a['due']
            path.write_text(json.dumps(a))
            with self.assertRaises(c.feeds.FeedError):
                result.collect(self.folder)

    def test_two_halves_and_strict(self):
        rows = []
        for i,t in enumerate(SLOTS):
            for h in c.H:
                actual = 1 if i%2 else -1
                rows.append(dict(slot=i+1,bar=t,horizon=h,issued=t+4000,due=t+4000+h*60000,
                                 trend=1,state='verified',before_30=True,actual=actual,
                                 d1=1,d2=1,d3=actual,hit_d1=int(actual==1),hit_d2=int(actual==1),hit_d3=1))
        self.assertTrue(result.report(rows,True)['60']['improvement'])
        for r in rows:
            r['before_30'] = False
        self.assertFalse(result.report(rows,True)['60']['improvement'])
        for r in rows:
            r['before_30'] = True
            if r['slot']>24:
                r.update(d3=r['d2'],hit_d3=r['hit_d2'])
        self.assertFalse(result.report(rows,True)['60']['improvement'])
