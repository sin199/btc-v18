"""Synthetic R9 clocks with different trends and independent window histories."""
import unittest

import numpy as np
import pandas as pd

from state10 import align, HOUR, SLOT


def fixture():
    def clock(shift, signs, funding, episodes, prior):
        t = np.arange(len(signs))*SLOT+shift*HOUR
        side = np.array(signs)
        return pd.DataFrame(dict(
            t=t,period="test",shift=shift,window=np.where(np.arange(len(t))%3,"open","midnight"),
            side=side,bn_trend=side,by_trend=side,bn_tilt=funding,by_tilt=funding,
            chosen=(side!=0)&(side==funding),phase=np.where(side,"follow","neutral"),
            prior=prior,episode=[t[i] if i>=0 else -1 for i in episodes]))
    unshifted = clock(0,[-1,-1,-1,-1,-1,1,1,0],[0,-1,-1,-1,1,-1,1,1],
                      [0,0,0,0,0,5,5,-1],[0,0,1,0,2,0,0,0])
    shifted = clock(4,[1,1,0,0,-1,-1,-1],[1,1,1,1,-1,-1,-1],
                    [0,0,-1,-1,4,4,4],[0,0,0,0,0,1,0])
    return pd.concat([unshifted,shifted],ignore_index=True)


class StateTests(unittest.TestCase):
    def test_alignment_and_repeats(self):
        x = align(fixture())
        self.assertEqual(x.t.tolist(),np.repeat(np.arange(7)*SLOT,2).tolist())
        self.assertEqual(x.side.tolist(),[-1,1]*7)
        self.assertEqual(x.window.tolist(),["midnight","midnight","open","open","open","open"]*2
                         +["midnight","midnight"])
        self.assertTrue(x.iloc[:2][["memory0","memory4"]].eq(False).all().all())
        self.assertEqual(x.index[x.trend0&x.fund0&x.memory0].tolist(),[4])
        self.assertEqual(x.index[x.trend4&x.fund4&x.memory4].tolist(),[10])
        for k in (0,4):
            rows = fixture().query("shift == @k").iloc[:7]
            for key in ("prior","episode","phase"):
                np.testing.assert_array_equal(x[key+str(k)],np.repeat(rows[key].to_numpy(),2))

    def test_memory_uses_current_window_but_not_current_trend(self):
        x = align(fixture())
        # Open history survives midnight but does not create a midnight selection.
        self.assertFalse(x.memory0.iat[6])
        self.assertTrue(x.memory0.iat[8])
        # At the reversal, old short memory remains, independent of current long.
        self.assertTrue(x.memory0.iat[10] and x.fund0.iat[10])
        self.assertFalse(x.trend0.iat[10] or x.memory0.iat[11])
        self.assertTrue(x.trend0.iat[11])
        # On the other clock, long drops to neutral. Memory lasts just one more bar.
        self.assertTrue(x.memory4.iat[5] and x.fund4.iat[5])
        self.assertFalse(x.trend4.iat[5] or x.memory4.iat[7])
        self.assertTrue(x.memory4.iat[10])
        self.assertFalse(x.memory4.iat[12])

    def test_disagreement_and_prefix(self):
        g = fixture()
        g.loc[0,"bn_tilt"] = -1
        g.loc[0,"by_tilt"] = 1
        g.loc[10,"bn_trend"] = -1
        g.loc[10,"by_trend"] = 1
        x = align(g)
        self.assertFalse(x.fund0.iloc[:2].any() or x.trend4.iloc[4:6].any())
        for cutoff in (4*HOUR,2*SLOT,5*SLOT+4*HOUR):
            prefix = align(g[g.t<=cutoff])
            pd.testing.assert_frame_equal(prefix,x[x.t+4*HOUR<=cutoff])

    def test_reject_corruption(self):
        g = fixture()
        for bad in (g.drop(2),g.drop(8),g.drop([13,14]),g.iloc[::-1],
                    pd.concat([g,g.iloc[-1:]]),g.assign(period=g.index)):
            with self.assertRaises((ValueError,AssertionError)):
                align(bad)
        for field,value in (("t",1),("window","open"),("prior",1),("episode",-1),
                            ("chosen",True),("side",1),("bn_tilt",2)):
            bad = g.copy()
            bad.loc[0,field] = value
            with self.assertRaises((ValueError,AssertionError)):
                align(bad)


if __name__=="__main__":
    unittest.main()
