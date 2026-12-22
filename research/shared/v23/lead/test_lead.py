"""Synthetic edge cases only. Measured results never use these paths."""
import unittest
from forecast import D, H, np, truth, admit


class Cases(unittest.TestCase):
    def test_earlier_origin_invalidates_a_later_window(self):
        m = np.full((75, 4), 1000000, np.int32)
        m[12:21] = 1001500
        m[21:26] = 1002600
        m[26:] = 1006000
        # T = 5, 10, 15. Only the last anchor needs minute 26 for the 25 bp move.
        np.testing.assert_array_equal(truth(m, np.array([0, 1, 2])), [1, 1, 0])
        np.testing.assert_array_equal(truth(m, np.array([2])), [1])
        m[21, 2] = 996000  # ambiguous first touch for T=5
        self.assertEqual(truth(m, np.array([0]))[0], 0)

    def test_credit_carries_but_cannot_be_borrowed(self):
        ids = [1, 7, 13, 19, D, D+1, D+6]
        new = [True, False, True, True, True, True, True]
        old = [False, True, False, True, True, False, False]
        states = admit(ids, new, old, 2022, True)
        self.assertEqual(states, ['budget', 'none', 'sent', 'sent', 'sent', 'cooldown', 'budget'])
        for n in range(len(ids)):
            self.assertEqual(admit(ids[:n], new[:n], old[:n], 2022, True), states[:n])
        self.assertEqual(admit([D-1, D+1], [False, True], [True, False], 2022, True), ['none','sent'])

    def test_mask_uses_cooldown_not_credit(self):
        self.assertEqual(admit([365*D-1, 365*D, 365*D+5], [True]*3, [True, False, False], 2024, True),
                         ['boundary', 'cooldown', 'sent'])

    def test_daily_cap_and_no_path_peeking(self):
        self.assertEqual(admit([1,7,13,19], [True]*4, [False]*4, 2023, False),
                         ['sent','sent','sent','daily'])
        a = np.full((5*(H+1),4), 1000000, int)
        a[16:] = 1004000
        np.testing.assert_array_equal(truth(a, np.array([0])), [1])
        a[6] = 1002000
        np.testing.assert_array_equal(truth(a, np.array([0])), [0])


if __name__ == '__main__':
    unittest.main()
