from unittest import TestCase

import numpy as np
import pandas as pd

from .pair import choose, prescreen
from .pair_results import comparison


class Pairs(TestCase):
    def test_commit_at_the_first_without_reading_the_second(self):
        raw = np.array([8, 12, -12, 2, 9, 1, 0, 0, -18])
        all_decisions = choose(raw)[0]
        for k in range(1, len(raw)+1):
            self.assertEqual(choose(raw[:k])[0].tolist(), all_decisions[:k].tolist())
        self.assertEqual(all_decisions.tolist(), [1, 0, 0, 1, 0, 1, 0, 1, 1])
        self.assertEqual(choose([0, 0, 0])[0].tolist(), [0, 1, 0])

    def test_rank_keeps_unselected_samples_and_expires(self):
        z = [1]*24+[7]*20+[7, 0, 8]
        take, ge = choose(z)
        self.assertEqual((ge[44], take[44], take[45], ge[46], take[46]), (20, 0, 1, 0, 1))

    def test_sorts_and_resets_by_arm_and_window(self):
        a = pd.DataFrame(dict(arm="P", month="2024-06", d=[30, 20, 10], score_X=[1, 5, 2],
                              score_B=[9, 2, 3], X=1, B=1, fade=-1, O=1, age=5, window="primary"))
        z = prescreen(pd.concat([a, a.assign(arm="J"), a.assign(window="recent")]))
        self.assertEqual(z.keep_X.tolist(), [1, 0, 0]*3)
        self.assertEqual(z.keep_B.tolist(), [1, 0, 1]*3)

    def test_different_denominators_in_resamples(self):
        data = []
        for rule in "XX BB 1X 2X BX XB XF".split():
            for m in range(3):
                data.append(dict(arm="J", window="primary", rule=rule, month=m, wait=2,
                                 side="all", n=0 if m == 2 else 2+int(rule == "XX" and m == 1),
                                 right=0 if m == 2 else (2 if rule == "XX" else 1)))
        t = comparison(pd.DataFrame(data), np.array([[0, 1], [1, 0], [2, 2]])).iloc[0]
        self.assertEqual((t["empty"], t.passes), (1, 0))
        self.assertAlmostEqual(t.lo, .3)
        self.assertAlmostEqual(t.delta, .3)
