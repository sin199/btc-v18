"""Boundary checks for the separate OKX audit. Synthetic examples never enter a snapshot."""
import unittest
from unittest.mock import patch
import review as r


def trade(i, t, symbol=r.NAME):
    return dict(instId=symbol, ts=str(t), tradeId=str(i), px='45.2', sz='1')


class Boundaries(unittest.TestCase):
    def test_trade_on_deadline_and_same_ms(self):
        proof = r.pair([trade(43,1000),trade(41,999),trade(42,1000)],1000)
        self.assertEqual(proof[1][0],42)

    def test_inclusive_cutoff(self):
        self.assertEqual(r.pair([trade(3,999),trade(4,16000)],1000)[1][1],16000)
        with self.assertRaises(ValueError):
            r.pair([trade(3,999),trade(4,16001)],1000)

    def test_wrong_market_gap_and_missing_predecessor(self):
        with self.assertRaises(ValueError):
            r.pair([trade(3,999),trade(4,1000,'BTC-USDT')],1000)
        with self.assertRaises(ValueError):
            r.pair([trade(3,999),trade(5,1001)],1000)
        self.assertIsNone(r.pair([trade(3,1000),trade(4,1001)],1000))

    def test_premature(self):
        with patch.object(r,'now',return_value=16000),patch.object(r,'page') as spy:
            with self.assertRaises(ValueError):
                r.capture(1000)
            spy.assert_not_called()

    def test_busy_or_quiet_window(self):
        for pages in ([[trade(4,999), trade(5,1003)]],
                      [[trade(4,999)], [trade(5,3000),trade(4,999)]]):
            with patch.object(r,'page',side_effect=pages),patch.object(r.feeds,'settlement',return_value={}):
                proof=r.capture(1000)
                self.assertEqual(len(proof['pages']),len(pages))
                self.assertEqual(len(proof['adjacent']),2)

    def test_inconsistent_price(self):
        row={'issued':1000,'price':45.2,'directions':[1,1,1]}
        due=1801000
        proof={'pages':[r.endpoint(2,due+15001)], 'retrieved':due+21000,
               'adjacent':[trade(4,due-1),trade(5,due)],
               'reference':dict(previous_trade_id=4,previous_t=due-1,trade_id=5,t=due,
                                price=45.2,received=due+20000)}
        flat=r.validate(row,0,proof,due+18000)
        self.assertEqual([flat[k] for k in ['correct','always_up','always_down']],[0,0,0])
        proof['reference']['price']=46
        with self.assertRaises(ValueError):
            r.validate(row,0,proof,due+18000)


if __name__=='__main__':
    unittest.main()
