"""Small adversarial examples for boundaries and the two opportunity denominators."""
import unittest
from clocks_wave import D, H, MINUTE, schedule, np, pd
from waves import annotate, cluster
from match_wave import draw
from funnel import funnel


class WaveTests(unittest.TestCase):
    def test_daily_windows_carry_over_and_cooldown_does_not_reset(self):
        self.assertEqual(schedule([0, 6, 96, 102, 287, 288, 293], 2022, 'pace'),
                         ['sent', 'reserve', 'sent', 'reserve', 'sent', 'cooldown', 'sent'])
        self.assertEqual(schedule([192, 198, 204, 210], 2022, 'pace'), ['sent']*3+['daily'])
        self.assertEqual(schedule([365*D-1, 365*D], 2024, 'old'), ['boundary', 'cooldown'])

    def test_cluster_side_and_fixed_cutoff(self):
        w = pd.DataFrame(dict(touch=np.array([61, 30, 60, 31, 32])*MINUTE, side=[1, 1, 1, -1, 1]))
        np.testing.assert_array_equal(cluster(w, 30)//MINUTE, [61, 30, 30, 31, 30])

    def test_prior_member_makes_later_alert_too_late(self):
        # All windows are early relative to their own touches. Only 2 meet the 15s group clock.
        w = pd.DataFrame(dict(touch=np.array([100, 102, 108])*MINUTE, side=[1]*3,
               t=np.array([84, 89, 94])*MINUTE, j=[7, 8, 9], ready=True, second15=1, second89=1))
        raw = pd.DataFrame(dict(t=w.t, j=w.j, old=['daily','daily','sent'],
                         pace=['daily','sent','daily'], gap=['sent','sent','sent'],
                         dual=[-1, 1, 1], a1=-1, hour=1))
        g, a = annotate(w, raw, 30)
        self.assertEqual(a.valid15.tolist(), [True, True, False])
        self.assertEqual(a.valid89.tolist(), [True, False, False])
        self.assertEqual(g.old15.item(), 'late')
        self.assertEqual(g.pace15.item(), 'hit')
        self.assertEqual(g.pace89.item(), 'late')
        self.assertEqual(g.gap89.item(), 'wrong')
        self.assertEqual(g.gap_lead.item(), 10.75)
        self.assertEqual(list(funnel(g, a, raw, 15))[-1]['daily_only'], 1)
        silent, _ = annotate(w, raw.iloc[:0], 30)
        self.assertEqual(silent.old15.item(), 'no_raw')
        self.assertEqual(silent.wave.item(), g.wave.item())

    def test_equal_date_counts_even_over_midnight(self):
        ready = np.ones(277*D, dtype=bool)
        ready[-H:] = False
        ready[276*D-100:276*D-10] = False
        dates = 275*D+np.array([0, 6, 12, D, D+6, D+12])
        a = draw(91, 2, ready, dates)
        self.assertTrue(np.all(ready[a]) and np.all(np.diff(a, axis=1) >= 6))
        self.assertTrue(np.all(a//D == dates//D))


if __name__ == '__main__':
    unittest.main()
