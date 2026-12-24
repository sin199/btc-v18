"""In-memory checks and temporary synthetic ledgers. No requests to an exchange."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import json
import d2
from d2 import d1, VENUE
import ledger as book
import live
import market
import observe
import numpy as np
import pandas as pd

T = book.START
PRICE = 1e4


def sample(count=289):
    x = np.arange(count)
    close = PRICE*np.exp((np.sin(x/5)+np.cos(x/11)+x/50)/1000)
    op = close*np.exp(np.sin(x)/10000)
    return pd.DataFrame(dict(t=T+(x-288)*d1.STEP,open=op,high=close+3,low=close-3,
                             close=close,volume=5+x%11, vwap=close-.9,
                             index_px=close+np.cos(x),mark_px=close+np.sin(x)))


def mock_meta():
    return dict(clock=T+3000, received={k:T+3200 for k in market.SOURCES})


def synthetic(q_t=T+3600):
    return dict(trade_id=50,t=q_t,received=T+4000,price=PRICE)


def pair(r,h):
    due = book.due(r,h)
    return dict(trade_id=1111,previous_trade_id=1110,previous_price=PRICE+1,price=PRICE+2,
                previous_t=due-1,t=due+50,received=due+16000,cross_received=due+16100)


class ModelTest(unittest.TestCase):
    def test_mirror(self):
        b = sample()
        mirror = b.copy()
        for k in ['open','close','vwap','mark_px','index_px','low','high']:
            other = dict(low='high',high='low').get(k,k)
            mirror[k] = PRICE**2 / b[other]
        x, xm = d2.inputs(b).iloc[-1], d2.inputs(mirror).iloc[-1]
        np.testing.assert_allclose(x,-xm,rtol=0,atol=.0000011)
        models = d1.load(VENUE), d2.load()
        f = d2.compare(b,*models)
        g = d2.compare(mirror,*models)
        np.testing.assert_allclose(f['d2']['scores'],1-np.array(g['d2']['scores']),atol=1e-7)
        self.assertEqual(f['d1'],d1.predict(models[0],b[d2.COLS]))

    def test_causal_horizon(self):
        b = sample(400)
        x = d2.inputs(b)
        np.testing.assert_array_equal(x.iloc[288],d2.inputs(b.iloc[:289]).iloc[-1])
        np.testing.assert_allclose(x.iloc[-1],d2.inputs(b.tail(289).reset_index(drop=True)).iloc[-1],
                                   atol=1e-6)
        for h,head in zip(d1.HORIZONS,d2.load()['heads']):
            self.assertEqual(head['last_label'],head['last_input']+h*60000)
            self.assertLessEqual(head['last_label'],d1.CUTOFF)
            self.assertLess(d1.CUTOFF,book.START)

    def test_contiguous(self):
        b = sample()
        for field,bad in [('mark_px',float('nan')),('index_px',0),('vwap',1),('t',1),('volume',0)]:
            copy = b.copy()
            copy.loc[160,field] = bad
            with self.assertRaises(ValueError):
                d2.inputs(copy)

    def test_confirmation(self):
        rows = [[str(T-(i+1)*300000),'2','3','1','2','1'] for i in range(289)]
        current = [str(T),'2','3','1','2','0']
        self.assertEqual(len(market.parse('index',[current]+rows,T)),289)
        for bad in (rows[:-1],rows+rows[:1],[rows[0][:-1]+['0']]+rows[1:]):
            with self.assertRaises(market.feeds.FeedError):
                market.parse('index',bad,T)


class BookTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.models = d1.load(VENUE), d2.load()
        self.lock = book.frozen()

    def issue(self, when=T+4100, q=None):
        with patch.object(observe,'now',return_value=when), \
             patch.object(market,'snapshot',return_value=(sample(),mock_meta())), \
             patch.object(market,'quote',return_value=q or synthetic()):
            return book.issue(self.root,self.models,self.lock)

    def test_issue_window(self):
        self.assertEqual(len(book.SLOTS),264)
        self.assertIsNone(self.issue(T-300000))
        self.assertIsNone(self.issue(T+90000))
        self.assertIsNone(self.issue(book.LAST+300000))
        with self.assertRaises(ValueError):
            self.issue(T+89999)
        with self.assertRaises(ValueError):
            self.issue(q=synthetic(T+4001))
        self.assertFalse((self.root/'issues').exists())

    def test_exclusive(self):
        r = self.issue()
        self.assertIsNone(self.issue())
        with patch.object(observe,'now',return_value=T+4100):
            self.assertEqual(list(book.originals(self.root,self.models)),[r])
        src = next((self.root/'issues').glob('*.json'))
        with self.assertRaises(FileExistsError):
            observe.create(src,{})
        with self.assertRaises(ValueError):
            book.validate(r,self.lock,T+4099)
        r['d2']['directions'][0] *= -1
        with self.assertRaises(ValueError):
            book.validate(r,self.lock,T+4100,self.models)

    def test_run_with_retry_and_restart(self):
        # Fast, deterministic clock and synchronous future. First slot unavailable.
        from concurrent.futures import Future
        from contextlib import nullcontext
        from unittest.mock import Mock
        clock = Mock()
        clock.ms = T-5000

        def advance(seconds):
            clock.ms += max(1,round(seconds*1000))

        def submit(fn,*args):
            result = Future()
            result.set_result(fn(*args))
            return result

        def snapshot(bar):
            if bar == T:
                raise market.feeds.FeedError('synthetic gap')
            b = sample()
            b.t += bar-T
            return b, dict(clock=bar+3000,received={k:bar+3200 for k in market.SOURCES})

        def quote():
            clock.ms += 1100
            return dict(synthetic(),t=clock.ms-500,received=clock.ms-100)

        queried = []

        def first(due):
            queried.append(due)
            if len(queried) == 1:
                return None
            return pair(dict(issued=due-30*60000),30)

        clock.sleep.side_effect = advance
        worker = Mock()
        worker.submit.side_effect = submit
        with patch.object(book,'SLOTS',range(T,T+2*d1.STEP,d1.STEP)), \
             patch.object(live,'time',clock), patch.object(live,'now',lambda: clock.ms), \
             patch.object(observe,'now',lambda: clock.ms), patch.object(live,'log'), \
             patch.object(live,'ThreadPoolExecutor',return_value=nullcontext(worker)), \
             patch.object(market,'snapshot',side_effect=snapshot), \
             patch.object(market,'quote',side_effect=quote), patch.object(market,'first',side_effect=first):
            live.collect(self.root)
            live.collect(self.root)
            self.assertEqual(len(list(book.originals(self.root,self.models))),1)
            self.assertEqual(len(list((self.root/'answers').glob('*.json'))),3)
            self.assertEqual(len(queried),4)
            self.assertEqual(queried[0],queried[1])
            self.assertEqual(queried[-1],T+d1.STEP+4100+60*60000)

    def test_maturity(self):
        r = self.issue()
        h = 60
        due = T+4100+h*60000
        self.assertEqual(book.due(r,h),due)
        with patch.object(market,'first') as lookup, patch.object(observe,'now',return_value=due-1):
            self.assertIsNone(book.settle(self.root,r,h))
            lookup.assert_not_called()
        q = pair(r,h)
        with patch.object(observe,'now',return_value=due+18000):
            with patch.object(market,'first',return_value=q):
                self.assertEqual(book.settle(self.root,r,h),q)
            with patch.object(market,'first') as lookup:
                self.assertEqual(book.settle(self.root,r,h),q)
                lookup.assert_not_called()
            path = book.answer_path(self.root,r,h)
            item = json.loads(path.read_text())
            for k,value in [('sha256','wrong'),('horizon',30),('due',due+1)]:
                with self.assertRaises(ValueError):
                    book.verify_answer(self.root,r,h,{**item,k:value})
            for k,value in [('trade_id',1113),('previous_t',due),('t',due+15001),
                            ('t',due-1),('price',float('nan')),('previous_price',0)]:
                bad = deepcopy(item)
                bad['trade'][k] = value
                with self.assertRaises(market.feeds.FeedError):
                    book.verify_answer(self.root,r,h,bad)
            market.valid_trade(dict(q,t=due),due,due+18000)
            market.valid_trade(dict(q,t=due+15000),due,due+18000)

    def test_quote_id_cross_check(self):
        r = self.issue()
        q = pair(r,30)
        data = [dict(instId=market.SWAP,tradeId=str(q[k+'trade_id']),ts=str(q[k+'t']),
                     px=str(q[k+'price']),sz='1') for k in ('','previous_')]
        with patch.object(market.feeds,'settlement',return_value={k:v for k,v in q.items()
                         if k not in ('cross_received','previous_price')}), \
             patch.object(market.feeds,'_now',return_value=q['cross_received']), \
             patch.object(market.feeds,'_fetch',return_value=(data,q['cross_received'])) as fetch:
            self.assertEqual(market.first(book.due(r,30)),q)
            self.assertEqual(fetch.call_args.kwargs['before'],1109)
            self.assertEqual(fetch.call_args.kwargs['after'],1112)
            data[0]['px'] = '10'
            with self.assertRaises(market.feeds.FeedError):
                market.first(book.due(r,30))


if __name__ == '__main__':
    unittest.main()
