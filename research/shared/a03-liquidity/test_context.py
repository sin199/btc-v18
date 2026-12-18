"""Small adversarial examples for the portable state reader."""
import unittest
from context import STEP, observe, reaction


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.bars = [[i*STEP, 100, 101, 99, 100] for i in range(49)]
        self.now = 49*STEP

    def classify(self, high, low, close):
        self.bars[-1][2:] = [high, low, close]
        return observe(self.bars, self.now)

    def test_frozen_high(self):
        z = self.classify(110, 99, 105)
        self.assertEqual(z["edge"], 101)
        self.assertEqual(z["state"], "outside")
        self.assertEqual(reaction(z, self.now+STEP, 102), "held")
        self.assertEqual(reaction(z, self.now+STEP, 101), "failed")

    def test_frozen_low(self):
        z = self.classify(101, 94, 95)
        self.assertEqual(z["edge"], 99)
        self.assertEqual(reaction(z, self.now+STEP, 98), "held")
        self.assertEqual(reaction(z, self.now+STEP, 99), "failed")

    def test_wick_and_rebreak(self):
        z = self.classify(102, 100, 101)
        self.assertEqual(z["state"], "wick")
        self.assertEqual(reaction(z, self.now+STEP, 102), "rebreak")
        self.assertEqual(reaction(z, self.now+STEP, 100), "inside_again")

    def test_dual_and_exact(self):
        self.assertEqual(self.classify(101, 99, 101)["state"], "inside")
        z = self.classify(102, 98, 102)
        self.assertEqual(z["state"], "both")
        self.assertEqual(reaction(z, self.now+STEP, 103), "unclassified")

    def test_incomplete_invalid_stale(self):
        for now in [self.now-1, self.now+STEP, float("nan")]:
            with self.assertRaises(ValueError):
                observe(self.bars, now)
        with self.assertRaises(ValueError):
            observe(self.bars[:-1], self.now)
        with self.assertRaises(ValueError):
            reaction(observe(self.bars, self.now), self.now+2*STEP, 100)
        self.bars[17][0] = 16*STEP
        with self.assertRaises(ValueError):
            observe(self.bars, self.now)
        self.bars[17][0] = 17*STEP
        with self.assertRaises(ValueError):
            self.classify(101, 99, 102)
        with self.assertRaises(ValueError):
            self.classify(101, 99, float('nan'))


if __name__ == "__main__":
    unittest.main()
