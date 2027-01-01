"""Synthetic edge cases only. No access to the historical data."""
import unittest

from trend16 import DAY, KEEP, LEFT, RIGHT, find_events, pair


def path(side=1, offset=DAY):
    p = [10_000 + side] * LEFT + [10_000] * (RIGHT + 1)
    p[LEFT + offset] = 10_000 + 200 * side
    p[LEFT + offset + KEEP] = 10_000 + 140 * side
    return p


def detect(p):
    return find_events(p, [False] * len(p))[0]


class TestTrend16(unittest.TestCase):
    def test_exact_threshold_both_sides_and_later_tie(self):
        for side in (1, -1):
            self.assertEqual(detect(path(side)), [(LEFT, LEFT + DAY, side)])

    def test_strict_pivot_and_no_undercut(self):
        for index, value in ((LEFT - 24, 10_000), (LEFT + 1, 9999),
                             (LEFT + DAY, 10_199), (LEFT + RIGHT, 10_139)):
            p = path()
            p[index] = value
            self.assertEqual(detect(p), [])

    def test_no_second_crossing_or_short_window(self):
        p = path()
        p[LEFT + 2] = 10_200
        self.assertEqual(detect(p), [])
        self.assertEqual(detect(path()[:-1]), [])

    def test_zero_volume(self):
        p = path()
        for index in (0, LEFT, len(p) - 1):
            zeros = [False] * len(p)
            zeros[index] = True
            self.assertEqual(find_events(p, zeros), ([], 1))

    def test_shared_lockout(self):
        p = path(offset=1) + [10_000] * (KEEP + 1)
        p[LEFT + 2] = 10_300
        p[LEFT + 3] = p[LEFT + 15] = 9900
        self.assertEqual(detect(p), [(LEFT, LEFT + 1, 1)])

    def test_earliest_wrong_direction_consumes_event(self):
        events = [(100, 105, 1)]
        self.assertEqual(pair(events, {27: 1, 28: -1, 97: 1, 100: 1, 105: 1}),
                         {28: ("early", 100), 100: ("follow", 100)})
        self.assertEqual(pair(events, {97, 98, 99}), {97: ("early", 100)})

    def test_earliest_event_and_early_priority(self):
        events = [(100, 105, 1), (120, 125, -1)]
        self.assertEqual(pair(events, {97, 101}), {97: ("early", 100), 101: ("early", 120)})


if __name__ == "__main__":
    unittest.main()
