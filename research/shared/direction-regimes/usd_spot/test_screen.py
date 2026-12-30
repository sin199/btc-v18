from itertools import product
from unittest import TestCase
from . import screen as s


class Feasibility(TestCase):
    def test_ceiling_for_small_grids(self):
        # Exhaust all assignments with the same old directional hit totals.
        x = {0: 1, 1: 1, 2: -1, 3: -1, 4: -1}
        for guess in product([-1, 0, 1], repeat=len(x)):
            proposal = dict(enumerate(guess))
            for sign in (1, -1):
                best = {}
                for y in product([1, -1], repeat=len(x)):
                    a = sum(x[d] == y[d] == 1 for d in x)
                    b = sum(x[d] == y[d] == -1 for d in x)
                    hits = sum(y[d] == sign == guess[d] for d in x)
                    best[a, b] = max(hits, best.get((a, b), 0))
                for (a, b), count in best.items():
                    stats = {(m, k): n for m in (2, 5) for k, n in ((1, a), (-1, b))}
                    row = s.side_bounds(x, proposal, stats, sign)
                    self.assertEqual(row["upper_2m"], count)
                    self.assertEqual(row["upper_5m"], count)

    def test_invalid_roster(self):
        one = dict(d="2", side="1")
        for rows in ([], [one, one], [dict(one, side="NaN")], [dict(one, d="3")],
                     [dict(one, target="1")], [dict(one, side="1.0")]):
            with self.assertRaises(ValueError):
                s.incoming(rows, {2: 1})

    def test_frozen_pair(self):
        for calendar, bound, flips in [("Swap", 553, 32), ("Wait", 552, 33)]:
            x, agg = s.old(calendar)
            v = s.screen(x, x, agg)
            self.assertEqual(v["status"], "impossible")
            self.assertEqual(v["min_flips_needed"], flips)
            self.assertEqual(v["max_kept_bound"], bound)
            off = s.screen(x, dict.fromkeys(x, 0), agg)
            self.assertEqual(off["max_kept_bound"], 0)
            always = s.screen(x, dict.fromkeys(x, 1), agg)
            self.assertEqual(always["status"], "impossible")
            # A sufficient number of switches can still yield poor realized accuracy.
            alternate = {k: -j if i < 150 else j for i, (k, j) in enumerate(x.items())}
            self.assertEqual(s.screen(x, alternate, agg)["status"], "not_ruled_out")
