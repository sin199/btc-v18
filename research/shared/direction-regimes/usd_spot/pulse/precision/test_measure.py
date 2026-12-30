import unittest
import numpy as np
from .measure import FIVE, THIRTY, hit, timely


class TestFirstMove(unittest.TestCase):
    def test_closed_endpoints_and_ambiguous_bins(self):
        self.assertEqual(timely(FIVE, THIRTY), 1)
        self.assertEqual(timely(FIVE-1, FIVE-1), 0)
        self.assertEqual(timely(THIRTY+1, THIRTY+1), 0)
        for t in (FIVE, THIRTY):
            self.assertEqual(timely(t, t), 1)
            with self.assertRaises(ValueError):
                timely(t-1, t+1)

    def test_direction_and_trade_order(self):
        tape = np.array([[1, 2, 10019], [2, 3, 9980], [3, 3, 10020]], dtype=np.int64)
        self.assertEqual(hit(tape, 10000), (2, 3, 9980, -1))
        self.assertEqual(hit(tape, 10000, 1), (3, 3, 10020, 1))
        self.assertEqual(hit(tape[:1], 10000), (0, 0, 0, 0))

    def test_nonintegral_threshold_no_round_down(self):
        tape = np.array([[1, 100, 10021], [2, 200, 10022]], dtype=np.int64)
        self.assertEqual(hit(tape, 10001), (2, 200, 10022, 1))
