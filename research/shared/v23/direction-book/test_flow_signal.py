import copy
from decimal import Decimal
import unittest

from flow_signal import (
    WINDOW_MS, _pairs, decide,
)

BAR = 1798792080000
FIRST = BAR - 2 * WINDOW_MS


def book(t, mid=50000, spread=0.2, seq=0):
    return dict(t=t, bid=mid - spread / 2, ask=mid + spread / 2, seq=seq)


def trade(t, side, size=2, id_=0):
    return dict(t=t, id=id_, side=side, size=size, price=50000.5)


def fixture(responses=((1.0, -0.2, 0.8, -0.2), (0.8, -0.4, 1.2, -0.6)),
            reverse_sides=False, mirrored=False):
    books = [book(FIRST - 40), book(BAR - 2, 50001)]
    trades = []
    for half, moves in enumerate(responses):
        for i, move in enumerate(moves):
            start = FIRST + half * WINDOW_MS + i * 4000
            side = 1 if i % 2 == 0 else -1
            if reverse_sides:
                side *= -1
            trades.append(trade(start + 5, side, size=2 if i < 2 else 8))
            books.extend((book(start + 900),
                          book(start + 2950, 50000 * (1 + move / 10000))))
    books.sort(key=lambda b: b["t"])
    trades.sort(key=lambda x: x["t"])
    if mirrored:
        for b in books:
            b["bid"], b["ask"] = 50000 ** 2 / b["ask"], 50000 ** 2 / b["bid"]
        for x in trades:
            x["side"] *= -1
            x["price"] = 50000 ** 2 / x["price"]
    for i, b in enumerate(books):
        b["seq"] = 100 + 3 * i
    for i, x in enumerate(trades):
        x["id"] = 3375300001 + i
    return books, trades


