"""Synthetic data only. No live worktree, clock, network or ledger required."""
import json
from math import log
import unittest

import signals

T = 37 * 3_600_000
F = 300_000
BOOK = {"depth": 0., "mid": 10_000}


def candles(previous=0, recent=0, gaps=0):
    rows = {}
    o = 10_000
    for i in range(288):
        step = previous * (-1)**i if i < 276 else (20 * (-1)**i if recent == "range" else recent)
        c = o + step
        stamp = T + (i - 288) * F
        if i >= gaps:
            rows[stamp] = list(map(str, (stamp, o, max(o, c), min(o, c), c,
                                         100 + i, 1 + i % 13, 15_000, 1)))
        o = c
    return rows


class TestSignals(unittest.TestCase):
    def test_v2209_parity_and_regimes(self):
        # Reference p and v from V22-09 live.features + live.predict on candles().
        cases = [
            ((0, 0), .5423160054258431, 1., "RANGE_EXPAND"),
            ((0, 20, 14), .4291037774057496, 34.974241870987775, "TREND_EXPAND"),
            ((50, -20), .4792574272437412, 91.82844731165491, "TREND_CONTRACT"),
            ((50, "range"), .47344525001342086, 91.64731880018203, "RANGE_CONTRACT"),
        ]
        for args, pa, v, regime in cases:
            with self.subTest(case=args):
                bars = dict(reversed(list(candles(*args).items())))
                r = signals.predict(T, bars, BOOK, BOOK)
                self.assertAlmostEqual(r["pa"], pa, places=14)
                self.assertAlmostEqual(r["v"], v, places=11)
                self.assertEqual(r["pa"], r["pb"])
                self.assertEqual(r["regime"], regime)
                self.assertEqual(r["signal"], -1 if pa < .45 else 0)
                json.dumps(r, allow_nan=False)

    def test_only_depth_changes_logit(self):
        early = dict(BOOK, depth=-.5, oi=5_000)
        late = dict(BOOK, depth=.5, mid=10_010, flow=-.4, index=10_000, oi=5_005)
        r = signals.predict(T, candles(0, -20), early, late)
        self.assertEqual(r["delta"], 1.)
        self.assertEqual((r["a"], r["b"], r["alarm"], r["signal"]), (-1, 1, True, 0))
        self.assertAlmostEqual(log(r["pb"] / (1-r["pb"])) - log(r["pa"] / (1-r["pa"])), .1)
        self.assertEqual(r["flow"], -.4)
        for name in ("mid_return", "basis", "oi_return"):
            self.assertAlmostEqual(r[name], 10.)
        missing = signals.predict(T, candles(0, -20), dict(BOOK, depth=-.5),
                                  dict(BOOK, depth=.5, flow=None, index=None, oi=None))
        for name in ("pa", "pb", "a", "b", "alarm", "signal", "regime", "v", "delta"):
            self.assertEqual(missing[name], r[name])
        for name in ("flow", "basis", "oi_return"):
            self.assertIsNone(missing[name])

    def test_alarm_and_confidence_both_required(self):
        flat = signals.predict(T, candles(), BOOK, dict(BOOK, depth=.9))
        self.assertGreater(flat["pb"], .55)
        self.assertEqual((flat["alarm"], flat["signal"]), (False, 0))
        bars = candles(0, -20)
        for stamp, row in bars.items():
            row[6] = "10" if stamp >= T - 12*F else "1"
        buy = signals.predict(T, bars, BOOK, BOOK)
        self.assertEqual((buy["alarm"], buy["signal"]), (True, 1))
        sell = signals.predict(T, candles(0, -20), dict(BOOK, depth=.99), dict(BOOK, depth=-.99))
        self.assertEqual((sell["alarm"], sell["signal"]), (True, -1))

    def test_bad_windows_and_books(self):
        incomplete, future, unconfirmed, malformed = (candles() for _ in range(4))
        del incomplete[T - 12*F]
        future[T] = [str(T)] + future[T-F][1:]
        unconfirmed[T-F][-1] = "0"
        malformed[T-F][1] = "nan"
        for bars in (incomplete, future, unconfirmed, malformed, candles(gaps=15)):
            with self.assertRaises(ValueError):
                signals.predict(T, bars, BOOK, BOOK)
        for invalid in (None, float("nan"), -1.01, 1.01):
            with self.assertRaises(ValueError):
                signals.predict(T, candles(), BOOK, dict(BOOK, depth=invalid))


if __name__ == "__main__":
    unittest.main()
