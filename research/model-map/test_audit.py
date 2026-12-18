"""Offline checks for matching, clocks and fill costs. Run beside audit.py."""
import unittest

import audit


class AuditTests(unittest.TestCase):
    def test_maximum_can_reassign_earlier_match(self):
        self.assertEqual(audit.maximum({10: [1, 2], 11: [1], 12: [2]}), 2)
        self.assertEqual(audit.maximum({10: [1, 2], 11: [1]}), 2)
        self.assertEqual(audit.maximum({10: [], 11: []}), 0)

    def test_keep_sides_for_observed_hits(self):
        pool = [(12, -1, 7, [4]), (16, 1, 10, [8]), (25, 1, 23, [20])]
        hits, early, ceiling, earlier = audit.pair(pool, {4: 1, 8: 1, 20: 1})
        self.assertEqual(hits, {8: 16, 20: 25})
        self.assertEqual(early, {20})  # 2 bars less 15 seconds is too short
        self.assertEqual((ceiling, earlier), (3, 2))

    def test_first_event_and_remaining_room(self):
        start = audit.START
        bars = [(0, 100, 0, 0, 100)] * (start + 25)
        bars[start+2] = (0, 100.9, 0, 0, 100)  # insufficient room for first entry
        bars[start+3] = (0, 100, 0, 0, 100.25)
        bars[start+12] = (0, 100, 0, 0, 101)
        bars[start+13:] = [(0, 101, 0, 0, 101.2)] * (audit.END-start-13)
        self.assertEqual(list(audit.events(bars)),
                         [(start+12, 1, start+3, [start+1, start+2])])

    def test_flat_loses_cost_on_both_sides(self):
        bars = [(0, 100, 0, 0, 100)] * 13
        for s in (1, -1):
            right, gross, net = audit.outcome(bars, 0, s)
            self.assertFalse(right)
            self.assertEqual(gross, 0)
            self.assertAlmostEqual(net, -14)

    def test_clock_and_notional(self):
        bars = [(0, 99, 0, 0, 110)] * 13
        bars[2] = (0, 100, 0, 0, 104)
        bars[12] = (0, 101, 0, 0, 105)
        right, gross, net = audit.outcome(bars, 0, 1)
        self.assertFalse(right)
        self.assertAlmostEqual(gross, 500)
        self.assertAlmostEqual(net, 100*(104.979*.9995-100.02*1.0005))


if __name__ == "__main__":
    unittest.main()
