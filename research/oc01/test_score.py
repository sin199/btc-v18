"""No exchange data required."""
import unittest

from model import STEP, F
from score import events, pair, returns, evaluate


class TestScore(unittest.TestCase):
    def test_first_crossing_and_minimum_lead(self):
        b = {F+i*STEP: (100, 100, 100, 100, 1) for i in range(-24, 25)}
        b[F+4*STEP] = (100, 100.25, 100, 100.25, 1)
        b[F+12*STEP] = (100, 101, 100, 101, 1)
        b[F+13*STEP] = (101, 101.25, 101, 101.25, 1)
        received = {F+i*STEP: F+(i+1)*STEP+15000 for i in range(12)}
        pool = events(b, F, F+24*STEP, received)
        self.assertEqual(len(pool), 1)
        self.assertEqual(pool[0]["slots"], [F, F+STEP])
        self.assertEqual(list(pair(pool, set(received))), [F])

    def test_time_first(self):
        pool = [dict(direction=-1, slots=[1, 2]), dict(direction=1, slots=[1, 2])]
        self.assertEqual(pair(pool, {1, 2}), {1: pool[0], 2: pool[1]})
        self.assertEqual(len(pair(pool, {1})), 1)

    def test_costs(self):
        for s in (1, -1):
            self.assertAlmostEqual(returns(0, s)[2], -14)
        self.assertEqual(returns(.03, 0), (False, 0, 0))
        self.assertEqual(returns(None, 1), (None, None, None))

    def test_empty_grid_is_not_evidence(self):
        res = evaluate("F", {}, {}, {}, [{"t": F, "reason": "missing"}])
        self.assertEqual(len(res["decisions"]), 180)
        for r in res["tests"]+res["dense_tests"]:
            self.assertEqual(r["verdict"], "INSUFFICIENT")

    def test_short_warmup(self):
        from replay import historical
        bars = {F+i*STEP: (100, 101, 99, 100, 1) for i in range(-96, 192)}
        calls, arrivals, _ = historical(bars, "F")
        self.assertEqual(len(calls), 180)
        self.assertTrue(all(p["dense_ready"] for p in calls.values()))
        res = evaluate("F", bars, calls, arrivals, [])
        self.assertEqual(res["confusion"][0]["tn"], 180)
        self.assertEqual(res["dense_tests"][0]["E"], 1)


if __name__ == "__main__":
    unittest.main()
