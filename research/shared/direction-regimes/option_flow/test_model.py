"""Chronology and engineering regressions with synthetic values only."""
from itertools import product
import csv
import gzip
import unittest

from .archive import blank
from .common import FIRST, A, B, BLOCKS, DAY, M, Q
from .model import features_at, mature, model_block, roster


class ClockTests(unittest.TestCase):
    def test_distinct_clocks(self):
        h = A
        bins = [blank(h, t) for t in range(h-30*M, h, M)]
        for pos, sign in ((0, 1), (14, -1), (15, -1), (25, 1), (29, -1)):
            x = bins[pos]
            x.update(n=1, call_n=1, call_sq=1, call_net=sign,
                     first_ms=x["start"], last_ms=x["start"], first_index=100+pos, last_index=100+pos)
        y = features_at(h, bins)
        self.assertEqual((y["n_15"], y["n_5"], y["n"]), (2, 2, 3))
        self.assertEqual(y["call_15"], 0)
        self.assertEqual(y["put"], 0)
        self.assertAlmostEqual(y["call_5"], -2/(2**.5))
        self.assertAlmostEqual(y["index"], (129-115)/115*10000)
        bins[-1]["last_ms"] = h
        with self.assertRaises(ValueError):
            features_at(h, bins)

    def test_embargo_mixed_no_touch_and_future_record(self):
        bound = A-DAY-36*M
        rows = []
        for d, pair in [(bound-2*M, (-1, -1)), (bound-M, (0, 1)), (bound, (1, -1))]:
            for lag, side in zip([2, 5], pair):
                rows.append(dict(minutes=lag, d=d, side_exact=side, entry_ms=d+lag*M, end_ms=d+(lag+30)*M))
        want = {bound-2*M: (0, 1), bound-M: (0, 0), bound: (0, 0)}
        self.assertEqual(mature(rows+[rows[0], {"d": bound+1}, {"d": A}], A), want)
        with self.assertRaises(ValueError):
            mature(rows[:-1], A)
        with self.assertRaises(ValueError):
            mature(rows+[dict(rows[0], side_exact=1)], A)

    def test_altering_later_results_cannot_change_current_block(self):
        # Deliberately change every target in and after the first test period.
        rows = roster()
        matrix = []
        for i, d in enumerate(sorted({x["d"] for x in rows})):
            a = dict(h=d-M, d=d, z_base=(i % 13-6)/5)
            for key, suffix in product(("index", "call", "put"), ("", "_5", "_15")):
                a[key+suffix] = (i+len(key+suffix)) % 11-5
            matrix.append(a)
        with gzip.open(Q/"exact/times.csv.gz", "rt") as f:
            actual = list(csv.DictReader(f))
        changed = [dict(r, side_exact="invalid", end_ms="invalid") if int(r["d"]) >= A else r for r in actual]
        fits = [model_block(matrix, mature(v, A), A, B) for v in [actual, changed]]
        self.assertEqual(fits[0], fits[1])
        self.assertTrue(all(A <= d < B for d in fits[0][0]))
        self.assertEqual(fits[0][1]["training"], 361)
        # Changes to later feature vectors must not affect earlier predictions or fitted parameters.
        new = [dict(x, call=999999) if x["d"] >= BLOCKS[2] else x for x in matrix]
        self.assertEqual(fits[0], model_block(new, mature(actual, A), A, B))
        self.assertTrue(min(r["d"] for r in rows) >= FIRST)


if __name__ == "__main__":
    unittest.main()
