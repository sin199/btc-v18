from collections import defaultdict
from unittest import TestCase

import numpy as np

from .cuts import envelope
from .audit_cuts import alternative


class Ceilings(TestCase):
    def test_equal_scores_are_indivisible(self):
        score = np.array([0, 7, 7, -3, -4])
        hit = np.array([1, 1, -1, -1, -1])
        c = envelope(score, hit, hit, 3)
        self.assertEqual((c["signals"], c["ceiling_ratio"], c["overall70"]), (4, "3/4", 4))
        self.assertEqual((c["long70"], c["short70"], c["sides70"]), (0, 2, 2))
        self.assertTrue(np.isnan(c["with_support"]))

    def test_cannot_pick_different_lists_and_no_signals(self):
        score = np.array([-5, 3, 3])
        x = envelope(score, -np.ones(3), np.ones(3), 1)
        self.assertEqual(x["ceiling_ratio"], "1/3")
        no = np.zeros(3)
        self.assertTrue(np.isnan(envelope(no, no, no, 1)["ceiling"]))

    def test_crosscheck_random_ties_and_support(self):
        rng = np.random.default_rng(239)
        for n, goal in [(500, 250), (50, 35), (120, 120)]:
            score, a, b = rng.integers(-50, 51, n), *rng.integers(-1, 2, (2, n))
            raw = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
            for v, p, q in zip(score.tolist(), a.tolist(), b.tolist()):
                if v:
                    t = raw[1 if v > 0 else -1][abs(v)]
                    t[0] += 1
                    t[1] += p*v > 0
                    t[2] += q*v > 0
            known, caps = alternative(raw, goal)
            check = envelope(score, a, b, goal)
            self.assertEqual(caps, (check["long70"], check["short70"], check["overall70"]))
            for name, val in zip(["ceiling", "with_support"], known):
                self.assertEqual(check[name+"_ratio"], "" if val is None else str(val))
