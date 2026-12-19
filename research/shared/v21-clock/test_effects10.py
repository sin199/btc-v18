"""Synthetic clock and Shapley controls with no trading data."""
from itertools import product
import unittest

import numpy as np
import pandas as pd

from effects10 import switches, decompose

NAMES = ["trend0", "trend4", "fund0", "fund4", "memory0", "memory4"]
KEYS = [f"s{i:03b}" for i in range(8)]


class EffectTests(unittest.TestCase):
    def test_all_boolean_cases_and_index(self):
        frame = pd.DataFrame(product((False,True), repeat=6), columns=NAMES)
        frame.index = pd.Index(np.arange(64)[::-1]//2, name="timestamp")
        flags = switches(frame.assign(other=1))
        self.assertTrue(flags.index.equals(frame.index))
        self.assertEqual(list(flags.columns), KEYS)
        self.assertTrue((flags.dtypes == bool).all())
        for trend,fund,memory in product("01",repeat=3):
            cols = [name+("4" if bit=="1" else "0")
                    for name,bit in zip(("trend","fund","memory"),(trend,fund,memory))]
            expected = frame[cols].all(axis=1)
            np.testing.assert_array_equal(flags["s"+trend+fund+memory],expected)

    def test_interactions_and_efficiency(self):
        rows = []
        for a,b,c in product((0,1),repeat=3):
            rows.append([4*a-3*b+2*c, 10*a*b-4*b*c, 12*a*b*c, 8., 0.])
        values = pd.DataFrame(np.transpose(rows), columns=KEYS, index=[9,4,6,6,1])
        out = decompose(values[KEYS[::-1]])
        self.assertEqual(list(out), ["trend_effect","fund_effect","memory_effect"])
        self.assertTrue(out.index.equals(values.index))
        np.testing.assert_allclose(out,[[4,-3,2],[5,3,-2],[4,4,4],[0,0,0],[0,0,0]])
        np.testing.assert_allclose(out.sum(axis=1), values.s111-values.s000)

    def test_eligibility_changes_and_no_position(self):
        frame = pd.DataFrame([[True,False,True,True,True,True],[False]*6],columns=NAMES)
        payoffs = switches(frame).astype(float)*(-15)
        np.testing.assert_allclose(decompose(payoffs),[[15,0,0],[0,0,0]])
        self.assertEqual(decompose(payoffs.iloc[:0]).shape,(0,3))

    def test_invalid_inputs(self):
        frame = pd.DataFrame([[True]*6],columns=NAMES)
        for bad in (frame.drop(columns="trend0"), frame.astype(int),
                    frame.assign(memory4=pd.array([pd.NA],dtype="boolean"))):
            with self.assertRaises(ValueError):
                switches(bad)
        p = pd.DataFrame([[0.]*8],columns=KEYS)
        for bad in (p.assign(x=1.),p.drop(columns="s101"),p.assign(s100=np.nan),
                    p.assign(s011=np.inf),p.assign(s111="0"),p.assign(s000=True),
                    pd.concat([p,p[["s101"]]],axis=1)):
            with self.assertRaises(ValueError):
                decompose(bad)


if __name__=="__main__":
    unittest.main()
