"""Regression checks for the ATR window and five-minute fill precedence."""
import unittest

import numpy as np

from compare import atr_fraction, exit_fill


class Exits(unittest.TestCase):
    def test_first_hour_only_supplies_previous_close(self):
        bars = np.tile([100.0, 100.5, 99.5, 100.0, 1.0], (432, 1))
        bars[:12, 1:3] = [150., 50.]
        self.assertAlmostEqual(atr_fraction(bars), 0.01)

    def test_atr_changes_with_interhour_gaps(self):
        bars = np.tile([100.0, 100.5, 99.5, 100.0, 1.0], (432, 1))
        bars[-12:, :4] += 5.
        self.assertAlmostEqual(atr_fraction(bars), (13+5.5)/14/105)

    def test_both_sides_stop_first_and_fill_adverse_gap(self):
        for side in [1, -1]:
            with self.subTest(side=side):
                both = [100., 103., 97., 100., 1.]
                stop = 100. - side
                self.assertEqual(exit_fill([both], side, "atr_bracket", .01), (1, stop, "stop"))
                gap = stop-side
                path = [[100., 100.5, 99.5, 100., 1.], [gap, 103., 97., gap, 1.]]
                self.assertEqual(exit_fill(path, side, "atr_bracket", .01), (2, gap, "stop"))

    def test_target_does_not_take_favorable_gap_improvement(self):
        for side in [1, -1]:
            with self.subTest(side=side):
                target = 100.+2*side
                gap = target+side
                path = [[100., 100.5, 99.5, 100., 1.], [gap, gap+.25, gap-.25, gap, 1.]]
                self.assertEqual(exit_fill(path, side, "atr_bracket", .01), (2, target, "target"))

    def test_trail_only_checks_new_level_next_bar(self):
        for side in [1, -1]:
            with self.subTest(side=side):
                extreme = [100., 102., 100., 102., 1.] if side == 1 else [100., 100., 98., 98., 1.]
                reversion = [100.+2*side, 102., 98., 100., 1.]
                self.assertEqual(exit_fill([extreme], side, "atr_trail", .01)[2], "expiry")
                self.assertEqual(exit_fill([extreme,reversion], side, "atr_trail", .01),
                                 (2, 100.+side, "moving"))

    def test_zero_volume_does_not_trigger_a_stop_or_target(self):
        path = [[100., 100.5, 99.5, 100., 1.], [100., 103., 97., 100., 0.]]
        self.assertEqual(exit_fill(path, 1, "atr_bracket", .01), (96, 100., "expiry"))


if __name__ == "__main__":
    unittest.main()
