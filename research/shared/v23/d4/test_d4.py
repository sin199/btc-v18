"""Synthetic data only. No network calls or persistent issues."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import study as s
from study import ledger, market, observe, np, model
from test_paired import sample, pair

T = s.START


def fixture():
    b = sample()
    b.t += T-b.t.iat[-1]
    b.volume = 10.
    bars = [list(z) for z in b.itertuples(index=False,name=None)]
    taker = [[str(row[0]-300000),'450','550'] for row in bars[-25:-1]]
    source = dict(clock=T+3000,received={k:T+3400 for k in (*market.SOURCES,'taker')})
    return b,source,bars,taker


class Signals(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.models = s.models()
        self.lock = s.frozen()

    def issue(self,price=10000.,age=300,end=T+4600):
        q = dict(price=price,trade_id=200,t=end-age,received=end-1)
        with patch.object(s,'features_snapshot',return_value=fixture()), \
             patch.object(market,'quote',return_value=q), \
             patch.object(observe,'now',side_effect=[T+3500,T+4000,end]):
            return s.issue(self.folder,T,self.lock,self.models)

    def test_forward_observer_is_the_locked_module(self):
        # The supervised entry observer must not shadow the D1 clock and ledger.
        expected=s.HERE.parent/'forward'/'observe.py'
        self.assertEqual(Path(observe.__file__).resolve(),expected.resolve())
        self.assertIs(observe,ledger.observe)

    def test_time(self):
        self.assertEqual((len(s.SLOTS),T,s.SLOTS[-1]),(4032,1798201800000,1799411100000))
        for when in (T-1,T+90000):
            with patch.object(observe,'now',return_value=when), patch.object(s,'features_snapshot') as call:
                self.assertIsNone(s.issue(self.folder,T,self.lock,self.models))
                call.assert_not_called()
        for args in (dict(age=5001,end=T+8000),dict(price=0),dict(end=T+90000),dict(age=-1)):
            with self.assertRaises(ValueError):
                self.issue(**args)
        self.assertFalse(s.source_path(self.folder,T).exists())

    def test_lag(self):
        b,_,bars,rows = fixture()
        newest = [str(T-300000),'1','1']
        self.assertEqual(s.select_flow([newest]+rows[::-1],T),rows)
        self.assertEqual(s.parse_flow(rows,bars,T),[5.5]*24)
        for bad in (rows[:-1],rows[::-1],rows+[rows[0]],rows[1:]+[newest]):
            with self.assertRaises(ValueError):
                s.parse_flow(bad,bars,T)
        for n in ('NaN','-1','449.99','450.01','x','Infinity','450.0004'):
            bad = deepcopy(rows)
            bad[-1][1]=n
            with self.assertRaises(ValueError):
                s.parse_flow(bad,bars,T)
        # The latest closed bar's unpublished taker counts cannot affect a score.
        buy = b.volume*.55
        first,_ = model.design(b,buy)
        buy.iloc[-1] = 0
        second,_ = model.design(b,buy)
        self.assertTrue(first.equals(second))
        buy.iloc[-2] = 0
        third,_ = model.design(b,buy)
        self.assertNotEqual(second.flow1.iat[-1],third.flow1.iat[-1])

    def test_causal(self):
        b = sample(324)
        buy = b.volume*.32
        full,ref = model.design(b,buy)
        for i in (288,296,312):
            a = b.iloc[i-288:i+1].reset_index(drop=True)
            q = model.predict(a,buy.iloc[i-24:i].to_list(),self.models[3])
            self.assertEqual(q['reference'],ref.iat[i])
            for j,h in enumerate(self.models[3]['heads']):
                z = model.raw_score(full.to_numpy()[i:i+1],h)[2][0]
                self.assertAlmostEqual(z,q['continuation_logits'][j],places=10)
                self.assertEqual(abs(z)>=h['threshold'],q['strong'][j])

    def test_targets(self):
        import fit_d4 as train
        n = 400
        seq = np.arange(5*n)
        ok = np.ones(5*n,dtype=bool)
        mask = np.ones(n,dtype=bool)
        ok[1451] = mask[290] = False
        for h in s.H:
            i,a,b,y = train.targets(h,-np.ones(n),seq,ok,mask,n)
            self.assertEqual(i[0],288)
            self.assertTrue(np.array_equal(a,(i+1)*5+1))
            self.assertTrue((b==a+h).all() and b[-1]<5*n and (y==0).all())
            self.assertNotIn(289,i)
            self.assertNotIn(290,i)
            self.assertEqual(len(train.targets(h,-np.ones(n),seq*0,ok,mask,n)[0]),0)

    def test_no_reissue_or_rewrite(self):
        r = self.issue()
        self.assertIsNone(self.issue())
        with self.assertRaises(FileExistsError):
            observe.create(s.source_path(self.folder,T),{})
        self.assertEqual(s.validate(r,self.lock,T+5000,self.models),r)
        for k in s.MODELS:
            bad = deepcopy(r)
            bad[k]['directions'][0] *= -1
            with self.assertRaises(ValueError):
                s.validate(bad,self.lock,T+5000,self.models)
        bad = deepcopy(r)
        bad['d4']['strong'][1] = not bad['d4']['strong'][1]
        with self.assertRaises(ValueError):
            s.validate(bad,self.lock,T+5000)

    def test_expiry(self):
        r = self.issue()
        with patch.object(observe,'now',return_value=T+1800000), patch.object(market,'first') as req:
            self.assertIsNone(ledger.settle(self.folder,r,30))
            req.assert_not_called()
        with patch.object(observe,'now',return_value=s.END):
            for h in s.H:
                for change in [dict(previous_t=ledger.due(r,h)),dict(previous_trade_id=1109),
                               dict(t=ledger.due(r,h)+15001)]:
                    with patch.object(market,'first',return_value={**pair(r,h),**change}):
                        with self.assertRaises(s.feeds.FeedError):
                            ledger.settle(self.folder,r,h)
                with patch.object(market,'first',return_value=pair(r,h)) as fetch:
                    ledger.settle(self.folder,r,h)
                    ledger.settle(self.folder,r,h)
                    fetch.assert_called_once_with(T+4600+h*60000)
            self.assertEqual(list(s.originals(self.folder,self.models)),[r])
            path = ledger.answer_path(self.folder,r,60)
            a = json.loads(path.read_text())
            a['trade']['previous_t'] = a['due']
            path.write_text(json.dumps(a))
            with self.assertRaises(s.feeds.FeedError):
                ledger.settle(self.folder,r,60)


if __name__ == '__main__':
    unittest.main()
