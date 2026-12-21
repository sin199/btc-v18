"""Synthetic grids and prices only. No filesystem fixtures or network."""
from datetime import datetime, timedelta
from decimal import Decimal
import json
import unittest

import metrics


def slot(study, i, state="SCORED"):
    first = datetime(2026, 12, 19, 17) if study == "09" else datetime(2026, 12, 21, 5)
    return dict(utc=(first + timedelta(hours=i)).strftime("%Y-%m-%dT%H:%M:%SZ"), state=state)


def scored(study, i, pa, move=20, pb=None, alarm=True, gate="WAIT", entry=10000):
    r = slot(study, i)
    r.update(entry=str(entry), exit=str(entry+move))

    def outcome(p):
        side = 1 if p >= .5 else -1
        net = Decimal(10000*move*side - 7*(2*entry+move)) / entry
        return str(side), str(int(move*side > 0)), str(net)

    if study == "09":
        side, hit, bp = outcome(pa)
        return dict(r, p=str(pa), side=side, gate=gate, hit=hit, bp=str(float(bp)),
                    win=str(int(float(bp) > 0)), flat=str(int(move == 0)),
                    up=str(int(move > 0)), down=str(int(move < 0)))
    a, ha, na = outcome(pa)
    b, hb, nb = outcome(pb)
    return dict(r, pa=str(pa), pb=str(pb), a=a, b=b, alarm=str(alarm),
                signal=b if alarm and (pb <= .45 or pb >= .55) else "0",
                net_a=na, net_b=nb, hit_a=ha, hit_b=hb)


