from unittest import TestCase
import numpy as np
import pandas as pd
from .analysis import intervals, measure, tables, columns
from .coverage import align, cross
from .common import M


def scenario():
    return pd.DataFrame(dict(
        d=np.arange(4)*60*M, X=[1, 1, -1, 0], B=[1, -1, 1, -1], buy=1, sell=-1,
        trend=1, fade=-1, net=1, opposite=-1, O=1, actual=[1, 1, -1, 0],
        priced=[1, 1, 1, 0], event=[0, 1, 0, 0], suspect=0,
        move=[50, 100, -50, np.nan], fee=[0, 1, 0, np.nan],
        turnover=[2.005, 2.01, 1.995, np.nan], pre=[-1, 0, -1, -1],
        first_side=[1, 1, 1, 0], early=[1, 0, 1, 0], path=[1, 1, 1, 0],
        month=["2023-12", "2023-12", "2024-01", "2024-01"]))


class Metrics(TestCase):
    def test_cost_is_side_signed_and_includes_actual_notional(self):
        _, t = measure(scenario(), ("X", "B"))
        np.testing.assert_allclose(t["net7"][0], [50-2.005*7, 99-2.01*7, 50-1.995*7, np.nan])
        self.assertAlmostEqual(t["net15bp"][1, 1], -99-15*2.01)
        self.assertEqual(t["early_right"].sum(), 2)
        self.assertEqual(int(t["right"].sum()), 4)

    def test_missing_and_zero_month(self):
        overall, monthly, pairs = [], [], []
        tables(scenario(), "P", "primary", 5, 2, overall, monthly, pairs)
        s = pd.DataFrame(overall)
        main = s.query("method == 'X' and side == 'all'").iloc[0]
        self.assertEqual(main.rate, .75)
        self.assertEqual((main.silent, main.issued), (1, 3))
        self.assertEqual(len(monthly), 30*3*len(columns("P")))
        change = pd.DataFrame(pairs).query("reference == 'B' and by_X == 'all'").iloc[0]
        self.assertEqual((change.fixed, change.damaged, change.neither), (2, 0, 1))

    def test_resample_picks_best_again_and_handles_empty(self):
        wins = pd.DataFrame([[1, 1, 0], [2, 0, 0], [0, 2, 0]])
        n = pd.DataFrame([[2, 2, 0]]*3)
        r = intervals(dict(n=n, right=wins), {}, ("X", "A", "B"),
                      np.array([[0, 0], [1, 1], [2, 2]]))
        self.assertEqual((r["delta"], r["lo"], r["hi"], r["empty"]), (0, -.5, -.5, 1))

    def test_boundary_seconds(self):
        d = np.array([0, 100*M])
        times = np.array([7*M-1, 7*M, 32*M, 32*M+1, 107*M, 133*M])
        self.assertEqual(align(d, times, 2).tolist(), [-1, 0, 0, -1, 1, -1])
        self.assertEqual(align(np.array([], int), times, 2).tolist(), [-1]*6)
        with self.assertRaises(ValueError):
            align(np.array([0, 59*M]), times, 2)

    def test_waves_partition_and_zero_predictions(self):
        rows = scenario()
        rows["d"] += 100*M
        calls = pd.concat([rows.assign(arm="P"), rows.assign(arm="J")])
        ev = pd.DataFrame(dict(touch=(np.arange(5)*60+120)*M, side=[1, -1, -1, 1, -1]))
        result, joint, links = cross(ev, calls, 5, "primary", 2, 0)
        r = pd.DataFrame(result).query("method == 'X' and arm == 'J' and group == 'all'").iloc[0]
        self.assertEqual((r.aligned, r.opposite, r.silent, r.absent, r.missed), (2, 1, 1, 1, 3))
        self.assertEqual(len(links), 4)
        self.assertEqual(sum(x["count"] for x in joint), 20)
