"""Synthetic OKX wire records only. No I/O, market feeds or fitted weights."""
from hashlib import sha256
import json
import unittest

import parsing as p


T = 1_800_000_000_000
EARLY, LATE = T - 240_000, T - 75_000


def response(kind, data, at=EARLY, code="0"):
    body = json.dumps(dict(code=code, data=data))
    return dict(url=p.url(T, kind), start_ns=at * p.NS, end_ns=(at + 5) * p.NS,
                status=200, exit=0, body=body, sha256=sha256(body.encode()).hexdigest())


def book(at=EARLY, quantity="3"):
    return dict(ts=str(at), bids=[[str(100 - i), quantity, "0", "1"] for i in range(20)],
                asks=[[str(102 + i), "1", "0", "1"] for i in range(20)])


def trades():
    return [dict(instId=p.SWAP, tradeId=str(i), ts=str(EARLY - i * 1000),
                 side="buy" if i < 25 else "sell", px="102", sz="2" if i < 25 else "1")
            for i in range(100)]


def candles(close=False):
    start, n = (T + p.F, 6) if close else (T - p.DAY, 288)
    return [[str(start + p.F * i), "100", "103", "97", "101", "2", "3", "4", "1"]
            for i in range(n)]


class TestParsing(unittest.TestCase):
    def test_replay_first_book_and_optional_diagnostics(self):
        first, later = response("book", [book()]), response("book", [book(EARLY + 5, "1")], EARLY + 5)
        aux = [response("flow", trades()),
               response("oi", [dict(instId=p.SWAP, oi="42.5", ts=str(EARLY))]),
               response("index", [dict(instId=p.INDEX, idxPx="99", ts=str(EARLY))])]
        self.assertIsNone(p.snapshot(T, "early", aux))
        found = p.snapshot(T, "early", iter([first, later] + aux))
        self.assertEqual(found, dict(depth=0.5, mid=101, flow=-0.2, oi=42.5, index=99))
        self.assertIsNone(p.snapshot(T, "late", [first]))
        self.assertEqual(p.snapshot(T, "late", [response("book", [book(LATE)], LATE)]),
                         dict(depth=0.5, mid=101, flow=None, oi=None, index=None))

    def test_bad_aux_does_not_change_eligible_book(self):
        duplicate = trades()
        duplicate[1]["tradeId"] = duplicate[0]["tradeId"]
        req = response("book", [book()])
        aux = [response("flow", trades()[:-1]), response("flow", duplicate),
               response("flow", [r | {"ts": str(EARLY - 1)} for r in trades()]),
               response("oi", [dict(instId=p.INDEX, oi="40", ts=str(EARLY))]),
               response("index", [dict(instId=p.INDEX, idxPx="nan", ts=str(EARLY))])]
        self.assertEqual(p.snapshot(T, "early", [req, *aux]), p.snapshot(T, "early", [req]))

    def test_clock_edges(self):
        for phase, low in (("early", EARLY), ("late", LATE)):
            high = low + 60_000
            for stamp, received, ok in [
                (low, low * p.NS, True),
                (low, (low + 10_000) * p.NS, True),
                (low, (low + 10_000) * p.NS + 1, False),
                (low + 1_000, low * p.NS, True),
                (low + 1_000, low * p.NS - 1, False),
                (low + 1_001, low * p.NS, False),
                (low - 1, low * p.NS, False),
                (high - 1, high * p.NS - 1, True),
                (high, high * p.NS - 1, False),
                (high - 1, high * p.NS, False),
            ]:
                req = response("book", [book(stamp)], low) | {"end_ns": received}
                self.assertEqual(p.snapshot(T, phase, [req]) is not None, ok, (phase, stamp, received))
            req = response("book", [book(low)], low)
            self.assertIsNone(p.snapshot(T, phase, [req | {"start_ns": low * p.NS - 1}]))

    def test_reject_bad_book_then_recover(self):
        malformed = [book() | {"asks": book()["asks"][:-1]},
                     book() | {"bids": book()["bids"][::-1]},
                     book() | {"ts": None}, book() | {"instId": "ETH-USDT-SWAP"}]
        for side, index, col, value in [("bids", 0, 0, "102"), ("asks", 0, 0, "99"),
                                         ("asks", 1, 0, "102"), ("bids", 0, 1, "0"),
                                         ("bids", 3, 1, "-1"), ("asks", 4, 1, "inf"),
                                         ("asks", 9, 0, "nan"), ("bids", 19, 0, None)]:
            b = book()
            b[side][index][col] = value
            malformed.append(b)
        bad = [response("book", [b]) for b in malformed]
        self.assertIsNone(p.snapshot(T, "early", bad))
        self.assertEqual(p.snapshot(T, "early", bad + [response("book", [book()])])["depth"], .5)

    def test_wire_integrity(self):
        good = response("book", [book()])
        invalid = [None, {}, 1, [], response("book", []), response("book", [book()], code="1"),
                   response("book", [None]), response("book", [book(), book()])]
        for key, value in [("sha256", "bad"), ("url", p.url(T, "flow")), ("status", 503),
                           ("exit", 1), ("body", None), ("start_ns", good["end_ns"] + 1)]:
            invalid.append(good | {key: value})
        for text in ("{", "[]", "null", '{"code":"0","data":{}}'):
            invalid.append(good | dict(body=text, sha256=sha256(text.encode()).hexdigest()))
        self.assertIsNone(p.snapshot(T, "early", invalid))

    def test_prefix_coverage_and_no_splicing(self):
        rows = candles()
        ok = response("bars", rows[14:][::-1], T)
        self.assertEqual(len(p.bars(T, [ok])), 274)
        self.assertIsNone(p.bars(T, [response("bars", rows[15:], T),
                                     response("bars", rows[:-1], T)]))
        self.assertIsNone(p.bars(T, [ok | {"end_ns": (T + 180_000) * p.NS}]))
        self.assertIsNone(p.bars(T, [ok | {"start_ns": T * p.NS - 1}]))
        for stamp in (T, T - p.F, T - p.DAY - p.F, T - p.DAY + 1):
            altered = candles()
            altered[0][0] = str(stamp)
            self.assertIsNone(p.bars(T, [response("bars", altered, T)]))
        for col, invalid in ((1, "104"), (2, "100"), (3, "101"), (4, "96"),
                             (5, "nan"), (6, "-1"), (7, "0"), (8, "0")):
            altered = candles()
            altered[-12][col] = invalid
            self.assertIsNone(p.bars(T, [response("bars", altered, T)]))

    def test_close_uses_first_pair_in_grace(self):
        due = T + p.EXIT
        raw = candles(True)
        first = response("close", raw[::-1], due)
        raw[-1][4] = "102"
        later = response("close", raw, due + 10)
        self.assertEqual(p.prices(T, [first, later]), ("100", "101"))
        self.assertEqual(p.prices(T, [later]), ("100", "102"))
        raw[-1][-1] = "0"
        invalid = [first | {"start_ns": due * p.NS - 1},
                   first | {"end_ns": (due + p.DAY) * p.NS},
                   response("close", raw, due), response("close", raw[1:], due),
                   response("close", candles(True) + [candles()[0]], due)]
        self.assertIsNone(p.prices(T, invalid))
        self.assertEqual(p.prices(T, invalid + [later]), ("100", "102"))


if __name__ == "__main__":
    unittest.main()
