"""Synthetic records only. No disk writes, network or other experiment imports."""
from collections import Counter
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

import audit as a


T, F = a.FIRST, a.F
PREFIX = "records/2026-12-21/05/"
PRICE = f"{a.API}market/candles?instId={a.SWAP}&bar=5m&after="
BOOK = a.API + "market/books?instId=BTC-USDT-SWAP&sz=20"


def response(url, rows, at):
    body = json.dumps({"code": "0", "data": rows})
    return dict(status=200, exit=0, url=url, start_ns=at*a.NS, end_ns=(at+1)*a.NS,
                body=body, sha256=sha256(body.encode()).hexdigest())


def book(at, bid, ask):
    return response(BOOK, [dict(ts=str(at),
                                bids=[[str(99-i), str(bid)] for i in range(20)],
                                asks=[[str(101+i), str(ask)] for i in range(20)])], at)


def inputs():
    candles = []
    for i in range(288):
        x = 1000+i
        candles.append([str(T+(i-288)*F), str(x), str(x+2), str(x-2), str(x+1), "1", "2", "3", "1"])
    return dict(early=[book(T-235_000, 1, 3)], late=[book(T-70_000, 3, 1)],
                bars=[response(PRICE+str(T)+"&limit=288", candles, T+20_000)])


def quote(at, end):
    bars = [[str(T+i*F), "100", "103", "97", end, "1", "2", "3", "1"] for i in range(1, 7)]
    return response(PRICE+str(T+7*F)+"&limit=6", bars, at)


class AuditTest(unittest.TestCase):
    def test_first_eligible(self):
        raw = inputs()
        result = a.estimate(T, raw, a.read("model.json"))
        self.assertAlmostEqual(result["pa"], .4805917860085749)
        self.assertAlmostEqual(result["pb"], .5055817977413084)
        self.assertEqual((result["a"], result["b"], result["signal"]), (-1, 1, 0))
        raw["late"].append(book(T-65_000, 4, 1))
        self.assertEqual(result, a.estimate(T, raw, a.read("model.json")))
        raw["early"][0]["end_ns"] += 10_000*a.NS
        self.assertIsNone(a.estimate(T, raw, a.read("model.json")))
        raw["early"][0]["sha256"] = "bad"
        with self.assertRaises(AssertionError):
            a.estimate(T, raw, a.read("model.json"))

    def test_reject_late_bar_and_select_first_close(self):
        raw = inputs()
        raw["bars"][0]["end_ns"] = (T+180_000)*a.NS
        self.assertIsNone(a.estimate(T, raw, a.read("model.json")))
        due = T+7*F
        prices = a.candles(T, [quote(due-1, "102"), quote(due, "101"), quote(due+10, "99")], True)
        self.assertEqual(prices, (100, 101))

    def test_receipt_and_settlement(self):
        raw = inputs()
        records = {
            PREFIX + "input.json.gz": raw,
            PREFIX + "forecast.json": a.estimate(T, raw, a.read("model.json")),
            PREFIX + "proof.json": dict(commit="C", event=dict(id=7, ref=a.REF, activity_type="push",
                                                             before="P", after="C", timestamp=a.utc(T+22_000))),
            PREFIX + "close.json.gz": [quote(T+7*F, "101")],
        }
        paths = {key: ("C", "P", 0) if i < 2 else ("D", "C", 1) for i, key in enumerate(records)}
        model = a.read("model.json")
        pred = records[PREFIX + "forecast.json"]
        row = dict(t=str(T), utc=a.utc(T), state="SCORED", pushed=a.utc(T+22_000), sha="C",
                   entry="100", exit="101", hit_a="0", hit_b="1", net_a="-114.07", net_b="85.93")
        row.update({k: str(pred[k]) if pred[k] is not None else "" for k in a.FORECAST})
        with patch.object(a, "read", records.__getitem__):
            counts = Counter()
            a.check_slot(T, row, T+8*F, model, paths, [], counts)
            self.assertEqual((counts["corrected"], counts["b_positive"]), (1, 1))
            for key, value in (("net_b", "86"), ("hit_a", "1"), ("pushed", a.utc(T+F)), ("a", "1")):
                with self.assertRaises(AssertionError):
                    a.check_slot(T, row | {key: value}, T+8*F, model, paths, [], Counter())
            with self.assertRaises(AssertionError):
                a.check_slot(T, row, T+8*F, model,
                             paths | {PREFIX+"input.json.gz": ("D", "C", 1)}, [], Counter())
            row["pushed"] = records[PREFIX+"proof.json"]["event"]["timestamp"] = a.utc(T+F)
            with self.assertRaises(AssertionError):
                a.check_slot(T, row, T+8*F, model, paths, [], Counter())

    def test_push_checks(self):
        paths = {"PLAN.md": (a.PLAN, "A", 0), "LOCK.sha256": ("C", a.PLAN, 1)}
        events = [dict(before=x, after=y, id=i+1, timestamp=a.utc(T-(2-i)*a.H),
                       ref=a.REF, activity_type="push")
                  for i, (x, y) in enumerate([("0"*40, a.PLAN), (a.PLAN, "C"), ("C", "D")])]
        events[0].update(activity_type="branch_creation", id=55705283818, timestamp="2026-12-21T03:58:42Z")
        with patch.object(a.subprocess, "check_output", return_value=json.dumps(events).encode()+b"\n"):
            self.assertEqual(len(a.check_server(paths, [events[2]])), 2)
        pages = [json.dumps(events[1:]).encode()+b'\n<https://api.github.com/repositories/1/activity?after=ab%2Bc>; rel="next"',
                 json.dumps(events[:1]).encode()+b"\n"]
        with patch.object(a.subprocess, "check_output", side_effect=pages) as calls:
            self.assertEqual(len(a.check_server(paths, [events[2]])), 2)
            self.assertIn("after=ab%2Bc", calls.call_args[0][0][-1])
        with patch.object(a.subprocess, "check_output", return_value=pages[0]):
            with self.assertRaises(AssertionError):
                a.check_server(paths, [events[2]])
        events[1]["timestamp"] = a.utc(T)
        with patch.object(a.subprocess, "check_output", return_value=json.dumps(events).encode()+b"\n"):
            with self.assertRaises(AssertionError):
                a.check_server(paths, [events[2]])


if __name__ == "__main__":
    unittest.main()
