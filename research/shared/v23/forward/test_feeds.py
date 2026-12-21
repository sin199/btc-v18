"""Offline fixtures, no credentials, network, model weights or production ledger."""
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import feeds

END = 1_797_831_600_000
NOW = END+1_000
DUE = NOW-3_600_000


def okx(t, i, px="100.1"):
    return dict(instId="BTC-USDT-SWAP", ts=str(t), tradeId=str(i), px=px, sz="1")


def bn(t, i, px="100.1"):
    return dict(time=t, id=i, price=px, qty="1")


def candles(venue):
    rows = []
    for j in range(290):
        t = END-j*feeds.STEP
        base = [t,"100","102","99","101"]
        if venue == "bn":
            rows.append(base+["2",t+feeds.STEP-1,"201"])
        else:
            rows.append(base+["200","2","201","1" if j else "0"])
    return rows if venue == "okx" else rows[::-1]


class FeedTests(unittest.TestCase):
    def setUp(self):
        p=patch.object(feeds, "_now", return_value=NOW)
        p.start()
        self.addCleanup(p.stop)

    def test_http_restricted(self):
        with patch.object(feeds, "urlopen", side_effect=HTTPError("",451,"restricted",{},None)) as call:
            with self.assertRaisesRegex(feeds.FeedError,"HTTP 451"):
                feeds.quote("bn")
            call.assert_called_once()

    def test_closed_only(self):
        for k in ("bn","okx"):
            clock = {"serverTime":NOW} if k=="bn" else [{"ts":str(NOW)}]
            with patch.object(feeds,"_fetch",side_effect=[(clock,NOW),(candles(k),NOW)]):
                b=feeds.load_bars(k)
                self.assertEqual(len(b),289)
                self.assertEqual(b.t.iat[-1],END)
                self.assertTrue(b.t.diff().iloc[1:].eq(feeds.STEP).all())
                self.assertTrue(b.volume.eq(2).all())

    @patch.object(feeds,"_clock",return_value=NOW)
    def test_bad_bars(self,clock):
        page=candles("okx")
        for bad in [page[:-1],page+[page[1]],page[:4]+[page[4][:8]+["0"]]+page[5:],
                    page[:4]+[page[4][:7]+["301","1"]]+page[5:]]:
            with patch.object(feeds,"_fetch",return_value=(bad,NOW)):
                with self.assertRaises(feeds.FeedError):
                    feeds.load_bars("okx")
        with patch.object(feeds,"_fetch",return_value=(page,END+feeds.STEP)):
            with self.assertRaises(feeds.FeedError):
                feeds.load_bars("okx")

    def test_quote(self):
        for k,item in [("okx",okx),("bn",bn)]:
            with patch.object(feeds,"_fetch",return_value=([item(NOW-1,2)],NOW)):
                self.assertEqual(feeds.quote(k),dict(t=NOW-1,price=100.1,received=NOW))
            for row in [item(NOW+1,2),item(NOW-5001,2),item(NOW,2,"nan"),
                        dict(item(NOW,2),symbol="ETHUSDT",instId="BTC-USDT")]:
                with patch.object(feeds,"_fetch",return_value=([row],NOW)):
                    with self.assertRaises(feeds.FeedError):
                        feeds.quote(k)

    def test_okx_anchor_and_first_trade(self):
        prior=okx(DUE-1,100)
        for inc in [0,15_000,15_001]:
            page=[okx(DUE+inc,101,"99.1"),prior]
            with patch.object(feeds,"_fetch",side_effect=[([prior],NOW),(page,NOW)]) as call:
                r=feeds.settlement("okx",DUE)
                self.assertEqual(call.call_args_list[0].kwargs["after"],DUE)
                self.assertEqual(call.call_args_list[1].kwargs["after"],102)
                if inc>15_000:
                    self.assertIsNone(r)
                else:
                    self.assertEqual((r["t"],r["price"],r["trade_id"]),(DUE+inc,99.1,101))
        for page in [[],[okx(DUE,101)],[okx(DUE,102),prior],
                     [okx(DUE,101),okx(DUE-1,100,"98")]]:
            with patch.object(feeds,"_fetch",side_effect=[([prior],NOW),(page,NOW)]):
                self.assertIsNone(feeds.settlement("okx",DUE))

    def test_bn_exact_adjacency_required(self):
        prior=bn(DUE-1,80)
        first=bn(DUE,81,"99")
        second=bn(DUE,82)
        with patch.object(feeds,"_fetch",return_value=([prior,second,first],NOW)):
            self.assertEqual(feeds.settlement("bn",DUE)["price"],99.)
        for page in [[second,first],[prior,second],[prior,first,first]]:
            with patch.object(feeds,"_fetch",return_value=(page,NOW)):
                self.assertIsNone(feeds.settlement("bn",DUE))
        with patch.object(feeds,"_fetch") as call:
            self.assertIsNone(feeds.settlement("bn",NOW+1))
            call.assert_not_called()


if __name__=="__main__":
    unittest.main()