class TestMetrics(unittest.TestCase):
    def test_no_data_or_insufficient_grid(self):
        r = metrics.summarize("09", [])
        self.assertIsNone(r["coverage"])
        self.assertIsNone(r["hourly"]["A"]["bounds"])
        self.assertIsNone(r["final"])
        gap = slot("10", 0, "UNVERIFIED")
        r = metrics.summarize("10", [gap])
        self.assertEqual(r["coverage"], 0)
        self.assertEqual(r["pairing"]["bounds"], [-1, 1])
        self.assertIsNone(r["pairing"]["difference"])
        self.assertEqual(r["hourly"]["B"]["bounds"], [0, 1])
        self.assertIsNone(r["signals"]["B"]["pf"])
        with self.assertRaises(ValueError):
            metrics.summarize("10", [gap], final=True)
        for bad in ([gap, gap], [dict(gap, hit_a="0")], [slot("10", 1, "MISSING")]):
            with self.assertRaises(ValueError):
                metrics.summarize("10", bad)

    def test_fee_zero_flat_ties_and_probability(self):
        rows = [scored("09", 0, .5, 14, entry=9993), slot("09", 1, "NO_PRICE"),
                scored("09", 2, .65, 0), scored("09", 3, .5, -14, gate="SIGNAL")]
        r = metrics.summarize("09", rows)
        a = r["hourly"]["A"]
        self.assertEqual((a["hits"], a["wins"], a["bounds"]), (1, 0, [.25, .5]))
        self.assertEqual((a["nonflat"], a["auc"], a["brier"]), (2, .5, .25))
        self.assertAlmostEqual(a["confidence"], .55)
        self.assertAlmostEqual(a["confidence_gap"], .55 - 1/3)
        self.assertAlmostEqual(a["mean_bp"], -(14+27.9902)/3)
        self.assertEqual((r["up"], r["down"], r["flat"], r["missing"]), (1, 1, 1, 1))
        self.assertEqual(r["signals"]["J+"]["n"], 1)
        self.assertIsNone(r["signals"]["J+"]["auc"])
        self.assertIsNone(r["signals"]["J+"]["bounds"])

    def test_pairs_selection_arithmetic(self):
        rows = [scored("10", 0, .49, 14, .51), scored("10", 1, .55, -20, .51),
                scored("10", 2, .53, 0, .55), slot("10", 3, "MISSING"),
                scored("10", 4, .49, -14, .51, False)]
        r = metrics.summarize("10", rows)
        p = r["pairing"]
        self.assertEqual((p["corrected"], p["broken"], p["disagreements"]), (1, 1, 2))
        self.assertEqual((p["only_a"], p["only_b"], p["changed_active"]), (1, 1, 0))
        self.assertEqual(p["bounds"], [-.2, .2])
        self.assertEqual((r["hourly"]["A"]["auc"], r["hourly"]["B"]["auc"]), (.25, .5))
        self.assertEqual(r["alarm"]["recall"], 2/3)
        self.assertEqual(r["alarm"]["false_share"], 1/3)
        self.assertIsNone(r["final"])

    def test_disagreement_with_published_results(self):
        for study, row, changes in [
            ("09", scored("09", 0, .6), dict(bp="0.0", side="-1", hit="0", win="0", up="0")),
            ("10", scored("10", 0, .44, -20, .45), dict(net_b="1", a="1", hit_a="0", signal="0")),
        ]:
            for field, corrupt in changes.items():
                with self.subTest(field=field), self.assertRaises(ValueError):
                    metrics.summarize(study, [dict(row, **{field: corrupt})])

    def test_binomial_critical_points_and_coverage(self):
        rows = []
        for i in range(672):
            direction = (1 if i%2 else -1)
            side = direction if i < 358 else -direction
            rows.append(scored("09", i, .6 if side > 0 else .4, direction*20))
        self.assertIsNone(metrics.summarize("09", rows)["final"])
        r = metrics.summarize("09", rows, True)["final"]
        self.assertEqual(r["direction"], "PASS")
        self.assertAlmostEqual(r["p_value"], .04855, places=5)
        self.assertEqual(r["jplus"], "INSUFFICIENT")
        self.assertIsNone(r["intervals"]["j_hit"]["bounds"])
        rows[357] = slot("09", 357, "LATE")
        r = metrics.summarize("09", rows, True)["final"]
        self.assertEqual(r["direction"], "FAIL")
        self.assertAlmostEqual(r["p_value"], .05684, places=5)
        rows[:33] = [slot("09", i, "MISSING") for i in range(33)]
        self.assertEqual(metrics.summarize("09", rows, True)["final"]["direction"], "INSUFFICIENT")

    def test_calendar_block_denominators(self):
        # Exactly one active day. Count how often one of the eight blocks
        # contains day 0, instead of recomputing the samples with the code under test.
        from numpy.random import default_rng
        starts = default_rng(2210).integers(0, 56, size=(10000, 8))
        valid = int(((starts == 0) | (starts >= 50)).any(axis=1).sum())
        rows = [scored("10", 0, .56, 20, .56)] + [slot("10", i, "MISSING") for i in range(1, 1344)]
        r = metrics.summarize("10", rows, True)["final"]
        self.assertEqual(r["direction"], "INSUFFICIENT")
        self.assertEqual(r["intervals"]["hit"], dict(valid=valid, bounds=None))
        self.assertEqual(metrics._interval([1.] * 9900)["bounds"], [1, 1])
        self.assertIsNone(metrics._interval([1.] * 9899)["bounds"])

    def test_complete_grid_and_independent_signal_gate(self):
        rows = []
        for i in range(1344):
            s = 1 if i%2 else -1
            change = i % 24 < 2
            pa = .5 + (-.002 if change else .06)*s
            pb = .5 + (.002 if change else .06)*s
            rows.append(scored("10", i, pa, 25*s, pb))
        result = metrics.summarize("10", rows, True)
        json.dumps(result, allow_nan=False)
        verdict = result["final"]
        self.assertEqual((verdict["direction"], verdict["economic"]), ("PASS", "PASS"))
        self.assertEqual(result["signals"]["B"]["pf"], "inf")
        self.assertEqual(result["pairing"]["corrected"], 112)
        self.assertEqual(verdict["intervals"]["difference"]["bounds"], [1/12, 1/12])
        self.assertEqual(verdict["intervals"]["signal_net"]["bounds"], [11, 11])
        self.assertEqual(result["last_utc"], "2027-02-15T04:00:00Z")


if __name__ == "__main__":
    unittest.main()