class DirectionTests(unittest.TestCase):
    def test_uplift_is_buy_plus_sell_mid_response(self):
        books, trades = fixture()
        result = decide(BAR, books, trades)
        self.assertEqual(result["direction"], 1)
        self.assertEqual(result["reason"], "agreed")
        self.assertEqual(result["controls"]["flow"], 0)
        self.assertEqual(result["controls"]["trend"], 1)
        self.assertEqual(result["controls"]["trade_count"], 8)
        h1, h2 = result["halves"]
        self.assertEqual(h1["counts"], {"no_trade": 11, "usable": 4})
        self.assertEqual(h2["counts"], h1["counts"])
        self.assertEqual([len(x["pairs"]) for x in result["halves"]], [2, 2])
        self.assertAlmostEqual(h1["score_bp"], 0.35)
        self.assertAlmostEqual(h2["score_bp"], 0.25)

    def test_exactly_same_evidence_descending_market(self):
        books, trades = fixture(mirrored=True)
        result = decide(BAR, books, trades)
        self.assertEqual(result["direction"], -1)
        self.assertEqual(result["controls"]["trend"], -1)
        a, b = result["halves"]
        self.assertAlmostEqual(a["score_bp"], -0.35, places=3)
        self.assertAlmostEqual(b["score_bp"], -0.25, places=3)

    def test_disagreement_and_small_scores(self):
        b, t = fixture(responses=((1, -0.2, 0.8, -0.2), (0.2, -1, 0.4, -1.2)))
        call = decide(BAR, b, t)
        self.assertEqual((call["direction"], call["reason"]), (0, "inconsistent_halves"))
        b, t = fixture(responses=((1, -1, 2, -2), (0.8, -0.7, 1.2, -1.1)))
        call = decide(BAR, b, t)
        self.assertEqual((call["direction"], call["reason"]), (0, "weak_response"))
        self.assertAlmostEqual(call["halves"][1]["score_bp"], 0.05)

    def test_future_knows_nothing(self):
        books, trades = fixture()
        result = decide(BAR, books, trades)
        self.assertEqual(decide(BAR, books + [{"t": BAR}, {"t": BAR + 10}],
                                trades + [{"t": BAR}, {"t": BAR + 20}]), result)
        self.assertEqual(result["halves"][-1]["end"], BAR)
        self.assertTrue(all(
            event["t"] < BAR and event["end"]["t"] < BAR
            for half in result["halves"] for event in half["shocks"]
        ))

    def test_strict_bucket_and_book_endpoints(self):
        books, trades = fixture()
        more = [
            book(FIRST + 1000, 52000), book(FIRST + 3000, 49000),
            book(FIRST + 2980, 50004),
        ]
        previous = sorted(books + more, key=lambda x: x["t"])
        for i, b in enumerate(previous):
            b["seq"] = 100 + 3 * i
        # Even huge volume exactly at the one-second edge cannot affect the bucket.
        tagged = sorted(trades + [trade(FIRST + 1000, -1, 2000)], key=lambda x: x["t"])
        for i, x in enumerate(tagged):
            x["id"] = 3375300001 + i
        result = decide(BAR, previous, tagged)
        event = result["halves"][0]["shocks"][0]
        self.assertEqual(event["origin"]["t"], FIRST + 900)
        self.assertEqual(event["end"]["t"], FIRST + 2980)
        self.assertEqual(event["flow"], 1)
        self.assertEqual(event["trades"], 1)
        self.assertEqual(result["controls"]["flow"], -1)

    def test_wide_stale_and_missing_book(self):
        books, trades = fixture()
        bad = [b for b in books if b["t"] not in (FIRST + 2950, FIRST + 4000 + 2950)]
        bad.append(book(FIRST + 6999, spread=120, seq=114))
        bad.sort(key=lambda x: x["t"])
        result = decide(BAR, bad, trades)
        sample = result["halves"][0]
        self.assertEqual(result["reason"], "insufficient_pairs")
        self.assertEqual(sample["counts"].get("stale_book"), 1)
        self.assertEqual(sample["counts"].get("wide_spread"), 1)
        self.assertEqual(sample["counts"].get("usable"), 2)
        self.assertEqual(sample["score_bp"], None)
        self.assertEqual(decide(BAR, [], trades)["halves"][0]["counts"]["no_book"], 4)

    def test_equal_size_gap_and_clip(self):
        def shock(t, side, size, response):
            return dict(t=t, side=side, size=size, response_bp=response, reason=None, _size=Decimal(str(size)))
        # Only one pair survives global size-first matching. Moving either side
        # does not change the timestamp pairs when both sides swap signs.
        local = [shock(1, 1, 1, -30), shock(2, 1, 2, -10),
                 shock(3, -1, 2, -15), shock(4, -1, 4, 12)]
        a = _pairs(local)
        self.assertEqual([(x["buy_t"],x["sell_t"]) for x in a], [(2, 3)])
        self.assertEqual(a[0]["clipped_bp"], -5)
        mirror = [dict(x, side=-x["side"], response_bp=-x["response_bp"]) for x in local]
        b = _pairs(mirror)
        self.assertEqual([(x["buy_t"],x["sell_t"]) for x in b], [(3, 2)])
        self.assertEqual(b[0]["clipped_bp"], 5)

    def test_pair_ratio_equality_and_earlier_tie(self):
        events = [dict(t=t, side=side, size=size, response_bp=1, reason=None, _size=Decimal(str(size)))
                  for t, side, size in ((1, -1, 1), (2, 1, 2), (3, -1, 4))]
        pair, = _pairs(events)
        self.assertEqual((pair["buy_t"], pair["sell_t"], pair["size_ratio"]), (2, 1, 2))

    def test_price_response_control_uses_every_eligible_bucket(self):
        books, trades = fixture()
        # With no taker frames the price-only control still has pricing evidence.
        for h in (0, 1):
            for i in range(4, 15):
                start = FIRST + h * WINDOW_MS + i * 4000
                books.extend([book(start + 900, 50000), book(start + 2950, 49997)])
        books.sort(key=lambda row: row["t"])
        for i, row in enumerate(books):
            row["seq"] = i
        result = decide(BAR, books, trades)
        self.assertEqual(result["direction"], 1)
        self.assertEqual(result["controls"]["price_only"], -1)
        self.assertEqual(result["controls"]["price_only_reason"], "agreed")
        bare = decide(BAR, books, [])
        self.assertEqual(bare["controls"]["price_only"], -1)
        self.assertEqual(bare["controls"]["flow"], None)
        self.assertEqual(bare["reason"], "insufficient_pairs")
        for half in result["halves"]:
            self.assertEqual(len(half["price_only"]["samples"]), 15)
            self.assertAlmostEqual(half["price_only"]["score_bp"], -0.6)
        no_books = decide(BAR, [], trades)
        self.assertIsNone(no_books["controls"]["price_only"])
        self.assertEqual(no_books["controls"]["price_only_reason"], "insufficient_books")

    def test_decimal_imbalance_at_quarter_boundary(self):
        books, trades = fixture()
        self.assertLess((2.05 - 1.23) / (2.05 + 1.23), 0.25)
        trades[0]["size"] = 2.05
        trades.append(trade(FIRST + 10, -1, 1.23))
        trades.sort(key=lambda row: row["t"])
        for i, row in enumerate(trades):
            row["id"] = 3375300001 + i
        result = decide(BAR, books, trades)
        self.assertEqual(result["halves"][0]["shocks"][0]["flow"], 0.25)
        self.assertEqual(result["halves"][0]["shocks"][0]["size"], 3.28)

    def test_reject_corrupt_available_data(self):
        books, trades = fixture()
        for update in [dict(side=0), dict(size=float("nan")), dict(id=3375300030), dict(price=0)]:
            candidate = copy.deepcopy(trades)
            candidate[1].update(update)
            with self.assertRaises(ValueError):
                decide(BAR, books, candidate)
        bad_book = copy.deepcopy(books)
        bad_book[1]["bid"] = bad_book[1]["ask"] + 0.01
        with self.assertRaises(ValueError):
            decide(BAR, bad_book, trades)
        with self.assertRaises(ValueError):
            decide(None, books, trades)


if __name__ == "__main__":
    unittest.main()
