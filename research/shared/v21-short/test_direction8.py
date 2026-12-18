"""Synthetic checks of boundaries, episode resets and as-of-time classification."""
import unittest

import numpy as np
import pandas as pd

from direction8 import SLOT, grid


def fixture():
    return pd.DataFrame(dict(period="main", t=np.arange(9)*SLOT,
        bn_trend=[1,1,1,1,-1,-1,-1,-1,0], by_trend=[0,1,1,1,-1,0,-1,-1,0],
        bn_tilt=[1,1,-1,1,-1,-1,1,-1,0], by_tilt=[-1,1,1,0,-1,0,1,-1,0],
        bn_adx14=[30,28,32,44,48,32,26,30,20], by_adx14=[20,40,38,46,50,22,26,30,20],
        group=["different","agree","split","flat","agree","different","neither","agree","neither"]))


class DirectionGridTest(unittest.TestCase):
    def test_age_on_unfiltered_clock(self):
        out = grid(fixture().sample(frac=1, random_state=8))
        self.assertEqual(list(out.columns), ["period","t","side","chosen","episode","age",
                                             "adx","band","window"])
        self.assertTrue(out.index.equals(pd.RangeIndex(6)))
        np.testing.assert_array_equal(out.t, np.array([1,2,3,4,6,7])*SLOT)
        np.testing.assert_array_equal(out.side, [1,1,1,-1,-1,-1])
        np.testing.assert_array_equal(out.chosen, [True,False,False,True,False,True])
        self.assertEqual(out.chosen.dtype, bool)
        np.testing.assert_array_equal(out.episode, np.array([1,1,1,4,6,6])*SLOT)
        np.testing.assert_array_equal(out.age, [1,2,3,1,1,2])
        self.assertEqual(list(out.window), ["open","open","midnight","open","midnight","open"])

    def test_band_boundaries(self):
        out = grid(fixture())
        np.testing.assert_array_equal(out.adx, [34,35,45,49,26,30])
        np.testing.assert_array_equal(out.band, [0,1,2,2,0,0])
        with self.assertRaises(ValueError):
            grid(fixture().assign(bn_adx14=25))

    def test_prefixes(self):
        x = fixture()
        full = grid(x)
        for n in range(1,len(x)+1):
            prefix = grid(x.iloc[:n])
            pd.testing.assert_frame_equal(prefix, full[full.t<n*SLOT], check_exact=True)

    def test_invalid_clocks_and_labels(self):
        x = fixture()
        for bad in (x.drop(5), x.assign(t=x.t+1), pd.concat([x,x.iloc[:1]]),
                    x.assign(bn_tilt=2), x.assign(period=["early"]+["main"]*8)):
            with self.assertRaises(ValueError):
                grid(bad)
        with self.assertRaises(AssertionError):
            grid(x.assign(group="neither"))


if __name__=="__main__":
    unittest.main()
