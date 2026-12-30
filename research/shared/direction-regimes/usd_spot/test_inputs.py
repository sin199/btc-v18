"""Boundary cases are synthetic. No historical performance enters these tests."""
from unittest import TestCase
import json
import numpy as np

from . import feed, minute
from .forecast import ORIGIN, last_active, quotes, stamps


class Bars(TestCase):
    def test_only_real_trades(self):
        t = feed.LOW
        row = dict(timestamp=str(t), open="1", high="1.01", low="0.997", close="1", volume="0")
        page = ("USDT", t, t+600)

        def capture(xs, pair="USDT/USD"):
            return feed.parse(page, json.dumps({"data": dict(pair=pair, ohlc=xs)}).encode())
        a = capture([row])
        self.assertEqual(a.tolist(), [[10**8, 0], [0, 0]])
        for other in (dict(timestamp=t+1), dict(timestamp=t+600), dict(volume="-1"),
                      dict(close="1.1"), dict(close="1.000000001")):
            with self.assertRaises(ValueError):
                capture([dict(row, **other)])
        with self.assertRaises(ValueError):
            capture([row, row])
        with self.assertRaises(ValueError):
            capture([row], "BTC/USD")

    def test_pages(self):
        for asset in feed.PAIRS:
            time = feed.LOW
            for tag, a, b in feed.pages():
                if tag == asset:
                    self.assertEqual(a, time)
                    self.assertTrue(feed.url(tag, a, b).endswith(f"end={b-1}"))
                    time = b
            self.assertEqual(time, feed.END)
        self.assertEqual(len(list(minute.chunks())), 2118)

    def test_clock(self):
        u = np.ones((80, 2, 2), dtype=np.int64)
        idx = np.arange(100, 106)+ORIGIN
        h, i, j, fx = stamps(u, last_active(u), idx, 0)
        self.assertEqual((h[:, 0]-ORIGIN).tolist(), [95, 100, 100, 100, 100, 100])
        self.assertEqual(i[:, 0].tolist(), [18, 19, 19, 19, 19, 19])
        self.assertTrue(fx.all())
        self.assertTrue(np.array_equal(i, j))
        s = stamps(u, last_active(u), idx, 5)
        self.assertTrue(np.array_equal(h-5, s[0]))

    def test_asof_and_price_units(self):
        # USD 102 / 1.02 = 100 USDT, both Binance prices are 100.
        u = np.ones((80, 2, 2), dtype=np.int64)
        u[:, :, 0] = [102*10**8, 102000000]
        p = np.zeros((ORIGIN+500, 7), dtype=np.int64)
        p[:, 3:5] = [10000, 1]
        s = p.copy()
        d = np.array([ORIGIN+201])

        def select():
            return quotes(p, s, u, last_active(u), d, 0)
        ok, v, _ = select()
        self.assertTrue(ok[0])
        self.assertAlmostEqual(v["USD"][0, 0], 0)
        self.assertAlmostEqual(v["Raw"][0, 0], -v["FX"][0, 0])
        self.assertGreater(v["Raw"][0, 0], 0)
        u[40:, :, 0] *= 100
        s[ORIGIN+200:, 3] *= 100
        self.assertTrue(np.array_equal(v["USD"], select()[1]["USD"]))
        u[34:40, 1, 1] = 0
        self.assertTrue(select()[0][0])
        self.assertEqual(select()[2]["fx_age"][0, 0], 30)
        u[33, 1, 1] = 0
        self.assertFalse(select()[0][0])
        u[:, 1, 1] = 1
        u[39, 0, 1] = 0
        self.assertFalse(select()[0][0])
        u[39, 0, 1] = 1
        s[ORIGIN+139, 4] = 0
        self.assertFalse(select()[0][0])
        self.assertEqual(minute.resolve({0: 97, 3600: 123}, 2100, 35), (97, 34))
        self.assertEqual(minute.resolve({0: 97, 3600: 123}, 2160, 35), (0, -1))
