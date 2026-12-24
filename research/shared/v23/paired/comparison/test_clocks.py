import unittest
from clocks import Tape,compare


class ClockTest(unittest.TestCase):
    def test_merged_book(self):
        tape = Tape()
        q = dict(previous_trade_id=3,trade_id=4,previous_t=500,t=512,previous_price=97,price=98)
        tape.pair(q,502,True)
        tape.pair(q,512,True)
        tape.add(5,512,99)
        self.assertEqual(tape.verify()['distinct_end_trades'],1)
        with self.assertRaises(ValueError):
            tape.add(4,512,109)
        tape.add(6,508,100)
        with self.assertRaises(ValueError):
            tape.verify()

    def test_later_quote_reverses_label(self):
        a = dict(sha='x',time=5,quote=dict(trade_id=2,price=90),sides=[[-1]*3,[1]*3])
        b = dict(src='x',parent=5,time=8,quote=dict(trade_id=3,price=110),sides=[*a['sides'],[-1]*3])
        end = {(123,60):dict(price=100,trade_id=9)}
        rows,s = compare(({123:a},end,{}),({123:b},end,{}))
        self.assertEqual(len(rows),1)
        self.assertEqual(s['60']['clock'],-1)
        self.assertEqual(s['60']['direction'],1)
        self.assertEqual(s['30']['verified_both'],0)
        b['src']='other'
        with self.assertRaises(ValueError):
            compare(({123:a},end,{}),({123:b},end,{}))
